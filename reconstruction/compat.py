"""Windows hardware adapter inventory and a COLMAP -> Brush training path."""
import ctypes as c
import json
import math
import os
from pathlib import Path
import threading
import re
import struct
from uuid import UUID


def graphics():
    # DXGI_ADAPTER_DESC1 uses SIZE_T for memory, including cards above 4 GiB.
    class Desc(c.Structure):
        _fields_ = [("name", c.c_wchar * 128), ("ids", c.c_uint32 * 4), ("dedicated", c.c_size_t),
                    ("system", c.c_size_t), ("shared", c.c_size_t), ("luid", c.c_byte * 8), ("flags", c.c_uint32)]

    def call(obj, slot, *args):
        addr = c.cast(obj, c.POINTER(c.POINTER(c.c_void_p)))[0][slot]
        return c.WINFUNCTYPE(c.c_long, c.c_void_p, *args)(addr)

    factory = c.c_void_p()
    iid = UUID("770aae78-f26f-4dba-a829-253c83d1b387").bytes_le
    if c.windll.dxgi.CreateDXGIFactory1(iid, c.byref(factory)) != 0:
        return []
    cards = []
    try:
        for i in range(32):
            adapter = c.c_void_p()
            if call(factory, 12, c.c_uint, c.c_void_p)(factory, i, c.byref(adapter)) != 0:
                break
            try:
                desc = Desc()
                if call(adapter, 10, c.c_void_p)(adapter, c.byref(desc)) == 0 and not desc.flags & 2:
                    cards.append(dict(name=desc.name, dedicated=desc.dedicated >> 20, shared=desc.shared >> 20))
            finally:
                call(adapter, 2)(adapter)
    finally:
        call(factory, 2)(factory)
    return cards


def poses(path):
    # COLMAP stores the world-to-camera transformation. Invert it to place the viewer.
    frames = []
    with path.open("rb") as f:
        count, = struct.unpack("<Q", f.read(8))
        for _ in range(count):
            _, w,x,y,z,tx,ty,tz,_ = struct.unpack("<i7di", f.read(64))
            name = bytearray()
            while (ch := f.read(1)) != b"\0":
                if not ch or len(name) >= 4096:
                    raise ValueError("COLMAP 机位文件损坏")
                name.extend(ch)
            tracks, = struct.unpack("<Q", f.read(8))
            f.seek(24 * tracks, 1)
            right = [1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)]
            down = [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)]
            forward = [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)]
            pos = [-tx*a-ty*b-tz*d for a,b,d in zip(right,down,forward)]
            frames.append((bytes(name).decode(), dict(position=pos, forward=forward, fov=55), down))
    return sorted(frames)


def prepare_brush(model, dataset, root, edge, run, colmap):
    source = dataset.relative_to(root)
    run([colmap, "image_undistorter", "--image_path", source/"images", "--input_path",
         model.relative_to(root), "--output_path", source/"brush", "--max_image_size", str(edge)])
    frames = poses(dataset/"brush/sparse/images.bin")
    if not frames:
        raise ValueError("未找到有效相机。")
    up = [-sum(axis)/len(frames) for axis in zip(*(item[2] for item in frames))]
    if math.hypot(*up) < 0.1:
        up = [-v for v in frames[0][2]]
    n = min(len(frames), 12)
    views = [frames[round(i*(len(frames)-1)/max(1,n-1))][1] for i in range(n)]
    (dataset/"brush-view.json").write_text(json.dumps(dict(views[0], views=views, up=up), allow_nan=False))
    (dataset/"brush-frames.json").write_text(json.dumps({"frames":[{"file_path":v[0]} for v in frames]}))
    return len(frames)


def train_brush(root, dataset, level, prepared, run, update, exe, profile, scale, validate):
    steps = profile["steps"]
    edge = round(scale * prepared["max_edge"])
    limit = dict(ultra=1600000, high=950000, standard=550000, reduced=260000, minimum=120000)[level]
    out = root / "output" / "brush-export"
    out.mkdir(exist_ok=True, parents=True)
    for previous in out.glob("part_*.ply"):
        previous.unlink()
    update("training", 55, "Brush 正在初始化图形设备并训练", profile=level,
           training_note=f"实际精度 · {profile['label']} · 长边上限 {edge}px · {steps} 步")
    interval = steps // 10
    stop = threading.Event()
    def watch():
        last = 0
        while not stop.wait(2):
            files = sorted((f for f in out.glob("part_*.ply") if f.stem[5:].isdigit()),
                           key=lambda f: int(f.stem[5:]))
            if files and (match := re.fullmatch(r"part_(\d+)", files[-1].stem)):
                step = min(steps, int(match[1]))
                if step > last:
                    update("training", 55 + round(39*step/steps), f"Brush · {step} / {steps} 步")
                    last = step
                for f in files[:-2]:
                    try:
                        f.unlink()
                    except OSError:
                        pass
    monitor = threading.Thread(target=watch, daemon=True)
    monitor.start()
    try:
        run([exe, dataset/"brush", "--total-steps", steps, "--max-splats", limit, "--max-resolution", edge,
             "--sh-degree", profile["sh_degree"], "--export-every", interval, "--export-path", out,
             "--export-name", "part_{iter}.ply"])
    finally:
        stop.set()
        monitor.join()
    target = out / f"part_{steps}.ply"
    update("exporting", 96, "正在校验 Brush 导出的 PLY")
    if not target.exists():
        raise ValueError("Brush 未生成 PLY，请检查图形驱动与重建日志。")
    count = validate(target)
    size = target.stat().st_size
    (root/"view.json").write_bytes((dataset/"brush-view.json").read_bytes())
    os.replace(target, root/"model.ply")
    for stale in out.glob("part_*.ply"):
        stale.unlink(missing_ok=True)
    update("complete", 100, "Brush 局部重建完成。" if prepared.get("partial") else "Brush 重建完成。",
           error=None, model_bytes=size, gaussians=count)


