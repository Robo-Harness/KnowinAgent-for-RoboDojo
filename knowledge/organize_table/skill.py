"""Task skill code for organize_table: preloaded after the shared library into every program; see SKILL.md §4."""


# ==== clock_axis

"""Directed clock-axis measurements and candidate attitudes; no robot actions."""


def clock_quaternion_product(first, second):
    """Hamilton product in the runtime's wxyz convention."""
    a, b, c, d = first
    e, f, g, h = second
    return np.array([a*e-b*f-c*g-d*h, a*f+b*e+c*h-d*g,
                     a*g-b*h+c*e+d*f, a*h+b*g-c*f+d*e])


def clock_axis(point_6, point_12):
    """Use calibrated world points on the dial's printed 6 and 12, not hands."""
    six = np.asarray(point_6, dtype=float)
    twelve = np.asarray(point_12, dtype=float)
    if (six.shape != (3,) or twelve.shape != (3,)
            or not np.all(np.isfinite(six)) or not np.all(np.isfinite(twelve))):
        return {'status': 'invalid_landmarks'}
    delta = twelve - six
    length = float(np.linalg.norm(delta))
    if length < .000001:
        return {'status': 'degenerate_axis'}
    axis = delta / length
    tilt = math.degrees(math.acos(float(np.clip(axis[2], -1.0, 1.0))))
    return {'status': 'axis_measured_unverified', 'up_axis': axis.tolist(),
            'tilt_deg': tilt, 'within_15_deg': tilt <= 15.0}


def clock_upright_candidates(point_6, point_12, grasp_quaternion,
                             spins=(0, 90, -90, 180)):
    """World-rotate a rigid attachment's directed 6->12 axis to +Z.

    Quaternion is wxyz. Candidates are NOT
    reach/path/retention checked. Refuse the ambiguous antiparallel case.
    """
    measured = clock_axis(point_6, point_12)
    if measured['status'] != 'axis_measured_unverified':
        return measured
    q = np.asarray(grasp_quaternion, dtype=float)
    if q.shape != (4,) or not np.all(np.isfinite(q)) or np.linalg.norm(q) < .000001:
        return {'status': 'invalid_quaternion'}
    q = q / np.linalg.norm(q)
    up = np.asarray(measured['up_axis'], dtype=float)
    turn = np.array([1.0 + up[2], up[1], -up[0], 0.0])
    if np.linalg.norm(turn) < .000001:
        return {'status': 'antiparallel_replan', 'measurement': measured}
    turn = turn / np.linalg.norm(turn)
    candidates = []
    for spin in spins:
        if not math.isfinite(float(spin)):
            return {'status': 'invalid_spin'}
        half = math.radians(float(spin)) / 2.0
        yaw = [math.cos(half), 0.0, 0.0, math.sin(half)]
        attitude = clock_quaternion_product(yaw, clock_quaternion_product(turn, q))
        attitude = attitude / np.linalg.norm(attitude)
        candidates.append({'spin_deg': float(spin), 'quaternion': attitude.tolist()})
    return {'status': 'candidates_unverified', 'measurement': measured,
            'candidates': candidates}


# ==== ellipse_boundary

"""Level oval-base measurement extracted from a successful organize_table run."""


