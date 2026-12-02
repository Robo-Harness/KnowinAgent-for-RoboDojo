"""Task skill code for plug_in_charger: preloaded after the shared library into every program; see SKILL.md §4."""

import numpy as np


# ==== charger_finish

def charger_release_clear(clear_grasp_xyz, yaw_deg, pitch_deg=0, arm='right'):
    """Release, then checked retreat. A stall requires fresh visual reassessment."""
    if arm not in ('left', 'right'):
        raise ValueError('Choose left or right')
    release = set_gripper(arm, 1.0, label='charger_release')
    clear = move_to(arm, clear_grasp_xyz, yaw=yaw_deg, pitch=pitch_deg,
                    frame='grasp', path='line', label='charger_clear')
    checkpoint('charger_clear_reached', 'pose', arm=arm, xyz=clear_grasp_xyz,
               frame='grasp', tolerance=0.008)
    return {'release': release, 'clear': clear}


def charger_return_origins(start_state, path='auto'):
    """Concurrent saved-EE return after confirmed seating and actual clearance."""
    if path not in ('auto', 'joint'):
        raise ValueError('Tested return paths are auto and joint')
    return both(left=dict(xyz=start_state['left_ee_pose'][:3],
                          quaternion=start_state['left_ee_pose'][3:],
                          frame='ee', grip=1.0, path=path, label='charger_left_origin'),
                right=dict(xyz=start_state['right_ee_pose'][:3],
                           quaternion=start_state['right_ee_pose'][3:],
                           frame='ee', grip=1.0, path=path, label='charger_right_origin'))


# ==== charger_geometry

def charger_rotation_matrix(rotation):
    """Validate a finite, proper grasp-to-world rotation; moves nothing."""
    result = np.asarray(rotation, dtype=float)
    if result.shape != (3, 3) or not np.all(np.isfinite(result)):
        raise ValueError('Expected a finite 3x3 rotation')
    if not np.allclose(result.T @ result, np.eye(3), atol=1e-5) or not np.isclose(np.linalg.det(result), 1.0, atol=1e-5):
        raise ValueError('Expected a proper rotation')
    return result


def charger_pin_geometry(tip_a_world, tip_b_world, source_grasp_xyz,
                         source_grasp_rotation):
    """Express simultaneous rigid tip measurements in their grasp frame."""
    tips = np.asarray([tip_a_world, tip_b_world], dtype=float)
    grasp = np.asarray(source_grasp_xyz, dtype=float)
    rotation = charger_rotation_matrix(source_grasp_rotation)
    if tips.shape != (2, 3) or grasp.shape != (3,):
        raise ValueError('Expected two world tips and a grasp XYZ')
    if not np.all(np.isfinite(tips)) or not np.all(np.isfinite(grasp)):
        raise ValueError('Tip and grasp coordinates must be finite')
    if np.linalg.norm(tips[1] - tips[0]) <= 0:
        raise ValueError('Two distinct tips are required')
    local_tips = (rotation.T @ (tips - grasp).T).T
    return {'tips_local': local_tips, 'midpoint_local': np.mean(local_tips, axis=0),
            'spacing_m': float(np.linalg.norm(tips[1] - tips[0]))}


def charger_pair_yaw(tips_local, hole_a_world, hole_b_world, zero_yaw_rotation):
    """Align the pin pair, including its offset from gripper yaw zero."""
    tips = np.asarray(tips_local, dtype=float)
    holes = np.asarray([hole_a_world, hole_b_world], dtype=float)
    rotation = charger_rotation_matrix(zero_yaw_rotation)
    if tips.shape != (2, 3) or holes.shape != (2, 3) or not np.all(np.isfinite(tips)) or not np.all(np.isfinite(holes)):
        raise ValueError('Expected two finite local tips and two finite world holes')
    pin_axis = rotation @ (tips[1] - tips[0])
    hole_axis = holes[1] - holes[0]
    if min(np.linalg.norm(pin_axis[:2]), np.linalg.norm(hole_axis[:2])) < 1e-8:
        raise ValueError('Pair headings must have nonzero XY projections')
    angle = np.degrees(np.arctan2(hole_axis[1], hole_axis[0]) -
                       np.arctan2(pin_axis[1], pin_axis[0]))
    return float((angle + 180.0) % 360.0 - 180.0)


def charger_grasp_target(socket_midpoint_world, pin_midpoint_local,
                         target_grasp_rotation, tip_clearance_m):
    """Grasp XYZ: positive clearance above plane, negative for intended depth."""
    socket = np.asarray(socket_midpoint_world, dtype=float)
    local = np.asarray(pin_midpoint_local, dtype=float)
    rotation = charger_rotation_matrix(target_grasp_rotation)
    if socket.shape != (3,) or local.shape != (3,) or not np.all(np.isfinite(socket)) or not np.all(np.isfinite(local)) or not np.isfinite(tip_clearance_m):
        raise ValueError('Expected finite XYZ vectors and clearance')
    return socket - rotation @ local + np.array([0.0, 0.0, float(tip_clearance_m)])


def charger_tip_estimate(grasp_xyz, actual_grasp_rotation, tips_local,
                         socket_midpoint_world):
    """Conditional geometry only: does not establish contact or insertion."""
    rotation = charger_rotation_matrix(actual_grasp_rotation)
    local = np.asarray(tips_local, dtype=float)
    grasp = np.asarray(grasp_xyz, dtype=float)
    socket = np.asarray(socket_midpoint_world, dtype=float)
    if local.shape != (2, 3) or grasp.shape != (3,) or socket.shape != (3,):
        raise ValueError('Expected two local tips, grasp XYZ and socket XYZ')
    if not all(np.all(np.isfinite(v)) for v in (local, grasp, socket)):
        raise ValueError('Coordinates must be finite')
    tips = (rotation @ local.T).T + grasp
    midpoint = np.mean(tips, axis=0)
    return {'tips_world': tips, 'midpoint_world': midpoint,
            'midpoint_xy_error_m': midpoint[:2] - socket[:2],
            'tip_depths_m': socket[2] - tips[:, 2],
            'pair_axis_world': tips[1] - tips[0]}


