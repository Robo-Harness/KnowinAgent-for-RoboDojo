---
name: "pour_balls_into_vase"
description: "Pour all seven balls"
functions: ["clear_restore", "cup_release_target", "fixed_pitch_motion", "known_circle_rim", "pour_preflight", "slow_pour_motion"]
---
# Pour all seven balls

## 1. Plan

Limit **600 native actions**, about 100 submissions; proven totals 199–249.
Reserve **100 after pouring**, adjusted to live home cost. Read `get_instruction()`;
save reset EE poses. Functions (§4, preloaded): geometry means
`shared/geometry.py`. Batch guarded rows; arms sequential. Costs are native.

| What | Verification | Recovery |
|---|---|---|
| Measure: left → cup view, right → vase view, checked yaw; perception + geometry. **31–34**. | Wrist: seven source balls; supported dimensions, actual vase lip/opening/clearance. | Pixel/visible-colour label; triangulate lip, not floor. |
| Pick: left → home; right cup → lift, yaw 0, reachable pitch 0 preferred or 30; `pour_motion_options` + `pick`. **44–45**. | Cup follows upright, retained balls, stable fingers; save upright quaternion. | Remeasure shallow grasp and full-tilt reach. |
| Stage: right → above vase, upright; `known_circle_rim`, geometry, `pour_preflight`. **5–14**. | Fresh rim/attachment agree; outbound reach and swept clearance checked. | Change grasp/route; IK is not clearance. |
| Pour: right lip → upstream opening, +y beyond horizontal; `rim_transfer`, slow wrapper in `pour_motion_options`. **68** smooth; **36** stalled. | Wrist: full discharge; head: lip over opening, no escaped balls. | Stop on stall/finger widening; §3 Recovery clearance/continuation, never restart from tilt. |
| Finish: right tilt → clear → saved upright → support, same heading; `pour_finish`, pitch-wrapped `place`. **63**; fallback **54 + 6 unattributed**. | Empty cup; base supported; axis ≤15° from up. | Fresh rim offset before placement; guard each motion. |
| Home: released right → reset EE pose/orientation, joint path; left stays home. **9–10**; optional vase view **11–18**. | Interior/depth: seven inside; head: upright cup; both measured home poses. | Dark view is inconclusive; avoid repetition, preserve home budget. |

Done when:
- Seven spheres inside: interior/depth or tracked entries; empty source alone cannot prove it.
- Cup Z within **15°** of up: measured axis, supported head view.
- Both EE poses within **0.15 m per XYZ axis / 20°** of reset: state or live origin check.

## 2. Measurement

**Measure before moving**

Read `get_instruction()`; resolve its named source/receiver before using visible
descriptions or pixel hints. Colours, coordinates and answers from these practice
scenes are not defaults. The evaluator requires **seven** spheres inside, cup Z
within **15°** of up, and both arms within **0.15 m per coordinate / 20°** of reset.
Copy both reset EE poses before camera motion; keep the supported source site.

1. Use the supported cup view for seven-ball baseline, rim radius, cup height,
   support plane, shallow grasp depth and clear landing footprint. Once lifted,
   `top_z - support_z` includes air and is no longer physical cup height.
2. Use the receiver view for actual lip center/height, usable **inner** radius,
   outer envelope, neck depth, and finger/cup swept clearance. Hollow masks often
   return the interior floor. Check head/wrist lip correspondence with shared
   `triangulate_pixels`; B used an 8 mm ray-gap gate, a scene example rather than
   a guarantee. A projected the wrist rim using independently estimated head lip
   height. Low ray mismatch cannot prove the chosen pixels match a physical point;
   perspective ellipse centers need particular care.
3. Pair each image with its actual observation calibration. Scale display pixels
   separately by `native_width/display_width` and `native_height/display_height`.
   These saved images are 640×480; never assume the next display has that size.
   Perception may call a camera `right_wrist`, calibration `cam_right_wrist`.
4. After pick, confirm actual cup normal and attachment. Store the upright EE
   quaternion and rim-local offset; after carry refit the upright circular rim or
   compare prediction. Inspect actual finger-state trend. A's level-grasp wrist
   view hid balls that the initial overhead view showed; apparent invisibility is
   not disappearance. B's angled view retained all seven visibly through E7.
