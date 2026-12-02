<h1 align="center">KnowinAgent-for-RoboDojo</h1>

<p align="center"><b>An Evolvable, Cost-Efficient, and General Embodied Agent Framework for Complex Bimanual Tasks</b></p>

<p align="center">
  <a href="https://robo-harness.github.io/KnowinAgent-for-RoboDojo/"><img src="https://img.shields.io/badge/Project-Page-8c6b45?style=flat-square" height="20" alt="Project Page"></a>
  <a href="https://arxiv.org/abs/2612.01893"><img src="https://img.shields.io/badge/arXiv-2612.01893-b31b1b?style=flat-square&logo=arxiv&logoColor=white" height="20" alt="Technical Report (arXiv:2612.01893)"></a>
  <a href="https://mp.weixin.qq.com/s/OgsTSof7kqf3Djybpbvg9Q"><img src="https://img.shields.io/badge/WeChat-Article-07C160?style=flat-square&logo=wechat&logoColor=white" height="20" alt="WeChat Article"></a>
</p>

<p align="center">
  <a href="https://robo-harness.github.io/KnowinAgent-for-RoboDojo/"><img src="docs/assets/teaser.gif" width="100%" alt="Test rollouts on eight RoboDojo tasks"></a>
  <br><sub>Test-time rollouts on eight RoboDojo tasks: frozen knowledge, no score feedback, a single attempt per episode.</sub>
</p>

## News