def ellipse_boundary_fit(observation, samples, plane_z, *, radii_bounds=None,
                         max_rms=.004, max_condition=1000000):
    """Fit world XY from (camera_key, native_pixel) pairs on one level oval rim.

    Needs shared/geometry.py: rgb_plane_point. No robot actions. Bounds, when
    supplied, are ((minor_min, minor_max), (major_min, major_max)) in metres.
    A fit is still unverified: independently check rim identity, plane, broad
    arc coverage, dimensions and height sensitivity before using its centre.
    """
    if len(samples) < 6 or not math.isfinite(float(plane_z)):
        return {'status': 'invalid_inputs'}
    try:
        points = np.asarray([rgb_plane_point(observation, camera, pixel, plane_z)[:2]
                             for camera, pixel in samples], dtype=float)
    except (ValueError, RuntimeError, KeyError, TypeError) as error:
        return {'status': 'invalid_rays', 'reason': str(error)}
    if points.shape != (len(samples), 2) or not np.all(np.isfinite(points)):
        return {'status': 'invalid_rays'}
    base = np.mean(points, axis=0)
    scale = float(np.max(np.linalg.norm(points - base, axis=1)))
    if scale < .000001:
        return {'status': 'degenerate_fit'}
    xy = (points - base) / scale
    x, y = xy[:, 0], xy[:, 1]
    design = np.column_stack([x*x, x*y, y*y, x, y])
    try:
        coef, residual, rank, singular = np.linalg.lstsq(design, np.ones(len(points)), rcond=None)
        condition = float(singular[0] / singular[-1]) if singular[-1] > 0 else float('inf')
        if rank < 5 or condition > max_condition:
            return {'status': 'degenerate_fit', 'condition': condition}
        matrix = np.array([[coef[0], coef[1]/2], [coef[1]/2, coef[2]]])
        center = -.5 * np.linalg.solve(matrix, coef[3:])
        values = np.linalg.eigvalsh(matrix)
        level = float(1 + center @ matrix @ center)
        if min(values) <= 0 or level <= 0:
            return {'status': 'invalid_conic'}
        radii = np.sqrt(level / values) * scale
        delta = xy - center
        error = np.sum((delta @ matrix) * delta, axis=1) / level - 1
        rms = float(np.sqrt(np.mean(error**2)) * min(radii) / 2)
    except np.linalg.LinAlgError:
        return {'status': 'degenerate_fit'}
    result = {'status': 'ellipse_unverified', 'center_xy': (base + scale*center).tolist(),
              'radii_m': radii.tolist(), 'radial_rms_m': rms,
              'plane_z': float(plane_z), 'points': len(points), 'condition': condition}
    if rms > max_rms:
        result['status'] = 'poor_fit'
    elif radii_bounds is not None:
        bounds = np.asarray(radii_bounds, dtype=float)
        if (bounds.shape != (2, 2) or not np.all(np.isfinite(bounds))
                or np.any(bounds[:, 0] <= 0) or np.any(bounds[:, 1] < bounds[:, 0])):
            result['status'] = 'invalid_bounds'
        elif np.any(np.sort(radii) < bounds[:, 0]) or np.any(np.sort(radii) > bounds[:, 1]):
            result['status'] = 'radii_outside_bounds'
    return result


# ==== keyboard_contact

def keyboard_contact_targets(contact_points, measured_center_xy, target_center_xy,
                             max_correction_m=.08):
    """Pure correction from recorded contact poses and a fresh board centre.

    contact_points maps arm names to grasp XYZ at the END OF THE STROKE,
    before backoff. All positions are world metres. No motion is performed.
    """
    current = np.asarray(measured_center_xy, dtype=float)
    target = np.asarray(target_center_xy, dtype=float)
    if (current.shape != (2,) or target.shape != (2,)
            or not np.all(np.isfinite(current)) or not np.all(np.isfinite(target))
            or not math.isfinite(float(max_correction_m)) or max_correction_m <= 0
            or not contact_points):
        return {'status': 'invalid_inputs'}
    delta = target - current
    distance = float(np.linalg.norm(delta))
    endpoints = {}
    for arm, point in contact_points.items():
        value = np.asarray(point, dtype=float)
        if arm not in ('left', 'right') or value.shape != (3,) or not np.all(np.isfinite(value)):
            return {'status': 'invalid_inputs'}
        endpoints[arm] = (value + np.r_[delta, 0.0]).tolist()
    if distance > max_correction_m:
        return {'status': 'replan_required', 'remaining_xy': delta.tolist(),
                'distance_m': distance}
    return {'status': 'targets_unverified', 'targets': endpoints,
            'remaining_xy': delta.tolist(), 'distance_m': distance}


# ==== keyboard_pair

