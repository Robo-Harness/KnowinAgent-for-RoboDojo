import unittest

import numpy as np

from shared_support import FakeRobot, obj


def pose(grasp_yaw=30.0):
    return obj([0.3, 0.2, 0.02], 0.04, height=0.04, grasp_yaw=grasp_yaw)['object_pose']


class PreflightRouteTests(unittest.TestCase):
    def setUp(self):
        self.robot = FakeRobot(yaw=12.0)
        self.ns = self.robot.load()
        self.points = [[0.3, 0.2, 0.1], [0.4, 0.0, 0.1]]

    def test_chooses_least_travel_fully_reachable_yaw(self):
        self.robot.reach = lambda arm, xyz, o: (True, {0.0: 30.0, 90.0: 10.0}[o['yaw']])
        route = self.ns['preflight_route']('left', self.points, yaws=[0.0, 90.0], pitch=70)
        self.assertEqual((route['status'], route['yaw'], route['confirmed']), ('reachable', 90.0, [0.0, 90.0]))
        self.assertEqual(route['joint_travel_deg'], 20.0)
        self.assertTrue(all(e[3]['pitch'] == 70.0 and e[3]['frame'] == 'grasp' for e in self.robot.entries('reach')))
        self.robot.reach = lambda arm, xyz, o: (not (o['yaw'] == 90.0 and xyz[0] == 0.4), 5.0)
        route = self.ns['preflight_route']('left', self.points, yaws=[0.0, 90.0])
        self.assertEqual((route['yaw'], route['confirmed']), (0.0, [0.0]))

    def test_not_confirmed_quaternion_and_current_yaw(self):
        self.robot.reach = lambda arm, xyz, o: ('unknown', None)
        route = self.ns['preflight_route']('left', self.points, yaw=5.0)
        self.assertEqual((route['status'], route['yaw']), ('route_not_confirmed', None))
        self.assertEqual(len(route['checks']), 1)
        self.robot.reach = lambda arm, xyz, o: (True, 1.0)
        route = self.ns['preflight_route']('left', self.points, quaternion=[0, 1, 0, 0], frame='ee')
        self.assertEqual((route['status'], route['yaw']), ('reachable', None))
        self.assertEqual(self.robot.entries('reach')[-1][3]['quaternion'], [0.0, 1.0, 0.0, 0.0])
        self.assertEqual(self.ns['preflight_route']('left', self.points)['yaw'], 12.0)
        with self.assertRaises(ValueError):
            self.ns['preflight_route']('left', [])


