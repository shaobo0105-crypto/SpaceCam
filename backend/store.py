import contextlib
import json
import msvcrt
import shutil
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

LOCK = threading.RLock()
ACTIVE = {"queued", "preparing", "colmap", "training", "exporting"}


def now():
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    @contextlib.contextmanager
    def exclusive_server(self):
        with (self.root / ".server.lock").open("a+b") as lock:
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError("该扫描目录正在由另一个 SpaceCam 服务使用。") from exc
            try:
                yield
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)

    def folder(self, project_id):
        try:
            if UUID(project_id).hex == project_id:
                return self.root / project_id
        except ValueError:
            pass
        raise FileNotFoundError(project_id)

    def read(self, project_id):
        return json.loads((self.folder(project_id) / "project.json").read_text(encoding="utf-8"))

    def write(self, project):
        target = self.folder(project["id"]) / "project.json"
        pending = target.with_suffix(".tmp")
        pending.write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")
        # Windows readers can temporarily deny FILE_SHARE_DELETE during polling.
        for delay in (0.01, 0.025, 0.05, 0.1, 0.2, 0.4, None):
            try:
                pending.replace(target)
                return project
            except PermissionError as exc:
                if delay is None or exc.winerror not in (5, 32, 33):
                    raise
                time.sleep(delay)

    def update(self, project_id, **changes):
        with LOCK:
            project = self.read(project_id)
            project.update(changes, updated_at=now())
            return self.write(project)

    def list(self):
        with LOCK:
            data = [self.read(p.name) for p in self.root.iterdir()
                    if not p.name.startswith(".") and (p / "project.json").is_file()]
        return sorted(data, key=lambda p: p["created_at"], reverse=True)

    def create(self, name):
        with LOCK:
            project_id = uuid4().hex
            path = self.folder(project_id)
            path.mkdir()
            for name_part in ("videos", "images", "colmap", "output"):
                (path / name_part).mkdir()
            timestamp = now()
            return self.write({
                "id": project_id, "name": name, "created_at": timestamp, "updated_at": timestamp,
                "media": [], "status": "draft", "progress": 0, "detail": "等待添加素材",
                "error": None, "gpu": None, "profile": None,
            })

    def delete(self, project_id):
        with LOCK:
            project = self.read(project_id)
            if project["status"] in ACTIVE:
                raise ValueError("重建进行中，请等待任务结束。")
            path = self.folder(project_id)
            discarded = self.root / f".deleted-{project_id}"
            path.rename(discarded)
        shutil.rmtree(discarded)

