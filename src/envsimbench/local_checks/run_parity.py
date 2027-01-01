"""Symmetric Original-vs-Harbor parity runner for EnvSimBench.

Follows the required symmetric ramp-up order from docs/adapters.mdx:
  1. --mode sanity  : 10-task stratified sanity check (1 run Original + 1 run Harbor)
  2. --mode round --round-idx 1 : full 40-task Round 1 (Original + Harbor)
  3. --mode round --round-idx 2 : full 40-task Round 2 (Original + Harbor)
  4. --mode round --round-idx 3 : full 40-task Round 3 (Original + Harbor)
  5. --mode summarize : compute mean +/- sample SEM, overlap, cross-scorer agreement,
                        prompt SHA-256 identity, and exact token/USD cost summary.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

ADAPTER_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = ADAPTER_DIR.parents[1]
SRC_DIR = ADAPTER_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from envsimbench.adapter import EnvsimbenchAdapter  # noqa: E402
from envsimbench.grading import grade_prediction  # noqa: E402
from envsimbench.parity_client import (  # noqa: E402
    build_upstream_messages,
    call_single_completion,
)

# OpenAI published rates for gpt-5.4-mini-2026-03-17 (USD per 1M tokens)
MODEL_RATES_PER_M: dict[str, tuple[float, float, float]] = {
    "gpt-5.4-mini-2026-03-17": (0.75, 0.075, 4.50),  # (uncached_in, cached_in, out)
    "gpt-4.1-mini-2025-04-14": (0.40, 0.10, 1.60),
    "gpt-5.4-nano-2026-03-17": (0.20, 0.02, 1.25),
}


def load_dotenv(env_path: Path) -> None:
    if not env_path.is_file():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


def select_sanity_records(parity_records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pick 10 tasks: exactly 1 from each of EnvSimBench's 10 official categories."""
    seen: set[str] = set()
    chosen: list[dict[str, Any]] = []
    for rec in parity_records:
        cat = rec["category"]
        if cat not in seen:
            seen.add(cat)
            chosen.append(rec)
    return sorted(chosen, key=lambda r: r["task_id"])


def run_original_arm(
    records: list[dict[str, Any]],
    *,
    model: str,
    reasoning_effort: str | None,
    max_completion_tokens: int,
    workers: int,
    out_file: Path,
) -> dict[str, Any]:
    """Run Original arm using exact upstream 10.eval_model.py prompts + fixed symmetric grader."""
    results: list[dict[str, Any]] = []

    def _eval_one(rec: dict[str, Any]) -> dict[str, Any]:
        cfg_before_str = json.dumps(rec["config_before"], ensure_ascii=False, indent=2)
        messages = build_upstream_messages(
            env_code=rec["env_code"],
            config_before_json=cfg_before_str,
            call_str=rec["call_str"],
        )
        comp = call_single_completion(
            messages=messages,
            model=model,
            reasoning_effort=reasoning_effort,
            max_completion_tokens=max_completion_tokens,
        )
        graded = grade_prediction(
            comp["content"],
            rec["config_before"],
            rec["config_after"],
            rec["observation"],
        )
        return {
            "task_id": rec["task_id"],
            "category": rec["category"],
            "requested_model": comp["requested_model"],
            "returned_model": comp["returned_model"],
            "finish_reason": comp["finish_reason"],
            "prompt_sha256": comp["prompt_sha256"],
            "prompt_tokens": comp["prompt_tokens"],
            "cached_tokens": comp["cached_tokens"],
            "completion_tokens": comp["completion_tokens"],
            "reasoning_tokens": comp["reasoning_tokens"],
            "elapsed_sec": comp["elapsed_sec"],
            "content": comp["content"],
            **graded,
        }

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_eval_one, r) for r in records]
        for fut in as_completed(futs):
            results.append(fut.result())

    results.sort(key=lambda x: x["task_id"])
    n = len(results)
    cm_pct = 100.0 * sum(r["config_match"] for r in results) / n
    fm_pct = 100.0 * sum(r["feedback_match"] for r in results) / n
    jm_pct = 100.0 * sum(r["joint_match"] for r in results) / n

    payload = {
        "arm": "original",
        "model": model,
        "reasoning_effort": reasoning_effort,
        "n_tasks": n,
        "config_match_pct": round(cm_pct, 4),
        "feedback_match_pct": round(fm_pct, 4),
        "joint_match_pct": round(jm_pct, 4),
        "prompt_tokens": sum(r["prompt_tokens"] for r in results),
        "cached_tokens": sum(r["cached_tokens"] for r in results),
        "completion_tokens": sum(r["completion_tokens"] for r in results),
        "reasoning_tokens": sum(r["reasoning_tokens"] for r in results),
        "results": results,
    }
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"[ORIGINAL] n={n} CM={cm_pct:.2f}% FM={fm_pct:.2f}% Joint={jm_pct:.2f}% "
        f"(in={payload['prompt_tokens']}, cached={payload['cached_tokens']}, out={payload['completion_tokens']})"
    )
    return payload


