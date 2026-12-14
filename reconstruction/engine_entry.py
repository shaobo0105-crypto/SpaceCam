"""Entry points for the isolated Windows Nerfstudio interpreter."""
import argparse
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("TORCHDYNAMO_DISABLE", "1")
os.environ.setdefault("WANDB_MODE", "disabled")


def verify():
    import torch
    import gsplat
    from gsplat.cuda._backend import _C
    from nerfstudio.scripts.train import entrypoint  # verify CLI dependencies

    if torch.version.cuda != "12.4" or not torch.cuda.is_available() or _C is None:
        raise RuntimeError("Expected Windows torch cu124 and the compiled gsplat extension.")
    dev = torch.device("cuda:0")
    mean = torch.tensor([[0.0, 0.0, 3.0]], device=dev, requires_grad=True)
    quat = torch.tensor([[1.0, 0.0, 0.0, 0.0]], device=dev)
    scale = torch.full((1, 3), 0.25, device=dev)
    k = torch.tensor([[[40.0, 0.0, 16.0], [0.0, 40.0, 16.0], [0.0, 0.0, 1.0]]], device=dev)
    image, _, _ = gsplat.rasterization(
        mean, quat, scale, torch.ones(1, device=dev), torch.ones((1, 3), device=dev),
        torch.eye(4, device=dev)[None], k, 32, 32,
    )
    image.sum().backward()
    if mean.grad is None or not torch.isfinite(mean.grad).all() or not image.max() > 0:
        raise RuntimeError("gsplat CUDA forward/backward validation failed.")
    print(json.dumps({"python": sys.executable, "gpu": torch.cuda.get_device_name(0),
                      "cuda": torch.version.cuda, "torch": torch.__version__, "gsplat": gsplat.__version__}))


def convert(args):
    from nerfstudio.data.utils.colmap_parsing_utils import read_images_binary
    from nerfstudio.process_data.colmap_utils import colmap_to_json

    parser = argparse.ArgumentParser()
    parser.add_argument("model", type=Path)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("minimum", type=int)
    parser.add_argument("--video-geometry", action="store_true")
    options = parser.parse_args(args)
    count = len(read_images_binary(options.model / "images.bin"))
    print(f"SPACECAM_REGISTERED {count}", flush=True)
    if count != options.minimum:
        raise ValueError(f"Expected {options.minimum} registered views, got {count}.")
    colmap_to_json(options.model, options.dataset)
    if options.video_geometry:
        if __package__:
            from .geometry import prepare_video
        else:
            from geometry import prepare_video
        prepare_video(options.model, options.dataset, read_images_binary(options.model / "images.bin"))


def estimate_focus(poses, index):
    import numpy as np

    origins = poses[:, :, 3]
    directions = -poses[:, :, 2]
    perpendicular = np.eye(3) - directions[:, :, None] * directions[:, None, :]
    system = perpendicular.mean(axis=0)
    if np.linalg.cond(system) > 80:
        return None
    focus = np.linalg.solve(system, (perpendicular @ origins[:, :, None]).mean(axis=0)).ravel()
    offsets = focus - origins
    distance = np.linalg.norm(offsets, axis=1)
    depth = (offsets * directions).sum(axis=1)
    aligned = (distance > 0) & (depth >= 0.96 * distance)
    if aligned[index] and aligned.mean() >= 0.7:
        return focus.tolist()
    return None


