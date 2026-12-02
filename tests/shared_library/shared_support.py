"""Offline harness for the packaged shared library: loads the flat files into one namespace with stubs.

FakeRobot enforces the library contract on every call: move_to has an explicit frame, on_stall='return' and a
checkpoint-safe label that is never reused; checkpoint kinds are the host's four; marks are unique and
lift_retained refers to an earlier mark. It never simulates physics beyond moving the grasp point.
"""
import math
import re
from pathlib import Path
from unittest.mock import Mock

import numpy as np

LIBRARY = Path(__file__).resolve().parents[2] / 'knowin_agent' / 'library' / 'shared'
ORDER = ('geometry', 'guards', 'perception', 'held_object', 'transfer', 'contact', 'origin', 'wrist_view',
         'conveyor')
HARNESS_NAMES = ('move_to', 'set_gripper', 'check_reach', 'checkpoint', 'pick', 'place', 'press_at', 'look_down',
                 'locate', 'grasp_point', 'release_yaw', 'both', 'wait', 'step', 'budget_panel', 'subgoal_done',
                 'get_observation', 'grasp_height', 'current_pitch', 'inspect', 'observe')
KINDS = ('mark', 'native_reserve', 'pose', 'lift_retained')
NAME = re.compile(r'[A-Za-z0-9_-]{1,40}')
OFFSET = [0.0, 0.0, 0.1]


def load(*modules, **stubs):
    """All library modules (or the named ones) exec'd into one namespace; unstubbed harness calls fail."""
    namespace = {name: Mock(side_effect=AssertionError('unexpected call: ' + name)) for name in HARNESS_NAMES}
    namespace.update(np=np, numpy=np, math=math, GRASP_OFFSET=list(OFFSET), FINGERTIP_BEYOND_GRASP_M=0.013,
                     WRIST_CAMERAS={'left': 'cam_left_wrist', 'right': 'cam_right_wrist'})
    namespace.update(stubs)
    for module in modules or ORDER:
        exec((LIBRARY / (module + '.py')).read_text(), namespace)
    return namespace


def camera(origin=(0.0, 0.0, 2.0), rotation=None, focal=100.0, center=50.0):
    transform = np.eye(4)
    transform[:3, :3] = np.diag([1.0, -1.0, -1.0]) if rotation is None else rotation
    transform[:3, 3] = origin
    return {'intrinsics': np.array([[focal, 0.0, center], [0.0, focal, center], [0.0, 0.0, 1.0]]),
            'extrinsics_world': transform}


def observation(**cameras):
    return {'camera_calibration': cameras or {'cam_head': camera()}}


