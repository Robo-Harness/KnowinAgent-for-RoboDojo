import io
import json
import os
import threading

from knowin_agent.agents.controller import EpisodeLimits
from knowin_agent.bridge.host import EpisodeHost, HostServer
from knowin_agent.bridge.mcp import HostClient, serve
from knowin_agent.core.recorder import RunRecorder, read_table
from knowin_agent.skills.library import SkillLibrary


class FakeProcess:
    """Popen-like wrapper around a thread that plays an agent CLI."""

    def __init__(self, fn):
        self.returncode = None
        self.thread = threading.Thread(target=self._run, args=(fn,), daemon=True)
        self.thread.start()

    def _run(self, fn):
        fn()
        self.returncode = 0

    def poll(self):
        return self.returncode

    def terminate(self):
        pass

    def wait(self, timeout=None):
        self.thread.join(timeout)

    def kill(self):
        pass


def test_codex_launcher_sandbox_per_role_and_override(tmp_path, monkeypatch):
    import subprocess

    from knowin_agent.bridge import host

    commands = []

    class Recorded:
        def __init__(self, command, **kwargs):
            commands.append(command)
            self.stdin = io.BytesIO()
            self.stdout = io.BytesIO()

    monkeypatch.setattr(subprocess, "Popen", Recorded)
    sandbox = lambda cmd: cmd[cmd.index("--sandbox") + 1]
    launch = host.codex_launcher({"binary": "codex"}, "/tmp/s.sock", tmp_path, workspace=tmp_path, phase="practice")
    launch("task", "p")
    launch("local", "p")
    host.codex_launcher({"binary": "codex"}, "/tmp/s.sock", tmp_path, workspace=tmp_path, phase="test")("task", "p")
    host.codex_launcher({"binary": "codex", "sandbox": "danger-full-access"}, "/tmp/s.sock", tmp_path,
                        workspace=tmp_path, phase="test")("task", "p")
    assert [sandbox(c) for c in commands] == ["workspace-write", "read-only", "read-only", "danger-full-access"]


def test_docker_isolation_mounts_only_the_phase_writable_workspace(tmp_path, monkeypatch):
    import subprocess

    from knowin_agent.bridge import host

    commands = []

    class Recorded:
        def __init__(self, command, **kwargs):
            commands.append(command)
            self.stdin, self.stdout = io.BytesIO(), io.BytesIO()

    monkeypatch.setattr(subprocess, "Popen", Recorded)
    monkeypatch.setattr(host, "_ensure_network", lambda network: None)
    ws = tmp_path / "workspace"
    for sub in ("skill", "shared", "scratch"):
        (ws / sub).mkdir(parents=True)
    source = tmp_path / "codex-src"
    source.mkdir()
    (source / "auth.json").write_text("{}")
    (source / "config.toml").write_text('model = "x"\nweb_search = "live"\n[projects."/root/secret"]\ntrust_level = "trusted"\n')
    iso = {"kind": "docker", "image": "img", "codex_vendor": "/opt/vendor", "bind": "127.0.0.1"}
    agent = {"codex_home_source": str(source), "isolation": iso}
    sock = str(tmp_path / "sockdir" / "knowin_agent.sock")
    practice = host.codex_launcher(agent, sock, tmp_path / "run", workspace=ws, phase="practice")
    practice("task", "p")
    practice("local", "p")
    host.codex_launcher(agent, sock, tmp_path / "run2", workspace=ws, phase="test")("task", "p")
    mounts = [[c[i + 1] for i, x in enumerate(c) if x == "--mount"] for c in commands]
    rw = [[m.split("dst=")[1] for m in ms if not m.endswith(",readonly")] for ms in mounts]
    assert rw[0] == ["/workspace/skill", "/workspace/scratch", "/home/agent/.codex"]
    assert rw[1] == ["/home/agent/.codex"] and rw[2] == ["/workspace/scratch", "/home/agent/.codex"]
    assert not any("/workspace/shared" in m for m in mounts[0])  # shared/ stays under the read-only /workspace
    first = commands[0]
    for flag in ("--read-only", "--cap-drop", "no-new-privileges", "--pids-limit", "--memory", "--cpus"):
        assert flag in first
    assert first[first.index("--network") + 1] == "knowin_agent-agent"
    assert "--dangerously-bypass-approvals-and-sandbox" in first and "--sandbox" not in first
    assert any(x.startswith("HTTPS_PROXY=http://codex:") for x in first)
    assert f"type=bind,src={tmp_path / 'sockdir'},dst=/run/knowin_agent,readonly" in mounts[0]
    config = (tmp_path / "run" / "private" / "agent-01-task" / "config.toml").read_text()
    assert 'web_search = "disabled"' in config and "secret" not in config and "live" not in config
    assert "\n[features]\napps = false\n" in config and "browser_use = false" in config
    practice.proxy["server"].shutdown()


