<h1 align="center">KnowinAgent-for-RoboDojo</h1>

<p align="center"><b>KnowinAgent-Uni Lite: one task-agnostic coding-agent harness for all RoboDojo bimanual tasks</b></p>

<p align="center">
  <a href="https://robo-harness.github.io/KnowinAgent-for-RoboDojo/"><img src="https://img.shields.io/badge/Project-Page-8c6b45?style=flat-square" height="20" alt="Project Page"></a>
  <a href="https://arxiv.org/abs/2612.01893"><img src="https://img.shields.io/badge/arXiv-2612.01893-b31b1b?style=flat-square&logo=arxiv&logoColor=white" height="20" alt="Technical Report (arXiv:2612.01893)"></a>
  <a href="https://github.com/XPolicyLab/XPolicyLab/pull/222"><img src="https://img.shields.io/badge/XPolicyLab-PR%20%23222-24292f?style=flat-square&logo=github" height="20" alt="XPolicyLab PR #222"></a>
  <a href="https://robodojo-benchmark.com/leaderboard"><img src="https://img.shields.io/badge/RoboDojo-Leaderboard-2f6f4e?style=flat-square" height="20" alt="RoboDojo Leaderboard"></a>
</p>

## News

- **[2026-12-17]** **KnowinAgent-Uni Lite** is on the official [RoboDojo-Agent leaderboard](https://robodojo-benchmark.com/leaderboard) (Separate mode, rule-conforming entries, Open excluded): **first by success rate (83.69%)** and second by average score (85.45). Rollout videos for every evaluated task are on the [official rollout page](https://robodojo-benchmark.com/leaderboard/rollouts/KnowinAgent?bench=sim).
- **[2026-12-14]** The evaluated system was submitted to XPolicyLab as [PR #222](https://github.com/XPolicyLab/XPolicyLab/pull/222). The `policy/KnowinAgent/` tree on this branch is byte-identical to that PR (see [Provenance](#provenance)).
- **[2026-12]** The earlier RSI version (frozen per-task skills, self-evaluated 87.60 on 54 task variants) and its [technical report](https://arxiv.org/abs/2612.01893) remain available on the [`rsi`](https://github.com/Robo-Harness/KnowinAgent-for-RoboDojo/tree/rsi) branch.

## Versions

| Branch | System | What changes between tasks | Reported result |
|---|---|---|---|
| `main`, [`uni-lite`](https://github.com/Robo-Harness/KnowinAgent-for-RoboDojo/tree/uni-lite) | **KnowinAgent-Uni Lite** (`knowin-agent` 1.0.0), as evaluated by RoboDojo | Only the official Detail Description and, optionally, the official preview videos of that task | Official: 85.45 / 83.69% SR (34 tasks × 50 episodes = 1,700 episodes) |
| [`rsi`](https://github.com/Robo-Harness/KnowinAgent-for-RoboDojo/tree/rsi) | KnowinAgent-for-RoboDojo, RSI version | A frozen skill per task variant (`knowledge/<task>/`), learned in practice episodes | Team self-evaluation: 87.60 on 54 task variants (5 episodes each); not an official result |

The two versions differ in what the agent may carry into an episode. The RSI version practises a task, reviews the attempts and freezes a task skill that is loaded at test time. Uni Lite carries no task-specific prompt, memory, skill or code: every task runs the same prompts, SDK and configuration, and anything task-specific the agent writes during an episode is discarded when the episode ends. Uni Lite was built for the Agent Track rules published on 2026-11-14.

## Official results

RoboDojo-Agent leaderboard, Seed 3, 34 tasks × 50 episodes = 1,700 episodes. Each of the 12 Generalization tasks splits its 50 episodes into 25 standard and 25 randomized cluttered (`_random`) layouts, so the evaluation covers 46 task configurations. The average is the equal-weight mean of the four dimensions; Open is not part of the Agent Track average.

| Dimension | Tasks | Score | SR (%) |
|---|:-:|:-:|:-:|
| Generalization | 12 (× standard + random) | 81.84 | 79.33 |
| Precision | 8 | 82.01 | 81.00 |
| Long-Horizon | 8 | 86.76 | 83.75 |
| Memory | 6 | 91.17 | 90.67 |
| **Average (w/o Open)** | **34** | **85.45** | **83.69** |

Among rule-conforming Agent entries on 2026-12-17, Uni Lite has the highest success rate overall and in Generalization, Precision and Long-Horizon; HERON-WorldRUA (SCALABOT) leads on average score (85.87) and Memory.

On the 12 Generalization tasks, the standard layouts score 81.60 (79.00% SR) and the randomized cluttered layouts 82.08 (79.67% SR). We did not observe an overall drop under clutter in this evaluation.

<details>
<summary><b>Per-task official results (Seed 3, 50 episodes per task; Generalization tasks combine 25 standard and 25 randomized episodes)</b></summary>

| Task | Dimension | SR (%) | Score |
|---|---|:-:|:-:|
| `arrange_largest_number` | Generalization | 94.00 | 95.30 |
| `fold_clothes` | Generalization | 80.00 | 83.20 |
| `hang_mugs` | Generalization | 96.00 | 96.80 |
| `make_toast` | Generalization | 76.00 | 79.50 |
| `pack_objects_into_box` | Generalization | 40.00 | 51.40 |
| `pour_liquid_into_cup` | Generalization | 90.00 | 90.00 |
| `push_T` | Generalization | 96.00 | 96.00 |
| `sort_nesting_dolls_by_size` | Generalization | 90.00 | 90.00 |
| `stack_blocks` | Generalization | 98.00 | 98.30 |
| `stack_bowls` | Generalization | 88.00 | 89.20 |
| `store_laptop_and_headphones` | Generalization | 56.00 | 64.40 |
| `sweep_blocks` | Generalization | 48.00 | 48.00 |
| `build_tower` | Precision | 88.00 | 89.40 |
| `deposit_coin` | Precision | 98.00 | 98.40 |
| `fasten_screws` | Precision | 100.00 | 100.00 |
| `insert_key` | Precision | 58.00 | 64.30 |
| `insert_tubes` | Precision | 100.00 | 100.00 |
| `play_Xylophone` | Precision | 10.00 | 10.00 |
| `plug_in_charger` | Precision | 98.00 | 98.00 |
| `pour_balls_into_vase` | Precision | 96.00 | 96.00 |
| `classify_objects` | Long-Horizon | 98.00 | 98.30 |
| `fill_egg_holder` | Long-Horizon | 12.00 | 23.10 |
| `fill_pen_holder` | Long-Horizon | 94.00 | 97.40 |
| `make_kong` | Long-Horizon | 82.00 | 82.00 |
| `organize_table` | Long-Horizon | 92.00 | 97.50 |
| `play_stacking_toy` | Long-Horizon | 92.00 | 95.80 |
| `play_tic_tac_toe` | Long-Horizon | 100.00 | 100.00 |
| `put_bottles_into_dustbin` | Long-Horizon | 100.00 | 100.00 |
| `cover_blocks` | Memory | 58.00 | 60.10 |
| `imitate_sorting_sequence` | Memory | 90.00 | 90.90 |
| `match_and_pick_from_conveyor` | Memory | 100.00 | 100.00 |
| `press_by_number` | Memory | 100.00 | 100.00 |
| `swap_T` | Memory | 100.00 | 100.00 |
| `swap_blocks` | Memory | 96.00 | 96.00 |

Generalization rows average the standard and `_random` variants (25 + 25 episodes in the official summary).

</details>

## How it works

Each episode starts a fresh Codex CLI agent (`gpt-6.3-astra`, reasoning `xhigh`) in a read-only Docker container. The agent sees the three RGB cameras, proprioception and the task's official detailed instruction, and acts by writing short Python programs against a general robotics SDK. The host executes those programs, converts end-effector targets to ARX X5 joint commands through inverse kinematics and streams 1-step action chunks to the evaluator over the standard XPolicyLab WebSocket RPC.

- **Measure before moving.** Multi-view stereo triangulation, URDF self-occlusion filtering and support-plane calibration turn RGB pixels into metric 3D targets. Unmodified MoGe-3 depth and SAM 3 segmentation run as two local services.
- **Check every contact.** Motion calls return structured receipts (`contact_stopped`, `blocked`, lag vectors, resistance axis) and the SDK offers guarded insertion, dither insertion, supported release and dual-arm synchronized motion, so the program can tell a seated part from a stalled one.
- **Learn the task inside the episode.** When official preview videos from the Hugging Face dataset `RoboDojo-Benchmark/RoboDojo` are supplied, the agent can inspect them at test time and write an episode-local helper (`synthesize_episode_skill`). The helper is logged and deleted at episode exit; no trajectory or state file is read, and nothing carries over to the next episode.
- **Verify before finishing.** Before ending, the agent compares live views with the preview's final frame and re-checks every clause of the instruction. An independent visual critic (same model, no tools, at most two calls) may review the final scene.

Details: [Architecture](policy/KnowinAgent/docs/architecture.md) · [Perception services](policy/KnowinAgent/docs/perception-services.md) · [Reproduction](policy/KnowinAgent/docs/reproduction.md) · [Development log](policy/KnowinAgent/docs/development.md).

## Getting started

The repository mirrors the XPolicyLab layout; everything the policy needs is under `policy/KnowinAgent/`.

```bash
git clone https://github.com/Robo-Harness/KnowinAgent-for-RoboDojo.git
cp -r KnowinAgent-for-RoboDojo/policy/KnowinAgent /path/to/RoboDojo/XPolicyLab/policy/
cd /path/to/RoboDojo/XPolicyLab/policy/KnowinAgent

# Offline wiring check: no simulator, perception services or model calls
EVAL_ENV_TYPE=debug bash eval.sh RoboDojo stack_bowls none arx_x5 joint 0 0 0 <policy_env> <eval_env>
```

Installation, perception checkpoints (pinned by revision and SHA-256), the model gateway, all environment variables and the full evaluation procedure are in the [policy README](policy/KnowinAgent/README.md).

Offline tests (no simulator, Docker, services or model calls):

```bash
cd policy/KnowinAgent/runtime
python -m pip install -e ".[dev,vision]"
pytest -q
```

## Provenance

The evaluated system is the head of [XPolicyLab PR #222](https://github.com/XPolicyLab/XPolicyLab/pull/222), commit `36d2df5d630cec7a31cff15da0ed0a3ef0d18b33`. Its `policy/KnowinAgent` tree has the same git tree hash as `policy/KnowinAgent` on this branch:

```bash
git rev-parse HEAD:policy/KnowinAgent   # bad650e1ce35b407cd1636400393b9e16651e187
```

The official leaderboard does not publish the commit that the evaluator ran, so this records the submitted code rather than a server-side receipt.

## Scope

Official results are published on the [RoboDojo leaderboard](https://robodojo-benchmark.com/leaderboard). The model is a provider-side alias without a dated snapshot, and the agent is not deterministic, so repeated runs of the same layout can end differently; compare averages over many episodes and report the model, reasoning effort and any configuration override. Perception weights are unmodified public checkpoints, and no network was trained or fine-tuned.

## Citation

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

Apache License 2.0 (see [`LICENSE`](LICENSE)), Copyright 2026 Robo-Harness.
