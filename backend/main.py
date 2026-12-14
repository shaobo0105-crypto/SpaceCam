import logging
import struct
from backend.sparse import sample
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import ClientDisconnect

from backend.store import ACTIVE, LOCK, Store
from reconstruction.tools import gpu_status, health, engine_for
from reconstruction.worker import Worker
from reconstruction.quality import OPTIONS, PROFILES, choose, memory_status

BASE = Path(__file__).resolve().parents[1]
def setting(name, default):
    path = BASE / "config" / name
    return path.read_text(encoding="utf-8-sig").strip() if path.is_file() else default


STORE = Store(Path(os.getenv("SPACECAM_PROJECTS", setting("storage.txt", BASE / "projects"))))
INSTANCE = setting("install-id.txt", "workspace")
STATIC = BASE / "frontend" / "dist"
VIDEO = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".3gp"}
IMAGE = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".avif"}
UPLOAD_LIMIT = 1024 * 1024 * 1024
UPLOADING = set()
log = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(app):
    with STORE.exclusive_server():
        for project in STORE.list():
            if project["status"] in ACTIVE:
                STORE.update(project["id"], status="failed", error="服务已重启，可重试任务。")
        app.state.worker = Worker(STORE)
        try:
            yield
        finally:
            app.state.worker.close()


app = FastAPI(title="SpaceCam", version="7.0", lifespan=lifespan)


