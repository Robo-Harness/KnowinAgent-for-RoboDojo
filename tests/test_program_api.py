import numpy as np
import pytest

from knowin_agent.backends.mock import TABLE_Z
from knowin_agent.core.geometry import Pose
from knowin_agent.program.session import ProgramSession
from knowin_agent.runtime.backend import Reach


@pytest.fixture
def session(runtime):
    return ProgramSession(runtime, workspace=None, phase="practice")


def run_ok(session, code, **kwargs):
    receipt = session.execute(code, **kwargs)
    assert receipt["ok"], receipt["error"]
    return receipt


def test_get_observation_has_the_robodojo_native_layout(session, runtime):
    api = session.api
    obs = api.get_observation()
    assert set(obs) >= {"instruction", "vision", "state", "camera_calibration"}
    assert set(obs["vision"]) == {"cam_head", "cam_left_wrist", "cam_right_wrist"}
    assert obs["vision"]["cam_head"]["color"].shape == (48, 64, 3)
    assert not obs["vision"]["cam_head"]["color"].flags.writeable
    for arm in ("left", "right"):
        assert obs["state"][f"{arm}_ee_pose"].shape == (7,)
        assert obs["state"][f"{arm}_arm_joint_state"].shape == (6,)
        assert obs["state"][f"{arm}_ee_joint_state"].tolist() == [1.0]
    assert np.allclose(obs["state"]["left_ee_pose"], runtime.obs.arms["left"].ee_pose.array())
    cal = obs["camera_calibration"]["cam_left_wrist"]
    assert cal["intrinsics"].shape == (3, 3) and cal["extrinsics_world"].shape == (4, 4) and cal["size"] == [64, 48]
    assert obs["instruction"] == runtime.backend.instruction()


def test_step_runs_one_tick_on_both_arms(session, world):
    receipt = run_ok(session, """
obs = get_observation()
left = obs['state']['left_ee_pose'].copy(); left[2] -= 0.01
right = obs['state']['right_ee_pose'].copy(); right[0] += 0.01
obs2, reward, terminated, truncated, info = step({'left_ee_pose': left, 'right_ee_pose': right,
                                                  'left_ee_joint_state': [1.0], 'right_ee_joint_state': [0.0]})
print(info['execution_receipt']['native_steps_delta'], reward, terminated, truncated)
""")
    assert receipt["stdout"].split() == ["1", "0.0", "False", "False"]
    assert world.ticks == 1 and receipt["native_steps"]["used"] == 1 and receipt["raw_steps"] == 1
    sent = world.commands_log[-1]
    assert sent["left"].ee_pose.xyz[2] == pytest.approx(TABLE_Z + 0.34)
    assert sent["right"].ee_pose.xyz[0] == pytest.approx(0.26) and sent["right"].gripper == 0.0


def test_step_rejects_incomplete_actions_and_busy_arms(session, world):
    receipt = session.execute("step({'left_ee_pose': get_observation()['state']['left_ee_pose']})")
    assert receipt["error"]["type"] == "ValueError" and world.ticks == 0
    receipt = session.execute("""
r = move_to('left', [-0.25, 0.1, 1.0], yaw=0, wait=False)
obs = get_observation()
step({'left_ee_pose': obs['state']['left_ee_pose'], 'right_ee_pose': obs['state']['right_ee_pose']})
""")
    assert receipt["error"]["type"] == "ApiError" and "idle" in receipt["error"]["message"]


def test_move_to_reports_statuses_and_errors(session, world):
    receipt = run_ok(session, """
r = move_to('left', [-0.2, 0.05, 1.0], yaw=0, frame='grasp', label='approach')
print(r['status'], r['reachable'], r['frame'], r['position_error_mm'] < 3.5, r['calls'] > 0)
s = move_to('left', [-0.2, 0.05, 0.70], yaw=0, frame='grasp', on_stall='return')
print(s['status'])
""")
    assert receipt["stdout"].split() == ["tracking_reached", "unknown", "grasp", "True", "True", "stalled"]
    assert receipt["budget_panel"]["labeled_stages"]["approach"]["reached"] == 1
    assert receipt["calls"]["move_to"] == 2


