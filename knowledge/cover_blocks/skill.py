"""Task skill code for cover_blocks: preloaded after the shared library into every program; see SKILL.md §4."""

import numpy as np


# ==== cover_transfer

"""Two evidence-backed cover strategies; no actions occur on inclusion."""


def transfer_inverted_cup(arm, cup_pose, target_xy, support_z, yaw=0,
                          lift=0.08, clearance=0.08, label='cup_transfer',
                          max_offset=0.012, cup_text='yellow cup', depth=0.02,
                          release_gap=0.003):
    """Run1 strategy: fresh supported pose, then measured held-XY correction."""
    if cup_pose is None:
        return {'status': 'source_measurement_missing'}
    source = cup_pose['center_xyz']
    grasp_z = grasp_height(cup_pose, depth)
    reach = check_reach([source[0], source[1], grasp_z],
                        yaw=yaw, pitch=90, arms=(arm,))
    if reach[arm]['reachable'] is not True:
        return {'status': 'reach_uncertain', 'reach': reach}
    checkpoint(label+'_before', 'mark')
    grasp = pick(arm, cup_pose, yaw=yaw, depth=depth, lift=lift,
                 label=label+'_pick')
    if grasp['status'] != 'lifted':
        return {'status': 'pick_failed', 'pick': grasp}
    checkpoint(label+'_held', 'lift_retained', arm=arm,
               before=label+'_before', source=source, support_z=support_z)
    camera = 'left_wrist' if arm == 'left' else 'right_wrist'
    held = locate(cup_text, camera=camera)
    if held['status'] != 'located' or held.get('object_pose') is None:
        return {'status': 'held_measurement_missing', 'pick': grasp}
    point, current_yaw = grasp_point(arm)
    offset = np.asarray(held['object_pose']['center_xyz'][:2]) - np.asarray(point[:2])
    if float(np.linalg.norm(offset)) > max_offset:
        return {'status': 'held_offset_uncertain', 'offset_xy': offset.tolist(),
                'pick': grasp}
    source_bottom = cup_pose['top_z'] - cup_pose['height_m']
    release = [target_xy[0]-offset[0], target_xy[1]-offset[1],
               support_z + grasp['grasp_z'] - source_bottom + release_gap]
    reach = check_reach(release, yaw=grasp['yaw'], pitch=90, arms=(arm,))
    if reach[arm]['reachable'] is not True or abs(grasp['pitch']-90) > 1:
        return {'status': 'held_destination_unreachable', 'reach': reach,
                'pick': grasp}
    placed = place(arm, release, yaw=grasp['yaw'], clearance=clearance,
                   label=label+'_place')
    return {'status': placed['status'], 'pick_status': grasp['status'],
            'holding_after_pick': grasp.get('holding'),
            'offset_xy': offset.tolist(), 'release_xyz': release, 'place': placed}


def cover_measured_block(arm, block_text, block_head_xyz, cup_source_xy,
                         view_yaw, support_z, lift_clearance=0.07,
                         release_gap=0.003, label='cover',
                         cup_text='yellow cup', source_match_radius=0.04,
                         reserve_steps=100):
    """Run2 strategy: midpoint wrist view and an already verified centered grasp."""
    view_center = [(block_head_xyz[0]+cup_source_xy[0])/2,
                   (block_head_xyz[1]+cup_source_xy[1])/2, block_head_xyz[2]]
    view = look_down(arm, view_center, yaw=view_yaw)
    if view['status'] != 'tracking_reached':
        return {'status': 'view_failed', 'view': view}
    target = locate(block_text, camera=view['camera'])
    cups = locate(cup_text, camera=view['camera'], max_objects=3)
    objects = cups.get('objects') or []
    if (target['status'] != 'located' or cups['status'] != 'located'
            or not objects):
        return {'status': 'measurement_failed', 'target': target, 'cups': cups}
    candidate = min(objects, key=lambda item: sum(
        (item['xyz'][i]-cup_source_xy[i])**2 for i in range(2)))
    if sum((candidate['xyz'][i]-cup_source_xy[i])**2
           for i in range(2)) > source_match_radius**2:
        return {'status': 'source_not_matched', 'candidate': candidate}
    pose = candidate.get('object_pose')
    if pose is None:
        return {'status': 'source_measurement_missing', 'candidate': candidate}
    checkpoint(label+'_reserve', 'native_reserve', min_remaining=reserve_steps)
    checkpoint(label+'_before', 'mark')
    grasp = pick(arm, pose, lift=lift_clearance, label=label+'_pick')
    if grasp['status'] != 'lifted':
        return {'status': 'pick_failed', 'pick': grasp}
    checkpoint(label+'_held', 'lift_retained', arm=arm,
               before=label+'_before', source=pose['center_xyz'], support_z=support_z)
    destination = [target['xyz'][0], target['xyz'][1],
                   grasp['grasp_z']+release_gap]
    reach = check_reach(destination, yaw=grasp['yaw'], pitch=90, arms=(arm,))
    if reach[arm]['reachable'] is not True or abs(grasp['pitch']-90) > 1:
        return {'status': 'held_destination_unreachable', 'reach': reach,
                'pick': grasp}
    release = place(arm, destination, yaw=grasp['yaw'],
                    clearance=lift_clearance, label=label+'_place')
    return {'status': release['status'], 'target': target, 'source': pose,
            'pick_status': grasp['status'], 'holding': grasp.get('holding'),
            'yaw': grasp['yaw'], 'release_xyz': destination, 'place': release,
            'cups_after': locate(cup_text, camera='head', max_objects=3)}


