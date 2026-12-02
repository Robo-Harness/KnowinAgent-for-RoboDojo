"""Preloaded grasp-hold, insertion, arm-choice and pre-release checks of the program library (mock backend)."""
import math

import numpy as np
import pytest

from knowin_agent.backends.mock import TABLE_Z
from knowin_agent.program.session import ProgramSession


@pytest.fixture
def session(runtime):
    return ProgramSession(runtime, workspace=None, phase="practice")


def run_ok(session, code):
    receipt = session.execute(code)
    assert receipt["ok"], receipt["error"]
    return receipt


PICK_RED = """
red = locate('red block')['object_pose']
got = pick('left', red)
real_move = move_to
real_width = finger_width
"""


def test_pick_with_a_hold_test_lifts_holds_and_jogs(session, world):
    receipt = run_ok(session, """
red = locate('red block')['object_pose']
p = pick('left', red, hold_ticks=2, hold_jog=0.02)
h = p['hold']
print(p['status'], h['status'], h['jog']['status'], h['back']['status'], h['opening_drop'] <= 0.1)
""")
    assert receipt["stdout"].split() == ["lifted", "held", "tracking_reached", "tracking_reached", "True"]
    assert world.objects["red block"].held_by == "left"


def test_hold_test_reports_slipping_and_empty_without_opening(session):
    receipt = run_ok(session, PICK_RED + """
widths = [0.6, 0.4]
def finger_width(arm):
    return widths.pop(0)
a = hold_test('left', lift=0.02, hold_ticks=1)
widths = [0.6, 0.01]
b = hold_test('left', lift=0.0, jog=0.02)
finger_width = real_width
print(a['status'], a['opening_drop'], b['status'], get_observation()['state']['left_ee_joint_state'][0] < 0.5)
""")
    assert receipt["stdout"].split() == ["slipping", "0.2", "empty", "True"]


def test_hold_test_refuses_an_empty_hand_and_reports_a_drop(session):
    receipt = run_ok(session, PICK_RED + """
def move_to(arm, xyz, quaternion=None, **kw):
    out = real_move(arm, xyz, quaternion, **kw)
    return dict(out, status='dropped') if kw.get('label') == 'hold_lift' else out
d = hold_test('right')
e = hold_test('left', lift=0.02, jog=0.02)
print(d['status'], e['status'], 'jog' in e)
""")
    assert receipt["stdout"].split() == ["not_holding", "dropped", "False"]


def test_pick_reports_a_failed_hold(session):
    receipt = run_ok(session, """
red = locate('red block')['object_pose']
def finger_width(arm):
    return 0.0 if checked else 0.5
checked = False
def wait(tracks=None, ticks=None, seconds=None):
    global checked
    checked = True
    return {'waited_ticks': 0, 'tracks': []}
p = pick('left', red, hold_ticks=3)
print(p['status'], p['hold']['status'])
""")
    assert receipt["stdout"].split() == ["hold_empty", "empty"]


def test_insert_along_axis_steps_keeps_orientation_and_twists(session):
    receipt = run_ok(session, PICK_RED + """
pt = grasp_point('left')[0]
q0 = list(get_observation()['state']['left_ee_pose'][3:])
r = insert_along_axis('left', [pt[0], pt[1], pt[2] + 0.04], [1.0, 0.0, 0.0], 0.03, step=0.008, twist_deg=30)
print(r['status'], r['steps'], r['depth_m'], r['twisted_deg'])
now = grasp_point('left')[0]
print(round(float(now[0] - pt[0]), 3), round(float(now[2] - pt[2]), 3))
""")
    lines = receipt["stdout"].splitlines()
    assert lines[0].split() == ["twisted_unverified", "4", "0.03", "30.0"]
    assert lines[1].split() == ["0.03", "0.04"]


def test_insert_along_axis_stops_blocked_against_the_table_and_searches(session):
    receipt = run_ok(session, PICK_RED + """
pt = grasp_point('left')[0]
r = insert_along_axis('left', list(pt), [0.0, 0.0, -1.0], 0.2, step=0.02, search=0.004, max_searches=2)
print(r['status'], r['depth_m'] > 0.0, len(r['searches']), r['opening_after'] > 0.02)
""")
    assert receipt["stdout"].split() == ["blocked", "True", "2", "True"]