def test_on_stall_interrupt_stops_the_program_at_its_line(session):
    receipt = session.execute("""x = 1
move_to('left', [-0.25, 0.0, 1.0], yaw=0, frame='grasp')
move_to('left', [-0.25, 0.0, 0.70], yaw=0, frame='grasp')
print('not reached')
""")
    assert receipt["stop_reason"] == "motion_interrupted" and not receipt["ok"]
    assert receipt["error"]["type"] == "MotionInterrupted" and receipt["error"]["line"] == 3
    assert receipt["interruption"]["program_line"] == 3 and receipt["interruption"]["detail"]["status"] == "stalled"
    assert "not reached" not in receipt["stdout"]


def test_a_caught_stop_stays_latched(session):
    receipt = session.execute("""
try:
    move_to('left', [-0.25, 0.0, 0.70], yaw=0, frame='grasp')
except:
    print('caught')
try:
    move_to('left', [-0.25, 0.0, 1.0], yaw=0, frame='grasp')
except:
    print('refused again')
""")
    assert receipt["stdout"].split("\n")[:2] == ["caught", "refused again"]
    assert receipt["stop_reason"] == "motion_interrupted" and receipt["error"]["caught_by_program"]


class StubKinematics:
    """Reachable only with the tool pitched at most 75 degrees down."""

    def reach(self, arm, flange, joints):
        tool = flange.rotation @ np.array([1.0, 0.0, 0.0])
        pitch = np.degrees(np.arcsin(np.clip(-tool[2], -1, 1)))
        if pitch <= 75.5:
            return Reach(True, "stub", joint_solution=[0.0] * 6, joint_travel_deg=12.0)
        return Reach(False, "stub: too steep")

    def fk(self, arm, joints):
        return Pose.make([0, 0, 1], [1, 0, 0, 0])


def test_model_unreachable_and_check_reach_variants(session, runtime, world):
    runtime.profile.kinematics = StubKinematics()
    receipt = run_ok(session, """
r = move_to('left', [-0.2, 0.05, 1.0], yaw=0, pitch=90, frame='grasp')
print(r['status'])
c = check_reach([-0.2, 0.05, 1.0], yaw=0, pitch=90, arms=['left'])
print(c['left']['reachable'], c['left']['variants'][0]['pitch'])
""")
    assert receipt["stdout"].split() == ["model_unreachable", "False", "75.0"]
    assert world.ticks == 0


def test_checkpoint_failure_stops_the_program(session):
    receipt = session.execute("""checkpoint('start', 'mark')
checkpoint('enough', 'native_reserve', min_remaining=10)
checkpoint('left_home', 'pose', arm='left', xyz=[0.0, 0.0, 0.0], tolerance=0.01)
print('after the guard')
""")
    assert receipt["stop_reason"] == "checkpoint_failed" and receipt["error"]["line"] == 3
    assert "after the guard" not in receipt["stdout"]
    assert [c["passed"] for c in receipt["checkpoints"]] == [True, True, False]
    assert receipt["checkpoints"][2]["program_line"] == 3 and receipt["interruption"]["reason"] == "checkpoint_failed"
    later = session.execute("checkpoint('start', 'mark')")
    assert later["ok"], "marks never cross programs"


def test_pick_and_place_from_the_preloaded_library_stack_the_blocks(session, world):
    receipt = run_ok(session, """
red = locate('red block')['object_pose']
blue = locate('blue block')['object_pose']
checkpoint('before_lift', 'mark')
p = pick('left', red)
print(p['status'], p['holding'])
checkpoint('held', 'lift_retained', arm='left', before='before_lift', source=red['center_xyz'], support_z=TABLE_Z)
q = place('left', [blue['center_xyz'][0], blue['center_xyz'][1], blue['top_z'] + (p['grasp_z'] - (red['top_z'] - red['height_m'])) + 0.003])
print(q['status'])
subgoal_done('red_on_blue')
""")
    assert receipt["stdout"].split() == ["lifted", "yes", "released"]
    red, blue = world.objects["red block"], world.objects["blue block"]
    assert red.held_by is None
    assert abs(red.center[2] - blue.top - red.size[2] / 2) < 0.003
    assert np.linalg.norm(red.center[:2] - blue.center[:2]) < 0.015
    assert receipt["calls"]["pick"] == 1 and receipt["calls"]["place"] == 1
    assert receipt["budget_panel"]["subgoals"]["done"] == ["red_on_blue"]
    assert receipt["checkpoints"][-1]["kind"] == "lift_retained" and receipt["checkpoints"][-1]["passed"]


