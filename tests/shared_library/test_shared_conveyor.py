import unittest

import numpy as np

from shared_support import FakeRobot, load, obj, observation


class ConveyorGeometryTests(unittest.TestCase):
    def setUp(self):
        self.ns = load('geometry', 'guards', 'perception', 'conveyor')

    def test_velocity_and_lead_pose(self):
        self.assertEqual(self.ns['conveyor_velocity']([0.1, 0, 0], 10, [0.2, 0.05, 0], 20), [0.01, 0.005])
        with self.assertRaises(ValueError):
            self.ns['conveyor_velocity']([0.1, 0, 0], 10, [0.2, 0.05, 0], 10)
        pose = obj([0.1, 0.2, 0.02], 0.04)['object_pose']
        lead = self.ns['conveyor_lead_pose'](pose, [0.01, 0.0], 5, feature_offset_xy=[0.0, 0.01])
        np.testing.assert_allclose(lead['center_xyz'], [0.15, 0.21, 0.02])
        self.assertEqual(pose['center_xyz'], [0.1, 0.2, 0.02])
        feature = self.ns['conveyor_lead_pose'](pose, [0.0, 0.0], 0, feature_top_z=0.05, support_z=0.03)
        self.assertAlmostEqual(feature['height_m'], 0.02)
        self.assertAlmostEqual(feature['center_xyz'][2], 0.04)
        with self.assertRaises(ValueError):
            self.ns['conveyor_lead_pose'](pose, [0.0, 0.0], 0, feature_top_z=0.05)
        with self.assertRaises(ValueError):
            self.ns['conveyor_lead_pose'](pose, [0.0, 0.0], -1)

    def test_intercept_plan(self):
        plan = self.ns['conveyor_intercept_plan']
        obs = observation()
        ready = plan(obs, obs, [50, 50], [60, 50], 0.0, 10, [1.0, 0.0, 0.0], 5)
        self.assertEqual((ready['status'], ready['wait_steps']), ('ready', 35))
        np.testing.assert_allclose(ready['velocity_m_per_step'], [0.02, 0.0, 0.0])
        self.assertEqual(plan(obs, obs, [50, 50], [60, 50], 0.0, 10, [1.0, 0.1, 0.0], 5)['status'],
                         'intercept_off_lane')
        self.assertEqual(plan(obs, obs, [50, 50], [50, 50], 0.0, 10, [1.0, 0.0, 0.0], 5)['status'],
                         'motion_too_small')
        self.assertEqual(plan(obs, obs, [50, 50], [60, 50], 0.0, 10, [1.0, 0.0, 0.0], 50)['status'],
                         'outside_wait_horizon')
        with self.assertRaises(ValueError):
            plan(obs, obs, [50, 50], [60, 50], 0.0, 0, [1.0, 0.0, 0.0], 5)


class WatchRegionTests(unittest.TestCase):
    def setUp(self):
        self.robot = FakeRobot()
        self.ns = self.robot.load()
        self.bounds = {'x': (0.0, 0.2), 'y': (-0.1, 0.1), 'top_z': (0.0, 0.1)}

    def test_reserve_candidates_and_limit(self):
        self.robot.panel.update(native_steps_remaining=50, return_to_origin_estimate=20)
        reserve = self.ns['watch_region']('box', self.bounds, 10, 3, reserve_actions=30)
        self.assertEqual(reserve, {'status': 'reserve_reached', 'intervals': 0, 'candidates': []})
        self.assertEqual(self.robot.entries('wait'), [])
        self.robot.panel['native_steps_remaining'] = 500
        limit = self.ns['watch_region']('box', self.bounds, 10, 3, reserve_actions=30)
        self.assertEqual((limit['status'], limit['intervals']), ('interval_limit', 3))
        self.assertEqual(self.robot.entries('wait'), [('wait', 10)] * 3)
        self.robot.located = {'head': [obj([0.5, 0.0, 0.02], 0.04, ref='outside'),
                                       obj([0.1, 0.0, 0.02], 0.04, ref='inside')]}
        found = self.ns['watch_region']('box', self.bounds, 10, 3, reserve_actions=30)
        self.assertEqual((found['status'], found['intervals']), ('candidate_needs_visual_confirmation', 1))
        self.assertEqual([c['ref'] for c in found['candidates']], ['inside'])
        short = dict(self.bounds, max_length=0.01)
        self.assertEqual(self.ns['watch_region']('box', short, 10, 1, reserve_actions=30)['status'], 'interval_limit')
        with self.assertRaises(ValueError):
            self.ns['watch_region']('box', dict(self.bounds, x=(0.2, 0.0)), 10, 1, reserve_actions=30)


if __name__ == '__main__':
    unittest.main()
