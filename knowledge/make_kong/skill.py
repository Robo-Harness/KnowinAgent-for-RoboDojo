"""Task skill code for make_kong: preloaded after the shared library into every program; see SKILL.md §4."""

import numpy as np


# ==== hold_home

def hold_home_batch(origin_state, actions=20):
    """Advance the opponent while holding both own arms at their reset joints.

    Call only during the initial opponent phase. Inspect between batches;
    this function cannot determine whether the opponent has returned home.
    """
    if int(actions) != actions or actions < 1:
        raise ValueError('actions must be a positive integer within the budget')
    action = {
        'left_arm_joint_state': list(origin_state['left_arm_joint_state']),
        'right_arm_joint_state': list(origin_state['right_arm_joint_state']),
        'left_ee_joint_state': 1.0,
        'right_ee_joint_state': 1.0,
    }
    for index in range(int(actions)):
        observation, reward, terminated, truncated, info = step(action)
        if terminated or truncated:
            return {'status': 'episode_ended', 'native_actions': index + 1,
                    'terminated': terminated, 'truncated': truncated}
    return {'status': 'inspect_opponent', 'native_actions': int(actions)}


# ==== kong_push

def push_kong_tile(arm, pose, yaw, profile='front_retreat',
                   push_direction=(0.0, 1.0), front_gap=None, stroke=None,
                   contact_offset=None, clearance=None, retreat_side=-0.10,
                   label='kong'):
    """One guarded push, followed by inspection; never certifies flatness.

    pose contains fresh center_xyz and top_z. Profile defaults reproduce the
    two recorded contact geometries. Only world +Y pushes were observed.
    """
    if profile not in ('front_retreat', 'side_retreat'):
        raise ValueError('unknown push profile')
    direction = np.asarray(push_direction, dtype=float)
    center = np.asarray(pose['center_xyz'][:2], dtype=float)
    if direction.shape != (2,) or not np.all(np.isfinite(direction)):
        raise ValueError('push_direction must be a finite horizontal vector')
    length = float(np.linalg.norm(direction))
    if length == 0:
        raise ValueError('push_direction cannot be zero')
    direction = direction / length
    side_profile = profile == 'side_retreat'
    gap = float(front_gap if front_gap is not None else (0.045 if side_profile else 0.050))
    travel = float(stroke if stroke is not None else (0.083 if side_profile else 0.085))
    offset = float(contact_offset if contact_offset is not None else (-0.012 if side_profile else 0.003))
    height = float(clearance if clearance is not None else (0.080 if side_profile else 0.070))
    if gap <= 0 or travel <= gap or height <= 0:
        raise ValueError('require positive clearance and a stroke beyond the tile center')
    front = center - gap * direction
    end = front + travel * direction
    hover_xy = front - (0.010 if side_profile else 0.0) * direction
    z = float(pose['top_z']) + offset
    hover = [float(hover_xy[0]), float(hover_xy[1]), z + height]
    contact = [float(front[0]), float(front[1]), z]
    finish = [float(end[0]), float(end[1]), z]
    if side_profile:
        side = np.array([direction[1], -direction[0]])
        retreat_xy = end + float(retreat_side) * side
        retreat_z = z + height + 0.050
    else:
        retreat_xy = front
        retreat_z = z + height
    retreat = [float(retreat_xy[0]), float(retreat_xy[1]), retreat_z]
    reach = check_reach(contact, yaw=yaw, pitch=90, frame='grasp', arms=(arm,))
    if reach[arm]['reachable'] is not True:
        return {'status': 'approach_unconfirmed', 'reach': reach}
    stages = []
    if not side_profile:
        stages.append(set_gripper(arm, 0.0))
    for tag, target in [('hover', hover), ('front', contact)]:
        options = {'grip': 0.0} if side_profile and tag == 'hover' else {}
        motion = move_to(arm, target, yaw=yaw, pitch=90, frame='grasp',
                         on_stall='return', label=label + '_' + tag, **options)
        stages.append(motion)
        if motion['status'] != 'tracking_reached':
            return {'status': 'approach_failed', 'stages': stages}
        if side_profile or tag == 'front':
            checkpoint(label + '_' + tag, 'pose', arm=arm, xyz=target,
                       frame='grasp', tolerance=0.005)
    options = {'precision': True} if side_profile else {'translation_step': 0.010}
    push = move_to(arm, finish, yaw=yaw, pitch=90, frame='grasp',
                   stop_on_contact=True, on_stall='return',
                   label=label + '_push', **options)
    stages.append(push)
    if push['status'] not in ('tracking_reached', 'blocked'):
        return {'status': 'push_failed_inspect_before_moving', 'stages': stages}
    withdrawal = move_to(arm, retreat, yaw=yaw, pitch=90, frame='grasp',
                         on_stall='return', label=label + '_retreat')
    stages.append(withdrawal)
    return {'status': 'inspect_required' if withdrawal['status'] == 'tracking_reached'
            else 'retreat_failed', 'push': push, 'retreat': withdrawal, 'stages': stages}


# ==== tile_finish_reach

def find_tile_finish_poses(arm, grasp_targets, yaws, pitches, roll=0):
    """Return confirmed endpoint candidates only; never moves or certifies a path."""
    if arm not in ('left', 'right'):
        raise ValueError('arm must be left or right')
    candidates = []
    rejected = []
    for target in grasp_targets:
        if len(target) != 3:
            raise ValueError('grasp targets must be world XYZ triples in metres')
        for yaw in yaws:
            for pitch in pitches:
                result = check_reach(target, yaw=yaw, pitch=pitch, roll=roll,
                                     frame='grasp', arms=(arm,))[arm]
                item = {'xyz': list(target), 'yaw': yaw, 'pitch': pitch,
                        'roll': roll, 'reach': result}
                if result['reachable'] is True:
                    candidates.append(item)
                else:
                    rejected.append(item)
    return {'status': 'reachable_candidates' if candidates else 'no_confirmed_finish',
            'candidates': candidates, 'rejected': rejected,
            'path_verified': False}


