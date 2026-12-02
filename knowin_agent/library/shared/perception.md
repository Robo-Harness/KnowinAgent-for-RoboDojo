# perception.py

Relocate exactly one instance near where it is expected, rewrite `object_pose` dicts to grasp a different
place, and measure a planar footprint from a caller-computed mask. Needs `geometry.py` and `guards.py`; uses the
namespace `locate` and `look_down`. Only `wrist_relocate` moves (through `look_down`).

## Functions

- `locate_near(text, expected_xy, *, cameras=('head',), tolerance=0.02, max_objects=10, reference_pose=None,
  size_ratio=(0.6, 1.6))`: for each camera in order, the instances within `tolerance` (XY metres) of an
  independently expected position. Exactly one → `located` (`object_pose`, `ref`, `xyz`, `camera`,
  `distance_m`); more than one → `ambiguous`; none in any camera → `not_found`. With `reference_pose`, a
  length or width ratio outside `size_ratio` → `size_mismatch`. `object_pose` is always present (None when not
  located), so nothing indexes a missing result.
- `wrist_relocate(arm, text, expected_xyz, *, view_height=None, view_yaw=None, tolerance=0.04,
  max_camera_tilt_deg=None, reference_pose=None, label='relocate')`: `look_down` above the expected point (its
  move returns on stall), then `locate_near` with that wrist camera. Adds `view_failed` and `view_tilted`.
- `retarget_pose(pose, *, center_xy=None, grasp_yaw=None, top_z=None, support_z=None)`: copy of an
  `object_pose` with a new centre, grasp yaw, top and/or bottom; `height_m` and the centre z are recomputed
  (`top_z` alone keeps the bottom). The result goes straight to native `pick`.
- `axis_grasp_pose(pose, end_a_xyz, end_b_xyz, *, fraction=0.5, min_axis_m=0.015)`: grasp across a measured
  axis at `fraction` from end a. `grasp_yaw = axis + 90` (plus the yaw/heading offset implied by the source pose's
  own `grasp_yaw` and `closing_heading_deg`, zero on robots where they coincide). Horizontal axis shorter than
  `min_axis_m` → `axis_ambiguous`. Replaces `elongated_grasp_*`.
- `mask_plane_footprint(observation, camera, mask, plane_z, *, roi=None, min_pixels=50, quantile=0.002,
  angle_step_deg=0.25, expected_size_m=None, size_tolerance_m=0.005)`: projects the mask's pixels onto world
  `z = plane_z` and fits a minimum-area rectangle: `center_xy`, `long_axis_deg` (mod 180),
  `directed_axis_deg` (along the long axis, away from the side holding more of the mask), `length_m`,
  `width_m`, `pixels`. Statuses `measured` | `insufficient_pixels` | `invalid_mask` | `invalid_roi` |
  `invalid_projection` | `footprint_mismatch`. The mask (colour thresholds, region) is the caller's decision.
- `size_ratio_ok(pose, reference_pose, size_ratio)`: helper behind the size check.

## Proves / Does not prove

**Proves:** uniqueness of a candidate near an expectation, consistent pose-dict arithmetic, footprint geometry
of the supplied mask on the supplied plane.
**Does not prove:** identity (colour, face, digit), that the expected position was right, or that the mask
is the whole unoccluded object. The footprint centre is the bounding-box centre, not a model origin.

## Evidence

| Cluster | Sources | Test runs |
| --- | --- | --- |
| I relocate near (6 tasks) | make_kong `locate_tile_near` (unique or `ambiguous`), fasten_screws `measure_nearest`, classify_objects_by_language `wrist_pick` (size check; non-champion 40/100/100), play_stacking_toy `acquire_ring`, cover_blocks, classify_objects `ring_center_pose` | fasten 100×3, make_kong 100/100/—, cover 100×3, classify 100×3 |
| L pose-dict retargeting (4+3 tasks) | solve_equation `bar_grasp_pose` (26 calls), imitate_sorting_sequence `transverse_region_pose`, insert_tubes `tube_axis_grasp` (23), stack_bowls `bowl_rim_geometry` (11); also `ring_center_pose`, `conveyor_lead_pose`, `settled_rim_pick`, `square_source_geometry` | 100×3 each |
| N mask footprint | push_T `measure_t_outline` (51 + 9 calls, colour thresholds removed) | 6 runs, all 100 |
| failure mode | `'NoneType' object is not subscriptable` after a `not_found` locate | 12 times in 8 tasks |

Offline tests: `tests/shared_library/test_shared_perception.py`.