class AlbumAccess:
    """Keep editing, raw project details and task controls on the PC."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and not is_local_client(Request(scope)):
            path = scope["path"]
            if scope["method"] != "GET" or not (
                path == "/api/album" or re.fullmatch(
                    r"/api/projects/[a-f0-9]{32}/(model\.ply|view\.json|thumbnail\.jpg)", path
                )
            ):
                return await JSONResponse({"detail": "局域网仅支持 3D 相册只读访问。"}, 403)(scope, receive, send)
        await self.app(scope, receive, send)


app.add_middleware(AlbumAccess)


@app.get("/api/album")
def album():
    items = []
    with LOCK:
        for project in STORE.list():
            folder = STORE.folder(project["id"])
            model = folder / "model.ply"
            if project["status"] == "complete" and model.is_file():
                items.append({
                    "id": project["id"], "name": project["name"], "created_at": project["created_at"],
                    "size": model.stat().st_size, "partial": bool(project.get("coverage_partial")),
                    "pose": (folder / "view.json").is_file(), "cover": (folder / "thumbnail.jpg").is_file(),
                })
    return {"album": 1, "items": items}


class ProjectName(BaseModel):
    name: str = Field(min_length=1, max_length=80)

    @field_validator("name", mode="before")
    @classmethod
    def trim(cls, value):
        return value.strip() if isinstance(value, str) else value


def read_project(project_id):
    try:
        return STORE.read(project_id)
    except FileNotFoundError:
        raise HTTPException(404, "找不到扫描项目。")


def is_local_client(request: Request):
    return request.client is not None and request.client.host in {"127.0.0.1", "::1"}


@app.get("/api/system")
def system(request: Request):
    gpu = gpu_status()
    ready, message = health(gpu)
    ram = memory_status()
    recommendation = choose("auto", gpu, ram) if ready else None
    return {"instance": INSTANCE, "ram": ram, "qualities": OPTIONS, "recommended": PROFILES[recommendation]["label"] if recommendation else None,
            "server": "online", "reconstruction": ready, "message": message, "gpu": gpu,
            "supports_priority": ready and engine_for(gpu) == "splatfacto", "supports_track": True,
            "can_start_reconstruction": is_local_client(request)}


@app.get("/api/projects")
def projects():
    return STORE.list()


@app.post("/api/projects", status_code=201)
def create_project(body: ProjectName):
    project = STORE.create(body.name)
    log.info("Created project %s", project["id"])
    return project


@app.get("/api/projects/{project_id}")
def get_project(project_id: str):
    return read_project(project_id)


@app.patch("/api/projects/{project_id}")
def rename_project(project_id: str, body: ProjectName):
    with LOCK:
        read_project(project_id)
        return STORE.update(project_id, name=body.name)


@app.delete("/api/projects/{project_id}", status_code=204)
def delete_project(project_id: str):
    with LOCK:
        read_project(project_id)
        if project_id in UPLOADING:
            raise HTTPException(409, "请等待上传结束。")
        try:
            STORE.delete(project_id)
        except ValueError as exc:
            raise HTTPException(409, str(exc))
    log.info("Deleted project %s", project_id)


@app.put("/api/projects/{project_id}/media", status_code=201)
async def upload(project_id: str, name: str, request: Request):
    suffix = Path(name).suffix.lower()
    if suffix not in VIDEO | IMAGE:
        raise HTTPException(415, "请选择常见格式的视频或照片。")
    name = Path(name.replace(chr(92), "/")).name[:180]
    size_hint = request.headers.get("content-length")
    if size_hint and int(size_hint) > UPLOAD_LIMIT:
        raise HTTPException(413, "单个文件上限为 1 GiB。")
    with LOCK:
        project = read_project(project_id)
        if project["status"] != "draft" or project_id in UPLOADING:
            raise HTTPException(409, "项目正在上传，或已进入重建流程。")
        kind = "videos" if suffix in VIDEO else "images"
        if len(project["media"]) >= 180 or (kind == "videos" and any(
            item["kind"] == "videos" for item in project["media"]
        )):
            raise HTTPException(409, "每次扫描仅支持一个视频及最多 180 份素材。")
        UPLOADING.add(project_id)
    filename = f"{uuid4().hex}{suffix}"
    destination = STORE.folder(project_id) / kind / filename
    temporary = destination.with_suffix(".part")
    file = None
    size = 0
    try:
        file = temporary.open("xb")
        async for data in request.stream():
            size += len(data)
            if size > UPLOAD_LIMIT:
                raise HTTPException(413, "单个文件上限为 1 GiB。")
            file.write(data)
        file.close()
        if not size:
            raise HTTPException(422, "上传文件为空。")
        with LOCK:
            current = read_project(project_id)
            temporary.replace(destination)
            media = {"file": filename, "name": name, "kind": kind, "bytes": size}
            try:
                STORE.update(project_id, media=[*current["media"], media])
            except OSError:
                destination.unlink(missing_ok=True)
                raise
        log.info("Stored %s bytes for %s", size, project_id)
        return media
    except ClientDisconnect:
        raise HTTPException(499, "上传连接已断开。")
    except OSError:
        log.exception("Upload failed for %s", project_id)
        raise HTTPException(507, "磁盘写入失败，请检查剩余空间及目录权限。")
    finally:
        if file:
            file.close()
        temporary.unlink(missing_ok=True)
        with LOCK:
            UPLOADING.discard(project_id)


@app.post("/api/projects/{project_id}/ready")
def finish_upload(project_id: str):
    with LOCK:
        project = read_project(project_id)
        if project["status"] == "ready":
            return project
        if project_id in UPLOADING or project["status"] != "draft":
            raise HTTPException(409, "当前无法提交素材，请检查项目状态。")
        if not project["media"]:
            raise HTTPException(422, "请先上传扫描素材。")
        project = STORE.update(project_id, status="ready", detail="素材已保存到电脑，等待确认重建。")
    log.info("Project %s is ready for desktop confirmation (%s files)", project_id, len(project["media"]))
    return project


@app.post("/api/projects/{project_id}/reconstruct", status_code=202)
def reconstruct_project(project_id: str, request: Request, quality: str | None = None,
                        priority: bool | None = None):
    if not is_local_client(request):
        raise HTTPException(403, "请在运行 SpaceCam 的电脑上确认重建。")
    gpu = gpu_status()
    ready, reason = health(gpu)
    with LOCK:
        project = read_project(project_id)
        if project["status"] not in {"ready", "failed"}:
            raise HTTPException(409, "请确认素材已上传且项目处于待确认或待重试状态。")
        if not project["media"]:
            raise HTTPException(422, "请先上传扫描素材。")
        if quality is not None and quality not in ("auto", *OPTIONS):
            raise HTTPException(422, "请选择有效的重建精度。")
        if not ready:
            raise HTTPException(503, reason)
        quality = quality or project.get("quality", "auto")
        if priority is None:
            priority = project.get("priority", False) and quality == "high"
        if priority and (quality != "high" or engine_for(gpu) != "splatfacto"):
            raise HTTPException(422, "画质优先需要 Splatfacto 引擎和高清档。")
        project = STORE.update(project_id, status="queued", quality=quality, priority=priority,
                               phase="queued", progress=0,
                               detail="本机一次运行一个重建任务，正在排队。", error=None,
                               needs_new_capture=False, coverage_partial=False, training_note=None,
                               capture_gaps=[], registered_frames=None, selected_frames=None)
        request.app.state.worker.submit(project_id)
    log.info("Desktop started reconstruction for %s", project_id)
    return project


@app.get("/api/projects/{project_id}/sparse")
def sparse_cloud(project_id: str):
    project = read_project(project_id)
    if project["status"] in {"training", "exporting", "complete"}:
        base = STORE.folder(project_id) / "colmap" / "sparse"
        try:
            files = [base / "points3D.bin", *base.glob("*/points3D.bin")]
            best = max((p for p in files if p.is_file()), key=lambda p: p.stat().st_size, default=None)
            if best:
                return sample(best)
        except (OSError, ValueError, struct.error):
            log.warning("Could not load sparse preview %s", project_id)
    raise HTTPException(404, "暂无可用的稀疏点云。")


@app.get("/api/projects/{project_id}/log")
def reconstruction_log(project_id: str):
    read_project(project_id)
    path = STORE.folder(project_id) / "reconstruction.log"
    if not path.is_file():
        raise HTTPException(404, "任务尚未写入日志。")
    return FileResponse(path, media_type="text/plain; charset=utf-8")


@app.get("/api/projects/{project_id}/view.json")
def saved_view(project_id: str):
    project = read_project(project_id)
    path = STORE.folder(project_id) / "view.json"
    if project["status"] != "complete" or not path.is_file():
        raise HTTPException(404, "暂无相机视角。")
    return FileResponse(path, media_type="application/json")


@app.get("/api/projects/{project_id}/subject.ply")
def subject_model(project_id: str, download: bool = False):
    project = read_project(project_id)
    path = STORE.folder(project_id) / "subject.ply"
    if project["status"] != "complete" or not project.get("subject_variant") or not path.is_file():
        raise HTTPException(404, "没有可用的主体副本。")
    return FileResponse(path, media_type="application/octet-stream",
                        filename="spacecam-" + project_id[:8] + "-subject.ply" if download else None)


@app.get("/api/projects/{project_id}/track.ply")
def track_model(project_id: str, download: bool = False):
    project = read_project(project_id)
    path = STORE.folder(project_id) / "track.ply"
    if project["status"] != "complete" or not project.get("track_variant") or not path.is_file():
        raise HTTPException(404, "没有可用的轨迹去浮影副本。")
    return FileResponse(path, media_type="application/octet-stream",
                        filename="spacecam-" + project_id[:8] + "-track.ply" if download else None)


@app.get("/api/projects/{project_id}/model.ply")
def model(project_id: str, download: bool = False):
    project = read_project(project_id)
    path = STORE.folder(project_id) / "model.ply"
    if project["status"] != "complete" or not path.is_file():
        raise HTTPException(404, "模型暂未生成。")
    return FileResponse(path, media_type="application/octet-stream",
                        filename="spacecam-" + project_id[:8] + ".ply" if download else None)


@app.get("/api/projects/{project_id}/thumbnail.jpg")
def thumbnail(project_id: str, request: Request):
    project = read_project(project_id)
    if project["status"] != "complete" and not is_local_client(request):
        raise HTTPException(404, "暂无预览图。")
    path = STORE.folder(project_id) / "thumbnail.jpg"
    if not path.is_file():
        raise HTTPException(404, "暂无预览图。")
    return FileResponse(path, media_type="image/jpeg")


if (STATIC / "assets").is_dir():
    assets = StaticFiles(directory=STATIC / "assets")
    app.mount("/assets", GZipMiddleware(assets, minimum_size=1024, compresslevel=5), name="assets")


@app.get("/", include_in_schema=False)
def home():
    index = STATIC / "index.html"
    if not index.is_file():
        raise HTTPException(503, "请先构建前端。")
    return FileResponse(index, headers={"Cache-Control": "no-cache"})
