"""Task skill code for swap_blocks: preloaded after the shared library into every program; see SKILL.md §4."""

import math


# ==== square_mat_transfer

def square_source_geometry(source_pose, support_pose, depth=0.012,
                           support_xy_tolerance=0.03):
    """Validate a supported square block; no robot actions."""
    pose = source_pose.copy()
    pose['center_xyz'] = list(source_pose['center_xyz'])
    separation = math.dist(pose['center_xyz'][:2], support_pose['center_xyz'][:2])
    height = float(pose['top_z'] - support_pose['top_z'])
    width, length = float(pose['width_m']), float(pose['length_m'])
    if not all(math.isfinite(v) for v in (separation, height, width, length, depth)):
        return {'status': 'invalid_geometry'}
    if separation > support_xy_tolerance:
        return {'status': 'source_support_mismatch', 'xy_distance': separation}
    if min(width, length) <= 0 or max(width, length) / min(width, length) > 1.15:
        return {'status': 'not_square'}
    if not 0 < depth < height <= 0.10:
        return {'status': 'invalid_height_or_depth', 'height_m': height}
    pose['height_m'] = height
    pose['center_xyz'][2] = support_pose['top_z'] + height / 2
    return {'status': 'ready', 'pose': pose, 'height_m': height,
            'grasp_z': pose['top_z'] - depth}


def square_release_geometry(grasp_xyz, held_pose, physical_height,
                            destination_pose, expected_bottom_offset,
                            xy_limit=0.02, offset_tolerance=0.012,
                            release_gap=0.003):
    """Use the held top and saved physical thickness, never suspended height_m."""
    offset = [float(grasp_xyz[i] - held_pose['center_xyz'][i]) for i in range(2)]
    xy_error = math.hypot(*offset)
    bottom_offset = float(grasp_xyz[2] - (held_pose['top_z'] - physical_height))
    if not all(math.isfinite(v) for v in offset + [bottom_offset, expected_bottom_offset]):
        return {'status': 'invalid_held_geometry'}
    if (physical_height <= 0 or xy_error > xy_limit or bottom_offset <= 0
            or abs(bottom_offset - expected_bottom_offset) > offset_tolerance):
        return {'status': 'held_geometry_uncertain', 'xy_error': xy_error,
                'bottom_offset': bottom_offset, 'expected_offset': expected_bottom_offset}
    target = [destination_pose['center_xyz'][0] + offset[0],
              destination_pose['center_xyz'][1] + offset[1],
              destination_pose['top_z'] + bottom_offset + release_gap]
    return {'status': 'ready', 'release_xyz': target, 'bottom_offset': bottom_offset,
            'xy_error': xy_error}


def square_route_reach(arm, points, yaw):
    """Check every supplied grasp-frame endpoint; does not certify swept clearance."""
    checks = [check_reach(point, yaw=yaw, pitch=90, frame='grasp', arms=(arm,))[arm]
              for point in points]
    return {'status': 'reachable' if all(c['reachable'] is True for c in checks)
            else 'route_not_confirmed', 'checks': checks, 'points': points}


def place_held_square_on_mat(arm, physical_height, destination_pose, yaw,
                             arrival_z, expected_bottom_offset, label,
                             waypoints=None, held_text='red block', held_pixel=None,
                             reserve_native=80, xy_limit=0.02, offset_tolerance=0.012):
    """Resume a verified retained grasp; never re-pick or press a button."""
    start = budget_panel()['native_steps_used']
    gp, current_yaw = grasp_point(arm)
    yaw_error = abs((float(current_yaw) - float(yaw) + 180) % 360 - 180)
    if yaw_error > 5:
        return {'status': 'heading_changed_remeasure_route', 'yaw_error': yaw_error}
    if held_pixel is None:
        measured = locate(held_text, camera=arm + '_wrist', max_objects=2)
        objects = measured.get('objects', [])
        if not objects:
            return {'status': 'held_not_visible', 'measurement': measured}
        held = min(objects, key=lambda o: math.dist(o['xyz'][:2], gp[:2]))['object_pose']
    else:
        measured = locate(held_text, camera=arm + '_wrist', pixel=held_pixel)
        if measured.get('status') != 'located':
            return {'status': 'held_not_visible', 'measurement': measured}
        held = measured['object_pose']
    geometry = square_release_geometry(gp, held, physical_height, destination_pose,
                                       expected_bottom_offset, xy_limit, offset_tolerance)
    if geometry['status'] != 'ready':
        return geometry
    target = geometry['release_xyz']
    if arrival_z <= target[2]:
        return {'status': 'arrival_below_release', 'geometry': geometry}
    route = [list(point) for point in (waypoints or [])]
    arrival = [target[0], target[1], float(arrival_z)]
    if not route and gp[2] > arrival_z + 0.005:
        return {'status': 'explicit_lower_route_required', 'geometry': geometry}
    reach = square_route_reach(arm, route + [arrival, target], yaw)
    if reach['status'] != 'reachable':
        return {'status': 'release_route_not_confirmed', 'route': reach, 'geometry': geometry}
    checkpoint(label + '_reserve', 'native_reserve', min_remaining=reserve_native)
    stages = []
    if route:
        # Tested staged pattern: inward crossing, then offset-corrected arrival.
        for index, point in enumerate(route + [arrival]):
            result = move_to(arm, point, yaw=yaw, pitch=90, frame='grasp',
                             path='line', label=label + '_route_' + str(index))
            stages.append(result)
            if result['status'] != 'tracking_reached':
                return {'status': 'route_stopped_holding', 'stages': stages,
                        'geometry': geometry,
                        'native_actions': budget_panel()['native_steps_used'] - start}
            checkpoint(label + '_pose_' + str(index), 'pose', arm=arm, xyz=point,
                       frame='grasp', tolerance=0.005)
    placed = place(arm, target, yaw=yaw, clearance=arrival_z - target[2],
                   retreat=arrival_z - target[2], reserve_native=reserve_native,
                   label=label + '_place')
    status = 'released_unverified' if placed['status'] == 'released' else 'place_failed'
    raised = placed.get('raise')
    if status == 'released_unverified' and isinstance(raised, dict):
        if raised.get('status') != 'tracking_reached':
            status = 'released_with_stage_failure'
    return {'status': status, 'place': placed, 'stages': stages, 'held': held,
            'geometry': geometry, 'native_actions': budget_panel()['native_steps_used'] - start}