def keyboard_pair(left_start, right_start, displacement_xy, clear_points,
                  yaw=0.0, hover=.06, backoff=.035, reserve_native=40):
    """Two symmetric pushers. All contact/clearance geometry is caller-measured."""
    starts = {'left': np.asarray(left_start, dtype=float),
              'right': np.asarray(right_start, dtype=float)}
    shift = np.asarray([displacement_xy[0], displacement_xy[1], 0.0], dtype=float)
    distance = float(np.linalg.norm(shift))
    if distance < .001:
        return {'status': 'invalid_stroke'}
    ends = {a: starts[a] + shift for a in starts}
    retreats = {a: ends[a] - shift / distance * backoff for a in starts}
    for arm in starts:
        pts = [starts[arm] + [0, 0, hover], starts[arm], ends[arm],
               retreats[arm], clear_points[arm]]
        route = choose_arm(pts, arms=[arm], yaws=[yaw], pitch=90)
        if route['status'] != 'reachable':
            return {'status': 'reach_refused', 'arm': arm, 'route': route}
    both(left={'command': 0}, right={'command': 0})
    stages = [('hover', {a: starts[a] + [0, 0, hover] for a in starts}),
              ('lower', starts)]
    for name, points in stages:
        commands = {}
        for arm in starts:
            commands[arm] = dict(xyz=points[arm].tolist(), yaw=yaw, pitch=90,
                                 frame='grasp', label='keyboard_' + name,
                                 precision=name == 'lower', stop_on_contact=name == 'lower',
                                 on_stall='return', reserve_native=reserve_native)
        result = both(left=commands['left'], right=commands['right'])
        if any(result[a]['status'] != 'tracking_reached' for a in starts):
            return {'status': name + '_failed', 'result': result}
    pushed = paired_push(left_start, right_start, displacement_xy, left_yaw=yaw,
                         right_yaw=yaw, step_m=.008, reserve_native=reserve_native,
                         label='keyboard_pair')
    if pushed['status'] != 'stroke_complete':
        return {'status': 'push_failed', 'result': pushed}
    commands = {a: dict(xyz=retreats[a].tolist(), yaw=yaw, pitch=90, frame='grasp',
                        on_stall='return', reserve_native=reserve_native) for a in starts}
    separated = both(left=commands['left'], right=commands['right'])
    if any(separated[a]['status'] != 'tracking_reached' for a in starts):
        return {'status': 'separation_failed', 'result': separated}
    commands = {a: dict(xyz=clear_points[a], yaw=yaw, pitch=90, frame='grasp', grip=1,
                        on_stall='return', reserve_native=reserve_native) for a in starts}
    cleared = both(left=commands['left'], right=commands['right'])
    return {'status': 'pushed_unverified' if all(cleared[a]['status'] == 'tracking_reached'
                                               for a in starts) else 'clear_failed',
            'push': pushed, 'clear': cleared}


# ==== organize_mouse

def organize_mouse(source_pose, pad_center_xy, source_support_z, pad_support_z,
                   turn_deg=0.0, arms=None, label='mouse'):
    """Transfer a mouse; caller supplies measured geometry and model-axis heading."""
    gz = grasp_height(source_pose)
    source = [source_pose['center_xyz'][0], source_pose['center_xyz'][1], gz]
    target = [float(pad_center_xy[0]), float(pad_center_xy[1]),
              float(pad_support_z) + gz - float(source_support_z) + .002]
    stages = [source, [source[0], source[1], gz + .06],
              {'xyz': [target[0], target[1], target[2] + .06], 'yaw_offset': turn_deg},
              {'xyz': target, 'yaw_offset': turn_deg}]
    route = choose_arm(stages, arms=arms,
                       yaws=[source_pose['grasp_yaw'], source_pose['grasp_yaw'] + 180])
    out = {'status': 'reach_refused', 'route': route}
    if route['status'] != 'reachable':
        return out
    arm = route['arm']
    picked = pick(arm, source_pose, yaw=route['yaw'], label=label + '_pick')
    out.update(arm=arm, pick=picked)
    if picked['status'] != 'lifted':
        out['status'] = 'pick_failed'
        return out
    target[2] = float(pad_support_z) + picked['grasp_z'] - float(source_support_z) + .002
    placed = place(arm, target, yaw=picked['yaw'] + float(turn_deg),
                   max_drop_m=.015, label=label + '_place')
    out.update(place=placed, target=target,
               status='released_unverified' if placed['status'] == 'released' else 'place_failed')
    return out


# ==== organize_table

"""Guarded components for organize_table. No motion occurs when this file is included."""


