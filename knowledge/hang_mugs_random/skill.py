"""Task skill code for hang_mugs_random: preloaded after the shared library into every program; see SKILL.md §4."""

import math
import numpy as np


# ==== end_pick

"""Separate side-mug pickup from rotation; uses shared/geometry.py first."""


def pick_mug_end(arm, pose, mouth_heading_deg, depth, lift, label='mug_end'):
    """Pinch rim-to-bottom along a measured bottom-to-mouth heading in world XY."""
    values = finite_vector([mouth_heading_deg, depth, lift], 3, 'end_parameters')
    if values[1] <= 0 or values[2] <= 0 or values[1] >= float(pose['height_m']):
        return {'status': 'invalid_end_geometry'}
    picked = pick(arm, pose, yaw=float(values[0]), depth=float(values[1]),
                  lift=float(values[2]), label=label)
    return {'status': picked['status'], 'pick': picked,
            'verification': 'Inspect both solid end contacts and actual table clearance.'}


def rotate_mug_end(arm, pick_result, mouth_heading_deg, target_xyz, final_yaw,
                   label='mug_end_rotate'):
    """Rotate a verified vertical end pick in clear space; never retries a failed lift."""
    target = finite_vector(target_xyz, 3, 'target_xyz').tolist()
    values = finite_vector([mouth_heading_deg, final_yaw], 2, 'headings')
    if pick_result.get('status') != 'lifted':
        return {'status': 'pick_failed_reassess_before_motion'}
    if abs(float(pick_result['pitch']) - 90.0) > 2.0:
        return {'status': 'tilted_pick_requires_measured_rotation'}
    sign = math.cos(math.radians(float(pick_result['yaw']) - values[0]))
    roll = -90.0 if sign > 0 else 90.0
    reach = check_reach(target, yaw=float(values[1]), pitch=0.0, roll=roll,
                        frame='grasp', arms=(arm,))[arm]
    if reach.get('reachable') is not True:
        return {'status': 'rotation_unreachable_holding', 'reach': reach}
    moved = move_to(arm, target, yaw=float(values[1]), pitch=0.0, roll=roll,
                    frame='grasp', path='line', on_stall='return', label=label)
    return {'status': 'rotated_unverified' if moved.get('status') == 'tracking_reached'
            else 'rotation_failed', 'motion': moved, 'roll': roll,
            'yaw': float(values[1]), 'pitch': 0.0,
            'verification': 'Inspect mouth direction and rigid retention; preserve full quaternion.'}


# ==== mug_body

"""Measured body pick; uses shared/geometry.py first. No import-time actions."""


def mug_body_pick(arm, body_pose, mouth_xy, closing_yaw, depth, lift,
                  label='mug_body'):
    """Use a current, visually confirmed mouth centre; return the complete pick receipt."""
    xy = finite_vector(mouth_xy, 2, 'mouth_xy')
    values = finite_vector([closing_yaw, depth, lift], 3, 'pick_parameters')
    pose = dict(body_pose)
    height = float(pose['height_m'])
    if not 0 < values[1] < height or values[2] <= 0:
        return {'status': 'invalid_pick_geometry'}
    pose['center_xyz'] = [float(xy[0]), float(xy[1]), pose['center_xyz'][2]]
    picked = pick(arm, pose, yaw=float(values[0]), depth=float(values[1]),
                  lift=float(values[2]), label=label)
    return {'status': picked['status'], 'pick': picked, 'pose': pose,
            'verification': 'Confirm actual lift and a free handle aperture in images.'}


# ==== mug_geometry

"""Geometry only; uses shared/geometry.py first. All positions are world metres."""


def mug_body_entry_rotation(yaw, pitch):
    """Tested zero-roll body-carry convention: Rz(90 + yaw) times Ry(pitch), degrees."""
    angles = np.radians(finite_vector([90.0 + float(yaw), pitch], 2, 'angles'))
    a, b = angles
    return np.array([[np.cos(a), -np.sin(a), 0],
                     [np.sin(a), np.cos(a), 0], [0, 0, 1]]) @ np.array(
                         [[np.cos(b), 0, np.sin(b)], [0, 1, 0],
                          [-np.sin(b), 0, np.cos(b)]])


