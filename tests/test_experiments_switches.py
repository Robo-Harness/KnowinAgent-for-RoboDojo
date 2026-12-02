import json
import re

import pytest

from knowin_agent.experiments import switches as sw
from knowin_agent.experiments.switches import (EXPERIMENTS, REGISTRY, SwitchError, apply, compliance_report, defaults, diff,
                                       list_profiles, load_profile, resolve, to_env, validate)

REQUIRED = [
    "perception.locate", "perception.observe", "perception.depth", "perception.calibration", "motion.path",
    "motion.transit_step_m", "motion.bimanual_async", "budget.mode", "knowledge.scoring", "knowledge.recipe",
    "knowledge.task_source", "knowledge.object_models", "agent.action_mode", "agent.delegation", "agent.model",
    "agent.effort", "evolution.practice_scenes", "evolution.review_merge", "evolution.validation",
    "evolution.shared_library", "evolution.seed_knowledge", "evolution.practice_budget", "evolution.stall_rule",
    "evolution.trajectory_mining",
]
PROFILES = ["full", "clean-submission", "single-scene-baseline", "ablate-no-shared-library", "ablate-no-review",
            "ablate-no-delegation", "ablate-tools-only", "ablate-code-only", "ablate-no-async", "ablate-budget-off",
            "ablate-no-observe"]


def test_registry_covers_required_switches():
    assert set(REQUIRED) <= set(REGISTRY)
    for switch in REGISTRY.values():
        assert switch.experiments and all(e in EXPERIMENTS for e in switch.experiments)
        assert switch.compliance in sw.COMPLIANCE_LEVELS


def test_knowledge_defaults_match_brief_defaults():
    from knowin_agent.knowledge import DEFAULTS

    assert {k: v for k, v in defaults().items() if k.startswith("knowledge.")} == DEFAULTS


def test_validate_normalizes_and_collects_errors():
    assert validate({"agent.delegation": "off", "motion.transit_step_m": 1 / 25}) == {
        "agent.delegation": False, "motion.transit_step_m": 0.04}
    assert validate({"knowledge": {"recipe": "on"}}) == {"knowledge.recipe": True}
    with pytest.raises(SwitchError) as info:
        validate({"budget.mode": "strict", "evolution.practice_scenes": 0, "nope": 1})
    message = str(info.value)
    assert "budget.mode" in message and "practice_scenes" in message and "nope" in message


@pytest.mark.parametrize("name,value", [
    ("motion.transit_step_m", 0.5), ("evolution.practice_scenes", 2.5), ("evolution.practice_scenes", True),
    ("evolution.shared_library", "v"), ("evolution.shared_library", "beta"), ("agent.model", ""),
    ("evolution.seed_knowledge", 3), ("perception.observe", 1),
])
def test_validate_rejects(name, value):
    with pytest.raises(SwitchError):
        validate({name: value})


def test_resolve_expands_every_switch_in_registry_order():
    values = resolve("ablate-no-async", {"agent.effort": "xhigh"})
    assert list(values) == list(REGISTRY)
    assert values["motion.bimanual_async"] is False and values["agent.effort"] == "xhigh"
    assert resolve() == defaults()
    assert resolve({"budget.mode": "off"})["budget.mode"] == "off"
    assert resolve({"name": "x", "switches": {"budget.mode": "panel"}})["budget.mode"] == "panel"


def test_resolve_unknown_profile():
    with pytest.raises(SwitchError, match="unknown profile"):
        resolve("no-such-profile")


def test_apply_writes_config_paths_and_couplings():
    config = {"backend": {"kind": "robodojo", "task": "stack_blocks", "depth": "none", "calibration": True},
              "perception": {"depth": "service"}, "agent": {"model": "old", "binary": "/codex"}}
    out = apply(config, resolve("clean-submission", {"perception.depth": "native", "agent.model": "gpt-6-sol"}))
    assert out["perception"]["depth"] == "native" and out["backend"]["depth"] == "native"
    assert out["perception"]["calibration"] == "constant" and out["backend"]["calibration"] == "constant"
    assert out["agent"] == {"model": "gpt-6-sol", "binary": "/codex", "action_mode": "hybrid", "delegation": True,
                            "effort": "high"}
    assert out["knowledge"]["task_source"] is False and out["budget"]["mode"] == "enforce"
    assert out["evolution"]["practice_scenes"] == 3 and out["motion"]["transit_step_m"] == 0.04
    assert config["backend"]["calibration"] is True, "apply must not mutate its input"
    service = apply({}, {"perception.depth": "service"})
    assert service == {"perception": {"depth": "service"}, "backend": {"depth": "none"}}


