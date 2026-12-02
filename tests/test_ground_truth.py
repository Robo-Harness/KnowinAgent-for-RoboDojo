from types import SimpleNamespace

from knowin_agent.backends.robodojo.scoring import condition_report, object_poses, predicates_in
from knowin_agent.bridge.host import decision_cap
from knowin_agent.agents.controller import EpisodeLimits


class FakeParser:
    def __init__(self):
        self.pre_state = [{"mouse": {"pose": [0, 0, 0]}}]
        self.joint_ratio_transition_state = [{}]
        self.robot_origin_endpose = [{}]
        self.truth = {"is_A_in_B": 1.0, "is_axis_aligned": 0.0, "is_not_moved": 1.0, "back": 0.0}
        self.calls = []

    def call(self, name, args):
        self.calls.append((name, dict(args)))
        if args.get("update"):
            self.pre_state[0]["mouse"]["pose"] = [9, 9, 9]
        self.pre_state[0]["scratch"] = "written while reading"
        return self.truth[name]


class FakeManager:
    def __init__(self):
        self.func_parser = FakeParser()
        mouse = [("is_not_moved", {"label": "mouse", "update": True}),
                 ("is_A_in_B", {"label_A": "mouse", "label_B": "mousemat"}),
                 ("is_axis_aligned", {"label_A": "mouse", "axis_A": [0, 1, 0]})]
        self.score_meta = [{"mode": "transition", "gradient": [25, 50]}]
        self.score_list = [[[("is_A_in_B", {"label_A": "mouse", "label_B": "mousemat"}), [mouse]],
                            [("is_joint_position_ratio_change_from_above_to_below", {"label": "lid"})]]]
        self.score_completed_count = [1]
        self.check_list = [[*mouse, ("back", {})]]

    def call_func_parser(self, check, env_idx):
        name, args = check
        args["env_idx"] = env_idx
        return self.func_parser.call(name, args)


def test_condition_report_reads_every_predicate_without_touching_evaluator_state():
    manager = FakeManager()
    report = condition_report(SimpleNamespace(reward_manager=manager))
    preds = {p["pred"]: p for p in report["predicates"]}
    assert preds["is_A_in_B(label_A=mouse, label_B=mousemat)"]["ok"] is True
    assert preds["is_axis_aligned(label_A=mouse, axis_A=[0, 1, 0])"]["ok"] is False
    assert preds["is_joint_position_ratio_change_from_above_to_below(label=lid)"]["skipped"] == "stateful predicate"
    assert [s["passed"] for s in report["stages"]] == [True, False] and report["stages"][0]["score"] == 25
    assert len(report["success_check"]) == 4
    # update=True predicates are read with update=False, and whatever the parser wrote is restored.
    assert all(not args.get("update") for _, args in manager.func_parser.calls)
    assert manager.func_parser.pre_state == [{"mouse": {"pose": [0, 0, 0]}}]


def test_predicates_in_walks_nested_checks_and_paired_entries():
    a, b = ("is_lift", {"label": "x"}), ("is_A_in_B", {"label_A": "x", "label_B": "y"})
    assert predicates_in([a, [[b], [a]]]) == [a, b, a]
    assert predicates_in(([a, b], 40)) == [a, b]


def test_reports_are_none_without_a_reward_manager():
    native = SimpleNamespace()
    assert condition_report(native) is None and object_poses(native) is None


def test_decision_cap_covers_the_execution_budget():
    assert decision_cap(EpisodeLimits(max_task_decisions=150), SimpleNamespace(max_executions=80)) == 200
    assert decision_cap(EpisodeLimits(max_task_decisions=150), None) == 150
    assert decision_cap(EpisodeLimits(max_task_decisions=300), SimpleNamespace(max_executions=80)) == 300
