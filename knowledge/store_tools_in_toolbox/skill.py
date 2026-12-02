"""Task skill code for store_tools_in_toolbox: preloaded after the shared library into every program; see SKILL.md §4."""


# ==== supported_slide

"""Constant-orientation supported thin-tool relocation; no motion at import."""


def supported_slide(arm, waypoints_xy, support_z, contact_z, translation_step=0.015,
                    height_tolerance=0.003, min_opening=0.04, reserve_native=None,
                    label='supported_slide'):
    """World metres. Caller verifies flat grip, actual support and full swept footprint.
    contact_z is the freshly measured grasp height that preserves support.
    Never releases. Success still requires a fresh whole-tool/support image.
    """
    out = {'status': 'invalid_input', 'stages': [], 'calls': 0}
    if arm not in ('left', 'right') or not waypoints_xy:
        return out
    if not (0 < translation_step <= 0.03 and 0 < height_tolerance <= 0.005):
        return out
    if not (math.isfinite(float(support_z)) and math.isfinite(float(contact_z))
            and float(support_z) < float(contact_z)):
        return out
    route = []
    for point in waypoints_xy:
        if len(point) != 2 or not all(math.isfinite(float(v)) for v in point):
            return out
        route.append([float(point[0]), float(point[1]), float(contact_z)])
    observation = get_observation()
    point, yaw = grasp_point(arm)
    opening = float(observation['state'][arm + '_ee_joint_state'][0])
    out['opening_before'] = opening
    if opening <= float(min_opening):
        out['status'] = 'no_measured_hold'
        return out
    if abs(float(point[2]) - float(contact_z)) > float(height_tolerance):
        out['status'] = 'contact_height_mismatch'
        return out
    quaternion = list(observation['state'][arm + '_ee_pose'][3:])
    for target in route:
        reach = check_reach(target, quaternion=quaternion, frame='grasp', arms=(arm,))[arm]
        if reach.get('reachable') is not True:
            out.update(status='route_unconfirmed', reach=reach)
            return out
    for index, target in enumerate(route):
        moved = move_to(arm, target, quaternion=quaternion, frame='grasp', path='line',
                        translation_step=float(translation_step), on_stall='return',
                        reserve_native=reserve_native, label=label + '_' + str(index))
        out['stages'].append(moved)
        out['calls'] += int(moved.get('calls', 0))
        if moved.get('status') != 'tracking_reached':
            out['status'] = 'motion_failed'
            return out
        opening = float(get_observation()['state'][arm + '_ee_joint_state'][0])
        if opening <= float(min_opening):
            out.update(status='hold_lost', opening_after=opening)
            return out
    out.update(status='supported_route_unverified', opening_after=opening,
               note='Re-measure complete tool and support before release or lift.')
    return out


# ==== thin_tool

def pick_thin_tool(arm, grasp_pose, yaw, lift_z, support_z, fingertip_clearance=0.001,
                   max_deepen=0.003, min_opening=0.04, label='thin_tool'):
    """Library pick, bounded deeper reclose, slow lift; inspect orientation afterward."""
    out = {'status': 'not_started', 'stages': {}}
    inferred_support = float(grasp_pose['top_z']) - float(grasp_pose['height_m'])
    out['inferred_support_z'] = inferred_support
    if abs(inferred_support - float(support_z)) > 0.003:
        out['status'] = 'inconsistent_support_geometry'
        return out
    picked = pick(arm, grasp_pose, yaw=yaw, lift=0, label=label)
    out['pick'] = picked
    if picked.get('status') != 'lifted':
        out['status'] = 'contact_pick_failed'
        return out
    current = list(grasp_point(arm)[0])
    safe_z = float(support_z) + FINGERTIP_BEYOND_GRASP_M + float(fingertip_clearance)
    target_z = max(safe_z, current[2] - float(max_deepen))
    if target_z > current[2] + 0.001 or float(lift_z) <= current[2]:
        out['status'] = 'invalid_depth_or_lift'
        return out
    set_gripper(arm, 1)
    down = move_to(arm, [current[0], current[1], target_z], yaw=picked['yaw'], pitch=picked['pitch'],
                   frame='grasp', precision=True, stop_on_contact=True, on_stall='return', label=label+'_deepen')
    out['stages']['deepen'] = down
    if down['status'] not in ['tracking_reached', 'blocked']:
        out['status'] = 'deepen_failed'
        return out
    close = set_gripper(arm, 0)
    out['close'] = close
    if close.get('holding') != 'yes':
        out['status'] = 'missed'
        return out
    actual = list(grasp_point(arm)[0])
    up = move_to(arm, [actual[0], actual[1], float(lift_z)], yaw=picked['yaw'], pitch=picked['pitch'],
                 frame='grasp', path='line', translation_step=0.01, on_stall='return', label=label+'_lift')
    out['stages']['lift'] = up
    out['grasp_xyz'] = actual
    out['yaw'] = picked['yaw']
    out['pitch'] = picked['pitch']
    out['opening'] = float(get_observation()['state'][arm + '_ee_joint_state'][0])
    if up['status'] != 'tracking_reached':
        out['status'] = 'lift_failed'
    elif out['opening'] <= float(min_opening):
        out['status'] = 'empty_after_lift'
    else:
        out['status'] = 'held_orientation_unverified'
    return out