def test_library_look_press_pour_and_raw_stage_helpers_run(session, world):
    receipt = run_ok(session, """
red = locate('red block')
v = look_down('left', red['xyz'], yaw=red['object_pose']['grasp_yaw'])
print(v['status'], v['camera'], locate('red block', camera=v['camera'])['status'])
p = press_at('right', [0.2, 0.0, TABLE_Z + 0.01], depth=0.02)
print(p['push']['status'], p['back']['status'])
g = guarded_move('right', [0.25, 0.05, 1.0], rotation_quaternion(gripper_rotation(0, 90)), 1.0, 30)
print(g['status'])
pt, yaw = grasp_point('right')
t = rim_transfer(arm='right', center=list(pt), destination=[pt[0] + 0.05, pt[1] + 0.05, pt[2] - 0.05],
                 radius=0.03, height=0.08, envelope=0.05, neck_radius=0.03, neck_depth=0.0, angle=30, axis='x',
                 geometry_ref='g', attachment_ref='a', tcp_offset_local=GRASP_OFFSET, calibration_ref='grasp_point',
                 max_total_steps=400)
print(t['status'], t['completed_angle_deg'], t['restored_upright'])
r = release_retreat(arm='right', tcp_offset_local=GRASP_OFFSET, calibration_ref='c', support_ref='s',
                    max_total_steps=100, distance=0.05, lift=0.05)
print(r['status'])
""")
    assert receipt["stdout"].split() == ["tracking_reached", "wrist_l", "located", "blocked", "tracking_reached",
                                         "tracking_reached", "tracking_reached", "30.0", "True", "tracking_reached"]
    assert receipt["calls"]["rim_transfer"] == 1 and receipt["calls"]["step"] >= 1


def test_high_level_step_envelope(session):
    receipt = run_ok(session, """
result = step({'high_level': {'operation': 'move_to', 'arm': 'left', 'xyz': [-0.25, 0.05, 1.0], 'yaw': 0,
                              'frame': 'grasp'}})
print(result[4]['high_level']['status'])
""")
    assert receipt["stdout"].strip() == "tracking_reached"


def test_locate_grasp_yaw_uses_move_to_convention(session, runtime):
    out = session.api.locate("red block")
    heading = out["object_pose"]["closing_heading_deg"]
    assert out["object_pose"]["grasp_yaw"] == pytest.approx(runtime.profile.yaw_for_heading(heading, 90.0))
    assert out["xyz"][2] == pytest.approx(out["object_pose"]["top_z"])
    assert session.api.locate("green pyramid")["status"] == "not_found"


def test_both_moves_two_arms_in_the_same_ticks(session, world):
    receipt = run_ok(session, """
r = both(left=dict(xyz=[-0.25, 0.15, 1.05], yaw=0, frame='ee'), right=dict(xyz=[0.25, 0.15, 1.05], yaw=0, frame='ee'))
print(r['left']['status'], r['right']['status'], r['ticks'])
""")
    left_status, right_status, ticks = receipt["stdout"].split()
    assert left_status == right_status == "tracking_reached"
    assert world.ticks == int(ticks) <= 10
    log = world.commands_log
    moving = [k for k in range(1, len(log))
              if log[k]["left"].ee_pose.xyz != log[k - 1]["left"].ee_pose.xyz
              and log[k]["right"].ee_pose.xyz != log[k - 1]["right"].ee_pose.xyz]
    assert len(moving) >= 4
    assert {t["label"] for t in receipt["tracks"]} == {"move_to left", "move_to right"}


def test_async_move_then_wait(session, world):
    receipt = run_ok(session, """
r = move_to('left', [-0.25, 0.2, 1.0], yaw=0, wait=False)
print(r['status'])
g = set_gripper('right', 0)
print(g['status'], g['holding'], g['width'])
w = wait([r['track']])
print(w['tracks'][0]['status'], w['tracks'][0]['track'] == r['track'])
r2 = move_to('left', [-0.25, 0.0, 1.05], yaw=0, wait=False)
print(wait()['tracks'][0]['status'])
""")
    assert receipt["stdout"].split() == ["running", "command_sent", "no", "0.0", "tracking_reached", "True",
                                         "tracking_reached"]


def test_unwaited_async_track_is_finished_at_program_end(session):
    receipt = run_ok(session, "r = move_to('left', [-0.25, 0.2, 1.0], yaw=0, wait=False)")
    assert receipt["unwaited_tracks"][0]["status"] == "tracking_reached"


