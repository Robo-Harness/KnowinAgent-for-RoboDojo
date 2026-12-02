# KnowinAgent

**Contributor:** Robo-Harness | **Paper:** Not yet available | **arXiv:** Not yet available | **Original code:** This repository

KnowinAgent 1.0.0 is a bimanual robot-agent system for RoboDojo. A task agent writes short robot programs and delegates local interactions to a second agent. Both use one runtime for motion, perception, observations and execution receipts. Practice produces one skill per task; evaluation loads the frozen skills of 54 task variants.

Shared conventions — argument meanings, checkpoint naming, split-machine deployment, `EVAL_ENV_TYPE` — are documented in the [XPolicyLab README](https://github.com/XPolicyLab/XPolicyLab/blob/main/README.md). Official results: [RoboDojo LeaderBoard](https://robodojo-benchmark.com/LeaderBoard).

## Installation

This directory is the XPolicyLab adapter. For submission, run `python scripts/export_xpolicylab.py <RoboDojo>/XPolicyLab` from the KnowinAgent repository: it assembles this adapter, the Python runtime and all frozen knowledge into `<RoboDojo>/XPolicyLab/policy/KnowinAgent/`. The exported directory is self-contained and does not install KnowinAgent from GitHub. For development, a symlink from that policy path to the source checkout's `xpolicylab/KnowinAgent/` also works.

Install into the client interpreter and, optionally, a separate policy-server interpreter:

```bash
cd <RoboDojo>/XPolicyLab/policy/KnowinAgent
bash install.sh /path/to/client/python [/path/to/server/python]
/path/to/client/python -m knowin_agent.cli --help
```

The client environment needs RoboDojo and its Isaac Sim dependencies. The policy server needs XPolicyLab and its websocket transport. In an exported bundle, the Python runtime is also installable with `python -m pip install -e .`. In a development checkout, install from the repository root. `install.sh` locates the correct package root in either layout; the complete runtime and `knowledge/` are required for evaluation.

Simulation additionally needs a Codex CLI with working model access, a SAM 3 segmentation service and a MoGe-2 point-map depth service. How to obtain and serve both, and their HTTP contract, are described in [Perception services](https://github.com/Robo-Harness/KnowinAgent-for-RoboDojo/blob/main/docs/perception-services.md) (with reference FastAPI servers in `services/`); no credentials or weights are bundled here. The [reproduction guide](https://github.com/Robo-Harness/KnowinAgent-for-RoboDojo/blob/main/docs/reproduction.md) lists every step. Configure their locations before simulation:

```bash
export KNOWIN_AGENT_CODEX_BIN=/path/to/codex
export KNOWIN_AGENT_CODEX_HOME=/path/to/codex-home
export KNOWIN_AGENT_SAM3_DIR=/path/to/sam3-service
export KNOWIN_AGENT_DEPTH_DIR=/path/to/depth-service
```

The service launcher expects SAM3's `service.py`, `.venv` and weights in its project directory, and the depth project's `scripts/start.sh` and `.venv`. To use services already managed elsewhere, set `KNOWIN_AGENT_START_SERVICES=0` and provide `KNOWIN_AGENT_SAM3_URL` / `KNOWIN_AGENT_DEPTH_URL`.

## Data Processing

No demonstration dataset conversion is needed. Knowledge is learned through simulator practice and review. The standard entry point explains this and exits without creating a dataset:

```bash
bash process_data.sh --help
```

## Training

Training runs simulator practice, a real review-agent session, and knowledge freezing. The first six arguments follow XPolicyLab's convention; `--task` selects the task and `--out` selects a separate output directory:

```bash
bash train.sh RoboDojo no-checkpoint arx_x5 joint 0 0 \
  --task stack_bowls --out /path/to/training-output
```

The default budgets are 150 accepted practice executions, 10,800 agent wall seconds, and 2,400 review-agent wall seconds. Set `--practice-max-executions`, `--practice-wall-seconds` and `--review-wall-seconds` explicitly when needed; `bash train.sh --help` lists all options. The practice seed encodes `bank * 1_000_000 + ordinal`. `--out` must be a new directory outside the policy source. With no `--knowledge-from`, practice starts without task-specific learned experience and uses the packaged shared library. The final reviewed assets are written to `<out>/review/frozen`; pass that directory as `KNOWIN_AGENT_KNOWLEDGE_DIR` for a later evaluation of the same task. Training does not launch Test or promote assets into the source tree. Running this entry point consumes model and simulator resources.

The [training guide](https://github.com/Robo-Harness/KnowinAgent-for-RoboDojo/blob/main/docs/training.md) describes the output receipts and freeze boundaries.

## Evaluation

```bash
bash eval.sh RoboDojo stack_bowls no-checkpoint arx_x5 joint 0 \
  <policy_gpu_id> <env_gpu_id> <policy_python_or_env> <client_venv_or_conda_env>
```

Leave `EVAL_ENV_TYPE` unset or set it to `sim` for normal evaluation. The task/local agents run in the environment-client process. The policy server loads a lightweight adapter; it does not run a learned action model. `deploy.py` reads official observations, uses rig-constant camera calibration, and sends actions through `take_action`. The evaluator owns reset and scoring. If the agent finishes early, the adapter holds the arms until the evaluator ends the episode.

For a CPU transport check using the official XPolicyLab debug client, keep the normal RoboDojo layout: the policy is under `XPolicyLab/policy/KnowinAgent/`, and `env_cfg/arx_x5.yml` is beside the `XPolicyLab/` directory. `XPOLICYLAB_ROOT` can locate an external checkout but does not register an arbitrary policy directory; copy or link this policy into that checkout first.

```bash
EVAL_ENV_TYPE=debug bash eval.sh RoboDojo stack_bowls no-checkpoint arx_x5 joint 0 0 0 \
  <policy_python_or_env> <client_venv_or_conda_env>
DEBUG_OBS_ENCODED=1 EVAL_ENV_TYPE=debug bash eval.sh RoboDojo stack_bowls no-checkpoint arx_x5 joint 0 0 0 \
  <policy_python_or_env> <client_venv_or_conda_env>
```

If the shell inherits an HTTP/SOCKS proxy, add `NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1` to the evaluation command so the local websocket connection bypasses it. This is a per-command setting.

Debug validates knowledge, assembly, raw/encoded observations, a client/server round trip and legal hold actions. It starts neither Codex nor perception services. `KNOWIN_AGENT_DRY_RUN=1` is rejected outside debug. Debug results are not RoboDojo scores.

## Model Assets

Paths below are relative to the package root: this directory in an exported bundle, or the repository root in development. The adapter locates both layouts from its own file path.

- `knowledge/<task>/`: one task skill (`SKILL.md` and `skill.py`), with per-file manifests and `knowledge/index.json` covering 54 task variants.
- `knowin_agent/library/shared/`: one unversioned shared library, copied read-only into each episode workspace. `shared_manifest.json` records its content hashes.
- `knowin_agent/skills/builtin.py` and `knowin_agent/program/library/`: built-in framework helpers, including basic manipulation and pouring.
- `knowin_agent/assets/robodojo/`: scoring notes, checksum-pinned task recipes and task-source references supplied to the agent.
- `knowin_agent/backends/robodojo/rig_constants.json`: camera and robot rig constants.

`ckpt_name=no-checkpoint` means there is no trained action-network checkpoint. Frozen knowledge, model API access, the simulator, and separately installed perception services and weights are still required for simulation.

## Configuration

`test_config.json` fixes the shipped evaluation configuration: `gpt-6-astra`, `xhigh`, constant calibration, service depth, the packaged shared library, at most 100 accepted program executions and a 5,400-second agent wall limit. The official evaluator's action and episode limits also apply. Use one environment per client (`eval_batch: false`).

| Variable | Purpose |
| --- | --- |
| `KNOWIN_AGENT_MODEL`, `KNOWIN_AGENT_EFFORT` | Explicit model/effort overrides; record changes when comparing results |
| `KNOWIN_AGENT_PYTHON` | Interpreter for the agent's MCP bridge |
| `KNOWIN_AGENT_CODEX_BIN`, `KNOWIN_AGENT_CODEX_HOME` | Codex executable and authentication/configuration source |
| `KNOWIN_AGENT_SAM3_URL`, `KNOWIN_AGENT_DEPTH_URL` | Perception endpoints; defaults `http://127.0.0.1:8035` and `http://127.0.0.1:8034` |
| `KNOWIN_AGENT_START_SERVICES` | `0` uses externally managed services |
| `KNOWIN_AGENT_KNOWLEDGE_DIR` | Direct frozen-directory override for the selected task; absent means the shipped `knowledge/<task>` |
| `XPOLICYLAB_ROOT` | Optional external XPolicyLab checkout for adapter launch scripts |
| `KNOWIN_AGENT_TRACE_DIR` | Trace output root; keep outputs outside the policy source |
| `KNOWIN_AGENT_VIDEO_STRIDE` | Optional per-program frame recording; `0` disables it |
| `KNOWIN_AGENT_AGENT_ISOLATION` | Optional path to a JSON file configuring containerised agent sessions (see below) |
| `KNOWIN_AGENT_AGENT_SANDBOX` | Optional local Codex sandbox override |

Example JSON file for `KNOWIN_AGENT_AGENT_ISOLATION` (`upstream_proxy` is optional; omit it for direct outbound HTTPS through the model allow-list proxy):

```json
{
  "kind": "docker",
  "image": "python:3.11-slim",
  "codex_vendor": "/path/to/codex-vendor",
  "network": "knowin_agent-agent",
  "cpus": 4,
  "memory_mb": 8192
}
```

## Notes

[Architecture](https://github.com/Robo-Harness/KnowinAgent-for-RoboDojo/blob/main/docs/architecture.md) describes the runtime, knowledge and evaluator boundaries. [Training](https://github.com/Robo-Harness/KnowinAgent-for-RoboDojo/blob/main/docs/training.md) explains practice and review. CPU checks run in the development repository with `python3 -m pytest -q tests`; they do not establish simulator success or benchmark performance.

Publish results and videos separately from the policy source, with the exact source revision and knowledge hashes.
