import math

import numpy as np
import pytest

from knowin_agent.perception import geometry as geo
from perception_scene import K, TABLE_Z, Box, Scene, look_at, top_down


def head_pose():
    return look_at((0.0, -0.50, TABLE_Z + 0.60), (0.0, 0.0, TABLE_Z))


def test_projection_round_trips_through_pixel_rays():
    t = head_pose()
    world = np.array([[0.05, 0.02, TABLE_Z], [-0.1, 0.1, TABLE_Z + 0.05], [0.0, 0.0, TABLE_Z]])
    uv, depth = geo.project_points(K, t, world)
    assert np.allclose(uv[2], [319.5, 239.5], atol=1e-6)
    origin, dirs = geo.pixel_rays(K, t, uv[:, 0], uv[:, 1])
    along = np.einsum("ij,ij->i", world - origin, dirs)
    assert np.allclose(origin + along[:, None] * dirs, world, atol=1e-9)
    assert geo.in_view(uv, depth, (640, 480)).all()
    behind, d = geo.project_points(K, t, [[0.0, -2.0, TABLE_Z + 1.5]])
    assert d[0] < 0 and not geo.in_view(behind, d, (640, 480))[0]


def test_depth_back_projection_lands_on_rendered_surfaces():
    box = Box((0.0, 0.0), (0.05, 0.03, 0.04), 0.0)
    frame, masks = Scene().add("box", box, (200, 0, 0)).render("head", head_pose())
    pts = geo.depth_to_world(frame.depth, K, frame.extrinsics, ~masks["box"])
    assert np.abs(pts.xyz[:, 2] - TABLE_Z).max() < 1e-9
    top = geo.depth_to_world(frame.depth, K, frame.extrinsics, masks["box"])
    assert top.xyz[:, 2].max() == pytest.approx(box.top_z, abs=1e-9)
    gain = geo.depth_gain_z(K, frame.extrinsics, top.cols[:5], top.rows[:5])
    shifted = geo.depth_to_world(frame.depth + 0.01, K, frame.extrinsics, masks["box"])
    assert np.allclose(shifted.xyz[:5, 2] - top.xyz[:5, 2], 0.01 * gain)


def test_ray_plane_and_view_tilt():
    t = top_down(0.1, 0.2, 0.3)
    assert geo.optical_axis_tilt_deg(t) == pytest.approx(0.0, abs=1e-9)
    assert geo.optical_axis_tilt_deg(head_pose()) == pytest.approx(math.degrees(math.atan2(0.5, 0.6)), abs=1e-6)
    origin, dirs = geo.pixel_rays(K, t, [319.5], [239.5])
    assert np.allclose(geo.ray_plane_z(origin, dirs, TABLE_Z), [[0.1, 0.2, TABLE_Z]])
    assert np.isnan(geo.ray_plane_z(origin, dirs, TABLE_Z + 1.0)).all()


def test_ransac_plane_rejects_outliers():
    rng = np.random.default_rng(1)
    xy = rng.uniform(-0.1, 0.1, (800, 2))
    z = 0.765 + 0.02 * xy[:, 0] + rng.normal(0, 0.0005, 800)
    clutter = np.c_[rng.uniform(-0.03, 0.03, (300, 2)), rng.uniform(0.78, 0.82, 300)]
    fit = geo.fit_plane(np.vstack([np.c_[xy, z], clutter]), threshold=0.002)
    assert fit.z_at(0.0, 0.0) == pytest.approx(0.765, abs=3e-4)
    assert fit.normal[2] > 0 and fit.tilt_deg == pytest.approx(math.degrees(math.atan(0.02)), abs=0.2)
    assert fit.inliers[:800].mean() > 0.95 and fit.inliers[800:].mean() < 0.05
    assert fit.inlier_ratio == pytest.approx(fit.inliers.mean())


def test_convex_hull_and_area():
    rng = np.random.default_rng(2)
    square = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], dtype=float)
    hull = geo.convex_hull(np.vstack([square, rng.uniform(0.1, 0.9, (50, 2))]))
    assert len(hull) == 4 and {tuple(p) for p in hull} == {tuple(p) for p in square}
    assert geo.polygon_area(hull) == pytest.approx(1.0)


