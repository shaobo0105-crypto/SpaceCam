import json
import math
import shutil
from statistics import median
import subprocess
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter, ImageOps, ImageStat

from reconstruction.tools import command

MIN_FRAMES = 8


def positions(size, count):
    if size <= count:
        return range(size)
    if count <= 1:
        return [size // 2]
    return [round(i * (size - 1) / (count - 1)) for i in range(count)]


def target_size(width, height, profile):
    factor = min(1, profile["max_edge"] / max(width, height),
                 profile["short_edge"] / min(width, height))
    return max(2, round(width * factor) // 2 * 2), max(2, round(height * factor) // 2 * 2)


def video_duration(path):
    probe = subprocess.run(
        [command("ffprobe"), "-v", "error", "-show_entries", "stream=duration:format=duration",
         "-select_streams", "v:0", "-of", "json", str(path)],
        check=True, capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    info = json.loads(probe.stdout)
    stream = next(iter(info.get("streams", [])), {})
    duration = stream.get("duration") or info.get("format", {}).get("duration")
    try:
        seconds = float(duration)
    except (ValueError, TypeError):
        # MediaRecorder WebM can omit container duration. Scan packet timestamps.
        last = 0.0
        probe_cmd = [command("ffprobe"), "-v", "error", "-select_streams", "v:0",
                     "-show_entries", "packet=pts_time", "-of", "csv=p=0", str(path)]
        with subprocess.Popen(probe_cmd, stdout=subprocess.PIPE, text=True,
                              creationflags=subprocess.CREATE_NO_WINDOW) as process:
            for line in process.stdout:
                try:
                    last = max(last, float(line.split(",")[0]))
                except ValueError:
                    pass
        seconds = last
    if not math.isfinite(seconds) or seconds < 2:
        raise ValueError("视频太短或无法解码。请拍摄清晰的连续视频。")
    return seconds


def extract(path, count, profile, folder, run, update, seconds):
    fps = min(profile.get("candidate_fps", 8), count / seconds)
    max_w, max_h = profile["max_edge"], profile["short_edge"]
    scale = (
        f"scale=w='if(gte(iw,ih),min(iw,{max_w}),min(iw,{max_h}))':"
        f"h='if(gte(iw,ih),min(ih,{max_h}),min(ih,{max_w}))':"
        "force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos"
    )

    def on_line(line):
        if line.startswith("frame="):
            value = line.partition("=")[2].strip()
            if value.isdecimal():
                found = int(value)
                update(min(17, 4 + 13 * found // count), f"抽取候选帧 {found} / {count}")

    base = [command("ffmpeg"), "-hide_banner", "-loglevel", "warning", "-nostdin", "-y"]
    # Spatial filtering before JPEG encoding. Near-zero temporal strength avoids ghost trails.
    args = [
         "-threads", "2", "-i", path, "-an", "-filter_threads", "2", "-vf", f"fps={fps},{scale},hqdn3d=1.2:1.8:0.01:0.01",
         "-q:v", "2", "-threads", "2", "-frames:v", str(count), "-progress", "pipe:1",
         folder / "%05d.jpg"]
    if profile.get('cpu') or run(base + ["-hwaccel", "cuda"] + args, on_line, allow_failure=True):
        for stale in folder.glob("*.jpg"):
            stale.unlink()
        run(base + args, on_line)
    return sorted(folder.glob("*.jpg")), fps


def select_frames(paths, limit, dense=False):
    scored = []
    previous = None
    min_sharpness, min_difference = (2.0, 0.65) if dense else (4.0, 1.5)
    for path in paths:
        with Image.open(path) as image:
            gray = image.convert("L").resize((128, 96))
        sharpness = edge_energy(gray)
        coherent = edge_energy(gray.filter(ImageFilter.GaussianBlur(.8)))
        # Coherent edges survive smoothing. Isolated noise gets less weight.
        score = math.sqrt(sharpness * max(1.0, coherent))
        difference = ImageStat.Stat(ImageChops.difference(previous, gray)).mean[0] if previous else 100
        if sharpness > min_sharpness and difference >= min_difference:
            scored.append((path, score, difference))
            previous = gray
    return choose_scored(scored, limit, dense)


def edge_energy(gray):
    return ImageStat.Stat(gray.filter(ImageFilter.FIND_EDGES).crop((3, 3, 125, 93))).var[0]


def choose_scored(scored, limit, dense=False):
    if not scored or limit <= 0:
        return []
    if not dense and len(scored) > limit:
        # Reject isolated blur relative to nearby frames, not to the entire scene.
        keep = [row for i, row in enumerate(scored) if row[1] >= .38 * median(
            s[1] for s in scored[max(0, i-3):i+4])]
        if len(keep) >= limit:
            scored = keep
    if len(scored) <= limit:
        return [row[0] for row in scored]
    # Spend more slots on motion, but cap the influence of cuts and flashes.
    typical = max(1, median(row[2] for row in scored))
    weights = [0.55 + 0.45 * min(2, row[2] / typical) for row in scored]
    stride = sum(weights) / limit
    start = 0
    total = 0.0
    chosen = []
    for end, weight in enumerate(weights, 1):
        total += weight
        remaining = limit - len(chosen) - 1
        if end < len(scored) - remaining and (remaining == 0 or total < stride * (len(chosen) + 1)):
            continue
        center = (start + end - 1) / 2
        best = max(range(start, end), key=lambda i: scored[i][1] / (1 + 0.25 * abs(i - center)))
        chosen.append(scored[best][0])
        start = end
    return chosen


def prepare(project, root: Path, profile, dataset: Path, run, update, dense=False):
    dataset.mkdir(parents=True, exist_ok=True)
    images = dataset / "images"
    if images.exists():
        shutil.rmtree(images)
    images.mkdir()
    candidates = dataset / "candidates"
    try:
        photos = [root / "images" / media["file"] for media in project["media"] if media["kind"] == "images"]
        video = next((root / "videos" / media["file"] for media in project["media"] if media["kind"] == "videos"), None)
        max_photos = profile["max_frames"] // 3 if video else profile["max_frames"]
        def save_photo(path, dest):
            try:
                with Image.open(path) as source:
                    image = ImageOps.exif_transpose(source).convert("RGB")
                    image.thumbnail(target_size(*image.size, profile), Image.Resampling.LANCZOS)
                    if min(image.size) < 64:
                        return False
                    image.save(dest, quality=95, subsampling=0)
                    return True
            except (OSError, Image.DecompressionBombError):
                run([command("ffmpeg"), "-v", "error", "-nostdin", "-y", "-threads", "2",
                     "-i", path, "-frames:v", "1", "-threads", "1", dest], allow_failure=True)
                if not dest.is_file():
                    return False
                with Image.open(dest) as source:
                    image = source.convert("RGB")
                    image.thumbnail(target_size(*image.size, profile), Image.Resampling.LANCZOS)
                    image.save(dest, quality=95, subsampling=0)
                return min(image.size) >= 64

        for i, index in enumerate(positions(len(photos), max_photos)):
            path = images / f"photo-{i:04d}.jpg"
            if not save_photo(photos[index], path):
                path.unlink(missing_ok=True)
        stills = sorted(images.glob("*.jpg"))
        video_limit = profile["max_frames"] - len(stills)
        frames = []
        if video:
            candidates.mkdir(exist_ok=True)
            seconds = profile.get("seconds") or video_duration(video)
            candidate_count = min(960, video_limit * (2 if dense else 3))
            extracted, fps = extract(video, candidate_count, profile, candidates, run, update, seconds)
            selected = select_frames(extracted, video_limit, dense=dense)
            (dataset / "selection.json").write_text(json.dumps({
                "seconds": seconds, "fps": fps, "candidates": len(extracted), "indices": [int(f.stem) for f in selected]
            }))
            for i, frame in enumerate(selected):
                target = images / f"frame-{i:04d}.jpg"
                frame.replace(target)
                frames.append(target)
        if frames or stills:
            preview = frames or stills
            with Image.open(preview[len(preview) // 2]) as image:
                image.thumbnail((640, 360))
                image.save(dataset / "thumbnail.jpg", quality=82)
        update(20, f"已整理 {len(stills) + len(frames)} 张画面")
        return len(stills) + len(frames), bool(frames) and not stills
    finally:
        if candidates.exists():
            shutil.rmtree(candidates)



def capture_gaps(dataset):
    """Intervals without registered video frames, in source seconds, not spatial coverage."""
    selection = dataset / "selection.json"
    if not selection.exists():
        return []
    info = json.loads(selection.read_text())
    path = dataset / "transforms.original.json"
    if not path.exists():
        path = dataset / "transforms.json"
    poses = json.loads((path if path.exists() else dataset / "brush-frames.json").read_text(encoding="utf-8"))
    times = [0.0, info["seconds"]]
    for frame in poses["frames"]:
        stem = Path(frame["file_path"]).stem
        if stem.startswith("frame-"):
            idx = int(stem[6:])
            times.append((info["indices"][idx] - 0.5) / info["fps"])
    times.sort()
    threshold = max(2.0, 4 * info["seconds"] / max(1, len(info["indices"])))
    return [[round(a, 1), round(b, 1)] for a, b in zip(times, times[1:]) if b - a >= threshold]


def prepare_recovery(video, seconds, dataset, run):
    """Keep adjacent views for low-texture sequences, independently of training resolution."""
    images = dataset / "images"
    images.mkdir(parents=True)
    fps = min(6, 240 / seconds)
    scale = ("scale=w='if(gte(iw,ih),min(iw,1600),min(iw,900))':"
             "h='if(gte(iw,ih),min(ih,900),min(ih,1600))':"
             "force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos")
    run([command("ffmpeg"), "-loglevel", "error", "-nostdin", "-y", "-threads", "2",
         "-i", video, "-an", "-filter_threads", "2", "-vf", f"fps={fps},{scale}",
         "-q:v", "1", "-threads", "2", "-frames:v", "240", "-start_number", "0",
         images / "frame-%04d.jpg"])
    count = len(list(images.glob("frame-*.jpg")))
    (dataset / "selection.json").write_text(json.dumps({
        "seconds": seconds, "fps": fps, "candidates": count, "indices": list(range(1, count + 1))
    }))
    return count
