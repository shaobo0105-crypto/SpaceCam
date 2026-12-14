"""Non-destructive experimental suppression of near-camera floaters."""
import numpy as np
from scipy.spatial import cKDTree


def scene_radius(positions):
    """Use the robust extent of the camera path in normalized scene coordinates."""
    if len(positions) < 48 or not np.isfinite(positions).all():
        return None
    offsets = positions - np.median(positions, axis=0)
    radius = float(np.quantile(np.linalg.norm(offsets, axis=1), .85))
    if radius < .15:
        return None
    return min(.08, .06 * radius)


def read_ply(file):
    with file.open("rb") as fp:
        header = []
        while fp.tell() < 32768:
            raw = fp.readline(4096)
            if not raw:
                raise ValueError("Invalid PLY header")
            header.append(raw)
            if raw.strip() == b"end_header":
                break
        if b"format binary_little_endian 1.0" not in [line.strip() for line in header]:
            raise ValueError("Expected a local Splatfacto export")
        fields = [s.split()[2] for s in header if s.startswith(b"property ")]
        if fields[:3] != [b"x", b"y", b"z"] or any(line.split()[1] not in (b"float",b"float32")
                 for line in header if line.startswith(b"property ")):
            raise ValueError("Unsupported vertex properties")
        count = int(next(line.split()[2] for line in header if line.startswith(b"element vertex ")))
        values = np.memmap(file, mode="r", offset=fp.tell(), dtype="<f4").reshape(count, len(fields))
        return header, fields, values


def supported_surface(dataset, outputs):
    """Recover the same normalized, well-triangulated landmarks used in training."""
    path = dataset / "anchors.npz"
    seeds = outputs.metadata.get("points3D_xyz")
    if not path.is_file() or seeds is None:
        return None
    with np.load(path, allow_pickle=False) as rows:
        if int(rows["seed_count"]) != len(seeds):
            return None
        indices = [rows[image.name] for image in outputs.image_filenames if image.name in rows]
        if not indices:
            return None
        return seeds.detach().cpu().numpy()[np.unique(np.concatenate(indices))]


def attenuation(points, cameras, radius, surface=None):
    dist = cKDTree(cameras).query(points[:, :3])[0]
    # Full rejection only inside the inner radius. Apply a smooth opacity taper.
    amount = np.clip((dist/radius - 0.65)/0.65, 0, 1)
    amount = amount**2 * (3 - 2 * amount)
    if surface is not None and len(surface) >= 3:
        # Protect a neighborhood only when several measured landmarks agree.
        # A lone erroneous match must not shield a floating cluster.
        candidates = np.flatnonzero(amount < 1)
        tree = cKDTree(surface)
        for start in range(0, len(candidates), 32768):
            idx = candidates[start:start+32768]
            distance = tree.query(points[idx,:3], k=3)[0][:,2]
            support = np.clip((.22 - distance / radius) / .14, 0, 1)
            amount[idx] = np.maximum(amount[idx], support**2 * (3 - 2 * support))
    return amount


def refine(src, out, cameras, radius, surface=None):
    header, fields, points = read_ply(src)
    amount = attenuation(points, cameras, radius, surface)
    alpha = fields.index(b"opacity")
    opacity = amount / (1 + np.exp(-np.clip(points[:,alpha],-80,80)))
    keep = (amount == 1) | (opacity > 1/255)
    n = int(keep.sum())
    if n < .52 * len(points):
        raise ValueError("Excessive removal, check camera scale")
    out.parent.mkdir(parents=True,exist_ok=True)
    with out.open("xb") as fp:
        for line in header:
            if line.startswith(b"element vertex "):
                line = f"element vertex {n}\n".encode()
            fp.write(line)
        for start in range(0, len(points), 16384):
            s = slice(start,start+16384)
            part = points[s][keep[s]]
            fade = amount[s][keep[s]] < 1
            a = opacity[s][keep[s]][fade]
            part[fade,alpha] = np.log(a/(1-a))
            part.tofile(fp)
    print(f"{len(points)} -> {n} kept, radius={radius:.5f}, {out}")



