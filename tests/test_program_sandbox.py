import pytest

from knowin_agent.program.sandbox import Sandbox, SandboxError, compile_program
from knowin_agent.program.session import ProgramSession


@pytest.fixture
def session(runtime):
    return ProgramSession(runtime, workspace=None, phase="practice")


@pytest.mark.parametrize("code", [
    "import os",
    "from os import path",
    "import numpy.linalg",
    "from numpy import load",
    "from numpy import *",
    "x = ().__class__",
    "open('notes.txt')",
    "eval('1 + 1')",
    "exec('x = 1')",
    "getattr(np, 'zeros')",
    "vars()",
    "breakpoint()",
    "__import__('os')",
    "np.load('x.npy')",
    "a = np.zeros(3)\na.tofile('x')",
    "np.lib.npyio",
    "class Helper:\n    pass",
    "_hidden = 1",
    "def f(_a):\n    return _a",
    "g = (i for i in range(3))\nframe = g.gi_frame",
    "async def f():\n    pass",
    "x = (",
])
def test_forbidden_constructs_are_rejected_before_anything_runs(session, world, code):
    receipt = session.execute("print('ran')\n" + code)
    assert receipt["stop_reason"] == "exception" and not receipt["ok"]
    assert receipt["error"]["type"] == "SandboxError"
    assert receipt["error"]["line"] >= 2 and receipt["error"]["file"] == "<program>"
    assert receipt["stdout"] == "" and world.ticks == 0


def test_allowed_imports_loops_and_helpers_run():
    code = compile_program("import numpy as np\nimport math\nfrom math import pi\nfrom numpy import linalg\n"
                           "for _ in range(3):\n    pass\nx = [i * 2 for i in range(4)]\n")
    box = Sandbox()
    box.run(code)
    assert box.globals["x"] == [0, 2, 4, 6] and box.globals["pi"] > 3


def test_compile_reports_the_failing_line():
    with pytest.raises(SandboxError) as info:
        compile_program("x = 1\ny = 2\nimport socket\n", "skills/demo.py")
    assert info.value.lineno == 3 and info.value.filename == "skills/demo.py"


def test_globals_persist_and_print_is_captured(session):
    first = session.execute("def double(v):\n    return 2 * v\ncounter = 5\nprint('defined')")
    assert first["ok"] and first["stdout"] == "defined\n"
    second = session.execute("print(double(counter))")
    assert second["ok"] and second["stdout"] == "10\n"


def test_stdout_is_truncated(session):
    receipt = session.execute("for i in range(3000):\n    print('line', i)")
    assert receipt["ok"] and len(receipt["stdout"]) <= 8000 and receipt["stdout_chars"] > 8000
    assert "truncated" in receipt["stdout"] and receipt["stdout"].rstrip().endswith("line 2999")


def test_runtime_error_reports_type_message_and_line(session):
    receipt = session.execute("a = 1\nb = {'k': 2}\nc = b['missing']\n")
    assert receipt["stop_reason"] == "exception"
    assert receipt["error"]["type"] == "KeyError" and receipt["error"]["line"] == 3
    assert receipt["error"]["program_line"] == 3


def test_deadline_stops_a_busy_loop(runtime):
    session = ProgramSession(runtime, workspace=None, deadline_s=0.2)
    receipt = session.execute("x = 0\nwhile True:\n    x += 1\n")
    assert receipt["stop_reason"] == "timeout" and receipt["error"]["type"] == "ProgramTimeout"
    assert receipt["error"]["line"] in (2, 3)
    again = session.execute("print('next program runs')")
    assert again["ok"]


def test_deadline_is_checked_inside_comprehensions(runtime):
    session = ProgramSession(runtime, workspace=None, deadline_s=0.2)
    receipt = session.execute("x = sum([i for i in range(10 ** 9)])")
    assert receipt["stop_reason"] == "timeout"


def test_error_line_maps_to_the_skill_file(runtime, tmp_path):
    (tmp_path / "skill").mkdir()
    (tmp_path / "skill" / "skill.py").write_text("def helper(v):\n    x = 1\n    return v / 0\n")
    session = ProgramSession(runtime, workspace=tmp_path)
    receipt = session.execute("y = 3\nhelper(y)\n")
    assert receipt["error"]["type"] == "ZeroDivisionError"
    assert receipt["error"]["file"] == "skill/skill.py" and receipt["error"]["line"] == 3
    assert receipt["error"]["program_line"] == 2
