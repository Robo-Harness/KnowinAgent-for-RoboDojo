import pytest

from knowin_agent.evolution import FakeRunner, Pipeline, PipelineError, PipelineSpec, Reviewer, equal_budget_specs, plan_steps
from knowin_agent.evolution.fakes import FakeReviewAgent
from knowin_agent.evolution.types import Budget, spec_from_switches
from knowin_agent.workspace import knowledge, skillpack, verify
from knowin_agent.workspace.files import read_json


def practice_score(spec, n, ws):
    """Practice never reaches 100 (every run spends its whole budget); merged knowledge solves tests."""
    if spec.phase == "test":
        skill_md = ws.skill / "SKILL.md"
        plan = skillpack.parts(skill_md.read_text()).get("Plan", "") if skill_md.is_file() else ""
        return 100.0 if "merged" in plan else 40.0
    return min(90.0, 20.0 + 5.0 * n + (20.0 if spec.knowledge_from else 0.0))


def spec(**kwargs):
    base = dict(task="stack_blocks", practice_seeds=[1, 2], continuation_seeds=[[3]], test_seeds=[10, 11],
                practice_budget=Budget(6, 600), test_budget=Budget(4, 600), shared_library="packaged")
    return PipelineSpec(**{**base, **kwargs})


def test_full_pipeline(tmp_path):
    runner, agent = FakeRunner(practice_score), FakeReviewAgent()
    pipeline = Pipeline(spec(), runner=runner, reviewer=Reviewer(agent), root=tmp_path / "pipe")
    state = pipeline.run()
    assert state["status"] == "done"
    assert [s["id"] for s in state["plan"]] == ["practice-r0", "review-r0", "practice-r1", "review-r1", "test"]
    steps = state["steps"]
    assert all(steps[s]["status"] == "done" for s in steps)

    r0 = steps["review-r0"]["frozen_dir"]
    r1 = steps["review-r1"]["frozen_dir"]
    assert sorted(c.seed for c in runner.calls[:2]) == [1, 2] and [c.seed for c in runner.calls[2:3]] == [3]
    assert sorted(c.seed for c in runner.calls[3:]) == [10, 11]
    by_seed = {c.seed: c for c in runner.calls}
    assert by_seed[1].knowledge_from is None and by_seed[1].shared_library == "packaged"
    assert by_seed[3].knowledge_from == r0 and by_seed[3].shared_library is None
    assert by_seed[10].knowledge_from == r1 and by_seed[10].phase == "test"
    assert steps["review-r1"]["previous"] == r0
    assert len(steps["review-r1"]["sources"]) == 3
    assert steps["review-r1"]["sources"][0].endswith("practice-r1-seed3")
    assert len(agent.calls) == 2

    assert steps["test"]["source"] == r1 and steps["test"]["scores"] == [100.0, 100.0]
    assert state["final"]["test_mean"] == 100.0
    manifest = verify(r1)
    assert manifest["shared_library"]["version"] == "packaged"
    assert steps["test"]["digest"] == manifest["digest"]

    acc = state["accounting"]
    assert acc["practice_runs"] == 3 and acc["practice_executions"] == 18 == acc["practice_executions_planned"]
    assert acc["test_runs"] == 2 and acc["test_executions"] == 2 and acc["review_sessions"] == 2
    assert read_json(tmp_path / "pipe" / "steps" / "review-r0.json")["frozen_dir"] == r0
    receipt = read_json(tmp_path / "pipe" / "runs" / "practice-r1-seed3" / "workspace.json")
    assert receipt["seed_knowledge"]["source"] == r0
    assert receipt["shared_library"]["from_frozen"] and receipt["shared_library"]["version"] == "packaged"

    again = Pipeline(spec(), runner=runner, reviewer=Reviewer(agent), root=tmp_path / "pipe").run()
    assert again["status"] == "done" and len(runner.calls) == 5 and len(agent.calls) == 2


def test_equal_budget_tiers(tmp_path):
    tiers = equal_budget_specs(24, {
        "single_practice": {"practice_seeds": [1], "review_rounds": 0},
        "review_merge": {"practice_seeds": [1, 2], "continuation_seeds": [[3]]},
    }, task="stack_blocks", test_seeds=[10], test_budget=Budget(3))
    assert tiers["single_practice"].practice_budget.executions == 24
    assert tiers["review_merge"].practice_budget.executions == 8
    results = {}
    for name, tier in tiers.items():
        reviewer = Reviewer(FakeReviewAgent()) if tier.review_rounds else None
        results[name] = Pipeline(tier, runner=FakeRunner(practice_score), reviewer=reviewer,
                                 root=tmp_path / name).run()
    for state in results.values():
        assert state["accounting"]["practice_executions"] == 24
        assert state["accounting"]["practice_execution_cap"] == 24
    single = results["single_practice"]
    assert single["final"]["knowledge"].endswith("practice-r0-seed1/frozen")
    assert single["final"]["test_mean"] == 40.0 and results["review_merge"]["final"]["test_mean"] == 100.0


def test_practice_cap_trims_and_skips_rounds(tmp_path):
    s = spec(total_practice_executions=13, continuation_seeds=[[3], [4]], review_rounds=1, test_seeds=[10])
    state = Pipeline(s, runner=FakeRunner(practice_score), reviewer=Reviewer(FakeReviewAgent()),
                     root=tmp_path / "p").run()
    steps = state["steps"]
    assert steps["practice-r0"]["budget_per_run"] == 6
    assert steps["practice-r1"]["budget_per_run"] == 1
    assert steps["practice-r2"]["status"] == "skipped"
    assert state["accounting"]["practice_executions"] == 13
    assert steps["test"]["source"].endswith("practice-r1-seed3/frozen")


