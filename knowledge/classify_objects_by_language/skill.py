"""Task skill code for classify_objects_by_language: preloaded after the shared library into every program; see SKILL.md §4."""

import math
import numpy as np


# ==== fixed_pitch_pick

def fixed_pitch_pick(arm, pose, yaw, pitch, grasp_z, *, support_z,
                     hover_clearance=0.05, lift=0.04,
                     translation_step=0.012, label='fixed_pick'):
    """Pick at a route-compatible pitch; preserve the attained lift quaternion."""
    x, y = pose['center_xyz'][:2]
    points = [[x, y, grasp_z + hover_clearance],
              [x, y, grasp_z], [x, y, grasp_z + lift]]
    checks = [check_reach(p, yaw=yaw, pitch=pitch, frame='grasp',
                          arms=(arm,))[arm] for p in points]
    if not all(c['reachable'] is True for c in checks):
        return {'status': 'unconfirmed_reach', 'checks': checks}
    set_gripper(arm, 1, label=label + '_open')
    hover = move_to(arm, points[0], yaw=yaw, pitch=pitch, frame='grasp',
                    label=label + '_hover', max_steps=15, on_stall='return')
    if hover['status'] != 'tracking_reached':
        return {'status': 'hover_failed', 'move': hover}
    checkpoint(label + '_hover_pose', 'pose', arm=arm, xyz=points[0],
               frame='grasp', tolerance=0.006)
    descent = move_to(arm, points[1], yaw=yaw, pitch=pitch, frame='grasp',
                      path='line', precision=True, stop_on_contact=True,
                      label=label + '_descend', on_stall='return')
    if descent['status'] != 'tracking_reached':
        return {'status': 'descent_incomplete', 'move': descent}
    close = set_gripper(arm, 0, label=label + '_close')
    if close['holding'] != 'yes':
        return {'status': 'missed', 'close': close}
    checkpoint(label + '_mark', 'mark')
    quaternion = list(get_observation()['state'][arm + '_ee_pose'][3:])
    lifted = move_to(arm, points[2], quaternion=quaternion, frame='grasp',
                     path='line', translation_step=translation_step,
                     label=label + '_lift', on_stall='return')
    if lifted['status'] != 'tracking_reached':
        return {'status': 'lift_incomplete', 'move': lifted,
                'quaternion': quaternion}
    checkpoint(label + '_held', 'lift_retained', arm=arm,
               before=label + '_mark', source=pose['center_xyz'],
               support_z=support_z)
    return {'status': 'lifted', 'quaternion': quaternion,
            'grasp_z': grasp_z, 'close': close, 'lift': lifted}


# ==== sort_transfer

def sort_transfer(arm, pose, expected_source_xy, destination_grasp_xyz, *,
                  support_z, grasp_yaw=None, clearance=0.02, retreat=0.02,
                  source_tolerance=0.04, label='sort'):
    """Vertical watch transfer; caller verifies identity, route and release."""
    source_error = float(np.linalg.norm(np.asarray(pose['center_xyz'][:2]) -
                                       np.asarray(expected_source_xy)))
    if source_error > source_tolerance:
        return {'status': 'source_mismatch', 'source_error_m': source_error}
    picked = pick(arm, pose, yaw=grasp_yaw, lift=0.03, label=label)
    if picked['status'] != 'lifted':
        return {'status': 'pick_failed', 'pick': picked}
    checkpoint(label + '_mark', 'mark')
    gp, yaw = grasp_point(arm)
    lifted = move_to(arm, [gp[0], gp[1], gp[2] + 0.03], frame='grasp',
                     label=label + '_verify', on_stall='return')
    if lifted['status'] != 'tracking_reached':
        return {'status': 'verification_move_failed', 'pick': picked,
                'move': lifted}
    checkpoint(label + '_held', 'lift_retained', arm=arm,
               before=label + '_mark', source=pose['center_xyz'],
               support_z=support_z)
    placed = place(arm, destination_grasp_xyz, yaw=picked['yaw'], period=180,
                   clearance=clearance, retreat=retreat, label=label + '_place')
    status = 'released_unverified' if placed['status'] == 'released' else placed['status']
    return {'status': status, 'pick': picked, 'place': placed,
            'source_error_m': source_error}


