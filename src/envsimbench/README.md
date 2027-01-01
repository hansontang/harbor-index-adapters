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

- **Zero external dependencies**: Pure Python standard-library adapter, verifier, and Scenario-3 single-call parity client (`python:3.12-slim` container, no GPU or external runtime APIs).
- **Deterministic pinning & offline support**: Downloads from a pinned Hugging Face commit with SHA-256 verification and supports `--data-file` for offline reproduction.
- **Multi-metric deterministic verifier**: Emits `/logs/verifier/reward.json` containing `config_match`, `feedback_match`, `joint_match`, and `reward` (`joint_match`, requiring both exact post-state equality and feedback match so state-preserving tasks cannot be gamed by omitting feedback).
- **Separate verifier isolation**: Uses `verifier.environment_mode = "separate"` with explicit artifact collection (`artifacts = ["/logs/artifacts/prediction.json"]`), passing `harbor lint` with 0 warnings/errors and keeping ground truth strictly in `tests/expected.json` and `solution/solve.sh`.
- **Scenario-3 single-call Harbor parity agent**: `envsimbench.parity_agent:EnvsimbenchSingleCallAgent` (`envsimbench-single-call@0.1.0`) reconstructs the exact upstream `Evaluation/10.eval_model.py` system/user messages from `instruction.md` (120/120 byte-identical `prompt_sha256` verified across all parity runs) and uploads `/logs/artifacts/prediction.json` inside real Harbor Docker trials.
- **Stratified parity split**: `--split parity` selects 40 deterministic, evenly spaced tasks proportionally mirroring all 10 benchmark strata (`scope-task-ids.txt`).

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

# Run with the Scenario-3 single-call parity agent
PYTHONPATH=src/envsimbench/src harbor run \
  -p datasets/envsimbench-parity \
  --agent envsimbench.parity_agent:EnvsimbenchSingleCallAgent \
  -m openai/gpt-5.4-mini-2026-03-17 \
  --ak reasoning_effort=low \
  --ak max_completion_tokens=16384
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

Parity was evaluated on the deterministic **40-task (10%) stratified parity split** (`scope-task-ids.txt`, mirroring all 10 official strata) using `envsimbench-single-call@0.1.0` with pinned `gpt-5.4-mini-2026-03-17` (`reasoning_effort=low`, `max_completion_tokens=16384`, returned verbatim on 240/240 calls) across **3 symmetric runs per side** after an initial 10-task symmetric sanity check (10/10 prompt SHA-256 identity, 10/10 cross-scorer agreement). All run-score ranges overlap on every metric, with **120/120 byte-identical `prompt_sha256`**, **120/120 cross-scorer agreement**, and **0/120 Harbor exceptions**.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
| --- | --- | --- | --- | --- | --- | --- |
| envsimbench-single-call@0.1.0 | gpt-5.4-mini-2026-03-17 | Config Match (%) | 3 | 40 (10% stratified) | 59.17 ± 0.83 | 55.83 ± 1.67 |
| envsimbench-single-call@0.1.0 | gpt-5.4-mini-2026-03-17 | Feedback Match (%) | 3 | 40 (10% stratified) | 72.50 ± 5.00 | 68.33 ± 2.20 |
| envsimbench-single-call@0.1.0 | gpt-5.4-mini-2026-03-17 | Joint Match (%) | 3 | 40 (10% stratified) | 50.83 ± 2.20 | 45.83 ± 1.67 |

Per-run raw scores (`mean ± sample SEM` recomputed directly from raw runs):
- **Config Match (%)**: Original `[57.5, 60.0, 60.0]` vs Harbor `[57.5, 52.5, 57.5]` (ranges overlap: `57.5 >= 57.5`)
- **Feedback Match (%)**: Original `[62.5, 77.5, 77.5]` vs Harbor `[65.0, 72.5, 67.5]` (ranges overlap: `[65.0, 72.5] ⊂ [62.5, 77.5]`)
- **Joint Match (%)**: Original `[47.5, 55.0, 50.0]` vs Harbor `[42.5, 47.5, 47.5]` (ranges overlap: `47.5 >= 47.5`)

