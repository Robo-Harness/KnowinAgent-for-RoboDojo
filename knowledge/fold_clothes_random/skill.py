"""Task skill code for fold_clothes_random: preloaded after the shared library into every program; see SKILL.md §4."""


# ==== cloth_grasp

def cloth_grasp_stage(arm, pose, yaw, depth=0.008, lift=0.06,
                      label='cloth_grasp'):
    """Stage a cloth pinch; returned status never certifies attachment."""
    if arm not in ('left', 'right') or depth < 0 or lift < 0:
        raise ValueError('invalid arm, depth or lift')
    result = pick(arm, pose, yaw=yaw, depth=depth, lift=lift, label=label)
    if result['status'] not in ('missed', 'lifted'):
        return {'status': 'failed', 'pick': result}
    probe = None
    if result['status'] == 'missed' and lift > 0:
        xyz = list(pose['center_xyz'])
        xyz[2] = result['grasp_z'] + lift
        reach = check_reach(xyz, yaw=result['yaw'], pitch=result['pitch'],
                            frame='grasp', arms=(arm,))
        if reach[arm]['reachable'] is not True:
            return {'status': 'failed', 'reason': 'probe_unreachable',
                    'pick': result, 'reach': reach}
        probe = move_to(arm, xyz, yaw=result['yaw'], pitch=result['pitch'],
                        frame='grasp', label=label + '_visual_probe',
                        on_stall='return')
        if probe['status'] != 'tracking_reached':
            return {'status': 'failed', 'pick': result, 'probe': probe}
    return {'status': 'visual_confirmation_required', 'pick': result,
            'probe': probe, 'grasp_z': result['grasp_z'],
            'yaw': result['yaw'], 'pitch': result['pitch']}


# ==== cloth_hem

def cloth_hem_lift(poses, yaws, lift_xyz, sleeves_verified, depth=0.008):
    """Stage both hem pinches, lift together, then require camera inspection."""
    if sleeves_verified is not True:
        raise ValueError('verify both released sleeves before folding the body')
    for arm in ('left', 'right'):
        reach = check_reach(lift_xyz[arm], yaw=yaws[arm], pitch=90,
                            frame='grasp', arms=(arm,))
        if reach[arm]['reachable'] is not True:
            return {'status': 'failed', 'reason': 'lift_unreachable', 'arm': arm}
    grasps = {}
    for arm in ('left', 'right'):
        grasps[arm] = cloth_grasp_stage(arm, poses[arm], yaws[arm],
                                       depth=depth, lift=0, label=arm + '_hem')
        if grasps[arm]['status'] != 'visual_confirmation_required':
            return {'status': 'failed', 'arm': arm, 'grasps': grasps}
        checkpoint(arm + '_hem_contact', 'pose', arm=arm,
                   xyz=list(poses[arm]['center_xyz'][:2]) + [grasps[arm]['grasp_z']],
                   frame='grasp', tolerance=0.005)
    commands = {}
    for arm in ('left', 'right'):
        commands[arm] = dict(xyz=list(lift_xyz[arm]), yaw=grasps[arm]['yaw'],
                             pitch=grasps[arm]['pitch'], frame='grasp',
                             label=arm + '_hem_lift')
    motion = both(left=commands['left'], right=commands['right'])
    for arm in ('left', 'right'):
        checkpoint(arm + '_hem_lift_pose', 'pose', arm=arm,
                   xyz=list(lift_xyz[arm]), frame='grasp', tolerance=0.005)
    return {'status': 'visual_confirmation_required', 'grasps': grasps,
            'motion': motion}


def cloth_hem_place(grasps, carry_xyz, targets, retained, sleeves_verified,
                    clearance=0.015, retreat=0.06):
    """After camera confirmation, carry together and place each held corner."""
    if sleeves_verified is not True or any(retained.get(arm) is not True
                                          for arm in ('left', 'right')):
        raise ValueError('both sleeves and both retained hem pinches must be verified')
    commands = {}
    for arm in ('left', 'right'):
        if carry_xyz[arm][2] < targets[arm][2] + clearance:
            raise ValueError('carry height must cover the place clearance')
        for xyz in (carry_xyz[arm], targets[arm]):
            reach = check_reach(xyz, yaw=grasps[arm]['yaw'],
                                pitch=grasps[arm]['pitch'], frame='grasp', arms=(arm,))
            if reach[arm]['reachable'] is not True:
                return {'status': 'failed', 'reason': 'fold_unreachable', 'arm': arm}
        if list(carry_xyz[arm][:2]) != list(targets[arm][:2]):
            raise ValueError('carry endpoint must be directly above its landing')
        commands[arm] = dict(xyz=list(carry_xyz[arm]), yaw=grasps[arm]['yaw'],
                             pitch=grasps[arm]['pitch'], frame='grasp',
                             label=arm + '_hem_carry')
    motion = both(left=commands['left'], right=commands['right'])
    for arm in ('left', 'right'):
        checkpoint(arm + '_hem_carried', 'pose', arm=arm,
                   xyz=list(carry_xyz[arm]), frame='grasp', tolerance=0.005)
    placements = {}
    for arm in ('left', 'right'):
        placements[arm] = place(arm, list(targets[arm]), clearance=clearance,
                                retreat=retreat, label=arm + '_hem_place')
        if placements[arm]['status'] != 'released':
            return {'status': 'failed', 'arm': arm, 'placements': placements}
    subgoal_done('body_fold')
    return {'status': 'visual_confirmation_required', 'placements': placements,
            'motion': motion}


# ==== cloth_return

def cloth_return_joint_retry(arm, origin_pose):
    """Retry one stalled return to the saved reset EE pose using a joint path."""
    if arm not in ('left', 'right') or len(origin_pose) != 7:
        raise ValueError('expected an arm and its saved seven-element EE pose')
    return move_to(arm, list(origin_pose[:3]), quaternion=list(origin_pose[3:]),
                   frame='ee', grip=1.0, path='joint',
                   label=arm + '_return_joint_retry', on_stall='return')