def square_mat_transfer(arm, source_pose, source_support_pose, destination_pose,
                        yaw, carry_z, label, arrival_z=None, waypoints=None,
                        depth=0.012, reserve_native=80, held_text='red block',
                        held_pixel=None, support_xy_tolerance=0.03):
    """One measured transfer. Caller verifies release before advancing task order."""
    start = budget_panel()['native_steps_used']
    source = square_source_geometry(source_pose, source_support_pose, depth,
                                    support_xy_tolerance)
    if source['status'] != 'ready':
        return source
    pose, gz = source['pose'], source['grasp_z']
    arrival_z = carry_z if arrival_z is None else arrival_z
    if carry_z - gz <= 0.03:
        return {'status': 'lift_too_small_for_scoring'}
    if arrival_z < carry_z - 0.005 and not waypoints:
        return {'status': 'explicit_lower_route_required'}
    expected_offset = gz - source_support_pose['top_z']
    nominal_target = [destination_pose['center_xyz'][0], destination_pose['center_xyz'][1],
                      destination_pose['top_z'] + expected_offset + 0.003]
    if arrival_z <= nominal_target[2]:
        return {'status': 'arrival_below_release'}
    points = [[pose['center_xyz'][0], pose['center_xyz'][1], gz],
              [pose['center_xyz'][0], pose['center_xyz'][1], carry_z]]
    points += [list(point) for point in (waypoints or [])]
    points += [[nominal_target[0], nominal_target[1], arrival_z], nominal_target]
    reach = square_route_reach(arm, points, yaw)
    if reach['status'] != 'reachable':
        return {'status': 'preflight_failed', 'route': reach}
    checkpoint(label + '_reserve', 'native_reserve', min_remaining=reserve_native)
    checkpoint(label + '_before', 'mark')
    picked = pick(arm, pose, yaw=yaw, depth=depth, lift=carry_z - gz,
                  reserve_native=reserve_native, label=label + '_pick')
    if picked['status'] != 'lifted':
        return {'status': 'pick_failed_inspect_grasp', 'pick': picked,
                'source': source, 'native_actions': budget_panel()['native_steps_used'] - start}
    checkpoint(label + '_held', 'lift_retained', arm=arm, before=label + '_before',
               source=pose['center_xyz'], support_z=source_support_pose['top_z'])
    result = place_held_square_on_mat(
        arm, source['height_m'], destination_pose, picked['yaw'], arrival_z,
        picked.get('grasp_z', gz) - source_support_pose['top_z'], label,
        waypoints=waypoints, held_text=held_text, held_pixel=held_pixel,
        reserve_native=reserve_native)
    result['pick'] = picked
    result['source'] = source
    result['native_actions'] = budget_panel()['native_steps_used'] - start
    return result


# ==== swap_finish

def swap_press_once(arm, cap_xyz, press_state, label, contact_offset_z,
                    depth, hover=0.05):
    """One stroke, with an attempt recorded before motion; no automatic retry."""
    if (press_state['pending'] or press_state['attempted'] != press_state['verified']
            or not 0 <= press_state['attempted'] < 3):
        return {'status': 'press_order_unresolved', 'press_state': press_state.copy()}
    contact = [cap_xyz[0], cap_xyz[1], cap_xyz[2] + contact_offset_z]
    press_state['attempted'] += 1
    press_state['pending'] = True
    result = press_at(arm, contact, depth=depth, yaw=0, hover=hover, grip=0)
    return {'status': 'cycle_unverified', 'stroke': press_state['attempted'],
            'label': label, 'press': result}


def swap_return_arm(arm, origin_state, label='swap_return'):
    """After verified release, return a moved arm to its saved reset EE pose."""
    pose = origin_state[arm + '_ee_pose']
    return move_to(arm, pose[:3], quaternion=pose[3:], frame='ee', grip=1, label=label)
