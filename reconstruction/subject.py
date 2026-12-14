"""Optional tabletop orbit extraction in Nerfstudio's normalized Z-up frame."""
import numpy as np
from scipy import ndimage

if __package__:
    from .track_filter import read_ply
else:
    from track_filter import read_ply


def orbit_scale(poses, focus):
    if len(poses) < 32 or not np.isfinite(poses).all() or not np.isfinite(focus).all():
        return None
    rays = poses[:, :, 3] - focus
    lengths = np.linalg.norm(rays, axis=1)
    horizontal = np.linalg.norm(rays[:, :2], axis=1)
    valid = ((horizontal > .45 * lengths) &
             ((rays * poses[:, :, 2]).sum(1) > .94 * lengths))
    if valid.mean() < .7:
        return None
    angles = np.arctan2(rays[valid, 1], rays[valid, 0])
    if np.count_nonzero(np.histogram(angles, 12, (-np.pi, np.pi))[0] >= 2) < 9:
        return None
    scale = np.median(horizontal[valid])
    if scale > 1e-5 and np.percentile(horizontal[valid], 10) > .45 * scale:
        return scale


def support_plane(xyz, radius):
    # Estimate the table away from the object. Trim clutter and reflections.
    ring = xyz[(radius > .23) & (radius < .46) & (xyz[:, 2] < -.07) & (xyz[:, 2] > -1.1)]
    if len(ring) < 400:
        return None
    ring = ring[::max(1, len(ring)//50000)]
    bins, edges = np.histogram(ring[:, 2], 100, (-1.1, -.07))
    peak = bins.argmax()
    plane = np.array([0., 0., edges[peak] + .005])
    A = np.column_stack((ring[:, :2], np.ones(len(ring))))
    for limit in [.065, .045, .03, .02, .015, .012]:
        near = np.abs(A @ plane - ring[:, 2]) < limit
        if near.sum() < max(200, .17 * len(ring)):
            return None
        plane = np.linalg.lstsq(A[near], ring[near, 2], rcond=None)[0]
    angles = np.arctan2(ring[near, 1], ring[near, 0])
    if (np.linalg.norm(plane[:2]) < .25 and plane[2] < -.065 and
            np.count_nonzero(np.histogram(angles, 12, (-np.pi, np.pi))[0] >= 8) >= 7):
        return plane


def segment(points, poses, focus):
    focus = np.asarray(focus)
    scale = orbit_scale(poses, focus)
    if scale is None or len(points) > 3000000:
        return None
    xyz = (points[:, :3] - focus) / scale
    radius = np.linalg.norm(xyz[:, :2], axis=1)
    plane = support_plane(xyz, radius)
    if plane is None:
        return None
    height = xyz[:, 2] - xyz[:, :2] @ plane[:2] - plane[2]
    # Find connected surfaces above the table before growing the contact area.
    core = np.flatnonzero((radius < .46) & (height > .045) & (height < 1.65))
    if len(core) < 1200:
        return None
    cells = np.floor(np.c_[xyz[core, :2] + .47, height[core]] / .015).astype(int)
    grid = np.zeros((64, 64, 112), dtype=np.int32)
    np.add.at(grid, tuple(cells.T), 1)
    links = np.ones((3, 3, 3), bool)
    labels, _ = ndimage.label(ndimage.binary_dilation(grid >= 2, links), links)
    groups = labels[tuple(cells.T)]
    sizes = np.bincount(groups, minlength=2)
    sizes[0] = 0
    best = sizes.argmax()
    if sizes[best] < max(1000, .60 * len(core)):
        return None
    body = core[groups == best]
    top = np.quantile(height[body], .999)
    width = np.quantile(radius[body], .995)
    if not (.15 < top < 1.6 and .05 < width < .39 and
            .15 * top < -plane[2] < .85 * top and
            np.quantile(height[body], .01) < .11 and
            np.median(radius[body]) < .24):
        return None
    # Restrict the thin band at the bottom to the footprint of the lower surface.
    bottom = body[height[body] < min(.22 * top, .17)]
    if len(bottom) < 80:
        return None
    foot = np.median(xyz[bottom, :2], axis=0)
    spread = np.quantile(np.linalg.norm(xyz[bottom, :2] - foot, axis=1), .99)
    limit = min(spread * 1.13, width)
    contact = np.flatnonzero((height > .004) & (height <= .045) &
                            (np.linalg.norm(xyz[:, :2] - foot, axis=1) < limit))
    keep = np.sort(np.r_[body, contact])
    if len(keep) > .85 * len(points):
        return None
    return keep, np.r_[-plane[:2], 1.]


def subject_view(points, poses, normal):
    up = normal / np.linalg.norm(normal)
    low, high = np.quantile(points, [.001, .999], axis=0)
    center = (low + high) / 2
    radius = np.quantile(np.linalg.norm(points - center, axis=1), .999)
    direction = poses[:, :, 3] - center
    direction /= np.maximum(np.linalg.norm(direction, axis=1, keepdims=True), 1e-8)
    # Prefer an extensively photographed side, with a small downward tilt.
    horizontal = direction - np.outer(direction @ up, up)
    horizontal /= np.maximum(np.linalg.norm(horizontal, axis=1, keepdims=True), 1e-8)
    weight = np.exp(-((direction @ up - .12) / .3)**2)
    direction = horizontal[np.argmax(np.exp(10 * (horizontal @ horizontal.T - 1)) @ weight)] + .12 * up
    direction /= np.linalg.norm(direction)
    return dict(target=center.tolist(), forward=(-direction).tolist(), up=up.tolist(),
                position=(center + 4 * radius * direction).tolist(), fov=34, radius=float(radius))


def extract(source, output, poses, focus):
    header, fields, data = read_ply(source)
    result = segment(data, poses, focus)
    if result is None:
        return None
    keep, normal = result
    view = subject_view(data[keep, :3], poses, normal)
    with output.open("wb") as file:
        for line in header:
            file.write(f"element vertex {len(keep)}\n".encode() if line.startswith(b"element vertex ") else line)
        for offset in range(0, len(keep), 32768):
            file.write(data[keep[offset:offset+32768]].tobytes())
    return view

