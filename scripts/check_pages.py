"""Check byte equality and lens calibration on a real local dataset before training."""
import os
from pathlib import Path
import sys
import tempfile

os.environ.update(TORCHDYNAMO_DISABLE="1", OMP_NUM_THREADS="2")
import torch
import yaml
from nerfstudio.scripts import train
from reconstruction.paged_cache import paged_train, FrameWindow


def main(path):
    cfg = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.Loader)
    dm_config = cfg.pipeline.datamanager
    dm_config.camera_res_scale_factor = 1.0
    manager = dm_config.setup(device="cpu", test_mode="test")
    count = min(17, len(manager.train_dataset))
    manager.train_dataset = FrameWindow(manager.train_dataset, 0, count)
    import copy
    original = copy.deepcopy(manager.train_dataset.cameras)
    load = type(manager)._load_images
    ref = load(manager, "train", "cpu")
    expected = manager.train_dataset.cameras
    manager.train_dataset.cameras = original
    with tempfile.TemporaryDirectory() as tmp:
        pages = paged_train(manager, load, tmp)
        try:
            assert len(pages) == len(ref)
            for key in ("fx", "fy", "cx", "cy", "width", "height", "camera_to_worlds"):
                assert torch.equal(getattr(manager.train_cameras, key), getattr(expected, key)), key
            for i in list(reversed(range(count))) + [0]:
                data = pages[i]
                assert data.keys() == ref[i].keys()
                for name, value in data.items():
                    if torch.is_tensor(value):
                        assert torch.equal(value, ref[i][name]), name
                    else:
                        assert value == ref[i][name]
        finally:
            pages.file.close()
        assert not list(Path(tmp).iterdir())
    print(f"PASS: {count} native frames, camera parameters, random access and cleanup")


if __name__ == "__main__":
    main(Path(sys.argv[1]))

