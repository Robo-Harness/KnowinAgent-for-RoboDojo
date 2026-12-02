"""Task skill code for stack_blocks_random: preloaded after the shared library into every program; see SKILL.md §4."""

import math
import numpy as np


# ==== block_stack

"""Pure placement geometry for measured upright blocks; no robot actions."""


def table_block_pose_check(pose, rough_pose, height_tolerance=0.02,
                           size_ratio_min=0.55, size_ratio_max=1.8):
    """Compare a table-supported source with an independent rough measurement."""
    if abs(pose['top_z'] - rough_pose['top_z']) > height_tolerance:
        return {'status': 'measurement_rejected',
                'reason': 'top height disagrees with rough source'}
    for key in ['height_m', 'length_m', 'width_m']:
        ratio = pose[key] / rough_pose[key]
        if not size_ratio_min <= ratio <= size_ratio_max:
            return {'status': 'measurement_rejected',
                    'reason': key + ' disagrees with rough source'}
    return {'status': 'validated'}


def measured_block_release(source_pose, pick_result, held_pose, grasp_xyz,
                           grasp_yaw, support_xy, support_top_z, target_yaw,
                           clearance=0.003):
    """Use current held XY and the source/pick bottom offset; requires no Z slip."""
    if pick_result.get('status') != 'lifted':
        return {'status': 'invalid_grasp',
                'reason': 'pick did not report a retained lift'}
    offset = np.asarray(held_pose['center_xyz'][:2]) - np.asarray(grasp_xyz[:2])
    if float(np.linalg.norm(offset)) > 0.5 * max(source_pose['length_m'],
                                               source_pose['width_m']):
        return {'status': 'measurement_rejected',
                'reason': 'held center is outside plausible grasp offset'}
    angle = math.radians(target_yaw - grasp_yaw)
    rotation = np.array([[math.cos(angle), -math.sin(angle)],
                         [math.sin(angle), math.cos(angle)]])
    xy = np.asarray(support_xy) - rotation @ offset
    bottom_below_grasp = pick_result['grasp_z'] - (
        source_pose['top_z'] - source_pose['height_m'])
    xyz = [float(xy[0]), float(xy[1]),
           float(support_top_z + bottom_below_grasp + clearance)]
    return {'status': 'ready', 'xyz': xyz, 'yaw': float(target_yaw),
            'held_xy_offset': offset.tolist(),
            'bottom_below_grasp': float(bottom_below_grasp)}


def stack_release_geometry(grasp_xyz, held_top_xyz, block_height_m,
                           support_top_xyz, current_yaw_deg, release_yaw_deg,
                           gap_m=0.003):
    """Alternative using a trustworthy held top and simultaneous grasp pose."""
    grasp = np.asarray(grasp_xyz, dtype=float)
    held = np.asarray(held_top_xyz, dtype=float)
    support = np.asarray(support_top_xyz, dtype=float)
    if block_height_m <= 0 or gap_m < 0:
        return {'status': 'invalid_geometry'}
    offset = held - grasp
    angle = np.deg2rad(release_yaw_deg - current_yaw_deg)
    rotated_xy = np.array([
        np.cos(angle) * offset[0] - np.sin(angle) * offset[1],
        np.sin(angle) * offset[0] + np.cos(angle) * offset[1]])
    bottom_below_grasp = block_height_m - offset[2]
    xyz = [float(support[0] - rotated_xy[0]),
           float(support[1] - rotated_xy[1]),
           float(support[2] + bottom_below_grasp + gap_m)]
    return {'status': 'computed', 'xyz': xyz,
            'held_top_offset': offset.tolist(),
            'bottom_below_grasp_m': float(bottom_below_grasp)}
