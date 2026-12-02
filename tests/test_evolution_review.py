import json
import os
import re
from pathlib import Path

import pytest

from knowin_agent.evolution import EpisodeSpec, FakeRunner, Reviewer, ReviewError
from knowin_agent.evolution.fakes import FakeReviewAgent
from knowin_agent.evolution.types import Budget
from knowin_agent.workspace import skillpack, verify
from knowin_agent.workspace.files import read_json, set_writable


BANNED = re.compile("ev" + "o(?!lution)", re.I)


def practice_runs(tmp_path, seeds=(1, 2), runner=None, **kwargs):
    runner = runner or FakeRunner(lambda spec, n, ws: min(90.0, 10.0 * n + spec.seed))
    return [runner.run(EpisodeSpec("stack_blocks", s, "practice", shared_library="packaged", budget=Budget(6), **kwargs),
                       tmp_path / f"p{s}") for s in seeds]


def test_review_inputs_and_merge(tmp_path):
    runs = practice_runs(tmp_path)
    agent = FakeReviewAgent()
    frozen = Reviewer(agent).review("stack_blocks", runs, None, tmp_path / "review", round=0)
    ws = tmp_path / "review" / "workspace"
    run1 = ws / "practice" / "run1_seed1"
    summary = read_json(run1 / "summary.json")
    assert summary["executions"] == 6 and summary["best_score"] == 61.0 and summary["best_at_execution"] == 6
    assert summary["score_history"][0] == {"execution": 1, "score": 11.0}
    assert summary["tool_usage"] == {"exec": 6, "gripper": 6, "move_to": 6}
    assert summary["code_usage"] == {"shared/guards.py": 6} and summary["include_usage"] == {}
    assert summary["early_stops"][0] == {"execution": 4, "reason": "checkpoint_failed", "interruption": None}
    assert summary["started_from_previous_merge"] is False
    executions = sorted(p.name for p in (run1 / "executions").iterdir())
    assert executions == [f"{n:06d}.py" for n in range(1, 7)]
    assert "# include: [" in (run1 / "executions" / "000006.py").read_text()
    timeline = (run1 / "timeline.md").read_text()
    assert "Started from: no merged knowledge" in timeline and "| *6 |" in timeline
    assert (ws / "reference" / "task_source.md").is_file() and (ws / "reference" / "recipe.md").is_file()
    assert (run1 / "shared" / "geometry.py").is_file() and (run1 / "skill" / "SKILL.md").is_file()
    assert (run1 / "skill" / "skill.py").is_file()
    mined = json.loads((ws / "practice" / "mined_candidates.json").read_text())
    assert mined and mined[0]["signature"][:2] == ["move_to:arm0", "gripper:arm0:command=close"]
    assert "official evaluator scores" in (ws / "reference" / "scoring.md").read_text()
    assert "exec" in (ws / "reference" / "api.md").read_text()
    instruction = (ws / "instruction.md").read_text()
    assert "Review: merge practice knowledge for stack_blocks" in instruction
    assert "`exec`" in instruction and "scripts/env.py" not in instruction and not BANNED.search(instruction)
    assert "the merged knowledge you produced last round" not in instruction and "dev/seed" not in instruction
    assert not os.access(ws / "practice" / "run1_seed1" / "summary.json", os.W_OK)

    manifest = verify(frozen)
    assert manifest["source_run"] == "review:review"
    assert manifest["shared_library"]["version"] == "packaged"
    assert {"skill.py", "SKILL.md", "shared/geometry.py"} <= set(manifest["files"])
    assert len(manifest["review"]["merged_from"]) == 2
    assert (tmp_path / "review" / "REPORT.md").is_file()
    assert "from run1_seed1" in skillpack.appendix((frozen / "SKILL.md").read_text())
    assert read_json(tmp_path / "review" / "review.json")["status"] == "finished"


