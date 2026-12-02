"""Task skill code for play_tic_tac_toe: preloaded after the shared library into every program; see SKILL.md §4."""

import math
import numpy as np


# ==== ring_placement

"""Measured release geometry and guarded placement for a retained circular ring."""


def ring_release_target(source_pose, grasp_z, grasp_xyz, held_xyz, cell_xyz,
                        board_top, seating_gap=0.003, max_offset=0.012):
    """Convert the desired ring centre/support height into a grasp-frame target."""
    grasp = np.asarray(grasp_xyz, dtype=float)
    held = np.asarray(held_xyz, dtype=float)
    cell = np.asarray(cell_xyz, dtype=float)
    if any(point.shape != (3,) or not np.all(np.isfinite(point))
           for point in (grasp, held, cell)):
        raise ValueError('Expected three finite world coordinates per point')
    values = np.asarray([grasp_z, board_top, seating_gap, max_offset,
                         source_pose['top_z'], source_pose['height_m']], dtype=float)
    if not np.all(np.isfinite(values)) or max_offset <= 0 or seating_gap < 0:
        raise ValueError('Invalid release geometry')
    if source_pose['height_m'] <= 0:
        raise ValueError('Use the source thickness measured before pickup')
    offset = grasp[:2] - held[:2]
    if np.linalg.norm(offset) >= max_offset:
        raise ValueError('Held offset too large: inspect retention and object identity')
    target = cell.copy()
    target[:2] += offset
    source_bottom = source_pose['top_z'] - source_pose['height_m']
    target[2] = board_top + grasp_z - source_bottom + seating_gap
    return target


def place_measured_ring(arm, source_pose, pick_result, held_xyz, cell_xyz,
                        board_top, clearance=0.045, retreat=0.04,
                        seating_gap=0.003, max_offset=0.012, label='ring_place'):
    """Place an already verified retained ring without changing its current yaw."""
    if arm not in ('left', 'right') or clearance < 0 or retreat < 0:
        raise ValueError('Invalid arm or clearance')
    grasp, yaw = grasp_point(arm)
    target = ring_release_target(source_pose, pick_result['grasp_z'], grasp,
                                 held_xyz, cell_xyz, board_top,
                                 seating_gap=seating_gap, max_offset=max_offset)
    for stage, height in (('release', 0.0), ('carry', clearance), ('retreat', retreat)):
        point = target + np.asarray([0.0, 0.0, height])
        reach = check_reach(point, yaw=yaw, pitch=90, arms=[arm])
        reachable = reach.get(arm, {}).get('reachable')
        checkpoint(label + '_' + stage + '_reachable', reachable == True,
                   evidence=reach)
    return place(arm, target, yaw=yaw, clearance=clearance,
                 retreat=retreat, label=label)


# ==== turn_handoff

"""Bounded, open-gripper holds at measured reset EE poses; no automatic return."""


def hold_at_saved_home(home_poses, ticks, remaining_steps, reserve_steps,
                       tolerance=0.02, orientation_degrees=5.0):
    """Advance the scripted opponent; completion must be checked in the images."""
    if ticks < 0 or remaining_steps < 0 or reserve_steps < 0:
        raise ValueError('Action counts and reserve must be nonnegative')
    if tolerance <= 0 or orientation_degrees <= 0:
        raise ValueError('Home tolerances must be positive')
    count = min(int(ticks), max(0, int(remaining_steps) - int(reserve_steps)))
    state = get_observation()['state']
    action = {}
    for arm in ('left', 'right'):
        goal = np.asarray(home_poses[arm], dtype=float)
        actual = np.asarray(state[arm + '_ee_pose'], dtype=float)
        if (goal.shape != (7,) or actual.shape != (7,)
                or not np.all(np.isfinite(goal)) or not np.all(np.isfinite(actual))):
            raise ValueError('Expected finite EE poses [x,y,z,qw,qx,qy,qz]')
        if np.linalg.norm(goal[3:]) == 0 or np.linalg.norm(actual[3:]) == 0:
            raise ValueError('Zero quaternion')
        position_error = float(np.linalg.norm(actual[:3] - goal[:3]))
        cosine = abs(float(np.dot(actual[3:] / np.linalg.norm(actual[3:]),
                                  goal[3:] / np.linalg.norm(goal[3:]))))
        rotation_error = math.degrees(2 * math.acos(min(1.0, cosine)))
        checkpoint('hold_' + arm + '_home',
                   position_error <= tolerance and rotation_error <= orientation_degrees,
                   evidence={'position_error_m': position_error,
                             'rotation_error_degrees': rotation_error})
        action[arm + '_ee_pose'] = goal.copy()
        action[arm + '_ee_joint_state'] = [1.0]
    for index in range(count):
        obs, reward, terminated, truncated, info = step(action)
        if terminated or truncated:
            return {'status': 'episode_over', 'calls': index + 1, 'info': info}
    return {'status': 'held_home' if count else 'budget_reserved', 'calls': count,
            'opponent_finished': 'unknown_check_images'}