# ==== tilted_basket_deposit

def tilted_basket_deposit(arm, preparation_xyz, release_xyz, retreat_xyz,
                          yaw=None, pitch=None, *, support_z,
                          label='deposit', quaternion=None,
                          translation_step=None, path=None):
    """Deposit an already retained object with an explicit, checked orientation."""
    stages = [('prepare', preparation_xyz), ('release_pose', release_xyz),
              ('retreat', retreat_xyz)]
    if quaternion is None and (yaw is None or pitch is None):
        return {'status': 'orientation_required'}
    orientation = ({'quaternion': quaternion} if quaternion is not None
                   else {'yaw': yaw, 'pitch': pitch})
    route = {} if path is None else {'path': path}
    checks = {}
    for name, xyz in stages:
        checks[name] = check_reach(xyz, frame='grasp', arms=(arm,),
                                   **orientation)[arm]
        if checks[name]['reachable'] is not True:
            return {'status': 'unconfirmed_reach', 'stage': name,
                    'checks': checks}
    results = {'checks': checks}
    initial_xyz, initial_yaw = grasp_point(arm)
    checkpoint(label + '_retention_start', 'mark')
    for name, xyz in stages[:2]:
        result = move_to(arm, xyz, frame='grasp',
                         translation_step=translation_step,
                         label=label + '_' + name, on_stall='return',
                         **orientation, **route)
        results[name] = result
        if result['status'] != 'tracking_reached':
            return {'status': 'motion_failed', 'stage': name,
                    'results': results}
    checkpoint(label + '_pose', 'pose', arm=arm, xyz=release_xyz,
               frame='grasp', tolerance=0.006)
    checkpoint(label + '_retained', 'lift_retained', arm=arm,
               before=label + '_retention_start', source=initial_xyz,
               support_z=support_z)
    results['open'] = set_gripper(arm, 1, label=label + '_open')
    results['retreat'] = move_to(arm, retreat_xyz, frame='grasp',
                                label=label + '_retreat',
                                on_stall='return', **orientation, **route)
    status = ('released_unverified'
              if results['retreat']['status'] == 'tracking_reached'
              else 'released_retreat_failed')
    return {'status': status, 'results': results}


# ==== wrist_pick

def wrist_pick(arm, target_pose, text, *, support_z, depth=None,
               yaw_offset=0, label='wrist_pick', view_yaw=None,
               source_tolerance=0.06):
    """Remeasure a complete source from the wrist, then perform a guarded pick."""
    set_gripper(arm, 1)
    target = list(target_pose['center_xyz'])
    target[2] = target_pose['top_z']
    camera_yaw = target_pose['grasp_yaw'] + yaw_offset if view_yaw is None else view_yaw
    view = look_down(arm, target, yaw=camera_yaw)
    if view['status'] != 'tracking_reached':
        return {'status': 'view_failed', 'view': view}
    measured = locate(text, camera=view['camera'], max_objects=5)
    objects = measured.get('objects', [])
    if not objects:
        return {'status': 'not_found', 'view': view, 'measurement': measured}
    nearest = min(objects, key=lambda o: sum(
        (o['object_pose']['center_xyz'][i] - target[i]) ** 2 for i in [0, 1]))
    pose = nearest['object_pose']
    distance = math.sqrt(sum((pose['center_xyz'][i] - target[i]) ** 2
                             for i in [0, 1]))
    if (distance > source_tolerance
            or pose['length_m'] < 0.7 * target_pose['length_m']
            or pose['length_m'] > 1.4 * target_pose['length_m']
            or pose['width_m'] > 1.6 * target_pose['width_m']):
        return {'status': 'measurement_mismatch', 'pose': pose,
                'distance_m': distance, 'view': view}
    checkpoint(label + '_before', 'mark')
    result = pick(arm, pose, yaw=pose['grasp_yaw'] + yaw_offset,
                  depth=depth, label=label)
    if result['status'] != 'lifted':
        return {'status': result['status'], 'pick': result,
                'pose': pose, 'view': view}
    checkpoint(label + '_held', 'lift_retained', arm=arm,
               before=label + '_before', source=pose['center_xyz'],
               support_z=support_z)
    return {'status': 'lifted', 'pick': result, 'pose': pose, 'view': view}
