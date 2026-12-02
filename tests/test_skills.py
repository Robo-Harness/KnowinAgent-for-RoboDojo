import numpy as np
import pytest

from knowin_agent.backends.mock import TABLE_Z
from knowin_agent.runtime.contract import ContractViolation, InteractionContract
from knowin_agent.skills.library import SkillError, SkillLibrary


@pytest.fixture
def library():
    return SkillLibrary()


def test_nine_public_skills(library):
    assert set(library.ids()) == {"pick_and_hold", "stage_near", "lift_upright", "transport_held",
                                  "place_for_regrasp", "seat_probe", "press_to_contact", "knob_cycle", "tool_stroke"}


def test_pick_transport_place(runtime, world, library):
    ref = runtime.locate("red block").data["objects"][0]["ref"]
    receipt = library.run(runtime, "pick_and_hold", {"target": ref, "arm": "auto"})
    assert receipt["status"] == "lifted", receipt
    arm = "left"
    assert world.objects["red block"].held_by == arm
    blue = runtime.locate("blue block").data["objects"][0]
    target = [blue["center_xyz"][0], blue["center_xyz"][1], blue["top_z"] + 0.02 - 0.0]
    placed = library.run(runtime, "place_for_regrasp", {"arm": arm, "target": target})
    assert placed["status"] == "released", placed
    red = world.objects["red block"]
    assert red.held_by is None
    assert abs(red.center[2] - (world.objects["blue block"].top + 0.02)) < 1e-6
    assert np.linalg.norm(red.center[:2] - world.objects["blue block"].center[:2]) < 0.01


def test_guard_refuses_held_object_skill_with_open_gripper(runtime, library):
    with pytest.raises(SkillError, match="gripper is open"):
        library.run(runtime, "transport_held", {"arm": "left", "target": [0, 0, 0.9]})


def test_press_to_contact_reports_contact(runtime, library):
    out = library.run(runtime, "press_to_contact", {"arm": "right", "target": [0.15, 0.12, TABLE_Z + 0.04]})
    assert out["status"] == "pressed" and out["contact"] is True


def test_knob_cycle_turns_and_resets(runtime, library):
    start = runtime.obs.arms["right"].ee_pose
    out = library.run(runtime, "knob_cycle", {"arm": "right", "cycles": 2, "degrees": 60})
    assert out["status"] == "cycled"
    assert len(out["cycles"]) == 2
    _, angle = runtime.obs.arms["right"].ee_pose.errors_to(start)
    assert angle < 0.05


def test_contract_limits_local_motion(runtime):
    contract = InteractionContract.from_args({
        "goal": "align", "completion": "aligned", "arm_roles": {"left": "actor", "right": "observer"},
        "permitted": ["shift", "advance", "observe"], "max_step_translation_m": 0.01})
    contract.open({arm: runtime.obs.arms[arm].ee_pose.xyz for arm in ("left", "right")})
    runtime.contract, runtime.active_scope = contract, "local"
    with pytest.raises(ContractViolation, match="per-call limit"):
        runtime.advance("left", 0.03, direction="down")
    with pytest.raises(ContractViolation, match="observer"):
        runtime.advance("right", 0.005, direction="down")
    with pytest.raises(ContractViolation, match="not permitted"):
        runtime.rotate("left", 10)
    assert runtime.advance("left", 0.008, direction="down").data["status"] in ("reached", "blocked")


def test_contract_reads_described_roles_and_zero_rotation():
    from knowin_agent.runtime.contract import InteractionContract

    c = InteractionContract.from_args({"goal": "seat the key", "completion": "key flush",
                                       "arm_roles": {"left": "idle at saved origin", "right": "main working arm"},
                                       "max_step_rotation_deg": 0})
    assert c.arm_roles == {"left": "idle", "right": "actor"} and "rotate" not in c.permitted
    c = InteractionContract.from_args({"goal": "g", "completion": "c",
                                       "arm_roles": {"left": "holding the cup", "right": "observer camera"}})
    assert c.arm_roles == {"left": "holder", "right": "observer"}
