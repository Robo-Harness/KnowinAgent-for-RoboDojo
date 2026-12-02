# transfer.py

Verified pick, guarded posture/carry stages, a staged place that stops at the first failed stage, and a batch
transfer. Needs `geometry.py`, `guards.py`, `held_object.py`; uses the namespace `check_reach`, `pick`,
`move_to`, `set_gripper`, `checkpoint`, `grasp_point`, `grasp_height`, `current_pitch`. Every move has
`frame='grasp'` (or the given frame), `on_stall='return'` and a `unique_label` name.

## Functions

- `preflight_route(arm, points, *, yaw=None, yaws=None, pitch=90.0, roll=0.0, quaternion=None, frame='grasp')`:
  `check_reach` for every point (no motion). With `yaws` (for example `equivalent_yaws(y)` or `y + 90k`), the yaw
  whose whole route is reachable with the least summed `joint_travel_deg`. Returns `reachable` (with `yaw`,
  `confirmed`) or `route_not_confirmed`.
- `pick_verified(arm, pose, *, support_z, yaw=None, depth=None, hover=0.05, lift=0.06, guarded_lift=True,
  preflight=True, min_opening=None, require_vertical=False, max_descend_error_m=None, reserve_native=None,
  label='pick')`: preflight grasp/hover/lift for yaw and yaw+180, refusing when native `pick` could choose the
  equivalent yaw whose route is unconfirmed; `pick(lift=0)`; `mark` after the fingers closed; a separate lift
  at the pick's yaw and pitch; `lift_retained`. Optional guards: pitch more than 1° from 90 (`tilted_grasp`), a
  short descent (`descend_short`), opening below `min_opening` (`retention_suspect`). Success is
  `lifted_unverified` with `yaw`, `pitch`, `grasp_z`, `opening`, `source_xyz`.
- `extend_lift(arm, target_z, *, source_xyz, support_z, target_xy=None, min_extension=0.025, label='extend')`:
  raise a held object keeping the exact current orientation; `extended_unverified`.
- `move_stages(arm, stages, *, frame='grasp', path='line', translation_step=None, rotation_step=None,
  pose_tolerance=0.008, retention=None, max_opening_drop=0.25, reserve_native=None, label='stages')`: stages
  `[{'xyz', 'quaternion' | 'yaw' + 'pitch' [+ 'roll']}]`; no orientation keeps the current quaternion. All
  stages are preflighted, then each move is followed by a `pose` checkpoint. `retention={'source_xyz',
  'support_z'}` adds a mark, `lift_retained` and an opening-drop test (`retention_changed`).
  `stages_reached` | `reach_unconfirmed[_holding]` | `stage_<i>_failed[_holding]`.
- `place_staged(arm, xyz, *, yaw=None, pitch=None, roll=None, quaternion=None, period=None, clearance=0.05,
  carry_z=None, waypoints=(), retreat=0.06, max_release_error_m=None, open_on_blocked=True, open_steps=6,
  retention=None, reserve_native=None, label='place')`: raise (current orientation) → waypoints → carry →
  precise lower (stop on contact) → release guard → open → retreat from the actual lowered point to
  `max(xyz z, actual z) + retreat`. Orientation: `quaternion`, or yaw/pitch/roll (missing pitch = current
  pitch), else the current flange quaternion: no implicit pitch 90. `period` with `yaw` tries yaw + k·period.
  Statuses: `released_unverified`, `released_retreat_failed`, `<stage>_failed_holding`, `<stage>_dropped`,
  `release_withheld_holding`, `contact_unverified_holding`, `route_not_confirmed_holding`.
- `transfer_object(arm, source_pose, target_xy, target_support_z, *, source_support_z=None, turn_deg=0.0,
  measure_held_text=None, gap=0.003, clearance=0.05, retreat=0.06, proven=False, label='transfer')`:
  `pick_verified` → (`measure_held`) → `release_target` → `place_staged` at the pick's yaw + `turn_deg` and pitch.
  `proven=False` (default) stops after the pick with the release geometry computed, for an image check.
- `stage_orientation(stage, default_quaternion)`: helper for `move_stages`.

## Proves / Does not prove

**Proves:** each stage reached its pose (or stopped and said which one did not); nothing after a failed stage
moved; the gripper did not open after a failed lower or a release-guard refusal; `lift_retained` passed.
**Does not prove:** that the object is held. `lift_retained` is a finger-opening heuristic (its receipt says
"no image test"), so held results end in `_unverified` and carry `'retention': 'finger_heuristic_only'`. Endpoint
reach does not certify a clear swept path. Placement accuracy needs a fresh measurement after release.

## Evidence

| Cluster | Sources | Test runs |
| --- | --- | --- |
| A verified pick (21 tasks) | sweep_blocks `guarded_cube_pick` (close, mark, guarded lift; 17 + 19 calls), put_bottles `horizontal_bottle_pick` (both yaws, least travel), build_tower `tower_verify_pick`, sort_nesting_dolls `transfer_upright_doll` (tilt stop), cover_blocks, make_kong, stack_bowls, play_stacking_toy, imitate_sorting_sequence | 100×3 except play_stacking_toy 60/100/100 |
| C staged place (9 tasks + P1–P4 from 11 tasks) | imitate_sorting_sequence `place_retained`, arrange_largest_number `place_held_digit`, swap_blocks low route, fill_egg_holder `release_egg_tilted` / `place_egg_measured`, play_stacking_toy retreat reporting | 100×3 except fill_egg_holder 10/90/0 |
| D oriented carry (6 tasks) | put_bottles `carry_bottle_inward` (current quaternion), classify_objects `approach_tilted_slot`, insert_tubes `tube_posture_stages`, fill_egg_holder `carry_egg_via`, plug_in_charger | 100×3 except fill_egg_holder |
| M extended lift | general_pickup `extend_pickup_lift` | 100×3 |
| batch transfers | `transfer_flat_t`, `transfer_object`, `transfer_digit`, `transfer_upright_doll`, `square_mat_transfer`, `transfer_bottle`, `vertical_transfer` | all 100×3 |

Native `place` now also stops on raise/carry failure, keeps the grasp pitch, guards the release and retreats from
the actual lowered height; `place_staged` additionally preflights the whole route, keeps an exact quaternion,
supports waypoints and an optional retention check after the carry. Offline tests: `tests/shared_library/test_shared_transfer.py`.
