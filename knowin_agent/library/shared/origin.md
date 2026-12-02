# origin.py

Save the reset poses, return home in layers, and spend a bounded wait while something else acts. Consolidates
`return_joints.py` and `return_origin.py`. Needs `geometry.py` and `guards.py`; uses the namespace
`get_observation`, `check_reach`, `move_to`, `both`, `step`, `wait`, `checkpoint`, `budget_panel`.

## Functions

- `capture_origin()`: copies of `left/right_ee_pose` and `left/right_arm_joint_state`, keyed like the
  observation state. Call at reset, before any motion.
- `return_home(origin, *, arms=('left', 'right'), concurrent=True, path='auto', joint_path_retry=True,
  joint_stage_fallback=True, max_steps_per_arm=60, reserve_native=None, label='home')`: checks each saved EE pose
  with `check_reach(frame='ee', quaternion=...)`; then saved-EE moves with `grip=1`, `on_stall='return'`
  (`both()` when both arms go); a stalled arm retries the same target once with `path='joint'`; then
  `return_joint_stage`. An arm whose saved pose is unreachable skips the EE moves; with the joint fallback
  disabled that is `reach_uncertain` before anything moves. Final status comes from
  `budget_panel()['at_origin_for_scoring']`: `at_origin` or `origin_unverified` (plus `episode_over`).
- `return_joint_stage(arm, goal_joints, max_steps, remaining_steps, joint_increment=0.12, tolerance=0.015,
  reserve_steps=0)`: the bounded joint-step controller (same signature, statuses `joints_reached`,
  `joint_progress_stalled`, `joint_budget_exhausted`, `episode_over`), with one fix: each action carries both
  arms' `*_arm_joint_state` and an open command for this arm only. The other arm's `*_ee_joint_state` is
  omitted, so its last gripper command stays (sending back the measured opening can release a part).
- `hold_position(ticks, *, origin=None, mode='idle', reserve=30, open_grippers=True, label='hold')`: first
  `reserve_check(label, ticks, margin=reserve)` (`insufficient_reserve` without acting). `'idle'`:
  `wait(ticks=...)`, gripper commands unchanged. `'joint'` / `'ee'`: raw steps holding the saved (or current)
  joints / flange poses, with an open command for both arms when `open_grippers`, otherwise no finger command at
  all. Returns `held` or `episode_over` with `calls`.

## Proves / Does not prove

**Proves:** the motions ran, or which layer stopped; `at_origin` means the host's scoring check passed at that
moment.
**Does not prove:** that the release before it succeeded, that the return path was collision-free, or that the
demo / opponent / belt finished while holding. Call `return_home` only after a confirmed release and a clear
retreat.

## Evidence

| Cluster | Sources | Test runs |
| --- | --- | --- |
| G return home (code in 10 tasks; 26/29 plans require it) | classify_objects `return_sort_origin` (joint stage + panel check), imitate_sorting_sequence `return_to_saved_origin` (reach precheck, concurrent EE), plug_in_charger `charger_return_origins`, cover_blocks, press_by_number (12 calls), swap_blocks `swap_return_arm`, fold_clothes `cloth_return_joint_retry` and general_pickup (joint-path retry), shared `return_joint_stage` as last fallback (align_blocks, swap_T, classify_objects) | all 100 |
| P10 | swap_T: Cartesian return stalled at 399 mm / 123°, the joint stage then returned in 16 actions | 100×3 |
| lessons | 15 runs mention the joint-path retry; common scoring tolerance per axis ≤ 0.15 m and ≤ 20° | — |
| H hold and wait (3 tasks) | imitate_sorting_sequence `hold_demo_window` (38 calls), make_kong `hold_home_batch` (11), play_tic_tac_toe `hold_at_saved_home` (its bool checkpoint removed) | 100×3, 100/100/— |

Offline tests: `tests/shared_library/test_shared_origin.py`.
