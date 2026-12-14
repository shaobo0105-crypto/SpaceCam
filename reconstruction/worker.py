import json
import logging
import math
import os
import re
import shutil
import subprocess
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

from backend.store import LOCK, now
from reconstruction.frames import MIN_FRAMES, prepare, video_duration, capture_gaps, prepare_recovery
from reconstruction.tools import BASE, command, gpu_status, health, engine_for
from reconstruction.compat import prepare_brush, train_brush, poses

from reconstruction.calibration import calibrate
from reconstruction.quality import PROFILES, choose, memory_status, train_scale, priority_scales

ENGINE = BASE / "reconstruction" / "engine_entry.py"
OOM = re.compile(r"out of (?:gpu )?memory|cuda_error_out_of_memory|cudamalloc|cublas_status_alloc_failed|bad allocation|bad_alloc|MemoryError|not enough memory|paging file is too small", re.I)
CHECKPOINT = re.compile(r"step-(\d+)\.ckpt")
log = logging.getLogger("uvicorn.error")


def consecutive_views(names):
    longest = run = 0
    previous = -2
    for name in sorted(names):
        index = int(Path(name).stem.removeprefix("frame-"))
        run = run + 1 if index == previous + 1 else 1
        longest = max(longest, run)
        previous = index
    return longest


class ProcessError(RuntimeError):
    def __init__(self, code, lines):
        super().__init__(f"程序退出码 {code}。\n" + "\n".join(lines)[-1650:])
        self.oom = bool(OOM.search("\n".join(lines)))


class CoverageError(ValueError):
    pass


def model_count(path):
    with path.open("rb") as file:
        header = file.read(8)
    return int.from_bytes(header, "little") if len(header) == 8 else 0


def terminate_tree(process):
    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
    if process.poll() is None:
        process.kill()


def validate_ply(path):
    props = []
    vertices = 0
    with path.open("rb") as file:
        if file.readline(100).strip() != b"ply" or file.readline(100).strip() != b"format binary_little_endian 1.0":
            raise ValueError("导出的模型缺少有效的二进制 PLY 头。")
        while file.tell() < 32768:
            line = file.readline(4096).split()
            if not line:
                break
            if line[0] == b"element" and len(line) == 3 and line[1] == b"vertex":
                vertices = int(line[2])
            if line[0] == b"property" and len(line) == 3 and line[1] in {b"float32", b"float"}:
                props.append(line[2])
            if line[0] == b"end_header":
                required = {b"x", b"y", b"z", b"f_dc_0", b"f_dc_1", b"f_dc_2", b"opacity",
                            b"scale_0", b"scale_1", b"scale_2", b"rot_0", b"rot_1", b"rot_2", b"rot_3"}
                if vertices > 0 and required.issubset(props) and path.stat().st_size == file.tell() + vertices * len(props) * 4:
                    return vertices
                break
    raise ValueError("导出文件缺少高斯属性、内容不完整或没有有效高斯。")


