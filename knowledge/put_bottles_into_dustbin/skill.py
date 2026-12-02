"""Task skill code for put_bottles_into_dustbin: preloaded after the shared library into every program; see SKILL.md §4."""


# ==== bottle_transfer

def bottle_stage_height(grasp_z, source_bottom_z, stage_support_z,
                        margin=0.003):
    """Stage grasp-point height, assuming the held bottle keeps its tilt."""
    return stage_support_z + (grasp_z - source_bottom_z) + margin


def bottle_release_xy(target_center_xy, held_center_xy, grasp_xyz):
    """Offset-compensated release XY for an unchanged held-object heading."""
    return [target_center_xy[0] - (held_center_xy[0] - grasp_xyz[0]),
            target_center_xy[1] - (held_center_xy[1] - grasp_xyz[1])]


def release_held_bottle(arm, release_xyz, pick_yaw, source_heading,
                        target_heading, retention_verified,
                        clearance=0.03, retreat=0.06,
                        reserve_native=None, label='bottle_release'):
    """Release a visually verified held bottle; containment remains unverified."""
    if not retention_verified:
        return {'status': 'retention_unverified'}
    if target_heading is None:
        # Match the run2 fixed-heading release: do not request a yaw change.
        yaw = None
        placed = place(arm, release_xyz, clearance=clearance, retreat=retreat,
                       reserve_native=reserve_native, label=label)
    else:
        yaw = release_yaw(pick_yaw, source_heading, target_heading, period=180)
        placed = place(arm, release_xyz, yaw=yaw, period=180,
                       clearance=clearance, retreat=retreat,
                       reserve_native=reserve_native, label=label)
    return {'status': placed['status'], 'place': placed, 'release_yaw': yaw,
            'verification': 'Inspect settled bottle and actual open fingers.'}


def transfer_bottle(arm, pose, release_xyz, target_heading, support_z, label,
                    depth=None, hover=0.05, lift=0.08, clearance=0.03,
                    retreat=0.06, min_retained_opening=0.2,
                    reserve_native=None, motion_proven=False):
    """Batch the successful pick/place sequence only after its route is proven.

    New or uncertain grasps need separate pick, image verification and release.
    Numeric guards cannot establish that an object follows the hand.
    """
    if not motion_proven:
        return {'status': 'motion_not_proven'}
    if arm not in ('left', 'right') or pose is None:
        return {'status': 'invalid_input'}
    if pose['length_m'] <= 0 or pose['width_m'] <= 0:
        return {'status': 'invalid_pose'}
    if (hover < 0 or lift <= 0 or clearance < 0 or retreat < 0
            or not 0 <= min_retained_opening <= 1):
        return {'status': 'invalid_parameters'}
    checkpoint(label + '_before', 'mark')
    picked = pick(arm, pose, depth=depth, hover=hover, lift=lift,
                  reserve_native=reserve_native, label=label + '_pick')
    opening = float(get_observation()['state'][arm + '_ee_joint_state'][0])
    if picked['status'] != 'lifted':
        return {'status': 'pick_failed', 'pick': picked, 'opening': opening}
    if opening < min_retained_opening:
        return {'status': 'retention_suspect', 'pick': picked,
                'opening': opening}
    checkpoint(label + '_held', 'lift_retained', arm=arm,
               before=label + '_before', source=pose['center_xyz'],
               support_z=support_z)
    yaw = release_yaw(picked['yaw'], pose['long_axis_deg'],
                      target_heading, period=180)
    placed = place(arm, release_xyz, yaw=yaw, period=180,
                   clearance=clearance, retreat=retreat,
                   reserve_native=reserve_native, label=label + '_place')
    return {'status': placed['status'], 'pick': picked,
            'holding_after_pick': picked.get('holding'), 'opening': opening,
            'pick_yaw': picked['yaw'], 'pick_pitch': picked.get('pitch'),
            'grasp_z': picked['grasp_z'], 'place': placed,
            'verification': 'Release unverified; inspect before subgoal_done.'}


