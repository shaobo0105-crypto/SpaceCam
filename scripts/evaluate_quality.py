"""Render the same held-out views at native resolution, irrespective of train scale.
Run in .venv-engine, only with your own local training configs.
"""
import argparse
import hashlib
import json
import os
import statistics
from pathlib import Path

from reconstruction.tools import BASE


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project")
    parser.add_argument("height", type=int, choices=[540, 720, 1080])
    parser.add_argument("--original", action="store_true")
    parser.add_argument("--track-ply", type=Path)
    args = parser.parse_args()
    if len(args.project) != 32 or not all(c in "0123456789abcdef" for c in args.project):
        parser.error("Invalid project ID")
    os.environ.update(CI="1", TORCHDYNAMO_DISABLE="1", WANDB_MODE="disabled", CUDA_VISIBLE_DEVICES="0",
                      TORCH_HOME=str(BASE / ".tools/torch-cache"), OMP_NUM_THREADS="4")
    import torch
    from PIL import Image
    from nerfstudio.utils.eval_utils import eval_setup
    from pytorch_msssim import ssim

    root = BASE / "projects" / args.project
    work = BASE / ".tools/quality" / args.project
    run = root / "output/training/high" if args.original else work / str(args.height)
    out = work / "report"
    out.mkdir(exist_ok=True, parents=True)
    meta = json.loads((root / "colmap/dataset.json").read_text(encoding="utf-8"))

    def native(config):
        dm = config.pipeline.datamanager
        assert round(dm.camera_res_scale_factor * meta["short_edge"]) == args.height
        assert dm.data.resolve() == (root / "output/dataset").resolve()
        dm.camera_res_scale_factor = 1.0
        return config

    _, pipeline, ckpt, step = eval_setup(run / "spacecam/splatfacto/run/config.yml",
                                         test_mode="test", update_config_callback=native)
    assert step == 23999
    dm = pipeline.datamanager
    test = dm.eval_dataset.image_filenames
    assert set(test).isdisjoint(dm.train_dataset.image_filenames)
    cached = dm.cached_eval
    tag = str(args.height)
    if args.track_ply:
        from reconstruction.track_filter import read_ply
        _, fields, pts = read_ply(args.track_ply)
        def data(name, count):
            start = fields.index(name)
            return torch.from_numpy(pts[:,start:start+count].copy()).to("cuda")
        n = len(pts)
        sh = pipeline.model.features_rest.shape[1]
        params = {"means": data(b"x", 3), "opacities": data(b"opacity", 1),
                  "scales": data(b"scale_0", 3), "quats": data(b"rot_0", 4),
                  "features_dc": data(b"f_dc_0", 3),
                  "features_rest": data(b"f_rest_0", sh*3).view(n,3,sh).transpose(1,2).contiguous()}
        for k, v in params.items():
            assert v.shape[1:] == pipeline.model.gauss_params[k].shape[1:]
            pipeline.model.gauss_params[k] = torch.nn.Parameter(v, requires_grad=False)
        tag += "-track"
    else:
        # Match the local exporter opacity cutoff, for a like-for-like PLY comparison.
        with torch.no_grad():
            keep = pipeline.model.opacities.flatten() >= -5.5373
            for k in list(pipeline.model.gauss_params.keys()):
                val = pipeline.model.gauss_params[k][keep].contiguous()
                pipeline.model.gauss_params[k] = torch.nn.Parameter(val, requires_grad=False)
    rows = []
    with torch.no_grad():
        for i, (name, batch) in enumerate(zip(test, cached, strict=True)):
            camera = dm.eval_dataset.cameras[i:i+1]
            gt = batch["image"][..., :3].to("cuda", dtype=torch.float32) / 255
            rgb = pipeline.model.get_outputs_for_camera(camera)["rgb"].clamp(0, 1)
            assert rgb.shape == gt.shape
            psnr = float(-10 * torch.log10((gt-rgb).square().mean()))
            score = float(ssim(gt.permute(2,0,1)[None], rgb.permute(2,0,1)[None], data_range=1.0))
            # Adjacent-pixel gradient discrepancy, in intensity levels, lower is better.
            err = gt - rgb
            gradient = float((err.diff(dim=0).abs().mean() + err.diff(dim=1).abs().mean()) * 127.5)
            row = dict(frame=name.name, psnr=psnr, ssim=score, gradient=gradient,
                       reference=hashlib.sha256(batch["image"].numpy().tobytes()).hexdigest())
            rows.append(row)
            for label, tensor in (("ref", gt), (tag, rgb)):
                path = out / f"{label}-{i}.png"
                pixels = (tensor * 255).round().byte().cpu().numpy()
                Image.fromarray(pixels).save(path, compress_level=1)
    metrics = {key: statistics.mean(row[key] for row in rows) for key in ("psnr", "ssim", "gradient")}
    result = dict(checkpoint=ckpt.name, train=len(dm.train_dataset), test=len(test), height=args.height, tag=tag,
                  gaussians=int(pipeline.model.means.shape[0]), metrics=metrics, frames=rows)
    (out / f"{tag}.json").write_text(json.dumps(result, indent=2, allow_nan=False))
    print(tag, len(test), result["gaussians"], metrics)


if __name__ == "__main__":
    main()