def measure_mug_features(observation_a, camera_a, pixels_a,
                         observation_b, camera_b, pixels_b, max_ray_gap_m=0.004):
    """Match named tip/shaft/hole features in two saved calibrated views."""
    if not pixels_a or set(pixels_a) != set(pixels_b):
        return {'status': 'feature_names_mismatch'}
    measured = {}
    for name in pixels_a:
        measured[name] = triangulate_pixels(
            observation_a, camera_a, pixels_a[name],
            observation_b, camera_b, pixels_b[name], max_ray_gap_m=max_ray_gap_m)
    ok = all(value['status'] == 'triangulated' for value in measured.values())
    return {'status': 'measured_conditional_on_pixel_match' if ok
            else 'feature_measurement_failed', 'features': measured}


def mug_entry_target(grasp_xyz, rotation_now, handle_xyz, rotation_goal,
                      peg_tip_xyz, peg_inner_xyz, standoff_m):
    """Rigid handle-offset entry calculation used in the successful body-grasp approach."""
    grasp = finite_vector(grasp_xyz, 3, 'grasp_xyz')
    handle = finite_vector(handle_xyz, 3, 'handle_xyz')
    tip = finite_vector(peg_tip_xyz, 3, 'peg_tip_xyz')
    inner = finite_vector(peg_inner_xyz, 3, 'peg_inner_xyz')
    now = proper_rotation(rotation_now)
    goal = proper_rotation(rotation_goal)
    gap = float(finite_vector([standoff_m], 1, 'standoff_m')[0])
    length = float(np.linalg.norm(tip - inner))
    if length <= 0 or gap <= 0:
        return {'status': 'invalid_entry_geometry'}
    outward = (tip - inner) / length
    local_handle = now.T @ (handle - grasp)
    desired = tip + gap * outward
    return {'status': 'target_computed', 'xyz': (desired - goal @ local_handle).tolist(),
            'desired_handle_xyz': desired.tolist(), 'inward': (-outward).tolist(),
            'precondition': 'Rigid attachment; remeasure handle after actual rotation.'}


def mug_feature_translation(grasp_xyz, handle_xyz, desired_handle_xyz,
                            max_translation_m=0.08):
    """Bounded fixed-orientation correction; no robot action or seating claim."""
    grasp = finite_vector(grasp_xyz, 3, 'grasp_xyz')
    handle = finite_vector(handle_xyz, 3, 'handle_xyz')
    desired = finite_vector(desired_handle_xyz, 3, 'desired_handle_xyz')
    limit = float(finite_vector([max_translation_m], 1, 'max_translation_m')[0])
    if limit <= 0:
        return {'status': 'invalid_translation_limit'}
    delta = desired - handle
    distance = float(np.linalg.norm(delta))
    if distance > limit:
        return {'status': 'translation_limit', 'distance_m': distance}
    return {'status': 'target_computed', 'xyz': (grasp + delta).tolist(),
            'delta_m': delta.tolist(), 'distance_m': distance,
            'precondition': 'Same measured orientation and rigid retained object.'}


def mug_shaft_orientation(peg_tip_xyz, peg_root_xyz, pitch, branch):
    """Candidate with gripper Y parallel to a measured shaft; no motion or reach claim.

    Only applies when the retained handle-hole normal is parallel to gripper Y.
    branch must be +1 or -1; compare both complete routes with check_reach.
    """
    tip = finite_vector(peg_tip_xyz, 3, 'peg_tip_xyz')
    root = finite_vector(peg_root_xyz, 3, 'peg_root_xyz')
    p = float(finite_vector([pitch], 1, 'pitch')[0])
    shaft = tip - root
    length = float(np.linalg.norm(shaft))
    if branch not in (-1, 1) or length < 1e-6 or abs(p) >= 89.9:
        return {'status': 'invalid_orientation_geometry'}
    outward = shaft / length
    horizontal = float(np.linalg.norm(outward[:2]))
    if horizontal < 1e-6:
        return {'status': 'vertical_shaft_unsupported'}
    pr = np.radians(p)
    yaw_arg = np.tan(pr) * outward[2] / horizontal
    roll_arg = outward[2] / np.cos(pr)
    if abs(yaw_arg) > 1 or abs(roll_arg) > 1:
        return {'status': 'pitch_incompatible_with_shaft'}
    yaw = np.degrees(np.arctan2(outward[1], outward[0])
                     + branch * np.arccos(yaw_arg)) - 90.0
    roll = -branch * np.degrees(np.arcsin(roll_arg))
    rr = np.radians(roll)
    rx = np.array([[1, 0, 0], [0, np.cos(rr), -np.sin(rr)],
                   [0, np.sin(rr), np.cos(rr)]])
    rotation = mug_body_entry_rotation(yaw, p) @ rx
    return {'status': 'orientation_computed', 'yaw': wrap_degrees(yaw),
            'pitch': p, 'roll': float(roll), 'rotation': rotation.tolist(),
            'outward': outward.tolist(),
            'precondition': 'Rigid handle normal parallel to gripper Y; remeasure after rotation.'}


