"""Task skill code for store_laptop_and_headphones_random: preloaded after the shared library into every program; see SKILL.md §4."""

import numpy as np


# ==== headset

"""Measured headset acquisition, carrying and release; no scene coordinates."""


def headset_route(arm, stages):
    """Stages: xyz plus quaternion OR yaw/pitch/roll, all in grasp frame."""
    for stage in stages:
        orientation = {key: stage[key] for key in ('quaternion', 'yaw', 'pitch', 'roll') if key in stage}
        result = check_reach(stage['xyz'], frame='grasp', arms=[arm], **orientation)
        if result[arm]['reachable'] is not True:
            return {'status': 'reach_unconfirmed', 'stage': stage, 'reach': result}
    return {'status': 'reachable'}


def acquire_headset_measured(arm, pose, yaw, route, depth, lift, hover,
                             pitch=90, verified_clearance=False, opening=1.0):
    """Explicit approach avoids pick's automatic pitch/depth changes; inspect after lift.

    Clearance covers the entire hand and route, including rotation into the pregrasp.
    pose.top_z and centre XY must describe one solid contact patch, measured now.
    """
    if not verified_clearance or min(depth, lift, hover) <= 0:
        return {'status': 'contact_geometry_unverified'}
    contact = [pose['center_xyz'][0], pose['center_xyz'][1], pose['top_z'] - depth]
    pre = [contact[0], contact[1], contact[2] + hover]
    raised = [contact[0], contact[1], contact[2] + lift]
    stages = [{'xyz': p, 'yaw': yaw, 'pitch': pitch, 'roll': 0} for p in (pre, contact, raised)]
    ready = headset_route(arm, stages + list(route))
    if ready['status'] != 'reachable':
        return ready
    motion = move_to(arm, pre, frame='grasp', yaw=yaw, pitch=pitch, roll=0,
                     grip=opening, on_stall='return')
    if motion['status'] != 'tracking_reached':
        return {'status': 'inspect_approach', 'motion': motion}
    motion = move_to(arm, contact, frame='grasp', yaw=yaw, pitch=pitch, roll=0,
                     path='line', precision=True, stop_on_contact=True, on_stall='return')
    if motion['status'] != 'tracking_reached':
        return {'status': 'inspect_entry_before_closing', 'motion': motion}
    closed = set_gripper(arm, 0)
    if closed.get('holding') != 'yes':
        return {'status': 'inspect_grip', 'grip': closed}
    motion = move_to(arm, raised, frame='grasp', yaw=yaw, pitch=pitch, roll=0,
                     path='line', on_stall='return')
    return {'status': 'inspect_retention', 'grip': closed, 'lift': motion,
            'next': 'Both cups and band must rise together; stop on separation or ambiguous retention.'}


def acquire_headset_shoulder(arm, band_pose, yaw, route, depth, lift=0.11,
                              hover=0.04, pitch=90, verified_clearance=False):
    """Conditional alternative: own shoulder height, radial pinch, clear cradle exit."""
    return acquire_headset_measured(arm, band_pose, yaw, route, depth, lift, hover,
                                    pitch=pitch, verified_clearance=verified_clearance)


def acquire_headset_cup(arm, cup_pose, yaw, route, depth, lift=0.09,
                         hover=0.05, pitch=90, verified_clearance=False):
    """Preferred body grip; depth and fingertip/support clearance are measured inputs."""
    result = acquire_headset_measured(arm, cup_pose, yaw, route, depth, lift, hover,
                                      pitch=pitch, verified_clearance=verified_clearance)
    if result.get('lift', {}).get('status') != 'tracking_reached':
        return result
    retained = hold_test(arm, lift=0.015, hold_ticks=3, jog=0.01)
    return {'status': 'inspect_retention', 'acquisition': result, 'hold': retained,
            'next': 'Confirm whole headset follows and opening stays stable before carrying.'}


