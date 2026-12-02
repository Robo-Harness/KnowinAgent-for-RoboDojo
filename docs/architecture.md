# Architecture

KnowinAgent has a task agent, a local interaction agent and a shared robot runtime. The agent writes short programs, reads current images and receipts, and chooses the next step. Robot control stays in the host process; the Codex processes connect through the `knowin_agent` MCP server.

```mermaid
flowchart TD
    E[Official RoboDojo evaluator] --> D[deploy.py: attach environment]
    D --> H[Episode host and main-thread job queue]
    H <--> T[Task agent]
    T <--> L[Local interaction agent]
    H --> P[Program session and sandbox]
    P --> R[Shared robot runtime]
    R --> O[Official get_obs / take_action]
    R --> S[SAM3 and MoGe-2 services]
    K[Frozen task knowledge and packaged shared library] --> H
```

## Repository and submission layout

`knowin_agent/` contains the runtime and its package resources; `knowledge/` contains the frozen task knowledge. The official entry points live in [`xpolicylab/KnowinAgent/`](../xpolicylab/KnowinAgent/README.md). Its `_paths.py` locates resources from the adapter's resolved file path: two directories above in a development checkout, or beside the adapter in a standalone export. `scripts/export_xpolicylab.py` assembles those tracked source files into `policy/KnowinAgent/` without rewriting runtime or knowledge bytes.

## Agent and runtime

`assembly.py` resolves configuration and assembles the backend, runtime, workspace, program session and tools. `bridge/host.py` owns episode state and starts Codex sessions. Socket threads enqueue work; simulator operations execute on the main thread. Task and local agents reason in sequence, while the runtime can advance both arm motion lanes concurrently.

The task agent plans and delegates bounded local interactions. The local agent shares the runtime and current scene context, with its interaction contract enforced by the host. Programs execute through `program/session.py` and the restricted sandbox; checkpoints, motion budgets and stop conditions return receipts. A returned motion status does not establish grasp retention or task success.

Core functions such as `move_to`, `pick`, `place` and `checkpoint` are preloaded. Before every program the workspace's shared helpers (`shared/<name>.py`) and task skill code (`skill/skill.py`) are loaded too, the task skill last, so no include is needed. The optional built-in include namespace is `knowin_agent:<module>`. The host rejects path escapes, symlinks and unsupported includes. The detailed Agent-facing contracts remain in `program/docs/` and `agents/prompts/`.

## Observations and actions

The official evaluation adapter wraps the evaluator's existing environment. It uses `get_obs`, `take_action`, the native action counter and the episode-end flag. It neither reads live task scores, reward-manager state, simulator object poses or success flags, nor resets or closes the evaluator's environment. If the agent stops early, `hold_until_end` completes the remaining official episode with hold actions.

The evaluation configuration uses RGB observations and rig-constant calibration. Wrist camera pose is computed from the observed flange pose and the fixed flange-to-camera transform. SAM3 supplies masks and MoGe-2 supplies point maps; perception is evidence for planning, not a native success measurement.

XPolicyLab owns transport image decoding through its official `decode_obs_images` utility. The debug adapter exercises raw RGB and encoded observations through the policy server and client. Normal simulator observations arrive directly from the evaluator. The `Image.open` call in `perception/services.py::decode_mask_png` decodes the segmentation service's PNG mask; it is not a trajectory RGB decoder or a colour-channel correction.

## Knowledge

The task brief combines scoring notes, a supplied recipe and the official task-source reference according to the existing switches. Recipes and references are checksum-pinned. The shipped profile includes task-source knowledge; this is supplied knowledge, distinct from the live observations available to the policy.

Each episode stages a workspace:

```text
workspace/
  instruction.md
  skill/           the task skill: practice writable, test read-only
    SKILL.md       §1 Plan, §2 Measurement, §3 Recovery, §4 Functions, §5 Evidence,
                   appendix: shared library proposals
    skill.py       task helpers, loaded before every program
  shared/          packaged shared helpers: always read-only, loaded before every program
  scratch/         temporary working notes
```

Each of the 54 task directories under `knowledge/` contains its own `SKILL.md` and `skill.py` and references the shared library in `knowin_agent/library/shared/` through `shared_library.version = "packaged"`. Test configuration selects it explicitly. `knowledge/index.json` and each task's `manifest.json` record content hashes, and `knowin_agent/library/shared_manifest.json` records the shared library's hashes.

Four helper/skill layers exist with distinct scopes and load order:

| Layer | Path | Scope & mutability | How the agent uses it |
| --- | --- | --- | --- |
| Built-in tool skills | `knowin_agent/skills/builtin.py` | Framework-level reusable skills (read-only) | Invoked via `run_skill` or `SkillLibrary` |
| Built-in program helpers | `knowin_agent/program/library/` | Core manipulation, pouring & closed-loop primitives (read-only) | Preloaded into every program sandbox (`pick`, `place`, `pour`, etc.) |
| Shared cross-task library | `knowin_agent/library/shared/` | Cross-task geometric/perception/transfer helpers (read-only in episodes) | Copied to `workspace/shared/` and preloaded before task code |
| Task-specific skill | `knowledge/<task>/` (`SKILL.md`, `skill.py`) | Per-task plan, evidence and helpers (writable in practice, read-only in test) | Copied to `workspace/skill/` and preloaded last so task code can override helpers |

Training freezes its actual workspace, including the shared-library copy used for that run. Review preserves that copy while merging task knowledge. The package library cannot be overwritten through registry publication. Shared-library curation can use a separately configured external registry; its generated versions belong to training outputs.

## Backends and records

`OfficialRoboDojoBackend` attaches to an evaluation already owned by RoboDojo. `RoboDojoBackend` is the independent practice backend: one process owns one simulator instance and one layout. Its seed encodes `bank * 1_000_000 + ordinal`; this differs from the official evaluation launcher's bank seed. Practice may reset the same scene through native close/reset, and records reset events and cumulative ticks separately from the current attempt's action allowance.

Run directories contain configuration, tool-call receipts, manifests and optional video. Native actions, accepted program executions, model calls and wall time are separate counters. `experiments/` supplies switch resolution, scene partitions, manifest collection and result tables; its labels do not themselves certify official eligibility. Changes to task routing, supplied knowledge or model settings require disclosure when submitting a fixed system for evaluation.

## Debug and validation

`EVAL_ENV_TYPE=debug` activates an adapter-only dry run using XPolicyLab's `TestEnv`, whose interface has `episode_step_limit`, `is_episode_end`, `get_obs` and `take_action`. It does not have the simulator backend's native fields. The adapter validates the frozen task knowledge, builds the host components without model/perception requests, and runs legal hold actions through the official client/server path. Simulation rejects the dry-run flag.

CPU tests cover control contracts, workspace permissions, knowledge hashes, include rules, review orchestration and shared helpers. Debug covers adapter transport. Real practice, simulator task success and official benchmark scores require their own runs and evidence.
