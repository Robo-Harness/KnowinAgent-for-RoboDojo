"""Route preflight, verified pick, guarded stages, staged place and batch transfer.

Include geometry, guards and held_object first. Every motion is a namespace move_to / set_gripper / pick with an
explicit frame, on_stall='return' and a unique label; a failed stage returns '<stage>_failed[_holding]' and nothing
after it moves. 'lift_retained' is a finger-opening heuristic, so held results end in '_unverified': look at the
images before relying on the hold.
"""
import math
import numpy as np

RETENTION_BASIS = 'finger_heuristic_only'


def stage_orientation(stage, default_quaternion):
    """move_to orientation options of one stage: its quaternion, its yaw+pitch(+roll), else the default."""
    if stage.get('quaternion') is not None:
        return {'quaternion': [float(v) for v in finite_vector(stage['quaternion'], 4, 'quaternion')]}
    if any(stage.get(key) is not None for key in ('yaw', 'pitch', 'roll')):
        if stage.get('yaw') is None or stage.get('pitch') is None:
            raise ValueError('a stage with angles needs both yaw and pitch')
        return {'yaw': float(stage['yaw']), 'pitch': float(stage['pitch']), 'roll': float(stage.get('roll') or 0.0)}
    return {'quaternion': list(default_quaternion)}


def preflight_route(arm, points, *, yaw=None, yaws=None, pitch=90.0, roll=0.0, quaternion=None, frame='grasp'):
    """check_reach every point (no motion). With yaws, choose the yaw whose whole route is reachable with the
    least summed joint_travel_deg. Endpoint reachability does not certify a clear swept volume."""
    route = [finite_vector(p, 3, 'route point').tolist() for p in points]
    if not route:
        raise ValueError('at least one route point required')
    if quaternion is not None:
        candidates = [None]
    elif yaws is not None:
        candidates = [float(y) for y in yaws]
    else:
        candidates = [float(grasp_point(arm)[1]) if yaw is None else float(yaw)]
    checks, confirmed, best = [], [], None
    for candidate in candidates:
        if candidate is None:
            options = {'quaternion': [float(v) for v in finite_vector(quaternion, 4, 'quaternion')]}
        else:
            options = {'yaw': candidate, 'pitch': float(pitch), 'roll': float(roll)}
        travel, complete = 0.0, True
        for index, point in enumerate(route):
            reach = check_reach(point, frame=frame, arms=(arm,), **options)[arm]
            checks.append({'yaw': candidate, 'point': index, 'reachable': reach.get('reachable'),
                           'joint_travel_deg': reach.get('joint_travel_deg')})
            if reach.get('reachable') is not True:
                complete = False
                break
            travel += float(reach.get('joint_travel_deg') or 0.0)
        if complete:
            confirmed.append(candidate)
            if best is None or travel < best[0]:
                best = (travel, candidate)
    if best is None:
        return {'status': 'route_not_confirmed', 'yaw': None, 'confirmed': [], 'checks': checks}
    return {'status': 'reachable', 'yaw': best[1], 'confirmed': confirmed,
            'joint_travel_deg': round(best[0], 2), 'checks': checks}