def test_review_with_previous_and_feedback(tmp_path):
    runs = practice_runs(tmp_path)
    first = Reviewer(FakeReviewAgent()).review("stack_blocks", runs, None, tmp_path / "r0")
    cont = FakeRunner().run(EpisodeSpec("stack_blocks", 5, "practice", knowledge_from=str(first), budget=Budget(3)),
                            tmp_path / "c5")
    dev = FakeRunner().run(EpisodeSpec("stack_blocks", 9, "test", knowledge_from=str(first), budget=Budget(3)),
                           tmp_path / "v9")
    assert dev.ok, dev.error
    agent = FakeReviewAgent()
    Reviewer(agent).review("stack_blocks", [cont], first, tmp_path / "r1", feedback=[dev], round=1)
    ws = tmp_path / "r1" / "workspace"
    assert (ws / "previous" / "skill" / "SKILL.md").is_file() and (ws / "previous" / "REPORT.md").is_file()
    assert not (ws / "previous" / "shared").exists()
    assert (ws / "dev" / "seed9" / "summary.json").is_file()
    assert (ws / "dev" / "seed9" / "scratch_notes" / "notes.md").is_file()
    assert list((ws / "dev" / "seed9" / "executions").glob("*.py"))
    assert "your previous merge" in (ws / "dev" / "seed9" / "timeline.md").read_text()
    assert read_json(ws / "practice" / "run1_seed5" / "summary.json")["started_from_previous_merge"] is True
    assert "your previous merge (`previous/`)" in (ws / "practice" / "run1_seed5" / "timeline.md").read_text()
    instruction = (ws / "instruction.md").read_text()
    assert "the merged knowledge you produced last round" in instruction and "`dev/seed*/`" in instruction


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.mark.parametrize("mutate, message", [
    (lambda ws: write(ws / "out/shared/geometry.py", "X = 1\n"), "out/shared"),
    (lambda ws: write(ws / "out/skill.py", "import os\n"), "cannot be loaded"),
    (lambda ws: write(ws / "out/skill.py", "move_to('left', [0, 0, 0])\n"), "cannot be loaded"),
    (lambda ws: (ws / "out/SKILL.md").unlink(), "SKILL.md"),
    (lambda ws: write(ws / "out/SKILL.md", "# no parts\n"), "lacks its parts"),
    (lambda ws: (ws / "out/REPORT.md").unlink(), "REPORT.md"),
    (lambda ws: write(ws / "out/SKILL.md", "x" * 2_000_001), "exceeds"),
])
def test_review_output_validation(tmp_path, mutate, message):
    runs = practice_runs(tmp_path, seeds=(1,))
    with pytest.raises(ReviewError, match=message):
        Reviewer(FakeReviewAgent(mutate)).review("stack_blocks", runs, None, tmp_path / "review")
    state = read_json(tmp_path / "review" / "review.json")
    assert state["status"] == "failed" and message.split()[0] in state["error"]
    assert not (tmp_path / "review" / "frozen").exists()


def test_review_detects_tampered_inputs(tmp_path):
    runs = practice_runs(tmp_path, seeds=(1,))

    def tamper(ws):
        target = ws / "practice" / "run1_seed1" / "summary.json"
        set_writable(target)
        target.write_text("{}")

    with pytest.raises(ReviewError, match="read-only inputs"):
        Reviewer(FakeReviewAgent(tamper)).review("stack_blocks", runs, None, tmp_path / "review")


def test_cli_stage_then_freeze_for_an_external_launcher(tmp_path, capsys):
    from knowin_agent.cli import main

    runs = practice_runs(tmp_path)
    ws = tmp_path / "rv" / "workspace"
    practice = [r.run_dir for r in runs]
    assert main(["review-stage", "--task", "stack_blocks", "--workspace", str(ws), "--practice", *practice]) == 0
    assert (ws / "practice" / "run1_seed1" / "summary.json").is_file() and (ws / "out").is_dir()
    FakeReviewAgent()("prompt", ws)
    frozen = tmp_path / "rv" / "frozen"
    assert main(["review-freeze", "--task", "stack_blocks", "--workspace", str(ws), "--practice", *practice,
                 "--frozen", str(frozen), "--round", "1"]) == 0
    manifest = verify(frozen)
    assert manifest["review"]["round"] == 1 and "skill.py" in manifest["files"]
    assert (tmp_path / "rv" / "REPORT.md").is_file()
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["frozen"] == str(frozen)


