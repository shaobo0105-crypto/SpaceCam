"""Optional supervision from measured COLMAP landmarks in the training views."""
from pathlib import Path

import numpy as np
import torch


def depth_penalty(depth, alpha, xyz, pose, intrinsics, downscale):
    """Use the same OpenGL camera convention and pixel grid as Splatfacto.

    Relative residuals keep the weight independent of the scene's scale.
    Landmarks behind the camera, outside the crop, or on unfilled pixels
    contribute nothing. Saturation bounds the influence of bad associations.
    """
    h, w = depth.shape[:2]
    with torch.no_grad():
        local = (xyz - pose[:,3]) @ pose[:,:3]
        z = -local[:,2]
        fx,fy = intrinsics[0,0],intrinsics[1,1]
        cx,cy = intrinsics[0,2],intrinsics[1,2]
        x = torch.floor((fx*local[:,0]/z.clamp_min(.01)+cx)/downscale).long()
        y = torch.floor((cy-fy*local[:,1]/z.clamp_min(.01))/downscale).long()
        inside = (z > .01) & (x >= 0) & (x < w) & (y >= 0) & (y < h)
        x, y = x.clamp(0,w-1), y.clamp(0,h-1)
        valid = inside & (alpha[y,x,0] > .45)
    relative = depth[y,x,0]/z.clamp_min(.01) - 1
    # Geman-McClure penalty, with extra attenuation near zero support.
    sq = torch.where(valid, relative, 0.).square()
    return (sq/(sq+.15**2)).sum()/valid.sum().clamp_min(32)


def attach(pipeline, path):
    """Bind immutable anchors by filename to this run's actual train split."""
    manager, model = pipeline.datamanager, pipeline.model
    seeds = manager.train_dataparser_outputs.metadata.get("points3D_xyz")
    if seeds is None or model.config.camera_optimizer.mode != "off":
        print("SPACECAM_DEPTH skipped: incompatible seed or pose configuration")
        return
    anchors = {}
    with np.load(path, allow_pickle=False) as rows:
        if int(rows["seed_count"]) != len(seeds):
            print("SPACECAM_DEPTH skipped: unexpected seed count")
            return
        for i, filename in enumerate(manager.train_dataset.image_filenames):
            key = Path(filename).name
            if key in rows:
                indices = torch.as_tensor(rows[key], dtype=torch.long)
                anchors[i] = seeds.detach().cpu()[indices].to(model.device)
    if not anchors:
        return
    print(f"SPACECAM_DEPTH active: {len(anchors)} training views", flush=True)
    original_outputs, original_loss = model.get_outputs, model.get_loss_dict

    def outputs(camera):
        index = (camera.metadata or {}).get("cam_idx")
        points = anchors.get(index) if model.training else None
        if points is None:
            return original_outputs(camera)
        downscale = model._get_downscale_factor()
        k = camera.get_intrinsics_matrices()[0]
        previous = model.config.output_depth_during_training
        try:
            model.config.output_depth_during_training = True
            output = original_outputs(camera)
        finally:
            model.config.output_depth_during_training = previous
        output["structure_loss"] = .035 * depth_penalty(
            output["depth"], output["accumulation"], points,
            camera.camera_to_worlds[0], k, downscale)
        return output

    def loss(outputs, batch, metrics_dict=None):
        result = original_loss(outputs, batch, metrics_dict)
        if "structure_loss" in outputs:
            result["structure_loss"] = outputs["structure_loss"]
        return result

    model.get_outputs, model.get_loss_dict = outputs, loss

