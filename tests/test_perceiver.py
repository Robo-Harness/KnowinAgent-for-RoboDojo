import math

import numpy as np
import pytest

from knowin_agent.perception import CachedDepth, NativeDepth, Perceiver, PerceptionError
from knowin_agent.perception.geometry import project_points
from knowin_agent.perception.perceiver import colour_word
from knowin_agent.runtime.backend import CameraFrame
from perception_scene import (
    K,
    TABLE_Z,
    Box,
    Cylinder,
    FakeSegmenter,
    Scene,
    look_at,
    observation,
    top_down,
)

BOX = Box((0.03, 0.02), (0.06, 0.035, 0.045), 30.0)
RING = Cylinder((-0.08, 0.05, TABLE_Z), (0, 0, 1), 0.03, r_outer=0.035, r_inner=0.022)
ROD_CENTRE = np.array([0.06, -0.06, TABLE_Z + 0.10])
ROD_DIR = np.array([math.cos(math.radians(20)), math.sin(math.radians(20)), -math.tan(math.radians(30))])
ROD_DIR /= np.linalg.norm(ROD_DIR)
ROD = Cylinder(tuple(ROD_CENTRE - 0.08 * ROD_DIR), tuple(ROD_DIR), 0.16, 0.006)
ROD_LOW_END = ROD_CENTRE + 0.08 * ROD_DIR
ROD_HIGH_END = ROD_CENTRE - 0.08 * ROD_DIR

VOCABULARY = {
    "red block": ["box"], "red object": ["box"],
    "blue ring": ["ring"], "blue object": ["ring"],
    "green rod": ["rod"],
    "object": ["box", "ring", "rod"],
}
HEAD = look_at((0.0, -0.50, TABLE_Z + 0.60), (0.0, 0.0, TABLE_Z))  # optical axis ~50 deg below horizontal


def scene():
    return (Scene().add("box", BOX, (200, 30, 30)).add("ring", RING, (30, 60, 200))
            .add("rod", ROD, (40, 160, 60)))


def setup(frames, *, table_z=TABLE_Z, vocabulary=VOCABULARY, depth=None, scores=None):
    """frames: {camera name: (extrinsics, depth_bias)} -> (perceiver, observation, segmenter)."""
    s = scene()
    rendered, masks = [], {}
    for name, (pose, bias) in frames.items():
        frame, m = s.render(name, pose, depth_bias=bias)
        rendered.append(frame)
        masks[id(frame.rgb)] = m
    seg = FakeSegmenter(masks, vocabulary, scores)
    return Perceiver(seg, depth or NativeDepth(), table_z=table_z), observation(*rendered), seg


def hint(obs, camera, xyz):
    uv, _ = project_points(K, obs.cameras[camera].extrinsics, [xyz])
    return [float(uv[0, 0]), float(uv[0, 1])]


def xy_error(estimate, xy):
    return math.hypot(estimate[0] - xy[0], estimate[1] - xy[1])


def axis_error(a, b):
    return abs((a - b + 90.0) % 180.0 - 90.0)


def assert_box(est, xy_tol):
    assert xy_error(est.center_xyz, BOX.center_xy) < xy_tol
    assert abs(est.top_z - BOX.top_z) < 0.003
    assert abs(est.height_m - BOX.size[2]) < 0.003
    assert est.center_xyz[2] == pytest.approx(TABLE_Z + est.height_m / 2)
    assert axis_error(est.long_axis_deg, BOX.yaw_deg) < 3.0
    assert axis_error(est.grasp_yaw_deg, BOX.yaw_deg + 90.0) < 3.0
    assert -90.0 < est.grasp_yaw_deg <= 90.0
    assert abs(est.length_m - BOX.size[0]) < 0.004 and abs(est.width_m - BOX.size[1]) < 0.004


def test_locate_head_view():
    p, obs, _ = setup({"head": (HEAD, 0.0)})
    [est] = p.locate(obs, "red block", "head")
    assert_box(est, 0.003)
    assert est.obs_id == obs.obs_id and est.camera == "head" and est.label == "red block"
    assert est.method == "mask_depth_oblique" and est.score == pytest.approx(0.95)
    assert est.quality["support_source"] == "table_z" and est.quality["depth_offset_m"] == 0.0
    assert est.quality["points"] >= 20 and est.mask_pixels > 500
    assert est.as_dict()["center_xyz"] == [round(v, 4) for v in est.center_xyz]


def test_locate_top_down_wrist_view():
    p, obs, _ = setup({"left_wrist": (top_down(0.035, 0.015, 0.25), 0.0)})
    [est] = p.locate(obs, "red block", "left_wrist")
    assert_box(est, 0.001)
    assert est.method == "mask_depth_top_down" and est.quality["relevel"] == "applied"
    assert abs(est.quality["depth_offset_m"]) < 1e-4


