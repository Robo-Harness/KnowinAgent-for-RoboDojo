"""Task skill code for classify_objects: preloaded after the shared library into every program; see SKILL.md §4."""


# ==== return_sort_origin

def return_sort_origin(origin, max_steps=60, right_reserve=50, final_reserve=30):
    """Sequential saved-joint return; include shared/return_joints.py first."""
    left = return_joint_stage(
        'left', origin['left_arm_joint_state'], max_steps=max_steps,
        remaining_steps=budget_panel()['native_steps_remaining'],
        reserve_steps=right_reserve)
    if left['status'] != 'joints_reached':
        return {'status': 'left_return_incomplete', 'left': left}
    checkpoint('sort_left_origin', 'pose', arm='left',
               xyz=origin['left_ee_pose'][:3], frame='ee', tolerance=0.03)
    right = return_joint_stage(
        'right', origin['right_arm_joint_state'], max_steps=max_steps,
        remaining_steps=budget_panel()['native_steps_remaining'],
        reserve_steps=final_reserve)
    panel = budget_panel()
    return {'status': 'origin_verified' if panel['at_origin_for_scoring']
            else 'origin_unverified', 'left': left, 'right': right,
            'at_origin_for_scoring': panel['at_origin_for_scoring']}


# ==== ring_center_pose

def ring_center_pose(observation, camera, pixel, plane_z, measured_pose,
                     grasp_yaw, maximum_shift_m=0.05):
    """No motion. Include shared/geometry.py; caller verifies full silhouette and plane."""
    center = rgb_plane_point(observation, camera, pixel, plane_z)
    previous = np.asarray(measured_pose['center_xyz'], dtype=float)
    shift = float(np.linalg.norm(center[:2] - previous[:2]))
    if not np.all(np.isfinite(center)):
        return {'status': 'invalid_projection'}
    if shift > maximum_shift_m:
        return {'status': 'projection_inconsistent', 'center_shift_m': shift,
                'projected_center': center.tolist()}
    pose = measured_pose.copy()
    pose['center_xyz'] = center.tolist()
    pose['grasp_yaw'] = float(grasp_yaw)
    return {'status': 'pose_ready_requires_visual_check', 'pose': pose,
            'center_shift_m': shift, 'plane_z': float(plane_z)}


# ==== tilted_basket_approach

def tilted_basket_approach(arm, pose, slot_xy, carry_z, near_z, release_z,
                           carry_yaw, carry_pitch, support_z,
                           reserve_native=50, label='device'):
    """Pick with the library and stop holding above a basket for local release."""
    result = {'status': 'preflight', 'reach': {}}
    for name, height in [('carry', carry_z), ('near', near_z), ('release', release_z)]:
        target = [slot_xy[0], slot_xy[1], height]
        reach = check_reach(target, yaw=carry_yaw, pitch=carry_pitch, arms=(arm,))[arm]
        result['reach'][name] = reach
        if reach['reachable'] is not True:
            result['status'] = name + '_unreachable'
            return result
    checkpoint('sort_reserve', 'native_reserve', min_remaining=reserve_native)
    checkpoint('sort_pick_start', 'mark')
    picked = pick(arm, pose, reserve_native=reserve_native, label=label+'_pick')
    result['pick'] = picked
    if picked['status'] != 'lifted':
        result['status'] = 'pick_failed'
        return result
    checkpoint('sort_lift_held', 'lift_retained', arm=arm, before='sort_pick_start',
               source=pose['center_xyz'], support_z=support_z)
    point, yaw = grasp_point(arm)
    raised_z = max(float(point[2]), carry_z)
    if raised_z > carry_z + 0.003:
        result['status'] = 'held_above_checked_carry_height'
        return result
    stages = [('tilt', [float(point[0]), float(point[1]), carry_z], False),
              ('carry', [slot_xy[0], slot_xy[1], carry_z], False),
              ('near', [slot_xy[0], slot_xy[1], near_z], True)]
    for name, target, precise in stages:
        reach = check_reach(target, yaw=carry_yaw, pitch=carry_pitch, arms=(arm,))[arm]
        if reach['reachable'] is not True:
            result['status'] = 'held_' + name + '_unreachable'
            result['reach'][name] = reach
            return result
        motion = move_to(arm, target, yaw=carry_yaw, pitch=carry_pitch,
                         frame='grasp', precision=precise, stop_on_contact=precise,
                         reserve_native=reserve_native, on_stall='return',
                         label=label+'_tilt')
        result[name] = motion
        if motion['status'] != 'tracking_reached':
            result['status'] = 'held_' + name + '_' + motion['status']
            return result
    result['status'] = 'ready_for_local_release'
    result['grasp_point'] = grasp_point(arm)[0].tolist()
    return result