def test_insert_along_axis_keeps_the_offset_that_advances(session):
    receipt = run_ok(session, PICK_RED + """
pt = grasp_point('left')[0]
def move_to(arm, xyz, quaternion=None, **kw):
    out = real_move(arm, xyz, quaternion, **kw)
    if kw.get('label') == 'insert_step' and abs(xyz[1] - pt[1]) < 1e-6 and xyz[2] < pt[2] - 0.009:
        return dict(out, status='blocked', actual_xyz=[pt[0], pt[1], pt[2] - 0.01])
    return out
r = insert_along_axis('left', list(pt), [0.0, 0.0, -1.0], 0.03, step=0.01, search=0.003)
print(r['status'], r['depth_m'], len(r['searches']), r['lateral_xyz'])
""")
    status, depth, searches, lateral = receipt["stdout"].split(" ", 3)
    assert status == "inserted_unverified" and float(depth) == pytest.approx(0.03)
    assert int(searches) >= 1 and "0.003" in lateral


def test_insert_along_axis_refuses_unreachable_and_empty(session, world):
    receipt = run_ok(session, PICK_RED + """
pt = grasp_point('left')[0]
real_reach = check_reach
def check_reach(xyz, quaternion=None, **kw):
    return {'left': {'reachable': False}}
r = insert_along_axis('left', list(pt), [0, 0, -1], 0.02, twist_deg=60)
check_reach = real_reach
e = insert_along_axis('right', [0.2, -0.1, 1.0], [0, 0, -1], 0.02)
print(r['status'], r['stage'], e['status'])
""")
    assert receipt["stdout"].split() == ["reach_unconfirmed", "entry", "not_holding"]


def test_insert_along_axis_stops_when_the_grasp_changes(session):
    receipt = run_ok(session, PICK_RED + """
pt = grasp_point('left')[0]
widths = [0.6, 0.58, 0.3]
def finger_width(arm):
    return widths.pop(0) if widths else 0.3
r = insert_along_axis('left', [pt[0], pt[1], pt[2] + 0.05], [0, 0, -1], 0.04, step=0.01)
print(r['status'], r['steps'])
""")
    assert receipt["stdout"].split() == ["grasp_changed", "2"]


def test_choose_arm_needs_every_stage_and_prefers_less_travel(session):
    receipt = run_ok(session, """
calls = []
def check_reach(xyz, quaternion=None, **kw):
    arm = kw['arms'][0]
    calls.append((arm, kw.get('yaw')))
    ok = not (arm == 'left' and xyz[2] < 0.9) and not (arm == 'right' and kw.get('yaw') == 150.0)
    return {arm: {'reachable': ok, 'joint_travel_deg': 40.0 if kw.get('yaw', 0) > 100 else 20.0}}
stages = [[0.1, 0.0, 1.0], {'xyz': [0.1, 0.0, 0.85], 'yaw_offset': 60}]
r = choose_arm(stages, yaws=[90.0, -90.0])
print(r['status'], r['arm'], r['yaw'], r['joint_travel_deg'], ('right', 150.0) in calls)
u = choose_arm(stages, arms=['left'], yaws=[90.0])
print(u['status'], u['best_partial']['reached'], u['best_partial']['failed']['stage'])
""")
    lines = receipt["stdout"].splitlines()
    assert lines[0].split() == ["reachable", "right", "-90.0", "40.0", "True"]
    assert lines[1].split() == ["unreachable", "1", "1"]


def test_release_check_predicts_where_the_part_lands(session):
    receipt = run_ok(session, PICK_RED + """
pt = grasp_point('left')[0]
box = {'polygon': [[pt[0] - 0.05, pt[1] - 0.05], [pt[0] + 0.05, pt[1] - 0.05], [pt[0] + 0.05, pt[1] + 0.05],
                   [pt[0] - 0.05, pt[1] + 0.05]]}
below = got['grasp_z'] - (red['top_z'] - red['height_m'])
ok = release_check('left', box, below, pt[2] - below - 0.01)
high = release_check('left', box, below, pt[2] - below - 0.05)
off = release_check('left', {'center': [pt[0] + 0.04, pt[1]], 'radius': 0.03}, below, pt[2] - below, margin=0.005)
low = release_check('left', box, below, pt[2] - below + 0.02)
print(ok['status'], ok['inside_m'], high['status'], off['status'], low['status'])
""")
    assert receipt["stdout"].split() == ["ok", "0.05", "too_high", "outside", "below_support"]


