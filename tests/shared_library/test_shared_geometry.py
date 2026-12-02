import math
import unittest

import numpy as np

from shared_support import camera, load, observation


def rotation_z(degrees):
    a = math.radians(degrees)
    return np.array([[math.cos(a), -math.sin(a), 0.0], [math.sin(a), math.cos(a), 0.0], [0.0, 0.0, 1.0]])


class GeometryTests(unittest.TestCase):
    def setUp(self):
        self.ns = load('geometry')

    def test_retained_v2_helpers(self):
        q = [math.cos(math.pi / 4), 0.0, 0.0, math.sin(math.pi / 4)]
        np.testing.assert_allclose(self.ns['quat_matrix'](q), rotation_z(90), atol=1e-12)
        np.testing.assert_allclose(self.ns['quat_matrix']([2.0, 0, 0, 0]), np.eye(3))
        np.testing.assert_allclose(self.ns['contact_ee_target']([0.1, 0.2, 0.3], q, [0.1, 0.0, 0.0]),
                                   [0.1, 0.1, 0.3], atol=1e-12)
        for bad in ([0, 0, 0, 0], [1, 0, 0], [np.nan, 0, 0, 1]):
            with self.assertRaises(ValueError):
                self.ns['quat_matrix'](bad)

    def test_pixel_ray_and_plane_intersections(self):
        obs = observation()
        origin, direction = self.ns['pixel_ray'](obs, 'cam_head', [50, 50])
        np.testing.assert_allclose(origin, [0, 0, 2])
        np.testing.assert_allclose(direction, [0, 0, -1], atol=1e-12)
        for pixel in ([50, 50], [80, 20], [10, 95]):
            horizontal = self.ns['ray_plane_point'](obs, 'cam_head', pixel, [0, 0, 0.5], [0, 0, 1])
            np.testing.assert_allclose(horizontal, self.ns['rgb_plane_point'](obs, 'cam_head', pixel, 0.5))
        tilted = self.ns['ray_plane_point'](obs, 'cam_head', [50, 50], [0, 0, 1.0], [1, 0, 1])
        np.testing.assert_allclose(tilted, [0, 0, 1.0], atol=1e-12)
        side = self.ns['ray_plane_point'](obs, 'cam_head', [150, 50], [0.5, 0, 0], [1, 0, 0])
        np.testing.assert_allclose(side, [0.5, 0, 1.5], atol=1e-12)
        with self.assertRaises(RuntimeError):
            self.ns['ray_plane_point'](obs, 'cam_head', [50, 50], [1, 0, 0], [1, 0, 0])
        with self.assertRaises(RuntimeError):
            self.ns['ray_plane_point'](obs, 'cam_head', [50, 50], [0, 0, 3], [0, 0, 1])
        with self.assertRaises(ValueError):
            self.ns['ray_plane_point'](obs, 'cam_head', [50, 50], [0, 0, 0], [0, 0, 0])
        with self.assertRaises(ValueError):
            self.ns['pixel_ray'](obs, 'cam_head', [np.nan, 1])

    def two_views(self):
        return observation(cam_a=camera(origin=(-0.5, 0.0, 2.0)), cam_b=camera(origin=(0.5, 0.1, 2.0)))

    def test_triangulate_recovers_point_and_reports_statuses(self):
        obs = self.two_views()
        point = [0.05, -0.03, 0.4]
        pa = self.ns['project_world_point'](obs, 'cam_a', point)['pixel']
        pb = self.ns['project_world_point'](obs, 'cam_b', point)['pixel']
        result = self.ns['triangulate_pixels'](obs, 'cam_a', pa, obs, 'cam_b', pb)
        self.assertEqual(result['status'], 'triangulated')
        np.testing.assert_allclose(result['xyz'], point, atol=1e-9)
        self.assertLess(result['ray_gap_m'], 1e-9)
        self.assertGreater(result['ray_angle_deg'], 5)

        same = self.ns['triangulate_pixels'](obs, 'cam_a', pa, obs, 'cam_a', pa)
        self.assertEqual((same['status'], same['xyz']), ('insufficient_parallax', None))
        strict = self.ns['triangulate_pixels'](obs, 'cam_a', pa, obs, 'cam_b', pb, min_ray_angle_deg=60)
        self.assertEqual(strict['status'], 'insufficient_parallax')

        shifted = self.ns['triangulate_pixels'](obs, 'cam_a', pa, obs, 'cam_b', [pb[0], pb[1] + 3.0])
        self.assertEqual(shifted['status'], 'inconsistent_rays')
        self.assertIsNone(shifted['xyz'])
        self.assertGreater(shifted['ray_gap_m'], 0.003)

        flat = observation(cam_a=camera(origin=(-0.5, 0.0, 2.0)), cam_b=camera(origin=(0.5, 0.0, 2.0)))
        diverging = self.ns['triangulate_pixels'](flat, 'cam_a', [-50, 50], flat, 'cam_b', [150, 50],
                                                  max_ray_gap_m=1.0)
        self.assertEqual(diverging['status'], 'behind_camera')
        with self.assertRaises(ValueError):
            self.ns['triangulate_pixels'](obs, 'cam_a', pa, obs, 'cam_b', pb, max_ray_gap_m=0)

    def test_moved_camera_uses_each_observation(self):
        before = observation(cam_head=camera(origin=(-0.4, 0.0, 2.0)))
        after = observation(cam_head=camera(origin=(0.4, 0.0, 2.0)))
        point = [0.1, 0.1, 0.2]
        pa = self.ns['project_world_point'](before, 'cam_head', point)['pixel']
        pb = self.ns['project_world_point'](after, 'cam_head', point)['pixel']
        result = self.ns['triangulate_pixels'](before, 'cam_head', pa, after, 'cam_head', pb)
        np.testing.assert_allclose(result['xyz'], point, atol=1e-9)

    def test_projection(self):
        obs = observation()
        result = self.ns['project_world_point'](obs, 'cam_head', [0.2, -0.1, 1.0])
        self.assertEqual(result['status'], 'projected')
        np.testing.assert_allclose(result['pixel'], [70, 60])
        self.assertAlmostEqual(result['depth_m'], 1.0)
        self.assertEqual(self.ns['project_world_point'](obs, 'cam_head', [0, 0, 3])['status'], 'behind_camera')

    def test_angles_and_validators(self):
        error = self.ns['axis_error_deg']
        self.assertAlmostEqual(error(10, 170), 20)
        self.assertAlmostEqual(error(10, 190), 0)
        self.assertAlmostEqual(error(10, 190, period=360), 180)
        self.assertAlmostEqual(error(10, 350, period=360), 20)
        self.assertAlmostEqual(error(0, 100, period=90), 10)
        with self.assertRaises(ValueError):
            error(0, 1, period=0)
        self.assertEqual(self.ns['wrap_degrees'](190), -170)
        self.assertEqual(self.ns['wrap_degrees'](-180), -180)
        np.testing.assert_allclose(self.ns['proper_rotation'](rotation_z(30)), rotation_z(30))
        with self.assertRaises(ValueError):
            self.ns['proper_rotation'](np.diag([1.0, 1.0, -1.0]))
        with self.assertRaises(ValueError):
            self.ns['finite_vector']([1, 2], 3)
        with self.assertRaises(ValueError):
            self.ns['finite_vector']([1, np.inf, 2], 3)


