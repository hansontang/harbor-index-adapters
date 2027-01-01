# EnvSimBench Adapter

## Overview

This adapter converts **[EnvSimBench](https://github.com/cookieApril/EnvSimBench)** ([arXiv:2605.07247](https://arxiv.org/abs/2605.07247)) into Harbor tasks. EnvSimBench evaluates an LLM's **Environment Simulation Ability** across 400 executor-verified state-transition samples spanning 167 diverse tool environments.

- **Upstream dataset**: [`Louie-CookieApril/EnvSimBench`](https://huggingface.co/datasets/Louie-CookieApril/EnvSimBench) pinned at commit `58314fba466312c8e192cd55674e7f3c39d06acf` (`Benchmark/9.choice_final_combined-167env.json`, SHA-256 `e2d3bb6261f5a73c203c7a6e6f7e414bc7c0034dea8454d960b036217d267b5a`).
- **Upstream repository**: [`cookieApril/EnvSimBench`](https://github.com/cookieApril/EnvSimBench) (pinned reference commit `efdb7ac4421b42a6b0ca1db69441138426adfbf5`, MIT License).
- **Task count**: 400 tasks (`--split full`), plus a deterministic 10% stratified 40-task parity split (`--split parity`, IDs recorded in `scope-task-ids.txt`).

## What is EnvSimBench?

EnvSimBench formalizes LLM-based environment simulation as a fully-observable transition prediction task `(s_t, a_t, code(a_t)) -> (o_t, s'_{t})`. Given the Python source code of a tool environment, its initial JSON configuration state (`config_before`), and a single tool call (`action`), the system must predict:

1. The exact textual feedback string returned by the environment (`feedback`), and
2. The complete set of configuration mutations (`config_changes`: `add`, `modify`, `delete`) transitioning `config_before` to `config_after`.

Samples are stratified across 10 categories covering failed calls (`first_success_false`: 20), state-preserving calls (`first_change0_args0`: 40, `first_change0_args1`: 40), simple state changes (`second_simple_1`: 25, `second_simple_2`: 25), medium state changes (`second_medium_3..6`: 50 each), and difficult state changes (`second_difficult_7_12`: 50). Frontier LLMs achieve 99–100% Config Match on state-preserving calls but exhibit a sharp state-change cliff, reaching at most 42.3% overall Config Match (and 10.0–23.0% on state-changing operations).

## Adapter Features

- **Zero external dependencies**: Pure Python standard-library adapter and verifier (`python:3.12-slim` container, no GPU or external APIs).
- **Deterministic pinning & offline support**: Downloads from a pinned Hugging Face commit with SHA-256 verification and supports `--data-file` for offline reproduction.
- **Multi-metric deterministic verifier**: Emits `/logs/verifier/reward.json` containing `config_match`, `feedback_match`, `joint_match`, and `reward` (`joint_match`, requiring both exact post-state equality and feedback match so state-preserving tasks cannot be gamed by omitting feedback).
- **Stratified parity split**: `--split parity` selects 40 deterministic, evenly spaced tasks proportionally mirroring all 10 benchmark strata (`scope-task-ids.txt`).
- **Separate verifier isolation**: Uses `verifier.environment_mode = "separate"` with explicit artifact collection (`artifacts = ["/logs/artifacts/prediction.json"]`), keeping ground-truth data exclusively in `tests/expected.json` and `solution/solve.sh` (never in the agent container image).

## Generated Task Structure

```text
envsimbench/
└── envsimbench-000/
    ├── task.toml
    ├── instruction.md
    ├── environment/
    │   └── Dockerfile
    ├── solution/
    │   └── solve.sh
    └── tests/
        ├── Dockerfile
        ├── test.sh
        ├── grade.py
        └── expected.json
```

Each task uses a stable registry-safe name `envsimbench/envsimbench-{idx:03d}` (`000`–`399`) and credits all seven original benchmark authors in `[task].authors`.

## Run Evaluation / Harness

### Using Harbor Registry (after dataset publication)

```bash
harbor run -d envsimbench/envsimbench -a <agent> -m <model>
```

### Local Oracle & Agent Verification

```bash
# Run Oracle verification using the reference config
harbor run -c src/envsimbench/run_envsimbench.yaml

# Or run directly against a generated local directory
harbor run -p datasets/envsimbench -a oracle
harbor run -p datasets/envsimbench -a nop
```

## Usage: Create Task Directories

From `src/envsimbench/`:

```bash
uv sync

# Generate all 400 tasks
uv run envsimbench --output-dir ../../datasets/envsimbench --overwrite

# Generate only the 40-task (10%) stratified parity split
uv run envsimbench --split parity --output-dir ../../datasets/envsimbench-parity --overwrite

# Generate a small subset or specific task IDs
uv run envsimbench --output-dir ../../datasets/envsimbench-sample --limit 5 --overwrite
uv run envsimbench --output-dir ../../datasets/envsimbench-debug --task-ids envsimbench-000 envsimbench-106 --overwrite
```

## Comparison with Original Benchmark (Parity)

*WIP: Parity experiments are pending maintainer confirmation of the parity plan (proposed: 40-task stratified 10% split in `scope-task-ids.txt`, 3 runs per side with `deepseek-v4.1-flash-1214`, estimated total cost ~$0.50–$1.00).*

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
| --- | --- | --- | --- | --- | --- | --- |
| TBD | deepseek-v4.1-flash-1214 (proposed) | Config Match (%) | 3 | 40 (10% stratified) | TBD | TBD |
| TBD | deepseek-v4.1-flash-1214 (proposed) | Feedback Match (%) | 3 | 40 (10% stratified) | TBD | TBD |

Reproduction commands (to be finalized after parity plan confirmation):

```bash
# 1. Generate the 40-task parity split
cd src/envsimbench
uv run envsimbench --split parity --output-dir ../../datasets/envsimbench-parity --overwrite

# 2. Run Harbor-side verification (example with oracle)
harbor run -p ../../datasets/envsimbench-parity -a oracle
```

## Notes & Caveats

- **Upstream verifier bug fixes discovered during Oracle validation**:
  1. **Deleted-key verification bug (55/400 samples)**: Upstream `Evaluation/10.eval_model.py` correctly deletes keys inside `apply_change(..., "delete")`, but its subsequent verification loop (`for k in parts: if isinstance(cur, dict) and k in cur:`) fails whenever `a["type"] == "removed"` because the key was properly deleted. Our verifier instead checks full post-state equality `pred_cfg == cfg_after`, which properly validates additions, modifications, and deletions while also rejecting spurious extra changes.
  2. **Dotted dictionary keys (2/400 samples)**: Samples `envsimbench-122` (`translations["terms.of.service"]`) and `envsimbench-173` (`technical_indicators["7203.T"]`, `trend_analysis_results["7203.T"]`) contain literal `.` characters in dictionary keys. Our grader supports both list-of-key paths (already supported in upstream `apply_change`) and greedy matching of dotted string paths against existing dictionary keys.
  - Both fixes yield 400/400 (100%) Oracle pass rate on both `config_match` and `feedback_match` and will be applied symmetrically to the original parity harness when running parity experiments.
- **Reward definition**: `/logs/verifier/reward.json` reports `config_match`, `feedback_match`, `joint_match`, and `reward = joint_match` so that agents cannot earn full reward on the 100 state-preserving tasks simply by outputting `config_changes: []` without predicting `feedback`.
- **Analytical simulation rule**: Instructions explicitly direct agents not to execute `env_code` and instead simulate transitions analytically, matching EnvSimBench's intended task definition.

## Installation / Prerequisites

- Python >= 3.11 and [`uv`](https://docs.astral.sh/uv/)
- Docker (for running Harbor container trials)
- Harbor CLI (`uv tool install harbor`)

## Troubleshooting

- **Dataset download timeout or offline environment**: Download `Benchmark/9.choice_final_combined-167env.json` from `Louie-CookieApril/EnvSimBench` manually and pass `--data-file /path/to/9.choice_final_combined-167env.json`.
- **Windows line endings**: The adapter explicitly writes all generated `.sh` scripts and `Dockerfile`s with Unix LF (`\n`) endings so Linux Docker containers execute cleanly from Windows hosts.

## Citation

```bibtex
@article{liu2026envsimbench,
  title   = {EnvSimBench: A Benchmark for Evaluating and Improving LLM-Based Environment Simulation},
  author  = {Liu, Yi and Hui, TingFeng and Zhang, Wei and Sun, Li and Su, Ningxin and Wang, Jian and Su, Sen},
  journal = {arXiv preprint arXiv:2605.07247},
  year    = {2026}
}
```

## Authors & Contributions

- **Benchmark Authors**: Yi Liu (`louie@bupt.edu.cn`), TingFeng Hui, Wei Zhang, Li Sun, Ningxin Su, Jian Wang, Sen Su.
- **Harbor Adapter Author**: Hanson Tang (`1789543777@qq.com`).
