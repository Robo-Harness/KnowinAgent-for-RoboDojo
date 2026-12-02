"""Task skill code for swap_T: preloaded after the shared library into every program; see SKILL.md §4."""

import math


# ==== transfer_flat_t

"""Measured flat-T transfers; including this file performs no robot actions."""


def flat_t_target(picked, source_pose, source_heading_deg, target_xy,
                  target_heading_deg, target_support_z, release_gap_m=0.002):
    """Pure geometry. Headings are directed world degrees, never modulo 180."""
    if len(target_xy) != 2 or release_gap_m < 0:
        raise ValueError('invalid target or release gap')
    values = [picked['yaw'], picked['grasp_z'], source_pose['top_z'],
              source_pose['height_m'], source_heading_deg, target_heading_deg,
              target_support_z, release_gap_m, target_xy[0], target_xy[1]]
    if not all(math.isfinite(float(value)) for value in values):
        raise ValueError('nonfinite pose measurement')
    source_support_z = source_pose['top_z'] - source_pose['height_m']
    delta = (target_heading_deg - source_heading_deg + 180.0) % 360.0 - 180.0
    bottom_below_grasp = picked['grasp_z'] - source_support_z
    return {
        'release_yaw': picked['yaw'] + delta,
        'release_xyz': [float(target_xy[0]), float(target_xy[1]),
                        target_support_z + bottom_below_grasp + release_gap_m]
    }


def place_held_t(arm, picked, source_pose, source_heading_deg, target_xy,
                 target_heading_deg, target_support_z, label='held_t',
                 release_gap_m=0.002, reserve_native=None,
                 carry_clearance_m=0.05):
    """Place an already verified retained T. Failure may leave it in hand."""
    result = {'status': 'invalid_arguments', 'held': True}
    if arm not in ['left', 'right'] or len(label) > 24:
        return result
    if not math.isfinite(float(carry_clearance_m)) or carry_clearance_m < 0:
        return result
    pitch = float(picked['pitch'])
    if not math.isfinite(pitch) or abs(pitch - 90.0) > 1.0:
        result['status'] = 'held_but_tilted'
        return result
    target = flat_t_target(picked, source_pose, source_heading_deg, target_xy,
                           target_heading_deg, target_support_z, release_gap_m)
    current_xyz, current_yaw = grasp_point(arm)
    carry_xyz = [target_xy[0], target_xy[1],
                 max(current_xyz[2], target['release_xyz'][2] + carry_clearance_m)]
    checks = [check_reach(point, yaw=target['release_yaw'], pitch=90,
                          frame='grasp', arms=[arm])[arm]
              for point in [target['release_xyz'], carry_xyz]]
    result.update(target)
    result.update({'carry_xyz': carry_xyz, 'reach': checks})
    if any(item['reachable'] is not True for item in checks):
        result['status'] = 'held_destination_reach_uncertain'
        return result
    placed = place(arm, target['release_xyz'], yaw=target['release_yaw'],
                   period=None, reserve_native=reserve_native,
                   label=label + '_place')
    result.update({'status': placed['status'], 'place': placed,
                   'held': placed['status'] != 'released'})
    return result


def transfer_flat_t(arm, source_pose, source_heading_deg, target_xy,
                    target_heading_deg, target_support_z, label='flat_t',
                    release_gap_m=0.002, reserve_native=None, pick_yaw=None,
                    carry_clearance_m=0.05):
    """Pick, verify retention, and place; caller verifies the released pose."""
    if arm not in ['left', 'right'] or len(target_xy) != 2 or len(label) > 24:
        return {'status': 'invalid_arguments', 'held': False}
    values = [source_heading_deg, target_heading_deg, target_support_z,
              release_gap_m, carry_clearance_m, target_xy[0], target_xy[1]]
    if not all(math.isfinite(float(value)) for value in values):
        return {'status': 'invalid_arguments', 'held': False}
    if release_gap_m < 0 or carry_clearance_m < 0:
        return {'status': 'invalid_arguments', 'held': False}
    mark_name = label + '_before'
    checkpoint(mark_name, 'mark')
    pick_options = {'reserve_native': reserve_native, 'label': label + '_pick'}
    if pick_yaw is not None:
        pick_options['yaw'] = pick_yaw
    picked = pick(arm, source_pose, **pick_options)
    if picked['status'] != 'lifted':
        return {'status': picked['status'], 'pick': picked,
                'held': picked.get('holding') == 'yes'}
    checkpoint(label + '_held', 'lift_retained', arm=arm, before=mark_name,
               source=source_pose['center_xyz'],
               support_z=source_pose['top_z'] - source_pose['height_m'])
    result = place_held_t(arm, picked, source_pose, source_heading_deg, target_xy,
                          target_heading_deg, target_support_z, label=label,
                          release_gap_m=release_gap_m,
                          reserve_native=reserve_native,
                          carry_clearance_m=carry_clearance_m)
    result['pick'] = picked
    return result
