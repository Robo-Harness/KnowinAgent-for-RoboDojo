"""Pure rigid-point and calibrated-ray geometry; world metres, wxyz quaternions, degrees. Moves nothing."""
import math
import numpy as np


def quat_matrix(quaternion):
    q = np.asarray(quaternion, dtype=float)
    if q.shape != (4,) or not np.all(np.isfinite(q)):
        raise ValueError('finite wxyz quaternion required')
    scale = float(np.max(np.abs(q)))
    if scale == 0:
        raise ValueError('nonzero quaternion required')
    q = q / scale
    w, x, y, z = q / np.linalg.norm(q)
    return np.asarray([[1-2*(y*y+z*z), 2*(x*y-w*z), 2*(x*z+w*y)],
                       [2*(x*y+w*z), 1-2*(x*x+z*z), 2*(y*z-w*x)],
                       [2*(x*z-w*y), 2*(y*z+w*x), 1-2*(x*x+y*y)]])


def contact_ee_target(contact_world, quaternion, contact_offset_local):
    """Pure transform for an arbitrary rigid reference; ordinary grasps use the host grasp frame."""
    point = np.asarray(contact_world, dtype=float)
    offset = np.asarray(contact_offset_local, dtype=float)
    if any(v.shape != (3,) or not np.all(np.isfinite(v)) for v in (point, offset)):
        raise ValueError('finite world and local XYZ required')
    return point - quat_matrix(quaternion) @ offset


def rgb_plane_point(observation, camera, pixel, height):
    """Intersect the calibrated pixel ray with a supplied horizontal plane, conditional on its height."""
    cal = observation['camera_calibration'][camera]
    k = np.asarray(cal['intrinsics'], dtype=float)
    t = np.asarray(cal['extrinsics_world'], dtype=float)
    p = np.asarray(pixel, dtype=float)
    if k.shape != (3, 3) or t.shape != (4, 4) or p.shape != (2,):
        raise ValueError('expected 3x3 intrinsics, 4x4 camera-to-world and XY pixel')
    if not all(np.all(np.isfinite(v)) for v in (k, t, p, height)):
        raise ValueError('finite calibration, pixel and height required')
    ray = t[:3, :3] @ np.linalg.solve(k, np.asarray([p[0], p[1], 1.0]))
    if abs(float(ray[2])) < 1e-6:
        raise RuntimeError('ray nearly parallel to support plane')
    scale = (float(height) - float(t[2, 3])) / float(ray[2])
    if scale <= 0:
        raise RuntimeError('plane intersection behind camera')
    return t[:3, 3] + scale * ray


def finite_vector(values, size, name='value'):
    """Validated float vector of the given length (raises ValueError)."""
    vector = np.asarray(values, dtype=float)
    if vector.shape != (size,) or not np.all(np.isfinite(vector)):
        raise ValueError(name + ' must be ' + str(size) + ' finite numbers')
    return vector


def wrap_degrees(angle):
    """Angle in degrees wrapped to [-180, 180)."""
    return (float(angle) + 180.0) % 360.0 - 180.0


def axis_error_deg(heading_a, heading_b, period=180.0):
    """Unsigned difference of two headings modulo period (180 for an undirected axis, 360 for a direction)."""
    values = [float(heading_a), float(heading_b), float(period)]
    if not all(math.isfinite(v) for v in values) or values[2] <= 0:
        raise ValueError('finite headings and a positive period required')
    difference = (values[0] - values[1]) % values[2]
    return min(difference, values[2] - difference)


def proper_rotation(rotation):
    """Validated 3x3 proper rotation matrix (orthonormal, determinant +1)."""
    matrix = np.asarray(rotation, dtype=float)
    if matrix.shape != (3, 3) or not np.all(np.isfinite(matrix)):
        raise ValueError('finite 3x3 rotation required')
    if (not np.allclose(matrix.T @ matrix, np.eye(3), atol=1e-5)
            or not np.isclose(np.linalg.det(matrix), 1.0, atol=1e-5)):
        raise ValueError('proper rotation required')
    return matrix