def tilted_supported_pick(arm, idle_arm, grasp_xyz, carry_stages, *, yaws, pitches=(45, 30, 0),
                          approach=0.05, opening=1.0, lift=0.04, hold_ticks=3):
    """Pinch a supported upright object at a measured accessible face, preserving the chosen pitch.

    idle_arm MUST be empty, idle and clear. This uses the library's guarded receiver approach;
    the idle giver is opened and has zero requested retreat. carry_stages must include release.
    A returned held_unverified still requires an independent image of the entire retained object.
    """
    before = budget_panel()['native_steps_used']
    point = np.asarray(grasp_xyz, dtype=float)
    if point.shape != (3,) or arm == idle_arm:
        return {'status': 'invalid_inputs'}
    candidates = []
    for pitch in pitches:
        for yaw in yaws:
            angle = math.radians(yaw)
            tilt = math.radians(pitch)
            axis = np.array([-math.sin(angle) * math.cos(tilt),
                             math.cos(angle) * math.cos(tilt), -math.sin(tilt)])
            pre = point - float(approach) * axis
            high = point + np.array([0.0, 0.0, float(lift)])
            stages = [pre.tolist(), point.tolist(), high.tolist()] + list(carry_stages)
            choice = choose_arm(stages, arms=[arm], yaws=[yaw], pitch=pitch)
            if choice['status'] == 'reachable':
                candidates.append({'yaw': yaw, 'pitch': pitch,
                                   'travel': choice['joint_travel_deg']})
    if not candidates:
        return {'status': 'route_unreachable', 'native_actions': 0}
    candidate = min(candidates, key=lambda item: item['travel'])
    grasp = handover(idle_arm, arm, point.tolist(), yaw=candidate['yaw'], pitch=candidate['pitch'],
                     approach=approach, opening=opening, retreat=0)
    result = {'status': grasp['status'], 'arm': arm, 'grasp': grasp, 'choice': candidate}
    if grasp['status'] == 'handed_over':
        actual = grasp_point(arm)[0]
        result['grasp_before_hold'] = actual.tolist()
        hold = hold_test(arm, lift=lift, hold_ticks=hold_ticks)
        result['hold'] = hold
        result['status'] = 'held_unverified' if hold['status'] == 'held' else hold['status']
    result['native_actions'] = budget_panel()['native_steps_used'] - before
    return result


def checked_supported_release(arm, region, *, below_grasp, support_z, offset_xy=(0, 0),
                              max_drop=0.015, margin=0.003, retreat=0.05):
    """Release only from an already aligned, contact-checked pose with a measured held-object offset.

    The caller must confirm support, uprightness, receiver identity and full object clearance in images.
    This does not descend or infer offsets from a floating object's table-referenced bounding box.
    """
    check = release_check(arm, region, below_grasp=below_grasp, support_z=support_z,
                          offset_xy=offset_xy, max_drop=max_drop, margin=margin)
    if check['status'] != 'ok':
        return {'status': 'release_withheld', 'check': check, 'native_actions': 0}
    checkpoint('supported_release_inside', check['status'] == 'ok')
    before = budget_panel()['native_steps_used']
    point, yaw = grasp_point(arm)
    placed = place(arm, point.tolist(), yaw=yaw, clearance=0, retreat=retreat, label='place')
    return {'status': placed['status'], 'check': check, 'place': placed,
            'native_actions': budget_panel()['native_steps_used'] - before}


# ==== rim_geometry

def rim_geometry(observation, camera, rim_pixels, plane_z, expected_radius=None,
                 radius_tolerance=.005, max_rms=.003):
    """Fit a visible circular rim from native-resolution pixels and a measured plane."""
    if len(rim_pixels) < 5:
        return {'status': 'insufficient_points'}
    try:
        points = np.asarray([rgb_plane_point(observation, camera, p, plane_z)[:2]
                             for p in rim_pixels], dtype=float)
    except (ValueError, RuntimeError, KeyError, TypeError) as error:
        return {'status': 'invalid_rays', 'reason': str(error)}
    if not np.all(np.isfinite(points)):
        return {'status': 'invalid_rays'}
    matrix = np.column_stack([2 * points[:, 0], 2 * points[:, 1], np.ones(len(points))])
    fitted, residual, rank, singular = np.linalg.lstsq(matrix, np.sum(points * points, axis=1), rcond=None)
    radius_squared = float(fitted[2] + np.sum(fitted[:2] * fitted[:2]))
    if rank < 3 or radius_squared <= 0:
        return {'status': 'degenerate_fit'}
    radius = float(np.sqrt(radius_squared))
    rms = float(np.sqrt(np.mean((np.linalg.norm(points - fitted[:2], axis=1) - radius) ** 2)))
    out = {'status': 'fit_unverified', 'center_xy': fitted[:2].tolist(),
           'radius_m': radius, 'rms_m': rms, 'plane_z': float(plane_z)}
    if rms > max_rms:
        out['status'] = 'poor_fit'
    elif expected_radius is not None and abs(radius - expected_radius) > radius_tolerance:
        out['status'] = 'radius_changed'
    return out


