# contact.py

Contact without grasping: a single-arm planar push, a paired two-arm translation, a press with evidence and a
tap/strike with lift. Needs `geometry.py` and `guards.py`; uses the namespace `check_reach`, `move_to`, `both`,
`press_at`, `checkpoint`, `grasp_point` and `FINGERTIP_BEYOND_GRASP_M`. All points are world grasp-point metres.

## Functions

- `push_stroke(arm, start_xyz, end_xyz, *, yaw, retreat_xyz=None, hover_m=0.05, step_m=0.005, grip=0.0,
  start_tolerance=0.003, position_tolerance=0.0015, reserve_native=None, label='push')`: start, end and retreat
  share one height (else `ValueError`). Preflight hover/start/end/retreat (`reach_refused`), hover, precise
  lower with stop on contact (`lower_failed`), `pose` checkpoint at the start, straight `path='line'` stroke in
  `step_m` increments (`stroke_failed`), horizontal separation without lifting (`retreat_failed`).
  `retreat_xyz=None` backs off 2 cm along the reverse stroke at contact height. `stroke_complete` on success.
- `paired_push(left_start, right_start, displacement_xy, *, left_yaw, right_yaw, step_m=0.01, tolerance=0.004,
  reserve_native=40, label='paired_push')`: both pushers must already be at their starts (`not_at_start`);
  one `both()` call translates them by the same XY at fixed heights and headings; per-arm failure
  `left_failed` / `right_failed`; `pose` checkpoints for both on success.
- `press_verified(arm, top_xyz, *, yaw=0.0, depth=0.01, hover=0.05, fingertip_extension=None,
  min_tip_descent=0.003, max_back_error_m=0.005, reserve_native=None, label='press')`: native `press_at` plus
  evidence. Tip descent = top − push z + fingertip extension (default `FINGERTIP_BEYOND_GRASP_M`); return error
  = distance of `back.actual_xyz` from the clear point. `cycle_executed_check_event` | `compression_uncertain`
  | `release_uncertain` | `push_failed` | `hover_failed` | `reach_uncertain`.
- `tap_and_lift(arm, low_xyz, *, yaw, pitch, lift_m, support_z=None, final=False, label='tap')`: hover
  `lift_m` above, precise strike with stop on contact, then lift from the actual low point. With `support_z`
  (a held tool) a mark and `lift_retained` bracket the lift. `final=True` passes `final` to the strike and does
  not lift. A blocked strike returns `contact_review_required`; otherwise `tap_complete_unverified` /
  `strike_complete_unverified`.

## Proves / Does not prove

**Proves:** the commanded contact motion happened (or which stage stopped), the push started from the measured
start within tolerance, and for presses the fingertips went below the measured top and came back.
**Does not prove:** that the object moved as intended, that a button registered or a note sounded. Re-measure
or look at the images. Push profiles (offsets, heights) and task thresholds are the caller's.

## Evidence

| Cluster | Sources | Test runs |
| --- | --- | --- |
| E planar push (4 tasks) | push_T / push_T_random `planar_side_push` (24 + 20 calls), align_blocks `paired_planar_stage` (9), make_kong `push_kong_tile` (13; its pusher-profile defaults removed) | push_T 6 runs all 100; align 100×3; make_kong 100/100/— |
| F press cycle (4 tasks) | press_by_number `button_cycle` (19), swap_blocks `swap_press_once` (9), play_Xylophone `ordered_strike_stage` (11), fill_egg_holder `seat_egg_once` (3) | 100×3 except fill_egg_holder |

Offline tests: `tests/shared_library/test_shared_contact.py`.