def run_harbor_arm(
    dataset_dir: Path,
    records: list[dict[str, Any]],
    *,
    model: str,
    reasoning_effort: str | None,
    max_completion_tokens: int,
    n_concurrent: int,
    jobs_dir: Path,
    out_file: Path,
) -> dict[str, Any]:
    """Run Harbor arm via real `harbor run` with separate verifier Docker containers."""
    env = dict(os.environ)
    local_bin = str(Path.home() / ".local" / "bin")
    env["PATH"] = f"{local_bin}{os.pathsep}{env.get('PATH', '')}"
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        f"{SRC_DIR}{os.pathsep}{existing_pp}" if existing_pp else str(SRC_DIR)
    )
    if reasoning_effort:
        env["ENVSIMBENCH_REASONING_EFFORT"] = reasoning_effort
    env["ENVSIMBENCH_MAX_COMPLETION_TOKENS"] = str(max_completion_tokens)

    harbor_bin = shutil.which("harbor", path=env["PATH"]) or "harbor"
    cmd = [
        harbor_bin,
        "run",
        "-p",
        str(dataset_dir),
        "--agent",
        "envsimbench.parity_agent:EnvsimbenchSingleCallAgent",
        "-m",
        f"openai/{model}",
        "-n",
        str(n_concurrent),
        "--max-retries",
        "3",
        "--jobs-dir",
        str(jobs_dir),
    ]
    if reasoning_effort:
        cmd.extend(["--ak", f"reasoning_effort={reasoning_effort}"])
    cmd.extend(["--ak", f"max_completion_tokens={max_completion_tokens}"])

    print("[HARBOR] Running:", " ".join(cmd))
    proc = subprocess.run(cmd, env=env, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"harbor run failed with exit code {proc.returncode}")

    # Locate the newest job run directory under jobs_dir
    return collect_harbor_job(
        jobs_dir=jobs_dir,
        records=records,
        model=model,
        reasoning_effort=reasoning_effort,
        out_file=out_file,
    )


