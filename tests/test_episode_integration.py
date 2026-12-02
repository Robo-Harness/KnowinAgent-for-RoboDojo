import json

import pytest

from knowin_agent.agents.llm import ModelTurn, ScriptedModel, ToolCall, call
from knowin_agent.core.recorder import read_table
from knowin_agent.episode import run_episode

PROGRAM = """
red = locate('red block')['objects'][0]['object_pose']
blue = locate('blue block')['objects'][0]['object_pose']
got = pick('left', red)
print('pick', got['status'], got.get('holding'))
target = [blue['center_xyz'][0], blue['center_xyz'][1], blue['top_z'] + 0.02]
placed = place('left', target)
print('place', placed['status'])
subgoal_done('red_on_blue')
"""


def mock_config(phase, **extra):
    return {"backend": {"kind": "mock"}, "perception": {"depth": "mock"}, "phase": phase, "brief": None,
            "video_stride": 0, "switches": {"agent.action_mode": "hybrid"}, **extra}


def test_practice_episode_runs_programs_writes_knowledge_and_freezes(tmp_path):
    model = ScriptedModel([
        call("read_file", "read the skill template", path="skill/SKILL.md"),
        call("write_file", "record the skill", path="skill/skill.py",
             text="def stack_red():\n    return 'ok'\n"),
        call("exec", "pick and place in one program", code="print(stack_red())\n" + PROGRAM),
    ])
    result = run_episode(mock_config("practice"), tmp_path / "run", task_model=model)
    assert result["stop_reason"] == "episode_over:task_ended"
    assert result["evaluation_host_only"]["success"] is True
    assert result["executions"] == 1
    frozen = tmp_path / "run" / "frozen"
    assert "def stack_red" in (frozen / "skill.py").read_text() and (frozen / "manifest.json").exists()
    assert (frozen / "SKILL.md").is_file()
    assert (frozen / "shared").exists()  # shared library staged and frozen with the task knowledge
    manifest = json.loads((tmp_path / "run" / "manifest.json").read_text())
    assert manifest["switches"]["agent.action_mode"] == "hybrid" and manifest["results"]["score"] == 100.0
    receipt = [r for r in read_table(tmp_path / "run", "tool_calls") if r["tool"] == "exec"][-1]
    assert receipt["result"]["stop_reason"] == "episode_over"  # success ends the episode mid-program
    system = model.seen[0]["messages"][0]["content"]
    assert "Principles" in system and "Program API" in system and "skill/SKILL.md §1 Plan" in system
    assert "exec" in model.seen[0]["tools"] and "write_file" in model.seen[0]["tools"]


def test_contained_agent_sees_workspace_not_host_path(tmp_path):
    model = ScriptedModel([call("finish", "", outcome="failed", summary="look")])
    config = dict(mock_config("practice"), agent={"isolation": {"kind": "docker"}})
    run_episode(config, tmp_path / "run", task_model=model)
    system = model.seen[0]["messages"][0]["content"]
    assert "Workspace: /workspace (practice" in system and str(tmp_path) not in system


def test_each_execution_leaves_replay_artifacts(tmp_path):
    model = ScriptedModel([
        call("exec", "first", code="print('a')"),
        call("exec", "second", code="move_to('left', [-0.2, 0.0, 0.95], frame='grasp')"),
        call("finish", "", outcome="partial", summary="done"),
    ])
    run_episode(dict(mock_config("practice"), video_stride=1), tmp_path / "run", task_model=model)
    obs = tmp_path / "run" / "observations"
    assert sorted(p.name for p in obs.iterdir()) == ["000000", "000001", "000002"]
    for folder in obs.iterdir():
        state = json.loads((folder / "state.json").read_text())
        assert len(state["state"]["left_ee_pose"]) == 7 and "right_arm_joint_state" in state["state"]
        assert list(folder.glob("current_cam_*.png"))
    moved = json.loads((obs / "000002" / "state.json").read_text())["tick"]
    assert moved > json.loads((obs / "000001" / "state.json").read_text())["tick"]


