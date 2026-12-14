"""Make a separate PLY for a local SpaceCam scene. Never modify its source."""
import argparse
import json
from pathlib import Path
import numpy as np
from reconstruction.track_filter import refine


def training_positions(dataset, run):
    data = json.loads((dataset/"transforms.json").read_text(encoding="utf-8"))
    t = json.loads((run/"dataparser_transforms.json").read_text(encoding="utf-8"))
    applied = np.eye(4)
    if "applied_transform" in data:
        applied[:3] = data["applied_transform"]
    transform = np.asarray(t["transform"]) @ np.linalg.inv(applied)
    ordered = sorted(data["frames"], key=lambda x: x["file_path"])
    matrices = np.asarray([frame["transform_matrix"] for frame in ordered])
    cameras = (transform @ matrices)[:, :3, 3] * t["scale"]
    # Same fraction split as this project's saved training config.
    idx = np.linspace(0, len(cameras)-1, int(np.ceil(len(cameras)*.90)), dtype=int)
    return cameras[idx]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--src", type=Path)
    parser.add_argument("--radius", type=float, default=.05)
    opt = parser.parse_args()
    if not 0 < opt.radius < 1:
        parser.error("Expected positive normalized radius below 1")
    output = opt.project/"output"
    path = training_positions(output/"dataset",output/"training/high/spacecam/splatfacto/run")
    refine(opt.src or opt.project/"model.ply", opt.out, path, opt.radius)
