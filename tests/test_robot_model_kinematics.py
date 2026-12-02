"""Kinematics regression: outputs recorded from the evaluated release must not change."""

import json
from pathlib import Path

import numpy as np
import pytest

from knowin_agent.robot_model import kinematics as km

GOLDEN = json.loads((Path(__file__).parent / "data" / "kinematics_golden.json").read_text(encoding="utf-8"))


def _target(xyz, pitch_yaw_roll):
    pose = np.eye(4)
    pose[:3, :3] = km.orientation(*pitch_yaw_roll)
    pose[:3, 3] = xyz
    return pose


@pytest.mark.parametrize("arm, q, expected", GOLDEN["fk"])
def test_forward_kinematics_matches_release(arm, q, expected):
    assert np.allclose(km.fk(arm, q), expected, rtol=0.0, atol=1e-12)


@pytest.mark.parametrize("arm, xyz, angles, q, ok, collides", GOLDEN["best"])
def test_best_solution_matches_release(arm, xyz, angles, q, ok, collides):
    result = km.best_solution(arm, _target(xyz, angles), np.zeros(6))
    assert (result.ok, result.collides) == (ok, collides)
    assert np.allclose(result.q, q, rtol=0.0, atol=1e-9)


@pytest.mark.parametrize("arm, start_q, xyz, angles, waypoints, reason", GOLDEN["line"])
def test_line_path_matches_release(arm, start_q, xyz, angles, waypoints, reason):
    ways, why = km.line_path(arm, start_q, _target(xyz, angles))
    assert why == reason
    assert np.allclose(np.array(ways), np.array(waypoints), rtol=0.0, atol=1e-9)
