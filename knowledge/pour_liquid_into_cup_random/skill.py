"""Task skill code for pour_liquid_into_cup_random: preloaded after the shared library into every program; see SKILL.md §4."""

import math
import numpy as np


# ==== body_grasp

def pick_bottle_body_side(arm, body_xyz, yaw, pitch, outside_vector,
                          approach_distance=0.10, hover=0.07, lift=0.045,
                          label='body_pick'):
    """Enter the body horizontally below the shoulder; return visual verification required."""
    target = np.asarray(body_xyz, float)
    direction = np.asarray(outside_vector, float)
    direction[2] = 0
    if np.linalg.norm(direction) < 0.5:
        return {'status': 'invalid_outside_vector'}
    direction = direction / np.linalg.norm(direction)
    outside = target + direction * approach_distance
    poses = [outside + [0, 0, hover], outside, target, target + [0, 0, lift]]
    reach = choose_arm(poses, arms=[arm], yaws=[yaw], pitch=pitch)
    if reach['status'] != 'reachable':
        return {'status': 'unreachable', 'reach': reach}
    set_gripper(arm, 1, label=label + '_open')
    for name, xyz, precise in [('stage', poses[0], False), ('lower', poses[1], False),
                               ('enter', poses[2], True)]:
        motion = move_to(arm, xyz, yaw=yaw, pitch=pitch, frame='grasp',
                         precision=precise, stop_on_contact=precise, label=label + '_' + name)
        if motion['status'] != 'tracking_reached':
            return {'status': 'approach_failed', 'motion': motion}
    closed = set_gripper(arm, 0, label=label + '_close')
    if closed['holding'] != 'yes':
        return {'status': 'missed', 'gripper': closed}
    actual = np.asarray(grasp_point(arm)[0])
    moved = move_to(arm, actual + [0, 0, lift], frame='grasp', label=label + '_lift')
    return {'status': 'lifted_unverified' if moved['status'] == 'tracking_reached' else 'lift_failed',
            'gripper': closed, 'motion': moved, 'before_lift': actual.tolist(),
            'yaw': yaw, 'pitch': pitch}


# ==== pour_endpoint

def pour_qmul(a, b):
    """Hamilton product, wxyz; world-axis increment goes on the left."""
    w, x, y, z = a
    v, i, j, k = b
    return [w*v-x*i-y*j-z*k, w*i+x*v+y*k-z*j,
            w*j-x*k+y*v+z*i, w*k+x*j-y*i+z*v]


def pour_mouth_offsets(arm, measured_mouth):
    """Fresh mouth offsets from flange and native grasp, in flange axes."""
    pose = np.asarray(get_observation()['state'][arm+'_ee_pose'], float)
    rotation = quat_matrix(pose[3:])
    grasp = np.asarray(grasp_point(arm)[0], float)
    mouth = np.asarray(measured_mouth, float)
    return {'tcp_offset': rotation.T @ (mouth-pose[:3]),
            'grasp_offset': rotation.T @ (mouth-grasp)}


def pour_refresh_mouth(arm, measured_mouth, previous_local, upright_quaternion,
                       tolerance=0.008):
    """D23 e19/e21: guard a fresh lip centre against the retained attachment.

    Caller validates same-feature rays and physical bottle axis first. This
    is read-only; on suspected slip, remeasure rather than enlarge tolerance.
    Return outflow assumes the saved upright attachment remains rigid.
    """
    pose = get_observation()['state'][arm+'_ee_pose']
    rotation = quat_matrix(pose[3:])
    rigid = np.asarray(grasp_point(arm)[0]) + rotation @ np.asarray(previous_local)
    mouth = np.asarray(measured_mouth, float)
    difference = float(np.linalg.norm(mouth-rigid))
    checkpoint('fresh_mouth_consistent', 0 < tolerance and difference < tolerance,
               evidence={'difference_m': difference})
    offsets = pour_mouth_offsets(arm, mouth)
    return {'mouth_xyz': mouth, 'mouth_local': offsets['grasp_offset'],
            'tcp_offset': offsets['tcp_offset'], 'difference_m': difference,
            'outflow': rotation @ quat_matrix(upright_quaternion).T @ np.array([0, 0, 1])}


