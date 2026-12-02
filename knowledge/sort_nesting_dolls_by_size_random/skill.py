"""Task skill code for sort_nesting_dolls_by_size_random: preloaded after the shared library into every program; see SKILL.md §4."""


# ==== finish_upright_placement

"""Direct-descent recovery for a retained doll already above an acceptable slot."""


def finish_upright_placement(arm, release_z, label, retreat=0.04):
    """Caller must verify current held XY, upright retention and clear descent."""
    start = budget_panel()['native_steps_used']
    current, yaw = grasp_point(arm)
    if release_z > current[2]:
        return {'status': 'not_a_descent', 'native_actions': 0}
    for z in [current[2], release_z, release_z + retreat]:
        xyz = [current[0], current[1], z]
        reach = check_reach(xyz, yaw=yaw, pitch=90, arms=(arm,))[arm]
        if reach['reachable'] is not True:
            return {'status': 'preflight_failed', 'target': xyz,
                    'reach': reach, 'native_actions': 0}
    destination = [current[0], current[1], release_z]
    placed = place(arm, destination, yaw=None, clearance=0,
                   retreat=retreat, label=label)
    return {'status': ('released_unverified' if placed['status'] == 'released'
                       else 'place_failed'),
            'place': placed, 'release_xyz': destination,
            'native_actions': budget_panel()['native_steps_used'] - start}


# ==== upright_transfer

"""Transfer a measured upright doll; no robot actions at include time."""


def transfer_upright_doll(arm, pose, target_xy, support_z, yaw,
                          lift=0.07, clearance=0.05, label='doll', via_xy=None):
    """World metres, yaw degrees. Caller verifies obstacles and every release."""
    start = budget_panel()['native_steps_used']
    source = pose['center_xyz']
    source_bottom = pose['top_z'] - pose['height_m']
    grasp_z = max(pose['top_z'] - min(0.02, pose['height_m'] / 2),
                  source_bottom + FINGERTIP_BEYOND_GRASP_M + 0.003)
    release_z = support_z + grasp_z - source_bottom + 0.003
    carry_z = max(grasp_z + lift, release_z + clearance)
    targets = [
        [source[0], source[1], grasp_z],
        [source[0], source[1], grasp_z + max(lift, 0.05)],
        [target_xy[0], target_xy[1], carry_z],
        [target_xy[0], target_xy[1], release_z],
    ]
    if via_xy is not None:
        targets.append([via_xy[0], via_xy[1], carry_z])
    checks = []
    for xyz in targets:
        reach = check_reach(xyz, yaw=yaw, pitch=90, arms=(arm,))[arm]
        checks.append(reach)
        if reach['reachable'] is not True:
            return {'status': 'preflight_failed', 'target': xyz,
                    'checks': checks, 'native_actions': 0}

    checkpoint(label + '_before', 'mark')
    grasp = pick(arm, pose, yaw=yaw, lift=lift, label=label)
    if grasp['status'] != 'lifted':
        return {'status': 'pick_failed', 'pick': grasp,
                'native_actions': budget_panel()['native_steps_used'] - start}
    checkpoint(label + '_held', 'lift_retained', arm=arm,
               before=label + '_before', source=source, support_z=source_bottom)
    if abs(grasp['pitch'] - 90.0) > 1.0:
        return {'status': 'tilted_grasp_stop', 'pick': grasp,
                'native_actions': budget_panel()['native_steps_used'] - start}

    release_z = support_z + grasp['grasp_z'] - source_bottom + 0.003
    if via_xy is not None:
        transit = move_to(arm, [via_xy[0], via_xy[1], carry_z],
                          yaw=grasp['yaw'], pitch=90, frame='grasp',
                          on_stall='return', label=label + '_via')
        if transit['status'] != 'tracking_reached':
            return {'status': 'transit_failed', 'transit': transit, 'pick': grasp,
                    'release_xyz': [target_xy[0], target_xy[1], release_z],
                    'native_actions': budget_panel()['native_steps_used'] - start}
    placed = place(arm, [target_xy[0], target_xy[1], release_z],
                   yaw=grasp['yaw'], clearance=clearance, label=label)
    return {'status': ('released_unverified' if placed['status'] == 'released'
                       else 'place_failed'),
            'pick': grasp, 'place': placed,
            'release_xyz': [target_xy[0], target_xy[1], release_z],
            'native_actions': budget_panel()['native_steps_used'] - start}
