"""Task skill code for pour_balls_into_vase: preloaded after the shared library into every program; see SKILL.md §4."""

import math
import numpy as np


# ==== known_circle_rim

def known_circle_rim(observation, camera, pixels, radius_m, trial_height_m):
    """Fit a horizontal circular rim using shared rgb_plane_point; no actions."""
    samples = np.asarray(pixels, dtype=float)
    if (samples.shape != (3, 2) or not np.all(np.isfinite(samples))
            or not np.isfinite(radius_m) or radius_m <= 0
            or not np.isfinite(trial_height_m)):
        return {'status': 'invalid_input', 'reason': 'need three native rim pixels, positive measured radius and finite trial height'}
    pts = np.array([rgb_plane_point(observation, camera, pixel, trial_height_m)
                    for pixel in samples])
    mat = 2 * (pts[1:, :2] - pts[0, :2])
    if abs(float(np.linalg.det(mat))) < 1e-10:
        return {'status': 'degenerate', 'reason': 'rim points are nearly collinear'}
    rhs = np.sum(pts[1:, :2] ** 2, axis=1) - np.sum(pts[0, :2] ** 2)
    center_xy = np.linalg.solve(mat, rhs)
    trial_radius = float(np.linalg.norm(center_xy - pts[0, :2]))
    if trial_radius <= 0:
        return {'status': 'degenerate', 'reason': 'zero projected radius'}
    camera_origin = np.asarray(observation['camera_calibration'][camera]['extrinsics_world'])[:3, 3]
    scale = float(radius_m) / trial_radius
    trial_center = np.array([center_xy[0], center_xy[1], float(trial_height_m)])
    center = camera_origin + scale * (trial_center - camera_origin)
    return {'status': 'estimated', 'center_xyz': center.tolist(), 'radius_m': float(radius_m),
            'assumption': 'upright horizontal circular rim', 'camera': camera,
            'pixels_native': samples.tolist(),
            'source': 'current image plus independently measured matching rim radius'}


# ==== pour_finish

def clear_restore(arm, upright_quaternion, clearance_m, withdraw_xy=None,
                  rotation_step=0.10):
    """Empty, retained cup only: lift at current tilt, restore, optionally withdraw."""
    q = np.asarray(upright_quaternion, dtype=float)
    xy = None if withdraw_xy is None else np.asarray(withdraw_xy, dtype=float)
    if (arm not in ('left', 'right') or q.shape != (4,)
            or not np.all(np.isfinite(q)) or np.linalg.norm(q) == 0
            or not np.isfinite(clearance_m) or clearance_m <= 0
            or not np.isfinite(rotation_step) or rotation_step <= 0
            or (xy is not None and (xy.shape != (2,) or not np.all(np.isfinite(xy))))):
        raise ValueError('valid arm, quaternion, positive clearance/rate and optional XY required')
    pose = np.asarray(get_observation()['state'][arm + '_ee_pose'], dtype=float)
    target = pose[:3] + [0., 0., clearance_m]
    checkpoint('clear_reachable', check_reach(target.tolist(), quaternion=pose[3:].tolist(),
               frame='ee', arms=[arm])[arm]['reachable'] is True)
    cleared = move_to(arm, target.tolist(), quaternion=pose[3:].tolist(), frame='ee',
                      path='line', label='clear_pour')
    checkpoint('clear_reached', cleared['status'] == 'tracking_reached')
    grasp = np.asarray(grasp_point(arm)[0], dtype=float)
    checkpoint('upright_reachable', check_reach(grasp.tolist(), quaternion=q.tolist(),
               frame='grasp', arms=[arm])[arm]['reachable'] is True)
    restored = move_to(arm, grasp.tolist(), quaternion=q.tolist(), frame='grasp',
                       path='line', rotation_step=rotation_step, label='restore_upright')
    checkpoint('upright_reached', restored['status'] == 'tracking_reached')
    result = {'clear': cleared, 'restore': restored}
    if xy is not None:
        target = [float(xy[0]), float(xy[1]), float(grasp[2])]
        checkpoint('withdraw_reachable', check_reach(target, quaternion=q.tolist(),
                   frame='grasp', arms=[arm])[arm]['reachable'] is True)
        withdrawn = move_to(arm, target, quaternion=q.tolist(), frame='grasp',
                            path='line', label='empty_cup_withdraw')
        checkpoint('withdraw_reached', withdrawn['status'] == 'tracking_reached')
        result['withdraw'] = withdrawn
    return result


def cup_release_target(source_xy, support_z, cup_height, rim_center, grasp_xyz, base_gap):
    """Pure upright placement geometry; use a fresh rim fit after restoration."""
    xy = np.asarray(source_xy, dtype=float)
    rim = np.asarray(rim_center, dtype=float)
    grasp = np.asarray(grasp_xyz, dtype=float)
    if (xy.shape != (2,) or rim.shape != (3,) or grasp.shape != (3,)
            or not all(np.all(np.isfinite(v)) for v in (xy, rim, grasp, support_z, cup_height, base_gap))
            or cup_height <= 0 or base_gap < 0):
        raise ValueError('finite geometry, positive supported cup height and nonnegative base gap required')
    desired_rim = np.array([xy[0], xy[1], support_z + cup_height + base_gap])
    return (desired_rim + grasp - rim).tolist()


# ==== pour_motion_options