def pour_mouth_from_aperture(observation, camera, center_pixel, edge_pixels,
                             radius, outflow, expected_mouth, tolerance=0.004):
    """D23 e24: single-view centre using a previously measured inner diameter.

    Native pixels; two opposite INNER aperture edges must span a diameter.
    Requires a visible full aperture and independently trusted plane normal
    and attachment. Not a replacement for initial stereo or an axis sensor.
    """
    if radius <= 0 or tolerance <= 0 or len(edge_pixels) != 2:
        raise ValueError('positive radius/tolerance and two aperture edges required')
    origin, ray = pixel_ray(observation, camera, center_pixel)
    origin = np.asarray(origin, float)
    plane = origin + np.asarray(ray, float)
    points = [np.asarray(ray_plane_point(observation, camera, pixel, plane, outflow), float)
              for pixel in edge_pixels]
    diameter = float(np.linalg.norm(points[1]-points[0]))
    if not math.isfinite(diameter) or diameter <= 0:
        raise ValueError('invalid projected aperture diameter')
    mouth = origin + (2*radius/diameter)*(np.mean(points, axis=0)-origin)
    difference = float(np.linalg.norm(mouth-np.asarray(expected_mouth, float)))
    checkpoint('inner_aperture_consistent', difference < tolerance,
               evidence={'difference_m': difference})
    return {'mouth_xyz': mouth, 'difference_m': difference}


def pour_low_rim(outflow, rim_radius):
    """World offset to low edge of a circular mouth; for tilted poses only."""
    out = np.asarray(outflow, float)
    out = out / np.linalg.norm(out)
    low = -np.asarray([0.0, 0.0, 1.0]) + out*out[2]
    length = float(np.linalg.norm(low))
    if length < 1e-6 or rim_radius <= 0:
        raise ValueError('positive rim radius and nonvertical mouth axis required')
    return rim_radius*low/length


def pour_endpoint_aim(mouth_xyz, outflow, receiver, receiver_radius, rim_radius,
                      exit_speed=0.3, margin=0.012):
    """Pure aim calculation using the measured mouth height and host jet model."""
    low = pour_low_rim(outflow, rim_radius)
    predicted = jet_landing(np.asarray(mouth_xyz)+low, outflow, receiver,
                            receiver_radius, exit_speed=exit_speed, margin=margin)
    mouth = np.asarray(predicted['aim_mouth_xyz'])-low
    checked = jet_landing(mouth+low, outflow, receiver, receiver_radius,
                          exit_speed=exit_speed, margin=margin)
    return {'mouth_xyz': mouth, 'prediction': checked}


def begin_supported_dry_pour(arm, mouth, raised_destination, source_radius,
                             source_height, receiver_envelope, receiver_neck_radius,
                             receiver_neck_depth, geometry_ref, attachment_ref,
                             angle, max_steps=65):
    """The tested supported-neck dry route; measured geometry, native grasp TCP.

    Source is physically upright; full sweep must already be checked. This
    stops at the dry tilt. It does not calibrate the subsequent mouth pivot.
    """
    return rim_transfer(
        arm=arm, center=np.asarray(mouth).tolist(),
        destination=np.asarray(raised_destination).tolist(),
        radius=source_radius, height=source_height,
        envelope=receiver_envelope, neck_radius=receiver_neck_radius,
        neck_depth=receiver_neck_depth, angle=angle, axis='y',
        geometry_ref=geometry_ref, attachment_ref=attachment_ref,
        tcp_offset_local=[0.145, 0, 0], calibration_ref='native grasp offset',
        max_total_steps=max_steps, increment=5, restore=False)


