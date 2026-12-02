"""Task skill code for insert_key: preloaded after the shared library into every program; see SKILL.md §4."""

import math
import numpy as np


# ==== key_attachment

"""Geometry from freshly measured key landmarks; no motion or success certification."""


def key_matrix_quaternion(rotation):
    """Proper tool rotation to normalized wxyz; extracted from a retained stage run."""
    r = np.asarray(rotation, dtype=float)
    if (r.shape != (3, 3) or not np.all(np.isfinite(r))
            or np.linalg.norm(r.T @ r - np.eye(3)) > 0.01
            or abs(float(np.linalg.det(r)) - 1.0) > 0.01):
        raise ValueError('expected a proper 3x3 rotation')
    k = np.array([
        [r[0, 0]-r[1, 1]-r[2, 2], r[0, 1]+r[1, 0], r[0, 2]+r[2, 0], r[2, 1]-r[1, 2]],
        [r[0, 1]+r[1, 0], r[1, 1]-r[0, 0]-r[2, 2], r[1, 2]+r[2, 1], r[0, 2]-r[2, 0]],
        [r[0, 2]+r[2, 0], r[1, 2]+r[2, 1], r[2, 2]-r[0, 0]-r[1, 1], r[1, 0]-r[0, 1]],
        [r[2, 1]-r[1, 2], r[0, 2]-r[2, 0], r[1, 0]-r[0, 1], np.trace(r)]
    ]) / 3
    v = np.linalg.eigh(k)[1][:, -1]
    return np.array([v[3], v[0], v[1], v[2]])


def key_frame_from_landmarks(bow_xyz, shaft_tip_xyz, tooth_tip_xyz,
                             min_axis_m=0.025, min_tooth_offset_m=0.003):
    """Candidate key Z is tip->bow; candidate +X is projected tooth side."""
    bow = np.asarray(bow_xyz, dtype=float)
    tip = np.asarray(shaft_tip_xyz, dtype=float)
    tooth = np.asarray(tooth_tip_xyz, dtype=float)
    if any(v.shape != (3,) or not np.all(np.isfinite(v)) for v in (bow, tip, tooth)):
        return {'status': 'invalid_landmarks'}
    z = bow - tip
    length = float(np.linalg.norm(z))
    if length < min_axis_m:
        return {'status': 'axis_too_short', 'axis_length_m': length}
    z = z / length
    x = tooth - tip
    x = x - z * float(x @ z)
    offset = float(np.linalg.norm(x))
    if offset < min_tooth_offset_m:
        return {'status': 'tooth_side_uncertain', 'tooth_offset_m': offset}
    x = x / offset
    y = np.cross(z, x)
    return {'status': 'candidate_frame', 'rotation': np.column_stack([x, y, z]).tolist(),
            'bow_xyz': bow.tolist(), 'axis_length_m': length,
            'tooth_offset_m': offset,
            'warning': 'Semantic frame mapping and model origin require independent verification.'}


def key_anchor_tool_target(grasp_xyz, tool_rotation, anchor_xyz,
                           key_rotation, target_anchor_xyz, target_key_rotation):
    """Rigid target from a current verified attachment; matrices use world columns."""
    points = [np.asarray(v, dtype=float) for v in
              (grasp_xyz, anchor_xyz, target_anchor_xyz)]
    rotations = [np.asarray(v, dtype=float) for v in
                 (tool_rotation, key_rotation, target_key_rotation)]
    if any(v.shape != (3,) or not np.all(np.isfinite(v)) for v in points):
        return {'status': 'invalid_points'}
    for r in rotations:
        if (r.shape != (3, 3) or not np.all(np.isfinite(r))
                or np.linalg.norm(r.T @ r - np.eye(3)) > 0.01
                or abs(float(np.linalg.det(r)) - 1.0) > 0.01):
            return {'status': 'invalid_rotation'}
    grasp, anchor, target = points
    tool_r, key_r, target_r = rotations
    delta = target_r @ key_r.T
    return {'status': 'candidate_target',
            'grasp_xyz': (target + delta @ (grasp - anchor)).tolist(),
            'tool_rotation': (delta @ tool_r).tolist()}


