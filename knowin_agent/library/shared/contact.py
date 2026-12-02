"""Planar pushes, evidenced presses and taps. Include geometry and guards first.

All XYZ are world grasp-point metres with the gripper pointing down (pitch 90 unless given). A completed stroke,
press or tap is motion evidence only: re-measure the object or look at the images for the effect.
"""
import math
import numpy as np


def push_stroke(arm, start_xyz, end_xyz, *, yaw, retreat_xyz=None, hover_m=0.05, step_m=0.005, grip=0.0,
                start_tolerance=0.003, position_tolerance=0.0015, reserve_native=None, label='push'):
    """Hover above start, precise lower (stop on contact), pose check, straight stroke, horizontal separation.

    start, end and retreat share one height. retreat_xyz None backs off 2 cm along the stroke's reverse
    direction at contact height (the swept path is known to be clear). Nothing lifts after the stroke.
    """
    start = finite_vector(start_xyz, 3, 'start_xyz')
    end = finite_vector(end_xyz, 3, 'end_xyz')
    stroke = end[:2] - start[:2]
    length = float(np.linalg.norm(stroke))
    if length < 0.001 or hover_m <= 0 or step_m <= 0 or not 0 < start_tolerance <= 0.1:
        raise ValueError('stroke >= 1 mm, positive hover/step and start tolerance in (0, 0.1] required')
    if retreat_xyz is None:
        retreat = end - np.array([stroke[0], stroke[1], 0.0]) / length * 0.02
    else:
        retreat = finite_vector(retreat_xyz, 3, 'retreat_xyz')
    if abs(start[2] - end[2]) > 1e-4 or abs(retreat[2] - end[2]) > 1e-4:
        raise ValueError('start, end and retreat must share one contact height')
    hover = start + np.array([0.0, 0.0, float(hover_m)])
    pose = {'yaw': float(yaw), 'pitch': 90.0, 'frame': 'grasp'}
    extra = reserve_option(reserve_native)
    out = {'status': 'reach_refused', 'stages': {}, 'note': 'remeasure the object before continuing'}
    for name, point in (('hover', hover), ('start', start), ('end', end), ('retreat', retreat)):
        reach = check_reach(point.tolist(), yaw=pose['yaw'], pitch=90.0, frame='grasp', arms=(arm,))[arm]
        if reach.get('reachable') is not True:
            out['refused'] = name
            return out
    moves = (('hover', hover, {}),
             ('lower', start, {'precision': True, 'stop_on_contact': True}),
             ('stroke', end, {'path': 'line', 'translation_step': float(step_m),
                              'position_tolerance': float(position_tolerance)}),
             ('retreat', retreat, {'path': 'line'}))
    for name, point, options in moves:
        moved = move_to(arm, point.tolist(), grip=float(grip), on_stall='return',
                        label=unique_label(label + '_' + name), **pose, **options, **extra)
        out['stages'][name] = stage_brief(moved)
        if moved.get('status') != 'tracking_reached':
            out['status'] = name + '_failed'
            return out
        if name == 'lower':
            checkpoint(unique_label(label + '_start'), 'pose', arm=arm, xyz=start.tolist(), frame='grasp',
                       tolerance=float(start_tolerance))
    out['status'] = 'stroke_complete'
    return out


