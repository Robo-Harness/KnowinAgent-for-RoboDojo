import math
import unittest

import numpy as np

from shared_support import FakeRobot, load, obj


# Six release formulas transcribed from scored source tasks (report appendix B.5-B.7, B.20, and the
# feature-offset form of B cluster); each must agree with release_target.
def digit_formula(pad_top_xyz, source_grasp_z, source_support_z, turn_deg, held_offset_xy, gap):
    c, s = math.cos(math.radians(turn_deg)), math.sin(math.radians(turn_deg))
    dx, dy = held_offset_xy
    return [pad_top_xyz[0] - c * dx + s * dy, pad_top_xyz[1] - s * dx - c * dy,
            pad_top_xyz[2] + source_grasp_z - source_support_z + gap]


def measured_block_formula(source_bottom, grasp_z, held_xy, grasp_xy, grasp_yaw, support_xy, support_top_z,
                           target_yaw, clearance):
    offset = np.asarray(held_xy) - np.asarray(grasp_xy)
    a = math.radians(target_yaw - grasp_yaw)
    rotation = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    xy = np.asarray(support_xy) - rotation @ offset
    return [xy[0], xy[1], support_top_z + grasp_z - source_bottom + clearance]


def held_top_formula(grasp_xyz, held_top_xyz, block_height, support_top_xyz, current_yaw, release_yaw, gap):
    offset = np.asarray(held_top_xyz) - np.asarray(grasp_xyz)
    a = np.deg2rad(release_yaw - current_yaw)
    rotated = [np.cos(a) * offset[0] - np.sin(a) * offset[1], np.sin(a) * offset[0] + np.cos(a) * offset[1]]
    return [support_top_xyz[0] - rotated[0], support_top_xyz[1] - rotated[1],
            support_top_xyz[2] + block_height - offset[2] + gap]


def glyph_formula(pad_xy, pad_top_z, held_xy, grasp_xy, held_glyph_yaw, pick_grasp_z, source_support_z, gap):
    turn = math.radians(-held_glyph_yaw)
    rotation = np.array([[math.cos(turn), -math.sin(turn)], [math.sin(turn), math.cos(turn)]])
    xy = np.asarray(pad_xy) - rotation @ (np.asarray(held_xy) - np.asarray(grasp_xy))
    return [xy[0], xy[1], pad_top_z + pick_grasp_z - source_support_z + gap]


def square_formula(grasp_xyz, held_center, held_top, physical_height, destination_xy, destination_top, gap):
    offset = [grasp_xyz[i] - held_center[i] for i in range(2)]
    bottom = grasp_xyz[2] - (held_top - physical_height)
    return [destination_xy[0] + offset[0], destination_xy[1] + offset[1], destination_top + bottom + gap]


def bore_formula(peg_xy, hole_xy, grasp_xy):
    return [peg_xy[i] - (hole_xy[i] - grasp_xy[i]) for i in range(2)]


class ReleaseTargetTests(unittest.TestCase):
    def setUp(self):
        self.ns = load('geometry', 'guards', 'held_object')
        self.target = self.ns['release_target']

    def test_matches_six_source_formulas_including_rotation_sign(self):
        for turn in (0.0, 37.0, -120.0, 180.0):
            offset = (0.012, -0.007)
            expected = digit_formula([0.4, -0.1, 0.75], 0.79, 0.76, turn, offset, 0.003)
            got = self.target([0.4, -0.1], 0.75, 0.03, offset_xy=offset, turn_deg=turn)['xyz']
            np.testing.assert_allclose(got, expected, atol=1e-12)

            grasp_xy, held_xy = [0.2, 0.1], [0.21, 0.095]
            expected = measured_block_formula(0.76, 0.785, held_xy, grasp_xy, 15.0, [0.5, 0.0], 0.8, 15.0 + turn,
                                              0.003)
            got = self.target([0.5, 0.0], 0.8, 0.025, offset_xy=np.subtract(held_xy, grasp_xy), turn_deg=turn)
            np.testing.assert_allclose(got['xyz'], expected, atol=1e-12)

            grasp, held_top = [0.3, 0.2, 0.9], [0.305, 0.21, 0.915]
            expected = held_top_formula(grasp, held_top, 0.04, [0.1, 0.1, 0.8], 20.0, 20.0 + turn, 0.003)
            below = self.ns['below_grasp_from_held'](grasp[2], held_top[2], 0.04)
            got = self.target([0.1, 0.1], 0.8, below, offset_xy=np.subtract(held_top, grasp)[:2], turn_deg=turn)
            np.testing.assert_allclose(got['xyz'], expected, atol=1e-12)

            expected = glyph_formula([0.3, 0.3], 0.78, held_xy, grasp_xy, -turn, 0.8, 0.76, 0.003)
            got = self.target([0.3, 0.3], 0.78, 0.04, offset_xy=np.subtract(held_xy, grasp_xy), turn_deg=turn)
            np.testing.assert_allclose(got['xyz'], expected, atol=1e-12)

        expected = square_formula([0.3, 0.2, 0.9], [0.31, 0.19], 0.92, 0.04, [0.5, 0.5], 0.8, 0.003)
        below = self.ns['below_grasp_from_held'](0.9, 0.92, 0.04)
        got = self.target([0.5, 0.5], 0.8, below, offset_xy=[0.01, -0.01])
        np.testing.assert_allclose(got['xyz'], expected, atol=1e-12)
        got = self.target([0.6, 0.1], 0.8, 0.02, offset_xy=np.subtract([0.205, 0.31], [0.2, 0.3]))
        np.testing.assert_allclose(got['xyz'][:2], bore_formula([0.6, 0.1], [0.205, 0.31], [0.2, 0.3]), atol=1e-12)

    def test_offset_limit_and_validation(self):
        result = self.target([0, 0], 0.8, 0.02, offset_xy=[0.03, 0.0], max_offset_m=0.02)
        self.assertEqual((result['status'], result['xyz']), ('held_offset_uncertain', None))
        self.assertEqual(result['offset_m'], 0.03)
        for kwargs in ({'gap': -0.001}, {'turn_deg': float('nan')}):
            with self.assertRaises(ValueError):
                self.target([0, 0], 0.8, 0.02, **kwargs)
        with self.assertRaises(ValueError):
            self.target([0, 0], 0.8, 0.0)


