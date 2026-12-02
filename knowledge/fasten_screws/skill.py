"""Task skill code for fasten_screws: preloaded after the shared library into every program; see SKILL.md §4."""

import numpy as np


# ==== measured_thread

def measured_thread_stroke(arm, label, bolt_xy, start_yaw=30,
                           grasp_below_rim=0.008, sweep=0.003,
                           stroke_deg=-120, segment_deg=120,
                           max_correction_m=0.006):
    """Fallback: measure held offset, correct it, turn once, measure release."""
    camera = 'left_wrist' if arm == 'left' else 'right_wrist'
    before = inspect('opening', label, camera=camera)
    if before.get('method') != 'rim_circle_inner':
        return {'status': 'unreliable_rim', 'measurement': before}
    point, yaw = grasp_point(arm)
    reset_move = move_to(arm, list(point), yaw=start_yaw, pitch=90,
                         frame='grasp', on_stall='return')
    if reset_move['status'] != 'tracking_reached':
        return {'status': 'reset_failed', 'motion': reset_move}
    approach = move_to(
        arm, [before['center_xyz'][0], before['center_xyz'][1],
              before['rim_z'] - grasp_below_rim],
        yaw=start_yaw, pitch=90, frame='grasp', precision=True,
        stop_on_contact=True, on_stall='return')
    if approach['status'] not in ['tracking_reached', 'blocked']:
        return {'status': 'approach_failed', 'motion': approach}
    grip = set_gripper(arm, 'close')
    if grip.get('holding') != 'yes':
        return {'status': 'empty_grasp', 'grip': grip}
    held = inspect('opening', label, camera=camera)
    if held.get('method') != 'rim_circle_inner':
        return {'status': 'unreliable_held_rim', 'measurement': held}
    point, yaw = grasp_point(arm)
    correction = np.asarray(bolt_xy) - np.asarray(held['center_xyz'][:2])
    if np.linalg.norm(correction) > max_correction_m:
        return {'status': 'large_alignment_error',
                'correction': list(correction), 'held': held}
    align = move_to(
        arm, [point[0] + correction[0], point[1] + correction[1], point[2]],
        yaw=start_yaw, pitch=90, frame='grasp', precision=True,
        stop_on_contact=True, on_stall='return')
    if align['status'] != 'tracking_reached':
        return {'status': 'align_failed', 'motion': align}
    point, yaw = grasp_point(arm)
    stroke = screw_down(arm, list(point), yaw=yaw, strokes=1,
                         stroke_deg=stroke_deg, segment_deg=segment_deg,
                         sweep=sweep)
    after = inspect('opening', label, camera=camera)
    if after.get('method') != 'rim_circle_inner':
        return {'status': 'unreliable_after_rim', 'before': before,
                'after': after, 'stroke': stroke}
    return {'status': 'measured', 'before': before, 'after': after,
            'rim_descent': before['rim_z'] - after['rim_z'],
            'grip_width': grip['width'], 'correction': list(correction),
            'stroke': stroke}


# ==== nut_transfer

def measure_nearest(label, camera, seed_xyz, max_distance=0.045):
    """Choose a nearby current mask; caller still verifies nut/bolt identity."""
    result = locate(label, camera=camera, max_objects=6)
    candidates = result.get('objects', [])
    if not candidates:
        return {'status': 'not_found', 'measurement': result}
    chosen = min(candidates, key=lambda item: np.linalg.norm(
        np.asarray(item['object_pose']['center_xyz'][:2]) -
        np.asarray(seed_xyz[:2])))
    distance = float(np.linalg.norm(
        np.asarray(chosen['object_pose']['center_xyz'][:2]) -
        np.asarray(seed_xyz[:2])))
    if distance > max_distance:
        return {'status': 'ambiguous', 'distance': distance,
                'measurement': result}
    return {'status': 'located', 'ref': chosen['ref'], 'xyz': chosen['xyz'],
            'object_pose': chosen['object_pose'], 'distance': distance}


def transfer_nut(arm, source_xyz, destination_xy, support_z,
                 label='nut', carry_clearance=0.10):
    """Transfer an upright table-supported nut to a shared table site."""
    view = look_down(arm, source_xyz, yaw=0)
    if view['status'] != 'tracking_reached':
        return {'status': 'view_failed', 'view': view}
    measured = measure_nearest(label, view['camera'], source_xyz)
    if measured['status'] != 'located':
        return {'status': 'measurement_failed', 'measurement': measured}
    pose = measured['object_pose']
    checkpoint('nut_transfer_before', 'mark')
    grasp = pick(arm, pose, yaw=pose['grasp_yaw'], lift=carry_clearance,
                 label='nut_transfer')
    if grasp['status'] != 'lifted':
        return {'status': 'pick_failed', 'grasp': grasp}
    checkpoint('nut_transfer_held', 'lift_retained', arm=arm,
               before='nut_transfer_before', source=pose['center_xyz'],
               support_z=support_z)
    opening = float(get_observation()['state'][arm + '_ee_joint_state'][0])
    if opening < 0.1:
        return {'status': 'marginal_grip', 'opening': opening, 'grasp': grasp}
    bottom_offset = grasp['grasp_z'] - support_z
    result = place(
        arm, [destination_xy[0], destination_xy[1],
              support_z + bottom_offset + 0.003],
        yaw=grasp['yaw'], clearance=carry_clearance, label='nut_handoff')
    return {'status': result['status'], 'measurement': measured,
            'grasp': {key: grasp[key] for key in
                      ['status', 'grasp_z', 'yaw', 'pitch']},
            'opening': opening, 'placement': result}


# ==== ratchet

def ratchet_stroke(arm, contact_xyz, yaw, stroke_deg=-120, feed_m=0.001,
                   segment_deg=60, clearance_m=0.008, reserve_native=60):
    """One tested regrasp/turn/release cycle; the caller verifies actual nut depth."""
    start_used = budget_panel()['native_steps_used']
    contact = np.asarray(contact_xyz, dtype=float)
    hover = contact.copy()
    hover[2] += clearance_m
    stages = {}
    stages['open'] = set_gripper(arm, 'open', reserve_native=reserve_native)
    stages['reset'] = move_to(
        arm, hover, yaw=yaw, pitch=90, frame='grasp',
        reserve_native=reserve_native, on_stall='return', label='ratchet_reset')
    if stages['reset']['status'] != 'tracking_reached':
        return {'status': 'reset_failed', 'stages': stages}
    stages['lower'] = move_to(
        arm, contact, yaw=yaw, pitch=90, frame='grasp', precision=True,
        stop_on_contact=True, reserve_native=reserve_native,
        on_stall='return', label='ratchet_regrasp')
    if stages['lower']['status'] not in ['tracking_reached', 'blocked']:
        return {'status': 'lower_failed', 'stages': stages}
    stages['close'] = set_gripper(arm, 'close', reserve_native=reserve_native)
    if stages['close']['holding'] != 'yes':
        return {'status': 'missed', 'stages': stages}
    actual, actual_yaw = grasp_point(arm)
    turn = screw_down(
        arm, actual, yaw=actual_yaw, strokes=1, stroke_deg=stroke_deg,
        segment_deg=segment_deg, sweep=feed_m, regrasp_lift=clearance_m)
    return {'status': 'stroke_returned', 'turn': turn,
            'holding_before_turn': stages['close']['holding'],
            'calls': budget_panel()['native_steps_used'] - start_used}
