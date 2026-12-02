"""Task skill code for general_pickup: preloaded after the shared library into every program; see SKILL.md §4."""


# ==== pickup_lift

def extend_pickup_lift(arm, target_z, yaw, pitch, source_xyz, support_z,
                       label='pickup_final', target_xy=None):
    """Extend a visually verified hold; all coordinates are current world metres."""
    point, current_yaw = grasp_point(arm)
    xy = point[:2] if target_xy is None else target_xy
    target = [xy[0], xy[1], target_z]
    if target_z - point[2] < 0.025:
        return {'status': 'insufficient_extension', 'target': target}
    reach = check_reach(target, yaw=yaw, pitch=pitch, arms=(arm,))
    if reach[arm]['reachable'] != True:
        return {'status': 'reach_unconfirmed', 'reach': reach, 'target': target}
    checkpoint('extension_start', 'mark')
    result = move_to(arm, target, yaw=yaw, pitch=pitch, frame='grasp',
                     grip=0.0, label=label, on_stall='return')
    if result['status'] == 'episode_over':
        return {'status': 'episode_over', 'motion': result}
    if result['status'] != 'tracking_reached':
        return {'status': 'extension_failed', 'motion': result}
    checkpoint('extension_retained', 'lift_retained', arm=arm,
               before='extension_start', source=source_xyz, support_z=support_z)
    return {'status': 'extension_retained', 'motion': result,
            'verification': 'Measure target-origin rise; retention alone is not success.'}


# ==== pickup_view

def recover_pickup_view(arm, view, label='pickup_view_joint'):
    """Retry a checked, clear, empty-gripper view pose once via a joint path."""
    pose = view['move']['requested_pose']
    return move_to(arm, pose[:3], quaternion=pose[3:], frame='ee',
                   path='joint', label=label, on_stall='return')
