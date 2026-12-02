import pytest

from knowin_agent.evolution.gates import (ScorePoint, StallGate, StallRefused, pg80_decision, pg80_from_history,
                                  stall_notice, stall_threshold)


def test_stall_after_fifteen_executions_without_gain():
    history = [10.0] + [10.0] * 14
    assert stall_notice(history) is None
    history.append(10.0)
    notice = stall_notice(history)
    assert notice["since_execution"] == 16 and notice["last_score_gain_execution"] == 1
    assert notice["executions_without_gain"] == 15


def test_gains_full_score_and_budget_suppress_stall():
    assert stall_notice([float(i) for i in range(1, 30)]) is None
    assert stall_notice([100.0] * 30) is None
    assert stall_notice([10.0] * 16, budget=16) is None
    assert stall_notice([10.0] * 16, threshold=0) is None
    assert stall_notice([None] * 20) is None


def test_reset_restarts_attempt_and_clear_restarts_count():
    points = [ScorePoint(i, 30.0) for i in range(1, 17)]
    assert stall_notice(points) is not None
    cleared = points + [ScorePoint(17, 0.0, reset=True, cleared_stall=True)]
    assert stall_notice(cleared) is None
    # after a reset the attempt starts from 0, so reaching 30 again counts as a gain
    again = cleared + [ScorePoint(18, 30.0)] + [ScorePoint(i, 30.0) for i in range(19, 33)]
    assert stall_notice(again) is None
    assert stall_notice(again + [ScorePoint(33, 30.0)])["last_score_gain_execution"] == 18


def test_stall_gate_requires_lesson_change_then_reset(tmp_path):
    skill = tmp_path / "skill"
    skill.mkdir()
    (skill / "SKILL.md").write_text("## 1. Plan\n\nplan\n")
    gate = StallGate(skill, threshold=3)
    for n in range(1, 5):
        gate.admit("move_to('left', [0, 0, 0.2])")
        gate.record(n, 20.0)
    assert gate.notice is not None
    with pytest.raises(StallRefused, match="Update skill/SKILL.md"):
        gate.admit("reset()")
    (skill / "skill.py").write_text("def lower():\n    return 1\n")
    with pytest.raises(StallRefused, match="Update skill/SKILL.md"):
        gate.admit("reset()")  # new code alone is not a written lesson
    (skill / "SKILL.md").write_text("## 1. Plan\n\nplan\n\n## 3. Recovery\n\ngrasp slips: approach lower\n")
    with pytest.raises(StallRefused, match="reset"):
        gate.admit("move_to('left', [0, 0, 0.2])")
    gate.admit("reset()\nmove_to('left', [0, 0, 0.1])")
    assert gate.record(5, 0.0, reset=True) is None
    gate.admit("pick('left', 'cube')")
    assert gate.record(6, 25.0) is None


def test_stall_threshold_env():
    assert stall_threshold("practice", {}) == 15
    assert stall_threshold("practice", {"KNOWIN_AGENT_STALL_EXECUTIONS": "4"}) == 4
    assert stall_threshold("test", {"KNOWIN_AGENT_STALL_EXECUTIONS": "4"}) == 0
    with pytest.raises(ValueError):
        stall_threshold("practice", {"KNOWIN_AGENT_STALL_EXECUTIONS": "-1"})


def test_pg80_rule():
    assert pg80_decision(10, None)["state"] == "hold_missing_score"
    low = pg80_decision(20, 5.0)
    assert low["state"] == "needs_harness_fix" and low["finish_allowed"] and low["target"] == 80
    mid = pg80_decision(40, 60.0)
    assert mid["state"] == "continue_to_80" and not mid["finish_allowed"] and mid["accept_allowed"]
    assert pg80_decision(80, 100.0, None)["state"] == "hold_missing_checkpoint_score"
    done = pg80_decision(80, 100.0, 100.0)
    assert done["state"] == "complete" and done["test_eligible"] and done["target"] == 80
    partial = pg80_decision(80, 70.0, 70.0)
    assert partial["state"] == "continue_to_150" and partial["target"] == 150 and not partial["finish_allowed"]
    assert pg80_decision(120, 100.0, 70.0)["state"] == "complete"
    assert pg80_decision(150, 70.0, 70.0)["state"] == "complete"
    with pytest.raises(ValueError):
        pg80_decision(151, 50.0)
    history = [{"execution": n, "score": 50.0 if n < 80 else 90.0} for n in range(1, 91)]
    assert pg80_from_history(history)["state"] == "continue_to_150"


def test_advise_mode_never_refuses_and_advises_once_per_threshold(tmp_path):
    skill = tmp_path / "skill"
    skill.mkdir()
    gate = StallGate(skill, threshold=3, mode="advise")
    notices = []
    for n, score in enumerate([10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 30.0, 30.0, 30.0, 30.0], 1):
        gate.admit("move_to('left', [0, 0, 1])")  # never refused, no reset demanded
        notice = gate.record(n, score)
        if notice:
            notices.append((n, notice["executions_without_gain"], "attempt is stuck" in notice["advice"]))
            assert "a recovery has already failed, reset()" in notice["advice"] or "then reset()" in notice["advice"]
    assert notices == [(4, 3, False), (7, 6, True), (11, 3, False)]


def test_unknown_stall_mode_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        StallGate(tmp_path, threshold=3, mode="strict")
