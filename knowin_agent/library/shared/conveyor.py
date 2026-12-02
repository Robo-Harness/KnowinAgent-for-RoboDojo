"""Optional (single-task evidence): belt velocity, lead pose, region watch, intercept plan.

Include geometry and guards first. Time is native ticks; positions are world metres. Moves nothing except
watch_region's wait(ticks=...).
"""
import math
import numpy as np


def conveyor_velocity(before_xyz, before_tick, after_xyz, after_tick):
    """World XY metres per native tick for the SAME untouched object measured twice."""
    elapsed = float(after_tick) - float(before_tick)
    before = finite_vector(before_xyz, 3, 'before_xyz')
    after = finite_vector(after_xyz, 3, 'after_xyz')
    if not math.isfinite(elapsed) or elapsed <= 0:
        raise ValueError('use measurements separated by positive native ticks')
    return [float(after[i] - before[i]) / elapsed for i in range(2)]


def conveyor_lead_pose(pose, velocity_xy, lead_ticks, feature_offset_xy=(0.0, 0.0), feature_top_z=None,
                       support_z=None):
    """Copy of an object_pose moved lead_ticks ahead (plus a measured feature offset) for native pick."""
    velocity = finite_vector(velocity_xy, 2, 'velocity_xy')
    feature = finite_vector(feature_offset_xy, 2, 'feature_offset_xy')
    if not math.isfinite(float(lead_ticks)) or lead_ticks < 0:
        raise ValueError('nonnegative lead ticks required')
    if (feature_top_z is None) != (support_z is None):
        raise ValueError('supply both measured feature_top_z and support_z, or neither')
    center = finite_vector(pose['center_xyz'], 3, 'center_xyz')
    xy = center[:2] + velocity * float(lead_ticks) + feature
    return retarget_pose(pose, center_xy=xy, top_z=feature_top_z, support_z=support_z)


def watch_region(query, bounds, interval_ticks, max_intervals, *, reserve_actions, camera='head', max_objects=3):
    """Wait in intervals until a located instance lies inside bounds {'x', 'y', 'top_z': (low, high)
    [, 'max_length']}; exclude the instance already handled through the bounds. Never grasps."""
    interval = whole_count(interval_ticks, 'interval_ticks', 1)
    limit = whole_count(max_intervals, 'max_intervals', 1)
    reserve = whole_count(reserve_actions, 'reserve_actions')
    for key in ('x', 'y', 'top_z'):
        if len(bounds[key]) != 2 or not float(bounds[key][0]) < float(bounds[key][1]):
            raise ValueError('each bound needs an increasing (low, high) pair')
    for index in range(limit):
        panel = budget_panel()
        remaining = panel.get('native_steps_remaining')
        home = int(panel.get('return_to_origin_estimate') or 0)
        if remaining is not None and int(remaining) - interval < reserve + home:
            return {'status': 'reserve_reached', 'intervals': index, 'candidates': []}
        waited = wait(ticks=interval)
        if waited.get('status') == 'episode_over':
            return {'status': 'episode_over', 'intervals': index + 1, 'candidates': []}
        found = locate(query, camera=camera, max_objects=int(max_objects))
        candidates = []
        for obj in found.get('objects') or []:
            pose = obj.get('object_pose')
            if pose is None:
                continue
            xyz = pose['center_xyz']
            inside = (bounds['x'][0] < xyz[0] < bounds['x'][1] and bounds['y'][0] < xyz[1] < bounds['y'][1]
                      and bounds['top_z'][0] < pose['top_z'] < bounds['top_z'][1])
            if 'max_length' in bounds:
                inside = inside and pose['length_m'] < bounds['max_length']
            if inside:
                candidates.append({'ref': obj.get('ref'), 'xyz': obj.get('xyz'), 'object_pose': pose})
        if candidates:
            return {'status': 'candidate_needs_visual_confirmation', 'intervals': index + 1,
                    'candidates': candidates}
    return {'status': 'interval_limit', 'intervals': limit, 'candidates': []}


def conveyor_intercept_plan(previous_observation, current_observation, previous_pixel, current_pixel,
                            feature_height, native_step_delta, intercept_world, latency_steps,
                            camera='cam_head', max_cross_track=.025, minimum_speed=.0005, max_wait_steps=200):
    """Predict closure timing from the SAME target feature in two calibrated views.

    Only status='ready' supplies an actionable wait. Height is conditional, not measured here. Latency includes
    ALL actions before closure finishes.
    """
    delta_steps = whole_count(native_step_delta, 'native_step_delta', 1)
    max_wait = whole_count(max_wait_steps, 'max_wait_steps')
    values = [feature_height, latency_steps, max_cross_track, minimum_speed]
    if not all(math.isfinite(float(v)) for v in values):
        raise ValueError('timing inputs must be finite')
    if latency_steps < 0 or max_cross_track < 0 or minimum_speed <= 0:
        raise ValueError('invalid timing thresholds')
    target = finite_vector(intercept_world, 3, 'intercept_world')
    pixels = [finite_vector(p, 2, 'pixel') for p in (previous_pixel, current_pixel)]
    first = rgb_plane_point(previous_observation, camera, pixels[0], feature_height)
    current = rgb_plane_point(current_observation, camera, pixels[1], feature_height)
    if not np.all(np.isfinite([first, current])):
        raise ValueError('nonfinite projected feature')
    velocity = (current - first) / delta_steps
    velocity[2] = 0.0
    speed = float(np.linalg.norm(velocity))
    if speed < minimum_speed:
        return {'status': 'motion_too_small', 'speed_m_per_step': speed}
    delta = target - current
    delta[2] = 0.0
    time_to_target = float(np.dot(delta, velocity) / np.dot(velocity, velocity))
    cross_track = float(np.linalg.norm(delta - time_to_target * velocity))
    result = {'current_xyz': current.tolist(), 'velocity_m_per_step': velocity.tolist(),
              'cross_track_m': cross_track, 'conditional_feature_height': float(feature_height)}
    if cross_track > max_cross_track:
        return dict(result, status='intercept_off_lane')
    wait_steps = math.floor(time_to_target - float(latency_steps))
    return dict(result, status='ready' if 0 <= wait_steps <= max_wait else 'outside_wait_horizon',
                wait_steps=wait_steps, time_to_target_steps=time_to_target)