def test_apply_refuses_non_mapping_parent():
    with pytest.raises(SwitchError):
        apply({"agent": "codex"}, {"agent.model": "m"})


def test_diff():
    assert diff(resolve("full"), resolve("ablate-no-review")) == {"evolution.review_merge": (True, False)}
    assert diff({}, {"budget.mode": "off"}) == {"budget.mode": ("enforce", "off")}
    assert diff(resolve(), defaults()) == {}


def test_compliance_report():
    assert compliance_report(resolve("full"))["level"] == "privileged"
    report = compliance_report(resolve("clean-submission"))
    assert report["level"] == "review" and set(report["flagged"]) == {"perception.depth"}
    assert compliance_report(resolve("clean-submission", {"perception.depth": "none"}))["level"] == "clean"
    assert compliance_report({"knowledge.object_models": True})["flagged"]["knowledge.object_models"]["level"] == \
        "privileged"


def test_to_env():
    env = to_env({"agent.delegation": False, "evolution.seed_knowledge": None, "motion.transit_step_m": 0.04})
    assert env == {"KNOWIN_AGENT_AGENT_DELEGATION": "0", "KNOWIN_AGENT_EVOLUTION_SEED_KNOWLEDGE": "",
                   "KNOWIN_AGENT_MOTION_TRANSIT_STEP_M": "0.04"}


def test_profiles_present_load_and_validate():
    assert set(PROFILES) <= set(list_profiles())
    for name in list_profiles():
        profile = load_profile(name)
        assert profile.name == name and profile.description and profile.experiments
        assert all(e in EXPERIMENTS for e in profile.experiments)
        raw = json.loads((sw.PROFILES_DIR / f"{name}.json").read_text())
        assert set(raw) == {"name", "description", "experiments", "switches"}
        resolve(name)


def test_profile_contents():
    clean = resolve("clean-submission")
    assert (clean["knowledge.object_models"], clean["knowledge.task_source"], clean["knowledge.scoring"],
            clean["perception.calibration"], clean["perception.depth"]) == (False, False, "docs", "constant", "service")
    base = resolve("single-scene-baseline")
    assert base["evolution.practice_scenes"] == 1 and base["evolution.review_merge"] is False
    assert base["evolution.shared_library"] == "off" and base["evolution.validation"] is False
    assert base["evolution.practice_budget"] == resolve("full")["evolution.practice_budget"]
    assert load_profile("full").switches == {}
    for name, (switch, value) in {"ablate-no-shared-library": ("evolution.shared_library", "off"),
                                  "ablate-no-review": ("evolution.review_merge", False),
                                  "ablate-no-delegation": ("agent.delegation", False),
                                  "ablate-tools-only": ("agent.action_mode", "tools"),
                                  "ablate-code-only": ("agent.action_mode", "code"),
                                  "ablate-no-async": ("motion.bimanual_async", False),
                                  "ablate-budget-off": ("budget.mode", "off"),
                                  "ablate-no-observe": ("perception.observe", False)}.items():
        assert diff(resolve("full"), resolve(name)) == {switch: (REGISTRY[switch].default, value)}, name


def test_profile_file_validation(tmp_path):
    (tmp_path / "bad.json").write_text(json.dumps({"name": "bad", "description": "", "experiments": ["E99"],
                                                   "switches": {}}))
    (tmp_path / "typo.json").write_text(json.dumps({"name": "typo", "description": "", "experiments": [],
                                                    "switches": {"budget.mode": "strict"}}))
    (tmp_path / "renamed.json").write_text(json.dumps({"name": "other", "description": "", "experiments": [],
                                                       "switches": {}}))
    for name in ("bad", "typo", "renamed"):
        with pytest.raises(SwitchError):
            load_profile(name, tmp_path)


def test_no_legacy_names_in_registry_and_profiles():
    old = "e" + "vo"  # assembled so repo-wide greps for the legacy name stay clean
    legacy = re.compile(rf"embodied{old}|\b{old}\b|{old}[-_.]", re.IGNORECASE)
    for name in list(REGISTRY) + list_profiles():
        assert not legacy.search(name), name
    for path in sw.PROFILES_DIR.glob("*.json"):
        assert not legacy.search(path.read_text()), path.name
