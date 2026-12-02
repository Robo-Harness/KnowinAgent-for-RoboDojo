"""Task skill code for sweep_blocks_random: preloaded after the shared library into every program; see SKILL.md §4."""

import numpy as np


# ==== guarded_cube_pick

def guarded_cube_pick(arm, pose, yaw, hover=0.03, lift=0.04, label='object'):
    """Use measured pose; check entire stroke reach before calling. Returns every failure."""
    result = pick(arm, pose, yaw=yaw, hover=hover, lift=0, label=label)
    if result['status'] != 'lifted' or result.get('holding') != 'yes':
        return {'status': 'pick_failed', 'pick': result}
    mark_name = label + '_closed'
    checkpoint(mark_name, 'mark')
    target = [pose['center_xyz'][0], pose['center_xyz'][1], result['grasp_z'] + lift]
    lifted = move_to(arm, target, yaw=result['yaw'], pitch=result['pitch'],
                     frame='grasp', label=label + '_guarded_lift', on_stall='return')
    if lifted['status'] != 'tracking_reached':
        return {'status': 'lift_failed', 'pick': result, 'lift': lifted}
    checkpoint(label + '_retained', 'lift_retained', arm=arm, before=mark_name,
               source=pose['center_xyz'], support_z=pose['top_z']-pose['height_m'])
    return {'status': 'lifted', 'pick': result, 'lift': lifted, 'grasp_z': result['grasp_z'],
            'yaw': result['yaw'], 'pitch': result['pitch'], 'source_height': pose['height_m']}


# ==== held_release_target

"""Measured held-object offset to a release target; computes only, moves nothing."""


def held_release_target(slot_xy, support_z, grasp_xyz, held_pose,
                        held_height, gap=0.003):
    """World metres, grasp frame. Keep the measured object orientation unchanged."""
    bottom_z = held_pose['top_z'] - held_height
    return [slot_xy[0] - held_pose['center_xyz'][0] + grasp_xyz[0],
            slot_xy[1] - held_pose['center_xyz'][1] + grasp_xyz[1],
            support_z + grasp_xyz[2] - bottom_z + gap]


# ==== pick_and_clear

"""Pick a small tabletop object, then verify retention during a clear retreat."""


def pick_and_clear(arm, pose, yaw, retreat_xyz, hover, lift, label='small_pick'):
    """All coordinates metres in world grasp frame; hover/lift are measured clearances."""
    grasp_z = grasp_height(pose, None)
    source = pose['center_xyz']
    checks = {}
    for stage, xyz in [('grasp', [source[0], source[1], grasp_z]),
                       ('hover', [source[0], source[1], grasp_z + hover]),
                       ('lift', [source[0], source[1], grasp_z + lift]),
                       ('retreat', retreat_xyz)]:
        result = check_reach(xyz, yaw=yaw, pitch=90, arms=[arm])[arm]
        checks[stage] = result
        if result['reachable'] is not True:
            return {'status': 'reach_not_confirmed', 'stage': stage, 'checks': checks}
    picked = pick(arm, pose, yaw=yaw, hover=hover, lift=lift, label=label)
    if picked['status'] != 'lifted':
        return {'status': 'pick_failed', 'pick': picked, 'checks': checks}
    current, current_yaw = grasp_point(arm)
    if float(np.linalg.norm(np.asarray(retreat_xyz)-np.asarray(current))) < 0.03:
        return {'status': 'retreat_too_short', 'pick': picked, 'holding': picked.get('holding')}
    checkpoint(label + '_closed', 'mark')
    moved = move_to(arm, retreat_xyz, yaw=picked['yaw'], pitch=picked['pitch'],
                    frame='grasp', label=label + '_clear', on_stall='return')
    if moved['status'] != 'tracking_reached':
        return {'status': 'retreat_failed', 'pick': picked, 'move': moved}
    checkpoint(label + '_retained', 'lift_retained', arm=arm,
               before=label + '_closed', source=source,
               support_z=pose['top_z']-pose['height_m'])
    return {'status': 'retained_after_clear', 'pick': picked, 'move': moved, 'checks': checks}