def save_view(config_path, target, track_source=None, subject_mode=None):
    import math
    import yaml

    # This configuration was written by our local Nerfstudio training process.
    config = yaml.load(Path(config_path).read_text(encoding="utf-8"), Loader=yaml.Loader)
    parser_config = config.pipeline.datamanager.dataparser
    parser_config.data = config.pipeline.datamanager.data or config.data
    parsed = parser_config.setup().get_dataparser_outputs(split="train")
    cameras = parsed.cameras
    index = len(cameras) // 3
    def viewpoint(i):
        pose = cameras.camera_to_worlds[i]
        return {
            "position": pose[:, 3].tolist(),
            "forward": (-pose[:, 2]).tolist(),
            "fov": math.degrees(2 * math.atan(cameras.height[i].item() / (2 * cameras.fy[i].item()))),
        }

    view = viewpoint(index)
    # Keep the first view stable and offer actual training poses for indoor navigation.
    count = min(12, len(cameras))
    if count > 1:
        view["views"] = [viewpoint(round(i * (len(cameras) - 1) / (count - 1))) for i in range(count)]
    if (focus := estimate_focus(cameras.camera_to_worlds.numpy(), index)) is not None:
        view["target"] = focus
    Path(target).write_text(json.dumps(view, allow_nan=False), encoding="utf-8")
    if track_source and subject_mode == "--subject" and view.get("target"):
        if __package__:
            from .subject import extract
        else:
            from subject import extract
        subject = extract(Path(track_source), Path(target).with_name("subject.ply"),
                          cameras.camera_to_worlds.numpy(), view["target"])
        if subject:
            view["subject"] = subject
            Path(target).write_text(json.dumps(view, allow_nan=False), encoding="utf-8")
    if track_source and not view.get("target"):
        if __package__:
            from .track_filter import refine, scene_radius, supported_surface
        else:
            from track_filter import refine, scene_radius, supported_surface
        positions = cameras.camera_to_worlds[:, :, 3].numpy()
        radius = scene_radius(positions)
        if radius:
            surface = supported_surface(Path(parser_config.data), parsed)
            refine(Path(track_source), Path(target).with_name("track.ply"), positions, radius, surface)


def train(args):
    if directory := os.environ.get("SPACECAM_PAGED_CACHE"):
        if __package__:
            from .paged_cache import install
        else:
            from paged_cache import install
        install(directory)
    from nerfstudio.engine.trainer import Trainer
    from nerfstudio.models.splatfacto import SplatfactoModel
    from nerfstudio.scripts.train import entrypoint

    iteration = Trainer.train_iteration
    save_checkpoint = Trainer.save_checkpoint
    load_state_dict = SplatfactoModel.load_state_dict

    def save_atomic(self, step):
        final = self.checkpoint_dir
        final.mkdir(parents=True, exist_ok=True)
        self.checkpoint_dir = final.with_name(final.name + ".pending")
        try:
            save_checkpoint(self, step)
            name = f"step-{step:09d}.ckpt"
            os.replace(self.checkpoint_dir / name, final / name)
            self.checkpoint_dir.rmdir()
        finally:
            self.checkpoint_dir = final
        for stale in sorted(final.glob("step-*.ckpt"))[:-2]:
            stale.unlink()

    def restore_parameters(self, *params, **kwargs):
        # Splatfacto 1.1.5 resizes its Parameter objects during restore.
        # Keep the identities already bound to Trainer's optimizers.
        original = dict(self.gauss_params.items())
        result = load_state_dict(self, *params, **kwargs)
        for name, parameter in original.items():
            parameter.data = self.gauss_params[name].data
            self.gauss_params[name] = parameter
        return result

    Trainer.save_checkpoint = save_atomic
    SplatfactoModel.load_state_dict = restore_parameters

    anchors = os.environ.get("SPACECAM_ANCHORS")
    def train_iteration(self, step):
        nonlocal anchors
        if anchors:
            if __package__:
                from .structure_loss import attach
            else:
                from structure_loss import attach
            attach(self.pipeline, anchors)
            anchors = None
        result = iteration(self, step)
        if step % 25 == 0:
            print(f"SPACECAM_STEP {step + 1}", flush=True)
        return result

    Trainer.train_iteration = train_iteration
    sys.argv = [sys.argv[0], *args]
    entrypoint()


if __name__ == "__main__":
    mode, *args = sys.argv[1:]
    if mode == "verify":
        verify()
    elif mode == "convert":
        convert(args)
    elif mode == "view":
        save_view(*args)
    elif mode == "train":
        train(args)
    elif mode == "export":
        from nerfstudio.scripts.exporter import entrypoint

        sys.argv = [sys.argv[0], *args]
        entrypoint()
    else:
        raise SystemExit(f"Unknown operation: {mode}")
