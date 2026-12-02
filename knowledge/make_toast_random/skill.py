"""Task skill code for make_toast_random: preloaded after the shared library into every program; see SKILL.md §4."""

import numpy as np


# ==== outer_slice

"""Extraction-only fallback using a fresh, individually resolved source pose."""


def extract_outer_slice(arm, pose, opening, depth_m, lift_m, label='slice'):
    if arm not in ['left', 'right']:
        return {'status': 'invalid_arm'}
    if not 0 < opening <= 1 or not 0 < depth_m < pose['height_m'] or lift_m < 0.025:
        return {'status': 'invalid_parameters'}
    result = pick(arm, pose, yaw=pose['grasp_yaw'], depth=depth_m,
                  opening=opening, lift=lift_m, label=label)
    return {'status': result['status'], 'pick': result,
            'needs_image_verification': True}


# ==== toast_geometry

"""Measured toast geometry; uses shared/geometry.py first."""


def toast_slot_from_pixels(camera, ordered_rim_pixels, rim_z):
    """Project ordered rim corners onto an independently measured horizontal plane."""
    pixels = np.asarray(ordered_rim_pixels, dtype=float)
    if pixels.shape != (4, 2) or not np.all(np.isfinite(pixels)):
        return {'status': 'invalid_pixels'}
    obs = get_observation()
    points = np.asarray([rgb_plane_point(obs, camera, p, rim_z) for p in pixels])
    edges = np.roll(points, -1, axis=0) - points
    lengths = np.linalg.norm(edges[:, :2], axis=1)
    if not np.all(np.isfinite(points)) or float(np.min(lengths)) <= 0:
        return {'status': 'degenerate_slot'}
    edge = edges[int(np.argmax(lengths))]
    return {'status': 'measured_conditional_on_rim_plane',
            'center_xyz': np.mean(points, axis=0).tolist(),
            'rim_polygon_xyz': points.tolist(),
            'length_m': float(np.max(lengths)),
            'width_m': float(np.min(lengths)),
            'long_axis_deg': float(np.degrees(np.arctan2(edge[1], edge[0]))),
            'camera': camera, 'rim_z': float(rim_z)}


def toast_plane_points(camera, pixels, plane_point, plane_normal):
    """Current pixel rays intersect a measured bread-face or lever-front plane."""
    cal = get_observation()['camera_calibration'][camera]
    transform = np.asarray(cal['extrinsics_world'], dtype=float)
    intrinsic = np.asarray(cal['intrinsics'], dtype=float)
    point = np.asarray(plane_point, dtype=float)
    normal = np.asarray(plane_normal, dtype=float)
    if point.shape != (3,) or normal.shape != (3,):
        raise ValueError('plane needs three-dimensional point and normal')
    norm = float(np.linalg.norm(normal))
    if not np.all(np.isfinite(point)) or not np.isfinite(norm) or norm <= 0:
        raise ValueError('invalid plane')
    normal = normal / norm
    points = []
    for pixel in pixels:
        ray = transform[:3, :3] @ np.linalg.solve(
            intrinsic, np.asarray([pixel[0], pixel[1], 1.0], dtype=float))
        denominator = float(np.dot(normal, ray))
        if not np.isfinite(denominator) or abs(denominator) < 1e-6:
            raise ValueError('ray nearly parallel to plane')
        distance = float(np.dot(normal, point - transform[:3, 3])) / denominator
        if not np.isfinite(distance) or distance <= 0:
            raise ValueError('invalid or behind-camera intersection')
        points.append((transform[:3, 3] + distance * ray).tolist())
    return points


def toast_edge_angles(ordered_face_corners):
    """Angles of two physical adjacent face edges to world up, ignoring sign."""
    points = np.asarray(ordered_face_corners, dtype=float)
    if points.shape != (4, 3) or not np.all(np.isfinite(points)):
        raise ValueError('need four ordered world face corners')
    angles = []
    for edge in [points[1] - points[0], points[3] - points[0]]:
        length = float(np.linalg.norm(edge))
        if length <= 0:
            raise ValueError('degenerate face edge')
        angles.append(float(np.degrees(np.arccos(np.clip(abs(edge[2]) / length, 0, 1)))))
    return angles


def toast_home_error(current_ee_pose, reset_ee_pose):
    """Compare measured EE poses to the evaluator's per-axis and angular limits."""
    current = np.asarray(current_ee_pose, dtype=float)
    origin = np.asarray(reset_ee_pose, dtype=float)
    if current.shape != (7,) or origin.shape != (7,):
        raise ValueError('need XYZ plus quaternion for each EE pose')
    if not np.all(np.isfinite(current)) or not np.all(np.isfinite(origin)):
        raise ValueError('nonfinite pose')
    current_norm = float(np.linalg.norm(current[3:]))
    origin_norm = float(np.linalg.norm(origin[3:]))
    if current_norm <= 0 or origin_norm <= 0:
        raise ValueError('invalid quaternion')
    axis_error = np.abs(current[:3] - origin[:3])
    dot = abs(float(np.dot(current[3:] / current_norm, origin[3:] / origin_norm)))
    angle = float(np.degrees(2 * np.arccos(np.clip(dot, 0, 1))))
    return {'axis_error_m': axis_error.tolist(), 'angle_error_deg': angle,
            'within_origin_limits': bool(np.all(axis_error <= 0.15) and angle <= 20)}


