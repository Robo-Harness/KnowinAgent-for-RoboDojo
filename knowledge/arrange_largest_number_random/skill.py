"""Task skill code for arrange_largest_number_random: preloaded after the shared library into every program; see SKILL.md §4."""

import math


# ==== digit_transfer

"""Measured, face-preserving digit transport; robot functions come from exec."""


def digit_release_target(pad_top_xyz, source_grasp_z, source_support_z,
                         measured_grasp_yaw, turn_deg, held_offset_xy,
                         release_gap=0.003):
    """Offset = object origin estimate minus grasp XY at measured_grasp_yaw."""
    angle = math.radians(turn_deg)
    cosine, sine = math.cos(angle), math.sin(angle)
    dx, dy = held_offset_xy
    target = [float(pad_top_xyz[0] - cosine * dx + sine * dy),
              float(pad_top_xyz[1] - sine * dx - cosine * dy),
              float(pad_top_xyz[2] + source_grasp_z - source_support_z
                    + release_gap)]
    return {'target': target, 'yaw': float(measured_grasp_yaw + turn_deg)}


def place_held_digit(arm, target_xyz, release_yaw, label='digit',
                     clearance=0.05, retreat=0.06):
    """Requires visible retention and correct face; refusal leaves digit held."""
    if clearance <= 0 or retreat <= 0:
        return {'status': 'invalid_clearance', 'moved': False}
    target = [float(value) for value in target_xyz]
    release_reach = check_reach(target, yaw=release_yaw, pitch=90,
                                arms=(arm,))
    if release_reach[arm]['reachable'] is not True:
        return {'status': 'release_reach_uncertain', 'target': target,
                'yaw': release_yaw, 'reach': release_reach, 'moved': False}
    grasp = grasp_point(arm)[0]
    hover = [target[0], target[1],
             max(float(grasp[2]), target[2] + clearance)]
    carry_reach = check_reach(hover, yaw=release_yaw, pitch=90, arms=(arm,))
    if carry_reach[arm]['reachable'] is not True:
        return {'status': 'carry_reach_uncertain', 'target': target,
                'yaw': release_yaw, 'hover': hover, 'reach': carry_reach,
                'moved': False}
    retreat_target = [target[0], target[1], target[2] + retreat]
    retreat_reach = check_reach(retreat_target, yaw=release_yaw, pitch=90,
                                arms=(arm,))
    if retreat_reach[arm]['reachable'] is not True:
        return {'status': 'retreat_reach_uncertain', 'target': target,
                'retreat_target': retreat_target, 'reach': retreat_reach,
                'moved': False}
    placed = place(arm, target, yaw=release_yaw, clearance=clearance,
                   retreat=retreat, label=label + '_place')
    return {'status': placed['status'], 'target': target, 'yaw': release_yaw,
            'place': placed, 'verification': 'measure_after_release'}


def carry_held_digit(arm, target_xyz, release_yaw, label='digit',
                     clearance=0.06, translation_step=0.02,
                     rotation_step=0.10):
    """Carry only. Stop for a new held measurement before computing release."""
    if clearance <= 0 or translation_step <= 0 or rotation_step <= 0:
        return {'status': 'invalid_clearance_or_step', 'moved': False}
    grasp = grasp_point(arm)[0]
    hover = [float(target_xyz[0]), float(target_xyz[1]),
             max(float(grasp[2]), float(target_xyz[2]) + clearance)]
    reach = check_reach(hover, yaw=release_yaw, pitch=90, arms=(arm,))
    if reach[arm]['reachable'] is not True:
        return {'status': 'carry_reach_uncertain', 'hover': hover,
                'reach': reach, 'moved': False}
    result = move_to(arm, hover, yaw=release_yaw, pitch=90, frame='grasp',
                     translation_step=translation_step,
                     rotation_step=rotation_step, label=label + '_carry')
    return {'status': result['status'], 'hover': hover, 'carry': result,
            'verification': 'remeasure_retention_face_heading_and_offset'}


def transfer_digit(arm, source_pose, pad_top_xyz, signed_rotation_deg,
                   text, source_support_z, label='digit', held_camera=None,
                   held_pixel=None, clearance=0.05, release_gap=0.003,
                   max_held_offset_m=0.02, min_remaining=100):
    """Batch only a proven grasp, unchanged face and stable directed heading."""
    checkpoint(label + '_reserve', 'native_reserve',
               min_remaining=min_remaining)
    checkpoint(label + '_before', 'mark')
    picked = pick(arm, source_pose, lift=clearance, label=label + '_pick')
    if picked['status'] != 'lifted':
        return {'status': 'pick_failed', 'pick': picked}
    checkpoint(label + '_held', 'lift_retained', arm=arm,
               before=label + '_before', source=source_pose['center_xyz'],
               support_z=source_support_z)
    camera = held_camera if held_camera is not None else arm + '_wrist'
    if held_pixel is None:
        measured = locate(text, camera=camera)
    else:
        measured = locate(text, camera=camera, pixel=held_pixel)
    if measured['status'] != 'located':
        return {'status': 'held_measurement_failed', 'pick': picked,
                'measurement': measured}
    grasp, current_yaw = grasp_point(arm)
    offset = [float(measured['xyz'][i] - grasp[i]) for i in range(2)]
    if math.hypot(offset[0], offset[1]) > max_held_offset_m:
        return {'status': 'held_offset_uncertain', 'pick': picked,
                'measurement': measured, 'offset_xy': offset}
    release = digit_release_target(
        pad_top_xyz, picked['grasp_z'], source_support_z, current_yaw,
        signed_rotation_deg, offset, release_gap=release_gap)
    result = place_held_digit(arm, release['target'], release['yaw'],
                              label=label, clearance=clearance)
    result['pick'] = picked
    result['held_offset_xy'] = offset
    return result
