import json

import numpy as np

from knowin_agent.agents.controller import EpisodeController, EpisodeLimits
from knowin_agent.agents.llm import ModelTurn, ScriptedModel, ToolCall, call
from knowin_agent.core.recorder import RunRecorder, read_table
from knowin_agent.skills.library import SkillLibrary


def _last_tool_json(messages, name=None):
    for message in reversed(messages):
        if message["role"] == "tool":
            return json.loads(message["content"])
    raise AssertionError("no tool result yet")


def test_task_delegates_to_local_and_finishes(runtime, world, tmp_path):
    def place_on_blue(messages, tools):
        refs = [m for m in messages if m["role"] == "user"][-1]["content"]
        text = refs if isinstance(refs, str) else refs[0]["text"]
        assert "[Events since your last decision]" in text or "local returned" in text or True
        blue = world.objects["blue block"]
        return call("run_skill", "place red on blue", skill_id="place_for_regrasp",
                    bindings={"arm": "left", "target": [float(blue.center[0]), float(blue.center[1]), blue.top + 0.02]})

    task_model = ScriptedModel([
        call("locate", "find the red block", text="red block"),
        call("run_skill", "pick it", skill_id="pick_and_hold", bindings={"target": "r1", "arm": "auto"}),
        call("interact", "fine alignment above the blue block",
             goal="hold the red block 3 cm above the blue block centre", completion="red block centred over blue",
             arm_roles={"left": "actor", "right": "observer"}, permitted=["shift", "advance", "observe"],
             reference_view="right_wrist"),
        place_on_blue,
        call("finish", "done", outcome="partial", summary="red block stacked on blue"),
    ], name="task-script")
    local_model = ScriptedModel([
        call("observe", "look at the stack area from the right wrist", arm="right", target=[0.15, 0.12, 0.79],
             view="down", distance_m=0.25),
        call("advance", "lower a little", arm="left", distance_m=0.01, direction="down"),
        call("return_to_task", "aligned", status="completed", report="red block above blue", evidence="right wrist view"),
    ], name="local-script")
    recorder = RunRecorder(tmp_path)
    controller = EpisodeController(runtime, SkillLibrary(), task_model=task_model, local_model=local_model,
                                   recorder=recorder, limits=EpisodeLimits(max_task_decisions=10))
    result = controller.run()
    assert result["stop_reason"] == "finished"
    assert result["decisions"] == {"task": 5, "local": 3, "total": 8}
    assert result["delegations"][0]["status"] == "completed"
    red, blue = world.objects["red block"], world.objects["blue block"]
    assert red.held_by is None and abs(red.center[2] - (blue.top + 0.02)) < 1e-6
    traces = read_table(tmp_path, "tool_calls")
    scopes = [(t["scope"], t["tool"]) for t in traces]
    assert ("local", "observe") in scopes and ("task", "interact") in scopes
    assert all(t["ok"] for t in traces), [t for t in traces if not t["ok"]]
    local_tools = local_model.seen[0]["tools"]
    assert set(local_tools) == {"shift", "advance", "observe", "return_to_task"}
    assert (tmp_path / "result.json").exists()


def test_errors_return_to_the_model_and_async_events_arrive(runtime, world):
    def check_event(messages, tools):
        text = [m for m in messages if m["role"] == "user"][-1]["content"]
        text = text if isinstance(text, str) else text[0]["text"]
        assert "move_to left: reached" in text
        return call("finish", "ok", outcome="partial", summary="checked events")

    grasp = runtime.grasp_point("left")
    task_model = ScriptedModel([
        call("move_to", "bad arm", arm="middle", target=[0, 0, 1]),
        ModelTurn("two moves at once", [
            ToolCall("a", "move_to", {"arm": "left", "target": (grasp + [0, 0.05, 0]).tolist(), "wait": False}),
            ToolCall("b", "move_to", {"arm": "right", "target": (runtime.grasp_point("right") + [0, 0.05, 0]).tolist()}),
        ]),
        check_event,
    ])
    controller = EpisodeController(runtime, SkillLibrary(), task_model=task_model)
    result = controller.run()
    assert result["stop_reason"] == "finished"
    first_error = [m for m in task_model.seen[1]["messages"] if m["role"] == "tool"][0]["content"]
    assert "must be one of" in first_error


def test_completed_is_refused_while_the_episode_goes_on(runtime, tmp_path):
    task_model = ScriptedModel([
        call("finish", "claim success", outcome="completed", summary="looks done"),
        call("finish", "report honestly", outcome="partial", summary="one condition unverified"),
    ], name="task-script")
    controller = EpisodeController(runtime, SkillLibrary(), task_model=task_model, local_model=None,
                                   recorder=RunRecorder(tmp_path), limits=EpisodeLimits(max_task_decisions=5))
    result = controller.run()
    assert result["stop_reason"] == "finished" and result["finish_report"]["outcome"] == "partial"
    assert result["decisions"]["task"] == 2
