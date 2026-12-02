"""Task skill code for fill_egg_holder: preloaded after the shared library into every program; see SKILL.md §4."""

import numpy as np


# ==== egg_carry

def carry_egg_via(arm, waypoints, yaw, source_xyz, support_z,
                  pitch=90, label='egg_carry', tolerance=.008):
    """Carry a visually retained egg through measured clear straight segments."""
    if arm not in ['left', 'right'] or not waypoints or len(label) > 20:
        return {'status': 'invalid_arguments'}
    if not 0 < tolerance <= .02:
        return {'status': 'invalid_arguments'}
    for position in waypoints:
        reach = check_reach(position, yaw=yaw, pitch=pitch, arms=(arm,))[arm]
        if reach['reachable'] != True:
            return {'status': 'reach_unconfirmed', 'position': position,
                    'reach': reach}
    checkpoint(label + '_start', 'mark')
    results = []
    for index, position in enumerate(waypoints):
        result = move_to(arm, position, yaw=yaw, pitch=pitch,
                         frame='grasp', path='line', on_stall='return',
                         label=label)
        results.append(result)
        if result['status'] != 'tracking_reached':
            return {'status': 'carry_failed', 'segment': index,
                    'motion': result, 'results': results}
        checkpoint(label + '_' + str(index), 'pose', arm=arm,
                   xyz=position, frame='grasp', tolerance=tolerance)
    checkpoint(label + '_held', 'lift_retained', arm=arm,
               before=label + '_start', source=source_xyz,
               support_z=support_z)
    return {'status': 'carried', 'results': results,
            'visual_retention_and_offset_measurement_required': True}


# ==== egg_pick

def pick_egg_retained(arm, pose, lift, label='egg', depth=None,
                      opening=None, support_z=None):
    """Pick a currently measured egg; require visual retention verification next."""
    if arm not in ['left', 'right'] or len(label) > 20 or lift <= 0:
        return {'status': 'invalid_arguments'}
    if depth is not None and depth <= 0:
        return {'status': 'invalid_arguments'}
    if opening is not None and not 0 < opening <= 1:
        return {'status': 'invalid_arguments'}
    if support_z is None:
        support_z = TABLE_Z
    options = {'depth': depth, 'lift': lift, 'label': label}
    if opening is not None:
        options['opening'] = opening
    checkpoint(label + '_before', 'mark')
    result = pick(arm, pose, **options)
    if result['status'] != 'lifted':
        return result
    checkpoint(label + '_retained', 'lift_retained', arm=arm,
               before=label + '_before', source=pose['center_xyz'],
               support_z=support_z)
    return dict(result, visual_verification_required=True)


# ==== egg_place

def egg_release_target(cup_xy, held_xyz, grasp_xyz, release_z,
                       max_offset=0.02):
    """Compensate a freshly observed held-egg XY offset at unchanged orientation."""
    cup = np.asarray(cup_xy, dtype=float)
    held = np.asarray(held_xyz, dtype=float)
    grasp = np.asarray(grasp_xyz, dtype=float)
    if cup.shape != (2,) or held.shape != (3,) or grasp.shape != (3,):
        return {'status': 'invalid_arguments'}
    if not (np.all(np.isfinite(cup)) and np.all(np.isfinite(held))
            and np.all(np.isfinite(grasp)) and np.isfinite(release_z)
            and np.isfinite(max_offset) and max_offset > 0):
        return {'status': 'invalid_arguments'}
    offset = held[:2] - grasp[:2]
    if float(np.linalg.norm(offset)) > max_offset:
        return {'status': 'held_offset_uncertain', 'offset_xy': offset.tolist()}
    return {'status': 'target_ready',
            'release_xyz': [float(cup[0] - offset[0]),
                            float(cup[1] - offset[1]), float(release_z)],
            'offset_xy': offset.tolist()}


def place_egg_measured(arm, cup_xy, held_xyz, yaw, release_z,
                       clearance, retreat, label='egg_place', max_offset=0.02):
    """Native upright placement on a verified clear route; inspect after release."""
    if arm not in ['left', 'right'] or len(label) > 20:
        return {'status': 'invalid_arguments'}
    if not all(np.isfinite(v) for v in [yaw, release_z, clearance, retreat]):
        return {'status': 'invalid_arguments'}
    if clearance < 0 or retreat <= 0:
        return {'status': 'invalid_arguments'}
    grasp, current_yaw = grasp_point(arm)
    target = egg_release_target(cup_xy, held_xyz, grasp, release_z, max_offset)
    if target['status'] != 'target_ready':
        return target
    release = target['release_xyz']
    # The caller measures a retreat above likely contact, not just above the
    # low requested release. Endpoint reach does not prove sweep clearance.
    for height in [float(grasp[2]), release_z + clearance,
                   release_z, release_z + retreat]:
        position = [release[0], release[1], float(height)]
        reach = check_reach(position, yaw=yaw, pitch=90, arms=(arm,))[arm]
        if reach['reachable'] != True:
            return {'status': 'reach_unconfirmed', 'position': position,
                    'reach': reach, 'target': target}
    placed = place(arm, release, yaw=yaw, clearance=clearance,
                   retreat=retreat, label=label)
    outcome = placed['status']
    withdrawal = placed.get('retreat')
    if outcome == 'released' and (not isinstance(withdrawal, dict)
                                  or withdrawal.get('status') != 'tracking_reached'):
        outcome = 'withdrawal_required'
    return {'status': outcome, 'target': target, 'placement': placed,
            'seating_requires_image_verification': True}