class FakeRobot:
    def __init__(self, yaw=0.0, opening=0.4, pitch=90.0):
        self.grasp = {'left': np.array([0.3, 0.2, 0.3]), 'right': np.array([0.3, -0.2, 0.3])}
        self.yaw = {'left': float(yaw), 'right': float(yaw)}
        self.quaternion = {'left': [1.0, 0.0, 0.0, 0.0], 'right': [1.0, 0.0, 0.0, 0.0]}
        self.opening = {'left': float(opening), 'right': float(opening)}
        self.joints = {'left': np.zeros(6), 'right': np.zeros(6)}
        self.pitch = float(pitch)
        self.log = []
        self.outcomes = {}
        self.reach = lambda arm, xyz, options: (True, 10.0)
        self.labels = set()
        self.marks = set()
        self.pick_result = None
        self.press_result = None
        self.located = {}
        self.view = None
        self.panel = {'native_steps_used': 100, 'native_steps_remaining': 500, 'return_to_origin_estimate': 20,
                      'at_origin_for_scoring': True, 'origin_distance': {'left': {'position_m': 0.0}}}
        self.terminate_after = None

    # -- harness stubs ---------------------------------------------------------------------------------
    def outcome(self, label):
        """outcomes maps a label prefix (e.g. 'place_carry') to a status or result dict; longest prefix wins."""
        matches = [token for token in self.outcomes if (label + '_').startswith(token + '_')]
        return self.outcomes[max(matches, key=len)] if matches else 'tracking_reached'

    def move_to(self, arm, xyz, quaternion=None, **options):
        assert options.get('on_stall') == 'return', options
        assert options.get('frame') in ('grasp', 'ee'), options
        label = options.get('label')
        assert isinstance(label, str) and NAME.fullmatch(label), label
        assert label not in self.labels, 'label reused: ' + label
        self.labels.add(label)
        if quaternion is not None:
            options['quaternion'] = list(quaternion)
        target = [float(v) for v in xyz]
        self.log.append(('move', arm, target, options))
        outcome = self.outcome(label)
        result = {'status': outcome} if isinstance(outcome, str) else dict(outcome)
        if 'actual_xyz' not in result:
            result['actual_xyz'] = target if result['status'] == 'tracking_reached' else self.grasp[arm].tolist()
        self.grasp[arm] = np.asarray(result['actual_xyz'], dtype=float)
        if 'opening' in result:
            self.opening[arm] = float(result['opening'])
        if options.get('yaw') is not None:
            self.yaw[arm] = float(options['yaw'])
        if options.get('quaternion') is not None:
            self.quaternion[arm] = list(options['quaternion'])
        result.update(position_error_mm=0.5, calls=4, track='t1', requested_pose=[0] * 7, arm=arm)
        return result

    def check_reach(self, xyz, quaternion=None, *, frame='grasp', arms=('left', 'right'), **options):
        options = dict(options, quaternion=quaternion, frame=frame)
        self.log.append(('reach', tuple(arms), [float(v) for v in xyz], options))
        out = {}
        for arm in arms:
            reachable, travel = self.reach(arm, [float(v) for v in xyz], options)
            out[arm] = {'reachable': reachable, 'joint_travel_deg': travel, 'variants': []}
        return out

    def checkpoint(self, name, kind, **params):
        assert isinstance(name, str) and NAME.fullmatch(name), name
        assert kind in KINDS, kind
        if kind == 'mark':
            if name in self.marks:
                raise ValueError('mark already exists: ' + name)
            self.marks.add(name)
        if kind == 'lift_retained':
            assert params['before'] in self.marks, params
        if kind == 'native_reserve':
            assert type(params['min_remaining']) is int, params
        if kind == 'pose':
            assert 0 < params['tolerance'] <= 0.1 and params.get('frame', 'ee') in ('ee', 'grasp'), params
        self.log.append(('checkpoint', name, kind, params))
        return {'name': name, 'kind': kind, 'passed': True}

    def grasp_point(self, arm):
        return self.grasp[arm].copy(), self.yaw[arm]

    def get_observation(self):
        state = {}
        for arm in ('left', 'right'):
            state[arm + '_ee_pose'] = np.concatenate([self.grasp[arm] - np.asarray(OFFSET), self.quaternion[arm]])
            state[arm + '_arm_joint_state'] = self.joints[arm].copy()
            state[arm + '_ee_joint_state'] = np.array([self.opening[arm]])
        return {'state': state}

    def set_gripper(self, arm, command, **options):
        self.log.append(('gripper', arm, command, options))
        if command >= 0.5:
            self.opening[arm] = 1.0
        return {'status': 'command_sent', 'width': self.opening[arm], 'calls': 2, 'commanded': command}

    def grasp_height(self, pose, depth=None):
        top = float(pose['top_z'])
        return top - (min(0.02, 0.5 * float(pose['height_m'])) if depth is None else float(depth))

    def current_pitch(self, arm):
        return self.pitch

    def pick(self, arm, pose, **options):
        self.log.append(('pick', arm, pose, options))
        z = self.grasp_height(pose, options.get('depth'))
        result = {'status': 'lifted', 'holding': 'yes', 'yaw': options.get('yaw'), 'pitch': 90.0, 'grasp_z': z,
                  'descend': {'status': 'tracking_reached', 'position_error_m': 0.001, 'track': 'x'},
                  'close': {'status': 'command_sent', 'holding': 'yes', 'width': 0.4},
                  'lift': {'status': 'tracking_reached'}}
        result.update(self.pick_result or {})
        self.grasp[arm] = np.array([pose['center_xyz'][0], pose['center_xyz'][1], z + options.get('lift', 0.06)])
        if result.get('yaw') is not None:
            self.yaw[arm] = float(result['yaw'])
        return result

    def press_at(self, arm, xyz, **options):
        self.log.append(('press', arm, list(xyz), options))
        return self.press_result

    def both(self, left=None, right=None):
        self.log.append(('both', left, right))
        out = {'ticks': 5}
        for arm, command in (('left', left), ('right', right)):
            if command is not None:
                out[arm] = self.move_to(arm, **command)
        return out

    def wait(self, tracks=None, ticks=None, seconds=None):
        self.log.append(('wait', ticks))
        return {'waited_ticks': ticks, 'tracks': []}

    def step(self, action):
        self.log.append(('step', {k: np.asarray(v, dtype=float).copy() for k, v in action.items()}))
        for arm in ('left', 'right'):
            if arm + '_arm_joint_state' in action:
                self.joints[arm] = np.asarray(action[arm + '_arm_joint_state'], dtype=float).copy()
        steps = len(self.entries('step'))
        over = self.terminate_after is not None and steps >= self.terminate_after
        return self.get_observation(), 0.0, over, False, {}

    def budget_panel(self):
        return dict(self.panel)

    def locate(self, text, camera='head', pixel=None, max_objects=1):
        self.log.append(('locate', text, camera, pixel, max_objects))
        objects = self.located.get(camera, [])
        return {'status': 'located' if objects else 'not_found', 'objects': objects,
                'object_pose': objects[0]['object_pose'] if objects else None}

    def look_down(self, arm, xyz, **options):
        self.log.append(('look_down', arm, list(xyz), options))
        return self.view or {'status': 'tracking_reached', 'camera': 'wrist_l', 'camera_tilt_deg': 2.0,
                             'move': {'status': 'tracking_reached', 'calls': 6, 'track': 'x'}}

    def subgoal_done(self, name):
        self.log.append(('subgoal', name))
        return {'status': 'recorded'}

    # -- helpers -----------------------------------------------------------------------------------------
    def namespace(self):
        names = ('move_to', 'check_reach', 'checkpoint', 'grasp_point', 'get_observation', 'set_gripper',
                 'grasp_height', 'current_pitch', 'pick', 'press_at', 'both', 'wait', 'step', 'budget_panel',
                 'locate', 'look_down', 'subgoal_done')
        return {name: getattr(self, name) for name in names}

    def load(self):
        return load(**self.namespace())

    def entries(self, kind):
        return [entry for entry in self.log if entry[0] == kind]

    def moves(self):
        return self.entries('move')

    def checkpoints(self, kind=None):
        return [entry for entry in self.entries('checkpoint') if kind is None or entry[2] == kind]

    def kinds(self):
        return [entry[0] if entry[0] != 'checkpoint' else entry[2] for entry in self.log if entry[0] != 'reach']


def obj(center, top_z, height=0.04, length=0.05, width=0.03, grasp_yaw=0.0, ref='r1'):
    return {'ref': ref, 'xyz': [center[0], center[1], top_z],
            'object_pose': {'center_xyz': list(center), 'top_z': top_z, 'height_m': height, 'length_m': length,
                            'width_m': width, 'long_axis_deg': 0.0, 'grasp_yaw': grasp_yaw,
                            'closing_heading_deg': grasp_yaw}}