def camera_matrices(observation, camera):
    """(intrinsics 3x3, camera-to-world 4x4) of one calibrated camera in this observation."""
    cal = observation['camera_calibration'][camera]
    intrinsics = np.asarray(cal['intrinsics'], dtype=float)
    transform = np.asarray(cal['extrinsics_world'], dtype=float)
    if (intrinsics.shape != (3, 3) or transform.shape != (4, 4)
            or not np.all(np.isfinite(intrinsics)) or not np.all(np.isfinite(transform))):
        raise ValueError('expected finite 3x3 intrinsics and 4x4 camera-to-world')
    return intrinsics, transform


def pixel_ray(observation, camera, pixel):
    """World ray of a native-resolution pixel: (camera origin xyz, unit direction)."""
    intrinsics, transform = camera_matrices(observation, camera)
    uv = finite_vector(pixel, 2, 'pixel')
    ray = transform[:3, :3] @ np.linalg.solve(intrinsics, np.asarray([uv[0], uv[1], 1.0]))
    length = float(np.linalg.norm(ray))
    if not math.isfinite(length) or length < 1e-12:
        raise ValueError('degenerate pixel ray')
    return transform[:3, 3].copy(), ray / length


def ray_plane_point(observation, camera, pixel, plane_point, plane_normal):
    """Pixel ray meets an arbitrary measured plane. Parallel or behind-camera intersections raise RuntimeError."""
    origin, direction = pixel_ray(observation, camera, pixel)
    point = finite_vector(plane_point, 3, 'plane_point')
    normal = finite_vector(plane_normal, 3, 'plane_normal')
    length = float(np.linalg.norm(normal))
    if length < 1e-12:
        raise ValueError('nonzero plane normal required')
    normal = normal / length
    denominator = float(direction @ normal)
    if abs(denominator) < 1e-6:
        raise RuntimeError('ray nearly parallel to plane')
    scale = float((point - origin) @ normal) / denominator
    if scale <= 0:
        raise RuntimeError('plane intersection behind camera')
    return origin + scale * direction


def triangulate_pixels(observation_a, camera_a, pixel_a, observation_b, camera_b, pixel_b,
                       max_ray_gap_m=0.003, min_ray_angle_deg=5.0):
    """Closest point of two calibrated pixel rays (each view uses its own observation and calibration).

    Ray agreement does not prove that both pixels show the same physical feature.
    """
    limits = [float(max_ray_gap_m), float(min_ray_angle_deg)]
    if not all(math.isfinite(v) for v in limits) or limits[0] <= 0 or not 0 <= limits[1] < 90:
        raise ValueError('positive ray gap and an angle in [0, 90) required')
    a, u = pixel_ray(observation_a, camera_a, pixel_a)
    b, v = pixel_ray(observation_b, camera_b, pixel_b)
    angle = math.degrees(math.acos(max(-1.0, min(1.0, float(u @ v)))))
    result = {'status': 'insufficient_parallax', 'xyz': None, 'ray_gap_m': None,
              'ray_angle_deg': round(angle, 3)}
    if min(angle, 180.0 - angle) < limits[1] or min(angle, 180.0 - angle) < 1e-6:
        return result
    distances = np.linalg.lstsq(np.column_stack([u, -v]), b - a, rcond=None)[0]
    near_a = a + distances[0] * u
    near_b = b + distances[1] * v
    gap = float(np.linalg.norm(near_a - near_b))
    result.update(ray_gap_m=round(gap, 6), distances_m=[round(float(d), 4) for d in distances])
    if float(np.min(distances)) <= 0:
        result['status'] = 'behind_camera'
    elif gap > limits[0]:
        result['status'] = 'inconsistent_rays'
    else:
        result.update(status='triangulated', xyz=((near_a + near_b) / 2).tolist(),
                      note='depends on pixel association and calibration')
    return result


def project_world_point(observation, camera, xyz):
    """Native-resolution pixel of a world point, for reprojection checks."""
    intrinsics, transform = camera_matrices(observation, camera)
    local = transform[:3, :3].T @ (finite_vector(xyz, 3, 'xyz') - transform[:3, 3])
    if float(local[2]) <= 1e-9:
        return {'status': 'behind_camera', 'pixel': None}
    projected = intrinsics @ local
    return {'status': 'projected', 'pixel': (projected[:2] / projected[2]).tolist(),
            'depth_m': float(local[2])}
