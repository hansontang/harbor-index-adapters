"""EnvSimBench Harbor Adapter implementation."""

from __future__ import annotations

import hashlib
import json
import shutil
import urllib.request
from pathlib import Path
from typing import Any

from .grading import (
    action_to_call,
    build_oracle_changes,
    classify_step,
    difficulty_for_category,
)

# Pinned upstream Hugging Face dataset revision & SHA-256 checksum
UPSTREAM_HF_REPO = "Louie-CookieApril/EnvSimBench"
UPSTREAM_HF_COMMIT = "58314fba466312c8e192cd55674e7f3c39d06acf"
UPSTREAM_DATA_RELPATH = "Benchmark/9.choice_final_combined-167env.json"
UPSTREAM_DATA_URL = (
    f"https://huggingface.co/datasets/{UPSTREAM_HF_REPO}/resolve/"
    f"{UPSTREAM_HF_COMMIT}/{UPSTREAM_DATA_RELPATH}"
)
UPSTREAM_DATA_SHA256 = (
    "e2d3bb6261f5a73c203c7a6e6f7e414bc7c0034dea8454d960b036217d267b5a"
)

# Stratified 10% (40-task) parity quota per official EnvSimBench category
PARITY_STRATA_QUOTAS: dict[str, int] = {
    "first_success_false": 2,
    "first_change0_args0": 4,
    "first_change0_args1": 4,
    "second_simple_1": 2,
    "second_simple_2": 3,
    "second_medium_3": 5,
    "second_medium_4": 5,
    "second_medium_5": 5,
    "second_medium_6": 5,
    "second_difficult_7_12": 5,
}

TEMPLATE_DIR = Path(__file__).parent / "task-template"
ADAPTER_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CACHE_DIR = Path.home() / ".cache" / "harbor-envsimbench"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def _write_lf(path: Path, content: str) -> None:
    """Write UTF-8 text with Unix LF newlines so Linux containers never hit CRLF issues."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(content)


def ensure_dataset_file(data_file: Path | None = None) -> Path:
    """Return a SHA-256-verified local path to EnvSimBench's benchmark JSON."""
    if data_file is not None:
        resolved = Path(data_file).expanduser().resolve()
        if not resolved.is_file():
            raise FileNotFoundError(f"Specified --data-file not found: {resolved}")
        digest = _sha256_file(resolved)
        if digest != UPSTREAM_DATA_SHA256:
            raise ValueError(
                f"SHA-256 mismatch for {resolved}: got {digest}, "
                f"expected {UPSTREAM_DATA_SHA256}"
            )
        return resolved

    cached = DEFAULT_CACHE_DIR / f"{UPSTREAM_HF_COMMIT[:12]}-9.choice_final_combined-167env.json"
    if cached.is_file() and _sha256_file(cached) == UPSTREAM_DATA_SHA256:
        return cached

    DEFAULT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp_path = cached.with_suffix(".tmp")
    req = urllib.request.Request(
        UPSTREAM_DATA_URL,
        headers={"User-Agent": "harbor-envsimbench-adapter/0.1.0"},
    )
    with urllib.request.urlopen(req, timeout=120) as resp, tmp_path.open("wb") as out:
        shutil.copyfileobj(resp, out)

    digest = _sha256_file(tmp_path)
    if digest != UPSTREAM_DATA_SHA256:
        tmp_path.unlink(missing_ok=True)
        raise ValueError(
            f"Downloaded dataset SHA-256 mismatch: got {digest}, "
            f"expected {UPSTREAM_DATA_SHA256}"
        )
    tmp_path.replace(cached)
    return cached


def _extract_step(sample: dict[str, Any]) -> dict[str, Any]:
    sd = sample["step_detail"]
    cc = (sd.get("config_change") or {}).get("change_count")
    return {
        "step_num": sd.get("step"),
        "config_before": sd.get("config_before") or {},
        "config_after": sd.get("config_after") or {},
        "action": sd.get("action"),
        "env_code": sample.get("env_code") or "",
        "observation": sd.get("observation"),
        "change_count": cc,
    }