def pick_verified(arm, pose, *, support_z, yaw=None, depth=None, hover=0.05, lift=0.06, guarded_lift=True,
                  preflight=True, min_opening=None, require_vertical=False, max_descend_error_m=None,
                  reserve_native=None, label='pick'):
    """Native pick, then a retention check that measures the motion AFTER the fingers closed.

    guarded_lift: pick(lift=0), mark, then a separate lift (pick's yaw and pitch) and lift_retained.
    preflight: grasp/hover/lift reach for yaw and yaw+180; refused when pick could choose an unconfirmed one.
    """
    center = finite_vector(pose['center_xyz'], 3, 'center_xyz')
    grasp_z = float(grasp_height(pose, depth))
    base_yaw = float(pose['grasp_yaw'] if yaw is None else yaw)
    if hover <= 0 or lift <= 0:
        raise ValueError('hover and lift must be positive')
    out = {'status': 'reach_unconfirmed', 'yaw': base_yaw, 'grasp_z': grasp_z, 'source_xyz': center.tolist(),
           'retention': RETENTION_BASIS}
    chosen = base_yaw
    if preflight:
        pair = [wrap_degrees(base_yaw), wrap_degrees(base_yaw + 180.0)]
        points = [[center[0], center[1], grasp_z + h] for h in (0.0, hover, lift)]
        route = preflight_route(arm, points, yaws=pair, pitch=90.0, frame='grasp')
        out['route'] = {'status': route['status'], 'confirmed': route['confirmed'], 'checks': route['checks']}
        if route['status'] != 'reachable':
            return out
        chosen = route['yaw']
        other = pair[1] if chosen == pair[0] else pair[0]
        risky = [c for c in route['checks'] if c['yaw'] == other and c['point'] == 0 and c['reachable'] is True]
        if other not in route['confirmed'] and risky:
            out['reason'] = 'pick may choose the equivalent yaw whose hover/lift is unconfirmed'
            return out
    mark = None
    if not guarded_lift:
        mark = unique_label(label + '_before')
        checkpoint(mark, 'mark')
    picked = pick(arm, pose, yaw=chosen, depth=depth, hover=hover, lift=0.0 if guarded_lift else lift,
                  label=unique_label(label), **reserve_option(reserve_native))
    pitch = float(picked.get('pitch', 90.0))
    out.update(yaw=picked.get('yaw', chosen), pitch=pitch, grasp_z=float(picked.get('grasp_z', grasp_z)),
               holding=picked.get('holding'))
    out['pick'] = {'status': picked.get('status'), 'descend': stage_brief(picked.get('descend')),
                   'close': stage_brief(picked.get('close'))}
    zero_lift_stalled = (guarded_lift and picked.get('status') == 'lift_failed'
                         and stage_brief(picked.get('lift')).get('status') != 'dropped')
    if picked.get('holding') != 'yes' or not (picked.get('status') == 'lifted' or zero_lift_stalled):
        out['status'] = 'lift_failed' if picked.get('status') == 'lift_failed' else 'pick_failed'
        return out
    if require_vertical and abs(pitch - 90.0) > 1.0:
        out['status'] = 'tilted_grasp'
        return out
    descend_error = (picked.get('descend') or {}).get('position_error_m')
    if max_descend_error_m is not None and descend_error is not None and descend_error > max_descend_error_m:
        out.update(status='descend_short', descend_error_m=round(float(descend_error), 4))
        return out
    if guarded_lift:
        mark = unique_label(label + '_closed')
        checkpoint(mark, 'mark')
        now = finite_vector(grasp_point(arm)[0], 3, 'grasp point')
        target = [float(now[0]), float(now[1]), max(out['grasp_z'], float(now[2])) + float(lift)]
        raised = move_to(arm, target, yaw=out['yaw'], pitch=pitch, frame='grasp', grip=0, on_stall='return',
                         label=unique_label(label + '_lift'), **reserve_option(reserve_native))
        out['lift'] = stage_brief(raised)
        if raised.get('status') != 'tracking_reached':
            out['status'] = 'lift_failed'
            return out
    else:
        out['lift'] = stage_brief(picked.get('lift'))
    checkpoint(unique_label(label + '_retained'), 'lift_retained', arm=arm, before=mark,
               source=center.tolist(), support_z=float(support_z))
    out['opening'] = round(finger_opening(arm), 4)
    if min_opening is not None and out['opening'] < float(min_opening):
        out['status'] = 'retention_suspect'
        return out
    out['status'] = 'lifted_unverified'
    return out


