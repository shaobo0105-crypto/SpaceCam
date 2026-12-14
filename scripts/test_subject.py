"""Synthetic tabletop orbit and rejection tests for .venv-engine."""
import unittest

import numpy as np
from reconstruction.subject import segment


class SubjectTests(unittest.TestCase):
    def test_tabletop(self):
        rng = np.random.default_rng(17)
        angles = np.linspace(-np.pi, np.pi, 80)
        cameras = np.zeros((80,3,4))
        cameras[:,:,3] = np.c_[np.cos(angles), np.sin(angles), np.zeros(80)]
        cameras[:,:,2] = cameras[:,:,3]
        table = rng.uniform(-.6, .6, (10000,3))
        table[:,2] = -.28
        body = rng.uniform([-.09,-.09,-.27], [.09,.09,.32], (15000,3))
        cloud = np.vstack((table, body))
        ids, up = segment(cloud, cameras, np.zeros(3))
        self.assertGreater(len(ids), .95 * len(body))
        self.assertGreaterEqual(ids.min(), len(table))
        self.assertAlmostEqual(up[2], 1.)
        self.assertIsNone(segment(cloud, cameras[:35], np.zeros(3)))
        self.assertIsNone(segment(body, cameras, np.zeros(3)))
        self.assertIsNone(segment(table, cameras, np.zeros(3)))

