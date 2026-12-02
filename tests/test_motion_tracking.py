"""Waypoint rate limit, arrival-gated following, slip detection and the ee path (KNOWN-ISSUES 17)."""
from types import SimpleNamespace

import numpy as np

from knowin_agent.backends.robodojo.kinematics import LINE_JOINT_STEP_RAD, rate_limited
from knowin_agent.backends.robodojo.profile import arx_x5_profile
from knowin_agent.runtime.backend import ArmCommand, ArmState
from knowin_agent.runtime.motion import LAG_TICKS, follow, plan_move

HOME_Q = np.array([0.0, 0.9, 0.9, 0.0, 0.0, 0.0])
PROFILE = arx_x5_profile()
KIN = PROFILE.kinematics


class FakeArm:
    """One arm whose joints move at most `rate` rad per tick toward the commanded joints."""

    def __init__(self, q, rate, opening=1.0, held=1.0):
        self.q, self.rate, self.opening, self.held = np.asarray(q, float), rate, opening, held

    def state(self):
        return ArmState(ee_pose=KIN.fk("left", self.q), joints=self.q.copy(), gripper_command=self.held,
                        gripper_opening=self.opening)

    def ctx(self):
        arm = self
        obs = SimpleNamespace(arms=SimpleNamespace())
        ctx = SimpleNamespace(obs=obs, hold=lambda name: ArmCommand(None, arm.held, joints=arm.q))
        obs.arms = {"left": arm.state()}
        return ctx

    def run(self, plan, ticks=400, on_tick=None, **kw):
        ctx = self.ctx()
        gen = follow(ctx, plan, **kw)
        try:
            command = next(gen)
            for tick in range(ticks):
                target = command["left"].joints
                self.q = self.q + np.clip(target - self.q, -self.rate, self.rate)
                if on_tick:
                    on_tick(self, tick)
                ctx.obs.arms["left"] = self.state()
                command = gen.send(None)
        except StopIteration as stop:
            return stop.value
        raise AssertionError("follow did not finish")


def _target(dx, dy, dz):
    start = KIN.fk("left", HOME_Q)
    return start.with_position(start.position + [dx, dy, dz])


def test_rate_limited_keeps_endpoints_and_bounds_steps():
    q0 = np.zeros(6)
    ways = [np.array([0.5, 0, 0, 0, 0, 0]), np.array([0.5, -0.4, 0, 0, 0, 0.1])]
    out = rate_limited(q0, ways, 0.15)
    steps = [np.max(np.abs(b - a)) for a, b in zip([q0] + out, out)]
    assert max(steps) <= 0.15 + 1e-9 and np.allclose(out[-1], ways[-1])
    assert any(np.allclose(q, ways[0]) for q in out)


def test_line_plans_never_step_a_joint_more_than_the_joint_limit():
    state = FakeArm(HOME_Q, 1.0).state()
    plan = plan_move(PROFILE, state, "left", _target(0.10, 0.12, -0.08), grip=1.0, path="line")
    qs = [HOME_Q] + list(plan.ways)
    assert plan.how.startswith("line")
    assert max(float(np.max(np.abs(b - a))) for a, b in zip(qs, qs[1:])) <= LINE_JOINT_STEP_RAD + 1e-9


def test_ee_path_is_planned_as_a_line_when_the_model_allows():
    state = FakeArm(HOME_Q, 1.0).state()
    plan = plan_move(PROFILE, state, "left", _target(0.05, 0.05, -0.05), grip=1.0, path="ee")
    assert plan.ways and plan.how.startswith("line")


def test_a_slow_arm_is_waited_for_instead_of_given_up():
    arm = FakeArm(HOME_Q, rate=0.06)
    plan = plan_move(PROFILE, arm.state(), "left", _target(0.12, 0.10, -0.05), grip=1.0)
    out = arm.run(plan)
    assert out["status"] == "reached", out


def test_an_arm_that_does_not_move_is_given_up_after_the_lag_ticks():
    arm = FakeArm(HOME_Q, rate=0.0)
    plan = plan_move(PROFILE, arm.state(), "left", _target(0.12, 0.10, -0.05), grip=1.0)
    out = arm.run(plan)
    # the first waypoint is within ARRIVED_RAD of a still arm, so the plan advances once before it lags
    assert out["status"] == "stalled" and out["reason"] == "arm_not_following" and out["ticks"] <= LAG_TICKS + 1


def test_a_part_slipping_out_stops_the_carry_move():
    arm = FakeArm(HOME_Q, rate=1.0, opening=0.3, held=0.0)
    plan = plan_move(PROFILE, arm.state(), "left", _target(0.12, 0.10, 0.05), grip=0.0)

    def slip(a, tick):
        if tick >= 2:
            a.opening = 0.0

    out = arm.run(plan, on_tick=slip, gripper=0.0)
    assert out["status"] == "dropped" and out["ticks"] == 4, out


def test_closing_during_a_move_is_not_a_drop():
    arm = FakeArm(HOME_Q, rate=1.0, opening=1.0, held=1.0)
    plan = plan_move(PROFILE, arm.state(), "left", _target(0.0, 0.0, 0.08), grip=0.0)

    def close(a, tick):
        a.opening = max(0.0, a.opening - 0.5)

    assert arm.run(plan, on_tick=close, gripper=0.0)["status"] == "reached"


def test_a_stalled_move_is_retried_once_along_the_other_path(runtime, monkeypatch):
    import knowin_agent.runtime.api as rt_api
    from knowin_agent.runtime.motion import Plan

    planned, ran = [], []

    def fake_plan(profile, state, arm, target, *, grip, limits, precision=False, straight=False, path="auto",
                  reach=None):
        planned.append(path)
        return Plan(arm, target, "line" if len(planned) == 1 else "joint", ways=[np.zeros(6)], planned_actions=5)

    def fake_run(arms, program, *, label, wait, queue):
        ran.append(label)
        if len(ran) == 1:
            return {"status": "stalled", "reason": "arm_not_following", "path": "line", "ticks": 4}
        return {"status": "reached", "path": "joint", "ticks": 9}

    monkeypatch.setattr(rt_api, "plan_move", fake_plan)
    monkeypatch.setattr(runtime, "_run", fake_run)
    start = runtime.obs.arms["left"].ee_pose.position
    out = runtime.move_to("left", list(start + [0.10, 0.08, 0.02]), frame="flange").data
    assert planned == ["auto", "joint"] and len(ran) == 2
    assert out["status"] == "reached" and out["ticks"] == 13
    assert out["retried_after"]["status"] == "stalled" and out["retried_after"]["path"] == "line"