class PickVerifiedTests(unittest.TestCase):
    def setUp(self):
        self.robot = FakeRobot()
        self.robot.reach = lambda arm, xyz, o: (True, 10.0 if o.get('yaw') == 30.0 else 20.0)
        self.ns = self.robot.load()

    def test_close_then_mark_then_guarded_lift(self):
        result = self.ns['pick_verified']('left', pose(), support_z=0.0)
        self.assertEqual(result['status'], 'lifted_unverified')
        self.assertEqual(result['retention'], 'finger_heuristic_only')
        self.assertEqual(self.robot.kinds(), ['pick', 'mark', 'move', 'lift_retained'])
        (_, _, _, options), = self.robot.entries('pick')
        self.assertEqual((options['yaw'], options['lift'], options['hover']), (30.0, 0.0, 0.05))
        (_, arm, target, move), = self.robot.moves()
        np.testing.assert_allclose(target, [0.3, 0.2, 0.08])
        self.assertEqual((move['yaw'], move['pitch'], move['frame'], move['grip']), (30.0, 90.0, 'grasp', 0))
        mark = self.robot.checkpoints('mark')[0][1]
        retained = self.robot.checkpoints('lift_retained')[0][3]
        self.assertEqual(retained, {'arm': 'left', 'before': mark, 'source': [0.3, 0.2, 0.02], 'support_z': 0.0})
        self.assertNotIn('track', result['lift'])
        again = self.ns['pick_verified']('left', pose(), support_z=0.0)
        self.assertEqual(again['status'], 'lifted_unverified')
        self.assertEqual(len(self.robot.marks), 2)

    def test_preflight_refusals_do_not_move(self):
        self.robot.reach = lambda arm, xyz, o: (False, None)
        self.assertEqual(self.ns['pick_verified']('left', pose(), support_z=0.0)['status'], 'reach_unconfirmed')
        self.robot.reach = lambda arm, xyz, o: (o['yaw'] == 30.0 or xyz[2] < 0.03, 10.0)
        risky = self.ns['pick_verified']('left', pose(), support_z=0.0)
        self.assertEqual(risky['status'], 'reach_unconfirmed')
        self.assertIn('equivalent yaw', risky['reason'])
        self.assertEqual(self.robot.entries('pick'), [])
        self.robot.reach = lambda arm, xyz, o: (o['yaw'] == -150.0, 10.0)
        safe = self.ns['pick_verified']('left', pose(), support_z=0.0)
        self.assertEqual(safe['status'], 'lifted_unverified')
        self.assertEqual(self.robot.entries('pick')[0][3]['yaw'], -150.0)

    def test_pick_failures_and_guards(self):
        self.robot.pick_result = {'status': 'missed', 'holding': 'no'}
        self.assertEqual(self.ns['pick_verified']('left', pose(), support_z=0.0)['status'], 'pick_failed')
        self.robot.pick_result = {'status': 'lift_failed', 'lift': {'status': 'dropped'}}
        self.assertEqual(self.ns['pick_verified']('left', pose(), support_z=0.0)['status'], 'lift_failed')
        self.robot.pick_result = {'pitch': 80.0}
        self.assertEqual(self.ns['pick_verified']('left', pose(), support_z=0.0, require_vertical=True)['status'],
                         'tilted_grasp')
        self.robot.pick_result = {'descend': {'status': 'blocked', 'position_error_m': 0.02}}
        short = self.ns['pick_verified']('left', pose(), support_z=0.0, max_descend_error_m=0.01)
        self.assertEqual((short['status'], short['descend_error_m']), ('descend_short', 0.02))
        self.assertEqual(self.robot.checkpoints(), [])
        self.assertEqual(self.robot.moves(), [])

    def test_zero_lift_stall_still_guarded(self):
        self.robot.pick_result = {'status': 'lift_failed', 'lift': {'status': 'stalled'}}
        self.assertEqual(self.ns['pick_verified']('left', pose(), support_z=0.0)['status'], 'lifted_unverified')

    def test_lift_failure_opening_and_unguarded(self):
        self.robot.outcomes = {'pick_lift': 'stalled'}
        failed = self.ns['pick_verified']('left', pose(), support_z=0.0)
        self.assertEqual((failed['status'], failed['lift']['status']), ('lift_failed', 'stalled'))
        self.assertEqual(self.robot.checkpoints('lift_retained'), [])
        self.robot.outcomes = {}
        suspect = self.ns['pick_verified']('left', pose(), support_z=0.0, min_opening=0.5)
        self.assertEqual((suspect['status'], suspect['opening']), ('retention_suspect', 0.4))
        self.robot.log.clear()
        plain = self.ns['pick_verified']('left', pose(), support_z=0.0, guarded_lift=False, lift=0.07)
        self.assertEqual(plain['status'], 'lifted_unverified')
        self.assertEqual(self.robot.kinds(), ['mark', 'pick', 'lift_retained'])
        self.assertEqual(self.robot.entries('pick')[0][3]['lift'], 0.07)


class ExtendAndStagesTests(unittest.TestCase):
    def setUp(self):
        self.robot = FakeRobot()
        self.robot.quaternion['left'] = [0.9, 0.0, 0.3, 0.1]
        self.ns = self.robot.load()

    def test_extend_lift(self):
        extend = self.ns['extend_lift']
        self.assertEqual(extend('left', 0.31, source_xyz=[0, 0, 0], support_z=0.0)['status'], 'insufficient_extension')
        self.robot.reach = lambda arm, xyz, o: ('unknown', None)
        self.assertEqual(extend('left', 0.4, source_xyz=[0, 0, 0], support_z=0.0)['status'], 'reach_unconfirmed')
        self.robot.reach = lambda arm, xyz, o: (True, 1.0)
        result = extend('left', 0.4, source_xyz=[0, 0, 0], support_z=0.0)
        self.assertEqual(result['status'], 'extended_unverified')
        (_, _, target, options), = self.robot.moves()
        self.assertEqual(target, [0.3, 0.2, 0.4])
        self.assertEqual((options['quaternion'], options['grip']), ([0.9, 0.0, 0.3, 0.1], 0))
        self.assertEqual(self.robot.kinds(), ['mark', 'move', 'lift_retained'])
        self.robot.outcomes = {'extend': 'stalled'}
        self.assertEqual(extend('left', 0.5, source_xyz=[0, 0, 0], support_z=0.0)['status'], 'extend_failed_holding')

    def stages(self):
        return [{'xyz': [0.3, 0.2, 0.35]}, {'xyz': [0.35, 0.1, 0.35], 'yaw': 10, 'pitch': 60},
                {'xyz': [0.4, 0.0, 0.3], 'quaternion': [0, 1, 0, 0]}]

    def test_preflight_then_stages_with_pose_checks(self):
        result = self.ns['move_stages']('left', self.stages(), translation_step=0.01)
        self.assertEqual(result['status'], 'stages_reached')
        moves = self.robot.moves()
        self.assertEqual([m[3].get('quaternion') for m in moves], [[0.9, 0.0, 0.3, 0.1], None, [0.0, 1.0, 0.0, 0.0]])
        self.assertEqual((moves[1][3]['yaw'], moves[1][3]['pitch'], moves[1][3]['roll']), (10.0, 60.0, 0.0))
        self.assertTrue(all(m[3]['path'] == 'line' and m[3]['translation_step'] == 0.01 for m in moves))
        self.assertEqual(self.robot.kinds(), ['move', 'pose', 'move', 'pose', 'move', 'pose'])

    def test_short_circuits_and_retention(self):
        self.robot.reach = lambda arm, xyz, o: (xyz[0] != 0.35, 1.0)
        refused = self.ns['move_stages']('left', self.stages())
        self.assertEqual((refused['status'], refused['stage']), ('reach_unconfirmed', 1))
        self.assertEqual(self.robot.moves(), [])
        self.robot.reach = lambda arm, xyz, o: (True, 1.0)
        self.robot.outcomes = {'stages_1': 'stalled'}
        failed = self.ns['move_stages']('left', self.stages(), retention={'source_xyz': [0, 0, 0], 'support_z': 0})
        self.assertEqual(failed['status'], 'stage_1_failed_holding')
        self.assertEqual(len(self.robot.moves()), 2)
        self.assertEqual(self.robot.checkpoints('lift_retained'), [])
        self.robot.outcomes = {'carry_2': {'status': 'tracking_reached', 'opening': 0.2}}
        changed = self.ns['move_stages']('left', self.stages(), retention={'source_xyz': [0, 0, 0], 'support_z': 0},
                                         label='carry')
        self.assertEqual((changed['status'], changed['opening_before'], changed['opening_after']),
                         ('retention_changed', 0.4, 0.2))
        with self.assertRaises(ValueError):
            self.ns['move_stages']('left', [{'xyz': [0, 0, 0.3], 'pitch': 60}])


