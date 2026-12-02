"""Task skill code for pour_by_language: preloaded after the shared library into every program; see SKILL.md §4."""

import math
import numpy as np


# ==== measured_pour

"""Measured staged pouring; relies on the native manipulation library."""


def stage_measured_pour(arm, mouth, receiver, source_height, receiver_envelope,
                        *, angle, axis, gap, max_total_steps=90, max_stage_steps=40):
    """Native rim arc to near-horizontal; caller clears peer and entire body sweep.

    mouth/receiver are fresh inspect('opening') results. Dimensions are metres;
    angle is signed degrees about world x or y. gap is measured-route clearance,
    not a guarantee against table or neighboring-vessel contact.
    """
    if mouth.get('status') != 'measured' or receiver.get('status') != 'measured':
        return {'status': 'geometry_unresolved'}
    return rim_transfer(
        arm=arm, center=mouth['center_xyz'], destination=receiver['center_xyz'],
        radius=mouth['radius_m'], height=source_height, envelope=receiver_envelope,
        neck_radius=receiver['radius_m'], neck_depth=0, angle=angle, axis=axis,
        geometry_ref=receiver['ref'], attachment_ref=mouth['ref'],
        tcp_offset_local=GRASP_OFFSET, calibration_ref='native_grasp_offset',
        max_total_steps=max_total_steps, max_stage_steps=max_stage_steps,
        increment=15, gap=gap, hold_steps=0, restore=False)


def measure_pour_mouth(camera_a, pixel_a, camera_b, pixel_b, *, max_ray_gap=.006):
    """Two same-time calibrated rays through the same visible mouth feature."""
    observation = get_observation()
    return triangulate_pixels(observation, camera_a, pixel_a,
                               observation, camera_b, pixel_b,
                               max_ray_gap_m=max_ray_gap)


def finish_measured_pour(arm, mouth_xyz, receiver_xyz, *, axis,
                         remaining_angles_deg, outlet_xy_offset,
                         outlet_height=.025, hold_ticks=45, max_pivot_ticks=24):
    """Choose a reachable measured pivot, then hold one fixed pose for draining.

    Caller has validated stereo and cleared the observer WITHOUT moving/slipping
    the source. remaining_angles_deg is an ordered list of signed additional
    rotations, not total bottle tilt. No motion if every candidate is rejected.
    """
    mouth = finite_vector(mouth_xyz, 3, 'mouth_xyz')
    receiver = finite_vector(receiver_xyz, 3, 'receiver_xyz')
    offset = finite_vector(outlet_xy_offset, 2, 'outlet_xy_offset')
    holds = whole_count(hold_ticks, 'hold_ticks')
    pivot_limit = whole_count(max_pivot_ticks, 'max_pivot_ticks', 1)
    angles = list(remaining_angles_deg)
    if arm not in ('left', 'right') or axis not in ('x', 'y') or not angles:
        return {'status': 'invalid_inputs'}
    destination = receiver + [offset[0], offset[1], float(outlet_height)]
    finite_vector(destination, 3, 'outlet_xyz')
    session = pour_session(arm, GRASP_OFFSET, 'native_grasp_offset',
                           holds + pivot_limit + 4, pivot_limit)
    initial = pour_tcp(session)
    target = None
    selected = None
    rejected = []
    for angle in angles:
        finite_vector([angle], 1, 'remaining_angle')
        candidate = pour_pivot_pose(initial, mouth, destination, axis, float(angle))
        failure = rim_transfer_preflight(session, [('measured_finish', candidate)])
        if failure is None:
            target = candidate
            selected = float(angle)
            break
        rejected.append(failure)
    if target is None:
        return {'status': 'unreachable', 'reach': rejected}
    moved = pour_move(session, 'measured_finish', target)
    fixed_hold = pour_tcp(session)
    for tick in range(holds):
        pour_move(session, 'fixed_drain', fixed_hold)
    return {'status': 'motion_complete_requires_image', 'calls': session['calls'],
            'outlet_xyz': destination.tolist(), 'remaining_angle_deg': selected,
            'pivot': moved,
            'verification': 'Check containment and residual flow; restore actual source axis separately.'}


# ==== pour_observer

"""Reach-checked side views for pouring. Include geometry, guards, wrist_view."""


