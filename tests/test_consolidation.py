from knowin_agent.core.recorder import RunRecorder
from knowin_agent.skills.consolidation import extract_code, mine, validate, write_candidates


def _trace(root, scope="local", delegation="d1"):
    rec = RunRecorder(root)
    decision = 0
    for cycle in range(3):
        for tool, args in (("gripper", {"arm": "right", "command": "close"}),
                           ("rotate", {"arm": "right", "degrees": 30 + cycle, "axis": "x", "frame": "tool"}),
                           ("gripper", {"arm": "right", "command": "open"}),
                           ("rotate", {"arm": "right", "degrees": -30 - cycle, "axis": "x", "frame": "tool"}),
                           ("locate", {"text": "nut", "camera": "right_wrist"})):
            decision += 1
            rec.record("tool_calls", scope=scope, delegation=delegation, decision=decision, tool=tool,
                       arguments=args, rationale=f"cycle {cycle}", ok=True, status="reached")
    return root


def test_mining_finds_the_recurring_local_cycle(tmp_path):
    run = _trace(tmp_path / "run1")
    candidates = mine([run])
    assert candidates, "the close/turn/open/reset cycle repeats three times"
    best = candidates[0]
    assert best.scope == "local"
    assert best.signature[:4] == ["gripper:arm0:command=close", "rotate:arm0:frame=tool:axis=x",
                                  "gripper:arm0:command=open", "rotate:arm0:frame=tool:axis=x"]
    assert "step2.degrees" in best.varying_inputs
    path = write_candidates(candidates, tmp_path / "out")
    assert path.exists() and (tmp_path / "out" / "c1.prompt.md").exists()


def test_generated_module_is_validated_on_the_mock_world(tmp_path):
    reply = '''```python
from knowin_agent.runtime.motion import set_gripper
from knowin_agent.skills.base import SkillSpec, arm_binding
from knowin_agent.skills.builtin import arm_is_free


def body(ctx, rt, arm, closes=1):
    for _ in range(closes):
        yield from set_gripper(ctx, arm, 0.0, settle_ticks=2)
        yield from set_gripper(ctx, arm, 1.0, settle_ticks=2)
    return {"status": "cycled"}


SKILL = SkillSpec("grip_pulse", "Close and open the gripper.", {"arm": {"type": "string"}, "closes": {"type": "integer"}},
                  ["arm"], body, arm_binding, [arm_is_free], source={"origin": "consolidated", "candidate": "c1"})
```'''
    skills = tmp_path / "skills"
    skills.mkdir()
    (skills / "grip_pulse.py").write_text(extract_code(reply))
    report = validate(skills, smoke={"grip_pulse": {"arm": "left", "closes": 2}})
    assert report["loaded"] == ["grip_pulse"]
    assert report["smoke"]["grip_pulse"] == {"ok": True, "status": "cycled"}