def paired_push(left_start, right_start, displacement_xy, *, left_yaw, right_yaw, step_m=0.01, tolerance=0.004,
                reserve_native=40, label='paired_push'):
    """Translate both already-placed pushers by the same XY displacement at fixed heights and headings (both())."""
    starts = {'left': finite_vector(left_start, 3, 'left_start'), 'right': finite_vector(right_start, 3, 'right_start')}
    shift = finite_vector(displacement_xy, 2, 'displacement_xy')
    if not 0 < float(step_m) <= 0.01 or not 0 < float(tolerance) <= 0.1:
        raise ValueError('step in (0, 0.01] and tolerance in (0, 0.1] required')
    yaws = {'left': float(left_yaw), 'right': float(right_yaw)}
    targets = {arm: (starts[arm] + np.array([shift[0], shift[1], 0.0])).tolist() for arm in starts}
    out = {'status': 'not_at_start', 'targets': targets, 'stages': {}}
    for arm in ('left', 'right'):
        error = float(np.linalg.norm(finite_vector(grasp_point(arm)[0], 3, 'grasp point') - starts[arm]))
        if error > float(tolerance):
            out.update(arm=arm, start_error_m=round(error, 4))
            return out
        reach = check_reach(targets[arm], yaw=yaws[arm], pitch=90.0, frame='grasp', arms=(arm,))[arm]
        if reach.get('reachable') is not True:
            out.update(status='reach_refused', arm=arm)
            return out
    commands = {arm: dict(xyz=targets[arm], yaw=yaws[arm], pitch=90.0, frame='grasp', path='line',
                          translation_step=float(step_m), on_stall='return',
                          label=unique_label(label + '_' + arm), **reserve_option(reserve_native))
                for arm in ('left', 'right')}
    result = both(left=commands['left'], right=commands['right'])
    for arm in ('left', 'right'):
        out['stages'][arm] = stage_brief(result[arm])
    for arm in ('left', 'right'):
        if result[arm].get('status') != 'tracking_reached':
            out['status'] = arm + '_failed'
            return out
    for arm in ('left', 'right'):
        checkpoint(unique_label(label + '_' + arm), 'pose', arm=arm, xyz=targets[arm], frame='grasp',
                   tolerance=float(tolerance))
    out['status'] = 'stroke_complete'
    return out


def press_verified(arm, top_xyz, *, yaw=0.0, depth=0.01, hover=0.05, fingertip_extension=None,
                   min_tip_descent=0.003, max_back_error_m=0.005, reserve_native=None, label='press'):
    """Native press_at plus evidence: fingertip descent below the measured top and return to the clear point.

    'cycle_executed_check_event' is motion evidence; whether the button/event registered is in the images.
    """
    top = finite_vector(top_xyz, 3, 'top_xyz')
    extension = float(FINGERTIP_BEYOND_GRASP_M if fingertip_extension is None else fingertip_extension)
    values = [float(yaw), float(depth), float(hover), extension, float(min_tip_descent), float(max_back_error_m)]
    if (not all(math.isfinite(v) for v in values) or depth < 0 or hover <= 0 or extension < 0
            or min_tip_descent <= 0 or max_back_error_m <= 0):
        raise ValueError('finite press geometry with nonnegative depth and positive thresholds required')
    bottom = [float(top[0]), float(top[1]), float(top[2]) - float(depth)]
    clear = [float(top[0]), float(top[1]), float(top[2]) + float(hover)]
    if clear[2] - extension <= float(top[2]):
        raise ValueError('hover must leave the fingertips above the resting top')
    out = {'status': 'reach_uncertain', 'stages': {}, 'event_verified': False}
    for point in (bottom, clear):
        if check_reach(point, yaw=float(yaw), pitch=90.0, frame='grasp', arms=(arm,))[arm].get('reachable') is not True:
            return out
    motion = press_at(arm, top.tolist(), depth=float(depth), yaw=float(yaw), hover=float(hover), grip=0.0,
                      label=unique_label(label), **reserve_option(reserve_native))
    push, back = motion.get('push'), motion.get('back')
    out['stages'] = {'hover': stage_brief(motion.get('hover')), 'push': stage_brief(push),
                     'back': stage_brief(back)}
    if push is None:
        out['status'] = 'hover_failed'
        return out
    if push.get('status') not in ('tracking_reached', 'blocked'):
        out['status'] = 'push_failed'
        return out
    if back is None or back.get('status') != 'tracking_reached' or back.get('actual_xyz') is None:
        out['status'] = 'release_uncertain'
        return out
    back_error = float(np.linalg.norm(finite_vector(back['actual_xyz'], 3, 'back') - np.asarray(clear)))
    out['back_error_m'] = round(back_error, 4)
    if back_error > float(max_back_error_m):
        out['status'] = 'release_uncertain'
        return out
    if push.get('actual_xyz') is None:
        out['status'] = 'compression_uncertain'
        return out
    descent = float(top[2]) - float(push['actual_xyz'][2]) + extension
    out['tip_descent_m'] = round(descent, 4)
    out['status'] = 'cycle_executed_check_event' if descent >= float(min_tip_descent) else 'compression_uncertain'
    return out