5. Choose discharge direction/aim from measured geometry. Tested +y rotation
   directs pouring toward +X; its upstream aim is −X. A used −20 mm/25 mm gap,
   B −12 mm/15 mm gap. Remeasure both, keep the projected ball path within the
   usable aperture, and account for ball size/flight and gripper clearance.
   Source rim, body center, native grasp point and EE position are distinct.
   `rim_transfer` uses rim center but native `GRASP_OFFSET`; use the same frame
   and dimensions as the preflight. No tested universal offset/gap formula exists.
6. After full tilt, inspect source bottom and lip for remaining balls, retained
   attachment, receiver entry and exposed table. B E8's image shows moving balls
   despite text claiming empty. After restoration, refit rim and compute placement
   target; supported height plus fresh rim-to-grasp offset determines base height.

Final verification: head views A E20 / B E12 show cups on their bases and no
exposed loose balls. A E19 / B E11 overhead receiver views are dark: neither
allows a seven-ball count. Score 100 establishes practice containment, but that
feedback is unavailable at test. Use identifiable interior balls/depth or tracked
entries when visible; six detections, darkness and an empty cup are inconclusive.
A further 11–18-action overhead inspection is optional if it cannot improve the
view. Preserve time to restore/place/home even when containment remains uncertain;
do not claim image-verified completion without accounting for all seven.

Measure cup axis from visible rim/base or `inspect('axis_tip', resolved_ref)`;
do not substitute tool pitch. For each arm, check componentwise absolute XYZ
error and quaternion angular distance
`2*acos(min(1, abs(dot(q_now/|q_now|, q_reset/|q_reset|))))` in degrees. Both
conditions must hold, not just `tracking_reached` or `subgoal_done`. A live
`at_origin_for_scoring` panel is an equivalent origin check when available.

## 3. Recovery

**Failures and bounded recovery**

| Signature | Change / recovery | Evidence and limits |
|---|---|---|
| Reachable right-arm pivot stalls near horizontal; actual fingers widen. | Stop the pour; restore the normal motion binding; inspect current tilt, lip and attachment. Main route uses reachable level grasp, slower increments and upstream aim. Do not increase tolerance to force contact or restart `rim_transfer` from tilt. | A E10 and B E8 repeat the signature; A E16 changed route and completed smoothly in 68 actions, final 100. Contact vs slip cannot be isolated. |
| Cup retained but discharge unfinished at a stall. | Reach-check a vertical lift **at current orientation**; recheck lip projection over opening. In B the 60 mm lift and +20° world-y continuation cleared the situation, then saved upright restoration succeeded. On a new scene inspect after continuation before restoring; do not lift remaining balls away from the opening. | B E8 RW visibly has balls in flight, despite rationale saying empty. E9 combined clearance/continuation/restore cost 20, final 100; 6 episode actions outside saved execs remain unattributed. Extra tilt is a fallback, not automatically needed after a completed 130° pour. |
| Empty source remains tilted. | Checked vertical clearance, then Cartesian rotation at the new grasp point to saved upright-cup quaternion; withdraw only if placement route needs it. Remeasure attachment before lowering. | A E17 lift/restore/withdraw 37; final 100. B E9 supports clear-then-restore. Older previous-merge reverse waypoint and joint-rotation failures are superseded by these successes. |
| Semantic label fails, reference absent, or count <7. | Guard status before accessing `ref`; use visible description/native pixel and inspect actual image. Use existing reached view, not another identical view motion. | B E2/E3 exceptions then E4/E5 measurements; A failed initial labels and successful E13 wording. A lesson reports six detections with seven visible. Detection count is not ground truth. |
| Dark opening yields floor height; rim estimate changes after carry. | Measure physical lip with calibrated corresponding views; use supported source radius for upright rim fit; cross-check fresh rim/local attachment. | B E5/E7; A E15/E16/E18, both final 100. Do not extrapolate upright-circle fit to tilted cup. |
| Cup leans, no longer follows, or fingers change sharply. | Stop using the old local offset. Inspect/re-measure; change supported shallow grasp if acquisition failed. A passed movement checkpoint is insufficient. | Current runs record no empty closes/drops; old deep 35 mm wall pinch failed (previous evidence only). No universal finger-opening threshold. |
| Loose ball on table or lost source. | Another pour cannot restore all-seven containment. No proven loose-ball recovery; reset only in practice if available. | A abandoned attempt's E11 lesson reports spills. Clearance/upright recovery does not undo containment failure. |

