"""Run with the SpaceCam server interpreter."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from reconstruction.calibration import prefer
from reconstruction.worker import Worker


class CalibrationTests(unittest.TestCase):
    def test_reject_regressions(self):
        base = dict(usable=180, segments=1, excluded_poses=[], anchors=900, seeds=1100,
                    depth_views=180, long_tracks=65, median_error=.9)
        good = dict(base, long_tracks=200)
        self.assertTrue(prefer(base, good))
        self.assertFalse(prefer(base, base))
        for item in [dict(usable=179), dict(segments=2), dict(anchors=200), dict(seeds=0),
                     dict(depth_views=0), dict(excluded_poses=[1]), dict(median_error=1.2),
                     dict(insufficient=True)]:
            self.assertFalse(prefer(base, dict(good, **item)))

    def test_high_resolution_resume(self):
        worker = Worker(None)
        worker.engine = "splatfacto"
        self.addCleanup(worker.close)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = root/"output/training/high/spacecam/splatfacto/run/nerfstudio_models"
            run_dir.mkdir(parents=True)
            calls = []
            def run(args, *_, **kwargs):
                calls.append(args)
                if args[args.index("--pipeline.datamanager.camera-res-scale-factor")+1] == "1":
                    raise StopIteration
                (run_dir/"step-000003999.ckpt").write_bytes(bytes(2048))
            prepared = dict(short_edge=1080, geometry=dict(calibration="accepted"))
            def start():
                with self.assertRaises(StopIteration):
                    worker.train_export(root, root/"dataset", "high", prepared, run, Mock(), paged_scale=1)
            start()
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0][calls[0].index("--max-num-iterations")+1], "4000")
            self.assertEqual(calls[1][calls[1].index("--max-num-iterations")+1], "20000")
            self.assertEqual(calls[1][calls[1].index("--load-checkpoint")+1].name,"step-000003999.ckpt")
            start()
            self.assertEqual(calls[1], calls[2])

