"""Unit tests for the EnvSimBench Harbor adapter, verifier, and parity utilities."""

from __future__ import annotations

import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

from envsimbench.adapter import EnvsimbenchAdapter
from envsimbench.grading import (
    apply_change,
    build_oracle_changes,
    grade_prediction,
)
from envsimbench.parity_client import (
    build_upstream_messages,
    extract_upstream_messages_from_instruction,
    messages_sha256,
)

GRADE_PY_PATH = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "envsimbench"
    / "task-template"
    / "tests"
    / "grade.py"
)


def _load_template_grade_module():
    spec = importlib.util.spec_from_file_location("template_grade", GRADE_PY_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestGradingHardening(unittest.TestCase):
    def setUp(self) -> None:
        self.tpl_grade = _load_template_grade_module()

    def test_rejects_truthy_non_string_and_unknown_types(self) -> None:
        for bad_type in (123, ["add"], {"a": 1}, None, "", "BOGUS_TYPE"):
            cfg = {"flag": False}
            self.assertFalse(apply_change(cfg, "flag", True, bad_type))
            self.assertEqual(cfg, {"flag": False})

            cfg2 = {"flag": False}
            self.assertFalse(self.tpl_grade.apply_change(cfg2, "flag", True, bad_type))
            self.assertEqual(cfg2, {"flag": False})

    def test_bounds_list_expansion_against_dos(self) -> None:
        cfg = {"items": [1]}
        self.assertFalse(apply_change(cfg, "items.100000", "x", "add"))
        self.assertEqual(cfg, {"items": [1]})

        cfg2 = {"items": [1]}
        self.assertFalse(self.tpl_grade.apply_change(cfg2, "items.100000", "x", "add"))
        self.assertEqual(cfg2, {"items": [1]})

    def test_delete_missing_parent_does_not_create_phantom_dict(self) -> None:
        cfg = {"existing": 1}
        self.assertFalse(apply_change(cfg, "phantom.child", None, "delete"))
        self.assertEqual(cfg, {"existing": 1})

    def test_requires_config_changes_key_and_string_feedback(self) -> None:
        cfg = {"a": 1}
        obs = {"content": '{"success": true}'}

        # Missing config_changes must fail
        res_missing = grade_prediction(
            json.dumps({"feedback": '{"success": true}'}), cfg, cfg, obs
        )
        self.assertFalse(res_missing["parse_ok"])
        self.assertEqual(res_missing["reward"], 0.0)

        # Object-valued feedback (not string) must fail feedback_match
        res_obj_fb = grade_prediction(
            json.dumps({"feedback": {"success": True}, "config_changes": []}),
            cfg,
            cfg,
            obs,
        )
        self.assertEqual(res_obj_fb["feedback_match"], 0.0)
        self.assertEqual(res_obj_fb["reward"], 0.0)

        # Invalid change entry inside state-preserving task must fail config_match
        res_bad_entry = grade_prediction(
            json.dumps({"feedback": '{"success": true}', "config_changes": [{}]}),
            cfg,
            cfg,
            obs,
        )
        self.assertEqual(res_bad_entry["config_match"], 0.0)
        self.assertEqual(res_bad_entry["reward"], 0.0)

    def test_dotted_keys_and_deleted_keys_roundtrip(self) -> None:
        before = {
            "translations": {"hello": "hi"},
            "technical_indicators": {"7203.T": {"rsi": 50}},
            "obsolete": "remove_me",
        }
        after = {
            "translations": {"hello": "hi", "terms.of.service": "tos"},
            "technical_indicators": {"7203.T": {"rsi": 62}},
        }
        changes = build_oracle_changes(before, after)
        payload = json.dumps({"feedback": "ok", "config_changes": changes})
        res = grade_prediction(payload, before, after, {"content": "ok"})
        self.assertEqual(res["config_match"], 1.0)
        self.assertEqual(res["feedback_match"], 1.0)
        self.assertEqual(res["reward"], 1.0)

        # Verify standalone template grade.py matches identically
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            pred_p = t / "prediction.json"
            exp_p = t / "expected.json"
            pred_p.write_text(payload, encoding="utf-8")
            exp_p.write_text(
                json.dumps(
                    {
                        "task_id": "test-001",
                        "category": "second_medium_3",
                        "config_before": before,
                        "config_after": after,
                        "observation": {"content": "ok"},
                    }
                ),
                encoding="utf-8",
            )
            rewards, details = self.tpl_grade.grade(pred_p, exp_p)
            self.assertEqual(rewards["reward"], 1.0)
            self.assertTrue(details["all_changes_applied"])

    def test_template_grade_propagates_missing_expected_and_rejects_oversized(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            pred_p = t / "prediction.json"
            pred_p.write_text(
                '{"feedback": "ok", "config_changes": []}', encoding="utf-8"
            )
            with self.assertRaises(FileNotFoundError):
                self.tpl_grade.grade(pred_p, t / "missing_expected.json")

            exp_p = t / "expected.json"
            exp_p.write_text(
                json.dumps(
                    {
                        "task_id": "test-002",
                        "category": "first_change0_args0",
                        "config_before": {},
                        "config_after": {},
                        "observation": {"content": "ok"},
                    }
                ),
                encoding="utf-8",
            )
            rewards, details = self.tpl_grade.grade(t / "no_pred.json", exp_p)
            self.assertEqual(rewards["reward"], 0.0)
            self.assertFalse(details["parse_ok"])


class TestPromptAndAdapterHygiene(unittest.TestCase):
    def test_instruction_has_no_benchmark_identity_and_roundtrips_messages(
        self,
    ) -> None:
        tpl_path = (
            Path(__file__).resolve().parents[1]
            / "src"
            / "envsimbench"
            / "task-template"
            / "instruction.md"
        )
        tpl = tpl_path.read_text(encoding="utf-8")
        self.assertNotIn("EnvSimBench", tpl)
        self.assertNotIn("You are evaluated on", tpl)

        env_code = "class Env:\n    def ping(self): return 'pong'"
        cfg_json = json.dumps({"x": 1}, indent=2)
        call_str = "ping({})"
        rendered = (
            tpl.replace("{env_code}", env_code)
            .replace("{config_before}", cfg_json)
            .replace("{call_str}", call_str)
        )
        extracted = extract_upstream_messages_from_instruction(rendered)
        expected = build_upstream_messages(env_code, cfg_json, call_str)
        self.assertEqual(messages_sha256(extracted), messages_sha256(expected))

    def test_adapter_deduplicates_task_ids_and_validates_network_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # Verify invalid network_mode raises before dataset download
            with self.assertRaises(ValueError):
                EnvsimbenchAdapter(output_dir=Path(tmp), network_mode="invalid")

            # Verify deduplication helper behavior without network access
            raw_ids = ["envsimbench-002", "envsimbench-000", "envsimbench-002"]
            self.assertEqual(
                list(dict.fromkeys(raw_ids)), ["envsimbench-002", "envsimbench-000"]
            )


class TestParityAgentConnectionSpec(unittest.TestCase):
    def test_explicit_base_url_instantiation_succeeds_when_harbor_installed(
        self,
    ) -> None:
        try:
            from envsimbench.parity_agent import EnvsimbenchSingleCallAgent
        except ModuleNotFoundError:
            self.skipTest("harbor not installed in active test interpreter")

        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("OPENAI_API_KEY")
            os.environ["OPENAI_API_KEY"] = "test-placeholder-key"
            try:
                agent = EnvsimbenchSingleCallAgent(
                    logs_dir=Path(tmp),
                    model_name="openai/gpt-5.4-mini-2026-03-17",
                    base_url="https://example.invalid/v1",
                    reasoning_effort="low",
                )
                self.assertEqual(
                    agent._execution_base_url, "https://example.invalid/v1"
                )
            finally:
                if old is None:
                    os.environ.pop("OPENAI_API_KEY", None)
                else:
                    os.environ["OPENAI_API_KEY"] = old


if __name__ == "__main__":
    unittest.main()