# ==== egg_seat

def seat_egg_once(arm, contact_xyz, depth, yaw, hover=0.025):
    """One measured press for a centred perch; inspect depth and score afterward."""
    if arm not in ['left', 'right'] or depth <= 0 or hover <= 0:
        return {'status': 'invalid_arguments'}
    if len(contact_xyz) != 3:
        return {'status': 'invalid_arguments'}
    for offset in [hover, 0.0, -depth]:
        position = [contact_xyz[0], contact_xyz[1], contact_xyz[2] + offset]
        reach = check_reach(position, yaw=yaw, arms=(arm,))[arm]
        if reach['reachable'] != True:
            return {'status': 'reach_unconfirmed', 'position': position,
                    'reach': reach}
    pressed = press_at(arm, contact_xyz, depth=depth, yaw=yaw,
                       hover=hover, grip=0.0)
    opened = set_gripper(arm, 1.0)
    return {'status': 'inspect_seating', 'press': pressed, 'open': opened,
            'seating_requires_image_verification': True}


# ==== egg_tilt_place

def release_egg_tilted(arm, release_xyz, yaw, pitch, support_ref,
                       max_lateral_error, max_vertical_gap,
                       retreat_distance, retreat_lift,
                       label='egg_tilt_release', max_total_steps=25,
                       max_stage_steps=12):
    """Final tilted descent/release only; caller establishes retention and alignment."""
    target = np.asarray(release_xyz, dtype=float)
    if arm not in ['left', 'right'] or target.shape != (3,) or len(label) > 20:
        return {'status': 'invalid_arguments'}
    values = [yaw, pitch, max_lateral_error, max_vertical_gap,
              retreat_distance, retreat_lift, max_total_steps, max_stage_steps]
    if not np.all(np.isfinite(target)) or not all(np.isfinite(v) for v in values):
        return {'status': 'invalid_arguments'}
    if min(max_lateral_error, max_vertical_gap, retreat_distance) <= 0:
        return {'status': 'invalid_arguments'}
    if retreat_lift < 0 or not 0 < max_stage_steps <= max_total_steps:
        return {'status': 'invalid_arguments'}
    reach = check_reach(target.tolist(), yaw=yaw, pitch=pitch, arms=(arm,))[arm]
    if reach['reachable'] != True:
        return {'status': 'reach_unconfirmed', 'reach': reach}
    lower = move_to(arm, target.tolist(), yaw=yaw, pitch=pitch, frame='grasp',
                    path='line', precision=True, stop_on_contact=True,
                    on_stall='return', label=label)
    if lower['status'] not in ['tracking_reached', 'blocked']:
        return {'status': 'lower_failed', 'lower': lower}
    if lower.get('actual_xyz') is None:
        return {'status': 'release_withheld', 'lower': lower,
                'reason': 'actual_grasp_position_unavailable'}
    actual = np.asarray(lower['actual_xyz'], dtype=float)
    if actual.shape != (3,) or not np.all(np.isfinite(actual)):
        return {'status': 'release_withheld', 'lower': lower,
                'reason': 'actual_grasp_position_invalid'}
    lateral_error = float(np.linalg.norm(actual[:2] - target[:2]))
    vertical_gap = float(actual[2] - target[2])
    if lateral_error > max_lateral_error or abs(vertical_gap) > max_vertical_gap:
        return {'status': 'release_withheld', 'lower': lower,
                'lateral_error': lateral_error, 'vertical_gap': vertical_gap}
    released = release_retreat(
        arm=arm, tcp_offset_local=GRASP_OFFSET,
        calibration_ref='runtime_GRASP_OFFSET_native_gripper',
        support_ref=support_ref, max_total_steps=max_total_steps,
        max_stage_steps=max_stage_steps,
        distance=retreat_distance, lift=retreat_lift)
    return {'status': released['status'], 'lower': lower, 'release': released,
            'lateral_error': lateral_error, 'vertical_gap': vertical_gap,
            'seating_requires_image_verification': True}
