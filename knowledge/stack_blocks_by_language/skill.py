"""Task skill code for stack_blocks_by_language: preloaded after the shared library into every program; see SKILL.md §4."""

import math
import numpy as np


# ==== block_stack

def stack_release_geometry(arm, source_pose, pick_result, held_pose, support_pose,
                           gap_m=0.003, max_offset_m=0.015):
    """No motion: target for an upright square block, using its pre-pick bottom."""
    if pick_result.get('status') != 'lifted' or pick_result.get('holding') != 'yes':
        return {'status': 'invalid_grasp'}
    grasp, current_yaw = grasp_point(arm)
    offset = np.asarray(held_pose['center_xyz'][:2]) - np.asarray(grasp[:2])
    if not np.all(np.isfinite(offset)) or float(np.linalg.norm(offset)) > max_offset_m:
        return {'status': 'offset_requires_review', 'offset_xy': offset.tolist()}
    yaw = release_yaw(current_yaw, held_pose['long_axis_deg'],
                      support_pose['long_axis_deg'], period=90)
    angle = math.radians(yaw-current_yaw)
    rotation = np.array([[math.cos(angle), -math.sin(angle)],
                         [math.sin(angle), math.cos(angle)]])
    xy = np.asarray(support_pose['center_xyz'][:2]) - rotation @ offset
    bottom_offset = pick_result['grasp_z'] - (source_pose['top_z']-source_pose['height_m'])
    if not math.isfinite(bottom_offset) or not 0 < bottom_offset <= source_pose['height_m']:
        return {'status': 'invalid_source_bottom', 'bottom_offset_m': bottom_offset}
    return {'status': 'ready', 'xyz': [float(xy[0]), float(xy[1]),
                                      support_pose['top_z']+bottom_offset+gap_m],
            'yaw': yaw, 'period': 90, 'offset_xy': offset.tolist(),
            'bottom_offset_m': bottom_offset}


def stack_measured_block(arm, source_pose, support_top_xyz, target_heading,
                         source_support_z, clearance, release_gap=0.003,
                         max_xy_correction=0.015, label='stack'):
    """Pick and align; stop before release for a fresh held-object measurement."""
    checkpoint(label+'_before', 'mark')
    picked = pick(arm, source_pose, label=label+'_pick')
    if picked.get('status') != 'lifted' or picked.get('holding') != 'yes':
        return {'status': 'pick_failed', 'pick': picked}
    checkpoint(label+'_held', 'lift_retained', arm=arm,
               before=label+'_before', source=source_pose['center_xyz'],
               support_z=source_support_z)
    return align_picked_block(arm, picked, source_pose, support_top_xyz,
                              target_heading, source_support_z, clearance,
                              release_gap, max_xy_correction, label)


def align_picked_block(arm, picked, source_pose, support_top_xyz, target_heading,
                       source_support_z, clearance, release_gap=0.003,
                       max_xy_correction=0.015, label='stack'):
    """Resume a retained pick with caller-checked clearance; never regrasp."""
    if picked.get('status') != 'lifted' or picked.get('holding') != 'yes':
        return {'status': 'retained_pick_required', 'pick': picked}
    bottom_offset = picked['grasp_z'] - source_support_z
    if not math.isfinite(bottom_offset) or not 0 < bottom_offset <= source_pose['height_m']:
        return {'status': 'invalid_source_bottom', 'pick': picked}
    release_z = support_top_xyz[2] + bottom_offset + release_gap
    hover = [support_top_xyz[0], support_top_xyz[1], release_z+clearance]
    yaw = release_yaw(picked['yaw'], source_pose['long_axis_deg'],
                      target_heading, period=90)
    choices = []
    for k in range(4):
        candidate = yaw + 90*k
        reachable = check_reach(hover, yaw=candidate, pitch=90,
                                arms=(arm,))[arm]
        if reachable['reachable'] == True:
            choices.append((reachable['joint_travel_deg'], candidate))
    if not choices:
        return {'status': 'no_release_reach', 'pick': picked,
                'hover': hover, 'release_z': release_z}
    yaw = min(choices)[1]
    carry = move_to(arm, hover, yaw=yaw, pitch=90, frame='grasp',
                    label=label+'_align', on_stall='return')
    if carry['status'] != 'tracking_reached':
        return {'status': 'carry_failed', 'pick': picked, 'carry': carry}
    return {'status': 'aligned', 'pick': picked, 'carry': carry,
            'release_z': release_z, 'support_top_xyz': support_top_xyz,
            'max_xy_correction': max_xy_correction, 'label': label,
            'clearance': clearance}


def release_measured_block(arm, aligned, held_measurement):
    """Release after measuring held XY in the unchanged final orientation."""
    if aligned.get('status') != 'aligned' or held_measurement.get('status') != 'located':
        return {'status': 'measurement_required', 'aligned': aligned}
    grasp = grasp_point(arm)[0]
    offset = np.asarray(held_measurement['xyz'][:2]) - np.asarray(grasp[:2])
    if not np.all(np.isfinite(offset)) or float(np.linalg.norm(offset)) > aligned['max_xy_correction']:
        return {'status': 'offset_requires_review', 'offset_xy': offset.tolist()}
    support = aligned['support_top_xyz']
    target = [support[0]-offset[0], support[1]-offset[1], aligned['release_z']]
    checkpoint(aligned['label']+'_pre_place', 'pose', arm=arm,
               xyz=np.asarray(grasp).tolist(), frame='grasp', tolerance=0.005)
    placed = place(arm, target, clearance=aligned['clearance'],
                   retreat=min(0.06, aligned['clearance']),
                   label=aligned['label']+'_place')
    return {'status': placed['status'], 'offset_xy': offset.tolist(),
            'release_target': target, 'placement': placed}
