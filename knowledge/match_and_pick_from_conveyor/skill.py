"""Task skill code for match_and_pick_from_conveyor: preloaded after the shared library into every program; see SKILL.md §4."""

import math


# ==== conveyor_motion

"""One reviewed conveyor motion per call; inspect before chaining stages."""


def conveyor_stage(arm, hover_xyz, yaw, pitch, max_steps,
                   reach_confirmed, sweep_clear):
    """Empty, open-gripper joint path to a measured clear standby."""
    checkpoint('conveyor_stage_ready', bool(reach_confirmed and sweep_clear and max_steps > 0))
    return move_to(arm, hover_xyz, yaw=yaw, pitch=pitch, frame='grasp',
                   grip=1, path='joint', max_steps=max_steps, label='conveyor_standby')


def conveyor_pick(arm, predicted_pose, yaw, depth, hover, lift,
                  match_confirmed, envelope_confirmed, budget_confirmed):
    """One library pick on a freshly measured feature; no success assertion."""
    checkpoint('conveyor_pick_ready', bool(match_confirmed and envelope_confirmed
                                          and budget_confirmed))
    return pick(arm, predicted_pose, yaw=yaw, depth=depth, hover=hover,
                lift=lift, label='conveyor_matching_feature')


def conveyor_extend(arm, target_xyz, held_yaw, held_pitch, max_steps,
                    retention_confirmed, reach_confirmed, translation_step=None):
    """One checked extension preserving the current grasp's yaw and pitch."""
    checkpoint('conveyor_extension_ready', bool(retention_confirmed and reach_confirmed
                                               and max_steps > 0))
    options = {}
    if translation_step is not None:
        if translation_step <= 0:
            raise ValueError('translation_step must be positive')
        options['translation_step'] = translation_step
    return move_to(arm, target_xyz, yaw=held_yaw, pitch=held_pitch,
                   frame='grasp', path='line', max_steps=max_steps,
                   label='conveyor_retained_extension', **options)


# ==== conveyor_timing

"""Observation-driven belt timing; definitions only, no robot calls."""


def conveyor_velocity(before_xyz, before_tick, after_xyz, after_tick):
    """Return world XY metres per native action for the SAME untouched object."""
    elapsed = float(after_tick) - float(before_tick)
    values = list(before_xyz) + list(after_xyz) + [elapsed]
    if len(before_xyz) != 3 or len(after_xyz) != 3:
        raise ValueError('Positions must be world XYZ triples')
    if not all(math.isfinite(float(value)) for value in values) or elapsed <= 0:
        raise ValueError('Use finite measurements separated by positive native ticks')
    return [(float(after_xyz[i]) - float(before_xyz[i])) / elapsed for i in range(2)]


def conveyor_lead_pose(pose, velocity_xy, lead_ticks, feature_offset_xy=(0.0, 0.0),
                       feature_top_z=None, support_z=None):
    """Copy a current object_pose and predict a measured grasp feature's XY."""
    if len(pose['center_xyz']) != 3 or len(velocity_xy) != 2 or len(feature_offset_xy) != 2:
        raise ValueError('Expected XYZ centre and XY velocity/feature offset')
    values = list(pose['center_xyz']) + list(velocity_xy) + list(feature_offset_xy) + [lead_ticks]
    if not all(math.isfinite(float(value)) for value in values) or lead_ticks < 0:
        raise ValueError('Prediction needs finite values and nonnegative lead ticks')
    if (feature_top_z is None) != (support_z is None):
        raise ValueError('Supply both measured feature_top_z and support_z, or neither')
    result = dict(pose)
    result['center_xyz'] = [float(value) for value in pose['center_xyz']]
    for i in range(2):
        result['center_xyz'][i] += float(velocity_xy[i]) * lead_ticks + float(feature_offset_xy[i])
    if feature_top_z is not None:
        top, support = float(feature_top_z), float(support_z)
        if not math.isfinite(top) or not math.isfinite(support) or top <= support:
            raise ValueError('Feature top must be measured above its support')
        result['top_z'] = top
        result['height_m'] = top - support
        result['center_xyz'][2] = (top + support) / 2.0
    return result


# ==== conveyor_watch

"""Bounded arrival watching; includes never advance the conveyor."""


def conveyor_watch(query, bounds, interval_ticks, max_intervals, reference_excluded,
                   reserve_actions=180, native_limit=700, camera='head', max_objects=3):
    """Return plausible later candidates for visual confirmation, never grasp them.

    bounds: measured x, y, top_z intervals and optional max_length.
    Required runtime extras: budget_panel(), wait(ticks=...), locate(camera=...).
    """
    if not reference_excluded:
        raise ValueError('Exclude the first instance from the watched region before waiting')
    if interval_ticks < 1 or int(interval_ticks) != interval_ticks:
        raise ValueError('interval_ticks must be a positive integer')
    if max_intervals < 1 or int(max_intervals) != max_intervals:
        raise ValueError('max_intervals must be a positive integer')
    if reserve_actions < 0 or native_limit <= reserve_actions:
        raise ValueError('Invalid native budget or reserve')
    for key in ('x', 'y', 'top_z'):
        if len(bounds[key]) != 2 or not bounds[key][0] < bounds[key][1]:
            raise ValueError('Each measured bound needs an increasing pair')
    for index in range(int(max_intervals)):
        used = int(budget_panel()['native_steps_used'])
        if native_limit - used - interval_ticks < reserve_actions:
            return {'status': 'reserve_reached', 'intervals': index, 'candidates': []}
        wait(ticks=int(interval_ticks))
        found = locate(query, camera=camera, max_objects=max_objects)
        objects = found.get('objects', [])
        if not objects and 'object_pose' in found:
            objects = [found]
        candidates = []
        for obj in objects:
            pose = obj['object_pose']
            xyz = pose['center_xyz']
            inside = (bounds['x'][0] < xyz[0] < bounds['x'][1]
                      and bounds['y'][0] < xyz[1] < bounds['y'][1]
                      and bounds['top_z'][0] < pose['top_z'] < bounds['top_z'][1])
            if 'max_length' in bounds:
                inside = inside and pose['length_m'] < bounds['max_length']
            if inside:
                candidates.append(obj)
        print('conveyor_watch', index + 1, found)
        if candidates:
            return {'status': 'candidate_needs_visual_confirmation',
                    'intervals': index + 1, 'candidates': candidates}
    return {'status': 'interval_limit', 'intervals': int(max_intervals), 'candidates': []}
