import math

import numpy as np
import pytest

from knowin_agent.backends.mock import TABLE_Z
from knowin_agent.backends.robodojo.kinematics import ArxKinematics
from knowin_agent.core.geometry import Pose
from knowin_agent.runtime.backend import ArmCommand, ArmState
from knowin_agent.runtime.budget import CheckpointFailed
from knowin_agent.runtime.motion import plan_move
from knowin_agent.backends.robodojo.profile import arx_x5_profile

HOME_Q = np.array([0.0, 0.9, 0.9, 0.0, 0.0, 0.0])


def _state(arm, kin):
    return ArmState(ee_pose=kin.fk(arm, HOME_Q), joints=HOME_Q.copy(), gripper_command=1.0, gripper_opening=1.0)


def test_planner_uses_joint_space_for_long_free_moves_and_lines_near_contact():
    profile = arx_x5_profile()
    kin = profile.kinematics
    state = _state("left", kin)
    target = state.ee_pose.with_position(state.ee_pose.position + [0.12, 0.10, -0.05])
    free = plan_move(profile, state, "left", target, grip=1.0)
    assert free.how.startswith("joint") and free.ways and free.planned_actions == len(free.ways)
    contact = plan_move(profile, state, "left", target, grip=1.0, straight=True, precision=True)
    assert contact.how.startswith("line") and "precise_line" in contact.how
    final = kin.fk("left", contact.ways[-1])
    assert final.errors_to(target)[0] < 0.002
    carry = plan_move(profile, state, "left", target, grip=0.0)
    assert carry.planned_actions >= free.planned_actions  # 3 cm per action when holding vs 4 cm open


def test_joint_mode_action_when_every_arm_has_joints():
    from knowin_agent.backends.robodojo.env import RoboDojoBackend

    backend = RoboDojoBackend.__new__(RoboDojoBackend)
    backend.profile = arx_x5_profile()
    pose = backend.profile.kinematics.fk("left", HOME_Q)
    joint = backend.native_action({"left": ArmCommand(None, 0.0, joints=HOME_Q), "right": ArmCommand(pose, 1.0, joints=HOME_Q)})
    assert set(joint) == {"left_arm_joint_state", "right_arm_joint_state", "left_ee_joint_state", "right_ee_joint_state"}
    ee = backend.native_action({"left": ArmCommand(None, 0.0, joints=HOME_Q), "right": ArmCommand(pose, 1.0)})
    assert "left_ee_pose" in ee and np.allclose(ee["left_ee_pose"][:3], pose.xyz)


def test_gripper_reports_missed_and_holding(runtime, world):
    out = runtime.gripper("right", "close").data
    assert out["holding"] == "no" and out["opening"] == 0.0
    runtime.gripper("right", "open")
    ref = runtime.locate("red block").data["objects"][0]["ref"]
    from knowin_agent.skills.library import SkillLibrary

    receipt = SkillLibrary().run(runtime, "pick_and_hold", {"target": ref, "arm": "auto"})
    assert receipt["close"]["holding"] == "yes"


def test_over_budget_refusal_and_final(world, runtime):
    world.ticks_limit = world.ticks + 12
    far = (runtime.grasp_point("left") + [0.3, 0.2, 0.0]).tolist()
    refused = runtime.move_to("left", far).data
    assert refused["status"] == "over_budget" and refused["budget"]["native_steps_remaining"] == 12
    assert world.ticks == world.ticks_limit - 12  # nothing moved
    assert runtime.move_to("left", far, final=True).data["status"] in ("reached", "episode_over", "cancelled",
                                                                      "timeout", "stalled")


def test_repeat_of_a_stalled_move_is_refused(runtime):
    grasp = runtime.grasp_point("left")
    below = [grasp[0], grasp[1], TABLE_Z - 0.05]
    first = runtime.move_to("left", below).data
    assert first["status"] == "stalled"
    again = runtime.move_to("left", below).data
    assert again["status"] == "repeat_refused"


def test_subgoal_costs_and_checkpoints(runtime):
    runtime.move_to("left", (runtime.grasp_point("left") + [0.05, 0, 0]).tolist())
    runtime.subgoal_done("first")
    panel = runtime.budget_panel()
    assert panel["subgoals"]["done"] == ["first"] and panel["subgoals"]["native_steps_each"][0] > 0
    assert runtime.checkpoint("enough", "native_reserve", min_remaining=10).data["passed"]
    with pytest.raises(CheckpointFailed):
        runtime.checkpoints.run("too_much", "native_reserve", min_remaining=10 ** 6)


def test_runtime_reset_restores_scene_and_holds(runtime, world):
    ref = runtime.locate("red block").data["objects"][0]["ref"]
    from knowin_agent.skills.library import SkillLibrary

    SkillLibrary().run(runtime, "pick_and_hold", {"target": ref, "arm": "auto"})
    assert world.objects["red block"].held_by == "left"
    runtime.reset()
    assert world.objects["red block"].held_by is None and runtime.budget()["ticks_used"] == 0
    start = runtime.obs.arms["left"].ee_pose
    runtime.wait(ticks=3)
    assert runtime.obs.arms["left"].ee_pose.errors_to(start)[0] < 1e-9  # holds were rebound, no drift back
    assert "invalidated" in runtime.ctx.references.get(ref).moved_reason or runtime.ctx.references.get(ref).invalidated


def test_budget_panel_shows_the_wall_clock(runtime):
    import time

    assert "wall_seconds_left" not in runtime.budget_panel()
    runtime.wall_window = (time.time() - 100, 1000.0)
    panel = runtime.budget_panel()
    assert 890 <= panel["wall_seconds_left"] <= 900 and "wall_advice" not in panel
    runtime.wall_window = (time.time() - 800, 1000.0)
    assert "wall_advice" in runtime.budget_panel()
