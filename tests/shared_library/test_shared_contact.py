import unittest

import numpy as np

from shared_support import FakeRobot


class PushStrokeTests(unittest.TestCase):
    def setUp(self):
        self.robot = FakeRobot()
        self.ns = self.robot.load()
        self.start, self.end = [0.3, 0.1, 0.02], [0.4, 0.1, 0.02]

    def test_sequence_and_default_separation(self):
        result = self.ns['push_stroke']('left', self.start, self.end, yaw=15)
        self.assertEqual(result['status'], 'stroke_complete')
        self.assertEqual(self.robot.kinds(), ['move', 'move', 'pose', 'move', 'move'])
        targets = [m[2] for m in self.robot.moves()]
        np.testing.assert_allclose(targets, [[0.3, 0.1, 0.07], self.start, self.end, [0.38, 0.1, 0.02]])
        hover, lower, stroke, retreat = [m[3] for m in self.robot.moves()]
        self.assertTrue(lower['precision'] and lower['stop_on_contact'])
        self.assertEqual((stroke['path'], stroke['translation_step'], stroke['position_tolerance']),
                         ('line', 0.005, 0.0015))
        self.assertEqual(retreat['path'], 'line')
        self.assertTrue(all(m[3]['grip'] == 0.0 and m[3]['pitch'] == 90.0 and m[3]['yaw'] == 15.0
                            for m in self.robot.moves()))
        self.assertEqual(self.robot.checkpoints('pose')[0][3]['tolerance'], 0.003)

    def test_refusals_and_short_circuits(self):
        with self.assertRaises(ValueError):
            self.ns['push_stroke']('left', self.start, [0.4, 0.1, 0.03], yaw=0)
        with self.assertRaises(ValueError):
            self.ns['push_stroke']('left', self.start, self.end, yaw=0, retreat_xyz=[0.4, 0.1, 0.05])
        self.robot.reach = lambda arm, xyz, o: (xyz[0] != 0.4, 1.0)
        refused = self.ns['push_stroke']('left', self.start, self.end, yaw=0)
        self.assertEqual((refused['status'], refused['refused']), ('reach_refused', 'end'))
        self.assertEqual(self.robot.moves(), [])
        self.robot.reach = lambda arm, xyz, o: (True, 1.0)
        for stage, moves, status in (('push_lower', 2, 'lower_failed'), ('push_stroke', 3, 'stroke_failed'),
                                     ('push_retreat', 4, 'retreat_failed')):
            robot = FakeRobot()
            robot.outcomes = {stage: 'blocked'}
            result = robot.load()['push_stroke']('left', self.start, self.end, yaw=0)
            self.assertEqual((result['status'], len(robot.moves())), (status, moves))


class PairedPushTests(unittest.TestCase):
    def setUp(self):
        self.robot = FakeRobot()
        self.ns = self.robot.load()

    def test_synchronous_translation_and_checks(self):
        result = self.ns['paired_push']([0.3, 0.2, 0.3], [0.3, -0.2, 0.3], [0.05, 0.0], left_yaw=0, right_yaw=90)
        self.assertEqual(result['status'], 'stroke_complete')
        (_, left, right), = self.robot.entries('both')
        self.assertEqual((left['xyz'], right['xyz']), ([0.35, 0.2, 0.3], [0.35, -0.2, 0.3]))
        self.assertEqual((left['path'], left['translation_step'], left['reserve_native'], right['yaw']),
                         ('line', 0.01, 40, 90.0))
        self.assertEqual([c[3]['arm'] for c in self.robot.checkpoints('pose')], ['left', 'right'])

    def test_refusals(self):
        off = self.ns['paired_push']([0.31, 0.2, 0.3], [0.3, -0.2, 0.3], [0.05, 0.0], left_yaw=0, right_yaw=0)
        self.assertEqual((off['status'], off['arm']), ('not_at_start', 'left'))
        self.robot.outcomes = {'paired_push_right': 'stalled'}
        failed = self.ns['paired_push']([0.3, 0.2, 0.3], [0.3, -0.2, 0.3], [0.05, 0.0], left_yaw=0, right_yaw=0)
        self.assertEqual(failed['status'], 'right_failed')
        self.assertEqual(self.robot.checkpoints(), [])
        with self.assertRaises(ValueError):
            self.ns['paired_push']([0.3, 0.2, 0.3], [0.3, -0.2, 0.3], [0.05, 0.0], left_yaw=0, right_yaw=0,
                                   step_m=0.02)


