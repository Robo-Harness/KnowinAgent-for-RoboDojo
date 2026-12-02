"""Held-object offsets, release targets and rigid grasp-frame points. Include geometry and guards first.

Geometry only (measure_held also locates). Valid while the attachment is rigid and unchanged: re-measure after
any slip, regrasp or suspicious opening change.
"""
import math
import numpy as np


def ee_quaternion(arm):
    """Current measured flange quaternion (wxyz) as a list, to keep an orientation unchanged."""
    return [float(v) for v in finite_vector(get_observation()['state'][arm + '_ee_pose'], 7, 'ee_pose')[3:]]


def finger_opening(arm):
    """Measured finger opening (1 open, about 0 closed on nothing). Read it; never send it back as a command."""
    return float(get_observation()['state'][arm + '_ee_joint_state'][0])


def grasp_frame(arm):
    """(grasp-point xyz, 3x3 flange rotation) from the current measured EE pose and GRASP_OFFSET."""
    pose = finite_vector(get_observation()['state'][arm + '_ee_pose'], 7, arm + '_ee_pose')
    rotation = quat_matrix(pose[3:])
    return pose[:3] + rotation @ finite_vector(GRASP_OFFSET, 3, 'GRASP_OFFSET'), rotation


def to_grasp_frame(points_world, grasp_xyz, rotation):
    """World point(s) (3,) or (n, 3) expressed in a grasp frame (rigid held features: tips, pins, bottoms)."""
    points = np.asarray(points_world, dtype=float)
    if points.shape[-1:] != (3,) or points.ndim > 2 or not np.all(np.isfinite(points)):
        raise ValueError('world points must be finite (3,) or (n, 3)')
    origin = finite_vector(grasp_xyz, 3, 'grasp_xyz')
    return (points - origin) @ proper_rotation(rotation)


def from_grasp_frame(points_local, grasp_xyz, rotation):
    """Grasp-frame point(s) back to world through another (e.g. current or planned) grasp pose."""
    points = np.asarray(points_local, dtype=float)
    if points.shape[-1:] != (3,) or points.ndim > 2 or not np.all(np.isfinite(points)):
        raise ValueError('local points must be finite (3,) or (n, 3)')
    return points @ proper_rotation(rotation).T + finite_vector(grasp_xyz, 3, 'grasp_xyz')


def measure_held(arm, text, *, camera=None, pixel=None, max_offset_m=0.02, max_height_gap_m=0.035):
    """Locate the held object: the instance nearest the grasp XY whose top is near the grasp height.

    offset_xy = held centre - grasp point, at the current wrist yaw. camera defaults to the arm's wrist camera.
    """
    view = ('wrist_l' if arm == 'left' else 'wrist_r') if camera is None else camera
    grasp, yaw = grasp_point(arm)
    grasp = finite_vector(grasp, 3, 'grasp point')
    if pixel is None:
        found = locate(text, camera=view, max_objects=5)
    else:
        found = locate(text, camera=view, pixel=list(pixel), max_objects=1)
    objects = [o for o in found.get('objects') or [] if o.get('object_pose') is not None]
    base = {'pose': None, 'offset_xy': None, 'grasp_xyz': grasp.tolist(), 'yaw': float(yaw), 'camera': view}
    if not objects:
        return dict(base, status='not_visible')
    rows = []
    for obj in objects:
        center = np.asarray(obj['object_pose']['center_xyz'], dtype=float)
        rows.append((float(np.linalg.norm(center[:2] - grasp[:2])), obj))
    distance, chosen = min(rows, key=lambda row: row[0])
    pose = chosen['object_pose']
    offset = (np.asarray(pose['center_xyz'][:2], dtype=float) - grasp[:2]).tolist()
    gap = float(pose['top_z']) - float(grasp[2])
    result = dict(base, status='measured', pose=pose, ref=chosen.get('ref'), offset_xy=offset,
                  offset_m=round(distance, 4), top_above_grasp_m=round(gap, 4))
    if distance > float(max_offset_m):
        result['status'] = 'held_offset_uncertain'
    elif abs(gap) > float(max_height_gap_m):
        result['status'] = 'held_height_uncertain'
    return result