- **[2026-12]** The [technical report](https://arxiv.org/abs/2612.01893) (*KnowinAgent-for-RoboDojo Technical Report*) is now available on arXiv.
- **[2026-12]** Real-world dual-arm deployment videos and closed-loop diagnostics (`arrange_largest_number`, `insert_tubes`) are live on the [project page](https://robo-harness.github.io/KnowinAgent-for-RoboDojo/realworld.html).
- **[2026-11]** The [project page](https://robo-harness.github.io/KnowinAgent-for-RoboDojo/) is updated with the leaderboard comparison, per-task results and all 270 test rollouts.

## Overview

A language model can already write a program that makes a robot pour water. At execution time the cup may have moved, the gripper may block the view, and the robot still has to set the container down within a limited number of steps. The same model, paired with different execution systems, can differ several-fold in task score.

KnowinAgent-for-RoboDojo brings the methods KnowinAgent has accumulated in agent engineering to bimanual robot simulation. The model organizes observation and action as short programs; the system constrains each plan by the motion range the arms can reach and the remaining step budget, and checks the result after every key action. During practice, what works, and when to stop or retry, is saved together with its execution evidence for the next task.

### Highlights

- **87.60 overall score** in the team's self-evaluation of **270 episodes** covering all **42 tasks and 54 task variants** of RoboDojo, with an overall success rate of **82.83%**.
- **100 in all 5 test episodes** on **39** task variants.
- **13.40 points above** Q0-Preview (74.20), the top entry on the public RoboDojo leaderboard. The official reference system built on the **same base model** scores **28.97**.
- A base model needs the right harness to show what it can do: a strong agent system makes the most of the base model and lifts its performance on concrete robot tasks.

<p align="center"><img src="docs/assets/performance.svg" width="100%" alt="Overall score and five-dimension profile"></p>

> KnowinAgent-for-RoboDojo is self-evaluated by the team with a closed-source commercial model (`gpt-6-astra`, `xhigh` reasoning), 5 test episodes per task variant. Public leaderboard results are taken from the snapshot of November 6, 2026. These are not official RoboDojo results.
>
> **Evaluation setting disclosure:** The shipped evaluation profile (`xpolicylab/KnowinAgent/test_config.json`, `profile: "full"`) uses RGB-only observations with rig-constant calibration, frozen per-task skills (`knowledge/<task>/`), the fine-tuned MoGe-2 depth model (`dan-knowin/MoGe2_manipulation_v0.1`), and supplied task briefs including official task-source references (`knowledge.task_source = true`). A stricter `clean-submission` profile (with `knowledge.task_source = false` and `knowledge.object_models = false`) is also included in `knowin_agent/experiments/profiles/clean-submission.json`.

## How it works

<p align="center"><img src="docs/assets/overview.png" width="100%" alt="KnowinAgent-for-RoboDojo overview"></p>

A task-level agent and a local interaction agent divide the work, coordinating overall planning with fine adjustment. Active observation is part of the action flow, so evidence from the scene keeps informing decisions. Execution records and review turn effective methods into reusable skills. Perception services and the runtime provide measurement, execution feedback and budget constraints that keep the system running.

- **(a) Testing.** The task agent generates code from the task brief, the read-only shared library and the frozen task skill. Programs run in a Python sandbox against the robot runtime, which drives the simulator and queries the perception services (SAM 3, MoGe-2). The local agent handles motion and observation within agreed bounds.
- **(b) Evolving.** Practice runs use the same execution flow with the task skill writable. A review step turns the skill and run records into the frozen task skill used at test time; the shared library stays read-only.

Five core techniques form a complete loop from perception and decision-making to execution and evolution:

| | Technique | What it does | Outcome |
|:-:|---|---|---|
| 1 | **Embodied Experience Self-Evolution** | Distils transferable skills from interaction trajectories and constrains every knowledge update with execution evidence. | Median **2** evolving episodes · **11/12** random layouts reused |
| 2 | **Active Perception with Metacognitive Decision-Making** | Task demands drive viewpoint selection, with hierarchical judgement between action-level correction and plan-level replanning. | **Millimetre** offsets corrected on the spot |
| 3 | **Metric-Grade Spatial Perception** | Learned priors and multi-view geometric constraints are solved jointly and verified by reprojection consistency. | Median error **8.3 mm** head camera · **0.4 mm** wrist |
| 4 | **Budget-Constrained Long-Horizon Planning** | Makes the physical interaction budget an explicit part of planning, with bimanual parallel scheduling. | **Every step** leaves room to finish the task |
| 5 | **Counterfactual Review and Pre-Commit Verification** | Moves post-hoc corrections forward into pre-execution predictions before irreversible actions. | Pouring: **5/5** test episodes succeeded on both layouts |

## Results

### Leaderboard comparison

Scores use the official RoboDojo five-dimension formula; Generalization averages the standard and randomized layouts.

| Method | Overall | Generalization | Precision | Long-Horizon | Memory | Open |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| **KnowinAgent-for-RoboDojo** | **87.60** | **85.8** | **85.4** | **85.6** | **100.0** | **81.3** |
| Q0-Preview | 74.20 | 64.0 | 65.3 | 69.8 | 93.7 | 78.2 |
| GO-3 Nano Preview | 61.90 | 36.5 | 78.7 | 68.2 | 64.5 | 61.7 |
| PyRUA-Lean | 55.26 | 48.3 | 44.8 | 54.3 | 68.4 | 60.6 |
| HexaShell-Preview | 53.18 | 39.2 | 41.3 | 42.9 | 84.5 | 58.0 |
| WorldScape-R²SI | 46.58 | 43.0 | 23.5 | 51.5 | 65.8 | 49.2 |
| EmbodiedEvo | 45.08 | 35.2 | 25.2 | 33.8 | 79.4 | 51.8 |
| GPT-6-Astra (same base model) | 28.97 | 33.4 | 12.7 | 21.5 | 43.0 | 34.4 |

### Evolving efficiency

<p align="center"><img src="docs/assets/evolving.svg" width="70%" alt="Task variants by evolving episodes"></p>

Most task variants are mastered within two evolving episodes, and 11 of the 12 randomized-layout variants reuse the standard-layout knowledge with no additional evolving.

<details>
<summary><b>Per-task results (54 task variants)</b></summary>

| Task variant | Dimension | Evolving eps. | KnowinAgent-for-RoboDojo | Best published | Δ |
|---|---|:-:|:-:|---|:-:|
| `arrange_largest_number` | Generalization | 4 | 100.0 | 89.4 (Q0-Preview) | +10.6 |
| `arrange_largest_number_random` | Generalization | 0 (reuses standard) | 100.0 | 93.4 (Q0-Preview) | +6.6 |
| `fold_clothes` | Generalization | 2 | 100.0 | 88.3 (OpenWAM-α) | +11.7 |
| `fold_clothes_random` | Generalization | 0 (reuses standard) | 100.0 | 90.4 (EmbodiedEvo) | +9.6 |
| `hang_mugs` | Generalization | 4 | 88.0 | 74.2 (VPP2) | +13.8 |
| `hang_mugs_random` | Generalization | 0 (reuses standard) | 42.0 | 42.2 (Q0-Preview) | -0.2 |
| `make_toast` | Generalization | 4 | 100.0 | 62.0 (VPP2) | +38.0 |
| `make_toast_random` | Generalization | 0 (reuses standard) | 100.0 | 38.0 (VPP2) | +62.0 |
| `pack_objects_into_box` | Generalization | 1 | 42.0 | 52.8 (PyRUA-Lean) | -10.8 |
| `pack_objects_into_box_random` | Generalization | 0 (reuses standard) | 54.0 | 43.3 (Simate-beta) | +10.7 |
| `pour_liquid_into_cup` | Generalization | 2 | 100.0 | 73.3 (Rex-M1 Preview) | +26.7 |
| `pour_liquid_into_cup_random` | Generalization | 0 (reuses standard) | 100.0 | 88.0 (Q0-Preview) | +12.0 |
| `push_T` | Generalization | 2 | 100.0 | 100.0 (Q0-Preview) | +0.0 |
| `push_T_random` | Generalization | 0 (reuses standard) | 100.0 | 100.0 (Q0-Preview) | +0.0 |
| `sort_nesting_dolls_by_size` | Generalization | 2 | 100.0 | 92.0 (Q0-Preview) | +8.0 |
| `sort_nesting_dolls_by_size_random` | Generalization | 0 (reuses standard) | 100.0 | 76.0 (Q0-Preview) | +24.0 |
| `stack_blocks` | Generalization | 2 | 100.0 | 100.0 (Q0-Preview) | +0.0 |
| `stack_blocks_random` | Generalization | 0 (reuses standard) | 100.0 | 100.0 (Q0-Preview) | +0.0 |
| `stack_bowls` | Generalization | 4 | 100.0 | 93.2 (GO-3 Nano Preview) | +6.8 |
| `stack_bowls_random` | Generalization | 4 | 100.0 | 92.6 (Q0-Preview) | +7.4 |
| `store_laptop_and_headphones` | Generalization | 6 | 16.0 | 57.1 (VPP2) | -41.1 |
| `store_laptop_and_headphones_random` | Generalization | 0 (reuses standard) | 16.0 | 59.2 (Simate-beta) | -43.2 |
| `sweep_blocks` | Generalization | 2 | 100.0 | 20.0 (VPP2) | +80.0 |
| `sweep_blocks_random` | Generalization | 0 (reuses standard) | 100.0 | 28.0 (Q0-Preview) | +72.0 |
| `build_tower` | Precision | 2 | 100.0 | 100.0 (GO-3 Nano Preview) | +0.0 |
| `deposit_coin` | Precision | 2 | 68.0 | 54.0 (GO-3 Nano Preview) | +14.0 |
| `fasten_screws` | Precision | 2 | 100.0 | 96.4 (GO-3 Nano Preview) | +3.6 |
| `insert_key` | Precision | 6 | 15.0 | 41.6 (GO-3 Nano Preview) | -26.6 |
| `insert_tubes` | Precision | 2 | 100.0 | 95.2 (GO-3 Nano Preview) | +4.8 |
| `play_Xylophone` | Precision | 4 | 100.0 | 100.0 (Q0-Preview) | +0.0 |
| `plug_in_charger` | Precision | 4 | 100.0 | 70.0 (GO-3 Nano Preview) | +30.0 |
| `pour_balls_into_vase` | Precision | 4 | 100.0 | 80.0 (Q0-Preview) | +20.0 |
| `classify_objects` | Long-Horizon | 6 | 100.0 | 97.1 (PyRUA-Lean) | +2.9 |
| `fill_egg_holder` | Long-Horizon | 4 | 28.0 | 21.2 (PyRUA-Lean) | +6.8 |
| `fill_pen_holder` | Long-Horizon | 6 | 85.0 | 67.8 (Q0-Preview) | +17.2 |
| `make_kong` | Long-Horizon | 6 | 100.0 | 100.0 (GO-3 Nano Preview) | +0.0 |
| `organize_table` | Long-Horizon | 6 | 80.0 | 79.0 (Q0-Preview) | +1.0 |
| `play_stacking_toy` | Long-Horizon | 6 | 92.0 | 80.4 (Q0-Preview) | +11.6 |
| `play_tic_tac_toe` | Long-Horizon | 2 | 100.0 | 100.0 (GO-3 Nano Preview) | +0.0 |
| `put_bottles_into_dustbin` | Long-Horizon | 6 | 100.0 | 100.0 (Simate-beta) | +0.0 |
| `cover_blocks` | Memory | 2 | 100.0 | 100.0 (VPP2) | +0.0 |
| `imitate_sorting_sequence` | Memory | 2 | 100.0 | 96.1 (Q0-Preview) | +3.9 |
| `match_and_pick_from_conveyor` | Memory | 2 | 100.0 | 86.0 (VPP2) | +14.0 |
| `press_by_number` | Memory | 4 | 100.0 | 100.0 (GO-3 Nano Preview) | +0.0 |
| `swap_T` | Memory | 2 | 100.0 | 100.0 (Q0-Preview) | +0.0 |
| `swap_blocks` | Memory | 2 | 100.0 | 90.0 (Q0-Preview) | +10.0 |
| `align_blocks` | Open | 2 | 100.0 | 98.0 (EmbodiedEvo) | +2.0 |
| `classify_objects_by_language` | Open | 2 | 100.0 | 94.6 (PyRUA-Lean) | +5.4 |
| `general_pickup` | Open | 2 | 100.0 | 92.0 (Q0-Preview) | +8.0 |
| `pick_from_conveyor_by_image` | Open | 2 | 40.0 | 70.0 (Q0-Preview) | -30.0 |
| `pour_by_language` | Open | 6 | 90.0 | 100.0 (GO-3 Nano Preview) | -10.0 |
| `solve_equation` | Open | 2 | 100.0 | 100.0 (Q0-Preview) | +0.0 |
| `stack_blocks_by_language` | Open | 2 | 100.0 | 100.0 (PyRUA-Lean) | +0.0 |
| `store_tools_in_toolbox` | Open | 4 | 20.0 | 51.5 (GO-3 Nano Preview) | -31.5 |

Best published is the maximum over the methods with public per-task scores on the leaderboard snapshot.

</details>

### Rollouts

Head-camera recordings of all 270 test episodes are on the [project page](https://robo-harness.github.io/KnowinAgent-for-RoboDojo/showcase.html). Click a task to watch it.

<table>
  <tr>
    <td align="center"><a href="https://robo-harness.github.io/KnowinAgent-for-RoboDojo/showcase.html#task=fold_clothes&ep=1"><img src="docs/assets/rollouts/fold_clothes.jpg" width="200" alt="fold_clothes"></a><br><sub><code>fold_clothes</code></sub></td>
    <td align="center"><a href="https://robo-harness.github.io/KnowinAgent-for-RoboDojo/showcase.html#task=pour_liquid_into_cup&ep=1"><img src="docs/assets/rollouts/pour_liquid_into_cup.jpg" width="200" alt="pour_liquid_into_cup"></a><br><sub><code>pour_liquid_into_cup</code></sub></td>
    <td align="center"><a href="https://robo-harness.github.io/KnowinAgent-for-RoboDojo/showcase.html#task=pour_balls_into_vase&ep=5"><img src="docs/assets/rollouts/pour_balls_into_vase.jpg" width="200" alt="pour_balls_into_vase"></a><br><sub><code>pour_balls_into_vase</code></sub></td>
    <td align="center"><a href="https://robo-harness.github.io/KnowinAgent-for-RoboDojo/showcase.html#task=fasten_screws&ep=1"><img src="docs/assets/rollouts/fasten_screws.jpg" width="200" alt="fasten_screws"></a><br><sub><code>fasten_screws</code></sub></td>
  </tr>
  <tr>
    <td align="center"><a href="https://robo-harness.github.io/KnowinAgent-for-RoboDojo/showcase.html#task=build_tower&ep=3"><img src="docs/assets/rollouts/build_tower.jpg" width="200" alt="build_tower"></a><br><sub><code>build_tower</code></sub></td>
    <td align="center"><a href="https://robo-harness.github.io/KnowinAgent-for-RoboDojo/showcase.html#task=play_Xylophone&ep=1"><img src="docs/assets/rollouts/play_Xylophone.jpg" width="200" alt="play_Xylophone"></a><br><sub><code>play_Xylophone</code></sub></td>
    <td align="center"><a href="https://robo-harness.github.io/KnowinAgent-for-RoboDojo/showcase.html#task=make_toast&ep=1"><img src="docs/assets/rollouts/make_toast.jpg" width="200" alt="make_toast"></a><br><sub><code>make_toast</code></sub></td>
    <td align="center"><a href="https://robo-harness.github.io/KnowinAgent-for-RoboDojo/showcase.html#task=organize_table&ep=4"><img src="docs/assets/rollouts/organize_table.jpg" width="200" alt="organize_table"></a><br><sub><code>organize_table</code></sub></td>
  </tr>
</table>

### Real-world deployment

We deploy KnowinAgent-for-RoboDojo on physical counterparts of two RoboDojo tasks (`arrange_largest_number` and `insert_tubes`) on a dual-arm AgileX Piper tabletop station with two calibrated fixed cameras and two wrist RGB cameras. Both runs synthesize executable programs online from live metric perception with zero demonstrations and no mid-episode resets. Click either preview for the full annotated 720p video and closed-loop diagnostics on the [project page](https://robo-harness.github.io/KnowinAgent-for-RoboDojo/realworld.html).

<table>
  <tr>
    <td align="center" width="50%"><a href="https://robo-harness.github.io/KnowinAgent-for-RoboDojo/realworld.html#arrange_largest_number"><img src="docs/assets/realworld/arrange_largest_number.gif" width="100%" alt="Real-world arrange_largest_number rollout"></a><br><sub><code>arrange_largest_number</code> (8, 9, 5 → 985) · click for full video</sub></td>
    <td align="center" width="50%"><a href="https://robo-harness.github.io/KnowinAgent-for-RoboDojo/realworld.html#insert_tubes"><img src="docs/assets/realworld/insert_tubes.gif" width="100%" alt="Real-world insert_tubes rollout"></a><br><sub><code>insert_tubes</code> (transparent test tube) · click for full video</sub></td>
  </tr>
</table>

## Getting started

### Quickstart (CPU / Mock, no GPU required)

You can install the package, run the 470+ CPU unit tests, and walk through the dual-arm runtime, perception interface, and program sandbox without Isaac Sim, GPUs, or model API keys:

```bash
git clone https://github.com/Robo-Harness/KnowinAgent-for-RoboDojo.git
cd KnowinAgent-for-RoboDojo
python3 -m pip install -e ".[dev]"
python3 -m pytest -q tests

# Model-free dual-arm runtime smoke test on the built-in mock world
printf '{"backend":{"kind":"mock"},"perception":{"depth":"none"},"video_stride":0}\n' > /tmp/mock_smoke.json
knowin-agent smoke --config /tmp/mock_smoke.json --run-dir /tmp/knowin-smoke
```

### Full RoboDojo evaluation walkthrough

This walkthrough installs the simulator, starts the perception services, checks the installation and reproduces the evaluation. Evolving new task knowledge is covered at the end.

### Tested environment

| Component | Version |
|---|---|
| Machine | Linux, NVIDIA L20 48 GB GPUs (driver 535.154.05) |
| Simulator | [RoboDojo](https://github.com/RoboDojo-Benchmark/RoboDojo) with Python 3.11, Isaac Sim 5.1.0, Isaac Lab 2.3 and torch 2.7.0+cu128 |
| Policy layer | [XPolicyLab](https://github.com/XPolicyLab/XPolicyLab), as bundled with RoboDojo |
| Agent model | [Codex CLI](https://github.com/openai/codex), logged in; `gpt-6-astra` with `xhigh` reasoning |
| Perception | [SAM 3](https://github.com/facebookresearch/sam3) segmentation and [MoGe2_manipulation_v0.1](https://huggingface.co/dan-knowin/MoGe2_manipulation_v0.1) point maps |

Each episode runs one Isaac Sim process (about 9–14 GB of GPU memory, about one minute to start); the two perception services share one more GPU. We ran 6–8 episodes in parallel on one 8-GPU server, and an episode typically takes around half an hour of wall time.

### 1. Install RoboDojo

Follow the official [installation and download guide](https://robodojo-benchmark.com/doc/usage/install-and-download/) to create the Python 3.11 simulator environment (Isaac Sim 5.1, Isaac Lab 2.3) and download the robot, object and layout assets. XPolicyLab sits inside the RoboDojo checkout; KnowinAgent is installed as one of its policies:

```text
<RoboDojo>/
├── env_cfg/  scripts/  src/  task/
└── XPolicyLab/
    └── policy/KnowinAgent/      ← created in step 2
```

Confirm that the simulator environment works with RoboDojo's own examples before continuing.

### 2. Install KnowinAgent

Export the policy into XPolicyLab and install it into the simulator (client) interpreter, and optionally a separate policy-server interpreter:

```bash
git clone https://github.com/Robo-Harness/KnowinAgent-for-RoboDojo.git
cd KnowinAgent-for-RoboDojo
python3 scripts/export_xpolicylab.py <RoboDojo>/XPolicyLab

cd <RoboDojo>/XPolicyLab/policy/KnowinAgent
bash install.sh /path/to/client/python [/path/to/server/python]
/path/to/client/python -m knowin_agent.cli --help
```

The exported directory is self-contained: adapter, runtime, shared library and the frozen knowledge of all 54 task variants. For development, link `xpolicylab/KnowinAgent` from this checkout to `<RoboDojo>/XPolicyLab/policy/KnowinAgent` instead of exporting.

### 3. Start the perception services

KnowinAgent reads RGB frames only. Two local HTTP services provide object masks and metric depth; run them on one GPU. Ready-to-run reference FastAPI servers are provided under [`services/`](services/README.md), and the full HTTP contract is specified in [Perception services](docs/perception-services.md).

**Segmentation (SAM 3, port 8035).**

1. Install SAM 3 from the [official repository](https://github.com/facebookresearch/sam3) and FastAPI (`pip install fastapi uvicorn python-multipart pillow numpy`), and obtain its checkpoint (access is granted on Hugging Face).
2. Start the bundled reference server exposing `POST /v1/segment` and `GET /docs`:

```bash
CUDA_VISIBLE_DEVICES=0 SAM3_CHECKPOINT=/path/to/sam3.pt \
  python3 services/sam3_server.py
```

**Point map (MoGe-2, port 8034).**

1. Install [MoGe](https://github.com/microsoft/MoGe) and FastAPI (`pip install fastapi uvicorn python-multipart pillow numpy huggingface_hub`).
2. Start the bundled reference server exposing `POST /v1/pointcloud`, which automatically downloads our fine-tuned weights `dan-knowin/MoGe2_manipulation_v0.1` from Hugging Face (or set `MOGE2_CHECKPOINT=/path/to/model.pt` offline):

```bash
CUDA_VISIBLE_DEVICES=0 python3 services/moge2_server.py
```

**Point KnowinAgent at the services.** If they are already running:

```bash
export KNOWIN_AGENT_START_SERVICES=0
export KNOWIN_AGENT_SAM3_URL=http://127.0.0.1:8035
export KNOWIN_AGENT_DEPTH_URL=http://127.0.0.1:8034
```

Alternatively, let evaluation start them: set `KNOWIN_AGENT_SAM3_DIR` to a directory containing `service.py`, `weights/sam3.pt` and a `.venv`, and `KNOWIN_AGENT_DEPTH_DIR` to a project with `scripts/start.sh` and a `.venv`.

**Check both services** with any 640×480 frame:

```bash
curl -s -F image=@frame.png -F text="red block" -F min_score=0.5 -F max_masks=8 \
  http://127.0.0.1:8035/v1/segment | python3 -m json.tool | head
curl -s -F image=@frame.png -F output_dtype=float32 -F compression=none \
  http://127.0.0.1:8034/v1/pointcloud -o points.npy && python3 -c "import numpy as np; print(np.load('points.npy').shape)"
```

The second command should print `(480, 640, 3)`.

### 4. Connect the agent model

```bash
export KNOWIN_AGENT_CODEX_BIN=/path/to/codex
export KNOWIN_AGENT_CODEX_HOME=/path/to/codex-home   # holds the Codex login
```

The shipped `test_config.json` defaults to `gpt-6-astra` with `xhigh` reasoning via Codex CLI (`codex exec --json` + MCP). To run with any other model available in your Codex account, override the model and effort explicitly:

```bash
export KNOWIN_AGENT_MODEL=<your-model-name>
export KNOWIN_AGENT_EFFORT=high
```

> **OpenAI-compatible APIs (without Codex CLI):** Standalone episodes can also run directly against any OpenAI-compatible Chat Completions endpoint via `knowin-agent run --config <config.json> --run-dir <dir>` (see `knowin_agent/episode.py` and `knowin_agent/agents/llm.py`). The official XPolicyLab `eval.sh` adapter uses the Codex CLI MCP host path (`knowin-agent host`).

### 5. Check the installation

Debug mode validates the knowledge, the policy assembly and the client/server round trip without Isaac Sim, the model or the perception services. It is not scored:

```bash
cd <RoboDojo>/XPolicyLab/policy/KnowinAgent
EVAL_ENV_TYPE=debug bash eval.sh RoboDojo stack_bowls no-checkpoint arx_x5 joint 0 0 0 \
  <policy_python_or_env> <client_venv_or_conda_env>
```

### 6. Evaluate

One task variant, on layout bank `0`, with the policy server and the simulator on GPUs `0` and `1`:

```bash
bash eval.sh RoboDojo stack_bowls no-checkpoint arx_x5 joint 0 0 1 \
  <policy_python_or_env> <client_venv_or_conda_env>
```

The arguments after `joint` are the layout bank seed, the policy GPU and the simulator GPU. The evaluator selects the layouts, runs the episodes, and owns resets and scoring; each episode starts a fresh agent with the frozen knowledge of that task. Traces are written under the evaluator's save directory, or to `KNOWIN_AGENT_TRACE_DIR`.

All 54 task variants, one after another (works in both exported bundles and symlinked development checkouts):

```bash
PKG_ROOT="$(python3 _paths.py)"
for task in $(python3 -c "import json; print(' '.join(json.load(open('${PKG_ROOT}/knowledge/index.json'))['tasks']))"); do
  bash eval.sh RoboDojo "$task" no-checkpoint arx_x5 joint 0 0 1 \
    <policy_python_or_env> <client_venv_or_conda_env>
done
```

The overall score follows the official formula: average the task variants within each of the five dimensions, with Generalization weighting the standard and randomized layouts equally, then average the five dimensions. Our reported results use 5 test episodes per task variant on bank-0 layouts. Because the agent is driven by a language model, repeated episodes of the same layout differ, so compare averages over several episodes and report the model, reasoning effort and knowledge used.

### 7. Evolve a task and test it

Evolving runs simulator practice, a review session and freezing in one command. It starts from the packaged shared library and no task-specific experience, unless `--knowledge-from` points to existing knowledge:

```bash
bash train.sh RoboDojo no-checkpoint arx_x5 joint 0 0 \
  --task stack_bowls --out /path/to/evolve-stack_bowls
```

The reviewed task knowledge is written to `<out>/review/frozen/`, with the review report in `<out>/review/REPORT.md`. Test it by pointing evaluation at that directory, for the same task only:

```bash
KNOWIN_AGENT_KNOWLEDGE_DIR=/path/to/evolve-stack_bowls/review/frozen \
  bash eval.sh RoboDojo stack_bowls no-checkpoint arx_x5 joint 0 0 1 \
  <policy_python_or_env> <client_venv_or_conda_env>
```

`bash train.sh --help` lists the practice and review budgets. See [Evolving](docs/training.md) for the output layout and freeze checks, and [Architecture](docs/architecture.md) for the agent and runtime boundaries.

## Repository structure

```text
knowin_agent/            runtime, agents, perception clients and robot model
  library/shared/        cross-task shared library (read-only at test time)
knowledge/<task>/        frozen skill per task variant: SKILL.md + skill.py
services/                reference FastAPI servers for SAM 3 and MoGe-2
xpolicylab/KnowinAgent/  RoboDojo adapter for XPolicyLab
docs/                    guides and README figures
```

## Scope

The shipped configuration uses `gpt-6-astra` with `xhigh` reasoning. Published task knowledge, supplied task-source references and any model or configuration overrides must be disclosed when comparing results. Scores reported above are the team's self-evaluation; official results are published on the [RoboDojo LeaderBoard](https://robodojo-benchmark.com/LeaderBoard). Keep run results and videos outside the source tree.

## Citation

If you find KnowinAgent-for-RoboDojo useful in your research, please cite our technical report:

```bibtex
@misc{zhang2026knowinagentforrobodojo,
  title         = {KnowinAgent-for-RoboDojo Technical Report},
  author        = {Chunyang Zhang and Chenxu Wang and Yehang Zhang and Haojian Huang and Wenqian Li and Dan Qiao and Zhenqiu Zhou and Ruize Gao and Binghui Xie and Peiran Dong and Yingjie Xu and Leyi Wu and Bohan Zhou and Shiyuan Deng and Haozhi Wang and Han Yang and Chunchun Yang and Yangkai Wei and Tianyi Zhang and Kaiwen Zhou and Zexi Li and Yinchuan Li},
  year          = {2026},
  eprint        = {2612.01893},
  archivePrefix = {arXiv},
  primaryClass  = {cs.RO},
  doi           = {10.48550/arXiv.2612.01893},
  url           = {https://arxiv.org/abs/2612.01893}
}
```

## License

KnowinAgent is released under the [Apache License 2.0](LICENSE), Copyright 2026 Robo-Harness. Task recipes in `knowin_agent/assets/robodojo/recipe/` come from [RoboProbe](https://github.com/RoboProbe/RoboProbe) (Apache-2.0); task-source references in `knowin_agent/assets/robodojo/reference/` come from RoboDojo (MIT). Both directories keep their original license files.
