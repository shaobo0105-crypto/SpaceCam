import json
import os
import shutil
import subprocess
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]


def command(name):
    configured = os.getenv("SPACECAM_" + name.upper())
    if configured:
        return configured
    if name == "brush":
        return str(BASE / ".tools/brush/brush_app.exe")
    if name in {"ffmpeg", "ffprobe"}:
        local = BASE / ".tools/bin" / (name + ".exe")
        if local.is_file():
            return str(local)
    if name == "colmap":
        matches = list((BASE / ".tools").glob("colmap*/**/colmap.exe"))
        if matches:
            return str(matches[0])
    if name == "engine":
        return str(BASE / ".venv-engine" / "Scripts" / "python.exe")
    return shutil.which(name)


def nvidia_status():
    smi = command("nvidia-smi")
    if not smi:
        return None
    try:
        result = subprocess.run(
            [smi, "--query-gpu=name,memory.total,memory.used,memory.free",
             "--format=csv,noheader,nounits", "-i", "0"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=5, check=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        name, total, used, free = result.stdout.strip().rsplit(",", 3)
        return {"name": name.strip(), "total": int(total), "used": int(used), "free": int(free)}
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def gpu_status():
    gpu = nvidia_status()
    if gpu or not Path(command("brush")).is_file():
        return gpu
    from reconstruction.compat import graphics
    adapters = graphics()
    if not adapters:
        return None
    card = max(adapters, key=lambda item: item["dedicated"])
    return dict(name=card["name"], total=card["dedicated"], used=None, free=None, shared=card["shared"])


def engine_for(gpu):
    if not gpu:
        return None
    if gpu["free"] is not None and Path(command("engine")).is_file():
        try:
            stamp = json.loads((BASE / ".tools" / "engine-health.json").read_text(encoding="utf-8"))
            if stamp.get("gpu") == gpu["name"] and Path(stamp["python"]).samefile(command("engine")):
                return "splatfacto"
        except (OSError, ValueError, KeyError):
            pass
    if Path(command("brush")).is_file():
        return "brush"
    return None


def health(gpu=None):
    missing = [name for name in ("ffmpeg", "ffprobe", "colmap")
               if not (exe := command(name)) or not (Path(exe).is_file() or shutil.which(exe))]
    if not gpu:
        return False, "未检测到可用图形设备。可管理作品，请检查显卡和驱动。"
    if missing:
        return False, "请安装重建依赖：" + "、".join(missing)
    engine = engine_for(gpu)
    if engine == "splatfacto":
        return True, "Splatfacto · CUDA 自检通过"
    if engine == "brush":
        return True, "Brush 兼容模式 · 实际训练取决于图形驱动支持"
    return False, "训练引擎尚未就绪，请检查安装或运行 CUDA 自检。"