def test_relevel_recovers_injected_depth_bias():
    pose = top_down(0.035, 0.015, 0.25)
    p, obs, _ = setup({"left_wrist": (pose, 0.006)})
    [est] = p.locate(obs, "red block", "left_wrist")
    assert est.quality["depth_offset_m"] == pytest.approx(-0.006, abs=3e-4)
    assert_box(est, 0.001)
    [raw] = p.locate(obs, "red block", "left_wrist", relevel=False)
    assert raw.quality["relevel"] == "disabled" and abs(raw.top_z - BOX.top_z) > 0.004


def test_relevel_on_oblique_wrist_view():
    pose = look_at((0.03, -0.20, TABLE_Z + 0.25), (0.03, 0.02, TABLE_Z))
    p, obs, _ = setup({"right_wrist": (pose, 0.006)})
    [est] = p.locate(obs, "red block", "right_wrist")
    assert est.quality["depth_offset_m"] == pytest.approx(-0.006, abs=3e-4)
    assert_box(est, 0.003)


def test_support_measured_on_ring_without_table_z():
    p, obs, _ = setup({"head": (HEAD, 0.0)}, table_z=None)
    [est] = p.locate(obs, "red block", "head")
    assert est.quality["support_source"] == "ring"
    assert est.quality["support_z"] == pytest.approx(TABLE_Z, abs=1e-6)
    assert_box(est, 0.003)


def test_hint_selects_instance_and_rephrases():
    p, obs, seg = setup({"head": (HEAD, 0.0)})
    ring_px = hint(obs, "head", (RING.base[0] + 0.0285, RING.base[1], RING.base[2] + 0.03))
    assert colour_word(obs.cameras["head"].rgb, ring_px) == "blue"
    [est] = p.locate(obs, "stacking ring", "head", hint_px=ring_px)
    assert seg.calls == ["stacking ring", "blue object"]
    assert any(w.startswith("text_rephrased") for w in est.quality["warnings"])
    assert est.quality["text_used"] == "blue object" and est.label == "stacking ring"
    assert xy_error(est.center_xyz, RING.base) < 0.003

    seg.calls.clear()
    [est] = p.locate(obs, "red block", "head", hint_px=ring_px)  # the text's only mask is elsewhere
    assert seg.calls == ["red block", "blue object"]
    assert xy_error(est.center_xyz, RING.base) < 0.003


def test_rephrasing_falls_back_to_object():
    vocabulary = {"object": ["box", "ring", "rod"]}
    p, obs, seg = setup({"head": (HEAD, 0.0)}, vocabulary=vocabulary)
    box_px = hint(obs, "head", (BOX.center_xy[0], BOX.center_xy[1], BOX.top_z))
    [est] = p.locate(obs, "cuboid", "head", hint_px=box_px)
    assert seg.calls == ["cuboid", "red object", "object"]
    assert est.quality["text_used"] == "object"
    assert xy_error(est.center_xyz, BOX.center_xy) < 0.003


def test_hint_without_covering_mask_is_an_error():
    p, obs, _ = setup({"head": (HEAD, 0.0)}, vocabulary={"red block": ["box"]})
    with pytest.raises(PerceptionError, match="no mask covers hint pixel"):
        p.locate(obs, "red block", "head", hint_px=[5, 5])
    with pytest.raises(PerceptionError, match="no mask for"):
        p.locate(obs, "purple cone", "head")


def test_multiple_objects_sorted_by_score():
    scores = {"box": 0.7, "ring": 0.9, "rod": 0.8}
    p, obs, _ = setup({"head": (HEAD, 0.0)}, scores=scores)
    found = p.locate(obs, "object", "head", max_objects=2)
    assert [e.score for e in found] == [0.9, 0.8]
    assert xy_error(found[0].center_xyz, RING.base) < 0.003
    [single] = p.locate(obs, "object", "head")
    assert any(w.startswith("ambiguous_instances") for w in single.quality["warnings"])


def test_inspect_shape_reports_shape_detail():
    p, obs, _ = setup({"left_wrist": (top_down(0.035, 0.015, 0.25), 0.0)})
    est = p.inspect_shape(obs, "red block", "left_wrist")
    assert_box(est, 0.001)
    assert est.quality["shape"] == "box" and len(est.quality["footprint_corners"]) == 4
    p, obs, _ = setup({"left_wrist": (top_down(-0.08, 0.05, 0.25), 0.0)})
    ring = p.inspect_shape(obs, "blue ring", "left_wrist")
    assert ring.quality["shape"] == "round" and ring.grasp_yaw_deg is None
    assert ring.length_m == pytest.approx(0.07, abs=0.003)


@pytest.mark.parametrize("camera,pose", [("head", HEAD), ("left_wrist", top_down(-0.075, 0.045, 0.25))])
def test_inspect_opening(camera, pose):
    p, obs, _ = setup({camera: (pose, 0.0)})
    opening = p.inspect_opening(obs, "blue ring", camera)
    assert abs(opening.radius_m - RING.r_inner) < 0.002
    assert xy_error(opening.center_xyz, RING.base) < 0.002
    assert abs(opening.rim_z - (TABLE_Z + RING.length)) < 0.003
    assert np.allclose(opening.normal, [0, 0, 1])
    assert opening.quality["outer_radius_m"] == pytest.approx(RING.r_outer, abs=0.002)
    assert opening.obs_id == obs.obs_id and opening.camera == camera


