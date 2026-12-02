"""Task skill code for build_tower: preloaded after the shared library into every program; see SKILL.md §4."""


# ==== tower_geometry

"""Measured tower geometry; metres and degrees, no robot actions."""


def tower_table_grasp_z(support_z, fingertip_extension_m, tip_clearance=0.004):
    """Known tabletop only; remeasure support and calibrate finger extension."""
    if fingertip_extension_m < 0 or tip_clearance < 0:
        raise ValueError('Fingertip extension and clearance must be nonnegative.')
    return float(support_z + fingertip_extension_m + tip_clearance)


def tower_roof_axes(ridge_heading):
    """Observed green prism, original face down; ridge is not model X."""
    return {'model_x_heading': float(ridge_heading + 90.0),
            'pick_yaw': float(ridge_heading + 180.0)}


def tower_axis_error(heading_a, heading_b):
    """Unsigned axis disagreement in degrees, modulo 180."""
    return abs(float((heading_a - heading_b + 90.0) % 180.0 - 90.0))


# ==== tower_transfer

"""Upright pick/verify/place stages adapted from successful blind validation."""


def tower_pick(arm, pose, source_bottom_z, yaw=None, grasp_z=None,
               hover=0.05, lift=0.10, label='tower'):
    """Assign the returned receipt before verification so recovery retains context."""
    if arm not in ('left', 'right') or hover <= 0 or lift <= 0:
        raise ValueError('Invalid arm or vertical clearance.')
    if source_bottom_z >= pose['top_z']:
        raise ValueError('Remeasure source support and top.')
    options = {'hover': hover, 'lift': lift, 'label': label + '_pick'}
    if yaw is not None:
        options['yaw'] = float(yaw)
    if grasp_z is not None:
        if not source_bottom_z < grasp_z <= pose['top_z']:
            raise ValueError('Requested grasp must lie between bottom and top.')
        options['depth'] = float(pose['top_z'] - grasp_z)
    result = pick(arm, pose, **options)
    result['tower_context'] = {
        'arm': arm, 'source_bottom_z': float(source_bottom_z),
        'source_heading': float(pose['long_axis_deg']),
        'verified': False, 'label': label}
    return result


def tower_verify_pick(result, expected_xyz=None, min_rise=0.025,
                      min_opening=0.05, max_opening=0.95):
    """Measured post-lift grip/rise plus typed pose check; inspect ambiguous picks."""
    context = result['tower_context']
    context['verified'] = False
    if min_rise <= 0 or not 0 <= min_opening < max_opening <= 1:
        raise ValueError('Invalid retention thresholds.')
    xyz, yaw = grasp_point(context['arm'])
    state = get_observation()['state']
    opening = float(state[context['arm'] + '_ee_joint_state'][0])
    rise = float(xyz[2] - result['grasp_z'])
    if not (result.get('status') == 'lifted'
            and min_opening < opening < max_opening and rise >= min_rise):
        raise RuntimeError('Retention unestablished: inspect object, grip and lift.')
    expected = result.get('lift', {}).get('actual_xyz') if expected_xyz is None else expected_xyz
    if expected is None or len(expected) != 3:
        raise ValueError('Need recorded lift pose or a reached recovery waypoint.')
    checkpoint(context['label'] + '_lift_pose', 'pose', arm=context['arm'],
               xyz=list(expected), frame='grasp', tolerance=0.01)
    context['verified'] = True
    return True


def tower_place(result, target_xy, landing_z, target_heading,
                source_heading=None, gap=0.003, clearance=0.07,
                retreat=0.04, label='tower_place', reserve_steps=60):
    """Place a verified held piece using its measured bottom-to-grasp offset."""
    context = result['tower_context']
    if not context['verified']:
        raise RuntimeError('Pick not verified; inspect before placing.')
    if len(target_xy) != 2 or gap < 0 or clearance <= 0 or retreat <= 0 or reserve_steps < 0:
        raise ValueError('Invalid placement geometry or reserve.')
    offset = result['grasp_z'] - context['source_bottom_z']
    if offset <= 0:
        raise ValueError('Remeasure source bottom-to-grasp offset.')
    checkpoint(label + '_reserve', 'native_reserve', min_remaining=reserve_steps)
    heading = context['source_heading'] if source_heading is None else source_heading
    yaw = release_yaw(result['yaw'], heading, target_heading, period=180)
    placed = place(context['arm'],
                   [float(target_xy[0]), float(target_xy[1]), float(landing_z + offset + gap)],
                   yaw=yaw, period=180, clearance=clearance, retreat=retreat, label=label)
    if placed.get('status') == 'released':
        context['verified'] = False
        subgoal_done(label)
    return placed
