import unittest

import numpy as np

from shared_support import FakeRobot, camera, load, obj


class LocateNearTests(unittest.TestCase):
    def setUp(self):
        self.robot = FakeRobot()
        self.ns = self.robot.load()

    def test_not_found_never_returns_subscriptable_none(self):
        self.robot.located = {'head': [{'ref': 'x', 'object_pose': None}]}
        result = self.ns['locate_near']('block', [0.1, 0.1])
        self.assertEqual(result['status'], 'not_found')
        self.assertIsNone(result['object_pose'])
        self.assertEqual(result['seen'], {'head': 0})

    def test_unique_ambiguous_and_far(self):
        near = obj([0.105, 0.1, 0.02], 0.04, ref='near')
        far = obj([0.3, 0.1, 0.02], 0.04, ref='far')
        self.robot.located = {'head': [far, near]}
        result = self.ns['locate_near']('block', [0.1, 0.1], tolerance=0.02)
        self.assertEqual((result['status'], result['ref'], result['camera']), ('located', 'near', 'head'))
        self.assertAlmostEqual(result['distance_m'], 0.005)
        self.robot.located['head'].append(obj([0.09, 0.1, 0.02], 0.04, ref='twin'))
        ambiguous = self.ns['locate_near']('block', [0.1, 0.1], tolerance=0.02)
        self.assertEqual(ambiguous['status'], 'ambiguous')
        self.assertIsNone(ambiguous['object_pose'])
        self.assertEqual(ambiguous['distance_m'], [0.005, 0.01])
        self.assertEqual(self.robot.entries('locate')[-1][4], 10)

    def test_cameras_in_order_and_size_check(self):
        self.robot.located = {'wrist_l': [obj([0.1, 0.1, 0.02], 0.04, length=0.10, width=0.03)]}
        result = self.ns['locate_near']('pen', [0.1, 0.1], cameras=('head', 'wrist_l'))
        self.assertEqual((result['status'], result['camera']), ('located', 'wrist_l'))
        self.assertEqual(result['seen'], {'head': 0, 'wrist_l': 1})
        reference = {'length_m': 0.05, 'width_m': 0.03}
        mismatch = self.ns['locate_near']('pen', [0.1, 0.1], cameras=('wrist_l',), reference_pose=reference)
        self.assertEqual(mismatch['status'], 'size_mismatch')
        self.assertEqual(mismatch['size_ratios'], {'length_m': 2.0, 'width_m': 1.0})
        fits = self.ns['locate_near']('pen', [0.1, 0.1], cameras=('wrist_l',), reference_pose=reference,
                                      size_ratio=(0.5, 2.0))
        self.assertEqual(fits['status'], 'located')
        with self.assertRaises(ValueError):
            self.ns['locate_near']('pen', [0.1, 0.1], tolerance=0)

    def test_wrist_relocate(self):
        self.robot.located = {'wrist_l': [obj([0.21, 0.1, 0.02], 0.04)]}
        result = self.ns['wrist_relocate']('left', 'block', [0.2, 0.1, 0.04], view_height=0.18, view_yaw=30)
        self.assertEqual((result['status'], result['camera']), ('located', 'wrist_l'))
        (_, arm, xyz, options), = self.robot.entries('look_down')
        self.assertEqual((arm, xyz, options['height'], options['yaw']), ('left', [0.2, 0.1, 0.04], 0.18, 30))
        self.assertNotIn('track', result['view']['move'])
        self.robot.view = {'status': 'stalled', 'camera': 'wrist_l', 'camera_tilt_deg': 2.0, 'move': {}}
        self.assertEqual(self.ns['wrist_relocate']('left', 'block', [0.2, 0.1, 0.04])['status'], 'view_failed')
        self.robot.view = {'status': 'tracking_reached', 'camera': 'wrist_l', 'camera_tilt_deg': 12.0, 'move': {}}
        tilted = self.ns['wrist_relocate']('left', 'block', [0.2, 0.1, 0.04], max_camera_tilt_deg=8)
        self.assertEqual(tilted['status'], 'view_tilted')
        self.assertEqual(len(self.robot.entries('locate')), 1)