class PlaceStagedTests(unittest.TestCase):
    def setUp(self):
        self.robot = FakeRobot()
        self.robot.grasp['left'] = np.array([0.3, 0.2, 0.15])
        self.robot.quaternion['left'] = [0.9, 0.0, 0.4, 0.0]
        self.ns = self.robot.load()
        self.target = [0.5, 0.0, 0.05]

    def labels(self):
        return [m[3]['label'].rsplit('_', 1)[0] for m in self.robot.moves()]

    def test_keeps_current_orientation_and_stage_order(self):
        result = self.ns['place_staged']('left', self.target)
        self.assertEqual(result['status'], 'released_unverified')
        self.assertEqual(self.labels(), ['place_raise', 'place_carry', 'place_lower', 'place_retreat'])
        self.assertEqual(self.robot.kinds(), ['move', 'move', 'move', 'gripper', 'move'])
        for _, _, _, options in self.robot.moves():
            self.assertEqual(options['quaternion'], [0.9, 0.0, 0.4, 0.0])
            self.assertNotIn('pitch', options)
        targets = [m[2] for m in self.robot.moves()]
        np.testing.assert_allclose(targets, [[0.3, 0.2, 0.15], [0.5, 0.0, 0.15], self.target, [0.5, 0.0, 0.11]])
        lower = self.robot.moves()[2][3]
        self.assertTrue(lower['precision'] and lower['stop_on_contact'])
        self.assertEqual(self.robot.entries('gripper')[0][2:4], (1, {'settle_steps': 6,
                                                                     'label': self.robot.entries('gripper')[0][3]['label']}))
        self.assertEqual(set(result['stages']), {'raise', 'carry', 'lower', 'open', 'retreat'})

    def test_stage_failure_short_circuits_and_keeps_holding(self):
        for stage, moves in (('raise', 1), ('carry', 2), ('lower', 3)):
            robot = FakeRobot()
            robot.outcomes = {'place_' + stage: 'stalled'}
            result = robot.load()['place_staged']('left', self.target)
            self.assertEqual(result['status'], stage + '_failed_holding')
            self.assertEqual(len(robot.moves()), moves)
            self.assertEqual(robot.entries('gripper'), [])
        robot = FakeRobot()
        robot.outcomes = {'place_carry': 'dropped'}
        self.assertEqual(robot.load()['place_staged']('left', self.target)['status'], 'carry_dropped')
        robot = FakeRobot()
        robot.reach = lambda arm, xyz, o: (not 0.1 < xyz[2] < 0.12, 1.0)
        refused = robot.load()['place_staged']('left', self.target)
        self.assertEqual(refused['status'], 'route_not_confirmed_holding')
        self.assertEqual(robot.moves(), [])

    def test_release_guards(self):
        self.robot.outcomes = {'place_lower': {'status': 'blocked', 'actual_xyz': [0.515, 0.0, 0.07]}}
        withheld = self.ns['place_staged']('left', self.target, max_release_error_m=0.01)
        self.assertEqual((withheld['status'], withheld['release_error_m']), ('release_withheld_holding', 0.015))
        self.assertEqual(self.robot.entries('gripper'), [])
        self.robot.outcomes = {'place_lower': {'status': 'blocked', 'actual_xyz': [0.5, 0.0, 0.07]}}
        self.assertEqual(self.ns['place_staged']('left', self.target, open_on_blocked=False)['status'],
                         'contact_unverified_holding')
        self.assertEqual(self.robot.entries('gripper'), [])

    def test_retreat_from_actual_contact_and_failure(self):
        self.robot.outcomes = {'place_lower': {'status': 'blocked', 'actual_xyz': [0.505, 0.0, 0.07]}}
        result = self.ns['place_staged']('left', self.target, retreat=0.05)
        self.assertEqual(result['status'], 'released_unverified')
        np.testing.assert_allclose(self.robot.moves()[-1][2], [0.505, 0.0, 0.12])
        self.assertEqual(self.robot.moves()[-1][3]['grip'], 1)
        self.robot.outcomes = {'place_retreat': 'stalled'}
        self.assertEqual(self.ns['place_staged']('left', self.target)['status'], 'released_retreat_failed')

    def test_explicit_yaw_period_waypoints_and_retention(self):
        self.robot.pitch = 85.0
        travel = {10.0: 40.0, 100.0: 30.0, -170.0: 20.0, -80.0: 10.0}
        self.robot.reach = lambda arm, xyz, o: (True, travel.get(o.get('yaw'), 1.0))
        result = self.ns['place_staged']('left', self.target, yaw=10, period=90, waypoints=[[0.4, 0.1, 0.15]],
                                         retention={'source_xyz': [0.3, 0.2, 0.02], 'support_z': 0.0})
        self.assertEqual((result['status'], result['yaw']), ('released_unverified', -80.0))
        self.assertEqual(self.labels(), ['place_raise', 'place_waypoint_0', 'place_carry', 'place_lower',
                                         'place_retreat'])
        carry = self.robot.moves()[2][3]
        self.assertEqual((carry['yaw'], carry['pitch']), (-80.0, 85.0))
        self.assertEqual(self.robot.moves()[0][3]['quaternion'], [0.9, 0.0, 0.4, 0.0])
        self.assertEqual(self.robot.kinds(), ['mark', 'move', 'move', 'move', 'lift_retained', 'move', 'gripper',
                                              'move'])
        with self.assertRaises(ValueError):
            self.ns['place_staged']('left', self.target, carry_z=0.0)


