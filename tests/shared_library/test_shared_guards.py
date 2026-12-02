import unittest
from unittest.mock import Mock

from shared_support import NAME, FakeRobot, load


class UniqueLabelTests(unittest.TestCase):
    def setUp(self):
        self.ns = load('geometry', 'guards')

    def test_charset_length_and_uniqueness(self):
        label = self.ns['unique_label']
        names = [label('a.b:c d/é?'), label('x' * 100), label('x' * 100), label(''), label('___'),
                 label('pick'), label('pick_1'), label('pick'), label('pick_1')]
        for name in names:
            self.assertTrue(NAME.fullmatch(name), name)
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(names[0], 'a_b_c_d_1')
        self.assertEqual(len(names[1]), 40)
        self.assertTrue(names[3].startswith('label_'))
        self.assertEqual(names[5:], ['pick_1', 'pick_1_1', 'pick_2', 'pick_1_2'])

    def test_truncated_prefixes_never_collide(self):
        label = self.ns['unique_label']
        names = [label('p' * 50 + str(i % 3)) for i in range(300)]
        names += [label('q' * 60, max_len=12) for _ in range(50)]
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(all(len(n) <= 40 and NAME.fullmatch(n) for n in names))
        self.assertTrue(all(len(n) <= 12 for n in names[300:]))

    def test_max_len_validated_and_counter_per_namespace(self):
        for bad in (7, 41, 10.0, True):
            with self.assertRaises(ValueError):
                self.ns['unique_label']('a', max_len=bad)
        self.assertEqual(self.ns['unique_label']('fresh'), 'fresh_1')
        self.assertEqual(load('geometry', 'guards')['unique_label']('fresh'), 'fresh_1')


class GuardTests(unittest.TestCase):
    def test_guard_raises_with_evidence_and_never_checkpoints(self):
        checkpoint = Mock()
        ns = load('geometry', 'guards', checkpoint=checkpoint)
        self.assertEqual(ns['guard']('held', True, opening=0.4), {'guard': 'held', 'passed': True})
        with self.assertRaises(RuntimeError) as caught:
            ns['guard']('on_pad', 0, error_m=0.02, tolerance=0.005)
        self.assertEqual(str(caught.exception), 'guard_failed: on_pad error_m=0.02 tolerance=0.005')
        checkpoint.assert_not_called()

    def test_reserve_check(self):
        robot = FakeRobot()
        ns = robot.load()
        robot.panel.update(native_steps_remaining=100, return_to_origin_estimate=25)
        ok = ns['reserve_check']('place', 40, margin=10)
        self.assertEqual(ok, {'status': 'ok', 'need': 75, 'remaining': 100})
        (_, name, kind, params), = robot.checkpoints()
        self.assertEqual((kind, params), ('native_reserve', {'min_remaining': 75}))
        self.assertTrue(name.startswith('place_'))
        short = ns['reserve_check']('place', 70)
        self.assertEqual(short, {'status': 'insufficient', 'need': 105, 'remaining': 100})
        self.assertEqual(len(robot.checkpoints()), 1)
        robot.panel['native_steps_remaining'] = None
        self.assertEqual(ns['reserve_check']('place', 500)['status'], 'ok')
        with self.assertRaises(ValueError):
            ns['reserve_check']('place', 2.5)
        self.assertEqual(ns['native_used'](), 100)

    def test_counts_options_and_briefs(self):
        ns = load('geometry', 'guards')
        self.assertEqual(ns['whole_count'](4.0, 'n'), 4)
        for bad in (-1, 1.5, float('nan')):
            with self.assertRaises(ValueError):
                ns['whole_count'](bad, 'n')
        self.assertEqual(ns['reserve_option'](None), {})
        self.assertEqual(ns['reserve_option'](30), {'reserve_native': 30})
        brief = ns['stage_brief']({'status': 'blocked', 'actual_xyz': [0.123456, 0, 1], 'calls': 3, 'track': 'x',
                                   'requested_pose': [0] * 7, 'position_error_mm': 2.0, 'holding': None})
        self.assertEqual(brief, {'status': 'blocked', 'actual_xyz': [0.1235, 0.0, 1.0], 'calls': 3,
                                 'position_error_mm': 2.0})
        self.assertIsNone(ns['stage_brief'](None))
        self.assertTrue(ns['motion_ok']({'status': 'blocked'}, ('tracking_reached', 'blocked')))
        self.assertFalse(ns['motion_ok']({'status': 'stalled'}))


if __name__ == '__main__':
    unittest.main()
