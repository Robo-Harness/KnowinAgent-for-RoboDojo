"""Saved reset poses, layered return home, joint-step fallback and bounded holds. Include geometry and guards first.

Call return_home only after a confirmed release and a clear retreat. Success is budget_panel()
['at_origin_for_scoring'], not a 'tracking_reached'. Measured finger openings (*_ee_joint_state in the
observation) are never sent back as commands: that can release a held part.
"""
import numpy as np


def capture_origin():
    """Copies of both arms' *_ee_pose and *_arm_joint_state; call at reset, before any motion."""
    state = get_observation()['state']
    origin = {}
    for arm in ('left', 'right'):
        origin[arm + '_ee_pose'] = [float(v) for v in finite_vector(state[arm + '_ee_pose'], 7, arm + '_ee_pose')]
        joints = np.asarray(state[arm + '_arm_joint_state'], dtype=float).reshape(-1)
        if joints.size == 0 or not np.all(np.isfinite(joints)):
            raise ValueError('finite joint state required')
        origin[arm + '_arm_joint_state'] = [float(v) for v in joints]
    return origin


def return_joint_stage(arm, goal_joints, max_steps, remaining_steps, joint_increment=0.12, tolerance=0.015,
                       reserve_steps=0):
    """Bounded raw joint steps of one arm toward saved joints (fallback after EE returns stall).

    Each action carries both arms' *_arm_joint_state (the other arm holds its measured joints) and an open
    command for THIS arm's fingers only; the other arm's finger command is omitted and keeps its last value.
    """
    if (arm not in ('left', 'right') or not np.all(np.isfinite([joint_increment, tolerance]))
            or joint_increment <= 0 or tolerance <= 0):
        raise RuntimeError('invalid return-controller parameters')
    if any(not np.isfinite(v) or int(v) != v or v < 0 for v in (max_steps, remaining_steps, reserve_steps)):
        raise RuntimeError('step counts must be nonnegative finite integers')
    goal = np.asarray(goal_joints, dtype=float)
    obs = get_observation()
    key = arm + '_arm_joint_state'
    peer = ('right' if arm == 'left' else 'left') + '_arm_joint_state'
    current = np.asarray(obs['state'][key], dtype=float)
    if (goal.ndim != 1 or goal.size == 0 or goal.shape != current.shape
            or not np.all(np.isfinite(goal)) or not np.all(np.isfinite(current))):
        raise RuntimeError('finite matching joint vectors required')
    allowance = max(0, min(int(max_steps), int(remaining_steps) - int(reserve_steps)))
    previous = None
    stalled = 0
    for index in range(allowance):
        state = obs['state']
        current = np.asarray(state[key], dtype=float)
        delta = goal - current
        error = float(np.max(np.abs(delta)))
        if error <= tolerance:
            return {'status': 'joints_reached', 'calls': index, 'max_error_rad': error}
        if index == 0:
            checkpoint(unique_label('joint_return_budget'), 'native_reserve',
                       min_remaining=int(allowance + int(reserve_steps)))
        action = {key: current + np.clip(delta, -joint_increment, joint_increment),
                  peer: np.asarray(state[peer], dtype=float).copy(),
                  arm + '_ee_joint_state': [1.0]}
        obs, reward, terminated, truncated, info = step(action)
        if terminated or truncated:
            return {'status': 'episode_over', 'calls': index + 1, 'success': info.get('success', False)}
        actual = np.asarray(obs['state'][key], dtype=float)
        if actual.shape != goal.shape or not np.all(np.isfinite(actual)):
            raise RuntimeError('invalid joint feedback')
        new_error = float(np.max(np.abs(goal - actual)))
        if new_error <= tolerance:
            return {'status': 'joints_reached', 'calls': index + 1, 'max_error_rad': new_error}
        stalled = stalled + 1 if previous is not None and previous - new_error < 0.0005 else 0
        previous = new_error
        if stalled >= 6:
            return {'status': 'joint_progress_stalled', 'calls': index + 1, 'max_error_rad': new_error}
    return {'status': 'joint_budget_exhausted', 'calls': allowance}