def test_internal_network_routes_agents_through_the_relay(tmp_path, monkeypatch):
    import subprocess

    from knowin_agent.bridge import host, model_proxy

    commands, relays = [], []

    class Recorded:
        def __init__(self, command, **kwargs):
            commands.append(command)
            self.stdin, self.stdout = io.BytesIO(), io.BytesIO()

    monkeypatch.setattr(subprocess, "Popen", Recorded)
    monkeypatch.setattr(host, "_ensure_network", lambda network, internal=False: None)
    monkeypatch.setattr(model_proxy, "start_relay", lambda name, **kw: relays.append((name, kw)) or f"{name}:3128")
    source = tmp_path / "codex-src"
    source.mkdir()
    (source / "auth.json").write_text("{}")
    iso = {"kind": "docker", "image": "img", "codex_vendor": "/v", "bind": "127.0.0.1",
           "internal_network": "knowin_agent-agent-internal"}
    launch = host.codex_launcher({"codex_home_source": str(source), "isolation": iso}, str(tmp_path / "s" / "x.sock"),
                                 tmp_path / "run", workspace=None, phase="test")
    launch("task", "p")
    cmd = commands[0]
    assert cmd[cmd.index("--network") + 1] == "knowin_agent-agent-internal"
    name, kw = relays[0]
    assert kw["internal"] == "knowin_agent-agent-internal" and kw["outbound"] == "knowin_agent-agent"
    assert kw["target"] == ("127.0.0.1", launch.proxy["server"].server_port)
    assert kw["labels"] == {"knowin_agent.run": "run"}
    proxy_env = next(x for x in cmd if x.startswith("HTTPS_PROXY="))
    assert proxy_env.startswith("HTTPS_PROXY=http://codex:") and proxy_env.endswith(f"@{name}:3128")
    launch.proxy["server"].shutdown()


def test_codex_output_gets_receive_timestamps(tmp_path):
    from knowin_agent.bridge.host import _timestamp_lines

    log = open(tmp_path / "codex.jsonl", "wb")
    _timestamp_lines(io.BytesIO(b'{"type":"turn.started"}\nnot json\n'), log)
    lines = (tmp_path / "codex.jsonl").read_text().splitlines()
    assert json.loads(lines[0])["type"] == "turn.started" and isinstance(json.loads(lines[0])["_ts"], float)
    assert lines[1] == "not json"


def _session_log(workdir, *events):
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / "codex.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))


def test_session_error_tells_a_cut_off_session_from_one_that_stopped(tmp_path):
    from types import SimpleNamespace

    from knowin_agent.bridge.host import session_error, session_thread

    cut = SimpleNamespace(knowin_agent_workdir=tmp_path / "a")
    _session_log(cut.knowin_agent_workdir, {"type": "thread.started", "thread_id": "T1"}, {"type": "turn.started"},
                 {"type": "error", "message": "Selected model is at capacity."},
                 {"type": "turn.failed", "error": {"message": "Selected model is at capacity."}})
    stopped = SimpleNamespace(knowin_agent_workdir=tmp_path / "b")
    _session_log(stopped.knowin_agent_workdir, {"type": "thread.started", "thread_id": "T2"}, {"type": "turn.completed"})
    assert session_error(cut) == "Selected model is at capacity." and session_thread(cut) == "T1"
    assert session_error(stopped) is None


def test_launcher_resumes_the_same_thread_in_the_same_session(tmp_path, monkeypatch):
    import subprocess

    from knowin_agent.bridge import host

    commands = []

    class Recorded:
        def __init__(self, command, **kwargs):
            commands.append(command)
            self.stdin, self.stdout = io.BytesIO(), io.BytesIO()

    monkeypatch.setattr(subprocess, "Popen", Recorded)
    source = tmp_path / "codex-src"
    source.mkdir()
    (source / "auth.json").write_text('{"account": "first"}')
    launch = host.codex_launcher({"binary": "codex", "codex_home_source": str(source)}, "/tmp/s.sock",
                                 tmp_path / "run", workspace=None, phase="test")
    first = launch("task", "p")
    _session_log(first.knowin_agent_workdir, {"type": "thread.started", "thread_id": "T1"},
                 {"type": "turn.failed", "error": {"message": "429 usage limit"}})
    (source / "auth.json").write_text('{"account": "second"}')
    again = launch("task", host.RESUME_PROMPT, resume_of=first)
    assert commands[0][-1] == "-" and commands[1][-3:] == ["resume", "T1", "-"]
    assert again.knowin_agent_workdir == first.knowin_agent_workdir
    home = tmp_path / "run" / "private" / first.knowin_agent_workdir.name
    assert json.loads((home / "auth.json").read_text()) == {"account": "second"}
    assert "resumed thread T1" in (first.knowin_agent_workdir / "prompt.md").read_text()


