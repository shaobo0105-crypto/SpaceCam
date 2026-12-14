"""Re-train an existing locally generated SpaceCam high run at a fixed resolution.
Run in .venv-engine with python -m scripts.compare_quality PROJECT_ID HEIGHT.
Only use with trusted local Nerfstudio configs. Results are isolated from projects/.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import time

from reconstruction.tools import BASE, nvidia_status
from reconstruction.quality import memory_status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project")
    parser.add_argument("height", type=int, choices=[540, 720, 1080])
    parser.add_argument("--paged", action="store_true")
    args = parser.parse_args()
    if len(args.project) != 32 or not all(c in "0123456789abcdef" for c in args.project):
        parser.error("Invalid project ID")
    root = BASE / "projects" / args.project
    state = json.loads((root / "project.json").read_text(encoding="utf-8"))
    assert state["status"] == "complete" and state["profile"] == "high"
    dataset = root / "output/dataset"
    meta = json.loads((root / "colmap/dataset.json").read_text(encoding="utf-8"))
    if meta["short_edge"] < args.height:
        parser.error("This comparison requires native resolution, not upscaling")
    original = root / "output/training/high/spacecam/splatfacto/run/config.yml"
    out = BASE / ".tools/quality" / args.project / str(args.height)
    if shutil.disk_usage(BASE).free < 6 * 1024**3:
        parser.error("Less than 6 GiB free on disk")
    if nvidia_status()["free"] < 6000 or memory_status()["free"] < 2300:
        parser.error("Wait for free VRAM and RAM")
    out.mkdir(parents=True, exist_ok=True)
    os.environ.update(CI="1", WANDB_MODE="disabled", CUDA_VISIBLE_DEVICES="0", OMP_NUM_THREADS="4",
                      TORCH_HOME=str(BASE / ".tools/torch-cache"), MKL_NUM_THREADS="4", OPENBLAS_NUM_THREADS="4")
    os.environ.pop("SPACECAM_PAGED_CACHE", None)
    if args.paged:
        os.environ["SPACECAM_PAGED_CACHE"] = str(out)
    start = time.monotonic()
    from reconstruction import engine_entry
    import torch
    import yaml
    from nerfstudio.scripts import train as ns_train
    config = yaml.load(original.read_text(encoding="utf-8"), Loader=yaml.Loader)
    assert config.method_name == "splatfacto" and config.max_num_iterations == 24000
    assert config.load_checkpoint is None and config.load_dir is None and config.load_config is None
    assert config.data.resolve() == dataset.resolve()
    config.output_dir = out
    config.pipeline.datamanager.camera_res_scale_factor = args.height / meta["short_edge"]
    assert config.get_base_dir().resolve().is_relative_to(out.resolve())
    if config.get_base_dir().exists():
        raise FileExistsError("Comparison already started, original artifacts retained")
    local = out / "experiment.yml"
    local.write_text(yaml.dump(config), encoding="utf-8")
    record = dict(short_edge=args.height, steps=config.max_num_iterations, paged=args.paged,
                  poses=hashlib.sha256((dataset / "transforms.json").read_bytes()).hexdigest())
    (out / "run.json").write_text(json.dumps(record, indent=2))
    engine_entry.train(["splatfacto", "--load-config", str(local)])
    record.update(seconds=time.monotonic()-start, peak_cuda_mib=torch.cuda.max_memory_allocated()/1048576)
    (out / "run.json").write_text(json.dumps(record, indent=2))
    print(record)


if __name__ == "__main__":
    main()

