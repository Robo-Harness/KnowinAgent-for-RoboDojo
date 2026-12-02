# wrist_view.py

Aim a calibrated wrist camera at a measured world point from a chosen view position. Needs `geometry.py` (`quat_matrix`). Moves nothing.

## Functions

- `wrist_view_quaternion(observation, arm, camera, target_world, view_position, iterations=4,
  mount_y_tolerance=.02)`: flange quaternion (wxyz) whose camera optical axis passes through `target_world` when
  the flange is at `view_position`. Accounts for the camera's mount offset by iteration. Raises `ValueError` on
  invalid input and `RuntimeError` when the camera is not forward-facing in the flange's local XZ plane.

Use the result with `move_to(arm, view_position, quaternion=q, frame='ee', on_stall='return', label=...)`.
For an ordinary top-down wrist locate, the preloaded `look_down` (or `perception.wrist_relocate`) is simpler.

## Proves / Does not prove

**Proves:** the camera geometry of the requested view, given the current calibration.
**Does not prove:** that the view pose is reachable or collision-free, that the target is visible, or that a
held part is still held (a centred view is not retention).

## Evidence

| Source | Use | Test runs |
| --- | --- | --- |
| shared `wrist_view.py` | 10 includes in 5 tasks, 40 call sites | all from runs scoring 100 |
| insert_tubes | 6–8 calls per run | 100×3 |
| plug_in_charger | 3–5 calls per run | 100×3 |
| build_tower s0, deposit_coin s49, play_Xylophone ×2 | occasional use | 100 |

Offline tests: `WristViewTests` in `tests/shared_library/test_shared_geometry.py`.
