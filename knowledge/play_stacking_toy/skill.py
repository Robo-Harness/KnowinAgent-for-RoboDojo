"""Task skill code for play_stacking_toy: preloaded after the shared library into every program; see SKILL.md §4."""

import numpy as np


# ==== bore_alignment

"""Measured hole compensation. Include shared/geometry.py and §4 wrist_ring first."""


def bore_grow(seed, allowed):
    """Four-connected flood fill without wrapping image boundaries; moves nothing."""
    region = np.asarray(seed, dtype=bool) & allowed
    for index in range(allowed.size):
        grown = region.copy()
        grown[1:, :] |= region[:-1, :]
        grown[:-1, :] |= region[1:, :]
        grown[:, 1:] |= region[:, :-1]
        grown[:, :-1] |= region[:, 1:]
        grown &= allowed
        if np.array_equal(grown, region):
            return grown
        region = grown
    return region


def bore_pixel(observation, camera, color, min_area=40, roi=None,
               expected_pixel=None, max_distance=110, ambiguity_margin=15):
    """Color aperture candidate in native pixels; verify it against the image."""
    im = np.asarray(observation['vision'][camera]['color'], dtype=float)
    if im.ndim != 3 or im.shape[2] < 3 or not np.all(np.isfinite(im)):
        return {'status': 'invalid_image'}
    height, width = im.shape[:2]
    bounds = [0, 0, width, height] if roi is None else [int(value) for value in roi]
    if len(bounds) != 4:
        return {'status': 'invalid_roi'}
    x0, y0, x1, y1 = bounds
    if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
        return {'status': 'invalid_roi'}
    rgb = im[y0:y1, x0:x1, :3]
    if float(np.max(rgb)) <= 1:
        rgb = rgb*255
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    if color == 'purple':
        mask = (r > 55) & (b > 85) & (b > r*1.08) & (g < r*.75)
    elif color == 'yellow':
        mask = (r > 100) & (g > 90) & (g > r*.75) & (b < g*.60)
    elif color == 'orange':
        mask = (r > 150) & (g > 45) & (r > g*1.6) & (r > b*1.8)
    elif color == 'blue':
        mask = (b > 130) & (b > r*1.4) & (b > g*1.2)
    else:
        return {'status': 'unsupported_color'}
    free = ~mask
    border = np.zeros(free.shape, dtype=bool)
    border[0, :] = True
    border[-1, :] = True
    border[:, 0] = True
    border[:, -1] = True
    remaining = free & ~bore_grow(border, free)
    expected = np.asarray([width/2, height/2] if expected_pixel is None else expected_pixel)
    candidates = []
    while np.any(remaining):
        start = np.argwhere(remaining)[0]
        seed = np.zeros(remaining.shape, dtype=bool)
        seed[start[0], start[1]] = True
        component = bore_grow(seed, remaining)
        points = np.argwhere(component)
        if len(points) >= min_area:
            v, u = np.mean(points, axis=0)
            pixel = [float(u+x0), float(v+y0)]
            candidates.append({'pixel': pixel, 'area': int(len(points)),
                               'distance': float(np.linalg.norm(np.asarray(pixel)-expected))})
        remaining &= ~component
    if not candidates:
        return {'status': 'no_enclosed_bore'}
    candidates.sort(key=lambda item: item['distance'])
    if candidates[0]['distance'] > max_distance:
        return {'status': 'bore_off_center', 'candidates': candidates}
    if len(candidates) > 1 and candidates[1]['distance']-candidates[0]['distance'] < ambiguity_margin:
        return {'status': 'ambiguous_bore', 'candidates': candidates}
    return {'status': 'measured', 'selected': candidates[0], 'candidates': candidates}


def bore_release_target(grasp_xyz, hole_xyz, peg_xy, support_z, ring_thickness,
                        release_gap=.004, offset_limit=.035):
    """Pure geometry for a flat retained ring; hole_xyz is on its top aperture plane."""
    grasp = np.asarray(grasp_xyz, dtype=float)
    hole = np.asarray(hole_xyz, dtype=float)
    peg = np.asarray(peg_xy, dtype=float)
    if grasp.shape != (3,) or hole.shape != (3,) or peg.shape != (2,):
        return {'status': 'invalid_geometry'}
    values = np.concatenate([grasp, hole, peg, [support_z, ring_thickness, release_gap, offset_limit]])
    if not np.all(np.isfinite(values)) or ring_thickness <= 0 or release_gap < 0 or offset_limit <= 0:
        return {'status': 'invalid_geometry'}
    offset = hole-grasp
    if np.linalg.norm(offset[:2]) > offset_limit or abs(offset[2]) > offset_limit:
        return {'status': 'held_offset_uncertain', 'offset': offset.tolist()}
    release = [float(peg[0]-offset[0]), float(peg[1]-offset[1]),
               float(support_z+ring_thickness-offset[2]+release_gap)]
    return {'status': 'target_measured', 'offset': offset.tolist(), 'release_xyz': release}


