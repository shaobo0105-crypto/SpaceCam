"""Run with .venv/Scripts/python.exe -m unittest scripts.test_quality"""
import json
import tempfile
import threading
import unittest
from pathlib import Path

from PIL import Image

from backend.store import Store
from reconstruction.frames import capture_gaps, select_frames


class QualityTests(unittest.TestCase):
    def test_consecutive_video_views(self):
        from reconstruction.worker import consecutive_views
        names = [f"frame-{i:04}.jpg" for i in (15, 11, 12, 2, 10, 9, 18)]
        self.assertEqual(consecutive_views(names), 4)
        self.assertEqual(consecutive_views([]), 0)
        self.assertEqual(consecutive_views([f"frame-{i:04}.jpg" for i in range(208, 234)]), 26)

    def test_budget(self):
        from reconstruction.quality import choose, OPTIONS, train_scale
        self.assertEqual(list(OPTIONS), ["reduced", "standard", "high", "ultra"])
        for key in OPTIONS:
            self.assertIn("显存", OPTIONS[key])
            self.assertIn("内存", OPTIONS[key])
        ram = dict(total=15587, free=4300)
        self.assertEqual(choose("ultra", dict(free=7900), ram), "high")
        self.assertEqual(choose("auto", dict(free=7900), ram), "high")
        self.assertEqual(choose("reduced", dict(free=7900), ram), "reduced")
        self.assertEqual(choose("high", dict(free=7900), dict(ram, free=2900)), "standard")
        self.assertEqual(choose("auto", dict(free=11000), dict(total=31000, free=9100)), "ultra")
        self.assertEqual(choose("auto", dict(free=None, total=512, shared=7500), ram), "minimum")
        self.assertIsNone(choose("high", dict(free=1000), ram))
        self.assertIsNone(choose("high", dict(free=7900), dict(ram, free=1100)))
        data = dict(profile="high",registered=244)
        for free, height in [(3550,720),(4200,900),(5300,1080)]:
            self.assertEqual(round(train_scale("high",data,free)*1080),height)


    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_windows_reader_releases_project(self):
        store = Store(self.root)
        pid = store.create("test")["id"]
        with (store.folder(pid) / "project.json").open("rb") as reader:
            timer = threading.Timer(0.13, reader.close)
            timer.start()
            try:
                store.update(pid, progress=44)
                self.assertTrue(reader.closed)
                self.assertEqual(store.read(pid)["progress"], 44)
            finally:
                timer.join()

    def test_motion_sampling(self):
        files = []
        for i in range(75):
            path = self.root / f"{i:03d}.png"
            image = Image.new("L", (128, 96))
            for x in range(i, i + 44, 5):
                image.paste(255, (x, 0, x + 2, 96))
            image.save(path)
            files.append(path)
        for limit in (1, 8, 17, 69, 75):
            chosen = select_frames(files, limit)
            self.assertEqual(len(chosen), limit)
            self.assertEqual(chosen, sorted(set(chosen)))
        self.assertEqual(len(select_frames([files[0]] * 15, 8)), 1)

    def test_video_time_not_frame_number(self):
        self.assertEqual(capture_gaps(self.root), [])
        (self.root / "selection.json").write_text(json.dumps(dict(
            seconds=12, fps=2, indices=list(range(1,25)))))
        frames = [{"file_path": f"images/frame-{i:04d}.jpg"} for i in [0,1,2,18,19,20,21]]
        frames.append({"file_path": "images/photo-0000.jpg"})
        (self.root / "transforms.json").write_text(json.dumps(dict(frames=frames)))
        self.assertEqual(capture_gaps(self.root), [[1.2, 9.2]])
