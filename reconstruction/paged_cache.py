"""Bounded training cache for Nerfstudio 1.1.5 FullImageDatamanager.

Run the original undistortion on small slices and retain only metadata in RAM.
The temporary file is process-owned, including on Windows. It is never a checkpoint.
"""
import tempfile
from types import SimpleNamespace

import torch


class FrameWindow:
    def __init__(self, dataset, start, end):
        self.dataset = dataset
        self.start = start
        self.cameras = dataset.cameras[start:end]
        self.count = end - start

    def __len__(self):
        return self.count

    def get_data(self, idx, image_type):
        return self.dataset.get_data(self.start + idx, image_type=image_type)


class FramePages:
    def __init__(self, folder):
        self.file = tempfile.TemporaryFile(dir=folder, buffering=0)
        self.index = []

    def append(self, frame):
        fields = {}
        for name, value in frame.items():
            if torch.is_tensor(value):
                data = memoryview(value.contiguous().numpy()).cast("B")
                fields[name] = (self.file.tell(), value.shape, value.dtype)
                if self.file.write(data) != len(data):
                    raise OSError("训练缓存写入不完整，请检查磁盘空间。")
        self.index.append(({k: v for k, v in frame.items() if k not in fields}, fields))

    def __len__(self):
        return len(self.index)

    def __getitem__(self, idx):
        meta, fields = self.index[idx]
        frame = meta.copy()
        for name, (offset, shape, dtype) in fields.items():
            tensor = torch.empty(shape, dtype=dtype, device="cpu")
            data = memoryview(tensor.numpy()).cast("B")
            self.file.seek(offset)
            if self.file.readinto(data) != len(data):
                raise OSError("训练缓存读取不完整。")
            frame[name] = tensor
        return frame


def paged_train(manager, original, directory, chunk=8):
    dataset = manager.train_dataset
    pages = FramePages(directory)
    try:
        for start in range(0, len(dataset), chunk):
            end = min(start + chunk, len(dataset))
            window = FrameWindow(dataset, start, end)
            proxy = SimpleNamespace(config=manager.config, train_dataset=window, device=manager.device)
            batch = original(proxy, "train", "cpu")
            # Keep the intrinsics after distortion correction, even if the slice was copied.
            for field in ("fx", "fy", "cx", "cy", "width", "height"):
                getattr(dataset.cameras, field)[start:end].copy_(getattr(window.cameras, field))
            for frame in batch:
                pages.append(frame)
            del frame, batch
        manager.train_cameras = dataset.cameras
        print(f"SPACECAM_CACHE {len(pages)} frames, batch={chunk}, bytes={pages.file.tell()}", flush=True)
        return pages
    except BaseException:
        pages.file.close()
        raise


def install(directory):
    from nerfstudio.data.datamanagers.full_images_datamanager import FullImageDatamanager
    original = FullImageDatamanager._load_images

    def load(self, split, cache_images_device):
        if split == "train" and cache_images_device == "cpu" and self.config.cache_images_type == "uint8":
            return paged_train(self, original, directory)
        return original(self, split, cache_images_device)

    FullImageDatamanager._load_images = load

