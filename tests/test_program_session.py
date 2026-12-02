import shutil
from pathlib import Path

import pytest

from knowin_agent.core.recorder import RunRecorder, read_table
from knowin_agent.program.session import ProgramSession
from knowin_agent.program.tools import program_tools

PACKAGED_SHARED = Path(__file__).resolve().parents[1] / "knowin_agent/library/shared"

@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "workspace"
    for name in ("skill", "shared", "scratch"):
        (root / name).mkdir(parents=True)
    return root


LIFT = ('"""Task skill code."""\n\n\n# ==== lift\n\n'
        "def lift(arm, dz):\n"
        "    point, yaw = grasp_point(arm)\n"
        "    return move_to(arm, [point[0], point[1], point[2] + dz], yaw=yaw, frame='grasp', on_stall='return')\n")


def test_the_workspace_skill_is_preloaded(runtime, world, workspace):
    (workspace / "skill" / "skill.py").write_text(LIFT)
    session = ProgramSession(runtime, workspace=workspace)
    before = runtime.grasp_point("left")[2]
    receipt = session.execute("r = lift('left', 0.04)\nprint(r['status'])")
    assert receipt["ok"] and receipt["stdout"].strip() == "tracking_reached"
    assert runtime.grasp_point("left")[2] == pytest.approx(before + 0.04, abs=0.004)
    assert receipt["preload"] == {"loaded": ["skill/skill.py"]}
    again = session.execute("print(lift('left', -0.02)['status'])", include=["skill/skill.py"])
    assert again["ok"] and "preload" not in again, "unchanged workspace code is not loaded again"
    assert again["includes"] == [{"name": "skill/skill.py", "status": "preloaded"}]


def test_a_changed_skill_is_reloaded_and_a_broken_one_reported(runtime, workspace):
    (workspace / "skill" / "skill.py").write_text("def answer():\n    return 1\n")
    session = ProgramSession(runtime, workspace=workspace)
    assert session.execute("print(answer())")["stdout"].strip() == "1"
    (workspace / "skill" / "skill.py").write_text("def answer():\n    return 2\n")
    receipt = session.execute("print(answer())")
    assert receipt["stdout"].strip() == "2" and receipt["preload"]["loaded"] == ["skill/skill.py"]
    (workspace / "skill" / "skill.py").write_text("def answer(:\n")
    receipt = session.execute("print('program runs')")
    assert receipt["ok"] and receipt["stdout"].strip() == "program runs"
    assert receipt["preload"]["failed"][0]["file"] == "skill/skill.py"
    assert session.execute("print(answer())")["stdout"].strip() == "2"


def test_the_task_skill_wins_over_a_shared_function_of_the_same_name(runtime, workspace):
    shutil.copy(PACKAGED_SHARED / "geometry.py", workspace / "shared" / "geometry.py")
    (workspace / "skill" / "skill.py").write_text("def quat_matrix(q):\n    return 'task version'\n")
    receipt = ProgramSession(runtime, workspace=workspace).execute("print(quat_matrix([1, 0, 0, 0]))")
    assert receipt["stdout"].strip() == "task version"
    assert receipt["preload"]["loaded"] == ["shared/geometry.py", "skill/skill.py"]


def test_packaged_shared_geometry_is_preloaded(runtime, workspace):
    source = PACKAGED_SHARED
    shutil.copy(source / "geometry.py", workspace / "shared" / "geometry.py")
    session = ProgramSession(runtime, workspace=workspace)
    receipt = session.execute("""
target = contact_ee_target([0.1, 0.2, 0.9], [1, 0, 0, 0], [0.0, 0.0, 0.1])
print([round(float(v), 3) for v in target])
cal = get_observation()['camera_calibration']['cam_head']
w, h = cal['size']
point = rgb_plane_point(get_observation(), 'cam_head', [w / 2, h / 2], TABLE_Z)
print(round(float(point[2]), 3))
""", include=["tools/high_level.py", "shared/geometry.py"])
    assert receipt["ok"], receipt["error"]
    lines = receipt["stdout"].split("\n")
    assert lines[0] == "[0.1, 0.2, 0.8]" and float(lines[1]) == pytest.approx(runtime.profile.table_z)
    assert receipt["includes"] == [{"name": "tools/high_level.py", "status": "preloaded"},
                                   {"name": "shared/geometry.py", "status": "preloaded"}]