def collect_harbor_job(
    *,
    jobs_dir: Path,
    records: list[dict[str, Any]],
    model: str,
    reasoning_effort: str | None,
    out_file: Path,
) -> dict[str, Any]:
    job_runs = sorted(
        (p for p in jobs_dir.iterdir() if p.is_dir() and (p / "result.json").is_file()),
        key=lambda p: p.stat().st_mtime,
    )
    if not job_runs:
        raise RuntimeError(f"No completed Harbor job found under {jobs_dir}")
    job_run = job_runs[-1]

    rec_by_id = {r["task_id"]: r for r in records}
    results: list[dict[str, Any]] = []
    cross_agreements = 0

    for trial_dir in sorted(p for p in job_run.iterdir() if p.is_dir()):
        reward_path = trial_dir / "verifier" / "reward.json"
        trace_path = trial_dir / "agent" / "parity_trace.json"
        if not reward_path.is_file() or not trace_path.is_file():
            continue
        task_id = trial_dir.name.split("__", 1)[0]
        rec = rec_by_id[task_id]
        rewards = json.loads(reward_path.read_text(encoding="utf-8"))
        trace = json.loads(trace_path.read_text(encoding="utf-8"))

        # Independent local cross-grade check of Harbor's raw completion
        local_g = grade_prediction(
            trace["content"],
            rec["config_before"],
            rec["config_after"],
            rec["observation"],
        )
        agree = (
            local_g["config_match"] == rewards["config_match"]
            and local_g["feedback_match"] == rewards["feedback_match"]
            and local_g["joint_match"] == rewards["joint_match"]
        )
        if agree:
            cross_agreements += 1

        results.append(
            {
                "task_id": task_id,
                "trial_name": trial_dir.name,
                "category": rec["category"],
                "requested_model": trace["requested_model"],
                "returned_model": trace["returned_model"],
                "finish_reason": trace["finish_reason"],
                "prompt_sha256": trace["prompt_sha256"],
                "prompt_tokens": trace["prompt_tokens"],
                "cached_tokens": trace["cached_tokens"],
                "completion_tokens": trace["completion_tokens"],
                "reasoning_tokens": trace["reasoning_tokens"],
                "elapsed_sec": trace["elapsed_sec"],
                "config_match": rewards["config_match"],
                "feedback_match": rewards["feedback_match"],
                "joint_match": rewards["joint_match"],
                "reward": rewards["reward"],
                "cross_scorer_agree": agree,
            }
        )

    results.sort(key=lambda x: x["task_id"])
    n = len(results)
    if n != len(records):
        raise RuntimeError(f"Expected {len(records)} Harbor trials, got {n} in {job_run}")

    cm_pct = 100.0 * sum(r["config_match"] for r in results) / n
    fm_pct = 100.0 * sum(r["feedback_match"] for r in results) / n
    jm_pct = 100.0 * sum(r["joint_match"] for r in results) / n

    payload = {
        "arm": "harbor",
        "job_dir": str(job_run),
        "model": model,
        "reasoning_effort": reasoning_effort,
        "n_tasks": n,
        "cross_scorer_agreement": f"{cross_agreements}/{n}",
        "config_match_pct": round(cm_pct, 4),
        "feedback_match_pct": round(fm_pct, 4),
        "joint_match_pct": round(jm_pct, 4),
        "prompt_tokens": sum(r["prompt_tokens"] for r in results),
        "cached_tokens": sum(r["cached_tokens"] for r in results),
        "completion_tokens": sum(r["completion_tokens"] for r in results),
        "reasoning_tokens": sum(r["reasoning_tokens"] for r in results),
        "results": results,
    }
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"[HARBOR]   n={n} CM={cm_pct:.2f}% FM={fm_pct:.2f}% Joint={jm_pct:.2f}% "
        f"cross_agree={cross_agreements}/{n} "
        f"(in={payload['prompt_tokens']}, cached={payload['cached_tokens']}, out={payload['completion_tokens']})"
    )
    return payload


def verify_prompt_identity(orig: dict[str, Any], harb: dict[str, Any]) -> tuple[int, int]:
    o_map = {r["task_id"]: r["prompt_sha256"] for r in orig["results"]}
    h_map = {r["task_id"]: r["prompt_sha256"] for r in harb["results"]}
    matched = sum(1 for tid, h in o_map.items() if h_map.get(tid) == h)
    return matched, len(o_map)


def mean_sem(vals: list[float]) -> tuple[float, float]:
    n = len(vals)
    m = sum(vals) / n
    if n < 2:
        return m, 0.0
    var = sum((x - m) ** 2 for x in vals) / (n * (n - 1))
    return m, math.sqrt(var)


def ranges_overlap(a: list[float], b: list[float]) -> bool:
    return max(a) >= min(b) and max(b) >= min(a)