def extend_lift(arm, target_z, *, source_xyz, support_z, target_xy=None, min_extension=0.025, label='extend'):
    """Raise a held object to target_z keeping the current orientation exactly, then lift_retained."""
    point = finite_vector(grasp_point(arm)[0], 3, 'grasp point')
    quaternion = ee_quaternion(arm)
    xy = point[:2] if target_xy is None else finite_vector(target_xy, 2, 'target_xy')
    target = [float(xy[0]), float(xy[1]), float(target_z)]
    out = {'status': 'insufficient_extension', 'target': target, 'retention': RETENTION_BASIS}
    if target[2] - float(point[2]) < float(min_extension):
        return out
    reach = check_reach(target, quaternion=quaternion, frame='grasp', arms=(arm,))[arm]
    if reach.get('reachable') is not True:
        out.update(status='reach_unconfirmed', reachable=reach.get('reachable'))
        return out
    mark = unique_label(label + '_start')
    checkpoint(mark, 'mark')
    moved = move_to(arm, target, quaternion=quaternion, frame='grasp', grip=0, on_stall='return',
                    label=unique_label(label))
    out['stages'] = {'extend': stage_brief(moved)}
    if moved.get('status') != 'tracking_reached':
        out['status'] = 'extend_failed_holding' if moved.get('status') != 'dropped' else 'extend_dropped'
        return out
    checkpoint(unique_label(label + '_retained'), 'lift_retained', arm=arm, before=mark,
               source=[float(v) for v in source_xyz], support_z=float(support_z))
    out['status'] = 'extended_unverified'
    return out


def move_stages(arm, stages, *, frame='grasp', path='line', translation_step=None, rotation_step=None,
                pose_tolerance=0.008, retention=None, max_opening_drop=0.25, reserve_native=None, label='stages'):
    """Ordered posture/carry stages: preflight all, then each move plus a pose checkpoint.

    stages: [{'xyz', 'quaternion' | 'yaw', 'pitch'[, 'roll']}]; no orientation keeps the current quaternion.
    retention={'source_xyz', 'support_z'} (holding): mark first, lift_retained after, opening-drop test.
    """
    if frame not in ('grasp', 'ee') or not 0 < float(pose_tolerance) <= 0.1:
        raise ValueError("frame must be 'grasp' or 'ee' and pose_tolerance in (0, 0.1]")
    current = ee_quaternion(arm)
    plan = [(finite_vector(s['xyz'], 3, 'stage xyz').tolist(), stage_orientation(s, current)) for s in stages]
    if not plan:
        raise ValueError('at least one stage required')
    holding = '_holding' if retention is not None else ''
    checks = []
    for index, (xyz, orientation) in enumerate(plan):
        reach = check_reach(xyz, frame=frame, arms=(arm,), **orientation)[arm]
        checks.append(reach.get('reachable'))
        if reach.get('reachable') is not True:
            return {'status': 'reach_unconfirmed' + holding, 'stage': index, 'checks': checks, 'stages': {}}
    extra = reserve_option(reserve_native)
    if translation_step is not None:
        extra['translation_step'] = float(translation_step)
    if rotation_step is not None:
        extra['rotation_step'] = float(rotation_step)
    out = {'status': 'stages_reached', 'stages': {}}
    mark = None
    if retention is not None:
        out['opening_before'] = round(finger_opening(arm), 4)
        mark = unique_label(label + '_start')
        checkpoint(mark, 'mark')
    for index, (xyz, orientation) in enumerate(plan):
        moved = move_to(arm, xyz, frame=frame, path=path, on_stall='return',
                        label=unique_label(label + '_' + str(index)), **orientation, **extra)
        out['stages'][str(index)] = stage_brief(moved)
        if moved.get('status') != 'tracking_reached':
            out['status'] = 'stage_' + str(index) + '_failed' + holding
            return out
        checkpoint(unique_label(label + '_pose'), 'pose', arm=arm, xyz=xyz, frame=frame,
                   tolerance=float(pose_tolerance))
    if retention is not None:
        checkpoint(unique_label(label + '_retained'), 'lift_retained', arm=arm, before=mark,
                   source=[float(v) for v in retention['source_xyz']], support_z=float(retention['support_z']))
        out.update(opening_after=round(finger_opening(arm), 4), retention=RETENTION_BASIS)
        if out['opening_after'] < out['opening_before'] * (1.0 - float(max_opening_drop)):
            out['status'] = 'retention_changed'
    return out


