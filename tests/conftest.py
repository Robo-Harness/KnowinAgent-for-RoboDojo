import numpy as np
import pytest

from knowin_agent.backends.mock import TABLE_Z, Box, MockBackend, MockPerceiver
from knowin_agent.core.memory import TaskContext
from knowin_agent.runtime.api import RobotRuntime


def make_world(**kwargs):
    objects = [
        Box("red block", np.array([-0.15, 0.10, TABLE_Z + 0.02]), (0.06, 0.03, 0.04), yaw_deg=0.0),
        Box("blue block", np.array([0.15, 0.12, TABLE_Z + 0.02]), (0.04, 0.04, 0.04), yaw_deg=30.0),
    ]
    return MockBackend(objects, **kwargs)


@pytest.fixture
def world():
    return make_world()


@pytest.fixture
def runtime(world):
    return RobotRuntime(world, context=TaskContext(instruction=world.instruction()), perceiver=MockPerceiver(world))
