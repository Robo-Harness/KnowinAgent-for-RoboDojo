"""Task skill code for press_by_number: preloaded after the shared library into every program; see SKILL.md §4."""

import math


# ==== button_cycle

"""One tested press_at motion pattern; receipts are not counted-event telemetry."""


def button_cycle(arm, cap_xyz, yaw, name, depth, hover,
                 fingertip_extension, min_tip_descent, reserve_native,
                 endpoint_above_top=None):
    """Supply measured geometry. A non-None endpoint selects the calibrated recipe."""
    if arm not in ('left', 'right') or len(cap_xyz) != 3:
        raise ValueError('Need an arm and a measured world XYZ cap top')
    values = list(cap_xyz) + [yaw, depth, hover, fingertip_extension,
                              min_tip_descent, reserve_native]
    if endpoint_above_top is not None:
        values.append(endpoint_above_top)
    if not all(math.isfinite(float(value)) for value in values):
        raise ValueError('Geometry and budget must be finite')
    if depth < 0 or hover <= 0 or fingertip_extension <= 0 or min_tip_descent <= 0:
        raise ValueError('Invalid stroke or contact-evidence parameters')
    if reserve_native < 1:
        raise ValueError('Reserve must cover this cycle and unfinished work')
    if endpoint_above_top is not None and depth != 0:
        raise ValueError('Calibrated endpoint requires depth=0')

    anchor = list(cap_xyz)
    if endpoint_above_top is not None:
        anchor[2] += endpoint_above_top
    bottom = [anchor[0], anchor[1], anchor[2] - depth]
    clear = [anchor[0], anchor[1], anchor[2] + hover]
    if clear[2] - fingertip_extension <= cap_xyz[2]:
        raise ValueError('Hover must leave the fingertips above the resting cap')
    reach = check_reach(bottom, yaw=yaw, pitch=90, frame='grasp', arms=(arm,))
    if reach[arm]['reachable'] is not True:
        return {'status': 'reach_uncertain', 'event_verified': False, 'reach': reach}
    checkpoint(name + '_budget', 'native_reserve', min_remaining=reserve_native)

    # Close and settle while clear: closing during hover can leave a transient
    # opening which the next move mistakes for a held part and then a drop.
    closure = None
    opening = float(get_observation()['state'][arm + '_ee_joint_state'][0])
    if opening > 0.05:
        closure = set_gripper(arm, 0)
        if closure.get('width', 1.0) > 0.05:
            return {'status': 'empty_close_unconfirmed', 'event_verified': False,
                    'closure': closure}
    motion = press_at(arm, anchor, depth=depth, yaw=yaw, hover=hover, grip=0)
    report = {'status': 'needs_inspection', 'event_verified': False,
              'anchor_xyz': anchor, 'clear_xyz': clear, 'motion': motion,
              'closure': closure}
    push = motion.get('push')
    back = motion.get('back')
    if push is None:
        report['status'] = 'approach_failed_no_push'
        return report
    if back is None or back.get('status') != 'tracking_reached':
        report['status'] = 'release_uncertain'
        return report
    actual_back = back.get('actual_xyz')
    if actual_back is None:
        report['status'] = 'release_uncertain'
        return report
    release_error = math.sqrt(sum((actual_back[index] - clear[index]) ** 2
                                  for index in range(3)))
    report['release_error_m'] = release_error
    if not math.isfinite(release_error) or release_error > 0.005:
        report['status'] = 'release_uncertain'
        return report
    actual_push = push.get('actual_xyz')
    if actual_push is None:
        return report
    descent = cap_xyz[2] - actual_push[2] + fingertip_extension
    report['tip_descent_m'] = descent
    if push.get('status') not in ('tracking_reached', 'blocked'):
        report['status'] = 'push_failed'
        return report
    if not math.isfinite(descent) or descent < min_tip_descent:
        report['status'] = 'compression_uncertain'
        return report
    if endpoint_above_top is not None and push.get('status') != 'tracking_reached':
        return report
    report['status'] = 'cycle_executed_check_cap'
    return report


# ==== return_to_origin

"""The Cartesian origin return used by both successful press_by_number runs."""


def return_to_origin(arm, reset_pose, name):
    """Call only after verified release and a clear retreat; preserve the receipt."""
    if arm not in ('left', 'right') or len(reset_pose) != 7:
        raise ValueError('Need the saved seven-component reset EE pose')
    return move_to(arm, list(reset_pose[:3]), quaternion=list(reset_pose[3:]),
                   frame='ee', grip=1, label=name)