def return_home(origin, *, arms=('left', 'right'), concurrent=True, path='auto', joint_path_retry=True,
                joint_stage_fallback=True, max_steps_per_arm=60, reserve_native=None, label='home'):
    """Saved-EE return (both() when concurrent) -> same target with path='joint' once -> joint-step fallback.

    An arm whose saved pose check_reach calls unreachable skips the EE moves; without the joint fallback that
    returns 'reach_uncertain' before anything moves. Status 'at_origin' only when the panel says so.
    """
    order = [arm for arm in ('left', 'right') if arm in arms]
    if not order or len(order) != len(set(arms)):
        raise ValueError("arms must be a subset of ('left', 'right')")
    poses = {arm: finite_vector(origin[arm + '_ee_pose'], 7, arm + '_ee_pose') for arm in order}
    out = {'status': 'reach_uncertain', 'reach': {}, 'moves': {}, 'retries': {}, 'joint_stages': {}}
    direct = []
    for arm in order:
        reach = check_reach(poses[arm][:3].tolist(), quaternion=poses[arm][3:].tolist(), frame='ee',
                            arms=(arm,))[arm]
        out['reach'][arm] = reach.get('reachable')
        if reach.get('reachable') is not False:
            direct.append(arm)
    if len(direct) < len(order) and not joint_stage_fallback:
        return out
    commands = {arm: dict(xyz=poses[arm][:3].tolist(), quaternion=poses[arm][3:].tolist(), frame='ee', grip=1.0,
                          path=path, on_stall='return', label=unique_label(label + '_' + arm),
                          **reserve_option(reserve_native)) for arm in direct}
    results = {}
    if concurrent and len(direct) == 2:
        paired = both(left=commands['left'], right=commands['right'])
        results = {arm: paired[arm] for arm in direct}
    else:
        for arm in direct:
            results[arm] = move_to(arm, **commands[arm])
    for arm in order:
        moved = results.get(arm, {'status': 'skipped_unreachable'})
        out['moves'][arm] = stage_brief(moved)
        if moved.get('status') == 'episode_over':
            out['status'] = 'episode_over'
            return out
        reached = moved.get('status') == 'tracking_reached'
        if not reached and arm in results and joint_path_retry and path != 'joint':
            retry = move_to(arm, **dict(commands[arm], path='joint', label=unique_label(label + '_' + arm + '_joint')))
            out['retries'][arm] = stage_brief(retry)
            if retry.get('status') == 'episode_over':
                out['status'] = 'episode_over'
                return out
            reached = retry.get('status') == 'tracking_reached'
        if not reached and joint_stage_fallback:
            remaining = budget_panel().get('native_steps_remaining')
            remaining = int(max_steps_per_arm) if remaining is None else int(remaining)
            staged = return_joint_stage(arm, origin[arm + '_arm_joint_state'], int(max_steps_per_arm), remaining)
            out['joint_stages'][arm] = staged
            if staged['status'] == 'episode_over':
                out['status'] = 'episode_over'
                return out
    panel = budget_panel()
    out.update(at_origin_for_scoring=panel.get('at_origin_for_scoring'), origin_distance=panel.get('origin_distance'),
               status='at_origin' if panel.get('at_origin_for_scoring') else 'origin_unverified')
    return out


def hold_position(ticks, *, origin=None, mode='idle', reserve=30, open_grippers=True, label='hold'):
    """Spend a bounded number of native ticks while a demo, opponent or belt acts.

    'idle': wait(ticks=...), gripper commands unchanged. 'joint' / 'ee': raw steps holding the saved (origin) or
    current joints / flange poses; open_grippers adds an open command for both arms, otherwise finger commands are
    omitted (kept). The reserve covers the way back as well. Holding proves nothing about the other agent.
    """
    count = whole_count(ticks, 'ticks', 1)
    if mode not in ('idle', 'joint', 'ee'):
        raise ValueError("mode must be 'idle', 'joint' or 'ee'")
    budget = reserve_check(label, count, margin=whole_count(reserve, 'reserve'))
    out = {'status': 'insufficient_reserve', 'calls': 0, 'need': budget['need'],
           'note': 'inspect images; holding proves nothing'}
    if budget['status'] != 'ok':
        return out
    if mode == 'idle':
        waited = wait(ticks=count)
        out.update(status='episode_over' if waited.get('status') == 'episode_over' else 'held',
                   calls=int(waited.get('waited_ticks', count)))
        return out
    source = get_observation()['state'] if origin is None else origin
    suffix = '_arm_joint_state' if mode == 'joint' else '_ee_pose'
    action = {}
    for arm in ('left', 'right'):
        action[arm + suffix] = np.asarray(source[arm + suffix], dtype=float).copy()
        if open_grippers:
            action[arm + '_ee_joint_state'] = [1.0]
    for index in range(count):
        observation, reward, terminated, truncated, info = step(action)
        if terminated or truncated:
            out.update(status='episode_over', calls=index + 1)
            return out
    out.update(status='held', calls=count)
    return out
