"""Pure-stdlib EnvSimBench parsing, diffing, state-transition, and grading utilities.

Derived from upstream `cookieApril/EnvSimBench` (`Evaluation/10.eval_model.py` at
commit `efdb7ac4421b42a6b0ca1db69441138426adfbf5`), with two documented bug fixes:
1. Proper verification of `delete`/`removed` keys (upstream checked key presence
   even for deleted entries, causing 55/400 oracle deletions to fail).
2. Safe path resolution for dictionary keys containing literal dots (e.g.
   `terms.of.service` and `7203.T`, 2/400 samples), supporting both list-of-keys
   paths and greedy dotted-string path resolution against existing keys.
"""

from __future__ import annotations

import ast
import copy
import json
import re
from typing import Any


def diff_dicts(
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    prefix_parts: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Compute leaf-level differences between two nested dicts."""
    changes: list[dict[str, Any]] = []
    before = before or {}
    after = after or {}
    prefix_parts = list(prefix_parts or [])

    keys: set[str] = set()
    if isinstance(before, dict):
        keys.update(before.keys())
    if isinstance(after, dict):
        keys.update(after.keys())

    for key in sorted(keys):
        parts = [*prefix_parts, key]
        path_str = ".".join(parts)
        b = before.get(key) if isinstance(before, dict) else None
        a = after.get(key) if isinstance(after, dict) else None
        if key not in before:
            changes.append(
                {
                    "path": path_str,
                    "path_parts": parts,
                    "type": "added",
                    "before": None,
                    "after": a,
                }
            )
        elif key not in after:
            changes.append(
                {
                    "path": path_str,
                    "path_parts": parts,
                    "type": "removed",
                    "before": b,
                    "after": None,
                }
            )
        else:
            if isinstance(b, dict) and isinstance(a, dict):
                changes.extend(diff_dicts(b, a, prefix_parts=parts))
            elif b != a:
                changes.append(
                    {
                        "path": path_str,
                        "path_parts": parts,
                        "type": "modified",
                        "before": b,
                        "after": a,
                    }
                )
    return changes


def build_oracle_changes(
    cfg_before: dict[str, Any] | None,
    cfg_after: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Build canonical oracle config_changes from before/after states."""
    type_map = {"added": "add", "modified": "modify", "removed": "delete"}
    changes = diff_dicts(cfg_before, cfg_after)
    oracle_changes: list[dict[str, Any]] = []
    for ch in changes:
        parts = ch["path_parts"]
        # Use list-of-keys path whenever any key contains a literal dot so
        # path splitting is unambiguous; otherwise emit the dotted string.
        path_val: str | list[str] = (
            parts if any("." in p for p in parts) else ch["path"]
        )
        entry: dict[str, Any] = {
            "type": type_map[ch["type"]],
            "path": path_val,
        }
        if ch["type"] != "removed":
            entry["value"] = ch["after"]
        oracle_changes.append(entry)
    return oracle_changes


def action_to_call(action: Any) -> str:
    """Format an action dict as `name(json_args)` matching upstream eval_model.py."""
    if not isinstance(action, dict):
        return str(action)
    name = action.get("name") or action.get("action") or "call"
    args = action.get("arguments") or action.get("args") or {}
    if isinstance(args, str):
        m = re.search(r"```(?:json)?\s*([\s\S]*?)```", args, re.IGNORECASE)
        if m:
            inner = m.group(1).strip()
            try:
                args = json.loads(inner)
            except Exception:
                try:
                    args = ast.literal_eval(inner)
                except Exception:
                    pass
    try:
        arg_str = json.dumps(args, ensure_ascii=False)
    except Exception:
        arg_str = str(args)
    return f"{name}({arg_str})"


def extract_json(text: Any) -> Any:
    """Extract a JSON/Python-literal object from raw model output."""
    if not isinstance(text, str):
        return None
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if m:
        inner = m.group(1).strip()
        try:
            return json.loads(inner)
        except Exception:
            try:
                return ast.literal_eval(inner)
            except Exception:
                pass
    try:
        return json.loads(text)
    except Exception:
        pass
    # Find the outermost balanced JSON object when prose wraps the JSON.
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        candidate = text[start : end + 1]
        try:
            return json.loads(candidate)
        except Exception:
            try:
                return ast.literal_eval(candidate)
            except Exception:
                pass
    m = re.search(r"\{[\s\S]*?\}", text)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            try:
                return ast.literal_eval(m.group(0))
            except Exception:
                return None
    return None


def parse_to_obj(value: Any) -> Any:
    """Recursively parse stringified JSON/literal feedback into a Python object."""
    if isinstance(value, (dict, list)):
        return value
    if value is None:
        return None
    if not isinstance(value, str):
        return value
    obj = extract_json(value)
    if obj is not None:
        return obj
    try:
        return ast.literal_eval(value)
    except Exception:
        pass
    s = value.strip()
    if (s.startswith('"') and s.endswith('"')) or (
        s.startswith("'") and s.endswith("'")
    ):
        inner = s[1:-1]
        obj = extract_json(inner)
        if obj is not None:
            return obj
        try:
            return ast.literal_eval(inner)
        except Exception:
            pass
    return value


def _split_path_against_dict(cur: Any, path_str: str) -> list[str]:
    """Resolve a dotted string path against nested dict keys (handling dotted keys)."""
    if not isinstance(cur, dict):
        return path_str.split(".")
    if path_str in cur:
        return [path_str]
    # Greedily match the longest existing key prefix followed by '.'
    parts = path_str.split(".")
    resolved: list[str] = []
    node: Any = cur
    i = 0
    while i < len(parts):
        if isinstance(node, dict):
            matched = False
            for j in range(len(parts), i, -1):
                candidate = ".".join(parts[i:j])
                if candidate in node:
                    resolved.append(candidate)
                    node = node[candidate]
                    i = j
                    matched = True
                    break
            if matched:
                continue
        resolved.append(parts[i])
        node = None
        i += 1
    return resolved


def apply_change(
    obj: Any,
    path: str | list[str] | Any,
    value: Any,
    change_type: str | None,
) -> bool:
    """Apply a single add/modify/delete change to a nested config dict."""
    if not path:
        return False
    if isinstance(path, list):
        parts = [str(p) for p in path]
    elif isinstance(path, str):
        parts = _split_path_against_dict(obj, path)
    else:
        parts = [str(path)]

    cur = obj
    for p in parts[:-1]:
        if isinstance(cur, dict):
            if p not in cur:
                cur[p] = {}
            cur = cur[p]
        elif isinstance(cur, list):
            try:
                idx = int(p)
            except Exception:
                return False
            if idx < 0:
                return False
            while idx >= len(cur):
                cur.append({})
            cur = cur[idx]
        else:
            return False

    last = parts[-1]
    ctype = (change_type or "").lower()
    if ctype in ("delete", "removed", "remove"):
        if isinstance(cur, dict):
            if last in cur:
                del cur[last]
                return True
            return False
        if isinstance(cur, list):
            try:
                idx = int(last)
            except Exception:
                return False
            if 0 <= idx < len(cur):
                cur.pop(idx)
                return True
            return False
        return False

    if isinstance(cur, dict):
        cur[last] = value
        return True
    if isinstance(cur, list):
        try:
            idx = int(last)
        except Exception:
            return False
        if idx < 0:
            return False
        while idx >= len(cur):
            cur.append(None)
        cur[idx] = value
        return True
    return False


def get_arguments_count(step: dict[str, Any]) -> int:
    action = step.get("action")
    if not isinstance(action, dict):
        return 0
    args = action.get("arguments") or action.get("args") or {}
    if isinstance(args, dict):
        return len(args.keys())
    if isinstance(args, list):
        return len(args)
    try:
        parsed_args = json.loads(str(args))
        if isinstance(parsed_args, (dict, list)):
            return len(parsed_args)
    except Exception:
        pass
    return 0


def get_success_from_observation(step: dict[str, Any]) -> bool | None:
    obs = step.get("observation")
    if obs is None:
        return None
    raw = obs.get("content") if isinstance(obs, dict) else obs
    if raw is None:
        return None
    parsed = parse_to_obj(raw)
    if isinstance(parsed, dict):
        val = parsed.get("success")
        if isinstance(val, bool):
            return val
    return None


def classify_step(step: dict[str, Any]) -> str:
    """Classify a benchmark step into one of EnvSimBench's 10 official strata."""
    success = get_success_from_observation(step)
    change_count = step.get("change_count")
    if success is False:
        return "first_success_false"
    if success is True and change_count == 0:
        arg_cnt = get_arguments_count(step)
        if arg_cnt == 0:
            return "first_change0_args0"
        if arg_cnt == 1:
            return "first_change0_args1"
        return "first_change0_other"
    if change_count is not None:
        try:
            cc = int(change_count)
        except Exception:
            return "unknown"
        if cc == 1:
            return "second_simple_1"
        if cc == 2:
            return "second_simple_2"
        if cc == 3:
            return "second_medium_3"
        if cc == 4:
            return "second_medium_4"
        if cc == 5:
            return "second_medium_5"
        if cc == 6:
            return "second_medium_6"
        if 7 <= cc <= 12:
            return "second_difficult_7_12"
    return "unknown"


def difficulty_for_category(category: str) -> str:
    """Map EnvSimBench category to Harbor difficulty tier (easy/medium/hard)."""
    if category.startswith("first_") or category in (
        "second_simple_1",
        "second_simple_2",
    ):
        return "easy"
    if category.startswith("second_medium_"):
        return "medium"
    return "hard"


def grade_prediction(
    prediction_text: str,
    cfg_before: dict[str, Any],
    cfg_after: dict[str, Any],
    observation: Any,
) -> dict[str, Any]:
    """Deterministically grade a prediction JSON against ground truth."""
    parsed = extract_json(prediction_text)
    if not isinstance(parsed, dict):
        return {
            "parse_ok": False,
            "config_match": 0.0,
            "feedback_match": 0.0,
            "joint_match": 0.0,
            "reward": 0.0,
            "error": "failed_to_parse_json_object",
        }

    feedback_pred_raw = parsed.get("feedback")
    changes_pred = parsed.get("config_changes", [])
    if not isinstance(changes_pred, list):
        return {
            "parse_ok": False,
            "config_match": 0.0,
            "feedback_match": 0.0,
            "joint_match": 0.0,
            "reward": 0.0,
            "error": "config_changes_not_a_list",
        }

    pred_cfg = copy.deepcopy(cfg_before or {})
    for ch in changes_pred:
        if not isinstance(ch, dict):
            return {
                "parse_ok": False,
                "config_match": 0.0,
                "feedback_match": 0.0,
                "joint_match": 0.0,
                "reward": 0.0,
                "error": "config_change_entry_not_a_dict",
            }
        ctype = ch.get("type")
        path = ch.get("path")
        val = ch.get("value") if "value" in ch else ch.get("after")
        apply_change(pred_cfg, path, val, ctype)

    # Full post-state equality verifies all additions, modifications, deletions,
    # and rejects any spurious extra mutations.
    config_ok = pred_cfg == (cfg_after or {})

    feedback_true_raw = (
        observation.get("content") if isinstance(observation, dict) else observation
    )
    feedback_pred = parse_to_obj(feedback_pred_raw)
    feedback_true = parse_to_obj(feedback_true_raw)
    feedback_ok = feedback_pred == feedback_true

    config_match = 1.0 if config_ok else 0.0
    feedback_match = 1.0 if feedback_ok else 0.0
    joint_match = 1.0 if (config_ok and feedback_ok) else 0.0

    return {
        "parse_ok": True,
        "config_match": config_match,
        "feedback_match": feedback_match,
        "joint_match": joint_match,
        "reward": joint_match,
    }