# ==== charger_refine

def charger_pixel_on_x_plane(observation, camera, pixel, plane_x):
    """Intersect a current pixel ray with an assumed world-X plane, not depth."""
    calibration = observation['camera_calibration'][camera]
    transform = np.asarray(calibration['extrinsics_world'], dtype=float)
    intrinsics = np.asarray(calibration['intrinsics'], dtype=float)
    uv = np.asarray(pixel, dtype=float)
    if transform.shape != (4, 4) or intrinsics.shape != (3, 3) or uv.shape != (2,):
        raise ValueError('Expected 4x4 extrinsics, 3x3 intrinsics and a pixel pair')
    if not all(np.all(np.isfinite(v)) for v in (transform, intrinsics, uv)) or not np.isfinite(plane_x):
        raise ValueError('Calibration, pixel and plane must be finite')
    ray = transform[:3, :3] @ np.linalg.solve(intrinsics, [uv[0], uv[1], 1.0])
    if abs(float(ray[0])) < 1e-6:
        raise ValueError('Ray nearly parallel to X plane')
    scale = (float(plane_x) - transform[0, 3]) / ray[0]
    if scale <= 0:
        raise ValueError('Plane intersection is behind camera')
    return transform[:3, 3] + scale * ray


def charger_refine_tip_on_x_plane(observation, camera, pixel, tip_index,
                                   grasp_xyz, actual_grasp_rotation, tips_local):
    """Translate a rigid tip pair from one identified tip; preserves assumed X."""
    if tip_index not in (0, 1):
        raise ValueError('tip_index must identify tip 0 or 1')
    rotation = charger_rotation_matrix(actual_grasp_rotation)
    grasp = np.asarray(grasp_xyz, dtype=float)
    local = np.asarray(tips_local, dtype=float)
    if grasp.shape != (3,) or local.shape != (2, 3) or not np.all(np.isfinite(grasp)) or not np.all(np.isfinite(local)):
        raise ValueError('Expected finite grasp XYZ and two local tips')
    prior_world = (rotation @ local.T).T + grasp
    seen = charger_pixel_on_x_plane(observation, camera, pixel,
                                    prior_world[tip_index, 0])
    correction = seen - prior_world[tip_index]
    corrected = local + rotation.T @ correction
    return {'tips_local': corrected, 'midpoint_local': np.mean(corrected, axis=0),
            'spacing_m': float(np.linalg.norm(corrected[1] - corrected[0])),
            'correction_world': correction, 'seen_tip_world': seen,
            'assumed_plane_x': float(prior_world[tip_index, 0])}


# ==== charger_setup

def charger_relocate_strip(strip_pose, site_xy, support_z, strip_heading_deg,
                           release_clearance_m=0.003, arm='left', pick_yaw_deg=None):
    """Conditional strip transfer; inspect flat release and remeasure afterward."""
    if arm not in ('left', 'right'):
        raise ValueError('Choose left or right')
    checkpoint('charger_strip_before', 'mark')
    options = {} if pick_yaw_deg is None else {'yaw': pick_yaw_deg}
    result = pick(arm, strip_pose, label='charger_strip_pick', **options)
    checkpoint('charger_strip_retained', 'lift_retained', arm=arm,
               before='charger_strip_before', source=strip_pose['center_xyz'],
               support_z=support_z)
    bottom_offset = result['grasp_z'] - (strip_pose['top_z'] - strip_pose['height_m'])
    target = [site_xy[0], site_xy[1], support_z + bottom_offset + release_clearance_m]
    yaw = release_yaw(result['yaw'], strip_pose['long_axis_deg'],
                      strip_heading_deg, period=180)
    placed = place(arm, target, yaw=yaw, period=180, label='charger_strip_place')
    return {'pick': result, 'place': placed, 'target_grasp_xyz': target}


def charger_pick_body(charger_pose, pick_yaw_deg, support_z, lift_m=0.12, arm='right'):
    """Transverse body pick; actual receipt defines the source grasp transform."""
    if arm not in ('left', 'right'):
        raise ValueError('Choose left or right')
    checkpoint('charger_body_before', 'mark')
    result = pick(arm, charger_pose, yaw=pick_yaw_deg, lift=lift_m,
                  label='charger_body_pick')
    checkpoint('charger_body_retained', 'lift_retained', arm=arm,
               before='charger_body_before', source=charger_pose['center_xyz'],
               support_z=support_z)
    return result


def charger_upright_high(high_grasp_xyz, stage_grasp_xyz, yaw_deg, pitch_deg=0,
                         arm='right'):
    """Checked high line rotation, then joint-path lowering at that orientation."""
    if arm not in ('left', 'right'):
        raise ValueError('Choose left or right')
    high = move_to(arm, high_grasp_xyz, yaw=yaw_deg, pitch=pitch_deg,
                   frame='grasp', path='line', label='charger_upright_high')
    checkpoint('charger_high_reached', 'pose', arm=arm, xyz=high_grasp_xyz,
               frame='grasp', tolerance=0.005)
    stage = move_to(arm, stage_grasp_xyz, yaw=yaw_deg, pitch=pitch_deg,
                    frame='grasp', path='joint', label='charger_upright_stage')
    checkpoint('charger_stage_reached', 'pose', arm=arm, xyz=stage_grasp_xyz,
               frame='grasp', tolerance=0.005)
    return {'high': high, 'stage': stage}