def place_measured_bore(arm, hole_xyz, peg_xy, support_z, ring_thickness,
                        held_geometry_verified=False, label='bore', release_gap=.004,
                        clearance=.065, retreat=.06):
    """No rotation after measuring the held hole; returns released_unverified only."""
    if not held_geometry_verified:
        return {'status': 'held_geometry_needs_verification'}
    gp, yaw = grasp_point(arm)
    target = bore_release_target(gp, hole_xyz, peg_xy, support_z, ring_thickness, release_gap)
    if target['status'] != 'target_measured':
        return target
    reach = check_reach(target['release_xyz'], yaw=yaw, arms=(arm,))
    if reach[arm]['reachable'] is not True:
        return {'status': 'release_reach_uncertain', 'reach': reach, 'target': target}
    placed = place(arm, target['release_xyz'], clearance=clearance,
                   retreat=retreat, label=label+'_seat')
    target['status'] = 'released_unverified' if placed['status']=='released' else 'place_failed'
    retreat_result = placed.get('retreat', {})
    if placed['status'] == 'released' and retreat_result and retreat_result.get('status') != 'tracking_reached':
        target['status'] = 'retreat_failed'
    target['place'] = placed
    return target


def bore_corrected_place(arm, text, color, peg_xy, support_z, ring_thickness,
                         held_geometry_verified=False, label='bore', release_gap=.004,
                         roi=None, expected_pixel=None, clearance=.065, retreat=.06):
    """Use held-instance top height only when the flat aperture plane is reliable."""
    if not held_geometry_verified:
        return {'status': 'held_geometry_needs_verification'}
    camera = 'cam_'+arm+'_wrist'
    measurement = locate(text, camera=arm+'_wrist', max_objects=4)
    if measurement['status'] != 'located' or not measurement.get('objects'):
        return {'status': 'held_ring_not_found', 'measurement': measurement}
    gp, yaw = grasp_point(arm)
    held = min(measurement['objects'], key=lambda obj: abs(obj['object_pose']['top_z']-gp[2]))
    top = held['object_pose']['top_z']
    if abs(top-gp[2]) > .035:
        return {'status': 'held_height_uncertain', 'top_z': top}
    obs = get_observation()
    bore = bore_pixel(obs, camera, color, roi=roi, expected_pixel=expected_pixel)
    if bore['status'] != 'measured':
        return bore
    hole = rgb_plane_point(obs, camera, bore['selected']['pixel'], top)
    result = place_measured_bore(arm, hole, peg_xy, support_z, ring_thickness,
                                 held_geometry_verified=True, label=label, release_gap=release_gap,
                                 clearance=clearance, retreat=retreat)
    result['bore'] = bore
    return result


def bore_ring_cycle(arm, text, color, source_hint, peg_xy, support_z, hover_z,
                    source_support_z, ring_thickness, proven_cycle=False,
                    label='ring', max_objects=4, target_heading=None, period=180,
                    source_xyz=None, lift=.10, roi=None, expected_pixel=None,
                    pick_yaw=None, source_view_height=None, source_view_yaw=0,
                    clearance=.065, retreat=.06, release_gap=.004):
    """One submission after motion/geometry are proven; initially stop at held hover."""
    held = acquire_ring(arm, text, source_hint, [peg_xy[0], peg_xy[1], hover_z],
                        source_support_z, target_heading=target_heading, period=period,
                        label=label, max_objects=max_objects, source_xyz=source_xyz, lift=lift,
                        pick_yaw=pick_yaw, source_view_height=source_view_height,
                        source_view_yaw=source_view_yaw)
    if held['status'] != 'held_at_hover':
        return held
    if not proven_cycle:
        return {'status': 'held_needs_alignment', 'acquisition': held}
    if ring_thickness is None:
        ring_thickness = held['pose']['top_z']-source_support_z
    placed = bore_corrected_place(arm, text, color, peg_xy, support_z, ring_thickness,
                                  held_geometry_verified=True, label=label,
                                  roi=roi, expected_pixel=expected_pixel,
                                  clearance=clearance, retreat=retreat, release_gap=release_gap)
    placed['acquisition'] = held
    return placed


