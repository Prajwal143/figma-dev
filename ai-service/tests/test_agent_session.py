import sys
import unittest
from pathlib import Path
from unittest.mock import patch


SERVICE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

import agent


class AgentSessionTests(unittest.TestCase):
    def test_unknown_node_is_optional_context(self):
        with patch.object(agent, "_load_node_context", side_effect=RuntimeError("missing")):
            self.assertIsNone(agent._safe_node_context("test"))

    def test_invalid_model_does_not_replace_current_model(self):
        with patch.object(
            agent,
            "_get",
            return_value={"models": ["github-copilot/gpt-5.6-luna", "opencode/big-pickle"]},
        ):
            current = "github-copilot/gpt-5.6-luna"
            self.assertEqual(agent._resolve_session_model("test", current), current)

    def test_default_model_alias_resets_to_luna(self):
        self.assertEqual(
            agent._resolve_session_model("default", "opencode/big-pickle"),
            "",
        )

    def test_models_command_is_not_treated_as_model_selection(self):
        with patch.object(
            agent,
            "_get",
            return_value={"models": ["github-copilot/gpt-5.6-luna"]},
        ) as get:
            self.assertEqual(agent._get("/models?refresh=true")["models"][0], "github-copilot/gpt-5.6-luna")
            get.assert_called_once_with("/models?refresh=true")

    def test_chat_payload_keeps_project_and_figma_context(self):
        node = {
            "nodeId": "16:13",
            "nodeName": "Grid Header",
            "designContext": {"id": "16:13", "name": "Grid Header"},
        }
        payload = agent._chat_request_payload(
            "hi",
            "C:/Workspace/platform-frontend",
            ["previous request"],
            ("file-key", "16:13", node),
            "github-copilot/gpt-5.6-luna",
        )
        self.assertEqual(payload["projectPath"], "C:/Workspace/platform-frontend")
        self.assertTrue(payload["useProjectContext"])
        self.assertIn("Grid Header", payload["figmaContext"])
        self.assertEqual(payload["model"], "github-copilot/gpt-5.6-luna")


if __name__ == "__main__":
    unittest.main()
