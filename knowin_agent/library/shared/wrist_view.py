"""Aim a calibrated wrist camera at a measured point. Uses geometry.py, which is preloaded first. Moves nothing."""
import numpy as np


def wrist_view_quaternion(observation, arm, camera, target_world,
                          view_position, iterations=4, mount_y_tolerance=.02):
    if arm not in ('left', 'right'):
        raise ValueError('invalid arm')
    if not np.isfinite(iterations) or int(iterations) != iterations or iterations < 1:
        raise ValueError('positive integer iteration count required')
    if not np.isfinite(mount_y_tolerance) or not 0 <= mount_y_tolerance < 1:
        raise ValueError('invalid optical-axis tolerance')
    s = np.asarray(observation['state'][arm+'_ee_pose'], dtype=float)
    target = np.asarray(target_world, dtype=float)
    origin = np.asarray(view_position, dtype=float)
    if (s.shape != (7,) or target.shape != (3,) or origin.shape != (3,)
            or not all(np.all(np.isfinite(v)) for v in (s, target, origin))
            or np.linalg.norm(target-origin) < 1e-9):
        raise ValueError('finite pose and distinct target/view position required')
    r = quat_matrix(s[3:])
    cal = np.asarray(observation['camera_calibration'][camera]['extrinsics_world'])
    if cal.shape != (4, 4) or not np.all(np.isfinite(cal)):
        raise ValueError('finite 4x4 camera-to-world required')
    mount = r.T @ (cal[:3, 3]-s[:3])
    optical_axis = r.T @ cal[:3, 2]
    if optical_axis[0] <= 0:
        raise RuntimeError('camera must point forward in the local XZ mount plane')
    if abs(float(optical_axis[1])) > mount_y_tolerance:
        raise RuntimeError('camera is not in the supported local XZ mount plane')
    depression = np.arctan2(-optical_axis[2], np.linalg.norm(optical_axis[:2]))
    target = np.asarray(target_world)
    origin = np.asarray(view_position)
    d = target-origin
    yaw = np.arctan2(d[1], d[0])
    pitch = 0.0
    for index in range(int(iterations)):
        q = np.asarray([np.cos(yaw/2)*np.cos(pitch/2), -np.sin(yaw/2)*np.sin(pitch/2),
                        np.cos(yaw/2)*np.sin(pitch/2), np.sin(yaw/2)*np.cos(pitch/2)])
        d = target-(origin+quat_matrix(q) @ mount)
        if np.linalg.norm(d) < 1e-9:
            raise RuntimeError('target coincides with camera origin')
        yaw = np.arctan2(d[1], d[0])
        pitch = np.arctan2(-d[2], np.linalg.norm(d[:2]))-depression
    return np.asarray([np.cos(yaw/2)*np.cos(pitch/2), -np.sin(yaw/2)*np.sin(pitch/2),
                       np.cos(yaw/2)*np.sin(pitch/2), np.sin(yaw/2)*np.cos(pitch/2)])