def test_test_episode_uses_frozen_knowledge_read_only(tmp_path):
    practice = ScriptedModel([
        call("write_file", "", path="skill/skill.py", text="def lift_height():\n    return 0.06\n"),
        call("finish", "", outcome="partial", summary="wrote a helper"),
    ])
    run_episode(mock_config("practice"), tmp_path / "pg", task_model=practice)
    test = ScriptedModel([
        call("write_file", "should be refused", path="skill/skill.py", text="x = 1"),
        call("exec", "use the frozen helper", code="print(lift_height())"),
        call("finish", "", outcome="partial", summary="done"),
    ])
    result = run_episode(mock_config("test", knowledge_from=str(tmp_path / "pg" / "frozen")), tmp_path / "test",
                         task_model=test)
    assert "write_file" not in test.seen[0]["tools"]
    tool_msgs = [m for m in test.seen[1]["messages"] if m["role"] == "tool"]
    assert "unknown tool" in tool_msgs[0]["content"]
    exec_msg = [m for m in test.seen[2]["messages"] if m["role"] == "tool"][-1]["content"]
    assert "0.06" in exec_msg
    assert "frozen_dir" not in result


def test_hybrid_mode_exposes_only_perception_and_exec(tmp_path):
    model = ScriptedModel([call("finish", "", outcome="failed", summary="inspect tools")])
    run_episode(mock_config("test"), tmp_path / "r", task_model=model)
    tools = set(model.seen[0]["tools"])
    assert {"exec", "locate", "inspect", "check_reach", "remember", "interact", "finish"} <= tools
    assert not tools & {"move_to", "gripper", "rotate", "advance", "run_skill", "grasp_candidates",
                        "reach_query", "center_over", "observe", "skill_info", "cancel_track"}
    system = model.seen[0]["messages"][0]["content"]
    assert "Before the first motion" in system
    assert "Specified execution" not in system


def test_code_mode_hides_motion_tools_and_switch_off_delegation(tmp_path):
    model = ScriptedModel([call("finish", "", outcome="failed", summary="inspect tools")])
    run_episode(mock_config("test", switches={"agent.action_mode": "code", "agent.delegation": False}),
                tmp_path / "r", task_model=model)
    tools = set(model.seen[0]["tools"])
    assert "exec" in tools and "locate" in tools
    assert not tools & {"move_to", "gripper", "rotate", "interact"}


def test_program_mode_hides_perception_tools(tmp_path):
    model = ScriptedModel([call("finish", "", outcome="failed", summary="inspect tools")])
    run_episode(mock_config("test", switches={"agent.action_mode": "program"}), tmp_path / "r", task_model=model)
    tools = set(model.seen[0]["tools"])
    assert {"exec", "remember", "finish"} <= tools
    assert not tools & {"locate", "inspect", "check_reach", "move_to", "run_skill"}


@pytest.mark.parametrize("scored", [True, False])
def test_practice_feedback_switch_controls_score_and_prompt(tmp_path, scored):
    model = ScriptedModel([call("exec", "look", code="print('a')"),
                           call("finish", "", outcome="partial", summary="done")])
    config = dict(mock_config("practice"), switches={"evolution.practice_feedback": scored})
    run_episode(config, tmp_path / "run", task_model=model)
    receipt = [r for r in read_table(tmp_path / "run", "tool_calls") if r["tool"] == "exec"][0]
    assert (receipt["result"].get("score_feedback") is not None) is scored
    system = model.seen[0]["messages"][0]["content"]
    assert ("Score feedback in this practice" in system) is scored
    assert ("No score feedback in this practice" in system) is not scored
    assert "redo the attempt with\nthe change" in system and "choose the build site first" in system


def test_practice_continues_after_a_failed_attempt_and_resets(tmp_path):
    wander = ("s = get_observation()['state']\nhold = {'left_ee_pose': s['left_ee_pose'], 'right_ee_pose': "
              "s['right_ee_pose']}\nfor _ in range(12):\n    step(hold)")
    model = ScriptedModel([
        call("exec", "use up the actions", code=wander),
        call("exec", "start again", code="reset()\nprint('again')"),
        call("finish", "", outcome="partial", summary="ran out once, reset"),
    ])
    config = dict(mock_config("practice"), backend={"kind": "mock", "ticks_limit": 8})
    result = run_episode(config, tmp_path / "run", task_model=model)
    receipts = [r["result"] for r in read_table(tmp_path / "run", "tool_calls") if r["tool"] == "exec"]
    assert receipts[0]["stop_reason"] == "episode_over" and "reset()" in receipts[0]["attempt_over"]
    assert receipts[1]["ok"] and receipts[1]["native_steps"]["resets"] == 1 and "attempt_over" not in receipts[1]
    assert result["stop_reason"] == "finished" and result["executions"] == 2