def test_resume_after_failed_continuation(tmp_path):
    agent = FakeReviewAgent()
    broken = FakeRunner(practice_score, fail_seeds=(3,))
    with pytest.raises(PipelineError, match="no practice run of round 1"):
        Pipeline(spec(), runner=broken, reviewer=Reviewer(agent), root=tmp_path / "pipe").run()
    state = read_json(tmp_path / "pipe" / "pipeline.json")
    assert state["status"] == "failed" and state["steps"]["practice-r1"]["status"] == "failed"
    assert state["steps"]["review-r0"]["status"] == "done"

    fixed = FakeRunner(practice_score)
    resumed = Pipeline.resume(tmp_path / "pipe", runner=fixed, reviewer=Reviewer(agent)).run()
    assert resumed["status"] == "done"
    assert sorted(c.seed for c in fixed.calls) == [3, 10, 11]
    assert len(agent.calls) == 2
    assert (tmp_path / "pipe" / "runs" / "practice-r1-seed3.voided-1" / "episode_result.json").is_file()
    with pytest.raises(ValueError, match="different pipeline spec"):
        Pipeline(spec(test_seeds=[12]), runner=fixed, reviewer=Reviewer(agent), root=tmp_path / "pipe").run()


def test_validation_feeds_next_review_and_selects_merge(tmp_path):
    agent = FakeReviewAgent()
    s = spec(validation_seeds=[[20], [21]])
    assert [x["id"] for x in plan_steps(s)] == ["practice-r0", "review-r0", "validation-r0", "practice-r1",
                                                "review-r1", "validation-r1", "test"]
    state = Pipeline(s, runner=FakeRunner(practice_score), reviewer=Reviewer(agent), root=tmp_path / "p").run()
    steps = state["steps"]
    assert steps["validation-r0"]["source"] == steps["review-r0"]["frozen_dir"]
    assert steps["review-r1"]["feedback"][0].endswith("validation-r0-seed20")
    assert (tmp_path / "p" / "reviews" / "r1" / "workspace" / "dev" / "seed20" / "summary.json").is_file()
    assert steps["test"]["source"] == steps["review-r1"]["frozen_dir"]
    assert state["accounting"]["validation_runs"] == 2


def test_perfect_validation_skips_the_remaining_rounds(tmp_path):
    runner = FakeRunner(practice_score)
    state = Pipeline(spec(validation_seeds=[[20], [21]], stop_when_perfect=True), runner=runner,
                     reviewer=Reviewer(FakeReviewAgent()), root=tmp_path / "p").run()
    steps = state["steps"]
    assert steps["validation-r0"]["scores"] == [100.0]
    assert [steps[s]["status"] for s in ("practice-r1", "review-r1", "validation-r1")] == ["skipped"] * 3
    assert steps["test"]["source"] == steps["review-r0"]["frozen_dir"]
    assert sorted(c.seed for c in runner.calls) == [1, 2, 10, 11, 20]
    assert state["accounting"]["practice_runs"] == 2
    resumed = Pipeline(spec(validation_seeds=[[20], [21]], stop_when_perfect=True), runner=runner,
                       reviewer=Reviewer(FakeReviewAgent()), root=tmp_path / "p").run()
    assert resumed["final"]["test_mean"] == 100.0 and len(runner.calls) == 5


def test_spec_from_switches():
    switches = {"evolution.practice_scenes": 2, "evolution.review_merge": True, "evolution.validation": True,
                "evolution.shared_library": "latest", "evolution.practice_budget": 80, "agent.model": "m"}
    s = spec_from_switches("stack_blocks", switches, explore_seeds=[1, 2, 3, 4, 5], validate_seeds=[20, 21, 22],
                           test_seeds=[30])
    assert s.practice_seeds == [1, 2] and s.continuation_seeds == [[3, 4]] and s.review_rounds == 2
    assert s.validation_seeds == [[20], [21]] and s.model == "m"
    assert s.shared_library == knowledge.latest_published()
    assert s.practice_budget.executions == 20 and s.total_practice_executions == 80
    assert s.stop_when_perfect
    off = spec_from_switches("stack_blocks", {**switches, "evolution.review_merge": False,
                                              "evolution.shared_library": "off", "evolution.practice_scenes": 1},
                             explore_seeds=[1, 2], validate_seeds=[20], continuation_rounds=0)
    assert off.review_rounds == 0 and off.validation_seeds == [] and off.shared_library is None
    assert off.practice_budget.executions == 80
    with pytest.raises(ValueError, match="explore seeds"):
        spec_from_switches("stack_blocks", switches, explore_seeds=[1, 2])


def test_spec_validation():
    with pytest.raises(ValueError, match="test seeds"):
        spec(test_seeds=[1])
    with pytest.raises(ValueError, match="validation seeds"):
        spec(validation_seeds=[[3], [20]])
    with pytest.raises(ValueError, match="one non-empty list"):
        spec(validation_seeds=[[20]])
    with pytest.raises(ValueError, match="review_rounds"):
        spec(review_rounds=3)
    with pytest.raises(ValueError, match="Reviewer"):
        Pipeline(spec(), runner=FakeRunner(), reviewer=None, root="unused")