# ==== toast_lever

"""Parameterization of a successful tilted lever finish; no repeated presses."""


def toast_lever_prepare(arm, clear_xyz, above_z, endpoint_tip_xyz,
                        yaw, pitch, fingertip_offset_m, max_steps=20,
                        tolerance_m=0.005, label='toast_lever'):
    """Empty closed pads; measured tip endpoint, clear path and reachable attitude."""
    endpoint = np.asarray(endpoint_tip_xyz, dtype=float) - (
        fingertip_offset_m * gripper_rotation(yaw, pitch)[:, 0])
    above = [float(endpoint[0]), float(endpoint[1]), float(above_z)]
    clear = move_to(arm, clear_xyz, yaw=yaw, pitch=pitch, frame='grasp',
                    path='line', max_steps=max_steps, label=label + '_clear')
    checkpoint(label + '_clear_pose', 'pose', arm=arm, xyz=clear_xyz,
               frame='grasp', tolerance=tolerance_m)
    approach = move_to(arm, above, yaw=yaw, pitch=pitch, frame='grasp',
                       path='line', max_steps=max_steps, label=label + '_above')
    checkpoint(label + '_ready_pose', 'pose', arm=arm, xyz=above,
               frame='grasp', tolerance=tolerance_m)
    return {'status': 'needs_image_verification',
            'endpoint_grasp_xyz': endpoint.tolist(), 'clear': clear,
            'approach': approach}


def toast_lever_stroke(arm, endpoint_grasp_xyz, retreat_xyz, yaw, pitch,
                       stroke_steps=20, retreat_steps=20, label='toast_lever'):
    """One contact-stopped stroke and checked-route retreat, then inspect travel."""
    stroke = move_to(arm, endpoint_grasp_xyz, yaw=yaw, pitch=pitch,
                     frame='grasp', path='line', precision=True,
                     stop_on_contact=True, max_steps=stroke_steps,
                     label=label + '_push')
    retreat = move_to(arm, retreat_xyz, yaw=yaw, pitch=pitch, frame='grasp',
                      path='line', max_steps=retreat_steps,
                      label=label + '_retreat')
    return {'status': 'needs_image_verification', 'stroke': stroke,
            'retreat': retreat}


# ==== toast_transfer

"""Upright extraction and carry; image verification is required before each next stage."""


def toast_pick_upright(arm, hover_xyz, contact_xyz, lift_xyz, yaw, pitch,
                      source_xyz, support_z, stage_steps=(20, 20, 15),
                      tolerance_m=0.01, label='toast_pick'):
    """Start with a measured narrow opening; return without lifting after an empty close."""
    hover = move_to(arm, hover_xyz, yaw=yaw, pitch=pitch, frame='grasp',
                    max_steps=stage_steps[0], label=label + '_hover')
    checkpoint(label + '_hover_pose', 'pose', arm=arm, xyz=hover_xyz,
               frame='grasp', tolerance=tolerance_m)
    descent = move_to(arm, contact_xyz, frame='grasp', precision=True,
                      stop_on_contact=True, max_steps=stage_steps[1],
                      label=label + '_descend')
    checkpoint(label + '_contact_pose', 'pose', arm=arm, xyz=contact_xyz,
               frame='grasp', tolerance=tolerance_m)
    checkpoint(label + '_before_lift', 'mark')
    close = set_gripper(arm, 0)
    if close.get('holding') != 'yes':
        return {'status': 'close_failed', 'hover': hover,
                'descent': descent, 'close': close}
    lift = move_to(arm, lift_xyz, frame='grasp', max_steps=stage_steps[2],
                   label=label + '_lift')
    checkpoint(label + '_lift_pose', 'pose', arm=arm, xyz=lift_xyz,
               frame='grasp', tolerance=tolerance_m)
    checkpoint(label + '_retained', 'lift_retained', arm=arm,
               before=label + '_before_lift', source=source_xyz,
               support_z=support_z)
    return {'status': 'needs_image_verification', 'hover': hover,
            'descent': descent, 'close': close, 'lift': lift}


def toast_carry_upright(arm, via_xyz, above_slot_xyz, current_yaw, pitch,
                       bread_axis_deg, slot_axis_deg, max_steps=20,
                       tolerance_m=0.01, label='toast_carry'):
    """After visible retention, preserve pitch and align horizontal headings modulo 180."""
    target_yaw = release_yaw(current_yaw, bread_axis_deg, slot_axis_deg,
                             period=180)
    via = move_to(arm, via_xyz, yaw=target_yaw, pitch=pitch, frame='grasp',
                  max_steps=max_steps, label=label + '_via')
    checkpoint(label + '_via_pose', 'pose', arm=arm, xyz=via_xyz,
               frame='grasp', tolerance=tolerance_m)
    above = move_to(arm, above_slot_xyz, yaw=target_yaw, pitch=pitch,
                    frame='grasp', max_steps=max_steps, label=label + '_above')
    checkpoint(label + '_above_pose', 'pose', arm=arm, xyz=above_slot_xyz,
               frame='grasp', tolerance=tolerance_m)
    return {'status': 'needs_image_verification', 'yaw': target_yaw,
            'via': via, 'above': above}
