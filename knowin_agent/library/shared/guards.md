# guards.py

Small helpers every motion module relies on: checkpoint-safe unique labels, a stop guard that replaces bool
checkpoints, a budget reserve check and compact stage receipts. Needs `geometry.py` only for load order.
Uses the namespace `checkpoint` and `budget_panel`. Moves nothing.

## Functions

- `unique_label(label, max_len=40)`: replaces every character outside `[A-Za-z0-9_-]` with `_`, trims
  leading/trailing `_`, appends a counter (`pick_1`, `pick_2`, ...) and truncates so the whole name is at most
  `max_len` (8–40). A name is never issued twice while the namespace lives, so marks never collide.
- `guard(name, condition, **evidence)`: raises `RuntimeError('guard_failed: <name> k=v ...')` when `condition`
  is falsy (the program stops with `stop_reason='exception'` and the message in the receipt). Use it wherever a
  task skill once wrote `checkpoint(name, <bool>, ...)`; the host only accepts the kinds `mark`,
  `native_reserve`, `pose` and `lift_retained`.
- `reserve_check(label, need_native, margin=10)`: need = `need_native` + the panel's
  `return_to_origin_estimate` + `margin`. Returns `{'status': 'insufficient', 'need', 'remaining'}` without
  stopping, or runs `checkpoint(unique_label(label), 'native_reserve', min_remaining=need)` and returns `'ok'`.
- `native_used()`: `budget_panel()['native_steps_used']`.
- `whole_count(value, name, minimum=0)`: validated integer count (replaces `conveyor_count`).
- `reserve_option(reserve_native)`: `{'reserve_native': N}` or `{}` for passing through to host calls.
- `stage_brief(result)`: compact copy of a move/gripper result: `status`, `actual_xyz` (rounded),
  `position_error_mm`, `calls`, plus `width` / `holding` / `opening` / `reason` when present.
- `motion_ok(result, allowed=('tracking_reached',))`.

## Proves / Does not prove

**Proves:** names are host-valid and unique; a guard stops the program before later actions; a passed reserve
check means the host confirmed the remaining native actions at that moment.
**Does not prove:** anything about the scene. A guard is only as good as the condition the caller computed.

## Evidence

| Source | Use |
| --- | --- |
| `checkpoint(name, <bool>)` in play_tic_tac_toe `place_measured_ring` (3/3 Test calls failed) and match_and_pick_from_conveyor `conveyor_stage` (2/2 failed) | 5 `ValueError`s in Test; motivates `guard` |
| fixed mark names (`transfer_mark`, `extension_start`, `nut_transfer_before`, `sort_pick_start`) | a second call in one program fails with "already exists"; motivates `unique_label` |
| `contact_lift_probe` labels allowing `.` and `:` | the host accepts only `[A-Za-z0-9_-]{1,40}` |
| `native_reserve` checkpoints in ≥10 champion skills (transfer_digit, cover_measured_block, tower_place, square_mat_transfer, button_cycle, tilted_basket_approach, ...) | 29/29 lessons discuss budget, 26 require keeping a way back |

Offline tests: `tests/shared_library/test_shared_guards.py`.
