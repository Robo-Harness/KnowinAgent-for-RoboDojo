"""Task skill code for deposit_coin: preloaded after the shared library into every program; see SKILL.md §4."""


# ==== coin_geometry

def coin_ray_plane(observation, camera, pixels, plane_point, plane_normal):
    """Intersect calibrated native RGB pixel rays with a measured world plane."""
    import numpy as np
    cal = observation['camera_calibration'][camera]
    intrinsics = np.asarray(cal['intrinsics'], dtype=float)
    transform = np.asarray(cal['extrinsics_world'], dtype=float)
    pixels = np.asarray(pixels, dtype=float)
    point = np.asarray(plane_point, dtype=float)
    normal = np.asarray(plane_normal, dtype=float)
    if pixels.ndim != 2 or pixels.shape[1] != 2 or len(pixels) == 0:
        raise ValueError('provide nonempty native [x, y] pixels')
    if point.shape != (3,) or normal.shape != (3,) or np.linalg.norm(normal) == 0:
        raise ValueError('provide a world plane point and nonzero normal')
    normal = normal / np.linalg.norm(normal)
    rays = (transform[:3, :3] @ np.linalg.solve(
        intrinsics, np.column_stack((pixels, np.ones(len(pixels)))).T)).T
    rays = rays / np.linalg.norm(rays, axis=1)[:, None]
    denominator = rays @ normal
    if np.any(np.abs(denominator) < 1e-6):
        raise ValueError('ray nearly parallel to plane')
    scales = ((point - transform[:3, 3]) @ normal) / denominator
    points = transform[:3, 3] + scales[:, None] * rays
    if np.any(scales <= 0) or not np.all(np.isfinite(points)):
        raise ValueError('invalid or behind-camera intersection')
    return points


def coin_slot_from_pixels(observation, camera, endpoint_pixels, surface_z):
    """Measure a mouth from its two visible endpoints, conditional on surface_z."""
    import numpy as np
    if len(endpoint_pixels) != 2:
        return {'status': 'invalid', 'reason': 'two mouth endpoints required'}
    try:
        points = coin_ray_plane(observation, camera, endpoint_pixels,
                                [0, 0, surface_z], [0, 0, 1])
    except (KeyError, ValueError, np.linalg.LinAlgError) as error:
        return {'status': 'invalid', 'reason': str(error)}
    delta = points[1] - points[0]
    length = float(np.linalg.norm(delta[:2]))
    if length <= 0:
        return {'status': 'invalid', 'reason': 'coincident endpoints'}
    return {'status': 'measured', 'center_xyz': points.mean(axis=0).tolist(),
            'heading_deg': float(np.degrees(np.arctan2(delta[1], delta[0]))),
            'length_m': length, 'endpoints_xyz': points.tolist()}


def coin_stereo_point(observation, cameras, pixels, maximum_ray_gap_m):
    """Triangulate one matched point; low ray gap alone does not prove matching."""
    import numpy as np
    if len(cameras) != 2 or len(pixels) != 2 or maximum_ray_gap_m <= 0:
        return {'status': 'invalid', 'reason': 'two views and positive gap limit required'}
    origins = []
    rays = []
    for camera, pixel in zip(cameras, pixels):
        cal = observation['camera_calibration'][camera]
        transform = np.asarray(cal['extrinsics_world'], dtype=float)
        ray = transform[:3, :3] @ np.linalg.solve(
            np.asarray(cal['intrinsics'], dtype=float), [pixel[0], pixel[1], 1])
        origins.append(transform[:3, 3])
        rays.append(ray / np.linalg.norm(ray))
    matrix = np.column_stack((rays[0], -rays[1]))
    distances, residuals, rank, singular = np.linalg.lstsq(
        matrix, origins[1] - origins[0], rcond=None)
    if rank < 2 or singular[-1] / singular[0] < 1e-6:
        return {'status': 'invalid', 'reason': 'insufficient stereo baseline'}
    points = [origins[i] + distances[i] * rays[i] for i in range(2)]
    gap = float(np.linalg.norm(points[0] - points[1]))
    if not np.all(np.isfinite(distances)) or np.any(distances <= 0) or gap > maximum_ray_gap_m:
        return {'status': 'invalid', 'reason': 'behind camera or inconsistent rays',
                'ray_gap_m': gap}
    return {'status': 'measured', 'xyz': ((points[0] + points[1]) / 2).tolist(),
            'ray_gap_m': gap}