def fixed_pitch_motion(base_motion, pitch_deg, free_tolerance_m=0.005):
    """Temporarily wrap pick/place moves; caller restores the original binding."""
    if not math.isfinite(pitch_deg) or not 0 <= pitch_deg <= 90:
        raise ValueError('selected pitch must be within 0..90 degrees')
    if not math.isfinite(free_tolerance_m) or not 0.003 <= free_tolerance_m <= 0.01:
        raise ValueError('free-space tolerance must be 3..10 mm')

    def wrapped_motion(*args, **kwargs):
        if len(args) < 3 and kwargs.get('frame') == 'grasp' and 'quaternion' not in kwargs:
            kwargs['pitch'] = pitch_deg
        if not kwargs.get('precision', False):
            kwargs.setdefault('position_tolerance', free_tolerance_m)
            kwargs.setdefault('path', 'joint')
        return base_motion(*args, **kwargs)

    return wrapped_motion


def slow_pour_motion(base_motion, rotation_step=0.04, translation_step=0.008):
    """Rate options used by the successful full pour; not collision protection."""
    if (not math.isfinite(rotation_step) or rotation_step <= 0
            or not math.isfinite(translation_step) or translation_step <= 0):
        raise ValueError('positive finite motion increments required')

    def wrapped_motion(*args, **kwargs):
        kwargs['rotation_step'] = rotation_step
        kwargs['translation_step'] = translation_step
        return base_motion(*args, **kwargs)

    return wrapped_motion


# ==== pour_preflight

def pour_preflight(arm, center, destination, radius, height, envelope,
                   neck_radius, neck_depth, angle, axis, gap, increment=10.0):
    """Native-grasp outbound IK check; not collision or restore validation."""
    scalars = np.asarray([radius, height, envelope, neck_radius, neck_depth,
                          angle, gap, increment], dtype=float)
    rim = np.asarray(center, dtype=float)
    destination = np.asarray(destination, dtype=float)
    if (arm not in ['left', 'right'] or axis not in ['x', 'y']
            or rim.shape != (3,) or destination.shape != (3,)
            or not np.all(np.isfinite(scalars))
            or not np.all(np.isfinite(rim)) or not np.all(np.isfinite(destination))
            or min(radius, height, neck_radius, gap) <= 0):
        return {'status': 'invalid_geometry', 'rows': []}
    if (envelope < neck_radius or neck_depth < 0 or not 0 < abs(angle) <= 160
            or increment != 10.0):
        return {'status': 'invalid_bounds', 'rows': []}
    pose = np.asarray(get_observation()['state'][arm + '_ee_pose'], dtype=float)
    orientation = rotation_matrix(pose[3:])
    grasp = np.asarray(grasp_point(arm)[0], dtype=float)
    axis_vector = np.array([1., 0., 0.]) if axis == 'x' else np.array([0., 1., 0.])
    if abs(float(axis_vector @ (orientation @ np.asarray(CLOSING_AXIS)))) > math.sin(math.radians(15)):
        return {'status': 'axis_not_perpendicular', 'rows': []}
    edge = rim + math.copysign(radius, angle) * np.cross(axis_vector, [0., 0., 1.])
    margin = (2 * radius + height) * (1 - math.cos(math.radians(10)))
    final = destination + [0., 0., gap]
    aligned = final + [0., 0., height + margin]
    transit_z = max(float(edge[2]), float(aligned[2]))
    elevated = edge.copy()
    elevated[2] = transit_z
    overhead = aligned.copy()
    overhead[2] = transit_z
    targets = [('lift', elevated + grasp - edge, orientation),
               ('transit', overhead + grasp - edge, orientation),
               ('align', aligned + grasp - edge, orientation)]
    count = int(math.ceil(abs(angle) / increment))
    skew = np.array([[0., -axis_vector[2], axis_vector[1]],
                     [axis_vector[2], 0., -axis_vector[0]],
                     [-axis_vector[1], axis_vector[0], 0.]])
    for index in range(1, count + 1):
        degrees = angle * index / count
        a = math.radians(degrees)
        turn = np.eye(3) + math.sin(a) * skew + (1 - math.cos(a)) * (skew @ skew)
        previous = math.radians(abs(angle) * (index - 1) / count)
        depth = 0.0
        if previous < math.pi / 2:
            denominator = max(math.sin(previous), 1e-12)
            inner = min(height, (neck_radius + margin) / denominator) * math.cos(previous)
            outer = min(height, (envelope + margin) / denominator) * math.cos(previous)
            depth = max(0.0, inner, outer - neck_depth)
        xyz = final + [0., 0., margin + depth] + turn @ (grasp - edge)
        targets.append(('pivot_' + str(round(degrees, 2)), xyz, turn @ orientation))
    rows = []
    for name, xyz, rotation in targets:
        q = rotation_quaternion(rotation)
        reach = check_reach(xyz.tolist(), q, frame='grasp', arms=[arm])[arm]
        rows.append({'stage': name, 'xyz': xyz.tolist(), 'quaternion': q, 'reach': reach})
    return {'status': 'reachable' if all(row['reach']['reachable'] is True for row in rows) else 'not_confirmed',
            'rows': rows, 'margin_m': margin,
            'limits': 'outbound native-grasp IK only; no collision, attachment, containment, reverse path or home guarantee'}