def pour_endpoint_increment(arm, degrees, mouth_xyz, mouth_local, outflow,
                            receiver, receiver_radius, rim_radius, settle=3,
                            exit_speed=0.3, margin=0.012):
    """Measured-mouth world-Y pivot, extracted from the successful neck pour.

    mouth_local is measured from the GRASP point, not the flange. Inspect
    retention and actual stream after each submission; the prediction is not
    a collision or capture certificate. Caller preflights the full sweep.
    """
    observation = get_observation()
    pose = observation['state'][arm+'_ee_pose']
    angle = math.radians(degrees)
    delta = [math.cos(angle/2), 0, math.sin(angle/2), 0]
    quaternion = pour_qmul(delta, pose[3:])
    rotation = quat_matrix(quaternion)
    out = quat_matrix(delta) @ np.asarray(outflow)
    low = pour_low_rim(out, rim_radius)
    predicted = jet_landing(np.asarray(mouth_xyz)+low, out, receiver,
                            receiver_radius, exit_speed=exit_speed, margin=margin)
    checkpoint('landing_increment', predicted['status']=='inside', evidence=predicted)
    goal = np.asarray(mouth_xyz)-rotation @ np.asarray(mouth_local)
    checkpoint('reach_increment', check_reach(goal.tolist(), quaternion=quaternion,
               arms=[arm])[arm]['reachable']==True)
    motion = move_to(arm, goal.tolist(), quaternion=quaternion, frame='grasp',
                     rotation_step=0.04, translation_step=0.01,
                     label='pour_angle_correction')
    checkpoint('increment_reached', motion['status']=='tracking_reached')
    wait(ticks=settle)
    return {'move': motion['status'], 'prediction': predicted,
            'outflow': out.tolist(),
            'opening': get_observation()['state'][arm+'_ee_joint_state'].tolist()}


def pour_reaim_then_increment(arm, degrees, mouth_local, outflow, receiver,
                              receiver_radius, rim_radius, settle=6,
                              exit_speed=0.3, margin=0.012):
    """Captured-flow transition: D41 e18-19, D23 e19/e21 (final 100).

    Caller has verified capture, attachment, low height and swept clearance.
    Translate at the old orientation, then pivot: do not combine a new aim
    with rotation in one grasp-space move. Inspect after each call. This
    preserves the current measured attachment's mouth height; it cannot
    detect splashes, slip, collisions or hidden residual liquid. D11 e18 and
    D43 e32 spilled despite passing all its guards: inspect actual stream
    width, pool and table, and refresh the mouth before each deeper call.
    """
    checkpoint('drain_increment_size', 0 < abs(degrees) <= 20)
    pose = get_observation()['state'][arm+'_ee_pose']
    rotation = quat_matrix(pose[3:])
    current = np.asarray(grasp_point(arm)[0]) + rotation @ np.asarray(mouth_local)
    angle = math.radians(degrees)
    delta = [math.cos(angle/2), 0, math.sin(angle/2), 0]
    future_out = quat_matrix(delta) @ np.asarray(outflow)
    aimed = pour_endpoint_aim(current, future_out, receiver, receiver_radius,
                              rim_radius, exit_speed=exit_speed, margin=margin)
    mouth = np.asarray(aimed['mouth_xyz'])
    old_prediction = jet_landing(mouth+pour_low_rim(outflow, rim_radius),
                                 outflow, receiver, receiver_radius,
                                 exit_speed=exit_speed, margin=margin)
    checkpoint('reaim_old_stream_inside', old_prediction['status']=='inside',
               evidence=old_prediction)
    checkpoint('reaim_new_stream_inside', aimed['prediction']['status']=='inside',
               evidence=aimed['prediction'])
    grasp = mouth-rotation @ np.asarray(mouth_local)
    future_q = pour_qmul(delta, pose[3:])
    future_grasp = mouth-quat_matrix(future_q) @ np.asarray(mouth_local)
    checkpoint('reaim_reach', check_reach(grasp.tolist(), quaternion=pose[3:],
               arms=[arm])[arm]['reachable']==True)
    checkpoint('reaim_future_reach', check_reach(future_grasp.tolist(),
               quaternion=future_q, arms=[arm])[arm]['reachable']==True)
    moved = move_to(arm, grasp.tolist(), quaternion=pose[3:], frame='grasp',
                    translation_step=0.006, label='drain_reaim')
    checkpoint('reaim_reached', moved['status']=='tracking_reached')
    result = pour_endpoint_increment(arm, degrees, mouth, mouth_local, outflow,
                                     receiver, receiver_radius, rim_radius,
                                     settle=settle, exit_speed=exit_speed, margin=margin)
    result['mouth_xyz'] = mouth.tolist()
    result['old_prediction'] = old_prediction
    return result