@pytest.mark.parametrize("angle", [0.0, 30.0, -45.0, 89.0, 90.0, 120.0])
def test_min_area_rect_recovers_rotated_rectangle(angle):
    rng = np.random.default_rng(3)
    local = rng.uniform([-0.04, -0.015], [0.04, 0.015], (3000, 2))
    local = np.vstack([local, [[-0.04, -0.015], [0.04, -0.015], [0.04, 0.015], [-0.04, 0.015]]])
    a = math.radians(angle)
    rot = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    rect = geo.min_area_rect(local @ rot.T + [0.2, -0.1])
    assert rect.length == pytest.approx(0.08, abs=1e-9) and rect.width == pytest.approx(0.03, abs=1e-9)
    assert np.allclose(rect.center, [0.2, -0.1], atol=1e-9)
    assert -90.0 < rect.angle_deg <= 90.0
    assert rect.angle_deg == pytest.approx(geo.normalize_axis_deg(angle), abs=1e-6)
    trimmed = geo.min_area_rect(np.vstack([local @ rot.T, [[0.5, 0.5]]]), trim_pct=0.2)
    assert trimmed.length == pytest.approx(0.08, abs=1e-3)


def test_normalize_axis_range():
    assert geo.normalize_axis_deg(-90.0) == 90.0
    assert geo.normalize_axis_deg(90.0) == 90.0
    assert geo.normalize_axis_deg(120.0) == -60.0
    assert geo.normalize_axis_deg(-91.0) == 89.0


def test_circle_fit_partial_arc_with_outliers():
    rng = np.random.default_rng(4)
    theta = rng.uniform(0, math.radians(200), 400)
    xy = np.c_[0.1 + 0.03 * np.cos(theta), -0.2 + 0.03 * np.sin(theta)] + rng.normal(0, 2e-4, (400, 2))
    xy = np.vstack([xy, rng.uniform(-0.1, 0.3, (40, 2))])
    circle = geo.fit_circle(xy)
    assert np.allclose(circle.center, [0.1, -0.2], atol=5e-4)
    assert circle.radius == pytest.approx(0.03, abs=5e-4)
    assert 180 <= circle.arc_deg <= 205


def test_principal_axis_and_cylinder_axis():
    rng = np.random.default_rng(5)
    d = np.array([1.0, 0.5, -0.3]) / np.linalg.norm([1.0, 0.5, -0.3])
    e1, e2 = geo.perpendicular_basis(d)
    t = rng.uniform(0, 0.2, 4000)
    phi = rng.uniform(0, math.pi, 4000)  # the visible half of the surface
    base = np.array([0.1, 0.0, 0.9])
    pts = base + t[:, None] * d + 0.008 * (np.cos(phi)[:, None] * e1 + np.sin(phi)[:, None] * e2)
    _, direction, spread = geo.principal_axis(pts)
    assert abs(direction @ d) > 0.999 and spread[0] > 50 * spread[1]
    axis = geo.fit_cylinder_axis(pts, direction)
    assert axis is not None and axis.radius == pytest.approx(0.008, abs=2e-4)
    offset = (axis.point - base) - ((axis.point - base) @ d) * d
    assert np.linalg.norm(offset) < 2e-4 and abs(axis.direction @ d) > 0.9999


def test_mask_morphology():
    mask = np.zeros((40, 40), dtype=bool)
    mask[10:30, 10:30] = True
    mask[15:25, 15:25] = False  # a hole
    assert geo.dilate(mask, 2).sum() == 24 * 24 - 6 * 6
    assert not geo.erode(mask, 1)[10, 10] and geo.erode(mask, 1)[11, 12]
    filled = geo.fill_holes(mask)
    assert filled[20, 20] and filled.sum() == 400
    open_c = mask.copy()
    open_c[20, 25:30] = False  # a channel to the outside: no longer a hole
    assert not geo.fill_holes(open_c)[20, 20]
    ring = geo.ring_mask(mask, 3, 6)
    assert not (ring & geo.dilate(mask, 3)).any() and ring[20, 4] and not ring[20, 3]
    assert geo.erode(np.ones((5, 5), bool), 1).all()
    assert geo.mask_centroid(filled) == (19.5, 19.5)


def test_local_max_and_percentiles():
    d = np.full((5, 7), np.nan)
    d[2, 3] = 3.0
    d[4, 6] = 1.0
    m = geo.local_max(d, 1)
    assert m[1, 2] == 3.0 and m[3, 4] == 3.0 and m[3, 5] == 1.0 and np.isnan(m[0, 0])
    assert -geo.local_max(-d, 1)[3, 5] == 1.0
    assert geo.robust_percentile([1.0, np.nan, 3.0], 50) == 2.0
    assert geo.iqr(np.arange(101.0)) == 50.0
    assert geo.mad([1.0, 2.0, 3.0, 100.0]) == pytest.approx(1.0)
    with pytest.raises(ValueError):
        geo.robust_percentile([np.nan], 50)


def test_calibration_checks():
    with pytest.raises(ValueError):
        geo.check_calibration(np.eye(2), np.eye(4))
    bad = np.eye(4)
    bad[:3, :3] *= 2
    with pytest.raises(ValueError):
        geo.check_calibration(K, bad)
    k, t = geo.check_calibration(K.tolist(), np.eye(4).tolist())
    assert k.shape == (3, 3) and t.shape == (4, 4)
