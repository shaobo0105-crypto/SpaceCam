"""One quality policy for recommendations, queued jobs and training."""
import ctypes
import json
from reconstruction.tools import BASE

PROFILES = json.loads((BASE / "config/reconstruction.json").read_text(encoding="utf-8"))
OPTIONS = {name: f"{p['label']} · {p['reference']}" for name, p in reversed(PROFILES.items()) if "reference" in p}


def memory_status():
    class Memory(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("load", ctypes.c_uint32),
                    ("total", ctypes.c_uint64), ("free", ctypes.c_uint64), ("other", ctypes.c_uint64 * 5)]
    m = Memory()
    m.size = ctypes.sizeof(m)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
        raise ctypes.WinError()
    return dict(total=m.total >> 20, free=m.free >> 20)


def choose(quality, gpu, ram, *, priority=False):
    budget = gpu["free"]
    if budget is None:
        # DXGI reports capacity, not available VRAM. Cap unmeasured cards conservatively.
        budget = min(5000, int(gpu["total"] * 0.8))
        if gpu["total"] < 1800:
            budget = 1800 if ram["free"] >= 4200 and gpu["shared"] >= 3000 else 0
    allowed = quality == "auto"
    for name, p in PROFILES.items():
        allowed |= name == quality
        required = 2600 if priority and quality == name == "high" else p["free_ram"]
        if allowed and budget >= p["min_free_mib"] and ram["total"] >= p["min_ram"] and ram["free"] >= required:
            return name
    return None


def priority_scales(prepared, disk_free):
    """Native resolution first. Reserve disk for checkpoints, export and the OS."""
    edge = prepared["short_edge"]
    long = prepared["max_edge"]
    scales = []
    for limit in (1080, 900, 720):
        ratio = min(1.0, limit / edge, 1920 / long)
        # RGB + optional mask, including all views as an upper bound.
        cache = prepared["registered"] * edge * long * 4 * ratio**2
        if disk_free >= 4 * 1024**3 + cache and ratio not in scales:
            scales.append(ratio)
    return scales


def train_scale(level, prepared, free_ram):
    p = PROFILES[level]
    source = PROFILES[prepared["profile"]]
    ceiling = p["short_edge"]
    if level == "high" and prepared["registered"] > 112 and free_ram < 5200:
        ceiling = 900 if free_ram >= 3900 else 720
    return min(p["scale"], p["max_edge"] / prepared.get("max_edge", source["max_edge"]),
               ceiling / prepared.get("short_edge", source["short_edge"]))

