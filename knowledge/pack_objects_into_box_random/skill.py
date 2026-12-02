"""Task skill code for pack_objects_into_box_random: preloaded after the shared library into every program; see SKILL.md §4."""


# ==== pack_from_stage

def pack_from_stage(arm, pose, release_xy, support_z, source_heading_deg,
                    target_heading_deg, waypoints, pick_yaw=None,
                    clearance=0.10, retreat=0.11, label='pack'):
    """Pick a freshly measured staged part and release it; visual verification remains external."""
    checkpoint(label + '_before', 'mark')
    grasp = pick(arm, pose, yaw=pick_yaw, label=label + '_pick')
    if grasp['status'] != 'lifted':
        return {'status': 'pick_failed', 'pick': grasp}
    checkpoint(label + '_held', 'lift_retained', arm=arm,
               before=label + '_before', source=pose['center_xyz'], support_z=TABLE_Z)
    yaw = release_yaw(grasp['yaw'], source_heading_deg, target_heading_deg, period=360)
    moves = []
    for point in waypoints:
        result = move_to(arm, point, yaw=yaw, pitch=90, frame='grasp',
                         path='line', label=label + '_carry', on_stall='return')
        moves.append(result)
        if result['status'] != 'tracking_reached':
            return {'status': 'carry_failed', 'pick': grasp, 'moves': moves}
    bottom = grasp['grasp_z'] - (pose['top_z'] - pose['height_m'])
    target = [release_xy[0], release_xy[1], support_z + bottom + 0.003]
    result = place(arm, target, yaw=yaw, clearance=clearance,
                   retreat=retreat, label=label + '_place')
    return {'status': 'released_unverified' if result['status'] == 'released' else 'place_failed',
            'pick': grasp, 'moves': moves, 'place': result,
            'bottom_below_grasp_m': bottom, 'release_xyz': target, 'release_yaw': yaw}
