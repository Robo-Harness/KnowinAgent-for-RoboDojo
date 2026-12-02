# held_object.py

Where to put the grasp point so that a held object lands on a target, measured from the pick or from the hand,
plus rigid grasp-frame points (pins, tips, tube bottoms). Needs `geometry.py` and `guards.py`; uses the
namespace `get_observation`, `grasp_point`, `locate` and the constant `GRASP_OFFSET`. Moves nothing.

## Functions

- `ee_quaternion(arm)`: current measured flange quaternion, for keeping an orientation unchanged.
- `finger_opening(arm)`: measured finger opening. Read only: never send it back as a gripper command.
- `grasp_frame(arm)`: `(grasp xyz, flange rotation)` from the current EE pose and `GRASP_OFFSET`.
- `to_grasp_frame(points_world, grasp_xyz, rotation)` / `from_grasp_frame(points_local, grasp_xyz, rotation)`:
  rigid features measured at one grasp pose, re-expressed at another (planned or current) grasp pose.
- `measure_held(arm, text, *, camera=None, pixel=None, max_offset_m=0.02, max_height_gap_m=0.035)`: locate
  with the arm's wrist camera (or `camera`), take the instance nearest the grasp XY. `offset_xy` = held centre −
  grasp point at the current wrist yaw. Statuses `measured` | `not_visible` | `held_offset_uncertain` |
  `held_height_uncertain`.
- `below_grasp_from_pick(pick_result, *, source_pose=None, source_support_z=None)`: bottom below the grasp =
  `grasp_z − source support`; raises unless `0 < x ≤ height`. Works with native `pick` and `pick_verified`
  results.
- `below_grasp_from_held(grasp_z, held_top_z, physical_height)`: from a held top and the object's physical
  height (never a suspended `height_m`).
- `release_target(target_xy, support_top_z, below_grasp, *, offset_xy=(0, 0), turn_deg=0.0, gap=0.003,
  max_offset_m=None)`: the one release formula
  `xyz = [target − R(turn)·offset, support_top + below_grasp + gap]`. `turn_deg` = release yaw − current yaw
  (counter-clockwise positive), for example `release_yaw(...) − grasp_point(arm)[1]`. With `max_offset_m`, a
  larger offset returns `held_offset_uncertain` and `xyz=None`.
- `insertion_targets(hole_xyz, below_grasp, *, entry_clearance=0.01, depth)`: entry and seated grasp points
  above/in a hole for an upright rigid hold. `depth` has no default: it is the task's rule.

## Proves / Does not prove

**Proves:** the release arithmetic. The rotation sign is tested against six scored task formulas
(arrange_largest_number, stack_blocks ×2, solve_equation, swap_blocks, play_stacking_toy).
**Does not prove:** that the attachment is rigid or unchanged since the measurement, that the offset
measurement saw the right instance, or that the target support is free. Re-measure after any slip or regrasp.

## Evidence

| Cluster | Sources | Test runs |
| --- | --- | --- |
| B held-offset release (16 tasks) | build_tower `tower_place` (31 calls), play_stacking_toy `bore_release_target` (29), arrange_largest_number `digit_release_target` (20), swap_blocks `square_release_geometry` (11), stack_blocks `measured_block_release` / `stack_release_geometry` (10), sweep_blocks `held_release_target`, solve_equation `upright_release_target`, play_tic_tac_toe `ring_release_target`, fill_egg_holder, cover_blocks, put_bottles, swap_T | all 100 except fill_egg_holder 10/90/0 and play_stacking_toy s35 = 60 |
| K rigid held frame | plug_in_charger `charger_pin_geometry` / `charger_tip_estimate` (47 calls), insert_tubes `upright_insertion_targets` (22; its fixed 0.045 m depth rule removed) | 100×3 each |
| lessons | 23 runs record the 3 mm release gap; 13 mention held-offset compensation | — |

Offline tests: `tests/shared_library/test_shared_held_object.py`.