def test_review_inputs_carry_the_views_after_each_program(tmp_path):
    runs = practice_runs(tmp_path, seeds=(1,))
    run = runs[0].run_dir
    for n in (1, 6):
        folder = Path(run) / "observations" / f"{n:06d}"
        folder.mkdir(parents=True)
        for cam in ("head", "left_wrist"):
            (folder / f"current_cam_{cam}.png").write_bytes(b"png")
    Reviewer(FakeReviewAgent()).review("stack_blocks", runs, None, tmp_path / "review")
    views = tmp_path / "review" / "workspace" / "practice" / "run1_seed1" / "views"
    assert (views / "000006_head.png").read_bytes() == b"png" and (views / "000001_left_wrist.png").is_file()
    assert "timeline.md" in (tmp_path / "review" / "workspace" / "instruction.md").read_text()


def test_raw_mount_points_the_timeline_at_every_view_instead_of_copying(tmp_path):
    runs = practice_runs(tmp_path, seeds=(1,))
    run = Path(runs[0].run_dir)
    (run / "observations" / "000003").mkdir(parents=True)
    (run / "observations" / "000003" / "current_cam_head.png").write_bytes(b"png")
    Reviewer(FakeReviewAgent(), raw_mount=(str(tmp_path), "/runs")).review("stack_blocks", runs, None,
                                                                           tmp_path / "review")
    d = tmp_path / "review" / "workspace" / "practice" / "run1_seed1"
    assert not (d / "views").exists()
    assert f"`/runs/{run.name}/observations/<n:06d>/current_cam_" in (d / "timeline.md").read_text()


def test_unscored_run_still_shows_its_programs(tmp_path):
    from knowin_agent.evolution import traces

    run = practice_runs(tmp_path, seeds=(1,), runner=FakeRunner(lambda spec, n, ws: 0.0))[0].run_dir
    summary = traces.run_summary(Path(run))
    assert not summary["best_score"]
    written = traces.write_best_attempt(Path(run), summary, tmp_path / "attempt")
    assert written == summary["executions"] > 0 and (tmp_path / "attempt" / "000001.py").is_file()


def test_hosted_run_result_supplies_seed_and_score(tmp_path):
    from knowin_agent.evolution.review import RunInput

    run = tmp_path / "hosted"
    run.mkdir()
    (run / "config.json").write_text(json.dumps({"phase": "test"}))
    (run / "result.json").write_text(json.dumps({"stop_reason": "finished", "executions": 3,
                                                 "evaluation_host_only": {"score": 60.0, "seed": 11,
                                                                          "success": False}}))
    item = RunInput.of(run)
    assert (item.seed, item.result["score"], item.result["phase"]) == (11, 60.0, "test")
    assert item.run_dir == run


def test_review_rejects_changed_practice_knowledge(tmp_path):
    runs = practice_runs(tmp_path, seeds=(1,))
    set_writable(runs[0].frozen_dir)
    (tmp_path / "p1" / "frozen" / "SKILL.md").write_text("edited after freezing")
    with pytest.raises(Exception, match="frozen knowledge changed"):
        Reviewer(FakeReviewAgent()).review("stack_blocks", runs, None, tmp_path / "review")