# ==== local_face

"""Current top-aperture ray intersected with a measured held face; no include-time motion."""


def face_bore_point(observation, camera, pixel, plane, max_tilt_deg=5, min_inliers=.75):
    """Pure geometry; a candidate point is not an insertion-accuracy guarantee."""
    normal = np.asarray(plane.get('normal', []), dtype=float)
    point = np.asarray(plane.get('center_xyz', []), dtype=float)
    uv = np.asarray(pixel, dtype=float)
    inliers = float(plane.get('inlier_ratio', 0))
    if (normal.shape != (3,) or point.shape != (3,) or uv.shape != (2,)
            or not np.all(np.isfinite(normal)) or not np.all(np.isfinite(point))
            or not np.all(np.isfinite(uv)) or not np.isfinite(inliers)):
        return {'status': 'invalid_face_geometry'}
    if (not np.isfinite(max_tilt_deg) or not 0 <= max_tilt_deg < 90
            or not np.isfinite(min_inliers) or not 0 <= min_inliers <= 1):
        return {'status': 'invalid_thresholds'}
    norm = float(np.linalg.norm(normal))
    if norm < 1e-9:
        return {'status': 'invalid_plane'}
    normal = normal/norm
    tilt = float(np.degrees(np.arccos(np.clip(abs(normal[2]), 0, 1))))
    if tilt > max_tilt_deg or not min_inliers <= inliers <= 1:
        return {'status': 'face_not_verified_flat', 'tilt_deg': tilt}
    cal = observation['camera_calibration'][camera]
    transform = np.asarray(cal['extrinsics_world'], dtype=float)
    intrinsics = np.asarray(cal['intrinsics'], dtype=float)
    if (transform.shape != (4, 4) or intrinsics.shape != (3, 3)
            or not np.all(np.isfinite(transform)) or not np.all(np.isfinite(intrinsics))):
        return {'status': 'invalid_calibration'}
    try:
        camera_ray = np.linalg.solve(intrinsics, np.asarray([uv[0], uv[1], 1.0]))
    except np.linalg.LinAlgError:
        return {'status': 'invalid_calibration'}
    ray = transform[:3, :3] @ camera_ray
    denominator = float(np.dot(normal, ray))
    if abs(denominator) < 1e-8:
        return {'status': 'ray_parallel_to_face'}
    distance = float(np.dot(normal, point-transform[:3, 3]))/denominator
    if not np.isfinite(distance) or distance <= 0:
        return {'status': 'face_behind_camera'}
    hole = transform[:3, 3]+distance*ray
    return {'status': 'measured', 'xyz': hole.tolist(), 'tilt_deg': tilt,
            'plane_ref': plane.get('ref')}


def place_face_bore(arm, pixel, plane, peg_xy, support_z, thickness,
                    geometry_verified=False, max_tilt_deg=5, min_inliers=.75,
                    label='face_ring', release_gap=.003, clearance=.025, retreat=.045):
    """Use §4 bore_alignment first; preserve orientation after face measurement."""
    if not geometry_verified:
        return {'status': 'geometry_needs_verification'}
    face = face_bore_point(get_observation(), 'cam_'+arm+'_wrist', pixel, plane,
                           max_tilt_deg=max_tilt_deg, min_inliers=min_inliers)
    if face['status'] != 'measured':
        return face
    result = place_measured_bore(arm, face['xyz'], peg_xy, support_z, thickness,
                                held_geometry_verified=True, label=label,
                                release_gap=release_gap, clearance=clearance, retreat=retreat)
    result['hole_xyz'] = face['xyz']
    result['plane_ref'] = face['plane_ref']
    result['face_tilt_deg'] = face['tilt_deg']
    return result


# ==== ring_stereo

"""Two calibrated views of the same aperture; no motion or shared-library mutation."""