class PressTests(unittest.TestCase):
    def setUp(self):
        self.robot = FakeRobot()
        self.ns = self.robot.load()
        self.top = [0.3, 0.1, 0.05]

    def result(self, push_z=0.045, push='blocked', back_z=0.1, back='tracking_reached'):
        return {'status': push, 'hover': {'status': 'tracking_reached'},
                'push': {'status': push, 'actual_xyz': [0.3, 0.1, push_z]},
                'back': {'status': back, 'actual_xyz': [0.3, 0.1, back_z]}}

    def test_evidence_statuses(self):
        self.robot.press_result = self.result()
        ok = self.ns['press_verified']('left', self.top)
        self.assertEqual((ok['status'], ok['tip_descent_m'], ok['event_verified']),
                         ('cycle_executed_check_event', 0.018, False))
        (_, arm, xyz, options), = self.robot.entries('press')
        self.assertEqual((xyz, options['depth'], options['grip'], options['hover']), (self.top, 0.01, 0.0, 0.05))
        cases = ((self.result(push_z=0.065), {'fingertip_extension': 0.01}, 'compression_uncertain'),
                 (self.result(back_z=0.11), {}, 'release_uncertain'),
                 (self.result(back='stalled'), {}, 'release_uncertain'),
                 (self.result(push='stalled'), {}, 'push_failed'),
                 ({'status': 'hover_failed', 'hover': {'status': 'stalled'}}, {}, 'hover_failed'))
        for press, kwargs, status in cases:
            self.robot.press_result = press
            self.assertEqual(self.ns['press_verified']('left', self.top, **kwargs)['status'], status)

    def test_refusals(self):
        self.robot.reach = lambda arm, xyz, o: (False, None)
        self.assertEqual(self.ns['press_verified']('left', self.top)['status'], 'reach_uncertain')
        self.assertEqual(self.robot.entries('press'), [])
        with self.assertRaises(ValueError):
            self.ns['press_verified']('left', self.top, hover=0.01)


class TapTests(unittest.TestCase):
    def setUp(self):
        self.robot = FakeRobot()
        self.ns = self.robot.load()
        self.low = [0.3, 0.1, 0.05]

    def test_tap_lift_and_retention(self):
        result = self.ns['tap_and_lift']('left', self.low, yaw=0, pitch=70, lift_m=0.06, support_z=0.0)
        self.assertEqual(result['status'], 'tap_complete_unverified')
        self.assertEqual(self.robot.kinds(), ['move', 'pose', 'move', 'mark', 'move', 'lift_retained'])
        strike = self.robot.moves()[1][3]
        self.assertTrue(strike['precision'] and strike['stop_on_contact'] and strike['final'] is False)
        np.testing.assert_allclose(self.robot.moves()[2][2], [0.3, 0.1, 0.11])

    def test_blocked_final_and_failures(self):
        self.robot.outcomes = {'tap_strike': {'status': 'blocked', 'actual_xyz': [0.3, 0.1, 0.06]}}
        blocked = self.ns['tap_and_lift']('left', self.low, yaw=0, pitch=90, lift_m=0.06)
        self.assertEqual(blocked['status'], 'contact_review_required')
        np.testing.assert_allclose(self.robot.moves()[-1][2], [0.3, 0.1, 0.12])
        robot = FakeRobot()
        final = robot.load()['tap_and_lift']('left', self.low, yaw=0, pitch=90, lift_m=0.06, final=True)
        self.assertEqual((final['status'], len(robot.moves())), ('strike_complete_unverified', 2))
        self.assertTrue(robot.moves()[1][3]['final'])
        for outcome, status in (('stalled', 'strike_failed'), ('episode_over', 'episode_over')):
            robot = FakeRobot()
            robot.outcomes = {'tap_strike': outcome}
            self.assertEqual(robot.load()['tap_and_lift']('left', self.low, yaw=0, pitch=90, lift_m=0.06)['status'],
                             status)
        with self.assertRaises(ValueError):
            self.ns['tap_and_lift']('left', self.low, yaw=0, pitch=90, lift_m=0.02, support_z=0.0)


if __name__ == '__main__':
    unittest.main()