Links:
- **Original Benchmark Repository**: https://github.com/cookieApril/EnvSimBench
- **Adapter PR**: https://github.com/harbor-index/adapters/pull/176
- **Dataset PR**: https://github.com/harbor-framework/harbor-datasets/pull/430
- **Parity Results Archive**: https://github.com/hansontang/envsimbench-parity-experiments/tree/2b410e5320a10944469bb99eb689d3e0b08d10e6/adapters/envsimbench
- **Public Harbor Hub Jobs**: [40/40 Oracle](https://hub.harborframework.com/jobs/d4065a95-52c9-4cd4-b02b-e9ed59355941) · [Parity Round 1](https://hub.harborframework.com/jobs/172186fb-26fc-4670-a4bb-65aff8d0e69e) · [Parity Round 2](https://hub.harborframework.com/jobs/4a64074f-aa5f-4c8a-8c2d-707f91dc2961) · [Parity Round 3](https://hub.harborframework.com/jobs/aa54a510-3bd7-4d76-91ad-f90fec4fdfd0)

Reproduction steps (Original + Harbor symmetric parity):

```bash
export OPENAI_API_KEY="sk-..."

# 1. Generate the 40-task stratified parity split
cd src/envsimbench
uv run envsimbench --split parity --output-dir ../../datasets/envsimbench-parity --overwrite

# 2. Run 10-task symmetric sanity check (both Original and Harbor)
cd ../..
python src/envsimbench/local_checks/run_parity.py \
  --mode sanity --model gpt-5.4-mini-2026-03-17 --reasoning-effort low

# 3. Run 3 symmetric 40-task parity rounds (Original + Harbor separate verifier)
for r in 1 2 3; do
  python src/envsimbench/local_checks/run_parity.py \
    --mode round --round-idx "$r" --model gpt-5.4-mini-2026-03-17 --reasoning-effort low
done

# 4. Compute mean +/- sample SEM, overlap, and token/cost summary
python src/envsimbench/local_checks/run_parity.py \
  --mode summarize --model gpt-5.4-mini-2026-03-17
```

## Notes & Caveats

- **Upstream verifier bug fixes applied symmetrically on both parity arms**:
  1. **Deleted-key verification bug (55/400 samples)**: Upstream `Evaluation/10.eval_model.py` correctly deletes keys inside `apply_change(..., "delete")`, but its subsequent verification loop (`for k in parts: if isinstance(cur, dict) and k in cur:`) fails whenever `a["type"] == "removed"` because the key was properly deleted. Our verifier instead checks full post-state equality `pred_cfg == cfg_after`, which properly validates additions, modifications, and deletions while also rejecting spurious extra changes.
  2. **Dotted dictionary keys (2/400 samples)**: Samples `envsimbench-122` (`translations["terms.of.service"]`) and `envsimbench-173` (`technical_indicators["7203.T"]`, `trend_analysis_results["7203.T"]`) contain literal `.` characters in dictionary keys. Our grader supports both list-of-key paths (already supported in upstream `apply_change`) and greedy matching of dotted string paths against existing dictionary keys.
  - Both fixes yield 400/400 (100%) Oracle pass rate on both `config_match` and `feedback_match` and are applied identically on both Original and Harbor parity arms.
- **Reward definition**: `/logs/verifier/reward.json` reports `config_match`, `feedback_match`, `joint_match`, and `reward = joint_match` so that agents cannot earn full reward on the 100 state-preserving tasks simply by outputting `config_changes: []` without predicting `feedback`.
- **Parity subset & model**: Parity ran on the 40-task (10%) deterministic stratified split (`scope-task-ids.txt`) using self-funded OpenAI `gpt-5.4-mini-2026-03-17` (`reasoning_effort=low`, total 2,114,616 prompt tokens [1,420,928 cached] + 70,462 completion tokens across 240 calls, ~$0.94 USD + ~$0.05 sanity check = ~$1.00 USD). Raw parity artifacts are archived publicly on GitHub (`hansontang/envsimbench-parity-experiments`) alongside public Harbor Hub job links for all three rounds because `harborframework/parity-experiments` exceeded Hugging Face's 1,000,000-file repository limit.
- **Analytical simulation rule**: Instructions explicitly direct agents not to execute `env_code` and instead simulate transitions analytically, matching EnvSimBench's intended task definition.

## Installation / Prerequisites

- Python >= 3.11 and [`uv`](https://docs.astral.sh/uv/)
- Docker (for running Harbor container trials)
- Harbor CLI (`uv tool install harbor`, verified on `0.32.0`)

## Troubleshooting

- **Dataset download timeout or offline environment**: Download `Benchmark/9.choice_final_combined-167env.json` from `Louie-CookieApril/EnvSimBench` manually and pass `--data-file /path/to/9.choice_final_combined-167env.json`.
- **Transient Docker Hub 502 errors during image builds**: Pass `--max-retries 3` to `harbor run` (already enabled in `local_checks/run_parity.py`) or resume with `harbor job resume -p <job-dir> -f RuntimeError`.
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