def key_frame_from_face_and_axis(bow_xyz, shaft_tip_xyz, positive_face_normal,
                                 min_axis_m=0.025):
    """Candidate frame when a broad-face grasp establishes signed key +Y.

    The normal sign must be checked against the visible tooth side. A closing
    axis alone is unsigned and cannot establish the semantic key frame.
    """
    bow, tip, normal = [np.asarray(v, dtype=float) for v in
                        (bow_xyz, shaft_tip_xyz, positive_face_normal)]
    if any(v.shape != (3,) or not np.all(np.isfinite(v)) for v in (bow, tip, normal)):
        return {'status': 'invalid_landmarks'}
    z = bow - tip
    length = float(np.linalg.norm(z))
    if length < min_axis_m:
        return {'status': 'axis_too_short', 'axis_length_m': length}
    normal_length = float(np.linalg.norm(normal))
    if normal_length < 0.000001:
        return {'status': 'invalid_normal'}
    z = z / length
    normal = normal / normal_length
    y = normal - z * float(normal @ z)
    projected_length = float(np.linalg.norm(y))
    if projected_length < 0.5:
        return {'status': 'normal_axis_inconsistent'}
    y = y / projected_length
    x = np.cross(y, z)
    return {'status': 'candidate_frame',
            'rotation': np.column_stack([x, y, z]).tolist(),
            'bow_xyz': bow.tolist(), 'axis_length_m': length,
            'warning': 'Signed face normal, tooth side, model origin and rigid attachment require verification.'}


# ==== key_landmarks

"""Current-image landmark geometry; no motion or object-pose certification."""


def camera_landmark_ray(observation, camera, pixel):
    """Use native-resolution (u, v) and calibration from the same observation."""
    pixel = np.asarray(pixel, dtype=float)
    if pixel.shape != (2,) or not np.all(np.isfinite(pixel)):
        raise ValueError('pixel must be a finite native-resolution pair')
    calibration = observation['camera_calibration'][camera]
    intrinsics = np.asarray(calibration['intrinsics'], dtype=float)
    extrinsics = np.asarray(calibration['extrinsics_world'], dtype=float)
    if intrinsics.shape != (3, 3) or extrinsics.shape != (4, 4):
        raise ValueError('expected 3x3 intrinsics and 4x4 camera-to-world transform')
    if not np.all(np.isfinite(intrinsics)) or not np.all(np.isfinite(extrinsics)):
        raise ValueError('nonfinite calibration')
    ray = extrinsics[:3, :3] @ np.linalg.solve(
        intrinsics, np.asarray([pixel[0], pixel[1], 1.0]))
    length = float(np.linalg.norm(ray))
    if not np.isfinite(length) or length <= 0:
        raise ValueError('invalid ray')
    return extrinsics[:3, 3].copy(), ray / length


def triangulate_key_landmark(observation, camera_a, pixel_a, camera_b, pixel_b,
                             max_ray_gap_m=0.003, min_ray_angle_deg=10.0):
    """Return a candidate point only when the two forward rays pass quality gates."""
    if not (np.isfinite(max_ray_gap_m) and max_ray_gap_m > 0
            and np.isfinite(min_ray_angle_deg) and 0 < min_ray_angle_deg < 90):
        raise ValueError('invalid quality gates')
    a, u = camera_landmark_ray(observation, camera_a, pixel_a)
    b, v = camera_landmark_ray(observation, camera_b, pixel_b)
    angle = float(np.degrees(np.arccos(np.clip(abs(float(u @ v)), 0, 1))))
    if angle < min_ray_angle_deg:
        return {'status': 'uncertain', 'reason': 'rays nearly parallel',
                'ray_angle_deg': angle}
    distances = np.linalg.lstsq(np.column_stack([u, -v]), b - a, rcond=None)[0]
    pa, pb = a + distances[0] * u, b + distances[1] * v
    gap = float(np.linalg.norm(pa - pb))
    reasons = []
    if not np.all(np.isfinite(distances)) or float(np.min(distances)) <= 0:
        reasons.append('landmark behind camera or invalid depth')
    if not np.isfinite(gap) or gap > max_ray_gap_m:
        reasons.append('rays disagree')
    result = {'status': 'uncertain' if reasons else 'measured',
              'ray_angle_deg': angle, 'ray_gap_m': gap,
              'depths_m': distances.tolist(), 'reasons': reasons}
    if not reasons:
        result['xyz'] = ((pa + pb) * 0.5).tolist()
    return result


