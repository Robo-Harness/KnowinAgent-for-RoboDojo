"""Task skill code for imitate_sorting_sequence: preloaded after the shared library into every program; see SKILL.md §4."""

import math


# ==== ordered_transfer

def pick_for_transfer(arm, source_pose, support_z, label,
                      depth=None, lift=0.10):
    """Pick and check retention; a risky object still needs a lifted image."""
    source = source_pose['center_xyz']
    target = [source[0], source[1], grasp_height(source_pose, depth)]
    reach = check_reach(target, yaw=source_pose['grasp_yaw'], pitch=90,
                        arms=(arm,))
    if reach.get(arm, {}).get('reachable') is not True:
        return {'status': 'source_reach_uncertain', 'reach': reach}
    checkpoint(label + '_before', 'mark')
    picked = pick(arm, source_pose, depth=depth, lift=lift,
                  label=label + '_pick')
    if picked['status'] != 'lifted':
        return {'status': 'pick_failed', 'pick': picked}
    checkpoint(label + '_held', 'lift_retained', arm=arm,
               before=label + '_before', source=source, support_z=support_z)
    return picked


def place_retained(arm, picked, source_pose, support_z, destination_xyz,
                   carry_z, label, target_heading=None, period=180,
                   retreat=0.08):
    """Explicit raise/carry with guards, then release; caller verifies image."""
    if picked.get('status') != 'lifted':
        return {'status': 'pick_not_verified'}
    if len(destination_xyz) != 3 or carry_z < destination_xyz[2] + 0.05:
        return {'status': 'invalid_carry_geometry_holding'}
    yaw = picked['yaw']
    if target_heading is not None:
        yaw = release_yaw(yaw, source_pose['long_axis_deg'],
                          target_heading, period=period)
    current, current_yaw = grasp_point(arm)
    raise_target = [float(current[0]), float(current[1]), float(carry_z)]
    carry_target = [destination_xyz[0], destination_xyz[1], float(carry_z)]
    targets = [('raise', raise_target, current_yaw),
               ('carry', carry_target, yaw),
               ('release', list(destination_xyz), yaw)]
    for stage, target, heading in targets:
        reach = check_reach(target, yaw=heading, pitch=90, arms=(arm,))
        if reach.get(arm, {}).get('reachable') is not True:
            return {'status': stage + '_reach_uncertain_holding',
                    'reach': reach, 'target': target}
    checkpoint(label + '_carry_before', 'mark')
    for stage, target, heading in targets[:2]:
        moved = move_to(arm, target, frame='grasp', yaw=heading, pitch=90,
                        label=label + '_' + stage, on_stall='return')
        if moved['status'] != 'tracking_reached':
            return {'status': stage + '_failed_holding', 'motion': moved}
        checkpoint(label + '_' + stage + '_pose', 'pose', arm=arm,
                   xyz=target, frame='grasp', tolerance=0.005)
    checkpoint(label + '_carry_held', 'lift_retained', arm=arm,
               before=label + '_carry_before', source=source_pose['center_xyz'],
               support_z=support_z)
    placed = place(arm, list(destination_xyz), yaw=yaw, period=period,
                   clearance=carry_z-destination_xyz[2], retreat=retreat,
                   label=label + '_place')
    failures = []
    for stage in ['raise', 'carry', 'lower', 'retreat']:
        if stage in placed:
            allowed = ['tracking_reached', 'blocked'] if stage == 'lower' else ['tracking_reached']
            if placed[stage].get('status') not in allowed:
                failures.append(stage)
    status = placed['status']
    if status == 'released' and failures:
        status = 'released_with_motion_failure'
    return {'status': status, 'motion_failures': failures,
            'holding_at_lift': picked.get('holding'),
            'release_xyz': list(destination_xyz), 'release_yaw': yaw,
            'place': placed, 'verification': 'fresh_image_and_measurement_required'}