For B's fallback, let `s` be the **current** EE pose, `g` the current grasp point,
and `lift_target = g + [0,0,measured_clearance]`. Reach-check/move at `s[3:]` in
grasp frame. Then `q = rotation_quaternion(Ry(extra_angle) @ quat_matrix(s[3:]))`
and reach-check/move at the lifted grasp point; preserve grip. Recompute from
current state, never from the pre-pour assumption. The tested extra angle was
20°; different axes, angles or residual-ball trajectories are untested. Empty
cup and retained attachment must be confirmed before upright restoration.

Do not use a zero-distance Local shift as a camera query: A's lesson says it
consumed six actions and changed discharge during contact. Keep observer parked
while holding/tilting; use current head/actor views. No successful simultaneous
two-arm pour is shown. New-view motion near the held source, vase relocation,
and spilled-ball retrieval have no current success evidence.

Hypotheses only: changing speed/aim/gap independently, scaling an offset by opening
radius, or a new observer angle that resolves the dark interior. Choose a new
measurement for a specific uncertainty; repeated dark overhead views did not
establish the final seven-ball count.

## 4. Functions

### `known_circle_rim`: Upright circular rim measurement

Uses `shared/geometry.py`, then §4 `known_circle_rim`.
`known_circle_rim(observation, camera, pixels, radius_m, trial_height_m)` costs
zero native actions. Require `status == 'estimated'` before using `center_xyz`.

Supply three separated native-resolution pixels on the same **horizontal circular
rim**, a matching radius independently measured while supported, and a trial
plane in front of the calibrated camera. It scales the projected circle about
the camera origin to recover center/height. The trial height is not the measured
height. Never apply to a tilted rim or mix inner radius with outer-edge pixels.
Use the observation belonging to that image; calibration errors raise.

Cross-check against attachment: `local = quat_matrix(q).T @ (rim - ee_xyz)`;
later `rim = ee_xyz + quat_matrix(q) @ local`. Refit after carry/restoration or
suspected slip. Agreement cannot validate an incorrectly measured radius.

Evidence: unchanged helper transferred to both successful runs (final Score 100):
run1_seed48 E15/E16/E18, run2_seed24 E7/E10. E7's lesson reports agreement within
1 mm; viewed E7 right wrist shows upright source with seven balls. The level
grasp's E14 view hides the balls; a visible rim alone does not establish count.

### `pour_finish`: Clearance, restoration and placement geometry

Uses §4 `pour_finish`.

`clear_restore(arm, upright_quaternion, clearance_m, withdraw_xy=None,
rotation_step=0.10)` lifts vertically at current tilt in **EE frame**, restores
the saved upright-cup quaternion at the new native **grasp point**, and optionally
withdraws upright to the supplied XY at that height. Checks reach and each motion
receipt; failed checkpoints stop subsequent stages. Requires a visibly retained,
**empty** source, checked swept clearance and enough actions. Save the quaternion
after the confirmed upright pick, not at robot reset. Remeasure clearance; 60 mm
worked in both current runs. Do not infer cup uprightness from tool pitch alone.

Evidence: run1_seed48 E17 used lift → restore → source-XY withdrawal, **37 actions**,
with 0.10 restoration increment; final Score **100**. E17 head shows upright
retained source clear of vase. Function packaging/guards are offline revisions.
run2_seed24 E9 supports clearance and restoration but also needed a further
tilt; use §3 Recovery before this empty-source helper when discharge is incomplete.
The separate withdrawal is optional for an already clear placement route; its
individual cost is not separated from E17's 37 actions.

`cup_release_target(source_xy, support_z, cup_height, rim_center, grasp_xyz,
base_gap)` returns a native grasp XYZ with **0 actions**. Require upright source;
use fresh measured rim/grasp and supported height. It positions the desired rim
at `support_z + cup_height + base_gap`, preserving current rim-to-grasp offset
on every axis. Remeasure support and empty landing footprint. A 3 mm base gap was
used successfully; it is a scene-specific small settling allowance.