# ==== stereo_level_rim

def stereo_level_rim(observation, camera_a, pixels_a, camera_b, pixels_b,
                     z_bounds, radius_range, z_step=.001, max_rms=.003,
                     max_center_error=.008, max_radius_error=.006):
    """Infer a level circular rim from simultaneous calibrated views; never moves."""
    if (len(pixels_a) < 5 or len(pixels_b) < 5 or z_step <= 0
            or z_bounds[1] <= z_bounds[0] or radius_range[0] <= 0
            or radius_range[1] <= radius_range[0]):
        return {'status': 'invalid_inputs'}
    count = int(math.ceil((z_bounds[1] - z_bounds[0]) / z_step)) + 1
    rows = []
    for z in np.linspace(z_bounds[0], z_bounds[1], count):
        a = rim_geometry(observation, camera_a, pixels_a, float(z), max_rms=max_rms)
        b = rim_geometry(observation, camera_b, pixels_b, float(z), max_rms=max_rms)
        if a['status'] != 'fit_unverified' or b['status'] != 'fit_unverified':
            continue
        center_error = float(np.linalg.norm(np.array(a['center_xy']) - np.array(b['center_xy'])))
        radius_error = abs(a['radius_m'] - b['radius_m'])
        rows.append({'plane_z': float(z), 'a': a, 'b': b,
                     'center_error_m': center_error, 'radius_error_m': radius_error,
                     'cost': center_error + radius_error})
    if not rows:
        return {'status': 'no_consistent_fits'}
    best = min(rows, key=lambda row: row['cost'])
    best['center_xy'] = np.mean([best['a']['center_xy'], best['b']['center_xy']], axis=0).tolist()
    best['radius_m'] = .5 * (best['a']['radius_m'] + best['b']['radius_m'])
    best['status'] = 'measured_unverified'
    if best['plane_z'] <= z_bounds[0] + z_step / 2 or best['plane_z'] >= z_bounds[1] - z_step / 2:
        best['status'] = 'height_bound_hit'
    elif not radius_range[0] <= best['radius_m'] <= radius_range[1]:
        best['status'] = 'radius_outside_range'
    elif best['center_error_m'] > max_center_error or best['radius_error_m'] > max_radius_error:
        best['status'] = 'views_disagree'
    return best


# ==== supported_push