class WristViewTests(unittest.TestCase):
    """Keep the packaged wrist-view helper behaviour pinned."""

    def setUp(self):
        self.ns = load('geometry', 'wrist_view')

    def view(self, mount=(0.0, 0.0, 0.0), depression=0.3):
        transform = np.eye(4)
        optical = np.array([math.cos(depression), 0.0, -math.sin(depression)])
        transform[:3, :3] = np.column_stack(([0.0, -1.0, 0.0], np.cross(optical, [0.0, -1.0, 0.0]), optical))
        pose = np.array([0.1, 0.2, 0.5, 1.0, 0.0, 0.0, 0.0])
        transform[:3, 3] = pose[:3] + mount
        return {'state': {'left_ee_pose': pose}, 'camera_calibration': {'wrist': {'extrinsics_world': transform}}}, \
            optical

    def test_optical_axis_hits_target_with_mount_offset(self):
        for mount in ((0.0, 0.0, 0.0), (0.06, 0.01, -0.025)):
            obs, optical = self.view(mount)
            origin, target = np.array([0.2, -0.1, 0.8]), np.array([0.7, 0.2, 0.2])
            q = self.ns['wrist_view_quaternion'](obs, 'left', 'wrist', target, origin, iterations=40)
            matrix = self.ns['quat_matrix'](q)
            direction = target - (origin + matrix @ mount)
            np.testing.assert_allclose(matrix @ optical, direction / np.linalg.norm(direction), atol=1e-10)

    def test_rejections(self):
        obs, optical = self.view()
        with self.assertRaises(ValueError):
            self.ns['wrist_view_quaternion'](obs, 'left', 'wrist', [1, 0, 0], [1, 0, 0])
        with self.assertRaises(ValueError):
            self.ns['wrist_view_quaternion'](obs, 'left', 'wrist', [1, 0, 0], [0, 0, 0], iterations=0)
        obs['camera_calibration']['wrist']['extrinsics_world'][:3, 2] = [-1.0, 0.0, 0.0]
        with self.assertRaises(RuntimeError):
            self.ns['wrist_view_quaternion'](obs, 'left', 'wrist', [1, 0, 0], [0, 0, 0])


if __name__ == '__main__':
    unittest.main()