def triangulate_ring_hole(observation, camera_a, pixel_a, camera_b, pixel_b,
                          max_ray_miss=.001, min_ray_angle_deg=5):
    """Return a candidate world point, not an accuracy or seating guarantee."""
    if not np.isfinite(max_ray_miss) or max_ray_miss <= 0 or not np.isfinite(min_ray_angle_deg) or not 0 < min_ray_angle_deg < 90:
        return {'status': 'invalid_thresholds'}
    rays = []
    origins = []
    for camera, pixel in [(camera_a, pixel_a), (camera_b, pixel_b)]:
        cal = observation['camera_calibration'][camera]
        transform = np.asarray(cal['extrinsics_world'], dtype=float)
        intrinsics = np.asarray(cal['intrinsics'], dtype=float)
        point = np.asarray(pixel, dtype=float)
        if point.shape != (2,) or not np.all(np.isfinite(point)):
            return {'status': 'invalid_pixel'}
        if transform.shape != (4, 4) or intrinsics.shape != (3, 3) or not np.all(np.isfinite(transform)) or not np.all(np.isfinite(intrinsics)):
            return {'status': 'invalid_calibration'}
        try:
            camera_ray = np.linalg.solve(intrinsics, np.asarray([point[0], point[1], 1.0]))
        except np.linalg.LinAlgError:
            return {'status': 'invalid_calibration'}
        ray = transform[:3, :3] @ camera_ray
        norm = float(np.linalg.norm(ray))
        if not np.isfinite(norm) or norm <= 0 or not np.all(np.isfinite(transform)):
            return {'status': 'invalid_calibration'}
        rays.append(ray/norm)
        origins.append(transform[:3, 3])
    cosine = float(np.clip(abs(np.dot(rays[0], rays[1])), 0, 1))
    angle = float(np.degrees(np.arccos(cosine)))
    if angle < min_ray_angle_deg:
        return {'status': 'rays_nearly_parallel', 'ray_angle_deg': angle}
    distances = np.linalg.lstsq(np.stack([rays[0], -rays[1]], axis=1),
                                origins[1]-origins[0], rcond=None)[0]
    if np.any(distances <= 0):
        return {'status': 'intersection_behind_camera'}
    point_a = origins[0]+distances[0]*rays[0]
    point_b = origins[1]+distances[1]*rays[1]
    miss = float(np.linalg.norm(point_a-point_b))
    return {'status': 'measured' if miss <= max_ray_miss else 'ray_disagreement',
            'xyz': ((point_a+point_b)/2).tolist(), 'ray_miss': miss, 'ray_angle_deg': angle}


# ==== stereo_workflow

"""Two-stage, manually verified stereo ring workflow. No include-time motion."""


def prepare_stereo_ring(actor, observer, text, source_hint, hover_xyz,
                        source_support_z, observer_target, observer_view,
                        source_xyz=None, target_heading=None, period=180,
                        lift=.09, observer_distance=.20, label='ring',
                        max_objects=4, source_view_height=None,
                        source_view_yaw=0, pick_yaw=None):
    """Acquire/carry, then expose the bore; inspect both returned camera images."""
    if actor == observer or actor not in ('left', 'right') or observer not in ('left', 'right'):
        return {'status': 'invalid_arm_roles'}
    acquired = acquire_ring(actor, text, source_hint, hover_xyz, source_support_z,
                            source_xyz=source_xyz, target_heading=target_heading,
                            period=period, lift=lift, label=label,
                            max_objects=max_objects, source_view_height=source_view_height,
                            source_view_yaw=source_view_yaw, pick_yaw=pick_yaw)
    if acquired['status'] != 'held_at_hover':
        return {'status': 'acquire_failed', 'acquisition': acquired}
    before, yaw_before = grasp_point(actor)
    viewed = observe(observer, observer_target, view=observer_view,
                     distance_m=observer_distance)
    after, yaw_after = grasp_point(actor)
    shift = float(np.linalg.norm(np.asarray(after)-np.asarray(before)))
    turn = float(abs((yaw_after-yaw_before+180) % 360-180))
    return {'status': 'views_need_verification' if viewed['status']=='tracking_reached'
            else 'observer_failed', 'acquisition': acquired, 'observer': viewed,
            'actor_shift_m': shift, 'actor_yaw_change_deg': turn,
            'actor_camera': 'cam_'+actor+'_wrist',
            'observer_camera': 'cam_'+observer+'_wrist'}