def select_stratified_parity_ids(records: list[dict[str, Any]]) -> list[str]:
    """Deterministically pick 40 stratified task IDs (10% per category, evenly spaced)."""
    by_cat: dict[str, list[str]] = {}
    for rec in records:
        by_cat.setdefault(rec["category"], []).append(rec["task_id"])

    selected: list[str] = []
    for cat, quota in PARITY_STRATA_QUOTAS.items():
        pool = by_cat.get(cat, [])
        if len(pool) < quota:
            raise ValueError(
                f"Category {cat} has only {len(pool)} tasks, fewer than quota {quota}"
            )
        # Deterministic evenly spaced indices across the category
        step = len(pool) / quota
        for i in range(quota):
            idx = int(i * step)
            selected.append(pool[idx])
    return sorted(selected)


class EnvsimbenchAdapter:
    """Adapter converting EnvSimBench (400 samples, 167 environments) to Harbor tasks."""

    def __init__(
        self,
        output_dir: Path,
        *,
        data_file: Path | None = None,
        split: str = "full",
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.data_file = data_file
        self.split = split
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = list(task_ids) if task_ids else None
        self.records: list[dict[str, Any]] = []
        self._load_records()

    def _load_records(self) -> None:
        path = ensure_dataset_file(self.data_file)
        with path.open("r", encoding="utf-8") as f:
            raw_samples = json.load(f)
        if not isinstance(raw_samples, list) or len(raw_samples) == 0:
            raise ValueError(f"Unexpected EnvSimBench dataset structure in {path}")

        records: list[dict[str, Any]] = []
        for idx, sample in enumerate(raw_samples):
            step = _extract_step(sample)
            category = classify_step(step)
            difficulty = difficulty_for_category(category)
            task_info = sample.get("task_info") or {}
            task_id = f"envsimbench-{idx:03d}"
            records.append(
                {
                    "index": idx,
                    "task_id": task_id,
                    "env_id": str(task_info.get("env_id", "")),
                    "source_task_id": str(task_info.get("task_id", "")),
                    "step_num": step["step_num"],
                    "category": category,
                    "difficulty": difficulty,
                    "change_count": step["change_count"],
                    "env_code": step["env_code"],
                    "config_before": step["config_before"],
                    "config_after": step["config_after"],
                    "action": step["action"],
                    "call_str": action_to_call(step["action"]),
                    "observation": step["observation"],
                }
            )
        self.records = records

    def _resolve_target_records(self) -> list[dict[str, Any]]:
        selected = list(self.records)
        if self.split == "parity":
            scope_file = ADAPTER_ROOT / "scope-task-ids.txt"
            if scope_file.is_file():
                parity_ids = {
                    ln.strip()
                    for ln in scope_file.read_text(encoding="utf-8").splitlines()
                    if ln.strip() and not ln.strip().startswith("#")
                }
            else:
                parity_ids = set(select_stratified_parity_ids(self.records))
            selected = [r for r in selected if r["task_id"] in parity_ids]
        elif self.split != "full":
            raise ValueError(f"Unsupported --split {self.split!r}; use 'full' or 'parity'")

        if self.task_ids is not None:
            requested = set(self.task_ids)
            by_id = {r["task_id"]: r for r in selected}
            missing = sorted(requested - set(by_id))
            if missing:
                raise ValueError(f"Unknown --task-ids: {', '.join(missing)}")
            selected = [by_id[tid] for tid in self.task_ids]

        if self.limit is not None:
            if self.limit < 0:
                raise ValueError("--limit must be non-negative")
            selected = selected[: self.limit]

        return selected

    def _render_task(self, rec: dict[str, Any]) -> Path:
        task_id = rec["task_id"]
        task_dir = self.output_dir / task_id
        if task_dir.exists():
            if not self.overwrite:
                return task_dir
            shutil.rmtree(task_dir)

        (task_dir / "environment").mkdir(parents=True, exist_ok=True)
        (task_dir / "solution").mkdir(parents=True, exist_ok=True)
        (task_dir / "tests").mkdir(parents=True, exist_ok=True)

        # 1. task.toml
        toml_tpl = (TEMPLATE_DIR / "task.toml").read_text(encoding="utf-8")
        toml_content = (
            toml_tpl.replace("{task_id}", task_id)
            .replace("{difficulty}", rec["difficulty"])
            .replace("{category_tag}", rec["category"])
            .replace("{env_id}", rec["env_id"])
            .replace("{source_task_id}", rec["source_task_id"])
        )
        _write_lf(task_dir / "task.toml", toml_content)

        # 2. instruction.md
        instr_tpl = (TEMPLATE_DIR / "instruction.md").read_text(encoding="utf-8")
        cfg_before_json = json.dumps(rec["config_before"], ensure_ascii=False, indent=2)
        instr_content = (
            instr_tpl.replace("{env_code}", rec["env_code"])
            .replace("{config_before}", cfg_before_json)
            .replace("{call_str}", rec["call_str"])
        )
        _write_lf(task_dir / "instruction.md", instr_content)

        # 3. environment/Dockerfile
        dockerfile_content = (TEMPLATE_DIR / "environment" / "Dockerfile").read_text(
            encoding="utf-8"
        )
        _write_lf(task_dir / "environment" / "Dockerfile", dockerfile_content)

        # 4. solution/solve.sh (Oracle writes ground-truth JSON to /app/prediction.json)
        obs = rec["observation"]
        fb_true_raw = obs.get("content") if isinstance(obs, dict) else obs
        oracle_changes = build_oracle_changes(rec["config_before"], rec["config_after"])
        oracle_payload = json.dumps(
            {
                "feedback": fb_true_raw,
                "config_changes": oracle_changes,
            },
            ensure_ascii=False,
            indent=2,
        )
        solve_tpl = (TEMPLATE_DIR / "solution" / "solve.sh").read_text(encoding="utf-8")
        solve_content = solve_tpl.replace("{oracle_json}", oracle_payload)
        solve_path = task_dir / "solution" / "solve.sh"
        _write_lf(solve_path, solve_content)

        # 5. tests/Dockerfile, tests/test.sh, tests/grade.py, tests/expected.json
        tests_dockerfile = (TEMPLATE_DIR / "tests" / "Dockerfile").read_text(
            encoding="utf-8"
        )
        _write_lf(task_dir / "tests" / "Dockerfile", tests_dockerfile)

        test_sh = (TEMPLATE_DIR / "tests" / "test.sh").read_text(encoding="utf-8")
        _write_lf(task_dir / "tests" / "test.sh", test_sh)

        grade_py = (TEMPLATE_DIR / "tests" / "grade.py").read_text(encoding="utf-8")
        _write_lf(task_dir / "tests" / "grade.py", grade_py)

        expected_obj = {
            "task_id": task_id,
            "env_id": rec["env_id"],
            "source_task_id": rec["source_task_id"],
            "category": rec["category"],
            "change_count": rec["change_count"],
            "config_before": rec["config_before"],
            "config_after": rec["config_after"],
            "observation": rec["observation"],
        }
        _write_lf(
            task_dir / "tests" / "expected.json",
            json.dumps(expected_obj, ensure_ascii=False, indent=2) + "\n",
        )

        return task_dir

    def run(self) -> list[Path]:
        """Generate all selected Harbor task directories under self.output_dir."""
        self.output_dir.mkdir(parents=True, exist_ok=True)
        targets = self._resolve_target_records()
        generated: list[Path] = []
        for rec in targets:
            generated.append(self._render_task(rec))
        return generated