def pour_endpoint_sweep(arm, degrees, mouth_xyz, mouth_local, outflow,
                        receiver, receiver_radius, rim_radius,
                        increment=10, exit_speed=0.3, margin=0.012):
    """Read-only return screening from dev/seed41 e20; no collision guarantee.

    Screen a proposed fixed-mouth world-Y sweep from the current orientation.
    Choose/re-measure mouth_xyz in the scene; this does not find a safe aim.
    Call before re-aiming and before restore_endpoint_pour. No robot motion.
    """
    if increment <= 0:
        raise ValueError('increment must be positive')
    pose = get_observation()['state'][arm+'_ee_pose']
    count = max(1, int(math.ceil(abs(degrees)/increment)))
    rows = []
    for angle in np.linspace(0, degrees, count+1):
        radians = math.radians(float(angle))
        delta = [math.cos(radians/2), 0, math.sin(radians/2), 0]
        out = quat_matrix(delta) @ np.asarray(outflow)
        prediction = jet_landing(np.asarray(mouth_xyz)+pour_low_rim(out, rim_radius),
                                  out, receiver, receiver_radius,
                                  exit_speed=exit_speed, margin=margin)
        quaternion = pour_qmul(delta, pose[3:])
        grasp = np.asarray(mouth_xyz)-quat_matrix(quaternion) @ np.asarray(mouth_local)
        reachable = check_reach(grasp.tolist(), quaternion=quaternion,
                                 arms=[arm])[arm]['reachable']
        rows.append({'degrees': float(angle), 'prediction': prediction,
                     'reachable': reachable})
    passed = all(row['prediction']['status']=='inside' and row['reachable']==True
                 for row in rows)
    return {'status': 'screened' if passed else 'replan', 'checks': rows}


def restore_endpoint_pour(arm, mouth_xyz, mouth_local, stop_degrees,
                          upright_quaternion, upright_grasp, settle=10):
    """Stop flow over the cup, then lift/restore; observer must already be clear.

    stop_degrees is a world-Y correction toward the measured dry orientation.
    Both paths and bottle clearance must be preflighted before calling.
    """
    wait(ticks=settle)
    pose = get_observation()['state'][arm+'_ee_pose']
    angle = math.radians(stop_degrees)
    stop_quaternion = pour_qmul([math.cos(angle/2), 0, math.sin(angle/2), 0], pose[3:])
    stop_grasp = np.asarray(mouth_xyz)-quat_matrix(stop_quaternion) @ np.asarray(mouth_local)
    checkpoint('stop_reach', check_reach(stop_grasp.tolist(), quaternion=stop_quaternion,
               arms=[arm])[arm]['reachable']==True)
    stopped = move_to(arm, stop_grasp.tolist(), quaternion=stop_quaternion,
                      frame='grasp', rotation_step=0.10, translation_step=0.015,
                      label='flow_stopped')
    checkpoint('flow_stop_reached', stopped['status']=='tracking_reached')
    checkpoint('upright_reach', check_reach(upright_grasp, quaternion=upright_quaternion,
               arms=[arm])[arm]['reachable']==True)
    return move_to(arm, upright_grasp, quaternion=upright_quaternion,
                    frame='grasp', rotation_step=0.10, translation_step=0.02,
                    final=True, label='upright_success_check')


# ==== staged_pour

def begin_staged_pour(arm, mouth, offset, destination, source_radius, source_height,
                      receiver_envelope, geometry_ref, attachment_ref, angle=-60,
                      axis='y', gap=0.012, increment=5, max_steps=100):
    """Use rim_transfer for the first stage; retain its original upright frame for continuation."""
    session = pour_session(arm, offset, attachment_ref, max_steps, min(40,max_steps))
    initial = pour_tcp(session)
    edge = pour_rim_edge(mouth, source_radius, axis, angle)
    margin = (2*source_radius+source_height)*(1-math.cos(math.radians(10)))
    result = rim_transfer(arm=arm, center=mouth, destination=destination, radius=source_radius,
                          height=source_height, envelope=receiver_envelope,
                          neck_radius=receiver_envelope, neck_depth=0, angle=angle, axis=axis,
                          geometry_ref=geometry_ref, attachment_ref=attachment_ref,
                          tcp_offset_local=offset, calibration_ref=attachment_ref,
                          max_total_steps=max_steps, max_stage_steps=40, increment=increment,
                          gap=gap, restore=False)
    return {'status': result['status'], 'result': result, 'arm': arm, 'offset': offset,
            'attachment_ref': attachment_ref, 'initial': initial, 'edge': edge,
            'destination': np.array(destination), 'radius': source_radius, 'height': source_height,
            'envelope': receiver_envelope, 'axis': axis, 'gap': gap, 'margin': margin,
            'angle': result['completed_angle_deg']}