# ==== staged_key_reorientation

"""Plan measured quaternion stages; execute one stage between visual checks."""


def key_reorientation_waypoints(start_xyz, start_quaternion, target_xyz,
                                target_quaternion, stages=4):
    """Shortest quaternion interpolation; caller must derive the key-aware target."""
    if not isinstance(stages, int) or stages < 1:
        raise ValueError('stages must be a positive integer')
    start = np.asarray(start_xyz, dtype=float)
    target = np.asarray(target_xyz, dtype=float)
    q0 = np.asarray(start_quaternion, dtype=float)
    q1 = np.asarray(target_quaternion, dtype=float)
    if start.shape != (3,) or target.shape != (3,) or q0.shape != (4,) or q1.shape != (4,):
        raise ValueError('expected XYZ and wxyz quaternions')
    if not all(np.all(np.isfinite(v)) for v in (start, target, q0, q1)):
        raise ValueError('nonfinite pose')
    if min(float(np.linalg.norm(q0)), float(np.linalg.norm(q1))) <= 0:
        raise ValueError('zero quaternion')
    q0, q1 = q0 / np.linalg.norm(q0), q1 / np.linalg.norm(q1)
    if float(q0 @ q1) < 0:
        q1 = -q1
    angle = math.acos(float(np.clip(q0 @ q1, -1, 1)))
    waypoints = []
    for index in range(stages):
        fraction = (index + 1) / stages
        q = ((1 - fraction) * q0 + fraction * q1 if angle < 0.0001 else
             (math.sin((1 - fraction) * angle) * q0
              + math.sin(fraction * angle) * q1) / math.sin(angle))
        q = q / np.linalg.norm(q)
        waypoints.append({'xyz': ((1 - fraction) * start + fraction * target).tolist(),
                          'quaternion': q.tolist()})
    return waypoints


def key_reorientation_stage(arm, waypoint, remaining_steps, reserve_steps,
                            capture_verified, min_opening=0.01, max_steps=12,
                            rotation_step=0.07, translation_step=0.015,
                            label='key_reorient'):
    """Execute just one preplanned stage; a fresh visual check is required next."""
    if arm not in ('left', 'right') or min_opening <= 0:
        raise ValueError('invalid arm or opening guard')
    if remaining_steps < 0 or reserve_steps < 0 or max_steps < 1:
        raise ValueError('invalid budget')
    if rotation_step <= 0 or translation_step <= 0:
        raise ValueError('invalid interpolation steps')
    allowance = min(int(max_steps), int(remaining_steps) - int(reserve_steps))
    if allowance < 1 or not capture_verified:
        return {'status': 'budget_or_capture_not_confirmed', 'moved': False}
    target = key_reorientation_waypoints(waypoint['xyz'], waypoint['quaternion'],
                                         waypoint['xyz'], waypoint['quaternion'], 1)[0]
    opening = float(get_observation()['state'][arm + '_ee_joint_state'][0])
    if not np.isfinite(opening) or opening < min_opening:
        return {'status': 'retention_not_confirmed', 'moved': False}
    reach = check_reach(target['xyz'], quaternion=target['quaternion'], arms=(arm,))
    if reach[arm]['reachable'] is not True:
        return {'status': 'reach_not_confirmed', 'moved': False, 'reach': reach}
    result = move_to(arm, target['xyz'], quaternion=target['quaternion'],
                     frame='grasp', grip=0.0, rotation_step=rotation_step,
                     translation_step=translation_step, max_steps=allowance,
                     on_stall='return', label=label)
    opening = float(get_observation()['state'][arm + '_ee_joint_state'][0])
    status = result['status']
    if status == 'tracking_reached':
        status = ('visual_check_required' if np.isfinite(opening) and opening >= min_opening
                  else 'retention_not_confirmed')
    return {'status': status, 'moved': result.get('calls', 0) > 0,
            'motion': result, 'opening': opening}