def test_over_budget_refusal_stops_the_program(session, world):
    world.ticks_limit = world.ticks + 15
    receipt = session.execute("move_to('left', [0.3, 0.3, 0.9], yaw=0)\nprint('moved')")
    assert receipt["stop_reason"] == "over_budget_refused" and "moved" not in receipt["stdout"]
    assert world.ticks == 0
    receipt = run_ok(session, "r = move_to('left', [0.3, 0.3, 0.9], yaw=0, on_stall='return')\nprint(r['status'])")
    assert receipt["stdout"].strip() == "over_budget"


def test_reserve_native_refuses_before_the_stage(session, world):
    world.ticks_limit = world.ticks + 30
    receipt = session.execute("set_gripper('left', 0, reserve_native=40)")
    assert receipt["stop_reason"] == "over_budget_refused" and world.ticks == 0


def test_reset_only_in_practice(runtime, world):
    test_session = ProgramSession(runtime, workspace=None, phase="test")
    receipt = test_session.execute("reset()")
    assert receipt["error"]["type"] == "PermissionError"
    practice = ProgramSession(runtime, workspace=None, phase="practice")
    world.supports_reset = False
    receipt = practice.execute("reset()")
    assert receipt["error"]["type"] == "ApiError" and "reset" in receipt["error"]["message"]

    world.supports_reset = True
    start = {arm: pose for arm, pose in world.poses.items()}
    receipt = practice.execute("""
move_to('left', [-0.2, 0.1, 1.0], yaw=0)
subgoal_done('moved')
obs = reset()
print(obs['tick'])
""")
    assert receipt["ok"] and receipt["stdout"].strip() == "0" and receipt["native_steps"]["resets"] == 1
    assert receipt["native_steps"]["used"] > 0
    assert "subgoals" not in receipt["budget_panel"]
    assert runtime.executor.hold_command("left").ee_pose.xyz == start["left"].xyz


def test_inspect_that_finds_nothing_returns_not_found_and_the_program_goes_on(session):
    receipt = run_ok(session, """
r = inspect('shape', 'purple unicorn')
print(r['status'], r['ref'])
print(inspect('shape', 'red block')['status'])
""")
    assert receipt["stdout"].split() == ["not_found", "None", "measured"]


def test_reset_is_refused_with_few_programs_left_unless_forced(session):
    session.api.executions_left = 4
    receipt = session.execute("reset()")
    assert not receipt["ok"] and "reset() refused" in receipt["error"]["message"]
    assert run_ok(session, "reset(force=True)\nprint('ok')")["stdout"].split() == ["ok"]
    session.api.executions_left = 30
    assert run_ok(session, "reset()\nprint('ok')")["stdout"].split() == ["ok"]


def test_thin_parts_are_gripped_as_deep_as_the_table_allows(session):
    receipt = run_ok(session, """
for h in (0.008, 0.012, 0.03):
    z = grasp_height({'top_z': TABLE_Z + h, 'height_m': h})
    print(round((z - TABLE_Z - FINGERTIP_BEYOND_GRASP_M) * 1000, 1))
""")
    tips = [float(v) for v in receipt["stdout"].split()]
    assert tips[0] == tips[1] == 1.0  # thin parts: fingertips 1 mm above the table
    assert tips[2] > 4.0  # taller parts keep their depth below the top


def test_rim_transfer_refuses_before_moving_when_a_stage_is_out_of_reach(session):
    receipt = run_ok(session, """
def check_reach(xyz, quaternion=None, **kw):
    return {'right': {'reachable': 'unknown', 'reason': 'IK did not converge (closest miss 40 mm)'}}
def pour_preflight(destination, radius, height, envelope, neck_radius, neck_depth, angle, axis, gap):
    raise AssertionError('a skill helper of the same name must not replace the library one')
pt, yaw = grasp_point('right')
t = rim_transfer(arm='right', center=list(pt), destination=[pt[0] + 0.05, pt[1] + 0.05, pt[2] - 0.05],
                 radius=0.03, height=0.08, envelope=0.05, neck_radius=0.03, neck_depth=0.0, angle=30, axis='x',
                 geometry_ref='g', attachment_ref='a', tcp_offset_local=GRASP_OFFSET, calibration_ref='grasp_point',
                 max_total_steps=400)
print(t['status'], t['unreachable']['stage'], t['calls'])
""")
    assert receipt["stdout"].split() == ["unreachable", "clearance_lift", "0"]
    assert receipt["native_steps"]["used"] == 0