Reach-check the target at the original yaw/pitch, then wrap `place` with
`fixed_pitch_motion` and `finally` exactly as for `pick`. R1 used clearance/retreat
50/60 mm; R2 70/60 mm. Remeasure these. Guard `status == 'released'`; verify cup
axis ≤15° from up and stable support after fingers retreat. Placement is the
proven way to preserve uprightness while returning the robot; release itself is
not a scoring condition. Evidence: R2 E10's formula/placement **34 actions**;
R1 E18 placement **26**. Both ended at **100** with upright cups in final head views.

After inspection, return the released arm to its saved reset pose using
`check_reach(..., frame='ee')`, then
`move_to(arm, home[:3], quaternion=home[3:], frame='ee', grip=1, path='joint')`.
R1 E20 / R2 E12 succeeded in **10 / 9 actions**; left was already home.
Episode termination can interrupt the final print: do not add actions solely to
obtain a receipt. Compare **both** actual poses with reset if the episode remains
active. No special `final=True` is required (R2 omitted it).

### `pour_motion_options`: Grasp posture and controlled pour

Uses §4 `pour_motion_options`. Both factories move nothing themselves.
Wrap the namespace's `move_to` only around the intended built-in call; restore
with `finally`. If interrupted outside normal cleanup, restore the saved binding
first next submission. Confirm the live extended motion options once.

`fixed_pitch_motion(base_motion, pitch_deg, free_tolerance_m=0.005)` preserves
explicit quaternions, fixes grasp-frame Euler pitch, and defaults non-precision
motions to joint paths/5 mm tolerance. Explicit path/tolerance and precision
contact options remain intact. Use for supported-cup `pick` and upright `place`,
after checking approach, full pour and placement reach. Pitch range 0–90°;
free tolerance 3–10 mm, reselect for clearance. Never use this wrapper for pouring.

Successful right-arm yaw-0 examples, **reselect on the new scene**: level pitch
0°, depth 20 mm (run1_seed48 E14, 32-action pick); pitch 30°, depth 15 mm
(run2_seed24 E6, 27-action pick). Both used 50 mm hover/60 mm lift; both final
Scores **100**. Same pitch at `place` succeeded E18 (26 actions) / E10 (34).
The level grasp is preferred when reachable because its successful pour had no
stall; pitch 30 has a successful recovery route. Geometry/rate/aim also differed,
so this does not isolate pitch as the cause.

```python
saved_motion = move_to
move_to = fixed_pitch_motion(saved_motion, selected_pitch)
try:
    result = pick(actor, measured_pose, yaw=heading, depth=depth,
                  hover=hover, lift=lift)
finally:
    move_to = saved_motion
checkpoint('picked', result['status'] == 'lifted')
```

`slow_pour_motion(base_motion, rotation_step=0.04, translation_step=0.008)`
sets the live controller's rotation/translation increments (radians/metres).
Defaults reproduce run1_seed48 E16's **68-action** smooth full pour, final Score
**100**. It deliberately overrides any per-move increments; no relaxation of
position tolerance. Parameterization and input checks were verified offline only.

Preferred pour: remeasure current rim and receiver; select upstream aim **within**
the usable opening; check `pour_preflight` with identical parameters. The proven
combination used +130° around world y, 10° increments, 25 mm gap and a point
20 mm in −X from receiver center. Those offsets/gap are **scene examples to
remeasure**, not a scale-independent recipe. The ball's radius and flight must
fit the opening; the inherited neck-radius IK check does not ensure that.

```python
### All geometry/refs below come from this scene; native grasp calibration only.
saved_motion = move_to
move_to = slow_pour_motion(saved_motion)
try:
    result = rim_transfer(
        arm=actor, center=current_rim, destination=aim,
        radius=radius, height=height, envelope=exterior_radius,
        neck_radius=usable_radius, neck_depth=neck_depth,
        angle=angle, axis='y', gap=gap, increment=10, restore=False,
        geometry_ref=geometry_evidence, attachment_ref=attachment_evidence,
        tcp_offset_local=GRASP_OFFSET, calibration_ref='native grasp offset',
        max_total_steps=pour_allowance)
finally:
    move_to = saved_motion
```