def estimate_cost_usd(
    model: str, prompt_tokens: int, cached_tokens: int, completion_tokens: int
) -> float:
    r_in, r_cached, r_out = MODEL_RATES_PER_M.get(model, (0.75, 0.075, 4.50))
    uncached = max(0, prompt_tokens - cached_tokens)
    return (uncached * r_in + cached_tokens * r_cached + completion_tokens * r_out) / 1_000_000.0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("sanity", "round", "collect-harbor", "summarize"), required=True)
    parser.add_argument("--round-idx", type=int, default=1)
    parser.add_argument("--model", default="gpt-5.4-mini-2026-03-17")
    parser.add_argument("--reasoning-effort", default="low")
    parser.add_argument("--max-completion-tokens", type=int, default=16384)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--n-concurrent", type=int, default=8)
    parser.add_argument("--data-file", type=Path, default=None)
    parser.add_argument(
        "--out-root",
        type=Path,
        default=REPO_ROOT / "jobs" / "envsimbench-parity-runs",
    )
    args = parser.parse_args()

    load_dotenv(REPO_ROOT / ".env")

    adapter = EnvsimbenchAdapter(
        output_dir=REPO_ROOT / "datasets" / "envsimbench-parity",
        data_file=args.data_file,
        split="parity",
    )
    parity_records = adapter._resolve_target_records()

    if args.mode == "sanity":
        sanity_records = select_sanity_records(parity_records)
        sanity_ids = [r["task_id"] for r in sanity_records]
        sanity_ds = REPO_ROOT / "datasets" / "envsimbench-sanity"
        EnvsimbenchAdapter(
            output_dir=sanity_ds,
            data_file=args.data_file,
            split="parity",
            task_ids=sanity_ids,
            overwrite=True,
        ).run()

        orig = run_original_arm(
            sanity_records,
            model=args.model,
            reasoning_effort=args.reasoning_effort,
            max_completion_tokens=args.max_completion_tokens,
            workers=args.workers,
            out_file=args.out_root / "sanity" / "original_sanity.json",
        )
        harb = run_harbor_arm(
            sanity_ds,
            sanity_records,
            model=args.model,
            reasoning_effort=args.reasoning_effort,
            max_completion_tokens=args.max_completion_tokens,
            n_concurrent=min(args.n_concurrent, len(sanity_records)),
            jobs_dir=args.out_root / "sanity" / "harbor_job",
            out_file=args.out_root / "sanity" / "harbor_sanity.json",
        )
        m, tot = verify_prompt_identity(orig, harb)
        print(f"[SANITY CHECK] prompt_sha256 identity: {m}/{tot}")
        if m != tot:
            raise RuntimeError(f"Prompt SHA-256 mismatch: {m}/{tot}")
        return 0

    if args.mode == "round":
        ridx = args.round_idx
        parity_ds = REPO_ROOT / "datasets" / "envsimbench-parity"
        if not parity_ds.is_dir() or len(list(parity_ds.iterdir())) != len(parity_records):
            EnvsimbenchAdapter(
                output_dir=parity_ds,
                data_file=args.data_file,
                split="parity",
                overwrite=True,
            ).run()

        orig = run_original_arm(
            parity_records,
            model=args.model,
            reasoning_effort=args.reasoning_effort,
            max_completion_tokens=args.max_completion_tokens,
            workers=args.workers,
            out_file=args.out_root / "results_collection" / f"result_original_trial{ridx}.json",
        )
        harb = run_harbor_arm(
            parity_ds,
            parity_records,
            model=args.model,
            reasoning_effort=args.reasoning_effort,
            max_completion_tokens=args.max_completion_tokens,
            n_concurrent=args.n_concurrent,
            jobs_dir=args.out_root / "harbor_parity" / f"round_{ridx}",
            out_file=args.out_root / "results_collection" / f"result_harbor_trial{ridx}.json",
        )
        m, tot = verify_prompt_identity(orig, harb)
        print(f"[ROUND {ridx}] prompt_sha256 identity: {m}/{tot}")
        if m != tot:
            raise RuntimeError(f"Round {ridx} prompt SHA-256 mismatch: {m}/{tot}")
        return 0

    if args.mode == "collect-harbor":
        ridx = args.round_idx
        harb = collect_harbor_job(
            jobs_dir=args.out_root / "harbor_parity" / f"round_{ridx}",
            records=parity_records,
            model=args.model,
            reasoning_effort=args.reasoning_effort,
            out_file=args.out_root / "results_collection" / f"result_harbor_trial{ridx}.json",
        )
        orig_path = args.out_root / "results_collection" / f"result_original_trial{ridx}.json"
        if orig_path.is_file():
            orig = json.loads(orig_path.read_text(encoding="utf-8"))
            m, tot = verify_prompt_identity(orig, harb)
            print(f"[ROUND {ridx}] prompt_sha256 identity: {m}/{tot}")
            if m != tot:
                raise RuntimeError(f"Round {ridx} prompt SHA-256 mismatch: {m}/{tot}")
        return 0

    if args.mode == "summarize":
        rc_dir = args.out_root / "results_collection"
        orig_files = sorted(rc_dir.glob("result_original_trial*.json"))
        harb_files = sorted(rc_dir.glob("result_harbor_trial*.json"))
        origs = [json.loads(p.read_text(encoding="utf-8")) for p in orig_files]
        harbs = [json.loads(p.read_text(encoding="utf-8")) for p in harb_files]

        o_cm = [x["config_match_pct"] for x in origs]
        h_cm = [x["config_match_pct"] for x in harbs]
        o_fm = [x["feedback_match_pct"] for x in origs]
        h_fm = [x["feedback_match_pct"] for x in harbs]
        o_jm = [x["joint_match_pct"] for x in origs]
        h_jm = [x["joint_match_pct"] for x in harbs]

        tot_in = sum(x["prompt_tokens"] for x in origs + harbs)
        tot_cached = sum(x["cached_tokens"] for x in origs + harbs)
        tot_out = sum(x["completion_tokens"] for x in origs + harbs)
        cost = estimate_cost_usd(args.model, tot_in, tot_cached, tot_out)

        prompt_matches = sum(verify_prompt_identity(o, h)[0] for o, h in zip(origs, harbs))
        prompt_total = sum(verify_prompt_identity(o, h)[1] for o, h in zip(origs, harbs))

        summary = {
            "model": args.model,
            "n_runs": len(origs),
            "n_tasks_per_run": origs[0]["n_tasks"] if origs else 0,
            "prompt_sha256_identity": f"{prompt_matches}/{prompt_total}",
            "config_match": {
                "original_runs": o_cm,
                "harbor_runs": h_cm,
                "original_mean_sem": f"{mean_sem(o_cm)[0]:.2f} ± {mean_sem(o_cm)[1]:.2f}",
                "harbor_mean_sem": f"{mean_sem(h_cm)[0]:.2f} ± {mean_sem(h_cm)[1]:.2f}",
                "ranges_overlap": ranges_overlap(o_cm, h_cm),
            },
            "feedback_match": {
                "original_runs": o_fm,
                "harbor_runs": h_fm,
                "original_mean_sem": f"{mean_sem(o_fm)[0]:.2f} ± {mean_sem(o_fm)[1]:.2f}",
                "harbor_mean_sem": f"{mean_sem(h_fm)[0]:.2f} ± {mean_sem(h_fm)[1]:.2f}",
                "ranges_overlap": ranges_overlap(o_fm, h_fm),
            },
            "joint_match": {
                "original_runs": o_jm,
                "harbor_runs": h_jm,
                "original_mean_sem": f"{mean_sem(o_jm)[0]:.2f} ± {mean_sem(o_jm)[1]:.2f}",
                "harbor_mean_sem": f"{mean_sem(h_jm)[0]:.2f} ± {mean_sem(h_jm)[1]:.2f}",
                "ranges_overlap": ranges_overlap(o_jm, h_jm),
            },
            "tokens": {
                "prompt_tokens": tot_in,
                "cached_tokens": tot_cached,
                "completion_tokens": tot_out,
                "estimated_cost_usd": round(cost, 4),
            },
        }
        out_p = args.out_root / "parity_summary.json"
        out_p.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
