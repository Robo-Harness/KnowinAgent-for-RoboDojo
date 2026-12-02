# Reproducing the evaluation

This guide runs the shipped KnowinAgent (frozen knowledge for 54 RoboDojo task variants) under the official
RoboDojo evaluator. Training new knowledge is described in [Training](training.md).

## Requirements

| Item | Notes |
| --- | --- |
| Linux machine with NVIDIA GPUs | Isaac Sim for the simulator; one GPU for the perception services is enough |
| [RoboDojo](https://robodojo-benchmark.com/) with [XPolicyLab](https://github.com/XPolicyLab/XPolicyLab) | the official evaluator and its client interpreter (Isaac Sim) |
| Python 3.10+ | the RoboDojo client interpreter runs the agent; the policy server can share it |
| [Codex CLI](https://github.com/openai/codex), logged in | model access to `gpt-6-astra` with `xhigh` reasoning effort, the shipped configuration |
| Segmentation service | SAM 3, served as in [Perception services](perception-services.md) |
| Point-map service | MoGe-2 point map, see [Perception services](perception-services.md) |

The agent sees RGB observations, the robot state and the task instruction only. It never reads simulator object
poses, live scores or success flags; the evaluator owns resets and scoring.

## Steps

1. Export the policy into XPolicyLab and install it into the client interpreter:

   ```bash
   git clone https://github.com/Robo-Harness/KnowinAgent-for-RoboDojo.git
   cd KnowinAgent-for-RoboDojo
   python3 scripts/export_xpolicylab.py <RoboDojo>/XPolicyLab
   cd <RoboDojo>/XPolicyLab/policy/KnowinAgent
   bash install.sh /path/to/client/python [/path/to/server/python]
   ```

2. Start the perception services (or point to ones already running):

   ```bash
   export KNOWIN_AGENT_SAM3_DIR=/path/to/sam3-service    # served by services/start_services.sh
   export KNOWIN_AGENT_DEPTH_DIR=/path/to/depth-service
   # or, for services managed elsewhere:
   export KNOWIN_AGENT_START_SERVICES=0
   export KNOWIN_AGENT_SAM3_URL=http://127.0.0.1:8035
   export KNOWIN_AGENT_DEPTH_URL=http://127.0.0.1:8034
   ```

3. Point the agent at Codex:

   ```bash
   export KNOWIN_AGENT_CODEX_BIN=/path/to/codex
   export KNOWIN_AGENT_CODEX_HOME=/path/to/codex-home   # holds the login
   ```

4. Check the installation without a model or perception (not scored):

   ```bash
   EVAL_ENV_TYPE=debug bash eval.sh RoboDojo stack_bowls no-checkpoint arx_x5 joint 0 0 0 \
     <policy_python_or_env> <client_venv_or_conda_env>
   ```

5. Evaluate a task:

   ```bash
   bash eval.sh RoboDojo <task> no-checkpoint arx_x5 joint <seed> <policy_gpu_id> <env_gpu_id> \
     <policy_python_or_env> <client_venv_or_conda_env>
   ```

   The task names are the keys of `knowledge/index.json`. The evaluator chooses the layouts for the bank `seed` and
   runs its episodes; each episode starts a fresh agent with the task's frozen knowledge. Traces go to
   `KNOWIN_AGENT_TRACE_DIR`, by default `knowin_agent/` under the evaluator's save directory.

## What is evaluated

| Setting | Value (`xpolicylab/KnowinAgent/test_config.json`) |
| --- | --- |
| Knowledge | `knowledge/<task>/` (`SKILL.md`, `skill.py`) and the packaged shared library, read-only |
| Model | `gpt-6-astra`, reasoning effort `xhigh` (`KNOWIN_AGENT_MODEL`, `KNOWIN_AGENT_EFFORT` override them) |
| Camera calibration | rig constants: fixed head camera, wrist cameras from the flange pose |
| Depth | the point-map service; the simulator's depth is not used |
| Budgets per episode | 100 counted programs, 150 task decisions, 5,400 s wall clock; the task's native action limit is set by the evaluator |
| Task brief | scoring notes, the task recipe and the official task-source reference |

`KNOWIN_AGENT_KNOWLEDGE_DIR` replaces the shipped knowledge with one frozen directory (for example a training
result) for the matching task only.

## Expected results

The agent is driven by a language model, so repeated episodes of the same task and layout differ: a task can score
100 on one run and lower on the next. Compare averages over several episodes per task, not single episodes, and
report the model, reasoning effort, knowledge and any configuration change with the results. Official results are
published on the [RoboDojo LeaderBoard](https://robodojo-benchmark.com/LeaderBoard). A different model, reasoning
effort or perception service can change results substantially.