class TransferObjectTests(unittest.TestCase):
    def setUp(self):
        self.robot = FakeRobot()
        self.robot.reach = lambda arm, xyz, o: (True, 10.0 if o.get('yaw') in (30.0, None) else 20.0)
        self.ns = self.robot.load()

    def test_unproven_stops_after_pick_with_geometry(self):
        result = self.ns['transfer_object']('left', pose(), [0.5, 0.0], 0.1, turn_deg=90)
        self.assertEqual(result['status'], 'lifted_unverified')
        self.assertEqual(len(self.robot.moves()), 1)
        np.testing.assert_allclose(result['release']['xyz'], [0.5, 0.0, 0.123])
        self.assertEqual((result['release_yaw'], result['below_grasp']), (120.0, 0.02))

    def test_proven_runs_whole_chain(self):
        result = self.ns['transfer_object']('left', pose(), [0.5, 0.0], 0.1, proven=True)
        self.assertEqual(result['status'], 'released_unverified')
        labels = [m[3]['label'].rsplit('_', 1)[0] for m in self.robot.moves()]
        self.assertEqual(labels, ['transfer_pick_lift', 'transfer_place_raise', 'transfer_place_carry',
                                  'transfer_place_lower', 'transfer_place_retreat'])
        np.testing.assert_allclose(self.robot.moves()[3][2], [0.5, 0.0, 0.123])
        self.assertEqual(self.robot.moves()[3][3]['yaw'], 30.0)

    def test_failures_stop(self):
        failed = self.ns['transfer_object']('left', pose(), [0.5, 0.0], 0.1, measure_held_text='cube', proven=True)
        self.assertEqual(failed['status'], 'measure_failed_holding')
        self.assertEqual(len(self.robot.moves()), 1)
        self.robot.located = {'wrist_l': [obj([0.31, 0.2, 0.06], 0.1)]}
        measured = self.ns['transfer_object']('left', pose(), [0.5, 0.0], 0.1, measure_held_text='cube')
        np.testing.assert_allclose(measured['release']['xyz'][:2], [0.49, 0.0])
        self.robot.pick_result = {'status': 'missed', 'holding': 'no'}
        self.assertEqual(self.ns['transfer_object']('left', pose(), [0.5, 0.0], 0.1, proven=True)['status'],
                         'pick_failed')


if __name__ == '__main__':
    unittest.main()
