"""Conservative continuity checks for a single, timestamped video."""
import json
import math
from pathlib import Path
from statistics import median


def _samples(frames, selection):
    def sample(frame):
        idx = frame_number(frame)
        time = (selection["indices"][idx] - .5) / selection["fps"]
        m = frame["transform_matrix"]
        return time, idx, [row[3] for row in m[:3]], [row[2] for row in m[:3]]

    return sorted(sample(f) for f in frames)


def frame_number(frame):
    return int(Path(frame["file_path"]).stem.removeprefix("frame-"))


def _jumps(seq):
    if len(seq) < 16:
        return [], []
    delta = [b[0]-a[0] for a,b in zip(seq,seq[1:])]
    if min(delta) <= 0:
        return [], []
    dist = [math.dist(a[2],b[2]) for a,b in zip(seq,seq[1:])]
    step = median(dist)
    speed = median(d / t for d,t in zip(dist,delta))
    if step < 1e-8:
        return [], []
    # A large gap alone can be a cut or a real movement. Keep both sides.
    jumps = {i for i, d in enumerate(dist)
             if d > max(12 * step, 8 * delta[i] * speed) and delta[i] < 1.0}
    isolated = []
    for i in sorted(jumps):
        if i-1 not in jumps or i-2 in jumps or i+1 in jumps:
            continue
        a,b,c = seq[i-1:i+2]
        if (math.dist(a[2],c[2]) < 4 * step and math.dist(a[3],c[3]) < .18
                and min(math.dist(a[3],b[3]), math.dist(b[3],c[3])) > .35):
            isolated.append(b[1])
    if len(isolated) > max(1, len(seq)//50):
        isolated = []
    breaks = [i+1 for i in sorted(jumps)
              if seq[i][1] not in isolated and seq[i+1][1] not in isolated]
    return isolated, breaks


def analyze(frames, selection):
    seq = _samples(frames, selection)
    isolated, breaks = _jumps(seq)
    return isolated, [round(seq[i][0], 1) for i in breaks]


def connected_views(frames, selection, tracks):
    """Only split a temporal jump when nearby views cannot corroborate it.

    tracks maps frame numbers to sets of triangulated COLMAP point IDs.
    A long sampling gap alone doesn't establish a cut.
    """
    seq = _samples(frames, selection)
    isolated, _ = _jumps(seq)
    seq = [s for s in seq if s[1] not in isolated]
    _, jumps = _jumps(seq)
    steps = [math.dist(a[2], b[2]) for a,b in zip(seq,seq[1:])]
    typical = median(steps) if steps else 0
    cuts, evidence = [], []
    for i, (a, b) in enumerate(zip(seq,seq[1:]), 1):
        # Include long sampling gaps and changes in viewing direction. An
        # ordinary pan with overlapping views must remain connected.
        if (i not in jumps and math.dist(a[3], b[3]) < .85 and
                not (typical > 1e-8 and steps[i-1] > 15 * typical)):
            continue
        left, right = tracks[a[1]], tracks[b[1]]
        direct = len(left & right)
        before = set().union(*(tracks[s[1]] for s in seq[max(0,i-3):i]))
        after = set().union(*(tracks[s[1]] for s in seq[i:i+3]))
        shared = len(before & after)
        connected = (direct >= max(12, .025 * min(len(left), len(right))) or
                     shared >= max(32, .025 * min(len(before), len(after))))
        evidence.append(dict(at=round(b[0],1), direct=direct, shared=shared, split=not connected))
        if not connected:
            cuts.append(i)
    bounds = [0, *cuts, len(seq)]
    parts = [seq[a:b] for a,b in zip(bounds,bounds[1:])]

    def strength(part):
        common = [len(tracks[a[1]] & tracks[b[1]]) for a,b in zip(part,part[1:])]
        # Reward length and repeated support. Cap the bonus for rich textures.
        return sum(min(1, n/40) for n in common), len(part), sum(min(n,500) for n in common)

    eligible = [part for part in parts if len(part) >= 8]
    chosen = max(eligible or parts, key=strength)
    report = dict(excluded_poses=isolated, pose_breaks=[e["at"] for e in evidence],
                  links=evidence, segments=len(parts), usable=len(chosen),
                  interval=[round(chosen[0][0],1), round(chosen[-1][0],1)])
    return [s[1] for s in chosen], report


def check_video_poses(dataset):
    selection = dataset / "selection.json"
    path = dataset / "transforms.json"
    if not selection.is_file() or not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    isolated, breaks = analyze(data["frames"], json.loads(selection.read_text(encoding="utf-8")))
    if isolated:
        # Preserve COLMAP and the original camera list. Only filter NS inputs
        # before the first training run; never change the split on resume.
        backup = dataset / "transforms.original.json"
        backup.write_bytes(path.read_bytes())
        data["frames"] = [f for f in data["frames"]
                          if int(Path(f["file_path"]).stem.removeprefix("frame-")) not in isolated]
        tmp = path.with_suffix(".pending")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    return dict(excluded_poses=isolated, pose_breaks=breaks)