def mug_thread_targets(grasp_xyz, handle_xyz, peg_tip_xyz, peg_root_xyz,
                       rotation, standoff_m, penetration_m, withdrawal_m):
    """Fixed-orientation entry, threading and reverse-tool withdrawal targets.

    All distances are explicit measured choices, not recommended constants.
    Reach-check every target; inspect threading before release and clearance afterward.
    """
    grasp = finite_vector(grasp_xyz, 3, 'grasp_xyz')
    handle = finite_vector(handle_xyz, 3, 'handle_xyz')
    tip = finite_vector(peg_tip_xyz, 3, 'peg_tip_xyz')
    root = finite_vector(peg_root_xyz, 3, 'peg_root_xyz')
    rot = proper_rotation(rotation)
    distances = finite_vector([standoff_m, penetration_m, withdrawal_m], 3, 'distances')
    length = float(np.linalg.norm(tip - root))
    if length < 1e-6 or np.any(distances <= 0) or distances[1] >= length:
        return {'status': 'invalid_thread_geometry'}
    outward = (tip - root) / length
    entry = grasp + tip + distances[0] * outward - handle
    inserted = entry - (distances[0] + distances[1]) * outward
    retreat = inserted - distances[2] * rot[:, 0]
    return {'status': 'targets_computed', 'entry_xyz': entry.tolist(),
            'insert_xyz': inserted.tolist(), 'retreat_xyz': retreat.tolist(),
            'inward': (-outward).tolist(),
            'precondition': 'Fresh simultaneous geometry, rigid grip, clear finger withdrawal.'}


def mug_shaft_axis(observation_a, camera_a, line_a, observation_b, camera_b,
                   line_b, outward_hint, min_plane_angle_deg=15.0):
    """Intersect calibrated image-line planes; inner pixels need not correspond.

    Each line is two native-resolution pixels on the SAME straight shaft centreline.
    outward_hint is a measured/coarse world direction used only to choose the sign.
    No position, peg identity, collision clearance, or physical threading is verified.
    """
    points_a = np.asarray(line_a, dtype=float)
    points_b = np.asarray(line_b, dtype=float)
    hint = finite_vector(outward_hint, 3, 'outward_hint')
    minimum = float(finite_vector([min_plane_angle_deg], 1, 'minimum_angle')[0])
    if (points_a.shape != (2, 2) or points_b.shape != (2, 2)
            or not np.all(np.isfinite(points_a)) or not np.all(np.isfinite(points_b))
            or np.linalg.norm(hint) < 1e-9 or not 0 < minimum < 90):
        return {'status': 'invalid_axis_inputs'}
    normals = []
    for observation, camera, points in ((observation_a, camera_a, points_a),
                                         (observation_b, camera_b, points_b)):
        ray_a = pixel_ray(observation, camera, points[0])[1]
        ray_b = pixel_ray(observation, camera, points[1])[1]
        normal = np.cross(ray_a, ray_b)
        length = float(np.linalg.norm(normal))
        if length < 1e-5:
            return {'status': 'image_line_too_short'}
        normals.append(normal / length)
    axis = np.cross(normals[0], normals[1])
    sine = float(np.linalg.norm(axis))
    angle = float(np.degrees(np.arcsin(np.clip(sine, 0, 1))))
    if angle < minimum:
        return {'status': 'weak_plane_intersection', 'plane_angle_deg': angle}
    axis = axis / sine
    if float(np.dot(axis, hint)) < 0:
        axis = -axis
    return {'status': 'measured_direction_conditional_on_line_match',
            'outward_axis': axis.tolist(), 'plane_angle_deg': angle,
            'verification': 'Same physical shaft in both views; independently locate tip.'}