def transfer_headset_cup(arm, carry_xyz, release_xyz, yaw, pitch, verified_held):
    """Conditional table transfer; source/target support heights and clear footprint already measured."""
    if not verified_held:
        return {'status': 'retention_unverified'}
    if abs(pitch - 90) > 1:
        return {'status': 'tilted_transfer_unverified'}
    stages = [{'xyz': xyz, 'yaw': yaw, 'pitch': pitch} for xyz in (carry_xyz, release_xyz)]
    ready = headset_route(arm, stages)
    if ready['status'] != 'reachable':
        return ready
    motion = move_to(arm, carry_xyz, frame='grasp', yaw=yaw, pitch=pitch, on_stall='return')
    if motion['status'] != 'tracking_reached':
        return {'status': 'carry_unconfirmed', 'motion': motion}
    result = place(arm, release_xyz, yaw=yaw, clearance=0, retreat=0.06, max_drop_m=0.015)
    return {'status': 'inspect_transfer', 'place': result}


def carry_headset_straight(arm, stages, verified_held, min_opening=0.03):
    """Batch a proven short route; stop on ambiguous retention, never override a drop."""
    if not verified_held:
        return {'status': 'retention_unverified'}
    ready = headset_route(arm, stages)
    if ready['status'] != 'reachable':
        return ready
    results = []
    for stage in stages:
        opening = float(get_observation()['state'][arm + '_ee_joint_state'][0])
        if opening < min_opening:
            return {'status': 'inspect_retention', 'opening': opening, 'moves': results}
        orientation = {key: stage[key] for key in ('quaternion', 'yaw', 'pitch', 'roll') if key in stage}
        motion = move_to(arm, stage['xyz'], frame='grasp', path='line', on_stall='return',
                         translation_step=0.015, rotation_step=0.05, **orientation)
        results.append(motion)
        if motion['status'] != 'tracking_reached':
            return {'status': 'inspect_motion', 'moves': results}
    return {'status': 'remeasure_bridge', 'moves': results}


def begin_bridge_release(arm, bridge_xyz, support_region, support_z,
                         verified_alignment, first_opening=0.4, margin=0.005, max_drop=0.012,
                         verified_support=False, verified_crown=False):
    """bridge_xyz is the actual central bridge underside, not a convenient band point.

    Support must be visible in independent views; a plane-ray projection cannot prove it.
    """
    if not verified_alignment:
        return {'status': 'alignment_unverified'}
    if not verified_crown or not verified_support:
        return {'status': 'crown_or_support_unverified'}
    current_opening = float(get_observation()['state'][arm + '_ee_joint_state'][0])
    if first_opening <= current_opening:
        return {'status': 'choose_larger_partial_opening', 'opening': current_opening}
    offset = np.asarray(bridge_xyz, dtype=float) - np.asarray(grasp_point(arm)[0], dtype=float)
    result = release_check(arm, support_region, below_grasp=float(-offset[2]),
                           offset_xy=offset[:2].tolist(), support_z=support_z,
                           margin=margin, max_drop=max_drop)
    if result['status'] != 'ok':
        return {'status': 'release_withheld', 'check': result}
    opened = set_gripper(arm, first_opening, settle_steps=2)
    return {'status': 'inspect_support_before_full_release', 'check': result, 'opening': opened}


def release_cup_axially(arm, quaternion, verified_support, retreat=0.035):
    """One measured withdrawal increment; repeat only after checking for a trapped finger."""
    if not verified_support:
        return {'status': 'support_unverified'}
    if not 0 < retreat <= 0.035:
        return {'status': 'use_one_short_increment'}
    start = np.asarray(grasp_point(arm)[0], dtype=float)
    target = start - retreat * quat_matrix(quaternion)[:, 0]
    reach = check_reach(target.tolist(), quaternion=quaternion, frame='grasp', arms=[arm])
    if reach[arm]['reachable'] is not True:
        return {'status': 'retreat_reach_unconfirmed', 'reach': reach}
    opened = set_gripper(arm, 1)
    motion = move_to(arm, target.tolist(), quaternion=quaternion, frame='grasp',
                     grip=1, precision=True, stop_on_contact=True, on_stall='return')
    return {'status': 'inspect_release' if motion['status'] == 'tracking_reached'
            else 'retreat_incomplete', 'opening': opened, 'motion': motion}


# ==== laptop

"""Proven laptop submotions only. No validated automatic storage sequence exists."""