def coin_plane_evidence(shape, diameter_m, maximum_upright_width_m):
    """Classify visible world-depth evidence, never airborne support height."""
    import math
    heights = shape.get('quality', {}).get('height_percentiles', {})
    if diameter_m <= 0 or maximum_upright_width_m <= 0:
        return {'status': 'invalid', 'reason': 'positive measured dimensions required'}
    if any(key not in shape for key in ('length_m', 'width_m')) or any(
            key not in heights for key in ('p5', 'p95')):
        return {'status': 'ambiguous', 'reason': 'missing XY extent or depth percentiles'}
    major, minor = sorted([float(shape['length_m']), float(shape['width_m'])], reverse=True)
    low, high = float(heights['p5']), float(heights['p95'])
    if not all(math.isfinite(value) for value in (major, minor, low, high)) or minor < 0 or high < low:
        return {'status': 'invalid', 'reason': 'invalid depth dimensions'}
    vertical = high - low
    plausible = 0.75 * diameter_m <= major <= 1.30 * diameter_m
    if plausible and minor <= maximum_upright_width_m and vertical >= 0.60 * diameter_m:
        status = 'upright'
    elif plausible and minor >= 0.75 * diameter_m and vertical <= 0.25 * diameter_m:
        status = 'flat'
    else:
        status = 'ambiguous'
    return {'status': status, 'xy_major_m': major, 'xy_minor_m': minor,
            'observed_vertical_span_m': vertical, 'observed_low_z': low,
            'observed_high_z': high,
            'note': 'visible depth percentiles are not full bounding-box extrema'}


# ==== rim_coin

def pick_coin_rim(arm, pose, grasp_z, lift_m, hover_m, reserve_native,
                  minimum_opening=0.015, label='coin_rim'):
    """Pick an exposed upright disk; caller must independently verify retention."""
    import math
    if arm not in ('left', 'right'):
        return {'status': 'invalid', 'reason': 'unknown arm'}
    values = (grasp_z, lift_m, hover_m, minimum_opening, pose['top_z'])
    if not all(math.isfinite(float(value)) for value in values):
        return {'status': 'invalid', 'reason': 'nonfinite dimensions'}
    if pose['top_z'] < grasp_z or min(lift_m, hover_m) <= 0 or reserve_native < 0 or minimum_opening < 0:
        return {'status': 'invalid_contact', 'reason': 'check contact, clearances and reserve'}
    yaw = pose['long_axis_deg']
    for stage, height in (('contact', grasp_z), ('hover', grasp_z + hover_m),
                          ('lift', grasp_z + lift_m)):
        target = [pose['center_xyz'][0], pose['center_xyz'][1], height]
        reach = check_reach(target, yaw=yaw, pitch=90, arms=(arm,))[arm]
        if reach.get('reachable') is not True:
            return {'status': 'reach_not_confirmed', 'stage': stage, 'reach': reach}
    result = pick(arm, pose, yaw=yaw, depth=pose['top_z'] - grasp_z,
                  hover=hover_m, lift=lift_m, reserve_native=reserve_native,
                  label=label)
    if result.get('status') != 'lifted':
        return {'status': result.get('status', 'unknown'), 'pick': result}
    opening = float(get_observation()['state'][arm + '_ee_joint_state'][0])
    return {'status': 'retained_needs_image_check' if opening > minimum_opening else 'lost_after_lift',
            'opening_after_lift': opening, 'pick': result,
            'verification': 'coin follows fingers, holder empty, measured height gain'}