R1 allowed 180 actions, consumed 68; reserve the finish budget separately.
Inspect full discharge and retention before restoring. This wraps the existing
runtime `rim_transfer`; it does not supply or reimplement it. A stalled result or
exception requires current-state recovery, not replay. See §3 Recovery for the
cheaper 36-action interrupted pour and its 20-action completion/restoration.

### `pour_preflight`: Outbound reach check

Uses §4 `pour_preflight`. Call
`pour_preflight(arm, center, destination, radius, height, envelope, neck_radius,
neck_depth, angle, axis, gap, increment=10.0)`. Cost **0 actions**. Guard
`status == 'reachable'`; unknown reach fails. Returned rows are not a certified
collision-free pour or reverse path.

Positions/dimensions are world metres: `center` = current held **rim center**;
`destination` = chosen discharge point at measured receiver lip height;
`radius/height` = supported source dimensions; `envelope` = receiver exterior
radius; `neck_radius` = usable inner radius; `neck_depth` = vertical neck depth;
`gap` = positive lip clearance. Remeasure all. Signed `angle` is degrees about
world `axis`; only 10° increments are supported by the margin formula. Successful
routes used +y, 130° or an interrupted 110° followed by continuation.

Requires an upright, retained cup and current rigid attachment; tilt axis must be
perpendicular to the closing direction within 15°. Runtime dependencies:
`rotation_matrix`, `rotation_quaternion`, `CLOSING_AXIS`, `grasp_point`,
`get_observation`, `check_reach`. Confirm signatures once; the short API reference
omits some helpers/options. It assumes native grasp calibration (`GRASP_OFFSET`),
not a custom rim TCP. Match parameters exactly with the later `rim_transfer`.
Independently check clearance, restoration and home.

Evidence: run1_seed48 E15/E16 and run2_seed24 E7/E8, final Score **100** each.
R1 E16 passed and poured smoothly; R2 E8 passed but stalled. Older zero-score
attempts also passed before spilling. Thus positive IK is useful but insufficient.
Code retained from the tested previous merge, apart from a descriptive docstring.

## 5. Evidence

**Evidence and native-action ledger**

**A = run1_seed48; B = run2_seed24.** Both started from `previous/`, both had score
feedback, both best/final Scores **100**. A succeeded at E20 after reset E12;
B at E12 without reset. No score-blind transfer test is supplied. All earlier
saved executions scored 0 because this task is binary, not because each subgoal
failed. Stale inherited lessons referring to run1_seed21/run2_seed14 are older
evidence; their raw files are not present for reinspection.

Views below were actually opened: H/LW/RW = head/left_wrist/right_wrist PNG in
the run's `best_attempt/`, prefixed by its six-digit execution number. Costs are
`native_steps_per_execution`, with any finer split explicitly lesson-reported.

| Claim | Program + checked image; limits | Native actions |
|---|---|---|
| Supported geometry and seven source balls | A E13 LW; B E2 LW/RW. Both show seven balls and stationary vessels. B E2 raised after viewing; successful motion was not undone by a perception exception. | A E13 31; B E2 34. Other B E1/E3/E4/E5 queries 0. |
| Right shallow pick/parked observer transfers | A E14 RW/H later E15: upright retained cup, level grasp hides contents. B E6/E7 RW clearly show seven. A pitch 0/depth 20 mm; B pitch 30/depth 15 mm, yaw 0 both. | A E14 45 = 13 observer home + 32 pick (lesson split); B E6 44 = 17 + 27 (lesson split). |
| Rim fitting and outbound staging transferred | A E15 H: upright held source above receiver; B E7 RW retains seven. A E15/E16 use fresh fits; B E7 fits then E8 predicts from local attachment. IK passed in both, but did not prevent B stall. | A E15 14; B E7 5. Fits/IK 0. |
| Preferred full pour has no recorded stall | A E16 RW shows empty cup, H shows inverted retained source over patterned vase. +130° y, 10° increments, 25 mm gap, −20 mm X aim, level grasp, motion steps .04 rad/.008 m; restore=False. Outcome backed by final 100, not independently countable here. | A E16 68. |
| Smaller-gap alternative succeeded through recovery | B E8 RW shows balls **at the lip/in flight**, not an already empty cup; H shows retained tilted source. +110° requested, −12 mm X aim, 15 mm gap, ordinary rates. E9 adds 60 mm clearance and 20° y continuation before restoring; E9 RW empty/upright. | B E8 36; E9 20; **6 additional actions unassigned**, below. |
| Clear before restoring; supported placement | A E17 H upright cup withdrawn clear; A E18 H partly occludes release site, RW shows separated fingers. B E9 RW empty/upright; E10 RW shows empty cup below separated fingers. Both final H views resolve supported upright cups. A E18/B E10 refit rim and preserve pick pitch during place. | A E17 37 + E18 26 = 63. B E9 20 + E10 34 = 54, plus unassigned actions. |
| Inspection and return completed success | A E19 RW / B E11 RW show dark interiors, **not seven countable balls**. A E20 H / B E12 H show empty upright source, no exposed loose balls, both arms parked; reset-pose command and final 100 establish evaluator success. Images alone cannot measure exact home errors. | A E19 18 + E20 10; B E11 11 + E12 9. |