# ==== toolbox_transfer

"""Measured guards for toolbox transfers; no motion at import."""


def small_cartesian_turn(arm, target_yaw, pitch=90, max_turn_deg=20, label='small_turn'):
    point, yaw = grasp_point(arm)
    delta = (float(target_yaw) - float(yaw) + 180) % 360 - 180
    if abs(delta) > max_turn_deg:
        return {'status': 'turn_too_large', 'delta_deg': delta}
    reach = check_reach(point, yaw=target_yaw, pitch=pitch, arms=(arm,))[arm]
    if reach['reachable'] is not True:
        return {'status': 'reach_unconfirmed', 'reach': reach}
    before = float(get_observation()['state'][arm + '_ee_joint_state'][0])
    moved = move_to(arm, point, yaw=target_yaw, pitch=pitch, frame='grasp', path='line',
                    rotation_step=0.05, max_steps=14, on_stall='return', label=label)
    after = float(get_observation()['state'][arm + '_ee_joint_state'][0])
    status = moved['status']
    if status == 'tracking_reached':
        status = 'retention_changed' if after < before - 0.03 else 'turned_unverified'
    return {'status': status, 'motion': moved, 'opening_before': before, 'opening_after': after}


def checked_partial_release(arm, region, below_grasp, support_z, footprint_margin,
                            max_drop=0.015, offset_xy=(0, 0), opening=0.70):
    check = release_check(arm, region, below_grasp=below_grasp, support_z=support_z,
                          margin=footprint_margin, max_drop=max_drop, offset_xy=offset_xy)
    if check['status'] != 'ok':
        return {'status': 'release_withheld', 'check': check}
    opened = set_gripper(arm, opening, settle_steps=3)
    return {'status': 'partial_release_unverified', 'check': check, 'open': opened}


def feature_pose(feature_xy, support_z, thickness, length, width, long_axis_deg):
    """Consistent local grasp-feature pose from measured support/thickness; metres/degrees."""
    if min(thickness, length, width) <= 0:
        return {'status': 'invalid_geometry'}
    pose = {'center_xyz': [float(feature_xy[0]), float(feature_xy[1]), float(support_z + thickness / 2)],
            'top_z': float(support_z + thickness), 'height_m': float(thickness),
            'length_m': float(length), 'width_m': float(width),
            'long_axis_deg': float(long_axis_deg), 'grasp_yaw': float(long_axis_deg - 90)}
    return {'status': 'measured_pose', 'object_pose': pose, 'default_grasp_z': grasp_height(pose)}


def tape_contact(arm, target_xyz, yaw, pitch, min_opening=0.04, label='tape_contact'):
    """From an inspected hover, descend without opening; inspect support before release."""
    reach = check_reach(target_xyz, yaw=yaw, pitch=pitch, arms=(arm,))[arm]
    if reach.get('reachable') is not True:
        return {'status': 'reach_unconfirmed', 'reach': reach}
    opening = float(get_observation()['state'][arm + '_ee_joint_state'][0])
    if opening <= float(min_opening):
        return {'status': 'empty_before_contact', 'opening': opening}
    moved = move_to(arm, target_xyz, yaw=yaw, pitch=pitch, frame='grasp',
                    precision=True, stop_on_contact=True, on_stall='return', label=label)
    opening = float(get_observation()['state'][arm + '_ee_joint_state'][0])
    status = moved.get('status')
    if status in ('tracking_reached', 'blocked'):
        status = 'contact_unverified_holding' if opening > float(min_opening) else 'empty_after_contact'
    return {'status': status, 'motion': moved, 'opening': opening,
            'actual_xyz': list(grasp_point(arm)[0])}


def finish_supported_release(arm, retreat_xyz, yaw, pitch, settled_verified,
                             label='supported_release'):
    """Only after a fresh image confirms the partially opened tool is stably supported."""
    if not settled_verified:
        return {'status': 'settling_unverified'}
    reach = check_reach(retreat_xyz, yaw=yaw, pitch=pitch, arms=(arm,))[arm]
    if reach.get('reachable') is not True:
        return {'status': 'retreat_unconfirmed', 'reach': reach}
    opened = set_gripper(arm, 1, settle_steps=4, label=label + '_open')
    moved = move_to(arm, retreat_xyz, yaw=yaw, pitch=pitch, frame='grasp', grip=1,
                    path='line', on_stall='return', label=label + '_retreat')
    status = 'released_unverified' if moved.get('status') == 'tracking_reached' else 'released_retreat_failed'
    return {'status': status, 'open': opened, 'retreat': moved}