def supported_push(arm, start_xyz, displacement_xy, *, yaw, pitch,
                   hover=.08, step_m=.004, reserve_native=40):
    """One low, closed-pusher approach/stroke. Stop for an image before continuing.

    Caller measures a level, unobstructed corridor and an outside-overhang start,
    verifies an upright supported base, and preflights the eventual withdrawal.
    First stage the wrist outside the WHOLE body silhouette; this helper does
    not make a safe transit from an overhead view or a previous contact.
    The free arm must be clear. No release, clearance or completion is inferred.
    """
    # Shallow pot and broad rock-base contacts have completed demonstrations.
    # A vertical pusher tipped the pot; pitch alone does not validate other bases.
    if not math.isfinite(float(pitch)) or abs(float(pitch) - 30.0) > 0.001:
        return {'status': 'contact_attitude_unproved', 'native_actions': 0}
    start = np.asarray(start_xyz, dtype=float)
    delta = np.asarray(displacement_xy, dtype=float)
    if (start.shape != (3,) or delta.shape != (2,)
            or not np.all(np.isfinite(start)) or not np.all(np.isfinite(delta))
            or not .001 <= float(np.linalg.norm(delta)) <= .07 + 1e-12
            or not 0 < step_m <= .004 or not 0 < hover <= .15):
        return {'status': 'invalid_geometry'}
    end = start + np.array([delta[0], delta[1], 0.0])
    high = start + np.array([0.0, 0.0, hover])
    route = choose_arm([high.tolist(), start.tolist(), end.tolist()],
                       arms=[arm], yaws=[yaw], pitch=pitch)
    if route['status'] != 'reachable':
        return {'status': 'reach_refused', 'route': route}
    set_gripper(arm, 0)
    out = {'status': 'unverified', 'stages': {}}
    for name, point, options in [
            ('hover', high, {}),
            ('lower', start, {'precision': True, 'stop_on_contact': True}),
            ('stroke', end, {'path': 'line', 'translation_step': step_m})]:
        result = move_to(arm, point.tolist(), yaw=yaw, pitch=pitch, frame='grasp',
                         on_stall='return', reserve_native=reserve_native,
                         label='figure_' + name, **options)
        out['stages'][name] = result
        if result['status'] != 'tracking_reached':
            out['status'] = name + '_failed'
            return out
    out['status'] = 'pushed_unverified'
    return out


def continue_supported_push(arm, correction_xy, *, yaw, pitch,
                            max_stroke=.07, step_m=.004, reserve_native=40):
    """Continue from actual contact, only after a fresh rim/uprightness image.

    correction_xy is measured stand centre minus current base centre. Caller
    confirms that the previous pusher contact and whole-object corridor remain
    valid. A turn needing a new contact requires re-approach instead.
    """
    if not math.isfinite(float(pitch)) or abs(float(pitch) - 30.0) > 0.001:
        return {'status': 'contact_attitude_unproved', 'native_actions': 0}
    delta = np.asarray(correction_xy, dtype=float)
    if (delta.shape != (2,) or not np.all(np.isfinite(delta))
            or not 0 < max_stroke <= .07 or not 0 < step_m <= .004):
        return {'status': 'invalid_geometry'}
    distance = float(np.linalg.norm(delta))
    if distance < .001:
        return {'status': 'no_stroke_verify_placement'}
    stroke = delta * min(1.0, max_stroke / distance)
    point = np.asarray(grasp_point(arm)[0], dtype=float)
    target = point + np.array([stroke[0], stroke[1], 0.0])
    reach = check_reach(target.tolist(), yaw=yaw, pitch=pitch,
                        frame='grasp', arms=[arm])[arm]
    if reach.get('reachable') is not True:
        return {'status': 'reach_refused', 'reach': reach}
    result = move_to(arm, target.tolist(), yaw=yaw, pitch=pitch, frame='grasp',
                     path='line', translation_step=step_m, on_stall='return',
                     reserve_native=reserve_native, label='figure_stroke')
    return {'status': 'pushed_unverified' if result['status'] == 'tracking_reached'
            else 'stroke_failed', 'motion': result, 'stroke_xy': stroke.tolist()}


def push_line_check(base_xy, grasp_xy, direction_xy, max_lateral_m=.010):
    """Pure check of a measured low pusher line; does not certify contact or support."""
    base = np.asarray(base_xy, dtype=float)
    grasp = np.asarray(grasp_xy, dtype=float)
    direction = np.asarray(direction_xy, dtype=float)
    if (base.shape != (2,) or grasp.shape != (2,) or direction.shape != (2,)
            or not np.all(np.isfinite(base)) or not np.all(np.isfinite(grasp))
            or not np.all(np.isfinite(direction)) or np.linalg.norm(direction) < 1e-9
            or not math.isfinite(float(max_lateral_m)) or max_lateral_m <= 0):
        return {'status': 'invalid_inputs'}
    direction = direction / np.linalg.norm(direction)
    delta = base - grasp
    lateral = float(delta @ np.array([-direction[1], direction[0]]))
    forward = float(delta @ direction)
    status = 'line_unverified'
    if forward <= 0:
        status = 'wrong_side'
    elif abs(lateral) > max_lateral_m:
        status = 'off_center'
    return {'status': status, 'lateral_m': lateral, 'forward_m': forward}