def aim_pour_view(arm, target_xyz, flange_candidates, *, label='pour_view'):
    """Choose least-joint-travel reachable candidate; caller clears whole hand sweep.

    target_xyz and flange_candidates are freshly measured world XYZ metres.
    Cameras use native calibration. Does not move a held source or change grip.
    """
    if arm not in ('left', 'right'):
        return {'status': 'invalid_arm'}
    camera = 'cam_' + arm + '_wrist'
    observation = get_observation()
    choices = []
    checks = []
    for candidate in flange_candidates:
        xyz = finite_vector(candidate, 3, 'view_flange')
        quaternion = wrist_view_quaternion(observation, arm, camera, target_xyz, xyz)
        reach = check_reach(xyz.tolist(), quaternion=quaternion.tolist(),
                            frame='ee', arms=[arm])[arm]
        checks.append(reach)
        if reach.get('reachable') == True:
            choices.append((float(reach['joint_travel_deg']), xyz, quaternion))
    if not choices:
        return {'status': 'no_reachable_view', 'checks': checks}
    choices.sort(key=lambda choice: choice[0])
    travel, xyz, quaternion = choices[0]
    moved = move_to(arm, xyz.tolist(), quaternion=quaternion.tolist(), frame='ee',
                    on_stall='return', label=unique_label(label))
    return {'status': moved['status'], 'move': stage_brief(moved),
            'camera': arm + '_wrist', 'target_xyz': list(target_xyz),
            'flange_xyz': xyz.tolist(), 'joint_travel_deg': travel,
            'verification': 'Check view and full hand/source clearance before using measurements.'}


# ==== supported_bottle

"""Supported body grasp and stable replacement; include geometry and guards first."""


def supported_bottle_pick(actor, source_pose, grasp_z, *, support_z, yaw,
                          lift=.07, approach=.06, label='supported_bottle'):
    """Measured broad-body side grasp, followed by a separately guarded lift.

    World metres, yaw in degrees, horizontal tool (pitch=0). The empty peer
    retreats 25 mm during the native handover stages; this is not an airborne
    exchange. Caller verifies upright source, clear approach and full pour reach.
    """
    if actor not in ('left', 'right') or lift < .025 or approach <= 0:
        return {'status': 'invalid_inputs'}
    peer = 'left' if actor == 'right' else 'right'
    state = get_observation()['state']
    if float(state[peer + '_ee_joint_state'][0]) < .95:
        return {'status': 'peer_not_open'}
    target = finite_vector(source_pose['center_xyz'], 3, 'source_center').tolist()
    target[2] = float(grasp_z)
    raised = [target[0], target[1], target[2] + float(lift)]
    heading = math.radians(90.0 + float(yaw))
    pregrasp = [target[0] - float(approach) * math.cos(heading),
                target[1] - float(approach) * math.sin(heading), target[2]]
    for name, xyz in [('pregrasp', pregrasp), ('grasp', target), ('lift', raised)]:
        finite_vector(xyz, 3, name)
        reach = check_reach(xyz, yaw=yaw, pitch=0, frame='grasp', arms=[actor])[actor]
        if reach['reachable'] != True:
            return {'status': 'unreachable', 'stage': name, 'reach': reach}
    grasp = handover(peer, actor, target, yaw=yaw, pitch=0, approach=approach,
                     opening=1, retreat=.025, label=unique_label(label))
    if grasp.get('status') != 'handed_over':
        return {'status': 'grasp_failed', 'grasp': grasp}
    mark = unique_label(label + '_before_lift')
    checkpoint(mark, 'mark')
    moved = move_to(actor, raised, yaw=yaw, pitch=0, frame='grasp',
                    label=unique_label(label + '_lift'))
    if moved.get('status') != 'tracking_reached':
        return {'status': 'lift_failed', 'grasp': grasp, 'lift': moved}
    checkpoint(unique_label(label + '_retained'), 'lift_retained', arm=actor,
               before=mark, source=source_pose['center_xyz'], support_z=float(support_z))
    return {'status': 'lifted_requires_image', 'grasp': grasp, 'lift': moved,
            'source_grasp_xyz': target, 'grasp_z': grasp_z, 'yaw': yaw,
            'verification': 'Image must show upright airborne bottle between pads.'}


def replace_side_bottle(arm, release_xyz, support_ref, *, yaw, pitch=0.,
                        withdraw=.08, lift=.06, label='bottle_replace'):
    """Supported release, backward withdrawal, then lift away from the neck.

    Caller supplies current support-relative grasp target and confirms the actual
    bottle is upright. No return home is attempted here.
    """
    if not support_ref:
        return {'status': 'missing_support_reference'}
    finite_vector(release_xyz, 3, 'release_xyz')
    placed = place(arm, release_xyz, yaw=yaw, pitch=pitch, retreat=.002,
                   label=unique_label(label))
    if placed.get('status') != 'released':
        return {'status': 'placement_failed', 'place': placed}
    retreat = release_retreat(arm=arm, tcp_offset_local=GRASP_OFFSET,
                              calibration_ref='native_grasp_offset',
                              support_ref=support_ref, max_total_steps=24,
                              max_stage_steps=12, distance=withdraw, lift=lift)
    if retreat.get('status') != 'tracking_reached':
        return {'status': 'withdraw_failed', 'place': placed, 'withdraw': retreat}
    return {'status': 'released_requires_stability_check', 'place': placed,
            'withdraw': retreat,
            'verification': 'Check full bottle height and upright support after retreat.'}