def test_summary_reads_hosted_step_receipts_and_totals(tmp_path):
    from knowin_agent.evolution import traces

    run = tmp_path / "hosted"
    run.mkdir()
    rows = [{"tool": "exec", "arguments": {"code": "pick()"}, "result": {"ok": True,
             "native_steps": {"before": 0, "after": 42, "used": 42, "resets": 0}}},
            {"tool": "exec", "arguments": {"code": "place()"}, "result": {"ok": True,
             "native_steps": {"before": 42, "after": 60, "used": 18, "resets": 0}}}]
    (run / "tool_calls.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    result = {"score": 30.0, "evaluation_host_only": {"native_steps": 60, "native_step_limit": 1050}}
    summary = traces.run_summary(run, result)
    assert summary["native_steps_per_execution"] == [42, 18] and summary["native_steps"] == 60
    assert summary["native_step_limit"] == 1050
    assert summary["best_score"] == 30.0 and summary["score_feedback_during_run"] is False  # blind practice


def test_summary_counts_a_success_reached_without_exec_feedback(tmp_path):
    from knowin_agent.evolution import traces

    run = tmp_path / "delegated"
    run.mkdir()
    rows = [{"tool": "exec", "arguments": {"code": "pick()"}, "result": {"ok": True, "score_feedback": 0.0}}]
    (run / "tool_calls.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    result = {"score": 100.0, "success": True, "evaluation_host_only": {"score": 100.0, "success": True}}
    summary = traces.run_summary(run, result)
    assert summary["best_score"] == 100.0 and summary["final_score"] == 100.0 and summary["best_at_execution"] == 1


def test_seeded_from_reads_hosted_protocol_and_workspace(tmp_path):
    from knowin_agent.evolution.review import RunInput, seeded_from

    run = tmp_path / "relay"
    run.mkdir()
    (run / "result.json").write_text(json.dumps({"evaluation_host_only": {"score": 10.0, "seed": 4}}))
    assert seeded_from(RunInput.of(run)) is None
    (run / "workspace.json").write_text(json.dumps({"seed_knowledge": {"source": "/runs/m1/frozen"}}))
    assert seeded_from(RunInput.of(run)) == "/runs/m1/frozen"
    (run / "protocol.json").write_text(json.dumps({"knowledge_from": "/runs/m2/frozen"}))
    assert seeded_from(RunInput.of(run)) == "/runs/m2/frozen"


def hosted_run(path, rows, result=None, protocol=None):
    path.mkdir(parents=True)
    (path / "tool_calls.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (path / "result.json").write_text(json.dumps(result or {}))
    if protocol is not None:
        (path / "protocol.json").write_text(json.dumps(protocol))
    return path


def exec_row(code, used, score=None, resets=0, stop="completed", **extra):
    result = {"ok": True, "execution": 0, "stop_reason": stop, "score_feedback": score,
              "native_steps": {"before": 0, "after": used, "used": used, "resets": resets}}
    return {"scope": "task", "tool": "exec", "arguments": {"code": code, "include": []}, "result": result, **extra}


def test_summary_ignores_refused_resets_and_budget_refusals_and_normal_stops(tmp_path):
    from knowin_agent.evolution import traces

    rows = [exec_row("pick()", 10, 0.0), exec_row("reset()", 0, 0.0, resets=1),
            exec_row("pick()", 12, 25.0, stop="checkpoint_failed"),
            {"scope": "task", "tool": "exec", "arguments": {"code": "reset()"},
             "result": {"ok": False, "error": {"type": "ApiError", "message": "reset() refused"},
                        "native_steps": {"before": 12, "after": 12, "used": 0, "resets": 0}}},
            exec_row("place()", 8, 50.0),
            {"scope": "task", "tool": "exec", "arguments": {"code": "x()"},
             "result": {"error": "ApiError: the execution budget (4) is used up; call finish"}}]
    run = hosted_run(tmp_path / "pg", rows)
    summary = traces.run_summary(run)
    assert summary["executions"] == 5 and summary["resets_at"] == [2]
    assert [a["executions"] for a in summary["attempts"]] == [[1, 1], [2, 5]]
    assert summary["first_attempt_best_score"] == 0.0 and summary["attempts"][1]["best_score"] == 50.0
    assert summary["early_stops"] == [{"execution": 3, "reason": "checkpoint_failed", "interruption": None}]
    assert "stopped early" not in traces.render_submission(rows[0], 1)


def test_summary_marks_runs_that_did_not_play_out(tmp_path):
    from knowin_agent.evolution import traces

    killed = hosted_run(tmp_path / "t1", [exec_row("pick()", 5)], {"stop_reason": "task_agent_exited:143"})
    scored = hosted_run(tmp_path / "t2", [exec_row("pick()", 5)], {"stop_reason": "finished"},
                        {"operator_note": "agent stopped by operator; scored at the tiers reached"})
    whole = hosted_run(tmp_path / "t3", [exec_row("pick()", 5)], {"stop_reason": "finished"})
    assert traces.run_summary(killed)["status"]["complete"] is False
    assert "operator" in traces.run_summary(scored)["status"]["notes"][0]
    assert traces.run_summary(whole)["status"] == {"complete": True, "notes": []}


def test_test_runs_are_read_with_the_host_scores_after_the_fact(tmp_path):
    from knowin_agent.evolution import traces

    rows = [exec_row("pick()", 5, None, score_host_only=0.0), exec_row("place()", 5, None, score_host_only=25.0),
            exec_row("home()", 5, None, score_host_only=25.0)]
    summary = traces.run_summary(hosted_run(tmp_path / "t", rows, {"evaluation_host_only": {"score": 25.0}}))
    assert summary["score_feedback_during_run"] is False and summary["score_source"] == "host_after_run"
    assert summary["score_history"] == [{"execution": 1, "score": 0.0}, {"execution": 2, "score": 25.0}]


def test_delegations_are_placed_after_their_execution_with_local_calls(tmp_path):
    from knowin_agent.evolution import traces

    rows = [exec_row("pick()", 5, 0.0),
            {"scope": "task", "tool": "interact", "arguments": {"goal": "seat the handle"}, "tick_before": 5,
             "tick_after": 40, "result": {"status": "needs_replan", "delegation": "d1", "report": "peg missed"}},
            {"scope": "local", "delegation": "d1", "tool": "advance", "status": "stalled", "rationale": "push in"},
            exec_row("home()", 5, 15.0)]
    run = hosted_run(tmp_path / "pg", rows)
    summary = traces.run_summary(run)
    assert summary["delegations"] == [{"delegation": "d1", "after_execution": 1, "status": "needs_replan",
                                       "native_steps": 35, "score_after": None}]
    traces.write_timeline(run, summary, tmp_path / "out")
    text = (tmp_path / "out" / "timeline.md").read_text()
    assert "| Dd1 |" in text and "advance: stalled -- push in" in text


def test_started_from_previous_merge_compares_with_the_previous_merge(tmp_path):
    from knowin_agent.evolution.review import same_knowledge

    assert same_knowledge("/a/runs/m2/frozen", "/mnt/runs/m2/frozen")
    assert not same_knowledge("/a/runs/m1/frozen", "/a/runs/m2/frozen")
    assert not same_knowledge(None, "/a/runs/m2/frozen")


def test_review_rejects_a_report_without_the_changes_table(tmp_path):
    runs = practice_runs(tmp_path, seeds=(1,))
    with pytest.raises(ReviewError, match="Changes"):
        Reviewer(FakeReviewAgent(lambda ws: (ws / "out" / "REPORT.md").write_text("# Report\nok\n"))).review(
            "stack_blocks", runs, None, tmp_path / "review")


def test_oracle_review_gets_the_ground_truth_record(tmp_path):
    from knowin_agent.evolution import traces

    truth = lambda a, b: {"conditions": {"predicates": [{"pred": "is_A_in_B(mouse,mat)", "ok": a},  # noqa: E731
                                                        {"pred": "is_axis_up(keyboard)", "ok": b}]}}
    rows = [exec_row("m()", 5, 25.0, ground_truth_host_only=truth(True, False)),
            exec_row("k()", 5, 25.0, ground_truth_host_only=truth(True, False)),
            exec_row("k2()", 5, 50.0, ground_truth_host_only=truth(True, True))]
    report = traces.ground_truth_report(hosted_run(tmp_path / "pg", rows))
    assert "after execution 1 (exec): is_A_in_B(mouse,mat): yes; is_axis_up(keyboard): no" in report
    assert "after execution 3 (exec): is_axis_up(keyboard) -> yes" in report and "execution 2" not in report


def test_review_output_drops_files_it_can_never_keep(tmp_path):
    from knowin_agent.evolution.review import Reviewer

    out = tmp_path / "out"
    report = "r\n## Changes\n| row | change | evidence |\n|---|---|---|\n| 1 | kept | run1 e3 |\n"
    skill_md = skillpack.compose({"name": "t"}, "T", {"Plan": "| 1 | tool | lifted | retry |"})
    for rel, body in (("SKILL.md", skill_md), ("REPORT.md", report), ("view.jpg", "img"),
                      ("review/run1_head.png", "img"), ("skill.py", "def tool():\n    return 1\n"),
                      ("lessons/PLAN.md", "# PLAN")):
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        (out / rel).write_text(body)
    warnings = Reviewer(FakeReviewAgent()).validate_out(out)
    assert not (out / "view.jpg").exists() and not (out / "review").exists() and not (out / "lessons").exists()
    assert (out / "SKILL.md").is_file() and (out / "skill.py").is_file()
    assert any("view.jpg: removed" in w for w in warnings) and any("review/run1_head.png" in w for w in warnings)