Episode ledgers:
- A E12 reset 0; E13–E20 **31+45+14+68+37+26+18+10 = 249**, exactly final
  native count. A all-execution sum 387 includes the abandoned pre-reset episode;
  it excludes any native work outside exec. E12–E20 are the saved best attempt.
- B E1–E12 **0+34+0+0+0+44+5+36+20+34+11+9 = 193**; final native count **199**.
  Six actions are absent from this per-exec ledger. Summary counts one `interact`
  and one `shift`, but supplies no independent Local program/receipt. Do not
  assert exactly what those actions did or that E8→E9 alone reproduces the result.

Mechanical evidence: A motion_health has 54 reached moves, one stalled, one
episode-over, two closes; B has 26 reached, one stalled, one episode-over, one
close. Neither records drops, timeouts or empty closes. A E10 right line pivot
stalled: health error 4.47 mm vs interruption 6.98 mm. B E8 analogous pivot:
5.91 mm vs 8.64 mm. These different record fields are not averaged. Both said
reachable. Hence the main plan changes grasp/rates/aim, not merely IK or tolerance.

A's failed E10/E11 programs/images are outside the saved best attempt. Its
appended lesson reports finger opening .593→.800, a 6-action Local zero-distance
shift, then E11 exposure of spilled balls after 60 mm clearance/restoration.
E10 cost 29, E11 21; summary confirms stall/reset, but those visual claims are
**lesson-only**, not independently reopened. The successful retry changed several
variables together; none is proven singly causal.

Mined candidates: c1 has 13 generic exec→exec pairs (including restore→place and
place→view); c2 has three api_reference→exec pairs. Null statuses and generic
signatures do not constitute skills. Retained only the concrete, image-checked
operations backed by the final 100s; no blind replay of those sequences.

## Appendix: Shared library proposals

**Shared-library proposals**

Both runs inherited the same proposal text from the previous merge; duplicates
are merged here. The shared library remains read-only; no shared code is emitted.

| Proposal | Evidence / status |
|---|---|
| Consider a known-radius horizontal-rim helper in shared geometry. | Current unchanged task helper was used in A E15/E16/E18 and B E7/E10, both final 100; B's lesson reports ≤1 mm consistency. Earlier run1_seed21 E42 reported 2.4 mm agreement at Score 0 (inherited only). Still conditional on correct radius, camera and upright circular rim; keep task-local pending broader tests. |
| Document observation motion and attachment changes. | A failed-attempt lesson reports a six-action zero-distance Local shift changing discharge; old lessons reported actor displacement and loss during observer motion. Successful A/B park the observer before pick. No new shared controller validated. |
| Strengthen attachment checks beyond motion convergence. | A E10 and B E8 reached IK but stalled at contact; A lesson reports finger widening. Older evidence describes false-positive retention checkpoints. Require image/relative motion and finger trend, not a motion-status flag alone. |

Pitch and pour-rate overrides remain task-specific. Shared `shared/origin.py` contains
`return_joint_stage` that opens the returning gripper: use only after release.
These runs succeeded using direct saved-EE joint-path returns (A E20, B E12,
final 100); no need to add a new shared return controller or copy shared files.
