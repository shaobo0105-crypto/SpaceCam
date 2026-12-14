"""Select consistent video poses and triangulated structure before Splatfacto."""
import json
import math
from pathlib import Path
import struct

import numpy as np

if __package__:
    from .trajectory import connected_views, frame_number
else:
    from trajectory import connected_views, frame_number


def _points(path):
    # Stream tracks rather than holding an additional COLMAP model in RAM.
    record = struct.Struct("<Q3d3BdQ")
    with path.open("rb") as f:
        count, = struct.unpack("<Q", f.read(8))
        for _ in range(count):
            _, x, y, z, r, g, b, error, size = record.unpack(f.read(record.size))
            if size > 100000:
                raise ValueError("Invalid COLMAP track length")
            ids = [i for i, _ in struct.iter_unpack("<II", f.read(8*size))]
            if len(ids) != size:
                raise ValueError("Incomplete COLMAP point track")
            yield (x,y,z), (r,g,b), error, ids


def _has_baseline(xyz, centers, views, threshold):
    # A pair of distinct rays with measurable parallax, independent of scene units.
    first = centers[views[0]]
    u = [v-c for v,c in zip(xyz,first)]
    u2 = sum(x*x for x in u)
    if u2 < 1e-16:
        return False
    for i in views[1:]:
        v = [x-c for x,c in zip(xyz,centers[i])]
        v2 = sum(x*x for x in v)
        dot = sum(x*y for x,y in zip(u,v))
        if v2 > 1e-16 and dot*dot < threshold*u2*v2:
            return True
    return False


def _seed(model, dataset, frames, transform, split):
    # The PLY passed to Nerfstudio uses its axis convention, while COLMAP
    # point tracks and our parallax test live in the original coordinate frame.
    centers = {}
    names = {}
    for frame in frames:
        idx = frame["colmap_im_id"]
        center = np.asarray(frame["transform_matrix"])[:3,3]
        centers[idx] = (transform[:,:3].T @ (center - transform[:,3])).tolist()
        names[idx] = Path(frame["file_path"]).name
    xyz, rgb, observations = [], [], {name: [] for name in names.values()}
    strict = math.cos(math.radians(2.0)) ** 2
    total = 0
    errors, long_tracks = [], 0
    order = {f["colmap_im_id"]: frame_number(f) for f in frames}
    for point, color, error, ids in _points(model/"points3D.bin"):
        total += 1
        active = [i for i in dict.fromkeys(ids) if i in centers]
        if len(active) < 2 or not 0 <= error <= 3.0 or not all(map(math.isfinite, point)):
            continue
        anchor = (len(active) >= 3 and error <= 1.8 and
                  _has_baseline(point, centers, active, strict))
        if not anchor and (len(active) < 3 or error > 2.5):
            continue
        errors.append(error)
        if anchor:
            indices = [order[i] for i in active]
            if max(indices) - min(indices) > max(12, len(frames) * .15):
                long_tracks += 1
            for i in active:
                observations[names[i]].append(len(xyz))
        xyz.append(point)
        rgb.append(color)
    stats = dict(points=total, seeds=len(xyz), anchors=0, depth_views=0,
                 long_tracks=long_tracks, median_error=float(np.median(errors)) if errors else None)
    if len(xyz) < max(200, 5*len(frames)):
        if split:
            stats["insufficient"] = True
        stats["seeds"] = 0
        return stats
    coords = np.array(xyz) @ transform[:,:3].T + transform[:,3]
    with (dataset/"structure.ply").open("w", encoding="ascii", newline="\n") as out:
        out.write(f"ply\nformat ascii 1.0\nelement vertex {len(coords)}\n"
                  "property float x\nproperty float y\nproperty float z\n"
                  "property uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n")
        for (x,y,z), (r,g,b) in zip(coords,rgb):
            out.write(f"{x:.9g} {y:.9g} {z:.9g} {r} {g} {b}\n")
    arrays = {}
    for name, values in observations.items():
        if len(values) >= 32:
            indices = np.asarray(values, dtype=np.int32)
            if len(values) > 2048:
                indices = indices[np.linspace(0,len(values)-1,2048,dtype=int)]
            arrays[name] = indices
    if len(arrays) >= max(8, len(frames)//3):
        np.savez(dataset/"anchors.npz", **arrays, seed_count=np.array(len(coords)))
        stats.update(anchors=len(np.unique(np.concatenate(list(arrays.values())))), depth_views=len(arrays))
    return stats


def prepare_video(model, dataset, images):
    selection = dataset/"selection.json"
    if not selection.is_file():
        return
    path = dataset/"transforms.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    frames = data["frames"]
    if len(frames) < 8:
        return
    tracks = {}
    for frame in frames:
        ids = images[frame["colmap_im_id"]].point3D_ids
        tracks[frame_number(frame)] = set(ids[ids >= 0].tolist())
    selected, report = connected_views(frames, json.loads(selection.read_text()), tracks)
    del tracks
    chosen = {frame_number(f): f for f in frames}
    retained = [chosen[i] for i in selected]
    if len(retained) < 8:
        report["insufficient"] = True
    else:
        report.update(_seed(model, dataset, retained, np.asarray(data["applied_transform"]),
                            len(retained) != len(frames)))
    if not report.get("insufficient"):
        (dataset/"transforms.original.json").write_bytes(path.read_bytes())
        data["frames"] = retained
        if report["seeds"]:
            data["ply_file_path"] = "structure.ply"
        tmp = path.with_suffix(".pending")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    (dataset/"geometry.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"SPACECAM_GEOMETRY {report}", flush=True)