class Worker:
    def __init__(self, store):
        self.store = store
        self.stop = threading.Event()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="spacecam")
        self.running_lock = threading.Lock()
        self.process = None

    def close(self):
        with self.running_lock:
            self.stop.set()
            if self.process and self.process.poll() is None:
                terminate_tree(self.process)
        self.executor.shutdown(wait=True, cancel_futures=True)

    def submit(self, project_id):
        self.executor.submit(self.run_job, project_id)

    def run_job(self, project_id):
        project = self.store.read(project_id)
        root = self.store.folder(project_id)
        stop_monitor = threading.Event()

        def monitor():
            while not stop_monitor.is_set():
                reading = gpu_status()
                with LOCK:
                    try:
                        state = self.store.read(project_id)
                    except FileNotFoundError:
                        return
                    if state["status"] in {"preparing", "colmap", "training", "exporting"} and reading:
                        peak = max(state.get("gpu_peak", 0), reading["used"] or 0)
                        try:
                            self.store.update(project_id, gpu=reading, gpu_peak=peak, ram=memory_status())
                        except PermissionError:
                            log.warning("GPU reading delayed by project file lock: %s", project_id)
                stop_monitor.wait(3)

        monitor_thread = None
        try:
            reading = gpu_status()
            ok, status = health(reading)
            if not ok:
                raise ValueError(status)
            if shutil.disk_usage(root).free < 4 * 1024**3:
                raise ValueError("扫描目录可用空间低于 4 GiB，请释放空间后重试。")
            levels = list(PROFILES)
            self.engine = engine_for(reading)
            self.store.update(project_id, engine=self.engine)
            priority = project.get("priority", False) and self.engine == "splatfacto"
            level = self.wait_for_budget(project_id, project.get("quality", "auto"), reading, priority)
            peak = max(project.get("gpu_peak", 0), reading["used"] or 0)
            self.store.update(project_id, gpu=reading, gpu_peak=peak, ram=memory_status())
            monitor_thread = threading.Thread(target=monitor, daemon=True)
            monitor_thread.start()
            with (root / "reconstruction.log").open("a", encoding="utf-8", buffering=1) as output:
                output.write(f"\n=== {now()} ===\n")
                self.reconstruct(project, root, levels, level, output)
        except Exception as exc:
            log.exception("Reconstruction %s failed", project_id)
            self.store.update(project_id, status="failed", error=str(exc) or type(exc).__name__,
                              needs_new_capture=isinstance(exc, CoverageError),
                              detail="重建已中断，素材和已完成的阶段仍保存在本机。")
        finally:
            stop_monitor.set()
            if monitor_thread:
                monitor_thread.join(timeout=6)

    def wait_for_budget(self, project_id, quality, gpu, priority=False):
        for attempt in range(13):
            ram = memory_status()
            choice = choose(quality, gpu, ram, priority=priority) if gpu else None
            if choice and (not priority or choice == quality or attempt == 12):
                log.info("Budget %s requested=%s priority=%s selected=%s RAM=%s GPU=%s",
                         project_id, quality, priority, choice, ram, gpu)
                return list(PROFILES).index(choice)
            if attempt == 12:
                raise ValueError("资源仍不足。需要至少 1800 MiB 空闲显存和 1450 MiB 空闲内存，请关闭占用较大的程序。")
            message = "画质优先 · 等待可用资源，超时后按可用资源降档" if priority else "等待可用内存和显存"
            self.store.update(project_id, gpu=gpu, ram=ram, detail=f"{message}，剩余 {60 - 5 * attempt} 秒。")
            if self.stop.wait(5):
                raise RuntimeError("服务已停止。")
            gpu = gpu_status()

    def reconstruct(self, project, root, levels, start, output):
        project_id = project["id"]

        def update(phase, percent, message, **kwargs):
            self.store.update(project_id, status=phase, phase=phase, progress=percent, detail=message, **kwargs)

        def run(args, on_line=None, allow_failure=False, cwd=root, paged=False, anchors=None):
            if self.stop.is_set():
                raise RuntimeError("服务已停止。")
            args = [str(value) for value in args]
            output.write("\n" + subprocess.list2cmdline(args) + "\n")
            recent = deque(maxlen=40)
            env = dict(os.environ, PYTHONUTF8="1", PYTHONUNBUFFERED="1", CI="1",
                       WANDB_MODE="disabled", CUDA_VISIBLE_DEVICES="0", OMP_NUM_THREADS="4",
                       TORCH_HOME=str(BASE / ".tools" / "torch-cache"),
                       MKL_NUM_THREADS="4", OPENBLAS_NUM_THREADS="4")
            env.pop("SPACECAM_PAGED_CACHE", None)
            env.pop("SPACECAM_ANCHORS", None)
            if anchors:
                env["SPACECAM_ANCHORS"] = str(anchors.resolve())
            if paged:
                env["SPACECAM_PAGED_CACHE"] = str(root / "output")
            with self.running_lock:
                if self.stop.is_set():
                    raise RuntimeError("服务已停止。")
                process = subprocess.Popen(
                    args, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace", bufsize=1,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                self.process = process
            try:
                with process.stdout:
                    for line in process.stdout:
                        output.write(line)
                        recent.append(line.strip())
                        if on_line:
                            on_line(line.strip())
                code = process.wait()
            finally:
                with self.running_lock:
                    if process.poll() is None:
                        terminate_tree(process)
                    process.wait()
                    self.process = None
            if code and not allow_failure:
                raise ProcessError(code, recent)
            return code

        ready = root / "colmap" / "dataset.json"
        if ready.is_file():
            prepared = json.loads(ready.read_text(encoding="utf-8"))
            dataset = root / "output" / "dataset"
            flag = "brush-frames.json" if self.engine == "brush" else "transforms.json"
            if not (dataset / flag).is_file() or prepared.get("engine", "splatfacto") != self.engine:
                ready.unlink()
        if not ready.is_file():
            for i in range(start, len(levels)):
                chosen = levels[i]
                try:
                    prepared = self.solve(project, root, chosen, run, update, output)
                    dataset = root / "output" / "dataset"
                    transient = ready.with_suffix(".tmp")
                    transient.write_text(json.dumps(prepared), encoding="utf-8")
                    transient.replace(ready)
                    break
                except ProcessError as exc:
                    if not exc.oom or i == len(levels) - 1:
                        raise
                    output.write("COLMAP GPU ran out of memory, reducing frame count and resolution.\n")
        source_level = prepared["profile"]
        start = max(start, levels.index(source_level))
        partial = prepared.get("partial", False)
        update("colmap", 55, f"已注册 {prepared['registered']} / {prepared['frames']} 张画面",
               registered_frames=prepared["registered"], selected_frames=prepared["frames"],
               coverage_partial=partial, training_note=None, capture_gaps=prepared.get("gaps", []),
               pose_breaks=prepared.get("pose_breaks", []), excluded_poses=prepared.get("excluded_poses", []),
               geometry=prepared.get("geometry"))
        priority = (project.get("priority", False) and self.engine == "splatfacto"
                    and project.get("quality") == "high")
        if partial and not priority:
            start = max(start, levels.index("standard"))
        start = max(start, self.wait_for_budget(project_id, levels[start], gpu_status(),
                                                priority and levels[start] == "high"))
        retry_level = project.get("profile")
        if retry_level in levels and not priority:
            start = max(start, levels.index(retry_level))
        if priority and levels[start] == "high":
            scales = priority_scales(prepared, shutil.disk_usage(root).free)
            output.write(f"Quality priority: training scales={scales}, memory={memory_status()}\n")
            for scale in scales:
                try:
                    self.train_export(root, dataset, "high", prepared, run, update, paged_scale=scale)
                    return
                except ProcessError as exc:
                    if not exc.oom:
                        raise
                    output.write(f"Memory exhausted at scale={scale}. Retrying smaller frames.\n")
                    update("training", 55, "资源不足，正在降低分辨率并尝试恢复训练。")
            start = levels.index("standard")
        if priority:
            output.write(f"Quality priority fallback: selected {levels[start]}, source={source_level}.\n")
        for i in range(start, len(levels)):
            level = levels[i]
            try:
                self.train_export(root, dataset, level, prepared, run, update)
                return
            except ProcessError as exc:
                if not exc.oom or i == len(levels) - 1:
                    raise
                output.write("Memory exhausted. Retrying with the next training profile.\n")
                update("training", 55, "资源不足，正在降低分辨率和高斯增密量。",
                       profile=levels[i + 1])

    def solve(self, project, root, level, run, update, output):
        profile = {**PROFILES[level], "cpu": self.engine == "brush"}
        update("preparing", 4, "正在分析素材", profile=level)
        video = next((m["file"] for m in project["media"] if m["kind"] == "videos"), None)
        attempts = [profile]
        if video:
            seconds = video_duration(root / "videos" / video)
            profile = {**profile, "seconds": seconds}
            attempts[0] = profile
            if "long_frames" in profile:
                # Keep the small, single-shot route for short clips.
                budget = profile["long_frames"] if seconds >= 60 else profile["room_frames"] if seconds >= 20 else profile["max_frames"]
                attempts[0] = {**profile, "max_frames": budget}
            attempts += [
                {**profile, "max_frames": min(168, profile["max_frames"] * 3 // 2) if level not in ("minimum", "reduced") else profile["max_frames"]},
                {**profile, "max_frames": min(200, profile["max_frames"] * 2) if level not in ("minimum", "reduced") else profile["max_frames"], "candidate_fps": 24,
                 "max_edge": min(1280, profile["max_edge"]), "short_edge": min(720, profile["short_edge"])},
            ]
        work = root / "output" / "pose-work"
        if work.exists():
            shutil.rmtree(work)
        results = []
        for index, settings in enumerate(attempts):
            if index == 1 and settings == attempts[0]:
                continue
            attempt = work / str(index)
            result = self.map_frames(project, root, attempt, settings, run, update, index)
            results.append(result)
            output.write(f"Pose attempt {index + 1}: {result['registered']}/{result['frames']} views, "
                         f"{result['points']} sparse points, {result['required']} views for standard coverage.\n")
            if result["registered"] >= result["required"]:
                break
        else:
            viable = [item for item in results if item["registered"] >= max(24, math.ceil(item["frames"] * 0.30))
                      and item["points"] >= 200]
            if not viable and video and len(project["media"]) == 1:
                # Recover a connected segment without treating unrelated models as one scene.
                settings = {**profile, "recovery": True, "sift_features": 4096}
                recovered = self.map_frames(project, root, work / "recovery", settings, run, update, 2)
                results.append(recovered)
                output.write(f"Sequential recovery: {recovered['registered']}/{recovered['frames']} views, "
                             f"{recovered['points']} points.\n")
                if recovered.get("model"):
                    viable.append(recovered)
            if not viable:
                coverage = "、".join(f"{item['registered']} / {item['frames']}" for item in results)
                raise CoverageError(f"可连成同一场景的画面太少（各轮已匹配 {coverage} 帧）。"
                                    "请补足光线，缓慢移动拍摄，让转弯前后的画面重叠。")
            result = max(viable, key=lambda item: (item["registered"], item["points"]))

        partial = result["registered"] < result["required"]
        if partial:
            update("colmap", 54, f"将重建可连接的局部场景 · {result['registered']} / {result['frames']} 帧")
            output.write(f"Using partial reconstruction: {result['registered']}/{result['frames']} views.\n")
        dataset = result["dataset"]
        rel = lambda path: path.relative_to(root)
        checked = {}
        if self.engine == "brush":
            actual = prepare_brush(result["model"], dataset, root, result["max_edge"], run, command("colmap"))
            if actual != result["registered"]:
                raise ValueError("去畸变后的相机数量不一致。")
        else:
            options = []
            if video and len(project["media"]) == 1 and (dataset/"selection.json").is_file():
                update("colmap", 54, "正在检查相机轨迹、跨帧三维点和有效视差")
                options.append("--video-geometry")
            run([command("engine"), ENGINE, "convert", rel(result["model"]), rel(dataset),
                 str(result["registered"]), *options])
            if not (dataset / "sparse_pc.ply").is_file() or not (dataset / "transforms.json").is_file():
                raise ValueError("相机位姿已估计，但 COLMAP 数据集不完整。")
            if options:
                report = json.loads((dataset/"geometry.json").read_text(encoding="utf-8"))
                output.write(f"Video geometry: {report}\n")
                if report.get("insufficient"):
                    raise CoverageError("画面之间缺少可靠的共同三维点。请选取一段连续移动、有侧向视差的视频。")
                if (level == "high" and project.get("priority") and project.get("quality") == "high"
                        and not partial and report["segments"] == 1 and report.get("depth_views")):
                    candidate = None
                    try:
                        candidate = calibrate(result, root, report, command("colmap"),
                                              [command("engine"), ENGINE], run, update, output)
                    except (ProcessError, OSError, ValueError, KeyError) as exc:
                        output.write(f"Calibration skipped: {exc}\n")
                    if candidate:
                        result["model"], result["database"], refined, report = candidate
                        for path in refined.iterdir():
                            path.replace(dataset / path.name)
                    report["calibration"] = "accepted" if candidate else "original"
                    (dataset / "geometry.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
                checked = dict(geometry=report, pose_breaks=report["pose_breaks"],
                               excluded_poses=report["excluded_poses"])
                if report["segments"] > 1:
                    partial = True
                    begin, end = report["interval"]
                    update("colmap", 54, f"检测到空间断点，采用 {begin}–{end} 秒连续片段")
                    selected = json.loads((dataset/"transforms.json").read_text(encoding="utf-8"))["frames"]
                    with Image.open(dataset/selected[len(selected)//2]["file_path"]) as image:
                        image.thumbnail((640, 360))
                        image.save(dataset/"thumbnail.jpg", quality=85)
        final_dataset = root / "output" / "dataset"
        final_sparse = root / "colmap" / "sparse"
        for target in (final_dataset, final_sparse):
            if target.exists():
                shutil.rmtree(target)
        (dataset / "thumbnail.jpg").replace(root / "thumbnail.jpg")
        dataset.replace(final_dataset)
        result["model"].parent.replace(final_sparse)
        result["database"].replace(root / "colmap" / "database.db")
        shutil.rmtree(work)
        return {key: result[key] for key in ("frames", "registered", "max_edge", "short_edge")} | {
            "engine": self.engine, "profile": level, "partial": partial, "gaps": capture_gaps(final_dataset), **checked,
        }

    def map_frames(self, project, root, attempt, profile, run, update, index):
        dataset = attempt / "dataset"
        db = attempt / "database.db"
        recovery = profile.get("recovery", False)
        start_progress = 54 if recovery else (4, 44, 51)[index]
        prepare_phase = "colmap" if index else "preparing"
        prefix = ("", "重新选帧 · ", "密集补帧 · ")[index]
        if recovery:
            prefix = "连续片段补算 · "
            update("colmap", 54, prefix + "重新提取相邻原始帧")
            video = root / "videos" / project["media"][0]["file"]
            count = prepare_recovery(video, profile["seconds"], dataset, run)
            video_only = True
        else:
            if index:
                update("colmap", start_progress, prefix + "从原视频重新挑选真实画面")
            count, video_only = prepare(project, root, profile, dataset, run,
                                        lambda p, text: update(prepare_phase, start_progress if index else p,
                                                               prefix + text), dense=index == 2)
        result = {"dataset": dataset, "database": db, "frames": count, "registered": 0, "points": 0,
                  "required": max(MIN_FRAMES, math.ceil(count * 0.60)),
                  "max_edge": profile["max_edge"], "short_edge": profile["short_edge"]}
        if count < MIN_FRAMES:
            return result
        exe = command("colmap")
        use_gpu = "0" if profile.get("cpu") else "1"
        rel = lambda path: path.relative_to(root)
        # A video shares one calibration even when stills have the same size.
        groups = {}
        for path in sorted((dataset / "images").glob("*.jpg")):
            with Image.open(path) as image:
                key = ("video" if path.name.startswith("frame-") else "photo", image.size)
            groups.setdefault(key, []).append(path.name)
        # Use actual image dimensions when scaling low-resolution phone clips.
        result["max_edge"] = max(max(size) for _, size in groups)
        result["short_edge"] = max(min(size) for _, size in groups)
        update("colmap", 54 if recovery else (24, 45, 52)[index], f"{prefix}提取 {count} 张画面的 SIFT 特征")
        extraction = []
        mapper = ["--Mapper.init_min_num_inliers", "50"]
        if recovery:
            extraction = ["--ImageReader.default_focal_length_factor", "0.78",
                          "--SiftExtraction.peak_threshold", "0.003"]
            mapper = ["--Mapper.init_min_num_inliers", "35", "--Mapper.init_min_tri_angle", "3",
                      "--Mapper.abs_pose_min_num_inliers", "20", "--Mapper.min_model_size", "10",
                      "--Mapper.ba_global_max_num_iterations", "20", "--Mapper.ba_global_max_refinements", "2",
                      "--Mapper.ba_refine_extra_params", "0"]
        for n, ((kind, size), names) in enumerate(groups.items()):
            listing = attempt / f"group-{n}.txt"
            listing.write_text("\n".join(names) + "\n", encoding="utf-8")
            shared = kind == "video" or len(groups) == 1
            run([exe, "feature_extractor", "--database_path", rel(db), "--image_path", rel(dataset / "images"),
                 "--image_list_path", rel(listing), "--ImageReader.single_camera", str(int(shared)),
                 "--ImageReader.camera_model", "SIMPLE_RADIAL", "--SiftExtraction.use_gpu", use_gpu,
                 "--SiftExtraction.num_threads", "4",
                 "--SiftExtraction.max_num_features", str(profile.get("sift_features", 4096)), *extraction])

        methods = ["exhaustive_matcher"]
        if recovery:
            methods = ["sequential_matcher"]
        elif video_only and (index or count >= 180 or not profile.get("exhaustive_matching")):
            methods.insert(0, "sequential_matcher")
        mapped_progress = (44, 50, 54)[index]
        for pass_index, method in enumerate(methods):
            update("colmap", mapped_progress if recovery or pass_index else (34, 47, 53)[index], prefix + (
                "顺序匹配相邻帧" if method == "sequential_matcher" else "匹配不同视角的图像特征"))
            matching = [exe, method, "--database_path", rel(db), "--SiftMatching.use_gpu", use_gpu,
                        "--SiftMatching.num_threads", "2" if profile.get("cpu") else "4"]
            # COLMAP 3.11.1's CPU matcher crashed when switching blocks in the 60-photo test.
            if profile.get("cpu") and method == "exhaustive_matcher":
                matching += ["--ExhaustiveMatching.block_size", str(count)]
            if profile.get("exhaustive_matching") or index == 2:
                matching += ["--SiftMatching.guided_matching", "1"]
            if recovery:
                matching += ["--SequentialMatching.overlap", "8"]
            elif index and method == "sequential_matcher":
                matching += ["--SequentialMatching.overlap", "24" if index == 2 else "16"]
            def progress_line(line):
                match = re.search(r"Matching (?:block|image) (\[[0-9/, ]+\])", line)
                if match and (method == "exhaustive_matcher" or int(match[1][1:].split("/")[0]) % 20 == 0):
                    update("colmap", mapped_progress if recovery or pass_index else (34, 47, 53)[index],
                           prefix + ("跨视角匹配分块 " if method == "exhaustive_matcher" else "相邻画面匹配 ") + match[1])

            run(matching, progress_line)
            update("colmap", mapped_progress, prefix + "估计相机位姿和稀疏点云")
            sparse = attempt / method
            sparse.mkdir()
            def mapper_line(line):
                match = re.search(r"Registering image #\d+ \((\d+)\)", line)
                if match and int(match[1]) % 10 == 0:
                    update("colmap", mapped_progress, f"{prefix}当前片段尝试定位第 {match[1]} 张画面")

            try:
                run([exe, "mapper", "--database_path", rel(db), "--image_path", rel(dataset / "images"),
                     "--output_path", rel(sparse), "--Mapper.num_threads", "4",
                     *mapper], mapper_line)
            except ProcessError as exc:
                # COLMAP exits nonzero for a legitimate empty reconstruction.
                if exc.oom or "failed to create any sparse model" not in str(exc).lower():
                    raise
            models = sorted(model for model in sparse.iterdir() if (model / "images.bin").is_file()
                            and (model / "points3D.bin").is_file() and (model / "cameras.bin").is_file())
            for model in models:
                registered = model_count(model / "images.bin")
                points = model_count(model / "points3D.bin")
                if recovery:
                    if registered < 24 or points < max(500, 15 * registered):
                        continue
                    names = [name for name, _, _ in poses(model / "images.bin")]
                    streak = consecutive_views(names)
                    if streak < 12 or (streak, points) <= (result.get("streak", 0), result["points"]):
                        continue
                    result["streak"] = streak
                    result.update(model=model, registered=registered, points=points)
                elif points and (registered, points) > (result["registered"], result["points"]):
                    result.update(model=model, registered=registered, points=points)
            update("colmap", mapped_progress,
                   f"{prefix}当前最多匹配 {result['registered']} / {count} 帧")
            if result["registered"] >= result["required"]:
                break
        if recovery and result.get("model"):
            frames = poses(result["model"] / "images.bin")
            with Image.open(dataset / "images" / frames[len(frames) // 2][0]) as image:
                image.thumbnail((640, 360))
                image.save(dataset / "thumbnail.jpg", quality=85)
        return result

    def train_export(self, root, dataset, level, prepared, run, update, *, paged_scale=None):
        profile = PROFILES[level]
        scale = paged_scale if paged_scale is not None else train_scale(level, prepared, memory_status()["free"])
        if self.engine == "brush":
            return train_brush(root, dataset, level, prepared, run, update, command("brush"), profile, scale, validate_ply)
        steps = profile["steps"]
        output = root / "output"
        base = output / "training" / level
        config = base / "spacecam" / "splatfacto" / "run" / "config.yml"
        checkpoints = config.parent / "nerfstudio_models"
        saved = sorted(
            (int(match[1]), path) for path in checkpoints.glob("*.ckpt")
            if (match := CHECKPOINT.fullmatch(path.name)) and path.stat().st_size > 1024
        )
        last = saved[-1][0] + 1 if saved else 0
        edge = round(scale * prepared.get("short_edge", profile["short_edge"]))
        geometry = prepared.get("geometry") or {}
        staged = (level == "high" and paged_scale is not None and edge > 720
                  and geometry.get("calibration") and steps > 4000)
        note = f"实际精度 · {profile['label']} · 短边约 {edge}px · {steps} 步"
        if paged_scale is not None:
            note += " · 分批缓存"
        if staged:
            note += " · 分阶段高清细化"
        anchors = dataset/"anchors.npz" if (prepared.get("geometry") or {}).get("depth_views") else None
        if anchors and anchors.is_file():
            note += " · 多视角深度约束"
        else:
            anchors = None
        update("training", 55, f"Splatfacto · {last} / {steps} 步", profile=level, training_note=note)

        phase = "Splatfacto"
        def on_line(line):
            if line.startswith("SPACECAM_STEP "):
                step = int(line.split()[1])
                update("training", min(94, 55 + round(step * 39 / steps)), f"{phase} · {step} / {steps} 步")

        def train_until(end, resolution, schedule, checkpoint):
            args = [
                command("engine"), ENGINE, "train", "splatfacto",
                "--data", dataset, "--output-dir", base, "--experiment-name", "spacecam", "--timestamp", "run",
                "--vis", "tensorboard", "--max-num-iterations", str(end - last),
                "--steps-per-save", "500", "--save-only-latest-checkpoint", "False",
                "--steps-per-eval-batch", "0", "--steps-per-eval-image", "0", "--steps-per-eval-all-images", "0",
                "--pipeline.datamanager.cache-images", "cpu", "--pipeline.datamanager.cache-images-type", "uint8",
                "--pipeline.datamanager.max-thread-workers", "2",
                "--pipeline.datamanager.camera-res-scale-factor", str(resolution),
                "--pipeline.model.stop-split-at", str(profile["stop_split_at"]),
                "--pipeline.model.cull-alpha-thresh", str(profile.get("cull_alpha_thresh", 0.1)),
                "--pipeline.model.sh-degree", str(profile["sh_degree"]),
                "--pipeline.model.resolution-schedule", str(schedule),
                "--pipeline.model.densify-grad-thresh", str(profile.get("densify_grad_thresh", 0.001)),
            ]
            if profile.get("scale_regularization"):
                args += ["--pipeline.model.use-scale-regularization", "True",
                         "--pipeline.model.max-gauss-ratio", str(profile.get("max_gauss_ratio", 10))]
            if checkpoint:
                args += ["--load-checkpoint", checkpoint]
            args += ["nerfstudio-data", "--downscale-factor", "1", "--auto-scale-poses", "True"]
            run(args, on_line, paged=paged_scale is not None, anchors=anchors)
        checkpoint = saved[-1][1] if saved else None
        if staged and last < 4000:
            phase = "720p 结构训练"
            train_until(4000, 720 / prepared["short_edge"], 650, checkpoint)
            checkpoint = checkpoints / "step-000003999.ckpt"
            if not checkpoint.is_file() or checkpoint.stat().st_size <= 1024:
                raise ValueError("结构训练未生成完整保存点。")
            last = 4000
        if last < steps or not config.is_file():
            phase = f"{edge}p 高清细化" if staged else "Splatfacto"
            train_until(steps, scale, profile.get("resolution_schedule", 3000), checkpoint)
        if not config.is_file() or not list(checkpoints.glob("*.ckpt")):
            raise ValueError("训练结束后未发现有效的 Nerfstudio 配置和检查点。")
        update("exporting", 96, "正在导出和检查高斯 PLY 文件")
        export_path = output / "export"
        if export_path.exists():
            shutil.rmtree(export_path)
        run([command("engine"), ENGINE, "export", "gaussian-splat", "--load-config", config, "--output-dir", export_path])
        file = export_path / "splat.ply"
        vertices = validate_ply(file)
        model_bytes = file.stat().st_size
        view = export_path / "view.json"
        view_args = [command("engine"), ENGINE, "view", config, view]
        if paged_scale is not None and shutil.disk_usage(root).free > model_bytes + 2 * 1024**3:
            view_args.append(file)
            if geometry.get("calibration") and not prepared.get("partial"):
                update("exporting", 98, "正在检查环绕机位和主体边界")
                view_args.append("--subject")
        view_code = run(view_args, allow_failure=True)
        if view.is_file():
            os.replace(view, root / "view.json")
        track = export_path / "track.ply"
        variant = None
        if view_code == 0 and track.is_file():
            try:
                count = validate_ply(track)
                if 0 < count < vertices:
                    size = track.stat().st_size
                    os.replace(track, root / "track.ply")
                    variant = {"gaussians": count, "bytes": size}
            except (ValueError, OSError):
                log.exception("Optional track filtering failed. Keeping original model.")
        subject = export_path / "subject.ply"
        subject_variant = None
        if view_code == 0 and subject.is_file() and (root / "view.json").is_file():
            try:
                count = validate_ply(subject)
                if 0 < count < vertices and "subject" in json.loads((root / "view.json").read_text(encoding="utf-8")):
                    subject_variant = {"gaussians": count, "bytes": subject.stat().st_size}
                    os.replace(subject, root / "subject.ply")
            except (ValueError, OSError):
                subject_variant = None
                log.exception("Keeping full model after subject validation failed.")
        os.replace(file, root / "model.ply")
        message = "局部重建完成，可以浏览成功匹配的范围。" if prepared.get("partial") else "重建完成，可以浏览三维场景。"
        if subject_variant:
            message = "主体副本已生成，可随时切回完整场景。"
        update("complete", 100, message, error=None, model_bytes=model_bytes, gaussians=vertices,
               track_variant=variant, subject_variant=subject_variant)