def tap_and_lift(arm, low_xyz, *, yaw, pitch, lift_m, support_z=None, final=False, label='tap'):
    """Hover lift_m above low_xyz, precise strike (stop on contact), then lift from the actual low point.

    support_z (when a tool is held) adds a mark before the lift and lift_retained after it. final=True strikes
    with the way-back reserve and does not lift. A blocked strike returns 'contact_review_required'.
    """
    low = finite_vector(low_xyz, 3, 'low_xyz')
    if not math.isfinite(float(lift_m)) or lift_m <= 0 or (support_z is not None and lift_m < 0.025):
        raise ValueError('positive lift (>= 2.5 cm with a retention check) required')
    pose = {'yaw': float(yaw), 'pitch': float(pitch), 'frame': 'grasp'}
    high = low + np.array([0.0, 0.0, float(lift_m)])
    out = {'status': 'reach_uncertain', 'stages': {}}
    for point in (low, high):
        if check_reach(point.tolist(), yaw=pose['yaw'], pitch=pose['pitch'], frame='grasp',
                       arms=(arm,))[arm].get('reachable') is not True:
            return out
    hovered = move_to(arm, high.tolist(), on_stall='return', label=unique_label(label + '_hover'), **pose)
    out['stages']['hover'] = stage_brief(hovered)
    if hovered.get('status') != 'tracking_reached':
        out['status'] = 'hover_failed'
        return out
    checkpoint(unique_label(label + '_hover'), 'pose', arm=arm, xyz=high.tolist(), frame='grasp', tolerance=0.01)
    down = move_to(arm, low.tolist(), precision=True, stop_on_contact=True, on_stall='return', final=bool(final),
                   label=unique_label(label + '_strike'), **pose)
    out['stages']['strike'] = stage_brief(down)
    if down.get('status') == 'episode_over':
        out['status'] = 'episode_over'
        return out
    if down.get('status') not in ('tracking_reached', 'blocked'):
        out['status'] = 'strike_failed'
        return out
    actual = finite_vector(grasp_point(arm)[0], 3, 'grasp point')
    out['low_xyz'] = [round(float(v), 4) for v in actual]
    review = down.get('status') == 'blocked'
    if final:
        out['status'] = 'contact_review_required' if review else 'strike_complete_unverified'
        return out
    target = (actual + np.array([0.0, 0.0, float(lift_m)])).tolist()
    if check_reach(target, yaw=pose['yaw'], pitch=pose['pitch'], frame='grasp',
                   arms=(arm,))[arm].get('reachable') is not True:
        out['status'] = 'lift_reach_uncertain'
        return out
    mark = None
    if support_z is not None:
        mark = unique_label(label + '_low')
        checkpoint(mark, 'mark')
    up = move_to(arm, target, on_stall='return', label=unique_label(label + '_lift'), **pose)
    out['stages']['lift'] = stage_brief(up)
    if up.get('status') != 'tracking_reached':
        out['status'] = 'lift_failed'
        return out
    if support_z is not None:
        checkpoint(unique_label(label + '_retained'), 'lift_retained', arm=arm, before=mark,
                   source=actual.tolist(), support_z=float(support_z))
        out['retention'] = 'finger_heuristic_only'
    out['status'] = 'contact_review_required' if review else 'tap_complete_unverified'
    return out
