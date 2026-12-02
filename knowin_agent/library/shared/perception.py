"""Unique relocation, pose-dict retargeting and mask footprints. Include geometry and guards first.

Uses namespace locate / look_down. Results never hand back None for the caller to index.
"""
import math
import numpy as np


def size_ratio_ok(pose, reference_pose, size_ratio):
    """Measured length/width within [low, high] times the reference's (dimensions the reference lacks are skipped)."""
    low, high = float(size_ratio[0]), float(size_ratio[1])
    if not 0 < low <= high:
        raise ValueError('size_ratio must be 0 < low <= high')
    ratios = {}
    for key in ('length_m', 'width_m'):
        reference = reference_pose.get(key)
        if reference is None or float(reference) <= 0 or pose.get(key) is None:
            continue
        ratios[key] = round(float(pose[key]) / float(reference), 3)
    return all(low <= value <= high for value in ratios.values()), ratios


def locate_near(text, expected_xy, *, cameras=('head',), tolerance=0.02, max_objects=10,
                reference_pose=None, size_ratio=(0.6, 1.6)):
    """The single instance within tolerance (XY metres) of an independently expected position.

    0 matches: 'not_found'; more than 1: 'ambiguous'; with reference_pose, a size outside size_ratio:
    'size_mismatch'. Identity (which face, which colour) remains the caller's check.
    """
    expected = finite_vector(expected_xy, 2, 'expected_xy')
    if not math.isfinite(float(tolerance)) or tolerance <= 0:
        raise ValueError('positive finite tolerance required')
    seen = {}
    for camera in cameras:
        found = locate(text, camera=camera, max_objects=int(max_objects))
        objects = [o for o in found.get('objects') or [] if o.get('object_pose') is not None]
        seen[camera] = len(objects)
        matches = []
        for obj in objects:
            distance = float(np.linalg.norm(np.asarray(obj['object_pose']['center_xyz'][:2], dtype=float)
                                            - expected))
            if distance <= tolerance:
                matches.append((distance, obj))
        if len(matches) > 1:
            return {'status': 'ambiguous', 'object_pose': None, 'ref': None, 'camera': camera,
                    'distance_m': sorted(round(d, 4) for d, o in matches), 'seen': seen}
        if len(matches) == 1:
            distance, obj = matches[0]
            result = {'status': 'located', 'object_pose': obj['object_pose'], 'ref': obj.get('ref'),
                      'xyz': obj.get('xyz'), 'camera': camera, 'distance_m': round(distance, 4), 'seen': seen}
            if reference_pose is not None:
                fits, ratios = size_ratio_ok(obj['object_pose'], reference_pose, size_ratio)
                result['size_ratios'] = ratios
                if not fits:
                    result['status'] = 'size_mismatch'
            return result
    return {'status': 'not_found', 'object_pose': None, 'ref': None, 'camera': None, 'distance_m': None,
            'seen': seen}


def wrist_relocate(arm, text, expected_xyz, *, view_height=None, view_yaw=None, tolerance=0.04,
                   max_camera_tilt_deg=None, reference_pose=None, label='relocate'):
    """look_down above the expected point (stalls return), then locate_near with that wrist camera."""
    target = finite_vector(expected_xyz, 3, 'expected_xyz')
    options = {'yaw': view_yaw, 'label': unique_label(label + '_view')}
    if view_height is not None:
        options['height'] = float(view_height)
    view = look_down(arm, target.tolist(), **options)
    brief = {'status': view.get('status'), 'camera': view.get('camera'),
             'camera_tilt_deg': view.get('camera_tilt_deg'), 'move': stage_brief(view.get('move'))}
    if view.get('status') != 'tracking_reached':
        return {'status': 'view_failed', 'object_pose': None, 'view': brief}
    if max_camera_tilt_deg is not None and float(view.get('camera_tilt_deg') or 0.0) > float(max_camera_tilt_deg):
        return {'status': 'view_tilted', 'object_pose': None, 'view': brief}
    result = locate_near(text, target[:2], cameras=(view['camera'],), tolerance=tolerance,
                         reference_pose=reference_pose)
    result['view'] = brief
    return result


def retarget_pose(pose, *, center_xy=None, grasp_yaw=None, top_z=None, support_z=None):
    """Copy of an object_pose aimed at another grasp location, ready for native pick.

    top_z alone keeps the bottom (top_z - height_m) fixed; support_z sets the bottom; either recomputes
    height_m and the centre z.
    """
    result = dict(pose)
    center = [float(v) for v in finite_vector(pose['center_xyz'], 3, 'center_xyz')]
    if center_xy is not None:
        center[:2] = [float(v) for v in finite_vector(center_xy, 2, 'center_xy')]
    if grasp_yaw is not None:
        result['grasp_yaw'] = wrap_degrees(grasp_yaw)
    if top_z is not None or support_z is not None:
        top = float(pose['top_z']) if top_z is None else float(top_z)
        bottom = (float(pose['top_z']) - float(pose['height_m'])) if support_z is None else float(support_z)
        if not math.isfinite(top) or not math.isfinite(bottom) or top <= bottom:
            raise ValueError('top must be measured above the support')
        result['top_z'] = top
        result['height_m'] = top - bottom
        center[2] = (top + bottom) / 2.0
    result['center_xyz'] = center
    return result