def test_host_resumes_a_task_agent_cut_off_by_the_model_service(runtime, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from knowin_agent.bridge import host as host_module

    host = EpisodeHost(runtime, SkillLibrary(), recorder=RunRecorder(tmp_path), limits=EpisodeLimits())
    monkeypatch.setattr(EpisodeHost, "RESUME_BACKOFF_SECONDS", (0,))
    workdir = tmp_path / "agent-01-task"

    def exited(*events):
        _session_log(workdir, *events)
        return SimpleNamespace(poll=lambda: 1, returncode=1, knowin_agent_workdir=workdir, knowin_agent_container=None,
                               knowin_agent_codex_home=None)

    cut = exited({"type": "thread.started", "thread_id": "T"}, {"type": "turn.failed", "error": {"message": "at capacity"}})
    resumed = []

    def resume(previous):
        resumed.append(previous)

        def finish():
            host.finish_report = {"outcome": "success", "summary": "", "tick": 0}
        return FakeProcess(finish)

    result = host.run(lambda: cut, resume=resume)
    assert result["stop_reason"] == "finished" and resumed == [cut]
    assert result["agent_resumes"][0]["error"] == "at capacity"
    host2 = EpisodeHost(runtime, SkillLibrary(), recorder=RunRecorder(tmp_path / "2"), limits=EpisodeLimits())
    quit_ = exited({"type": "thread.started", "thread_id": "T"}, {"type": "turn.completed"})
    assert host2.run(lambda: quit_, resume=resume)["stop_reason"] == "task_agent_exited:1" and len(resumed) == 1
    assert host_module.RESUME_PROMPT.startswith("Your previous turn was cut off")


def test_hosted_episode_with_delegation(runtime, world, tmp_path):
    sock = f"/tmp/knowin_agent-test-{os.getpid()}.sock"
    seen = {}

    def local_agent():
        client = HostClient(sock)
        seen["local_tools"] = sorted(t["name"] for t in client.request({"op": "tools", "role": "local"})["tools"])
        client.request({"op": "call", "role": "local", "name": "advance",
                        "arguments": {"arm": "left", "distance_m": 0.01, "direction": "down", "why": "lower"}})
        client.request({"op": "call", "role": "local", "name": "return_to_task",
                        "arguments": {"status": "completed", "report": "aligned"}})

    def launcher(role, prompt):
        assert role == "local" and "Local Interaction Agent" in prompt
        return FakeProcess(local_agent)

    host = EpisodeHost(runtime, SkillLibrary(), recorder=RunRecorder(tmp_path), limits=EpisodeLimits(),
                       launcher=launcher)
    server = HostServer(sock, host)
    server.start()

    def task_agent():
        client = HostClient(sock)
        names = [t["name"] for t in client.request({"op": "tools", "role": "task"})["tools"]]
        seen["task_tools"] = names
        located = client.request({"op": "call", "role": "task", "name": "locate",
                                  "arguments": {"text": "red block", "why": "find it"}})
        seen["images"] = len(located["images"])
        client.request({"op": "call", "role": "task", "name": "run_skill",
                        "arguments": {"skill_id": "pick_and_hold", "bindings": {"target": "r1", "arm": "auto"}}})
        reply = client.request({"op": "call", "role": "task", "name": "interact", "arguments": {
            "goal": "lower slightly", "completion": "lowered", "arm_roles": {"left": "actor", "right": "observer"},
            "permitted": ["advance", "observe"]}})
        seen["interact"] = json.loads(reply["result"])
        client.request({"op": "call", "role": "task", "name": "finish",
                        "arguments": {"outcome": "partial", "summary": "bridge test"}})

    try:
        result = host.run(lambda: FakeProcess(task_agent))
    finally:
        server.shutdown()
        server.server_close()
    assert result["stop_reason"] == "finished"
    assert len(seen["task_tools"]) == 21 and "shift" not in seen["task_tools"]
    assert seen["local_tools"] == ["advance", "observe", "return_to_task"]
    assert seen["images"] == 3
    assert seen["interact"]["status"] == "completed" and seen["interact"]["local_decisions"] == 2
    traces = read_table(tmp_path, "tool_calls")
    assert [t["rationale"] for t in traces if t["tool"] == "advance"] == ["lower"]
    moved = [t for t in traces if t["tick_after"] != t["tick_before"]]
    assert moved and all(isinstance(t["score_host_only"], (int, float)) for t in moved)
    assert all(t["score_host_only"] is None for t in traces if t["tick_after"] == t["tick_before"])
    assert "score_host_only" not in json.dumps(seen["interact"])  # the agents never get it


class FakeClient:
    def __init__(self):
        self.requests = []

    def request(self, payload):
        self.requests.append(payload)
        if payload["op"] == "tools":
            return {"tools": [{"name": "locate", "description": "d", "inputSchema": {"type": "object"}}]}
        return {"ok": True, "result": "{}", "context": "[Robot] ...", "images": ["QUJD"], "episode_done": False}


def test_mcp_stdio_protocol():
    lines = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "locate", "arguments": {"text": "cup"}}},
        {"jsonrpc": "2.0", "id": 4, "method": "resources/list"},
    ]
    out = io.StringIO()
    client = FakeClient()
    serve(client, "task", stdin=io.StringIO("\n".join(json.dumps(m) for m in lines) + "\n"), stdout=out)
    replies = [json.loads(line) for line in out.getvalue().splitlines()]
    assert [r["id"] for r in replies] == [1, 2, 3, 4]
    assert replies[0]["result"]["protocolVersion"] == "2025-03-26"
    assert replies[1]["result"]["tools"][0]["name"] == "locate"
    content = replies[2]["result"]["content"]
    assert content[-1] == {"type": "image", "data": "QUJD", "mimeType": "image/jpeg"}
    assert replies[3]["error"]["code"] == -32601