def transfer_object(arm, source_pose, destination_xy, release_bottom_z,
                    support_z, carry_z, label, target_heading=None,
                    depth=None, period=180, lift=0.10, retreat=0.08):
    """Batch one proven stable grasp; destination XY is the grasp-point XY."""
    if len(destination_xy) != 2:
        return {'status': 'invalid_destination'}
    picked = pick_for_transfer(arm, source_pose, support_z, label,
                               depth=depth, lift=lift)
    if picked['status'] != 'lifted':
        return picked
    below_grasp = picked['grasp_z'] - (source_pose['top_z']-source_pose['height_m'])
    destination = [destination_xy[0], destination_xy[1],
                   release_bottom_z + below_grasp]
    result = place_retained(arm, picked, source_pose, support_z,
                            destination, carry_z, label,
                            target_heading=target_heading, period=period,
                            retreat=retreat)
    result['below_grasp'] = below_grasp
    return result


# ==== region_grasp

def transverse_region_pose(region_pose, other_region_center, min_axis_m=0.015):
    """Use two measured regions to choose a transverse grasp on solid material."""
    delta_x = region_pose['center_xyz'][0] - other_region_center[0]
    delta_y = region_pose['center_xyz'][1] - other_region_center[1]
    if math.hypot(delta_x, delta_y) < min_axis_m:
        return {'status': 'axis_ambiguous'}
    pose = dict(region_pose)
    axis = math.degrees(math.atan2(delta_y, delta_x))
    pose['grasp_yaw'] = axis + 90.0
    return {'status': 'geometry_ready', 'pose': pose, 'axis_deg': axis}


def held_release_target(grasp_xyz, held_center_xyz, lowest_z,
                        landing_xy, rim_z, margin=0.018):
    """Offset a release using currently held geometry at unchanged orientation."""
    return [landing_xy[0] + grasp_xyz[0] - held_center_xyz[0],
            landing_xy[1] + grasp_xyz[1] - held_center_xyz[1],
            rim_z + grasp_xyz[2] - lowest_z + margin]


# ==== return_origin

def return_to_saved_origin(reset_state, concurrent=False):
    """Return open arms after verified release and a collision-clear retreat."""
    for arm in ['left', 'right']:
        pose = reset_state[arm + '_ee_pose']
        reach = check_reach(pose[:3], quaternion=pose[3:], frame='ee',
                            arms=(arm,))
        if reach.get(arm, {}).get('reachable') is not True:
            return {'status': 'return_reach_uncertain', 'arm': arm, 'reach': reach}
    if concurrent:
        left = reset_state['left_ee_pose']
        right = reset_state['right_ee_pose']
        return both(left={'xyz': left[:3], 'quaternion': left[3:],
                          'frame': 'ee', 'grip': 1.0, 'label': 'return_origin'},
                    right={'xyz': right[:3], 'quaternion': right[3:],
                           'frame': 'ee', 'grip': 1.0, 'label': 'return_origin'})
    results = {}
    for arm in ['left', 'right']:
        pose = reset_state[arm + '_ee_pose']
        moved = move_to(arm, pose[:3], quaternion=pose[3:], frame='ee',
                        grip=1.0, label='return_origin')
        results[arm] = moved
        if moved['status'] != 'tracking_reached':
            return {'status': 'return_incomplete', 'motions': results}
    return {'status': 'returned_check_score', 'motions': results}


# ==== watch_demo

def hold_demo_window(reset_state, ticks):
    """Advance a bounded demo window while holding both saved reset joints."""
    if int(ticks) != ticks or ticks < 1:
        return {'status': 'invalid_ticks', 'calls': 0}
    action = {
        'left_arm_joint_state': list(reset_state['left_arm_joint_state']),
        'right_arm_joint_state': list(reset_state['right_arm_joint_state']),
        'left_ee_joint_state': [1.0],
        'right_ee_joint_state': [1.0],
    }
    for index in range(int(ticks)):
        observation, reward, terminated, truncated, info = step(action)
        if terminated or truncated:
            return {'status': 'episode_over', 'calls': index + 1}
    return {'status': 'window_complete', 'calls': int(ticks)}