class PoseTests(unittest.TestCase):
    def setUp(self):
        self.ns = load('geometry', 'guards', 'perception')
        self.pose = obj([0.1, 0.2, 0.02], 0.04, height=0.04, grasp_yaw=10.0)['object_pose']

    def test_retarget_pose_copies_and_recomputes(self):
        moved = self.ns['retarget_pose'](self.pose, center_xy=[0.3, 0.4], grasp_yaw=200)
        self.assertEqual(moved['center_xyz'], [0.3, 0.4, 0.02])
        self.assertEqual(moved['grasp_yaw'], -160)
        self.assertEqual(self.pose['center_xyz'], [0.1, 0.2, 0.02])
        higher = self.ns['retarget_pose'](self.pose, top_z=0.06)
        self.assertAlmostEqual(higher['height_m'], 0.06)
        self.assertAlmostEqual(higher['center_xyz'][2], 0.03)
        feature = self.ns['retarget_pose'](self.pose, top_z=0.05, support_z=0.03)
        self.assertAlmostEqual(feature['height_m'], 0.02)
        self.assertAlmostEqual(feature['center_xyz'][2], 0.04)
        with self.assertRaises(ValueError):
            self.ns['retarget_pose'](self.pose, top_z=0.02, support_z=0.03)

    def test_axis_grasp_pose(self):
        pose = dict(self.pose, grasp_yaw=0.0, closing_heading_deg=0.0)
        result = self.ns['axis_grasp_pose'](pose, [0.0, 0.0, 0.05], [0.1, 0.1, 0.07], fraction=0.25)
        self.assertEqual(result['status'], 'geometry_ready')
        np.testing.assert_allclose(result['pose']['center_xyz'], [0.025, 0.025, 0.02])
        self.assertAlmostEqual(result['axis_deg'], 45)
        self.assertAlmostEqual(result['grasp_yaw'], 135)
        offset = dict(pose, grasp_yaw=-80.0, closing_heading_deg=90.0)
        shifted = self.ns['axis_grasp_pose'](offset, [0, 0, 0], [0.1, 0, 0])
        self.assertAlmostEqual(shifted['grasp_yaw'], 100.0)
        short = self.ns['axis_grasp_pose'](pose, [0, 0, 0], [0.01, 0, 0.1])
        self.assertEqual((short['status'], short['pose']), ('axis_ambiguous', None))
        with self.assertRaises(ValueError):
            self.ns['axis_grasp_pose'](pose, [0, 0, 0], [0.1, 0, 0], fraction=1.5)


class FootprintTests(unittest.TestCase):
    def setUp(self):
        self.ns = load('geometry', 'guards', 'perception')
        self.obs = {'camera_calibration': {'cam': camera(origin=(0.0, 0.0, 1.0), focal=1000.0, center=100.0)}}

    def mask(self, bar=False):
        mask = np.zeros((200, 200), dtype=bool)
        mask[90:110, 60:140] = True
        if bar:
            mask[70:130, 120:140] = True
        return mask

    def test_rectangle_center_size_and_axis(self):
        result = self.ns['mask_plane_footprint'](self.obs, 'cam', self.mask(), 0.0, angle_step_deg=1.0)
        self.assertEqual(result['status'], 'measured')
        np.testing.assert_allclose(result['center_xy'], [0.0, 0.0], atol=0.001)
        self.assertAlmostEqual(result['length_m'], 0.08, delta=0.002)
        self.assertAlmostEqual(result['width_m'], 0.02, delta=0.002)
        self.assertLess(self.ns['axis_error_deg'](result['long_axis_deg'], 0.0), 1.01)
        self.assertEqual(result['pixels'], 1600)

    def test_directed_axis_points_away_from_heavy_end(self):
        result = self.ns['mask_plane_footprint'](self.obs, 'cam', self.mask(bar=True), 0.0, angle_step_deg=1.0)
        self.assertLess(self.ns['axis_error_deg'](result['directed_axis_deg'], 180.0, period=360), 1.01)

    def test_statuses(self):
        footprint = self.ns['mask_plane_footprint']
        self.assertEqual(footprint(self.obs, 'cam', np.zeros(5), 0.0)['status'], 'invalid_mask')
        self.assertEqual(footprint(self.obs, 'cam', self.mask(), 0.0, roi=[0, 0, 50, 50])['status'],
                         'insufficient_pixels')
        self.assertEqual(footprint(self.obs, 'cam', self.mask(), 0.0, roi=[0, 0, 300, 50])['status'], 'invalid_roi')
        self.assertEqual(footprint(self.obs, 'cam', self.mask(), 2.0)['status'], 'invalid_projection')
        mismatch = footprint(self.obs, 'cam', self.mask(), 0.0, angle_step_deg=1.0, expected_size_m=[0.08, 0.04])
        self.assertEqual(mismatch['status'], 'footprint_mismatch')
        matched = footprint(self.obs, 'cam', self.mask(), 0.0, angle_step_deg=1.0, expected_size_m=[0.08, 0.02])
        self.assertEqual(matched['status'], 'measured')


if __name__ == '__main__':
    unittest.main()