def place_staged(arm, xyz, *, yaw=None, pitch=None, roll=None, quaternion=None, period=None, clearance=0.05,
                 carry_z=None, waypoints=(), retreat=0.06, max_release_error_m=None, open_on_blocked=True,
                 open_steps=6, retention=None, reserve_native=None, label='place'):
    """Raise, (waypoints), carry, precise lower, release guard, open, retreat - each stage checked.

    xyz: grasp point at release. Orientation: quaternion, or yaw/pitch/roll (missing pitch = current pitch),
    else the CURRENT flange quaternion (no implicit pitch 90). period with yaw: yaw + k*period, least joint travel.
    The raise keeps the current orientation; waypoints are visited at the target orientation before the carry.
    The retreat rises from the actual lowered point to max(xyz z, actual z) + retreat.
    """
    target = [float(v) for v in finite_vector(xyz, 3, 'xyz')]
    if clearance < 0 or retreat <= 0:
        raise ValueError('nonnegative clearance and positive retreat required')
    point, current_yaw = grasp_point(arm)
    point = finite_vector(point, 3, 'grasp point')
    held_quaternion = ee_quaternion(arm)
    level = max(target[2] + float(clearance), float(point[2])) if carry_z is None else float(carry_z)
    if level < target[2]:
        raise ValueError('carry_z must not be below the release point')
    via = [finite_vector(w, 3, 'waypoint').tolist() for w in waypoints]
    route_points = via + [[target[0], target[1], level], target, [target[0], target[1], target[2] + retreat]]
    out = {'status': 'route_not_confirmed_holding', 'release_xyz': target, 'yaw': None, 'stages': {},
           'retention': RETENTION_BASIS}
    if quaternion is not None or (yaw is None and pitch is None and roll is None):
        chosen = [float(v) for v in finite_vector(held_quaternion if quaternion is None else quaternion, 4, 'q')]
        route = preflight_route(arm, route_points, quaternion=chosen)
        orientation = {'quaternion': chosen}
    else:
        base = float(current_yaw) if yaw is None else float(yaw)
        tilt = float(current_pitch(arm)) if pitch is None else float(pitch)
        twist = 0.0 if roll is None else float(roll)
        yaws = [wrap_degrees(base)]
        if yaw is not None and period:
            yaws = [wrap_degrees(base + k * float(period)) for k in range(max(1, int(round(360.0 / float(period)))))]
        route = preflight_route(arm, route_points, yaws=yaws, pitch=tilt, roll=twist)
        orientation = {'yaw': route['yaw'], 'pitch': tilt, 'roll': twist}
        out['yaw'] = route['yaw']
    raise_point = [float(point[0]), float(point[1]), level]
    raise_route = preflight_route(arm, [raise_point], quaternion=held_quaternion)
    out['route'] = {'status': route['status'], 'raise': raise_route['status'],
                    'joint_travel_deg': route.get('joint_travel_deg')}
    if route['status'] != 'reachable' or raise_route['status'] != 'reachable':
        out['route']['checks'] = raise_route['checks'] + route['checks']
        return out
    extra = reserve_option(reserve_native)
    motions = [('raise', raise_point, {'quaternion': held_quaternion})]
    motions += [('waypoint_' + str(i), w, orientation) for i, w in enumerate(via)]
    motions += [('carry', [target[0], target[1], level], orientation)]
    mark = None
    if retention is not None:
        mark = unique_label(label + '_start')
        checkpoint(mark, 'mark')
    for name, goal, options in motions:
        moved = move_to(arm, goal, frame='grasp', grip=0, on_stall='return', label=unique_label(label + '_' + name),
                        **options, **extra)
        out['stages'][name] = stage_brief(moved)
        if moved.get('status') != 'tracking_reached':
            out['status'] = name + ('_dropped' if moved.get('status') == 'dropped' else '_failed_holding')
            return out
    if retention is not None:
        checkpoint(unique_label(label + '_retained'), 'lift_retained', arm=arm, before=mark,
                   source=[float(v) for v in retention['source_xyz']], support_z=float(retention['support_z']))
    lowered = move_to(arm, target, frame='grasp', grip=0, precision=True, stop_on_contact=True, on_stall='return',
                      label=unique_label(label + '_lower'), **orientation, **extra)
    out['stages']['lower'] = stage_brief(lowered)
    if lowered.get('status') not in ('tracking_reached', 'blocked'):
        out['status'] = 'lower_dropped' if lowered.get('status') == 'dropped' else 'lower_failed_holding'
        return out
    actual = lowered.get('actual_xyz')
    actual = finite_vector(grasp_point(arm)[0] if actual is None else actual, 3, 'actual_xyz')
    error = math.hypot(float(actual[0]) - target[0], float(actual[1]) - target[1])
    out['release_error_m'] = round(error, 4)
    if max_release_error_m is not None and error > float(max_release_error_m):
        out['status'] = 'release_withheld_holding'
        return out
    if lowered.get('status') == 'blocked' and not open_on_blocked:
        out['status'] = 'contact_unverified_holding'
        return out
    opened = set_gripper(arm, 1, settle_steps=whole_count(open_steps, 'open_steps', 1),
                         label=unique_label(label + '_open'), **extra)
    out['stages']['open'] = stage_brief(opened)
    top = max(target[2], float(actual[2])) + float(retreat)
    back = move_to(arm, [float(actual[0]), float(actual[1]), top], frame='grasp', grip=1, on_stall='return',
                   label=unique_label(label + '_retreat'), **orientation, **extra)
    out['stages']['retreat'] = stage_brief(back)
    out['status'] = 'released_unverified' if back.get('status') == 'tracking_reached' else 'released_retreat_failed'
    return out