# ==== tile_pick

def pick_source_ends(arm, pose, yaw, support_z, depth, hover, lift,
                     label='source_tile'):
    """Pick one source tile across its exposed long ends; inspect the lift."""
    if depth < 0 or hover <= 0 or lift <= 0:
        raise ValueError('invalid grasp depths or clearances')
    contact = [pose['center_xyz'][0], pose['center_xyz'][1], pose['top_z'] - depth]
    reach = check_reach(contact, yaw=yaw, pitch=90, frame='grasp', arms=(arm,))
    if reach[arm]['reachable'] is not True:
        return {'status': 'grasp_unconfirmed', 'reach': reach}
    checkpoint(label + '_before', 'mark')
    result = pick(arm, pose, yaw=yaw, depth=depth, hover=hover, lift=lift, label=label)
    if result['status'] != 'lifted':
        return {'status': 'pick_failed', 'pick': result}
    checkpoint(label + '_held', 'lift_retained', arm=arm,
               before=label + '_before', source=pose['center_xyz'], support_z=support_z)
    return {'status': 'inspect_single_tile_and_heading', 'pick': result}


def signed_tile_pick(arm, pose, signed_yaw, support_z, depth=0.014,
                     lift=0.12, hover=0.05, label='signed_pick'):
    """Preorient explicitly so an isolated-tile pickup preserves directed yaw."""
    if depth < 0 or hover <= 0 or lift <= 0:
        raise ValueError('invalid grasp depths or clearances')
    target = [pose['center_xyz'][0], pose['center_xyz'][1], pose['top_z'] + hover]
    reach = check_reach(target, yaw=signed_yaw, pitch=90, frame='grasp', arms=(arm,))
    if reach[arm]['reachable'] is not True:
        return {'status': 'preorient_unconfirmed', 'reach': reach}
    preorient = move_to(arm, target, yaw=signed_yaw, pitch=90, frame='grasp',
                        path='joint', on_stall='return', label=label + '_pre')
    if preorient['status'] != 'tracking_reached':
        return {'status': 'preorient_failed', 'move': preorient}
    checkpoint(label + '_before', 'mark')
    result = pick(arm, pose, yaw=signed_yaw, depth=depth, hover=hover,
                  lift=lift, label=label)
    if result['status'] != 'lifted':
        return {'status': 'pick_failed', 'pick': result}
    yaw_error = (result['yaw'] - signed_yaw + 180.0) % 360.0 - 180.0
    if abs(yaw_error) > 5.0:
        return {'status': 'wrong_signed_yaw_part_may_be_held',
                'yaw_error_deg': yaw_error, 'pick': result}
    checkpoint(label + '_held', 'lift_retained', arm=arm,
               before=label + '_before', source=pose['center_xyz'], support_z=support_z)
    return {'status': 'inspect_single_tile_and_heading', 'pick': result,
            'preorient': preorient, 'yaw_error_deg': yaw_error}


# ==== tile_turn

def turn_tile_in_segments(arm, xyz, yaw, pitches, roll=0, label='tile_turn'):
    """Replay caller-verified pitch segments at one clear grasp point.

    Seed14 executed this helper at an elevated point after an earlier
    submission ended in exception. Yaw must already be aligned, the signed grasp tracked and
    the swept volume clear. Inspect between new segments. This is not the
    Score-100 Local rotate/advance controller or a placement routine.
    """
    results = []
    for index, pitch in enumerate(pitches):
        reach = check_reach(xyz, yaw=yaw, pitch=pitch, roll=roll,
                            frame='grasp', arms=(arm,))
        if reach[arm]['reachable'] is not True:
            return {'status': 'reach_unconfirmed', 'reach': reach, 'moves': results}
        result = move_to(arm, xyz, yaw=yaw, pitch=pitch, roll=roll,
                         frame='grasp', path='line', max_steps=25,
                         on_stall='return', label=label + '_' + str(index))
        results.append(result)
        if result['status'] != 'tracking_reached':
            return {'status': 'turn_incomplete', 'moves': results}
    return {'status': 'inspect_retention_and_tile_axis', 'moves': results}


# ==== verified_tile

def locate_tile_near(text, expected_xy, cameras=('head',), tolerance=.015):
    """Find a unique nearby mask; the caller must separately identify its face."""
    expected_xy = np.asarray(expected_xy, dtype=float)
    if expected_xy.shape != (2,) or not np.all(np.isfinite(expected_xy)):
        raise ValueError('expected_xy must be an independently measured finite XY')
    if not np.isfinite(tolerance) or tolerance <= 0:
        raise ValueError('tolerance must be positive and finite')
    reports = []
    for camera in cameras:
        result = locate(text, camera=camera, max_objects=20)
        reports.append(result)
        matches = []
        for obj in result.get('objects', []):
            pose = obj.get('object_pose')
            if pose is None:
                continue
            delta = np.asarray(pose['center_xyz'][:2]) - expected_xy
            if float(np.linalg.norm(delta)) < tolerance:
                matches.append(obj)
        if len(matches) == 1:
            return {'status': 'located', 'object_pose': matches[0]['object_pose'],
                    'ref': matches[0].get('ref'), 'camera': camera, 'reports': reports}
        if len(matches) > 1:
            return {'status': 'ambiguous', 'reports': reports}
    return {'status': 'not_found', 'reports': reports}
