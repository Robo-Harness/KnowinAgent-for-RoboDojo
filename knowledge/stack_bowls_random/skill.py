"""Task skill code for stack_bowls_random: preloaded after the shared library into every program; see SKILL.md §4."""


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


# ==== rim_from_pixels

def upright_rim_from_pixels(observation, camera, source_pose, center_pixel,
                            opposite_edge_a, opposite_edge_b, inner_radius_ratio,
                            rim_z, support_z):
    """Reconstruct a circular upright rim at an independently supported height.

    Needs shared/geometry.py. Pixels are native-resolution; heights are
    world metres. This does not establish that the supplied height is correct.
    """
    import numpy as np
    if not 0 < inner_radius_ratio < 1 or rim_z <= support_z:
        return {'status': 'invalid_height_or_radius_ratio'}
    center = rgb_plane_point(observation, camera, center_pixel, rim_z)
    a = rgb_plane_point(observation, camera, opposite_edge_a, rim_z)
    b = rgb_plane_point(observation, camera, opposite_edge_b, rim_z)
    radius = float(np.linalg.norm(b - a) / 2)
    center_error = float(np.linalg.norm(center - (a + b) / 2))
    if radius <= 0 or center_error > 0.1 * radius:
        return {'status': 'inconsistent_rim_pixels', 'center_error_m': center_error}
    pose = dict(source_pose)
    pose['center_xyz'] = [float(center[0]), float(center[1]), (rim_z + support_z) / 2]
    pose['top_z'] = float(rim_z)
    pose['height_m'] = float(rim_z - support_z)
    pose['length_m'] = 2 * radius
    pose['width_m'] = 2 * radius
    return {'status': 'geometry_ready', 'pose': pose,
            'inner_radius_m': radius * inner_radius_ratio,
            'radius_m': radius, 'center_error_m': center_error,
            'height_verified': False}


# ==== settled_rim

def settled_rim_lift(arm, bowl_pose, yaw, pitch, support_z,
                     lift=0.065, settle_ticks=12, lift_step=0.006,
                     label='settled_rim'):
    """Settle and lift from ACTUAL contact; inspect wall capture before recovery use."""
    settle = set_gripper(arm, 0, settle_steps=settle_ticks, until_still=False)
    opening = float(get_observation()['state'][arm + '_ee_joint_state'][0])
    if opening <= 0.01:
        return {'status': 'empty_after_settle', 'settle': settle,
                'retention_verified': False}
    checkpoint(label + '_before_lift', 'mark')
    target = list(grasp_point(arm)[0])
    target[2] += lift
    reach = check_reach(target, yaw=yaw, pitch=pitch, arms=(arm,))
    checkpoint(label + '_lift_reachable', reach[arm]['reachable'] is True)
    motion = move_to(arm, target, frame='grasp', yaw=yaw, pitch=pitch,
                     translation_step=lift_step, on_stall='return',
                     label=label + '_slow_lift')
    if motion['status'] != 'tracking_reached':
        return {'status': 'lift_failed', 'settle': settle, 'lift': motion,
                'retention_verified': False}
    checkpoint(label + '_retained', 'lift_retained', arm=arm,
               before=label + '_before_lift', source=bowl_pose['center_xyz'],
               support_z=support_z)
    return {'status': 'retained_check_images', 'settle': settle,
            'lift': motion, 'grasp': grasp_point(arm),
            'retention_verified': False}


def settled_rim_pick(arm, bowl_pose, contact_xy, yaw, depth, support_z,
                     lift=0.065, settle_ticks=12, lift_step=0.006,
                     label='settled_rim'):
    """Measured wall pick. A failed contact needs image review, not automatic retry."""
    pose = dict(bowl_pose)
    pose['center_xyz'] = [float(contact_xy[0]), float(contact_xy[1]),
                          float(bowl_pose['center_xyz'][2])]
    pose['grasp_yaw'] = float(yaw)
    result = pick(arm, pose, yaw=yaw, depth=depth, lift=0.0, label=label)
    if result['status'] != 'lifted':
        return {'status': 'pick_failed', 'pick': result,
                'recovery': 'Inspect actual wall capture before settled_rim_lift',
                'retention_verified': False}
    lifted = settled_rim_lift(arm, bowl_pose, result['yaw'], result['pitch'],
                              support_z, lift, settle_ticks, lift_step, label)
    lifted['pick'] = result
    return lifted