# ==== return_to_origin

"""Return released arms to saved reset EE poses; no actions on inclusion."""


def return_to_origin(initial_state, arms=('left', 'right'), concurrent=False):
    """Caller verifies releases and clear return paths before calling."""
    if concurrent:
        if tuple(arms) != ('left', 'right'):
            return {'status': 'concurrent_requires_both_arms'}
        left = initial_state['left_ee_pose']
        right = initial_state['right_ee_pose']
        return both(left=dict(xyz=left[:3], quaternion=left[3:], frame='ee',
                              grip=1.0, label='return_left'),
                    right=dict(xyz=right[:3], quaternion=right[3:], frame='ee',
                               grip=1.0, label='return_right'))
    results = {}
    for arm in arms:
        pose = initial_state[arm+'_ee_pose']
        results[arm] = move_to(arm, pose[:3], quaternion=pose[3:],
                               frame='ee', grip=1.0, label='return_'+arm)
    return {'status': 'commands_completed', 'results': results}


# ==== uncover_transfer

"""Remove one cover to a measured parking slot; no actions on inclusion."""


def uncover_to_parking(arm, cup_pose, parking_xy, block_text,
                       initial_block_xyz, support_z, lift_clearance=0.10,
                       release_gap=0.003, label='uncover',
                       cup_text='yellow cup'):
    """Run2 centered-grasp strategy; source and parking share one support plane."""
    if cup_pose is None:
        return {'status': 'source_measurement_missing'}
    grasp_xyz = [cup_pose['center_xyz'][0], cup_pose['center_xyz'][1],
                 cup_pose['top_z']-0.02]
    reach = check_reach(grasp_xyz, yaw=cup_pose['grasp_yaw'],
                        pitch=90, arms=(arm,))
    if reach[arm]['reachable'] is not True:
        equivalent = check_reach(grasp_xyz, yaw=cup_pose['grasp_yaw']+180,
                                 pitch=90, arms=(arm,))
        if equivalent[arm]['reachable'] is not True:
            return {'status': 'grasp_unreachable', 'reach': reach,
                    'equivalent': equivalent}
    checkpoint(label+'_before', 'mark')
    grasp = pick(arm, cup_pose, lift=lift_clearance, label=label+'_pick')
    if grasp['status'] != 'lifted':
        return {'status': 'pick_failed', 'pick': grasp}
    checkpoint(label+'_held', 'lift_retained', arm=arm,
               before=label+'_before', source=cup_pose['center_xyz'], support_z=support_z)
    destination = [parking_xy[0], parking_xy[1], grasp['grasp_z']+release_gap]
    reach = check_reach(destination, yaw=grasp['yaw'], pitch=90, arms=(arm,))
    if reach[arm]['reachable'] is not True or abs(grasp['pitch']-90) > 1:
        return {'status': 'held_destination_unreachable', 'reach': reach,
                'pick': grasp}
    release = place(arm, destination, yaw=grasp['yaw'],
                    clearance=lift_clearance, label=label+'_place')
    if release['status'] != 'released':
        return {'status': release['status'], 'pick': grasp, 'place': release}
    block = locate(block_text, camera='head')
    displacement = None
    if block['status'] == 'located':
        displacement = sum((block['xyz'][i]-initial_block_xyz[i])**2
                           for i in range(3))**0.5
    return {'status': release['status'], 'pick_status': grasp['status'],
            'holding': grasp.get('holding'), 'yaw': grasp['yaw'], 'place': release,
            'block': block, 'observed_block_displacement_m': displacement,
            'cups_after': locate(cup_text, camera='head', max_objects=3)}