def axis_grasp_pose(pose, end_a_xyz, end_b_xyz, *, fraction=0.5, min_axis_m=0.015):
    """Grasp across a measured axis at `fraction` from end a to end b (pose dict for native pick).

    grasp_yaw = axis + 90 plus the yaw/heading offset implied by the source pose's own grasp_yaw and
    closing_heading_deg when both are present (zero on robots where the two conventions coincide).
    """
    a = finite_vector(end_a_xyz, 3, 'end_a_xyz')
    b = finite_vector(end_b_xyz, 3, 'end_b_xyz')
    if not 0.0 <= float(fraction) <= 1.0:
        raise ValueError('fraction must be in [0, 1]')
    delta = b - a
    length = float(np.linalg.norm(delta[:2]))
    if length < float(min_axis_m):
        return {'status': 'axis_ambiguous', 'pose': None, 'axis_length_m': round(length, 4)}
    axis = math.degrees(math.atan2(float(delta[1]), float(delta[0])))
    offset = 0.0
    if pose.get('grasp_yaw') is not None and pose.get('closing_heading_deg') is not None:
        difference = float(pose['grasp_yaw']) - float(pose['closing_heading_deg'])
        offset = (difference + 90.0) % 180.0 - 90.0
    point = a + float(fraction) * delta
    result = retarget_pose(pose, center_xy=point[:2], grasp_yaw=axis + 90.0 + offset)
    return {'status': 'geometry_ready', 'pose': result, 'axis_deg': round(axis, 3),
            'grasp_yaw': result['grasp_yaw'], 'axis_length_m': round(length, 4),
            'point_xyz': point.tolist()}


def mask_plane_footprint(observation, camera, mask, plane_z, *, roi=None, min_pixels=50, quantile=0.002,
                         angle_step_deg=0.25, expected_size_m=None, size_tolerance_m=0.005):
    """Minimum-area rectangle of a caller-computed boolean mask projected onto world z = plane_z.

    The mask (image rows x columns) is the caller's colour/region decision; roi = [u0, v0, u1, v1].
    directed_axis_deg points along the long axis away from the side holding more of the mask.
    """
    selected = np.asarray(mask, dtype=bool)
    if selected.ndim != 2:
        return {'status': 'invalid_mask'}
    if not math.isfinite(float(plane_z)) or not 0 <= float(quantile) < 0.5 or not 0 < float(angle_step_deg) <= 45:
        raise ValueError('finite plane_z, quantile in [0, 0.5) and angle step in (0, 45] required')
    if roi is not None:
        u0, v0, u1, v1 = [int(v) for v in finite_vector(roi, 4, 'roi')]
        if not (0 <= u0 < u1 <= selected.shape[1] and 0 <= v0 < v1 <= selected.shape[0]):
            return {'status': 'invalid_roi'}
        window = np.zeros(selected.shape, dtype=bool)
        window[v0:v1, u0:u1] = True
        selected = selected & window
    v, u = np.nonzero(selected)
    if len(u) < int(min_pixels):
        return {'status': 'insufficient_pixels', 'pixels': int(len(u))}
    intrinsics, transform = camera_matrices(observation, camera)
    rays = transform[:3, :3] @ np.linalg.solve(intrinsics, np.stack([u, v, np.ones(len(u))]).astype(float))
    if np.any(np.abs(rays[2]) < 1e-9):
        return {'status': 'invalid_projection'}
    scale = (float(plane_z) - transform[2, 3]) / rays[2]
    if not np.all(np.isfinite(scale)) or np.any(scale <= 0):
        return {'status': 'invalid_projection'}
    points = (transform[:3, 3, None] + rays * scale)[:2].T
    best = None
    for angle in np.arange(0.0, 180.0, float(angle_step_deg)):
        radians = math.radians(float(angle))
        axes = np.array([[math.cos(radians), -math.sin(radians)], [math.sin(radians), math.cos(radians)]])
        local = points @ axes
        low, high = np.quantile(local, [float(quantile), 1.0 - float(quantile)], axis=0)
        size = high - low
        area = float(size[0] * size[1])
        if best is None or area < best[0]:
            best = (area, axes, low, high, local)
    area, axes, low, high, local = best
    size = high - low
    middle = (low + high) / 2.0
    k = int(np.argmax(size))
    direction = axes[:, k]
    if float((np.mean(local, axis=0) - middle)[k]) > 0:
        direction = -direction
    directed = math.degrees(math.atan2(float(direction[1]), float(direction[0])))
    result = {'status': 'measured', 'center_xy': (axes @ middle).tolist(),
              'long_axis_deg': round(directed % 180.0, 3), 'directed_axis_deg': round(directed, 3),
              'length_m': float(np.max(size)), 'width_m': float(np.min(size)), 'pixels': int(len(u)),
              'plane_z': float(plane_z), 'camera': camera}
    if expected_size_m is not None:
        expected = np.sort(finite_vector(expected_size_m, 2, 'expected_size_m'))
        measured = np.array([result['width_m'], result['length_m']])
        result['size_error_m'] = [round(float(e), 4) for e in measured - expected]
        if np.any(np.abs(measured - expected) > float(size_tolerance_m)):
            result['status'] = 'footprint_mismatch'
    return result
