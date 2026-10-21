import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SERVICE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from services import llm


class OpenCodeBackendTests(unittest.TestCase):
    def test_parse_opencode_jsonl_text_events(self):
        output = "\n".join(
            [
                json.dumps({"type": "step_start", "part": {}}),
                json.dumps({"type": "text", "part": {"text": "first"}}),
                json.dumps({"type": "text", "part": {"text": " second"}}),
                json.dumps({"type": "step_finish", "part": {}}),
            ]
        )

        self.assertEqual(llm.LLMService._parse_opencode_output(output), "first second")


    def test_parse_opencode_jsonl_error_event(self):
        output = json.dumps(
            {"type": "error", "error": {"data": {"message": "model unavailable"}}}
        )

        with self.assertRaisesRegex(RuntimeError, "model unavailable"):
            llm.LLMService._parse_opencode_output(output)

    def test_stale_config_model_matches_renamed_catalog_model(self):
        self.assertEqual(
            llm._resolve_catalog_model(
                "github-copilot/claude-sonnet-4-6",
                ["github-copilot/claude-sonnet-4.6", "opencode/big-pickle"],
            ),
            "github-copilot/claude-sonnet-4.6",
        )

    def test_default_model_is_luna_when_no_config_is_available(self):
        with patch.dict(os.environ, {"OPENCODE_MODEL": ""}, clear=False), patch.object(
            llm, "_read_opencode_config_model", return_value=""
        ), patch.object(
            llm, "_available_opencode_models", return_value=["github-copilot/gpt-5.6-luna"]
        ):
            self.assertEqual(llm.configured_model(), "github-copilot/gpt-5.6-luna")


    def test_opencode_completion_uses_selected_model(self):
        calls = {}

        class Result:
            returncode = 0
            stdout = json.dumps({"type": "text", "part": {"text": "OK"}})
            stderr = ""

        def fake_run(command, **kwargs):
            calls["command"] = command
            calls["input"] = kwargs["input"]
            return Result()

        with tempfile.TemporaryDirectory() as project_path, patch.dict(
            os.environ,
            {
                "OPENCODE_MODEL": "provider/model",
            },
            clear=False,
        ), patch.object(llm, "opencode_binary", return_value="/usr/local/bin/opencode"), patch.object(
            llm, "_available_opencode_models", return_value=[]
        ), patch.object(
            llm.subprocess, "run", side_effect=fake_run
        ):
            service = llm.LLMService()
            result = asyncio.run(
                service.complete(
                    "system prompt",
                    "user prompt",
                    project_path=project_path,
                )
            )

        self.assertEqual(result, "OK")
        self.assertEqual(calls["command"][:5], [
            "/usr/local/bin/opencode",
            "run",
            "--format",
            "json",
            "--agent",
        ])
        self.assertIn("--pure", calls["command"])
        self.assertIn("--auto", calls["command"])
        self.assertIn("--agent", calls["command"])
        self.assertIn("--model", calls["command"])
        self.assertIn("provider/model", calls["command"])
        self.assertTrue(calls["command"][-1].endswith("user prompt"))
        self.assertIsNone(calls["input"])

    def test_large_opencode_prompt_uses_file_attachment(self):
        calls = {}

        class Result:
            returncode = 0
            stdout = json.dumps({"type": "text", "part": {"text": "OK"}})
            stderr = ""

        def fake_run(command, **kwargs):
            calls["command"] = command
            calls["input"] = kwargs["input"]
            return Result()

        with tempfile.TemporaryDirectory() as project_path, patch.dict(
            os.environ,
            {
                "LLM_PROVIDER": "opencode",
                "OPENCODE_MODEL": "opencode/big-pickle",
                "OPENCODE_ARG_MAX": "10",
            },
            clear=False,
        ), patch.object(llm, "opencode_binary", return_value="/usr/local/bin/opencode"), patch.object(
            llm, "_available_opencode_models", return_value=[]
        ), patch.object(
            llm.subprocess, "run", side_effect=fake_run
        ):
            result = asyncio.run(
                llm.LLMService().complete("system prompt", "large user prompt " + ("x" * 1500), project_path=project_path)
            )

        self.assertEqual(result, "OK")
        self.assertIn("--file", calls["command"])
        self.assertIsNone(calls["input"])
        attachment = calls["command"][calls["command"].index("--file") + 1]
        self.assertFalse(Path(attachment).exists())


if __name__ == "__main__":
    unittest.main()