def continue_staged_pour(plan, angle, destination=None, increment=5, hold_steps=0, max_steps=80, final=False):
    """Continue or restore about the ORIGINAL upright frame; never reinterpret a tilted source as upright."""
    if plan['status'] != 'tracking_reached':
        return {'status': 'invalid_plan'}
    session = pour_session(plan['arm'], plan['offset'], plan['attachment_ref'], max_steps, min(40,max_steps))
    dest = plan['destination'] if destination is None else np.asarray(destination, float)
    start = plan['angle']
    count = max(1, int(math.ceil(abs(angle-start)/increment)))
    stages = []
    prev = start
    for degrees in np.linspace(start, angle, count+1)[1:]:
        clearance_angle = min(abs(prev), abs(degrees))
        depth = pour_profiled_depth(plan['height'], plan['envelope'], plan['envelope'], 0,
                                   clearance_angle, plan['margin'])
        point = dest+[0,0,plan['gap']+plan['margin']+depth]
        target = pour_pivot_pose(plan['initial'], plan['edge'], point, plan['axis'], degrees)
        stages.append(('staged_pivot', target))
        prev = degrees
    blocked = rim_transfer_preflight(session, stages)
    if blocked is not None:
        return {'status':'unreachable','detail':blocked,'calls':0}
    for i, (name, target) in enumerate(stages):
        if final:
            motion = move_to(plan['arm'], target[:3,3].tolist(), rotation_quaternion(target[:3,:3]),
                             frame='tcp', tcp_offset_local=plan['offset'],
                             calibration_ref=plan['attachment_ref'], label='pour_final_restore', final=True,
                             max_steps=min(40,max_steps-session['calls']))
            session['calls'] += int(motion.get('calls') or 0)
            if motion['status'] != 'tracking_reached':
                return {'status':motion['status'],'calls':session['calls'],'motion':motion}
        else:
            pour_move(session, name, target)
        plan['angle'] = float(start+(angle-start)*(i+1)/count)
        opening = float(np.asarray(get_observation()['state'][plan['arm']+'_ee_joint_state']).reshape(-1)[0])
        if opening < plan.get('min_opening',0.05):
            plan['status'] = 'attachment_lost'
            return {'status':'attachment_lost','angle':plan['angle'],'calls':session['calls']}
    for i in range(hold_steps):
        pour_move(session, 'settle', pour_tcp(session))
    plan['destination'] = dest
    return {'status':'tracking_reached','angle':plan['angle'],'calls':session['calls'],
            'reached_tcp':pour_tcp(session).tolist()}


# ==== supported_side_grasp

def supported_side_grasp(actor, idle_arm, grasp_xyz, yaw, lift=0.04, approach=0.06, opening=1.0):
    """Acquire an upright table-supported source using the library receiver sequence.

    Idle arm must be empty and clear. This does not require a suspended giver.
    World metres; grasp_xyz measured at a narrow graspable neck/body section.
    Caller must preflight full pour and inspect the returned image before carry.
    """
    ang = math.radians(yaw)
    direction = np.array([-math.sin(ang), math.cos(ang), 0.0])
    target = np.array(grasp_xyz, dtype=float)
    route = choose_arm([(target-approach*direction).tolist(), target.tolist(),
                        (target+np.array([0.0,0.0,lift])).tolist()],
                       arms=[actor], yaws=[yaw], pitch=0)
    if route['status'] != 'reachable':
        return {'status':'unreachable', 'route':route}
    result = handover(idle_arm, actor, target.tolist(), yaw=yaw, pitch=0,
                      approach=approach, opening=opening, retreat=0.02)
    if result['status'] != 'handed_over':
        return {'status':'acquisition_failed', 'acquisition':result}
    held = hold_test(actor, lift=lift, hold_ticks=3)
    return {'status':'held_unverified' if held['status']=='held' else 'hold_failed',
            'acquisition':result, 'hold':held, 'route':route}