def below_grasp_from_pick(pick_result, *, source_pose=None, source_support_z=None):
    """Held object's bottom below the grasp point = pick grasp_z - source support (0 < x <= height)."""
    if source_support_z is None and source_pose is None:
        raise ValueError('source_pose or source_support_z required')
    grasp_z = float(pick_result['grasp_z'])
    if source_support_z is None:
        support = float(source_pose['top_z']) - float(source_pose['height_m'])
    else:
        support = float(source_support_z)
    below = grasp_z - support
    limit = float(source_pose['height_m']) + 1e-9 if source_pose is not None else math.inf
    if not math.isfinite(below) or not 0 < below <= limit:
        raise ValueError('grasp height is not inside the source object: ' + str(round(below, 4)))
    return below


def below_grasp_from_held(grasp_z, held_top_z, physical_height):
    """Bottom below the grasp from the held top and the object's physical height (not a suspended height_m)."""
    height = float(physical_height)
    below = float(grasp_z) - (float(held_top_z) - height)
    if not math.isfinite(below) or height <= 0 or not 0 < below <= height + 1e-9:
        raise ValueError('held top and physical height disagree with the grasp height: ' + str(round(below, 4)))
    return below


def release_target(target_xy, support_top_z, below_grasp, *, offset_xy=(0.0, 0.0), turn_deg=0.0,
                   gap=0.003, max_offset_m=None):
    """Grasp point at release: [target - R(turn) * offset, support_top + below_grasp + gap].

    offset_xy = held centre (or feature) - grasp point, measured before the turn; turn_deg = release yaw -
    current yaw (counter-clockwise positive, e.g. release_yaw(...) - current yaw).
    """
    target = finite_vector(target_xy, 2, 'target_xy')
    offset = finite_vector(offset_xy, 2, 'offset_xy')
    values = [float(support_top_z), float(below_grasp), float(turn_deg), float(gap)]
    if not all(math.isfinite(v) for v in values) or values[1] <= 0 or values[3] < 0:
        raise ValueError('finite support, positive below_grasp and nonnegative gap required')
    angle = math.radians(values[2])
    rotated = np.array([math.cos(angle) * offset[0] - math.sin(angle) * offset[1],
                        math.sin(angle) * offset[0] + math.cos(angle) * offset[1]])
    magnitude = float(np.linalg.norm(offset))
    result = {'status': 'ready', 'rotated_offset_xy': rotated.tolist(), 'offset_m': round(magnitude, 4),
              'xyz': [float(target[0] - rotated[0]), float(target[1] - rotated[1]),
                      values[0] + values[1] + values[3]]}
    if max_offset_m is not None and magnitude > float(max_offset_m):
        result.update(status='held_offset_uncertain', xyz=None)
    return result


def insertion_targets(hole_xyz, below_grasp, *, entry_clearance=0.01, depth):
    """Grasp-point targets above (entry) and at (seated) a hole for an upright rigid hold; depth is required."""
    hole = finite_vector(hole_xyz, 3, 'hole_xyz')
    values = [float(below_grasp), float(entry_clearance), float(depth)]
    if not all(math.isfinite(v) for v in values) or values[0] <= 0 or values[1] < 0 or values[2] <= 0:
        raise ValueError('positive below_grasp and depth, nonnegative clearance required')
    return {'status': 'geometry_ready',
            'entry_grasp': (hole + [0.0, 0.0, values[0] + values[1]]).tolist(),
            'seated_grasp': (hole + [0.0, 0.0, values[0] - values[2]]).tolist(),
            'predicted_bottom_z': float(hole[2] - values[2]),
            'descent_m': values[1] + values[2]}
