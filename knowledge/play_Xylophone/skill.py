"""Task skill code for play_Xylophone: preloaded after the shared library into every program; see SKILL.md §4."""

import numpy as np


# ==== ordered_strike

"""Fixed-posture strike/lift; successful episodes in seeds 5, 19, 36, 38."""


def ordered_strike_stage(arm, low_grasp_xyz, yaw, pitch, name, support_z,
                         lift_m=0.065, final_strike=False):
    """Motion evidence only. A blocked descent requires review after recovery."""
    low = np.asarray(low_grasp_xyz, dtype=float)
    if (arm not in ('left', 'right') or low.shape != (3,)
            or not np.all(np.isfinite(low))
            or not np.all(np.isfinite([yaw, pitch, support_z, lift_m]))
            or lift_m < 0.051):
        return {'status': 'invalid_geometry'}
    high = low + np.array([0.0, 0.0, lift_m])
    reach_low = check_reach(low.tolist(), yaw=yaw, pitch=pitch,
                            frame='grasp', arms=(arm,))[arm]
    reach_high = check_reach(high.tolist(), yaw=yaw, pitch=pitch,
                             frame='grasp', arms=(arm,))[arm]
    if reach_low['reachable'] is not True or reach_high['reachable'] is not True:
        return {'status': 'reach_uncertain', 'low': reach_low, 'high': reach_high}

    motions = []
    hover = move_to(arm, high.tolist(), yaw=yaw, pitch=pitch, frame='grasp',
                    label=name+'_hover', on_stall='return')
    motions.append(hover)
    if hover['status'] != 'tracking_reached':
        return {'status': 'hover_failed', 'motions': motions}
    checkpoint(name+'_hover', 'pose', arm=arm, xyz=high.tolist(),
               frame='grasp', tolerance=0.01)
    down = move_to(arm, low.tolist(), yaw=yaw, pitch=pitch, frame='grasp',
                   precision=True, stop_on_contact=True, label=name+'_strike',
                   on_stall='return', final=final_strike)
    motions.append(down)
    if down['status'] == 'episode_over':
        return {'status': 'episode_over', 'motions': motions,
                'task_success': 'read the evaluator receipt'}
    if down['status'] not in ('tracking_reached', 'blocked'):
        return {'status': 'strike_failed', 'motions': motions}
    actual_low = np.asarray(grasp_point(arm)[0], dtype=float)
    if final_strike:
        status = ('contact_review_required' if down['status'] == 'blocked'
                  else 'strike_motion_complete')
        if status == 'strike_motion_complete':
            subgoal_done(name+'_motion')
        return {'status': status, 'motions': motions,
                'low_grasp_xyz': actual_low.tolist(), 'task_success': 'unverified'}

    lift_target = actual_low + np.array([0.0, 0.0, lift_m])
    reach_lift = check_reach(lift_target.tolist(), yaw=yaw, pitch=pitch,
                             frame='grasp', arms=(arm,))[arm]
    if reach_lift['reachable'] is not True:
        return {'status': 'lift_reach_uncertain', 'motions': motions,
                'reach': reach_lift}
    checkpoint(name+'_low', 'mark')
    up = move_to(arm, lift_target.tolist(), yaw=yaw, pitch=pitch, frame='grasp',
                 label=name+'_lift', on_stall='return')
    motions.append(up)
    if up['status'] != 'tracking_reached':
        return {'status': 'lift_failed', 'motions': motions}
    checkpoint(name+'_lifted', 'lift_retained', arm=arm, before=name+'_low',
               source=actual_low.tolist(), support_z=support_z)
    status = ('contact_review_required' if down['status'] == 'blocked'
              else 'strike_lift_motion_complete')
    if status == 'strike_lift_motion_complete':
        subgoal_done(name+'_motion')
    return {'status': status, 'motions': motions,
            'low_grasp_xyz': actual_low.tolist(),
            'high_grasp_xyz': np.asarray(grasp_point(arm)[0]).tolist(),
            'down_status': down['status'], 'task_success': 'unverified'}


# ==== triangulation

"""Motion-free two-view geometry used in successful seeds 5 and 36."""


def triangulate_image_point(observation, camera_a, pixel_a, camera_b, pixel_b,
                            max_ray_gap_m=0.003):
    """Estimate a matched stationary feature; ray agreement is not task success."""
    if not np.isfinite(max_ray_gap_m) or max_ray_gap_m <= 0:
        return {'status': 'invalid_tolerance'}
    rays = []
    for camera, pixel in [(camera_a, pixel_a), (camera_b, pixel_b)]:
        pixel = np.asarray(pixel, dtype=float)
        if pixel.shape != (2,) or not np.all(np.isfinite(pixel)):
            return {'status': 'invalid_pixel'}
        cal = observation['camera_calibration'][camera]
        transform = np.asarray(cal['extrinsics_world'], dtype=float)
        direction = transform[:3, :3] @ np.linalg.solve(
            np.asarray(cal['intrinsics'], dtype=float),
            np.asarray([pixel[0], pixel[1], 1.0]))
        direction = direction / np.linalg.norm(direction)
        rays.append((transform[:3, 3], direction))
    origin_a, direction_a = rays[0]
    origin_b, direction_b = rays[1]
    if float(np.linalg.norm(np.cross(direction_a, direction_b))) < 0.1:
        return {'status': 'insufficient_parallax'}
    distances = np.linalg.lstsq(np.column_stack([direction_a, -direction_b]),
                               origin_b-origin_a, rcond=None)[0]
    points = [origin_a+distances[0]*direction_a,
              origin_b+distances[1]*direction_b]
    gap = float(np.linalg.norm(points[0]-points[1]))
    if float(np.min(distances)) <= 0 or gap > max_ray_gap_m:
        return {'status': 'inconsistent_rays', 'ray_gap_m': gap}
    return {'status': 'triangulated', 'xyz': ((points[0]+points[1])/2).tolist(),
            'ray_gap_m': gap,
            'uncertainty': 'depends on feature match and calibration'}
