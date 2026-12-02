# Shared library

Cross-task helpers distilled from scored task skills (34 champion tasks, 3 Test runs each). They are starting
points, not evidence for your task: verify each one here before relying on it. `shared/` is read-only;
write a wrapper in `skill/skill.py` when you need different behaviour and propose the change in the appendix of
`skill/SKILL.md` (`## Appendix: Shared library proposals`). Nothing moves at load time. Details, evidence and
limits are in each module's note (`<module>.md`).

## Load order

Every module is loaded before each program, in this order (each module only needs the ones before it), then
`skill/skill.py`; no include is needed:

geometry → guards → perception → held_object → transfer → contact → origin → wrist_view → conveyor

`geometry` and `guards` are needed by everything else; `transfer` also needs `held_object`; `conveyor` needs
`perception`; `wrist_view` needs only `geometry`. The program namespace already provides `move_to`,
`set_gripper`, `check_reach`, `checkpoint`, `pick`, `place`, `press_at`, `look_down`, `locate`, `grasp_point`,
`release_yaw`, `both`, `wait`, `step`, `budget_panel`, `subgoal_done`; this library only calls them.

## Conventions (all modules)

- World metres, `+z` up, quaternions `[w, x, y, z]`, angles in degrees. Targets are grasp-point positions
  (`frame='grasp'`) unless a function says `frame='ee'`.
- Every motion passes an explicit `frame=`, `on_stall='return'` and a label from `unique_label`, so a stall
  comes back as a status instead of interrupting the program, and a second call never collides with a mark.
- A failed stage returns `'<stage>_failed'` (`..._holding` when the part is still in the hand) and nothing after
  it moves. Results are compact: each stage keeps `status`, `actual_xyz`, `position_error_mm`, `calls`.
- `checkpoint` kinds are `mark`, `native_reserve`, `pose`, `lift_retained`, or a computed condition
  `checkpoint(name, ok, **evidence)`; `guard(name, condition, **evidence)` does the same and is used here.
- `lift_retained` only checks the measured finger opening while the gripper moved (its receipt says "no image
  test"). Held results therefore end in `_unverified` and carry `'retention': 'finger_heuristic_only'`: look at
  the images before relying on a hold.
- Measured finger openings (`*_ee_joint_state` of an observation) are never sent back as commands.
- No task constants: sizes, offsets, depths, thresholds that depend on the task are parameters.

## Modules

| Module | Functions |
| --- | --- |
| [geometry.py](geometry.py) · [note](geometry.md) | `quat_matrix`, `contact_ee_target`, `rgb_plane_point`, `finite_vector`, `wrap_degrees`, `axis_error_deg`, `proper_rotation`, `camera_matrices`, `pixel_ray`, `ray_plane_point`, `triangulate_pixels`, `project_world_point` |
| [guards.py](guards.py) · [note](guards.md) | `unique_label`, `guard`, `whole_count`, `native_used`, `reserve_check`, `reserve_option`, `stage_brief`, `motion_ok` |
| [perception.py](perception.py) · [note](perception.md) | `locate_near`, `wrist_relocate`, `retarget_pose`, `axis_grasp_pose`, `mask_plane_footprint`, `size_ratio_ok` |
| [held_object.py](held_object.py) · [note](held_object.md) | `ee_quaternion`, `finger_opening`, `grasp_frame`, `to_grasp_frame`, `from_grasp_frame`, `measure_held`, `below_grasp_from_pick`, `below_grasp_from_held`, `release_target`, `insertion_targets` |
| [transfer.py](transfer.py) · [note](transfer.md) | `preflight_route`, `pick_verified`, `extend_lift`, `move_stages`, `place_staged`, `transfer_object`, `stage_orientation` |
| [contact.py](contact.py) · [note](contact.md) | `push_stroke`, `paired_push`, `press_verified`, `tap_and_lift` |
| [origin.py](origin.py) · [note](origin.md) | `capture_origin`, `return_home`, `return_joint_stage`, `hold_position` |
| [wrist_view.py](wrist_view.py) · [note](wrist_view.md) | `wrist_view_quaternion` |
| [conveyor.py](conveyor.py) · [note](conveyor.md) (optional, single-task evidence) | `conveyor_velocity`, `conveyor_lead_pose`, `watch_region`, `conveyor_intercept_plan` |

## Example: transfer with checks between programs

```python
# uses geometry, guards, perception, held_object, transfer
found = locate_near('red block', expected_xy, tolerance=0.03)        # expected_xy: your own measurement
guard('source_unique', found['status'] == 'located', status=found['status'])
pose = found['object_pose']
picked = pick_verified('left', pose, support_z=pose['top_z'] - pose['height_m'], label='red')
print(picked['status'], picked['opening'], picked.get('route', {}).get('status'))
```

Look at the images. If the block is visibly held (the namespace keeps `pose` and `picked`):

```python
below = below_grasp_from_pick(picked, source_pose=pose)
held = measure_held('left', 'red block')                              # optional: offset in the hand
guard('held_measured', held['status'] == 'measured', status=held['status'])
turn = wrap_degrees(release_yaw(picked['yaw'], pose['long_axis_deg'], target_heading, period=180) - picked['yaw'])
target = release_target(pad_xy, pad_top_z, below, offset_xy=held['offset_xy'], turn_deg=turn)
placed = place_staged('left', target['xyz'], yaw=picked['yaw'] + turn, pitch=picked['pitch'],
                      max_release_error_m=0.01, label='red')
print(placed['status'], placed['release_error_m'], placed['stages'])
```

`transfer_object(..., proven=True)` runs the same chain in one call once this grasp and route are proven here.

## Example: planar push

```python
# uses geometry, guards, contact
# start/end: grasp-point line at the part's mid-height from a fresh measurement (e.g. mask_plane_footprint)
r = push_stroke('right', start, end, yaw=push_yaw, reserve_native=40, label='nudge')
print(r['status'], r['stages'].get('stroke'))
# 'stroke_complete' says the stroke ran; re-measure the part before the next push.
```

## Example: return home

```python
# uses geometry, guards, origin
origin = capture_origin()            # first program after reset, before anything moves
# ... task programs ...
home = return_home(origin, label='home')   # only after a confirmed release and a clear retreat
print(home['status'], home['moves'], home['retries'], home['joint_stages'], home['origin_distance'])
```

`return_home` tries the saved EE poses (both arms at once), retries a stalled arm with `path='joint'`, then
steps its joints back; `'at_origin'` is the panel's `at_origin_for_scoring`, not a motion status.

Offline tests (no simulator): from the policy root, `python -m pytest -q tests/shared_library` or
`python -m unittest discover -s tests/shared_library`.