def test_place_withholds_a_release_from_too_high(session):
    receipt = run_ok(session, PICK_RED + """
blue = locate('blue block')['object_pose']
def move_to(arm, xyz, quaternion=None, **kw):
    out = real_move(arm, xyz, quaternion, **kw)
    if kw.get('label') == 'place_lower':
        out = dict(out, status='blocked', actual_xyz=[xyz[0], xyz[1], xyz[2] + 0.04])
    return out
r = place('left', [blue['center_xyz'][0], blue['center_xyz'][1], blue['top_z'] + 0.03], max_drop_m=0.015)
print(r['status'], r['release_height_m'], 'open' in r)
""")
    assert receipt["stdout"].split() == ["release_too_high", "0.04", "False"]


def test_displaced_reports_a_moved_object_and_keeps_still_ones(session, world):
    receipt = run_ok(session, """
snap = scene_snapshot(['red block', 'blue block', 'green pyramid'])
red = locate('red block')['object_pose']
pick('left', red)
place('left', [red['center_xyz'][0], red['center_xyz'][1] - 0.06, red['top_z'] + 0.004])
d = displaced(snap)
print(d['status'], d['displaced'], d['objects']['blue block']['status'], d['objects']['green pyramid']['status'])
print(d['objects']['red block']['moved_m'] > 0.04)
""")
    lines = receipt["stdout"].splitlines()
    assert lines[0].split() == ["displaced", "['red", "block']", "unchanged", "unmeasured"]
    assert lines[1] == "True"


def test_displaced_reports_a_lost_object(session, world):
    receipt = run_ok(session, """
snap = scene_snapshot({'red block': None})
real_locate = locate
def locate(text, camera='head', pixel=None, max_objects=1):
    return {'status': 'not_found', 'objects': [], 'object_pose': None}
print(displaced(snap)['status'])
""")
    assert receipt["stdout"].split() == ["lost"]


def test_path_clearance_flags_routes_that_pass_too_close(session):
    receipt = run_ok(session, """
box = {'center_xyz': [0.0, 0.0, 0.85], 'length_m': 0.10, 'width_m': 0.04, 'height_m': 0.10, 'long_axis_deg': 90.0}
far = path_clearance([[-0.2, 0.0, 1.0], [0.2, 0.0, 1.0]], {'rack': box}, clearance=0.03)
near = path_clearance([[-0.2, 0.0, 0.92], [0.2, 0.0, 0.92]], {'rack': box}, clearance=0.03)
side = path_clearance([[0.035, -0.2, 0.85], [0.035, 0.2, 0.85]], {'rack': box}, clearance=0.03)
print(far['status'], far['nearest']['distance_m'], near['status'], near['conflicts'][0]['distance_m'], side['status'])
""")
    assert receipt["stdout"].split() == ["clear", "0.1", "conflict", "0.02", "conflict"]


def test_jet_landing_and_speed_round_trip():
    ns = {"np": np, "math": math}
    from importlib import resources
    exec(resources.files("knowin_agent.program.library").joinpath("pour.py").read_text(), ns)
    mouth, rim = [0.10, 0.0, 0.95], [0.10, 0.0, 0.85]
    outflow = [math.cos(math.radians(-30)), 0.0, math.sin(math.radians(-30))]
    hit = ns["jet_landing"](mouth, outflow, rim, 0.04, exit_speed=0.4)
    assert hit["status"] == "outside" and hit["throw_m"] > 0.04
    assert hit["landing_xyz"][0] > mouth[0] and hit["landing_xyz"][1] == pytest.approx(0.0)
    aimed = ns["jet_landing"](hit["aim_mouth_xyz"], outflow, rim, 0.04, exit_speed=0.4)
    assert aimed["status"] == "inside" and aimed["miss_m"] < 1e-3
    fit = ns["jet_speed"](mouth, outflow, [hit["landing_xyz"][0], 0.01, rim[2]])
    assert fit["status"] == "measured" and fit["exit_speed"] == pytest.approx(0.4, abs=1e-3)
    assert fit["lateral_m"] == pytest.approx(0.01)
    slow = ns["jet_landing"](mouth, outflow, rim, 0.04, exit_speed=0.0)
    assert slow["status"] == "inside" and slow["throw_m"] == 0.0
    assert ns["jet_landing"]([0.1, 0.0, 0.80], outflow, rim, 0.04)["status"] == "mouth_below_rim"
    assert ns["jet_speed"](mouth, [0, 0, -1], rim)["status"] == "vertical_outflow"
    assert ns["jet_speed"](mouth, outflow, [0.0, 0.0, 0.85])["status"] == "inconsistent"