def place_stereo_ring(actor, observer, actor_pixel, observer_pixel,
                      peg_xy, support_z, thickness, observer_origin_ee,
                      geometry_verified=False, max_ray_miss=.0015,
                      release_gap=.003, clearance=.025, retreat=.045,
                      actor_shift_limit=.0015, actor_turn_limit_deg=.5,
                      label='ring'):
    """Fresh manual top-aperture pixels, clear observer, compensate, release."""
    if not geometry_verified:
        return {'status': 'geometry_needs_verification'}
    if actor == observer or actor not in ('left', 'right') or observer not in ('left', 'right'):
        return {'status': 'invalid_arm_roles'}
    observation = get_observation()
    hole = triangulate_ring_hole(observation, 'cam_'+actor+'_wrist', actor_pixel,
                                 'cam_'+observer+'_wrist', observer_pixel,
                                 max_ray_miss=max_ray_miss)
    if hole['status'] != 'measured':
        return {'status': 'stereo_failed', 'hole': hole}
    before, yaw_before = grasp_point(actor)
    clear = move_to(observer, observer_origin_ee[:3],
                    quaternion=observer_origin_ee[3:], frame='ee', path='joint',
                    on_stall='return', label=label+'_observer_clear')
    if clear['status'] != 'tracking_reached':
        return {'status': 'observer_clear_failed', 'clear': clear, 'hole': hole}
    checkpoint(label+'_observer_clear', 'pose', arm=observer,
               xyz=observer_origin_ee[:3], tolerance=.006)
    after, yaw_after = grasp_point(actor)
    shift = float(np.linalg.norm(np.asarray(after)-np.asarray(before)))
    turn = float(abs((yaw_after-yaw_before+180) % 360-180))
    if shift > actor_shift_limit or turn > actor_turn_limit_deg:
        return {'status': 'held_geometry_stale', 'actor_shift_m': shift,
                'actor_yaw_change_deg': turn, 'hole': hole}
    result = place_measured_bore(actor, hole['xyz'], peg_xy, support_z, thickness,
                                 held_geometry_verified=True, release_gap=release_gap,
                                 clearance=clearance, retreat=retreat, label=label)
    retreat_result = result.get('place', {}).get('retreat', {})
    if retreat_result and retreat_result.get('status') != 'tracking_reached':
        return {'status': 'retreat_failed', 'placement': result, 'hole': hole,
                'clear': clear, 'retreat': retreat_result}
    return {'status': result['status'], 'placement': result, 'hole': hole,
            'clear': clear, 'verification': 'inspect release before stacking'}


# ==== wrist_ring

"""Wrist acquisition and the centered-placement fallback. No include-time motion."""


