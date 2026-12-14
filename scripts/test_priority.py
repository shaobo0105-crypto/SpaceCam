"""Policy, API and recovery tests. No project in the library is modified."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import HTTPException
from backend import main
from backend.store import Store
from reconstruction.quality import choose, priority_scales, PROFILES
from reconstruction.worker import Worker, ProcessError


class PriorityTests(unittest.TestCase):
    def test_pose_outlier_and_cut(self):
        from reconstruction.trajectory import analyze, check_video_poses
        frames = [{"file_path": f"images/frame-{n:04}.jpg",
                   "transform_matrix": [[1,0,0,n],[0,1,0,0],[0,0,1,0],[0,0,0,1]]} for n in range(80)]
        selection = {"indices": list(range(1,81)), "fps": 4}
        self.assertEqual(analyze(frames, selection), ([], []))
        for f in frames[25:]:
            f["transform_matrix"][0][3] += 100
        self.assertEqual(analyze(frames, selection), ([], [6.4]))
        frames[53]["transform_matrix"][0][3] += 100
        self.assertEqual(analyze(frames, selection), ([], [6.4, 13.4, 13.6]))
        frames[53]["transform_matrix"][0][2] = 1
        frames[53]["transform_matrix"][2][2] = 0
        self.assertEqual(analyze(frames, selection), ([53], [6.4]))
        data = self.store.folder(self.id)
        (data/"transforms.json").write_text(json.dumps({"frames":frames}))
        (data/"selection.json").write_text(json.dumps(selection))
        self.assertEqual(check_video_poses(data)["excluded_poses"], [53])
        self.assertEqual(len(json.loads((data/"transforms.original.json").read_text())["frames"]),80)
        self.assertEqual(len(json.loads((data/"transforms.json").read_text())["frames"]),79)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name))
        self.id = self.store.create("trial")["id"]
        self.store.update(self.id, status="ready", media=[{"name": "capture.mp4"}])
        self.worker = Worker(self.store)
        self.addCleanup(self.worker.close)
        self.gpu = dict(free=7150)
        self.ram = dict(total=15587, free=2800)
        self.prepared = dict(registered=198, frames=200, short_edge=1080, max_edge=1920, profile="high")

    def test_priority_keeps_hardware_limits(self):
        self.assertEqual(choose("high", self.gpu, self.ram), "standard")
        self.assertEqual(choose("high", self.gpu, self.ram, priority=True), "high")
        self.assertEqual(choose("high", dict(free=6000), self.ram, priority=True), "standard")
        self.assertNotEqual(choose("high", self.gpu, dict(self.ram, total=8500), priority=True), "high")
        self.assertEqual(choose("high", self.gpu, dict(self.ram, free=2200), priority=True), "reduced")

    def test_scales(self):
        self.assertEqual(priority_scales(self.prepared, 8<<30), [1, 900/1080, 720/1080])
        self.assertEqual(priority_scales(self.prepared, 4<<30), [])
        self.assertEqual(priority_scales(self.prepared, 5<<30), [720/1080])
        small = dict(self.prepared, short_edge=540, max_edge=960)
        self.assertEqual(priority_scales(small, 8<<30), [1.0])

    def test_priority_api_and_retry(self):
        request = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), app=Mock())
        with patch.object(main, "STORE", self.store), patch.object(main, "health", return_value=(True, "")), \
             patch.object(main, "gpu_status", return_value=self.gpu), patch.object(main, "engine_for", return_value="splatfacto") as engine:
            with self.assertRaises(HTTPException):
                main.reconstruct_project(self.id, request, "standard", True)
            engine.return_value = "brush"
            with self.assertRaises(HTTPException):
                main.reconstruct_project(self.id, request, "high", True)
            engine.return_value = "splatfacto"
            self.assertTrue(main.reconstruct_project(self.id, request, "high", True)["priority"])
            self.store.update(self.id, status="failed")
            self.assertTrue(main.reconstruct_project(self.id, request)["priority"])

    def test_wait_then_fallback(self):
        with patch("reconstruction.worker.memory_status", return_value=self.ram), \
             patch("reconstruction.worker.gpu_status", return_value=self.gpu), \
             patch.object(self.worker.stop, "wait", return_value=False) as wait:
            level = self.worker.wait_for_budget(self.id, "high", dict(free=5500), True)
            self.assertEqual(list(PROFILES)[level], "high")
            self.assertEqual(wait.call_count, 1)
        with patch("reconstruction.worker.memory_status", return_value=dict(self.ram, free=2100)), \
             patch("reconstruction.worker.gpu_status", return_value=self.gpu), \
             patch.object(self.worker.stop, "wait", return_value=False) as wait:
            level = self.worker.wait_for_budget(self.id, "high", self.gpu, True)
            self.assertEqual(list(PROFILES)[level], "reduced")
            self.assertEqual(wait.call_count, 12)

    def test_oom_ladder(self):
        root = self.store.folder(self.id)
        (root/"output/dataset").mkdir(parents=True)
        (root/"output/dataset/transforms.json").write_text("{}")
        (root/"colmap/dataset.json").write_text(json.dumps(self.prepared))
        self.worker.engine = "splatfacto"
        self.worker.wait_for_budget = Mock(return_value=1)
        oom = ProcessError(1, ["CUDA out of memory"])
        self.worker.train_export = Mock(side_effect=[oom, oom, oom, None])
        state = dict(self.store.read(self.id), priority=True, quality="high")
        with patch("reconstruction.worker.gpu_status", return_value=self.gpu), \
             patch("reconstruction.worker.shutil.disk_usage", return_value=SimpleNamespace(free=9<<30)):
            self.worker.reconstruct(state, root, list(PROFILES), 1, io.StringIO())
        calls = self.worker.train_export.call_args_list
        self.assertEqual([c.args[2] for c in calls], ["high", "high", "high", "standard"])
        self.assertEqual([c.kwargs.get("paged_scale") for c in calls], [1.0, 900/1080, 720/1080, None])