def close_supported_laptop(pusher, holder, stages, verified_base_contact, min_opening=0.025,
                            verified_lid_back_contact=False):
    """Holder already pinches supported base; stages are measured short closure contacts."""
    if pusher == holder or not verified_base_contact:
        return {'status': 'base_contact_unverified'}
    if not verified_lid_back_contact:
        return {'status': 'lid_back_contact_unverified'}
    for stage in stages:
        reach = check_reach(stage['xyz'], yaw=stage['yaw'], pitch=stage['pitch'],
                            frame='grasp', arms=[pusher])
        if reach[pusher]['reachable'] is not True:
            return {'status': 'reach_unconfirmed', 'stage': stage, 'reach': reach}
    set_gripper(pusher, 0)
    results = []
    for stage in stages:
        opening = float(get_observation()['state'][holder + '_ee_joint_state'][0])
        if opening < min_opening:
            return {'status': 'inspect_base_contact', 'moves': results}
        motion = move_to(pusher, stage['xyz'], frame='grasp', yaw=stage['yaw'],
                         pitch=stage['pitch'], precision=True, stop_on_contact=True,
                         on_stall='return')
        results.append(motion)
        expected_contact = (motion['status'] == 'blocked'
                            and stage.get('expected_contact', False)
                            and motion.get('position_error_m', 1) <= stage.get('contact_tolerance', 0))
        if motion['status'] != 'tracking_reached' and not expected_contact:
            return {'status': 'inspect_contact', 'moves': results}
        opening = float(get_observation()['state'][holder + '_ee_joint_state'][0])
        if opening < min_opening:
            return {'status': 'inspect_base_contact', 'moves': results}
    return {'status': 'inspect_seam_and_withdraw_holder', 'moves': results}


def thickness_pick(arm, pre_xyz, grasp_xyz, lift_xyz, yaw, pitch=0.0, roll=90.0, opening=1.0,
                     verified_clear_approach=False):
    """Rolled thickness grasp, then short lift over the source. Inspect before carrying."""
    if not verified_clear_approach:
        return {'status': 'clear_approach_unverified'}
    for xyz in (pre_xyz, grasp_xyz, lift_xyz):
        reach = check_reach(xyz, yaw=yaw, pitch=pitch, roll=roll, frame='grasp', arms=[arm])
        if reach[arm]['reachable'] is not True:
            return {'status': 'reach_unconfirmed', 'xyz': xyz, 'reach': reach}
    motion = move_to(arm, pre_xyz, yaw=yaw, pitch=pitch, roll=roll, frame='grasp',
                     grip=opening, on_stall='return')
    if motion['status'] != 'tracking_reached':
        return {'status': 'pre_failed', 'motion': motion}
    motion = move_to(arm, grasp_xyz, yaw=yaw, pitch=pitch, roll=roll, frame='grasp',
                     precision=True, stop_on_contact=True, on_stall='return')
    if motion['status'] != 'tracking_reached':
        return {'status': 'inspect_entry', 'motion': motion}
    closed = set_gripper(arm, 0)
    if closed.get('holding') != 'yes':
        return {'status': 'inspect_grip', 'grip': closed}
    motion = move_to(arm, lift_xyz, yaw=yaw, pitch=pitch, roll=roll, frame='grasp', on_stall='return')
    return {'status': 'inspect_lift', 'grip': closed, 'lift': motion}


def begin_laptop_release(arm, bottom_xyz, support_region, support_z, verified_geometry,
                          margin=0.002, max_drop=0.02, verified_edge_support=False):
    """Physical seating only; a single corner inside the slot cannot establish support.

    verified_edge_support requires fresh views of the lower edge at both rails,
    its floor contact and restraint against tipping. It is not a model-axis test.
    """
    if not verified_geometry:
        return {'status': 'geometry_unverified'}
    if not verified_edge_support:
        return {'status': 'edge_support_unverified'}
    grasp_xyz = grasp_point(arm)[0]
    result = release_check(arm, support_region, below_grasp=grasp_xyz[2] - bottom_xyz[2],
                           offset_xy=[bottom_xyz[0] - grasp_xyz[0], bottom_xyz[1] - grasp_xyz[1]],
                           support_z=support_z, margin=margin, max_drop=max_drop)
    if result['status'] != 'ok':
        return {'status': 'release_withheld', 'check': result}
    opened = set_gripper(arm, 0.3, settle_steps=2)
    return {'status': 'inspect_support_before_full_release', 'check': result, 'opening': opened}