# ==== tilted_delivery_stages

def tilt_held_for_delivery(arm, carry_z, yaw, pitch, reserve_native=80, label='held_tilt'):
    """Orient an already retained object; inspect attachment before the next stage."""
    point, old_yaw = grasp_point(arm)
    target = [float(point[0]), float(point[1]), carry_z]
    reach = check_reach(target, yaw=yaw, pitch=pitch, arms=(arm,))[arm]
    if reach['reachable'] is not True:
        return {'status': 'tilt_unreachable', 'reach': reach}
    motion = move_to(arm, target, yaw=yaw, pitch=pitch, frame='grasp',
                     reserve_native=reserve_native, on_stall='return', label=label)
    return {'status': 'tilted_unverified' if motion['status'] == 'tracking_reached'
            else 'tilt_failed', 'motion': motion}


def approach_tilted_slot(arm, slot_xy, carry_z, near_z, yaw, pitch,
                         reserve_native=80, label='tilted_slot'):
    """After visual retention check, carry and stop held above a measured slot."""
    result = {'status': 'preflight', 'reach': {}}
    for name, z in [('carry', carry_z), ('near', near_z)]:
        reach = check_reach([slot_xy[0], slot_xy[1], z], yaw=yaw, pitch=pitch,
                            arms=(arm,))[arm]
        result['reach'][name] = reach
        if reach['reachable'] is not True:
            result['status'] = name + '_unreachable'
            return result
    carry = move_to(arm, [slot_xy[0], slot_xy[1], carry_z], yaw=yaw,
                    pitch=pitch, frame='grasp', reserve_native=reserve_native,
                    on_stall='return', label=label+'_carry')
    result['carry'] = carry
    if carry['status'] != 'tracking_reached':
        result['status'] = 'carry_failed'
        return result
    checkpoint('tilted_over_slot', 'pose', arm=arm,
               xyz=[slot_xy[0], slot_xy[1], carry_z], frame='grasp', tolerance=.01)
    near = move_to(arm, [slot_xy[0], slot_xy[1], near_z], yaw=yaw,
                   pitch=pitch, frame='grasp', precision=True,
                   stop_on_contact=True, reserve_native=reserve_native,
                   on_stall='return', label=label+'_near')
    result['near'] = near
    result['status'] = ('ready_for_local_release' if near['status'] == 'tracking_reached'
                        else 'near_requires_inspection')
    return result


# ==== vertical_transfer

def vertical_transfer(arm, pose, destination, support_z, lift=0.065, clearance=0.06, retreat=0.045, yaw=None):
    """Measured vertical pick/place; caller verifies released image before marking done."""
    chosen = pose['grasp_yaw'] if yaw is None else yaw
    source_z = grasp_height(pose, min(pose['height_m'] / 2.0, 0.02))
    carry_z = max(source_z + lift, destination[2] + clearance)
    for z in [carry_z, destination[2], destination[2] + retreat]:
        reach = check_reach([destination[0], destination[1], z], yaw=chosen, pitch=90, arms=(arm,))
        alternate = check_reach([destination[0], destination[1], z], yaw=chosen + 180, pitch=90, arms=(arm,))
        if reach[arm]['reachable'] is not True and alternate[arm]['reachable'] is not True:
            return {'status': 'destination_unreachable', 'height': z, 'reach': reach}
    checkpoint('transfer_mark', 'mark')
    picked = pick(arm, pose, yaw=yaw, lift=lift)
    if picked['status'] != 'lifted':
        return {'status': 'pick_failed', 'pick': picked}
    descent = picked.get('descend', {})
    if descent.get('position_error_m', 0) > 0.01:
        return {'status': 'contact_above_target', 'pick': picked}
    checkpoint('transfer_held', 'lift_retained', arm=arm, before='transfer_mark', source=pose['center_xyz'], support_z=support_z)
    placed = place(arm, destination, clearance=clearance, retreat=retreat)
    return {'status': 'released_unverified' if placed['status'] == 'released' else 'place_failed', 'pick': picked, 'place': placed}