class BelowGraspTests(unittest.TestCase):
    def setUp(self):
        self.ns = load('geometry', 'guards', 'held_object')

    def test_from_pick(self):
        pose = obj([0, 0, 0.02], 0.04, height=0.04)['object_pose']
        below = self.ns['below_grasp_from_pick']
        self.assertAlmostEqual(below({'grasp_z': 0.03}, source_pose=pose), 0.03)
        self.assertAlmostEqual(below({'grasp_z': 0.03}, source_support_z=0.01), 0.02)
        self.assertAlmostEqual(below({'grasp_z': 0.03}, source_pose=pose, source_support_z=0.005), 0.025)
        for kwargs in ({'source_pose': dict(pose, top_z=0.0)}, {'source_support_z': 0.05},
                       {'source_pose': pose, 'source_support_z': -0.02}, {}):
            with self.assertRaises(ValueError):
                below({'grasp_z': 0.03}, **kwargs)

    def test_from_held_and_insertion(self):
        self.assertAlmostEqual(self.ns['below_grasp_from_held'](0.9, 0.915, 0.04), 0.025)
        for args in ((0.9, 0.95, 0.04), (0.9, 0.89, 0.04), (0.9, 0.91, 0.0)):
            with self.assertRaises(ValueError):
                self.ns['below_grasp_from_held'](*args)
        targets = self.ns['insertion_targets']([0.1, 0.2, 0.8], 0.06, entry_clearance=0.01, depth=0.05)
        np.testing.assert_allclose(targets['entry_grasp'], [0.1, 0.2, 0.87])
        np.testing.assert_allclose(targets['seated_grasp'], [0.1, 0.2, 0.81])
        self.assertAlmostEqual(targets['predicted_bottom_z'], 0.75)
        with self.assertRaises(TypeError):
            self.ns['insertion_targets']([0.1, 0.2, 0.8], 0.06)
        with self.assertRaises(ValueError):
            self.ns['insertion_targets']([0.1, 0.2, 0.8], 0.06, depth=0.0)


class GraspFrameTests(unittest.TestCase):
    def test_frame_round_trip_and_rotation(self):
        robot = FakeRobot()
        ns = robot.load()
        robot.quaternion['left'] = [math.cos(math.pi / 4), 0.0, 0.0, math.sin(math.pi / 4)]
        ee = robot.get_observation()['state']['left_ee_pose']
        grasp, rotation = ns['grasp_frame']('left')
        np.testing.assert_allclose(grasp, ee[:3] + rotation @ [0, 0, 0.1])
        tips = np.array([[0.31, 0.2, 0.25], [0.29, 0.21, 0.24]])
        local = ns['to_grasp_frame'](tips, grasp, rotation)
        np.testing.assert_allclose(local[0], rotation.T @ (tips[0] - grasp))
        np.testing.assert_allclose(ns['from_grasp_frame'](local, grasp, rotation), tips)
        turned = ns['quat_matrix']([math.cos(math.pi / 8), 0, 0, math.sin(math.pi / 8)])
        moved = ns['from_grasp_frame'](local[0], [0, 0, 0], turned)
        np.testing.assert_allclose(moved, turned @ local[0])
        with self.assertRaises(ValueError):
            ns['to_grasp_frame'](tips, grasp, np.diag([1.0, 1.0, -1.0]))
        self.assertEqual(ns['ee_quaternion']('left'), robot.quaternion['left'])
        self.assertEqual(ns['finger_opening']('left'), 0.4)


class MeasureHeldTests(unittest.TestCase):
    def setUp(self):
        self.robot = FakeRobot()
        self.ns = self.robot.load()
        self.robot.grasp['left'] = np.array([0.3, 0.2, 0.9])

    def test_statuses(self):
        measure = self.ns['measure_held']
        self.assertEqual(measure('left', 'cube')['status'], 'not_visible')
        self.robot.located = {'wrist_l': [obj([0.5, 0.2, 0.88], 0.91, ref='other'),
                                          obj([0.31, 0.195, 0.88], 0.91, ref='held')]}
        result = measure('left', 'cube')
        self.assertEqual((result['status'], result['ref'], result['camera']), ('measured', 'held', 'wrist_l'))
        np.testing.assert_allclose(result['offset_xy'], [0.01, -0.005], atol=1e-12)
        self.assertAlmostEqual(result['top_above_grasp_m'], 0.01)
        self.assertEqual(measure('left', 'cube', max_offset_m=0.005)['status'], 'held_offset_uncertain')
        self.robot.located = {'head': [obj([0.3, 0.2, 0.8], 0.84)]}
        self.assertEqual(measure('left', 'cube', camera='head')['status'], 'held_height_uncertain')
        measure('right', 'cube', pixel=[10, 20])
        self.assertEqual(self.robot.entries('locate')[-1][1:], ('cube', 'wrist_r', [10, 20], 1))


if __name__ == '__main__':
    unittest.main()
