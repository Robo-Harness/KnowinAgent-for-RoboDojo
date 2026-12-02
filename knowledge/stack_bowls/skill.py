"""Task skill code for stack_bowls: preloaded after the shared library into every program; see SKILL.md §4."""


# ==== bowl_rim

def bowl_rim_geometry(pose, inner_radius_m, yaw=None, side=1, depth_m=0.008):
    """Measured circular wall geometry; default depth must be rechecked."""
    import math
    length = float(pose['length_m'])
    width = float(pose['width_m'])
    outer_radius = min(length, width) / 2
    if min(length, width) <= 0 or max(length, width) / min(length, width) > 1.15:
        return {'status': 'needs_local_rim_geometry', 'reason': 'noncircular or oblique footprint'}
    if not 0 < inner_radius_m < outer_radius or side not in [-1, 1]:
        return {'status': 'invalid_geometry'}
    if depth_m <= 0 or depth_m + FINGERTIP_BEYOND_GRASP_M >= pose['height_m']:
        return {'status': 'insufficient_floor_clearance'}
    heading = float(pose['grasp_yaw'] if yaw is None else yaw)
    radial = (inner_radius_m + outer_radius) / 2
    offset = [side * radial * math.cos(math.radians(heading)),
              side * radial * math.sin(math.radians(heading))]
    rim_pose = dict(pose)
    center = list(pose['center_xyz'])
    center[0] += offset[0]
    center[1] += offset[1]
    rim_pose['center_xyz'] = center
    rim_pose['grasp_yaw'] = heading
    return {'status': 'geometry_ready', 'pose': rim_pose, 'yaw': heading,
            'nominal_offset_xy': offset, 'depth_m': depth_m,
            'physical_height_m': pose['height_m']}


def pick_bowl_rim(arm, pose, inner_radius_m, yaw=None, side=1,
                  depth_m=0.008, lift_m=0.10, reserve_native=None, label='bowl_rim'):
    """Fast tested pick; caller must verify actual attachment before carry."""
    geometry = bowl_rim_geometry(pose, inner_radius_m, yaw, side, depth_m)
    if geometry['status'] != 'geometry_ready':
        return geometry
    result = pick(arm, geometry['pose'], yaw=geometry['yaw'], depth=depth_m,
                  lift=lift_m, reserve_native=reserve_native, label=label)
    return {'status': result['status'], 'pick': result, 'geometry': geometry,
            'retention_verified': False}


# ==== settled_rim

def settled_rim_pick(arm, bowl_pose, contact_xy, yaw, depth, support_z,
                     lift=0.065, settle_ticks=12, lift_step=0.006,
                     label='settled_rim'):
    """Tested settle/slow-lift sequence; support_z is freshly measured."""
    pose = dict(bowl_pose)
    pose['center_xyz'] = [float(contact_xy[0]), float(contact_xy[1]),
                          float(bowl_pose['center_xyz'][2])]
    pose['grasp_yaw'] = float(yaw)
    result = pick(arm, pose, yaw=yaw, depth=depth, lift=0.0, label=label)
    if result['status'] != 'lifted':
        return {'status': 'pick_failed', 'pick': result}
    settle = set_gripper(arm, 0, settle_steps=settle_ticks, until_still=False)
    opening = float(get_observation()['state'][arm + '_ee_joint_state'][0])
    if opening <= 0.01:
        return {'status': 'empty_after_settle', 'pick': result, 'settle': settle}
    checkpoint(label + '_before_lift', 'mark')
    target = list(grasp_point(arm)[0])
    target[2] += lift
    motion = move_to(arm, target, frame='grasp', yaw=result['yaw'],
                     pitch=result['pitch'], translation_step=lift_step,
                     on_stall='return', label=label + '_slow_lift')
    if motion['status'] != 'tracking_reached':
        return {'status': 'lift_failed', 'pick': result, 'settle': settle, 'lift': motion}
    checkpoint(label + '_retained', 'lift_retained', arm=arm,
               before=label + '_before_lift', source=bowl_pose['center_xyz'],
               support_z=support_z)
    return {'status': 'retained_check_images', 'pick': result, 'settle': settle,
            'lift': motion, 'grasp': grasp_point(arm)}