def test_test_episode_still_ends_with_the_attempt(tmp_path):
    wander = ("s = get_observation()['state']\nhold = {'left_ee_pose': s['left_ee_pose'], 'right_ee_pose': "
              "s['right_ee_pose']}\nfor _ in range(12):\n    step(hold)")
    model = ScriptedModel([call("exec", "use up the actions", code=wander),
                           call("finish", "", outcome="failed", summary="never reached")])
    config = dict(mock_config("test"), backend={"kind": "mock", "ticks_limit": 8})
    result = run_episode(config, tmp_path / "run", task_model=model)
    assert result["stop_reason"] == "episode_over:action_limit"


def test_programs_that_move_nothing_are_not_counted(tmp_path):
    model = ScriptedModel([
        call("exec", "measure only", code="print(locate('red block')['status'])"),
        call("exec", "measure again", code="print(locate('blue block')['status'])"),
        call("exec", "pick and place", code=PROGRAM),
    ])
    result = run_episode(mock_config("practice", limits={"max_executions": 5}), tmp_path / "run", task_model=model)
    assert result["executions"] == 1
    rows = [r for r in read_table(tmp_path / "run", "tool_calls") if r.get("tool") == "exec"]
    receipts = [r["result"] for r in rows]
    assert [r.get("executions_used") for r in receipts] == [0, 0, 1]
    assert receipts[1]["measure_only_uncounted"] == "2/5" and receipts[2]["executions_limit"] == 5


def test_only_two_motionless_programs_in_a_row_are_free(tmp_path):
    measure = "print(locate('red block')['status'])"
    model = ScriptedModel([call("exec", f"measure {n}", code=measure) for n in range(4)]
                          + [call("exec", "pick and place", code=PROGRAM)])
    run_episode(mock_config("practice", limits={"max_executions": 9}), tmp_path / "run", task_model=model)
    receipts = [r["result"] for r in read_table(tmp_path / "run", "tool_calls") if r.get("tool") == "exec"]
    assert [r.get("executions_used") for r in receipts] == [0, 0, 1, 2, 3]
    assert ["idle_notice" in r for r in receipts] == [False, False, True, True, False]


def _setback_kit(phase="practice"):
    from types import SimpleNamespace
    return SimpleNamespace(phase=phase, setback=None, last_score=None, submissions=0)


def _receipt(kit, score, *, used=10, tracks=()):
    from knowin_agent.assembly import _setback_notice
    kit.submissions += 1
    data = {"score_feedback": score, "native_steps": {"used": used}, "tracks": [{"result": t} for t in tracks]}
    return _setback_notice(kit, data, used > 0, False)


def test_setback_notice_after_a_drop_whose_recovery_failed():
    kit = _setback_kit()
    assert _receipt(kit, 15.0) is None
    assert _receipt(kit, 15.0, tracks=[{"status": "dropped"}]) is None  # the drop itself
    assert _receipt(kit, 15.0) is None                                    # first recovery program
    notice = _receipt(kit, 15.0)
    assert notice and "a held part dropped at execution 2" in notice and "reset()" in notice
    assert _receipt(kit, 15.0, tracks=[{"status": "done", "commanded": 0.0, "holding": "yes"}]) is None
    assert kit.setback is None  # re-gripped: the setback is over


def test_setback_notice_after_the_score_fell_and_not_in_tests():
    kit = _setback_kit()
    _receipt(kit, 40.0)
    _receipt(kit, 15.0)
    _receipt(kit, 15.0)
    assert "the score fell" in _receipt(kit, 15.0)
    assert _receipt(kit, 45.0) is None and kit.setback is None
    test_kit = _setback_kit("test")
    for score in (40.0, None, None, None):
        assert _receipt(test_kit, score, tracks=[{"status": "dropped"}]) is None
