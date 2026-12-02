"""Official-evaluator backend: rig-constant calibration and no access to anything but the policy-side API."""

from __future__ import annotations

import numpy as np
import pytest

from knowin_agent.backends.robodojo.official import OfficialRoboDojoBackend
from knowin_agent.backends.robodojo.rig import constants, rig_calibration
from knowin_agent.core.geometry import Pose
from knowin_agent.runtime.backend import ArmCommand
from knowin_agent.robot_model import kinematics as robot_model

H, W = 480, 640
CAMERAS = ("cam_head", "cam_left_wrist", "cam_right_wrist")


class OfficialTaskEnv:
    """The policy-side API of the official EvalEnv; touching evaluator state fails the test."""

    task_name = "stack_blocks"

    def __init__(self, step_lim=4, end_at=None):
        self.step_lim, self.end_at = step_lim, end_at
        self.take_action_cnt = [0]
        self.end_flag = [False]
        self.unstable_envs: set[int] = set()
        self.actions = []
        self.closed = False
        self.ee = {}
        for arm in ("left", "right"):
            t = robot_model.fk(arm, np.zeros(6))
            self.ee[arm] = np.r_[t[:3, 3], robot_model.quat_wxyz(t[:3, :3])]

    def __getattr__(self, name):
        if name in ("reward_manager", "camera_manager", "scene_manager", "success", "get_score", "run_reward",
                    "env_origins", "layout_manager"):
            raise AssertionError(f"the official backend read evaluator state: {name}")
        raise AttributeError(name)

    def get_obs(self):
        vision = {name: {"color": np.zeros((H, W, 3), dtype=np.uint8)} for name in CAMERAS}
        state = {}
        for arm in ("left", "right"):
            state[f"{arm}_ee_pose"] = self.ee[arm]
            state[f"{arm}_arm_joint_state"] = np.zeros(6)
            state[f"{arm}_ee_joint_state"] = [1.0]
        return {"vision": vision, "state": state, "instruction": "stack the blocks"}

    def take_action(self, action):
        if self.end_flag[0]:
            return
        self.take_action_cnt[0] += 1
        self.actions.append(action)
        n = self.take_action_cnt[0]
        if (self.end_at is not None and n >= self.end_at) or n >= self.step_lim:
            self.end_flag[0] = True

    def close(self):
        self.closed = True


def hold(backend):
    obs = backend.observe()
    return {arm: ArmCommand(s.ee_pose, 1.0) for arm, s in obs.arms.items()}


def test_rig_constants_are_valid_and_match_the_official_head_camera():
    data = constants()
    head = np.asarray(data["head"]["camera_to_world"])
    np.testing.assert_allclose(head[:3, 3], [0.0, -0.41, 1.308], atol=1e-3)  # env_cfg/camera/camera_config.yml
    for arm in ("left", "right"):
        assert np.asarray(data["wrist"][arm]["camera_to_flange"]).shape == (4, 4)


def test_wrist_calibration_follows_the_flange():
    pose = Pose.from_array([0.2, -0.1, 1.0, 1.0, 0.0, 0.0, 0.0])
    moved = Pose.from_array([0.3, -0.2, 0.9, 0.0, 1.0, 0.0, 0.0])
    rgb = {"cam_left_wrist": np.zeros((H, W, 3), dtype=np.uint8)}
    a = rig_calibration({"left": pose}, rgb)["cam_left_wrist"].extrinsics
    b = rig_calibration({"left": moved}, rgb)["cam_left_wrist"].extrinsics
    rel = np.asarray(constants()["wrist"]["left"]["camera_to_flange"])
    np.testing.assert_allclose(a, pose.matrix() @ rel, atol=1e-9)
    np.testing.assert_allclose(b, moved.matrix() @ rel, atol=1e-9)


def test_rig_calibration_rejects_another_image_size():
    with pytest.raises(ValueError, match="rig constant"):
        rig_calibration({}, {"cam_head": np.zeros((48, 64, 3), dtype=np.uint8)})


def test_official_backend_reads_only_the_policy_side_api():
    env = OfficialTaskEnv(step_lim=3)
    backend = OfficialRoboDojoBackend.attach(env)
    obs = backend.observe()
    assert backend.task == "stack_blocks" and obs.instruction == "stack the blocks"
    for name in ("head", "left_wrist", "right_wrist"):
        frame = obs.camera(name)
        assert frame.intrinsics is not None and frame.extrinsics is not None
    np.testing.assert_allclose(obs.camera("head").extrinsics, constants()["head"]["camera_to_world"])
    outcome = backend.step(hold(backend))
    assert not outcome.episode_over and backend.budget().ticks_used == 1
    backend.step(hold(backend))
    outcome = backend.step(hold(backend))
    assert outcome.episode_over and outcome.reason == "action_limit"
    with pytest.raises(RuntimeError):
        backend.step(hold(backend))


def test_official_episode_end_before_the_limit_is_task_ended():
    env = OfficialTaskEnv(step_lim=10, end_at=2)
    backend = OfficialRoboDojoBackend.attach(env)
    backend.step(hold(backend))
    outcome = backend.step(hold(backend))
    assert outcome.episode_over and outcome.reason == "task_ended"


def test_hold_until_end_runs_the_actions_out_with_joint_holds():
    env = OfficialTaskEnv(step_lim=6)
    backend = OfficialRoboDojoBackend.attach(env)
    backend.step(hold(backend))
    assert backend.hold_until_end() == 5
    assert env.end_flag[0] and env.take_action_cnt[0] == 6
    assert all("left_arm_joint_state" in a and "right_arm_joint_state" in a for a in env.actions[1:])
    assert backend.hold_until_end() == 0


def test_official_backend_reports_no_evaluator_data_and_leaves_the_env_open():
    env = OfficialTaskEnv()
    backend = OfficialRoboDojoBackend.attach(env)
    evaluation = backend.evaluation()
    assert "score" not in evaluation and "success" not in evaluation and evaluation["official"] is True
    assert backend.ground_truth() is None and backend.non_official_conditions() == []
    with pytest.raises(RuntimeError):
        backend.reset()
    backend.close()
    assert env.closed is False
    assert backend.hold_until_end() == env.step_lim  # the host closes first; the deploy loop then holds
