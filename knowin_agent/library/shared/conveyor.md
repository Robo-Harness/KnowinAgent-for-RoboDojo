# conveyor.py (optional)

Moving-object timing with single-task evidence. Needs `geometry.py`, `guards.py` and `perception.py`
(`retarget_pose`); uses the namespace `budget_panel`, `wait`, `locate`. Only `watch_region` advances time.

## Functions

- `conveyor_velocity(before_xyz, before_tick, after_xyz, after_tick)`: world XY metres per native tick of the
  SAME untouched object measured twice.
- `conveyor_lead_pose(pose, velocity_xy, lead_ticks, feature_offset_xy=(0, 0), feature_top_z=None,
  support_z=None)`: copy of an `object_pose` moved `lead_ticks` ahead plus a measured feature offset; give both
  `feature_top_z` and `support_z` to retarget the grasp height. Ready for native `pick`.
- `watch_region(query, bounds, interval_ticks, max_intervals, *, reserve_actions, camera='head',
  max_objects=3)`: `wait(ticks=interval)` then `locate`, until an instance lies inside
  `bounds = {'x': (lo, hi), 'y': (lo, hi), 'top_z': (lo, hi)[, 'max_length']}`. Stops with `reserve_reached`
  when the remaining actions minus one interval fall below `reserve_actions` + the way-back estimate.
  `candidate_needs_visual_confirmation` | `interval_limit` | `reserve_reached`. Exclude an already handled
  instance through the bounds. Also usable to wait for a demo or an opponent's piece to appear.
- `conveyor_intercept_plan(previous_observation, current_observation, previous_pixel, current_pixel,
  feature_height, native_step_delta, intercept_world, latency_steps, camera='cam_head', max_cross_track=.025,
  minimum_speed=.0005, max_wait_steps=200)`: the two-view constant-velocity intercept (`ready` |
  `intercept_off_lane` | `motion_too_small` | `outside_wait_horizon`), now validating counts with `whole_count`.

## Proves / Does not prove

**Proves:** constant-velocity arithmetic on the measurements given, and that a candidate was inside the region
at the observation time.
**Does not prove:** that the belt speed is constant, that the candidate is the requested object (confirm in
the image) or that a grasp at the predicted time will close on it.

## Evidence

| Source | Use | Test runs |
| --- | --- | --- |
| match_and_pick_from_conveyor `conveyor_velocity` / `conveyor_lead_pose` / `conveyor_watch` | 3–5 / 1–3 / 1–2 calls per run (19 total) | 100×3 |
| `conveyor_timing.conveyor_intercept_plan` | kept as an alternative; not used by the champion run | — |

Single-task evidence only; `pick_from_conveyor_by_image` would be the second user. Offline tests:
`tests/shared_library/test_shared_conveyor.py`.