def test_image_labels_give_shown_and_native_size():
    import numpy as np

    from knowin_agent.agents.context import ContextBuilder

    builder = object.__new__(ContextBuilder)
    builder.image_side = 448
    note = builder.size_note(np.zeros((480, 640, 3), dtype=np.uint8))
    assert note == "shown 448x336 of native 640x480; pixel arguments are native: multiply a pixel read off this image by 1.429"
    assert builder.size_note(np.zeros((200, 300, 3), dtype=np.uint8)) == "300x200 native pixels"


def test_model_proxy_direct_mode_allows_only_allowlisted_host_with_auth():
    import socket

    from knowin_agent.bridge.model_proxy import ModelProxy

    echo = socket.socket()
    echo.bind(("127.0.0.1", 0))
    echo.listen(1)
    echo_port = echo.getsockname()[1]

    def serve_echo():
        conn, _ = echo.accept()
        with conn:
            data = conn.recv(64)
            conn.sendall(b"echo:" + data)

    t = threading.Thread(target=serve_echo, daemon=True)
    t.start()
    proxy = ModelProxy("127.0.0.1", upstream=None, allowed=())
    proxy.allowed = {f"127.0.0.1:{echo_port}"}
    try:
        # Missing auth -> 407
        with socket.create_connection(("127.0.0.1", proxy.server_port), timeout=5) as sock:
            sock.sendall(f"CONNECT 127.0.0.1:{echo_port} HTTP/1.1\r\nHost: 127.0.0.1:{echo_port}\r\n\r\n".encode())
            assert sock.recv(64).startswith(b"HTTP/1.1 407")
        # Valid auth, blocked host -> 403
        with socket.create_connection(("127.0.0.1", proxy.server_port), timeout=5) as sock:
            sock.sendall(
                f"CONNECT example.com:443 HTTP/1.1\r\nHost: example.com:443\r\n"
                f"Proxy-Authorization: {proxy.authorization}\r\n\r\n".encode()
            )
            assert sock.recv(64).startswith(b"HTTP/1.1 403")
        # Valid auth, allowed target -> direct tunnel 200
        with socket.create_connection(("127.0.0.1", proxy.server_port), timeout=5) as sock:
            sock.sendall(
                f"CONNECT 127.0.0.1:{echo_port} HTTP/1.1\r\nHost: 127.0.0.1:{echo_port}\r\n"
                f"Proxy-Authorization: {proxy.authorization}\r\n\r\n".encode()
            )
            header = b""
            while b"\r\n\r\n" not in header:
                header += sock.recv(1024)
            assert header.startswith(b"HTTP/1.1 200")
            sock.sendall(b"ping")
            assert sock.recv(64) == b"echo:ping"
    finally:
        proxy.shutdown()
        proxy.server_close()
        echo.close()