def mug_observer_candidates(observation, arm, camera, target_world,
                            orientations_deg, distances_m):
    """Preflight aimed wrist views including roll. Returns candidates; moves nothing.

    orientations_deg rows are (yaw,pitch,roll) in the robot convention.
    The caller supplies directions appropriate to current occlusion and finger clearance.
    Endpoint IK does not test the path or visibility.
    """
    if arm not in ('left', 'right'):
        return {'status': 'invalid_view_inputs', 'candidates': []}
    target = finite_vector(target_world, 3, 'view_target')
    pose = finite_vector(observation['state'][arm + '_ee_pose'], 7, 'ee_pose')
    orientations = np.asarray(orientations_deg, dtype=float)
    distances = np.asarray(distances_m, dtype=float)
    if (arm not in ('left', 'right') or orientations.ndim != 2
            or orientations.shape[1] != 3 or distances.ndim != 1
            or not len(orientations) or not len(distances)
            or not np.all(np.isfinite(orientations))
            or not np.all(np.isfinite(distances)) or np.any(distances <= 0)):
        return {'status': 'invalid_view_inputs', 'candidates': []}
    intrinsics, transform = camera_matrices(observation, camera)
    now = quat_matrix(pose[3:])
    mount = now.T @ (transform[:3, 3] - pose[:3])
    optical = now.T @ transform[:3, 2]
    candidates = []
    for yaw, pitch, roll in orientations:
        angle = np.radians(roll)
        rx = np.array([[1, 0, 0], [0, np.cos(angle), -np.sin(angle)],
                       [0, np.sin(angle), np.cos(angle)]])
        rotation = mug_body_entry_rotation(yaw, pitch) @ rx
        for distance in distances:
            camera_origin = target - distance * (rotation @ optical)
            flange = camera_origin - rotation @ mount
            reach = check_reach(flange.tolist(), yaw=float(yaw), pitch=float(pitch),
                                roll=float(roll), frame='ee', arms=(arm,))[arm]
            if reach['reachable'] is True:
                candidates.append({'xyz': flange.tolist(), 'yaw': float(yaw),
                                   'pitch': float(pitch), 'roll': float(roll),
                                   'frame': 'ee', 'camera_xyz': camera_origin.tolist(),
                                   'distance_m': float(distance),
                                   'joint_travel_deg': reach['joint_travel_deg']})
    candidates.sort(key=lambda value: value['joint_travel_deg'])
    return {'status': 'candidates_found' if candidates else 'no_reachable_view',
            'candidates': candidates,
            'verification': 'Gate by visibility and finger/path clearance before moving.'}


# ==== rim_pick

"""Measured single-wall pinch; uses shared/geometry.py first."""


def pick_mug_rim(arm, mug_pose, rim_xy, rim_top_z, closing_yaw,
                 depth, opening, lift, label='mug_rim'):
    """One finger inside, one outside a confirmed clear wall; no automatic carry."""
    xy = finite_vector(rim_xy, 2, 'rim_xy')
    values = finite_vector([rim_top_z, closing_yaw, depth, opening, lift],
                           5, 'rim_parameters')
    support = float(mug_pose['top_z']) - float(mug_pose['height_m'])
    height = float(values[0]) - support
    if not 0 < values[2] < height or not 0 < values[3] <= 1 or values[4] <= 0:
        return {'status': 'invalid_rim_geometry'}
    pose = dict(mug_pose)
    pose['center_xyz'] = [float(xy[0]), float(xy[1]), (values[0] + support) / 2]
    pose['top_z'] = float(values[0])
    pose['height_m'] = height
    pose['grasp_yaw'] = float(values[1])
    picked = pick(arm, pose, yaw=float(values[1]), depth=float(values[2]),
                  opening=float(values[3]), lift=float(values[4]), label=label)
    return {'status': picked['status'], 'pick': picked, 'pose': pose,
            'verification': 'Confirm wall contact, actual lift, and retention after tilt.'}