def test_inspect_axis_tip():
    p, obs, _ = setup({"head": (HEAD, 0.0)})
    lower = p.inspect_axis_tip(obs, "green rod", "head")
    assert np.linalg.norm(np.array(lower.tip_xyz) - ROD_LOW_END) < 0.003
    assert np.linalg.norm(np.array(lower.base_xyz) - ROD_HIGH_END) < 0.003
    assert abs(lower.length_m - 0.16) < 0.004 and lower.method == "pca_cylinder_axis"
    assert np.dot(lower.axis_dir, ROD_DIR) > 0.999
    held = p.inspect_axis_tip(obs, "green rod", "head", gripper_point=ROD_LOW_END + 0.01 * ROD_DIR)
    assert np.linalg.norm(np.array(held.tip_xyz) - ROD_HIGH_END) < 0.003
    assert held.quality["tip_rule"] == "farther_from_gripper"


def test_inspect_support_plane():
    p, obs, _ = setup({"head": (HEAD, 0.0)})
    around = [BOX.center_xy[0], BOX.center_xy[1], TABLE_Z]
    plane = p.inspect_support_plane(obs, "head", around_xyz=around, exclude_text="red block")
    assert abs(plane.z - TABLE_Z) < 0.001 and plane.normal[2] > 0.9999
    assert plane.quality["excluded_pixels"] > 0 and plane.inlier_ratio > 0.99
    px = hint(obs, "head", around)
    plain = p.inspect_support_plane(obs, "head", pixel=px, radius_m=0.1)
    assert abs(plain.z - TABLE_Z) < 0.001


def test_project_and_pixel_to_world():
    p, obs, _ = setup({"head": (HEAD, 0.0)})
    top = [BOX.center_xy[0], BOX.center_xy[1], BOX.top_z]
    proj = p.project(obs, "head", top)
    assert proj["in_view"] and proj["depth_m"] > 0 and proj["obs_id"] == obs.obs_id
    assert np.allclose(p.pixel_to_world(obs, "head", proj["u"], proj["v"]), top, atol=0.002)
    assert not p.project(obs, "head", [3.0, 3.0, TABLE_Z])["in_view"]


def test_uncalibrated_and_missing_inputs_raise():
    p, obs, _ = setup({"head": (HEAD, 0.0)})
    frame = obs.cameras["head"]
    obs.cameras["head"] = CameraFrame("head", frame.rgb, intrinsics=None, extrinsics=None, depth=frame.depth)
    with pytest.raises(PerceptionError, match="uncalibrated"):
        p.locate(obs, "red block", "head")
    with pytest.raises(PerceptionError, match="uncalibrated"):
        p.project(obs, "head", [0, 0, TABLE_Z])
    with pytest.raises(PerceptionError, match="not in observation"):
        p.locate(obs, "red block", "right_wrist")
    obs.cameras["head"] = CameraFrame("head", frame.rgb, K, frame.extrinsics, depth=None)
    with pytest.raises(PerceptionError, match="no depth"):
        p.locate(obs, "red block", "head")


def test_wrong_support_is_reported_not_guessed():
    p, obs, _ = setup({"head": (HEAD, 0.0)})
    with pytest.raises(PerceptionError, match="above the support"):
        p.locate(obs, "red block", "head", support_z=TABLE_Z + 0.06)


def test_blended_edge_depth_does_not_distort_head_view():
    """Learned depth blends across silhouettes; edge pixels then float behind or in front of the object."""
    p, obs, _ = setup({"head": (HEAD, 0.0)})
    frame = obs.cameras["head"]
    padded = np.pad(frame.depth, 2, mode="edge")
    h, w = frame.depth.shape
    blurred = sum(padded[i:i + h, j:j + w] for i in range(5) for j in range(5)) / 25.0
    frame.depth = blurred + np.random.default_rng(0).normal(0, 0.001, blurred.shape)
    [est] = p.locate(obs, "red block", "head")
    assert xy_error(est.center_xyz, BOX.center_xy) < 0.004 and abs(est.top_z - BOX.top_z) < 0.003
    assert abs(est.length_m - BOX.size[0]) < 0.004 and abs(est.width_m - BOX.size[1]) < 0.004
    assert axis_error(est.long_axis_deg, BOX.yaw_deg) < 3.0 and est.quality["edge_pixels_dropped"] > 0
    tip = p.inspect_axis_tip(obs, "green rod", "head")
    assert np.linalg.norm(np.array(tip.tip_xyz) - ROD_LOW_END) < 0.006


def test_cached_depth_is_reused():
    depth = CachedDepth(NativeDepth())
    p, obs, _ = setup({"head": (HEAD, 0.0)}, depth=depth)
    p.locate(obs, "red block", "head")
    p.inspect_opening(obs, "blue ring", "head")
    assert depth.calls == 1 and depth.hits == 1