PICK_RED = """
red = locate('red block')['object_pose']
blue = locate('blue block')['object_pose']
got = pick('left', red)
real_move = move_to
"""


def test_place_stops_holding_when_the_raise_fails(session):
    receipt = run_ok(session, PICK_RED + """
def move_to(arm, xyz, quaternion=None, **kw):
    if kw.get('label') == 'place_raise':
        return {'status': 'stalled'}
    return real_move(arm, xyz, quaternion, **kw)
r = place('left', [blue['center_xyz'][0], blue['center_xyz'][1], blue['top_z'] + 0.03])
print(got['status'], r['status'], 'carry' in r, 'open' in r)
""")
    assert receipt["stdout"].split() == ["lifted", "raise_failed", "False", "False"]


def test_place_withholds_the_release_when_lowered_off_target(session):
    receipt = run_ok(session, PICK_RED + """
def move_to(arm, xyz, quaternion=None, **kw):
    out = real_move(arm, xyz, quaternion, **kw)
    if kw.get('label') == 'place_lower':
        out = dict(out, actual_xyz=[xyz[0] + 0.03, xyz[1], xyz[2]])
    return out
r = place('left', [blue['center_xyz'][0], blue['center_xyz'][1], blue['top_z'] + 0.03], max_release_error_m=0.01)
print(r['status'], r['release_error_m'], 'open' in r)
""")
    assert receipt["stdout"].split() == ["release_withheld", "0.03", "False"]


HANDOVER = PICK_RED + """
real_grip = set_gripper
grips = []
def set_gripper(arm, command, **kw):
    out = dict(real_grip(arm, command, **kw))
    grips.append(kw.get('label'))
    if kw.get('label') in ('handover_close', 'handover_check'):
        out['holding'] = HOLDS
    return out
giver_pt = grasp_point('left')[0]
"""


def test_handover_opens_the_giver_only_after_the_receiver_holds(session):
    receipt = run_ok(session, HANDOVER.replace("HOLDS", "'yes'") + """
r = handover('left', 'right', [giver_pt[0] + 0.05, giver_pt[1], giver_pt[2]], yaw=180.0, pitch=0.0)
print(r['status'], grips[-4:] == ['handover_open', 'handover_close', 'handover_release', 'handover_check'])
""")
    assert receipt["stdout"].split() == ["handed_over", "True"]
    assert receipt["calls"].get("handover") == 1


def test_handover_keeps_the_giver_closed_when_the_receiver_misses(session):
    receipt = run_ok(session, HANDOVER.replace("HOLDS", "'no'") + """
r = handover('left', 'right', [giver_pt[0] + 0.05, giver_pt[1], giver_pt[2]], yaw=180.0, pitch=0.0)
print(r['status'], 'handover_release' in grips, 'back_off' in r)
""")
    assert receipt["stdout"].split() == ["receiver_missed", "False", "True"]


def test_handover_refuses_a_grasp_on_the_givers_fingers(session):
    receipt = run_ok(session, HANDOVER.replace("HOLDS", "'yes'") + """
r = handover('left', 'right', list(giver_pt + [0.01, 0, 0]), yaw=180.0)
print(r['status'], len([g for g in grips if g and g.startswith('handover')]))
""")
    assert receipt["stdout"].split() == ["too_close", "0"]


def test_pick_refuses_before_opening_when_the_hover_is_out_of_reach(session):
    receipt = run_ok(session, """
red = locate('red block')['object_pose']
def check_reach(xyz, quaternion=None, **kw):
    return {'left': {'reachable': False}, 'right': {'reachable': False}}
r = pick('left', red, yaw=0.0)
print(r['status'], 'open' in r)
""")
    assert receipt["stdout"].split() == ["hover_unreachable", "False"]


def test_checkpoint_accepts_a_computed_condition(session):
    receipt = run_ok(session, "checkpoint('aligned', True, error_mm=2.0)\nprint('passed')")
    assert receipt["stdout"].split() == ["passed"]
    receipt = session.execute("checkpoint('aligned', 3.2 < 1.0, error_mm=3.2)\nprint('not reached')")
    assert receipt["stop_reason"] == "checkpoint_failed" and "not reached" not in receipt["stdout"]
