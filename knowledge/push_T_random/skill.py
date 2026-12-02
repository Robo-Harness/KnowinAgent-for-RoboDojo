"""Task skill code for push_T_random: preloaded after the shared library into every program; see SKILL.md §4."""

import numpy as np


# ==== planar_push

"""One observed side-push cycle. Inclusion performs no robot actions."""


def planar_side_push(arm, start_xyz, end_xyz, yaw, retreat_xyz,
                     reserve_native, hover_m=.05, step_m=.005,
                     label='side_push'):
    """Caller supplies measured contact geometry and a remaining-action reserve.

    Fingers must already be closed on nothing. All XYZ are world grasp-frame
    coordinates. This stops after horizontal separation, without lifting.
    A completed stroke is NOT evidence that the object moved or is aligned.
    """
    start = np.asarray(start_xyz, dtype=float)
    end = np.asarray(end_xyz, dtype=float)
    retreat = np.asarray(retreat_xyz, dtype=float)
    if (arm not in ('left', 'right') or
            any(p.shape != (3,) or not np.all(np.isfinite(p))
                for p in (start, end, retreat)) or
            not np.all(np.isfinite([yaw, hover_m, step_m, reserve_native])) or
            hover_m <= 0 or step_m <= 0 or reserve_native < 0):
        return {'status': 'invalid_parameters'}
    if abs(start[2]-end[2]) > .0001 or abs(retreat[2]-end[2]) > .0001:
        return {'status': 'nonplanar_refused'}
    if np.linalg.norm(end[:2]-start[:2]) < .001:
        return {'status': 'invalid_stroke'}
    hover = start + np.array([0, 0, hover_m])
    checks = [check_reach(p.tolist(), yaw=yaw, pitch=90,
                          frame='grasp', arms=(arm,))[arm]
              for p in (hover, start, end, retreat)]
    if any(c['reachable'] is not True for c in checks):
        return {'status': 'reach_refused', 'checks': checks}
    stages = []
    stages.append(move_to(arm, hover.tolist(), yaw=yaw, pitch=90,
                          frame='grasp', reserve_native=reserve_native,
                          on_stall='return', label=label+'_hover'))
    if stages[-1]['status'] != 'tracking_reached':
        return {'status': 'hover_failed', 'stages': stages}
    stages.append(move_to(arm, start.tolist(), yaw=yaw, pitch=90,
                          frame='grasp', precision=True, stop_on_contact=True,
                          reserve_native=reserve_native, on_stall='return',
                          label=label+'_lower'))
    if stages[-1]['status'] != 'tracking_reached':
        return {'status': 'lower_failed', 'stages': stages}
    checkpoint('side_push_start', 'pose', arm=arm, xyz=start.tolist(),
               frame='grasp', tolerance=.003)
    stages.append(move_to(arm, end.tolist(), yaw=yaw, pitch=90,
                          frame='grasp', path='line', translation_step=step_m,
                          position_tolerance=.0015, reserve_native=reserve_native,
                          on_stall='return', label=label+'_stroke'))
    if stages[-1]['status'] != 'tracking_reached':
        return {'status': 'stroke_failed', 'stages': stages}
    stages.append(move_to(arm, retreat.tolist(), yaw=yaw, pitch=90,
                          frame='grasp', path='line', reserve_native=reserve_native,
                          on_stall='return', label=label+'_separate'))
    return {'status': ('stroke_complete' if stages[-1]['status'] == 'tracking_reached'
                       else 'retreat_failed'),
            'stages': stages, 'verification': 'Remeasure the object before continuing.'}


# ==== t_outline

"""Calibrated T silhouette measurement. Inclusion performs no robot actions."""


def measure_t_outline(camera, plane_z, roi, color, observation=None,
                      expected_size_m=None, size_tolerance_m=.005):
    """Fit a full isolated T; return bounding-box center, NOT model origin.

    ROI is [u_min, v_min, u_max, v_max] in native image pixels. Select the
    observed material explicitly; red/gray thresholds are practice defaults.
    The longest outline axis must be the stem axis for this estimator.
    """
    obs = get_observation() if observation is None else observation
    img = np.asarray(obs['vision'][camera]['color'], dtype=float)
    bounds = np.asarray(roi, dtype=float)
    if (img.ndim != 3 or img.shape[2] != 3 or bounds.shape != (4,) or
            not np.all(np.isfinite(bounds)) or not np.isfinite(plane_z) or
            not np.isfinite(size_tolerance_m) or size_tolerance_m <= 0):
        return {'status': 'invalid_parameters'}
    u0, v0, u1, v1 = [int(v) for v in bounds]
    if not (0 <= u0 < u1 <= img.shape[1] and 0 <= v0 < v1 <= img.shape[0]):
        return {'status': 'invalid_roi'}
    if expected_size_m is not None:
        expected = np.asarray(expected_size_m, dtype=float)
        if (expected.shape != (2,) or not np.all(np.isfinite(expected)) or
                np.any(expected <= 0)):
            return {'status': 'invalid_expected_size'}
        expected = np.sort(expected)
    crop = img[v0:v1, u0:u1]
    r, g, b = crop[:, :, 0], crop[:, :, 1], crop[:, :, 2]
    if color == 'red':
        mask = (r > 1.4*g) & (r > 150) & (b > g+5)
    elif color == 'gray':
        mask = ((np.max(crop, axis=2)-np.min(crop, axis=2) < 16) &
                (g > 65) & (g < 180))
    else:
        return {'status': 'unsupported_color'}
    v, u = np.nonzero(mask)
    if len(u) < 50:
        return {'status': 'insufficient_pixels', 'pixels': len(u)}
    pixels = np.stack([u+u0, v+v0, np.ones(len(u))], axis=0)
    cal = obs['camera_calibration'][camera]
    trans = np.asarray(cal['extrinsics_world'], dtype=float)
    rays = trans[:3, :3] @ np.linalg.solve(
        np.asarray(cal['intrinsics'], dtype=float), pixels)
    if np.any(np.abs(rays[2]) < 1e-6):
        return {'status': 'invalid_projection'}
    scale = (plane_z-trans[2, 3])/rays[2]
    if not np.all(np.isfinite(scale)) or np.any(scale <= 0):
        return {'status': 'invalid_projection'}
    points = (trans[:3, 3, None]+rays*scale)[:2].T
    best = None
    for angle in np.arange(0, 180, .25):
        a = np.deg2rad(angle)
        axes = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
        uv = points @ axes
        lo, hi = np.quantile(uv, [.002, .998], axis=0)
        size = hi-lo
        area = float(size[0]*size[1])
        if best is None or area < best['area']:
            mid = (lo+hi)/2
            k = int(np.argmax(size))
            direction = axes[:, k]
            if float((np.mean(uv, axis=0)-mid)[k]) > 0:
                direction = -direction
            best = {'status': 'measured', 'area': area,
                    'center_xy': (axes@mid).tolist(),
                    'stem_heading_deg': float(np.rad2deg(
                        np.arctan2(direction[1], direction[0]))),
                    'length_m': float(np.max(size)), 'width_m': float(np.min(size)),
                    'pixels': len(u), 'plane_z': plane_z, 'camera': camera}
    if expected_size_m is not None:
        measured = np.array([best['width_m'], best['length_m']])
        if np.any(np.abs(expected-measured) > size_tolerance_m):
            best['status'] = 'footprint_mismatch'
            best['warning'] = 'Check occlusion, ROI, color and height before using pose.'
    return best