def acquire_ring(arm, text, source_hint, hover_xyz, source_support_z,
                 target_heading=None, period=180, label='ring', max_objects=4,
                 lift=.10, source_xyz=None, source_view_height=None,
                 source_view_yaw=0, pick_yaw=None):
    """Return held_at_hover or a failure; a failed retention checkpoint aborts exec."""
    if source_xyz is None:
        candidates = locate(text, camera='head', max_objects=max_objects)
        if candidates['status'] != 'located' or not candidates.get('objects'):
            return {'status': 'source_not_found', 'measurement': candidates}
        source = min(candidates['objects'], key=lambda obj:
                     np.linalg.norm(np.asarray(obj['xyz'])[:2]-np.asarray(source_hint)[:2]))
    else:
        source = {'xyz': source_xyz}
    if np.linalg.norm(np.asarray(source['xyz'])[:2]-np.asarray(source_hint)[:2]) > .07:
        return {'status': 'intended_source_occluded', 'candidate': source}
    if source_view_height is None:
        view = look_down(arm, source['xyz'], yaw=source_view_yaw)
    else:
        view = look_down(arm, source['xyz'], height=source_view_height, yaw=source_view_yaw)
    if view['status'] != 'tracking_reached' or view['camera_tilt_deg'] > 5:
        return {'status': 'source_view_failed', 'view': view}
    measured = locate(text, camera=view['camera'], max_objects=max_objects)
    if measured['status'] != 'located' or not measured.get('objects'):
        return {'status': 'wrist_source_not_found', 'measurement': measured}
    current = min(measured['objects'], key=lambda obj:
                  np.linalg.norm(np.asarray(obj['xyz'])[:2]-np.asarray(source['xyz'])[:2]))
    if np.linalg.norm(np.asarray(current['xyz'])[:2]-np.asarray(source['xyz'])[:2]) > .04:
        return {'status': 'wrist_instance_mismatch', 'candidate': current}
    pose = current['object_pose']
    closing_yaw = pose['grasp_yaw'] if pick_yaw is None else pick_yaw
    reach = check_reach(pose['center_xyz'], yaw=closing_yaw, arms=(arm,))
    if reach[arm]['reachable'] is not True:
        return {'status': 'source_reach_uncertain', 'reach': reach}
    checkpoint(label+'_before', 'mark')
    if pick_yaw is None:
        grasp = pick(arm, pose, lift=lift, label=label+'_pick')
    else:
        grasp = pick(arm, pose, yaw=pick_yaw, lift=lift, label=label+'_pick')
    if grasp['status'] != 'lifted':
        return {'status': 'pick_failed', 'pick': grasp, 'pose': pose}
    checkpoint(label+'_held', 'lift_retained', arm=arm, before=label+'_before',
               source=pose['center_xyz'], support_z=source_support_z)
    opening_after_lift = float(get_observation()['state'][arm+'_ee_joint_state'][0])
    yaw = grasp['yaw']
    if target_heading is not None:
        yaw = release_yaw(yaw, pose['long_axis_deg'], target_heading, period=period)
    reach = check_reach(hover_xyz, yaw=yaw, arms=(arm,))
    if reach[arm]['reachable'] is not True:
        return {'status': 'hover_reach_uncertain', 'reach': reach,
                'pick': grasp, 'pose': pose, 'yaw': yaw}
    carry = move_to(arm, hover_xyz, yaw=yaw, frame='grasp',
                    on_stall='return', label=label+'_hover')
    if carry['status'] == 'tracking_reached':
        checkpoint(label+'_carried', 'lift_retained', arm=arm, before=label+'_before',
                   source=pose['center_xyz'], support_z=source_support_z)
        opening_after_carry = float(get_observation()['state'][arm+'_ee_joint_state'][0])
        if opening_after_carry < opening_after_lift*.75:
            return {'status': 'carry_retention_changed', 'pose': pose, 'pick': grasp,
                    'carry': carry, 'yaw': yaw, 'opening_after_lift': opening_after_lift,
                    'opening_after_carry': opening_after_carry}
    return {'status': 'held_at_hover' if carry['status']=='tracking_reached' else 'carry_failed',
            'pose': pose, 'pick': grasp, 'carry': carry, 'yaw': yaw,
            'bottom_below_grasp': float(grasp['grasp_z']-source_support_z)}


def centered_ring_cycle(arm, text, source_hint, peg_xy, support_z, hover_z,
                        source_support_z, centered_grasp_proven=False,
                        final_yaw=None, target_heading=None, period=180,
                        label='ring', max_objects=4, release_gap=.003, lift=.10,
                        source_xyz=None, source_view_height=None,
                        source_view_yaw=0, pick_yaw=None):
    """Centered cycles backed by run4 pair/run3 quartet; otherwise stop held."""
    held = acquire_ring(arm, text, source_hint, [peg_xy[0], peg_xy[1], hover_z],
                        source_support_z, target_heading=target_heading,
                        period=period, label=label, max_objects=max_objects, lift=lift,
                        source_xyz=source_xyz, source_view_height=source_view_height,
                        source_view_yaw=source_view_yaw, pick_yaw=pick_yaw)
    if held['status'] != 'held_at_hover':
        return held
    if not centered_grasp_proven:
        return {'status': 'held_needs_alignment', 'acquisition': held}
    release = [float(peg_xy[0]), float(peg_xy[1]),
               float(support_z+held['bottom_below_grasp']+release_gap)]
    result = place(arm, release, yaw=final_yaw,
                   period=period if final_yaw is not None else None,
                   clearance=.07, retreat=.06, label=label+'_seat')
    retreat_result = result.get('retreat', {})
    if result['status'] == 'released' and retreat_result and retreat_result.get('status') != 'tracking_reached':
        return {'status': 'retreat_failed', 'acquisition': held, 'place': result,
                'release_xyz': release}
    return {'status': 'released_unverified' if result['status']=='released' else 'place_failed',
            'acquisition': held, 'place': result, 'release_xyz': release}
