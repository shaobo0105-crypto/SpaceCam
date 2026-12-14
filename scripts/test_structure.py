"""Geometry regressions. Generated numeric fixtures only. Use .venv-engine."""
import json
import struct
import tempfile
import unittest
from pathlib import Path
import numpy as np

from reconstruction.trajectory import connected_views
from reconstruction.geometry import _has_baseline
from reconstruction.engine_entry import convert


def fixture(root):
    """Two disjoint camera paths, 24 and 16 views, plus unreliable landmarks."""
    model, dataset = root/"model", root/"dataset"
    model.mkdir()
    dataset.mkdir()
    (dataset/"images").mkdir()
    info = dict(indices=list(range(1,41)), seconds=10, fps=4)
    (dataset/"selection.json").write_text(json.dumps(info))
    (model/"cameras.bin").write_bytes(struct.pack("<QiiQQ4d",1,1,2,160,96,100.,80.,48.,0.))
    with (model/"images.bin").open("wb") as img, (model/"points3D.bin").open("wb") as pts:
        img.write(struct.pack("<Q",40))
        pts.write(struct.pack("<Q",602))
        coords = np.array([[(i%20-9)*.06, (i//20-7)*.06, 3+i%3*.05] for i in range(300)])
        for start,end,shift,offset in [(0,24,0,1),(24,40,20,301)]:
            for j in range(start,end):
                x = (j-start)*.02
                img.write(struct.pack("<i7di",j+1,1,0,0,0,-x-shift,0,0,1))
                img.write(f"frame-{j:04}.jpg".encode()+b"\0"+struct.pack("<Q",300))
                for k,(u,v,z) in enumerate(coords):
                    img.write(struct.pack("<ddq",(u-x)*100/z+80,v*100/z+48,k+offset))
            for k,(u,v,z) in enumerate(coords):
                pts.write(struct.pack("<Q3d3BdQ",k+offset,u+shift,v,z,100,120,180,.5,end-start))
                for j in range(start,end):
                    pts.write(struct.pack("<II",j+1,k))
        for k,err,views in [(601,5.,[1,2,3]),(602,.3,[1,2,26,27])]:
            pts.write(struct.pack("<Q3d3BdQ",k,0,0,3,120,120,120,err,len(views)))
            for j in views:
                pts.write(struct.pack("<II",j,0))
    return model,dataset


class StructureTests(unittest.TestCase):
    def test_convert(self):
        with tempfile.TemporaryDirectory() as tmp:
            model,d = fixture(Path(tmp))
            convert([str(model),str(d),"40","--video-geometry"])
            meta = json.loads((d/"geometry.json").read_text())
            self.assertEqual((meta["segments"], meta["usable"],meta["seeds"],meta["anchors"]), (2,24,300,300))
            self.assertEqual(meta["links"],[dict(at=6.1,direct=0,shared=0,split=True)])
            self.assertEqual(len(json.loads((d/"transforms.original.json").read_text())["frames"]),40)
            new = json.loads((d/"transforms.json").read_text())
            self.assertEqual(len(new["frames"]),24)
            self.assertEqual(new["ply_file_path"],"structure.ply")
            with np.load(d/"anchors.npz") as a:
                self.assertEqual(int(a["seed_count"]),300)
                self.assertNotIn("frame-0024.jpg",a.files)
            self.assertTrue((d/"sparse_pc.ply").is_file())
            from nerfstudio.data.dataparsers.nerfstudio_dataparser import NerfstudioDataParserConfig
            from reconstruction.track_filter import supported_surface
            from reconstruction.frames import capture_gaps
            parser = NerfstudioDataParserConfig(data=d, downscale_factor=1, load_3D_points=True).setup()
            train = parser.get_dataparser_outputs(split="train")
            self.assertEqual(len(train.image_filenames),22)
            self.assertEqual(capture_gaps(d),[])
            surface = supported_surface(d,train)
            self.assertEqual(surface.shape,(300,3))
            pose = train.cameras.camera_to_worlds[0].numpy()
            point = (surface[0]-pose[:,3]) @ pose[:,:3]
            self.assertAlmostEqual(float(80-100*point[0]/point[2]),62.,places=3)
            self.assertAlmostEqual(float(48+100*point[1]/point[2]),34.,places=3)

    def test_connected_and_fragmented(self):
        selection = dict(indices=list(range(1,61)),fps=4)
        frames, tracks = [], {}
        for n in range(60):
            mat = np.eye(4)
            mat[0,3] = n + (50 if n>=35 else 0)
            frames.append(dict(file_path=f"frame-{n:04}.jpg",transform_matrix=mat))
            tracks[n] = set(range(100))
        self.assertEqual(connected_views(frames, selection, tracks)[0], list(range(60)))
        for i in range(35,60):
            tracks[i] = set(range(98,198))
        self.assertEqual(connected_views(frames[::-1], selection, tracks)[0], list(range(35)))
        frames[12]["transform_matrix"][0,3] = 500
        frames[12]["transform_matrix"][:3,2] = [1,0,0]
        chosen, report = connected_views(frames, selection, tracks)
        self.assertEqual(report["excluded_poses"],[12])
        self.assertEqual(report["segments"],2)
        self.assertNotIn(12,chosen)

    def test_short_fragment_does_not_displace_usable_segment(self):
        selection = dict(indices=list(range(1,21)),fps=4)
        frames, tracks = [], {}
        for i in range(20):
            pose = np.eye(4)
            pose[0,3] = i + (60 if i>=6 else 0)
            frames.append(dict(file_path=f"frame-{i:04}.jpg",transform_matrix=pose))
            tracks[i] = set(range(500) if i<6 else range(501,510))
        self.assertEqual(connected_views(frames,selection,tracks)[0],list(range(6,20)))

    def test_no_cross_segment_seed_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            model,d = fixture(Path(tmp))
            (model/"points3D.bin").write_bytes(struct.pack("<Q",1)+
                struct.pack("<Q3d3BdQ",901,0.,0.,2.,100,100,100,.25,4)+
                b"".join(struct.pack("<II",i,0) for i in [1,2,26,27]))
            convert([str(model),str(d),"40","--video-geometry"])
            report = json.loads((d/"geometry.json").read_text())
            self.assertTrue(report["insufficient"])
            self.assertFalse((d/"anchors.npz").exists())
            self.assertFalse((d/"structure.ply").exists())

    def test_baseline(self):
        centers = [[0,0,0],[0,0,1],[1,0,0]]
        self.assertFalse(_has_baseline([0,0,4], centers,[0,1],.999))
        self.assertTrue(_has_baseline([0,0,4], centers,[0,1,2],.999))

    def test_near_surface(self):
        from reconstruction.track_filter import attenuation
        cams = np.zeros((1,3))
        pts = np.array([[0.,0.,.03],[0.,0.,-.03],[0.,0.,2.]])
        surface = np.array([[0,0,.03],[.001,0,.03],[-.001,0,.03],[0,0,-.03]])
        np.testing.assert_allclose(attenuation(pts, cams, .08),[0,0,1])
        np.testing.assert_allclose(attenuation(pts, cams, .08, surface),[1,0,1])
        np.testing.assert_allclose(attenuation(pts*2, cams, .16, surface*2),[1,0,1])

    def test_depth_gradients(self):
        import torch
        from reconstruction.structure_loss import depth_penalty
        depth = torch.tensor([[[2.],[4.]],[[3.],[1.]]],requires_grad=True)
        alpha = torch.ones_like(depth)
        alpha[1,1] = 0
        points = torch.tensor([[0.,0.,-3.],[6.,0.,-3.],[0.,-6.,-3.],
                               [6.,-6.,-3.],[0.,0.,2.],[15.,0.,-2.]])
        loss = depth_penalty(depth, alpha, points, torch.eye(4)[:3], torch.eye(3), 2)
        loss.backward()
        self.assertLess(depth.grad[0,0,0], 0)
        self.assertGreater(depth.grad[0,1,0], 0)
        self.assertEqual(float(depth.grad[1].abs().sum()), 0.)
        self.assertEqual(depth_penalty(depth,alpha*0,points,torch.eye(4)[:3],torch.eye(3),2),0)

    def test_cuda_splatfacto(self):
        import torch
        if not torch.cuda.is_available():
            self.skipTest("No local CUDA device")
        from types import SimpleNamespace as Obj
        from nerfstudio.cameras.cameras import Cameras
        from nerfstudio.models.splatfacto import SplatfactoModelConfig
        from nerfstudio.data.scene_box import SceneBox
        from reconstruction.structure_loss import attach
        torch.manual_seed(17)
        pts = torch.rand(500,3) - .5
        pts[:,2] = -2
        model = SplatfactoModelConfig().setup(
            scene_box=SceneBox(aabb=torch.tensor([[-3.,-3.,-3.],[3.,3.,3.]])),
            num_train_data=2, device="cuda", seed_points=(pts,torch.full_like(pts,143))).cuda()
        manager = Obj(train_dataparser_outputs=Obj(metadata={"points3D_xyz": pts}),
                      train_dataset=Obj(image_filenames=[Path("skip.jpg"), Path("valid.jpg")]))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"anchors.npz"
            np.savez(path, seed_count=np.array(500), **{"valid.jpg":np.arange(500)})
            attach(Obj(model=model,datamanager=manager), path)
        model.optimizers = {}
        model.step = 7000
        cam = Cameras(camera_to_worlds=torch.eye(4)[None,:3],fx=90.,fy=90.,cx=48.,cy=48.,
                      width=96,height=96,metadata={"cam_idx":1}).to("cuda")
        with torch.no_grad():
            model.means[:,2] += .12
        outputs = model(cam)
        losses = model.get_loss_dict(outputs, {"image":torch.full((96,96,3),.5,device="cuda")})
        self.assertGreater(float(losses["structure_loss"]),0)
        sum(losses.values()).backward()
        self.assertTrue(torch.isfinite(model.means.grad).all())
        self.assertFalse(model.config.output_depth_during_training)
        cam.metadata["cam_idx"] = 0
        self.assertNotIn("structure_loss", model(cam))


if __name__ == "__main__":
    unittest.main()