def test_preloaded_legacy_include_names_are_accepted_without_a_workspace(runtime):
    session = ProgramSession(runtime, workspace=None)
    receipt = session.execute("print(callable(pick), callable(rim_transfer), callable(guarded_move))",
                              include=["tools/high_level.py", "tools/manipulation.py", "tools/pour.py",
                                       "primitives/closed_loop/motion.py"])
    assert receipt["ok"] and receipt["stdout"].split() == ["True", "True", "True"]
    assert all(row["status"] == "preloaded" for row in receipt["includes"])


@pytest.mark.parametrize("entry", ["../outside.py", "skill/SKILL.md", "/etc/passwd", "skill/missing.py",
                                   "scratch/tmp.py"])
def test_includes_outside_skills_are_rejected(runtime, world, workspace, entry):
    (workspace / "scratch" / "tmp.py").write_text("x = 1\n")
    session = ProgramSession(runtime, workspace=workspace)
    receipt = session.execute("print('ran')", include=[entry])
    assert receipt["error"]["type"] == "IncludeError" and receipt["stdout"] == "" and world.ticks == 0


def test_receipt_fields_and_recorder_trace(runtime, tmp_path):
    recorder = RunRecorder(tmp_path / "run")
    scores = iter([12.5])
    session = ProgramSession(runtime, workspace=None, phase="practice", recorder=recorder,
                             score_feedback=lambda: next(scores))
    receipt = session.execute("print('hello')\nmove_to('right', [0.25, 0.05, 1.0], yaw=0, label='probe')\n"
                              "checkpoint('done', 'mark')")
    assert receipt["ok"] and receipt["stop_reason"] == "completed" and receipt["error"] is None
    for key in ("stdout", "native_steps", "tracks", "calls", "checkpoints", "budget_panel", "interruption",
                "score_feedback", "includes"):
        assert key in receipt
    assert receipt["score_feedback"] == 12.5
    assert receipt["native_steps"]["used"] == receipt["native_steps"]["after"] - receipt["native_steps"]["before"] > 0
    assert receipt["calls"] == {"checkpoint": 1, "move_to": 1}
    assert receipt["tracks"][0]["label"] == "move_to right" and receipt["tracks"][0]["status"] == "done"
    assert receipt["budget_panel"]["labeled_stages"]["probe"]["stages"] == 1
    rows = read_table(tmp_path / "run", "tool_calls")
    assert len(rows) == 1 and rows[0]["tool"] == "exec" and rows[0]["scope"] == "task" and rows[0]["ok"] is True
    assert rows[0]["arguments"]["code"].startswith("print('hello')") and "stdout" not in rows[0]["result"]
    assert rows[0]["result"]["stop_reason"] == "completed"
    test_session = ProgramSession(runtime, workspace=None, phase="test")
    assert "score_feedback" not in test_session.execute("x = 1")


def test_program_tools_exec_and_api_reference(runtime):
    session = ProgramSession(runtime, workspace=None)
    tools = {t.name: t for t in program_tools(session)}
    assert set(tools) == {"exec", "api_reference"}
    assert tools["exec"].schema()["function"]["parameters"]["required"] == ["code"]
    out = tools["exec"].handler({"code": "print(get_instruction())"})
    assert out.data["ok"] and "error" not in out.data and out.data["stdout"].strip() == runtime.backend.instruction()
    assert out.images == []
    viewed = tools["exec"].handler({"code": "v = observe('left', [-0.15, 0.10, 0.77])\nprint(v['status'])"})
    assert viewed.data["stdout"].strip() == "tracking_reached" and viewed.images[0][1].ndim == 3
    failed = tools["exec"].handler({"code": "import os"})
    assert failed.data["error"]["type"] == "SandboxError"
    doc = tools["api_reference"].handler({}).data["text"]
    assert "move_to" in doc and "What things cost" in doc
    assert "pick" in tools["api_reference"].handler({"topic": "manipulation"}).data["text"]


def test_episode_end_is_reported(runtime, world):
    world.ticks_limit = world.ticks + 3
    session = ProgramSession(runtime, workspace=None)
    receipt = session.execute("move_to('left', [-0.25, 0.1, 1.0], yaw=0, final=True, on_stall='return')\n"
                              "move_to('left', [-0.25, 0.0, 1.0], yaw=0)\nprint('after')")
    assert receipt["stop_reason"] == "episode_over" and "after" not in receipt["stdout"]
    assert receipt["error"]["line"] == 2
