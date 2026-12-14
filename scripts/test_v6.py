"""No photos, video, models, CUDA or project database required."""
import unittest
import tempfile
from pathlib import Path
from backend.sparse import sample
from reconstruction.frames import choose_scored
from reconstruction.quality import PROFILES

class StudioTests(unittest.TestCase):
    def test_empty_or_damaged_sparse_header(self):
        with tempfile.TemporaryDirectory() as folder:
            f = Path(folder)/'empty'
            f.write_bytes(bytes(8))
            self.assertEqual(sample(f), [])
            f.write_bytes(b'\xff'*8)
            with self.assertRaises(ValueError):
                sample(f)

    def test_selection(self):
        scores = [(n, 1 if n%3 == 0 else 80, 5) for n in range(72)]
        result = choose_scored(scores, 30)
        self.assertEqual(result, sorted(set(result)))
        self.assertEqual(len(result), 30)
        self.assertTrue(all(n%3 for n in result))
        for count in [0,1,2,30,100,500]:
            for limit in [1,20,180,320]:
                selected = choose_scored([(i,10,1+(i%4)) for i in range(count)], limit)
                self.assertEqual(len(selected), min(count,limit))
                self.assertEqual(selected,sorted(set(selected)))

    def test_limits(self):
        self.assertEqual(PROFILES['high']['long_frames'],320)
        self.assertEqual(PROFILES['standard']['short_edge'],720)
        for p in PROFILES.values():
            self.assertLess(p['stop_split_at'],p['steps'])
            if 'reference' in p:
                self.assertTrue(p['scale_regularization'])
                self.assertGreater(p['cull_alpha_thresh'],.04)