def transfer_object(arm, source_pose, target_xy, target_support_z, *, source_support_z=None, turn_deg=0.0,
                    measure_held_text=None, gap=0.003, clearance=0.05, retreat=0.06, proven=False,
                    label='transfer'):
    """pick_verified -> (measure_held) -> release_target -> place_staged at the pick's yaw + turn_deg and pitch.

    proven=False stops after the pick (and the zero-cost measurement and geometry) for an image check; then
    continue with place_staged(arm, result['release']['xyz'], yaw=result['release_yaw'], pitch=...).
    proven=True runs the whole chain: use it only for a grasp and route already verified in this scene.
    """
    support = (float(source_pose['top_z']) - float(source_pose['height_m'])
               if source_support_z is None else float(source_support_z))
    picked = pick_verified(arm, source_pose, support_z=support, label=label + '_pick')
    out = {'status': picked['status'], 'pick': picked, 'retention': RETENTION_BASIS}
    if picked['status'] != 'lifted_unverified':
        return out
    below = below_grasp_from_pick(picked, source_pose=source_pose, source_support_z=source_support_z)
    offset = (0.0, 0.0)
    if measure_held_text is not None:
        held = measure_held(arm, measure_held_text)
        out['held'] = {k: held.get(k) for k in ('status', 'offset_xy', 'offset_m', 'top_above_grasp_m', 'camera')}
        if held['status'] != 'measured':
            out['status'] = 'measure_failed_holding'
            return out
        offset = held['offset_xy']
    release = release_target(target_xy, target_support_z, below, offset_xy=offset, turn_deg=turn_deg, gap=gap)
    out.update(release=release, below_grasp=round(below, 4), release_yaw=wrap_degrees(picked['yaw'] + turn_deg))
    if not proven:
        out['status'] = 'lifted_unverified'
        return out
    placed = place_staged(arm, release['xyz'], yaw=out['release_yaw'], pitch=picked['pitch'], clearance=clearance,
                          retreat=retreat, label=label + '_place')
    out.update(status=placed['status'], place=placed)
    return out