# ==== horizontal_bottle

def horizontal_bottle_pick(arm, pose, grasp_z, yaw, support_z,
                           fingertip_below_grasp, hover=0.05, lift=0.06,
                           min_retained_opening=0.2, support_margin=0.002,
                           reserve_native=None, label='bottle_pick'):
    """Pick a measured horizontal body; stop for image verification before carry."""
    if arm not in ('left', 'right') or pose is None:
        return {'status': 'invalid_input'}
    if pose['length_m'] <= 0 or pose['width_m'] <= 0:
        return {'status': 'invalid_pose'}
    depth = float(pose['top_z']) - float(grasp_z)
    if (depth < 0 or hover < 0 or lift <= 0 or support_margin < 0
            or fingertip_below_grasp < 0
            or not 0 <= min_retained_opening <= 1
            or grasp_z < support_z + fingertip_below_grasp + support_margin):
        return {'status': 'invalid_grasp_parameters'}
    center = pose['center_xyz']
    checks = []
    candidates = []
    # The practice wrapper allowed pick to select either equivalent yaw.
    # Require both routes rather than assuming the requested yaw is pinned.
    for candidate_yaw in (yaw, yaw + 180):
        route_ok = True
        travel = 0.0
        for z in (grasp_z, grasp_z + hover, grasp_z + lift):
            reach = check_reach([center[0], center[1], z], yaw=candidate_yaw,
                                pitch=90, frame='grasp', arms=(arm,))[arm]
            checks.append({'yaw': candidate_yaw, 'z': z, 'reach': reach})
            if reach['reachable'] is not True:
                route_ok = False
            travel += reach.get('joint_travel_deg') or 0.0
        if route_ok:
            candidates.append((travel, candidate_yaw))
    if len(candidates) != 2:
        return {'status': 'route_not_confirmed', 'checks': checks}
    candidates.sort()
    result = pick(arm, pose, yaw=candidates[0][1], depth=depth, hover=hover,
                  lift=lift, reserve_native=reserve_native, label=label)
    opening = float(get_observation()['state'][arm + '_ee_joint_state'][0])
    if result['status'] != 'lifted':
        return {'status': 'pick_failed', 'pick': result, 'opening': opening,
                'checks': checks}
    if opening < min_retained_opening:
        return {'status': 'retention_suspect', 'pick': result,
                'opening': opening, 'checks': checks}
    return {'status': 'image_verification_required', 'pick': result,
            'opening': opening, 'checks': checks}


# ==== tilted_bottle

def carry_bottle_inward(arm, target_xyz, retention_verified,
                         path='joint', reserve_native=None,
                         label='bottle_inward'):
    """Carry a verified held bottle without changing its current quaternion."""
    if arm not in ('left', 'right') or not retention_verified:
        return {'status': 'retention_unverified'}
    state = get_observation()['state']
    quaternion = list(state[arm + '_ee_pose'][3:])
    before_width = float(state[arm + '_ee_joint_state'][0])
    reach = check_reach(target_xyz, quaternion=quaternion, frame='grasp',
                        arms=(arm,))[arm]
    if reach['reachable'] is not True:
        return {'status': 'route_not_confirmed', 'reach': reach}
    moved = move_to(arm, target_xyz, quaternion=quaternion, frame='grasp',
                    path=path, reserve_native=reserve_native, label=label,
                    on_stall='return')
    after_width = float(get_observation()['state'][arm + '_ee_joint_state'][0])
    if moved['status'] != 'tracking_reached':
        return {'status': 'carry_failed', 'move': moved,
                'opening_before': before_width, 'opening_after': after_width}
    return {'status': 'image_verification_required', 'move': moved,
            'quaternion': quaternion, 'opening_before': before_width,
            'opening_after': after_width,
            'verification': 'Inspect coupled bottle motion before placing.'}
