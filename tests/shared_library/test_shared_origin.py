import unittest

import numpy as np

from shared_support import FakeRobot


class CaptureAndJointStageTests(unittest.TestCase):
    def setUp(self):
        self.robot = FakeRobot()
        self.robot.opening['right'] = 0.05
        self.ns = self.robot.load()

    def test_capture_is_a_copy(self):
        origin = self.ns['capture_origin']()
        self.assertEqual(sorted(origin), ['left_arm_joint_state', 'left_ee_pose', 'right_arm_joint_state',
                                          'right_ee_pose'])
        self.robot.joints['left'][:] = 1.0
        self.assertEqual(origin['left_arm_joint_state'], [0.0] * 6)
        self.assertEqual(len(origin['left_ee_pose']), 7)

    def test_never_echoes_measured_finger_openings(self):
        result = self.ns['return_joint_stage']('left', [0.3] * 6, 10, 100)
        self.assertEqual((result['status'], result['calls']), ('joints_reached', 3))
        for _, action in self.robot.entries('step'):
            self.assertEqual(set(action), {'left_arm_joint_state', 'right_arm_joint_state', 'left_ee_joint_state'})
            np.testing.assert_allclose(action['left_ee_joint_state'], [1.0])
        np.testing.assert_allclose(self.robot.entries('step')[0][1]['left_arm_joint_state'], [0.12] * 6)
        (_, name, kind, params), = self.robot.checkpoints()
        self.assertEqual((kind, params), ('native_reserve', {'min_remaining': 10}))
        self.robot.joints['left'][:] = 0.0
        self.ns['return_joint_stage']('left', [0.3] * 6, 10, 100)
        names = [c[1] for c in self.robot.checkpoints()]
        self.assertEqual(len(names), len(set(names)))

    def test_stall_budget_and_episode_end(self):
        self.ns['step'] = lambda action: (self.robot.get_observation(), 0.0, False, False, {})
        stalled = self.ns['return_joint_stage']('left', [0.3] * 6, 20, 100)
        self.assertEqual((stalled['status'], stalled['calls']), ('joint_progress_stalled', 7))
        ns = self.robot.load()
        exhausted = ns['return_joint_stage']('left', [1.0] * 6, 2, 100)
        self.assertEqual((exhausted['status'], exhausted['calls']), ('joint_budget_exhausted', 2))
        nothing = ns['return_joint_stage']('left', [1.0] * 6, 5, 10, reserve_steps=10)
        self.assertEqual(nothing, {'status': 'joint_budget_exhausted', 'calls': 0})
        self.robot.terminate_after = len(self.robot.entries('step')) + 1
        over = ns['return_joint_stage']('left', [2.0] * 6, 5, 100)
        self.assertEqual((over['status'], over['calls']), ('episode_over', 1))
        with self.assertRaises(RuntimeError):
            ns['return_joint_stage']('left', [0.0] * 5, 5, 100)


class ReturnHomeTests(unittest.TestCase):
    def setUp(self):
        self.robot = FakeRobot()
        self.ns = self.robot.load()
        self.origin = self.ns['capture_origin']()
        self.robot.grasp['left'] = np.array([0.5, 0.1, 0.2])

    def test_concurrent_ee_return(self):
        result = self.ns['return_home'](self.origin)
        self.assertEqual(result['status'], 'at_origin')
        (_, left, right), = self.robot.entries('both')
        self.assertEqual((left['xyz'], left['quaternion'], left['frame'], left['grip'], left['path']),
                         (self.origin['left_ee_pose'][:3], self.origin['left_ee_pose'][3:], 'ee', 1.0, 'auto'))
        self.assertEqual(right['xyz'], self.origin['right_ee_pose'][:3])
        self.assertEqual((result['retries'], result['joint_stages']), ({}, {}))
        self.assertEqual(self.robot.entries('step'), [])

    def test_joint_path_retry_then_joint_stage(self):
        self.robot.outcomes = {'home_left': 'stalled', 'home_left_joint': 'tracking_reached'}
        retried = self.ns['return_home'](self.origin)
        self.assertEqual(retried['retries']['left']['status'], 'tracking_reached')
        self.assertEqual(self.robot.moves()[-1][3]['path'], 'joint')
        self.assertEqual(retried['joint_stages'], {})
        self.robot.outcomes = {'home_left': 'stalled'}
        self.robot.panel['at_origin_for_scoring'] = False
        origin = dict(self.origin, left_arm_joint_state=[0.2] * 6)
        fallback = self.ns['return_home'](origin)
        self.assertEqual(fallback['status'], 'origin_unverified')
        self.assertEqual(fallback['joint_stages']['left']['status'], 'joints_reached')
        self.assertGreater(len(self.robot.entries('step')), 0)

    def test_unreachable_and_sequential(self):
        self.robot.reach = lambda arm, xyz, o: (arm != 'right', 1.0)
        refused = self.ns['return_home'](self.origin, joint_stage_fallback=False)
        self.assertEqual(refused['status'], 'reach_uncertain')
        self.assertEqual(self.robot.moves(), [])
        partial = self.ns['return_home'](self.origin)
        self.assertEqual(partial['moves']['right'], {'status': 'skipped_unreachable'})
        self.assertEqual(partial['joint_stages']['right']['status'], 'joints_reached')
        self.assertEqual(self.robot.entries('both'), [])
        self.robot.reach = lambda arm, xyz, o: (True, 1.0)
        self.ns['return_home'](self.origin, concurrent=False, arms=('right',))
        self.assertEqual([m[1] for m in self.robot.moves()][-1:], ['right'])
        with self.assertRaises(ValueError):
            self.ns['return_home'](self.origin, arms=('middle',))


class HoldTests(unittest.TestCase):
    def setUp(self):
        self.robot = FakeRobot()
        self.ns = self.robot.load()

    def test_reserve_and_idle(self):
        self.robot.panel.update(native_steps_remaining=50, return_to_origin_estimate=20)
        short = self.ns['hold_position'](10)
        self.assertEqual((short['status'], short['calls'], short['need']), ('insufficient_reserve', 0, 60))
        self.assertEqual(self.robot.entries('wait'), [])
        self.robot.panel['native_steps_remaining'] = 100
        held = self.ns['hold_position'](10)
        self.assertEqual((held['status'], held['calls']), ('held', 10))
        self.assertEqual(self.robot.entries('wait'), [('wait', 10)])
        self.assertEqual(self.robot.checkpoints('native_reserve')[0][3], {'min_remaining': 60})

    def test_step_modes_never_echo_openings(self):
        origin = {'left_arm_joint_state': [0.1] * 6, 'right_arm_joint_state': [0.2] * 6}
        held = self.ns['hold_position'](3, origin=origin, mode='joint')
        self.assertEqual((held['status'], held['calls']), ('held', 3))
        action = self.robot.entries('step')[0][1]
        np.testing.assert_allclose(action['right_arm_joint_state'], [0.2] * 6)
        np.testing.assert_allclose(action['left_ee_joint_state'], [1.0])
        self.ns['hold_position'](2, mode='ee', open_grippers=False)
        action = self.robot.entries('step')[-1][1]
        self.assertEqual(set(action), {'left_ee_pose', 'right_ee_pose'})
        self.robot.terminate_after = len(self.robot.entries('step')) + 2
        over = self.ns['hold_position'](5, mode='joint')
        self.assertEqual((over['status'], over['calls']), ('episode_over', 2))
        with self.assertRaises(ValueError):
            self.ns['hold_position'](5, mode='spin')


if __name__ == '__main__':
    unittest.main()
