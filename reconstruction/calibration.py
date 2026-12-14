"""Optional, isolated COLMAP second pass for quality-priority videos."""
import json
import shutil


def prefer(original, candidate):
    # Compare the same retained views. A lower error alone could just mean
    # that the second pass discarded difficult landmarks.
    if candidate.get("insufficient") or candidate.get("usable") != original["usable"]:
        return False
    if (candidate.get("segments", 0) != 1 or candidate.get("excluded_poses") != original["excluded_poses"]
            or not candidate.get("depth_views") or candidate.get("median_error") is None):
        return False
    if any(candidate[key] < factor * original[key] for key, factor in
           (("depth_views", .98), ("seeds", .8), ("anchors", .85))):
        return False
    before = original["median_error"]
    after = candidate["median_error"]
    delta = candidate["long_tracks"] - original["long_tracks"]
    return (before is not None and after <= before * 1.05 and
            (delta >= max(10, .05 * original["long_tracks"]) or
             (delta >= 0 and after < .97 * before)))


def calibrate(result, root, original, colmap, engine, run, update, log):
    """Only return a replacement after every output has passed validation."""
    source = result["dataset"]
    folder = source.parent / "calibration"
    dataset = folder / "dataset"
    model = folder / "sparse" / "0"
    tri = folder / "tri"
    db = folder / "database.db"
    if shutil.disk_usage(root).free < result["database"].stat().st_size * 3 + (4 << 30):
        return None
    dataset.mkdir(parents=True)
    tri.mkdir()
    model.mkdir(parents=True)
    shutil.copy2(source / "selection.json", dataset)
    shutil.copy2(result["database"], db)

    def rel(path):
        return path.relative_to(root)

    if result["model"].parent.name == "sequential_matcher":
        update("colmap", 54, "跨视角校准 · 匹配间隔较远的画面")
        run([colmap, "exhaustive_matcher", "--database_path", rel(db),
             "--SiftMatching.guided_matching", "1", "--SiftMatching.use_gpu", "1",
             "--SiftMatching.num_threads", "3"])
    update("colmap", 54, "跨视角校准 · 重新计算三维点和相机位置")
    run([colmap, "point_triangulator", "--database_path", rel(db),
         "--image_path", rel(source / "images"), "--input_path", rel(result["model"]),
         "--output_path", rel(tri), "--Mapper.filter_max_reproj_error", "3",
         "--Mapper.filter_min_tri_angle", "2.0"])
    run([colmap, "bundle_adjuster", "--input_path", rel(tri), "--output_path", rel(model),
         "--BundleAdjustment.max_num_iterations", "45"])
    run([*engine, "convert", rel(model), rel(dataset), str(result["registered"]), "--video-geometry"])
    report = json.loads((dataset / "geometry.json").read_text(encoding="utf-8"))
    log.write(f"Cross-view candidate: {report}\n")
    if not prefer(original, report):
        return None
    for name in ("transforms.json", "sparse_pc.ply", "structure.ply", "anchors.npz"):
        if not (dataset / name).stat().st_size:
            return None
    def retained(path):
        frames = json.loads((path / "transforms.json").read_text(encoding="utf-8"))["frames"]
        return sorted(f["file_path"] for f in frames)
    if retained(dataset) != retained(source):
        return None
    return model, db, dataset, report

