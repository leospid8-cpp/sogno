"""Tests for staying under Groq's tokens-per-minute limits and for small prompts."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

import httpx

import app.llm as llm
from app.config import AppConfig
from app.llm import GroqClient, groq_error_message
from app.runner import run_steps
from app.state import create_initial_state
from app.tools.filesystem import project_context

TOO_LARGE = json.dumps({"error": {
    "message": "Request too large for model `m` in organization `org_SECRET123` service tier `on_demand` on tokens per "
               "minute (TPM): Limit 8000, Requested 8653, please reduce your message size. Need more tokens? Upgrade at https://x.y/z",
    "type": "tokens", "code": "rate_limit_exceeded"}})


class TokenLimitTests(unittest.TestCase):
    def setUp(self) -> None:
        GroqClient.token_limits.clear()
        self.addCleanup(GroqClient.token_limits.clear)

    def test_error_message_hides_account_data(self) -> None:
        text = groq_error_message(TOO_LARGE)
        self.assertNotIn("org_", text)
        self.assertNotIn("organization", text)
        self.assertNotIn("http", text)
        self.assertIn("Limit 8000, Requested 8653", text)

    def test_too_large_learns_the_limit_and_asks_for_less(self) -> None:
        sent = []
        ok = json.dumps({"choices": [{"message": {"content": '{"a": 1}'}, "finish_reason": "stop"}]})

        def fake_post(url, json=None, headers=None, timeout=None):
            sent.append(json)
            code, body = (413, TOO_LARGE) if len(sent) == 1 else (200, ok)
            return httpx.Response(code, text=body, request=httpx.Request("POST", url))

        original = llm.httpx.post
        llm.httpx.post = fake_post
        self.addCleanup(setattr, llm.httpx, "post", original)
        client = GroqClient(AppConfig(project_root=Path.cwd(), api_key="k", groq_model="m"))
        self.assertEqual(client.generate_json("prompt", {}), {"a": 1})
        self.assertLess(sent[1]["max_tokens"], sent[0]["max_tokens"])
        self.assertEqual(GroqClient.token_limits["m"], 8000)

        # The next request already respects the learned limit.
        payload = client._fit_to_limit({"model": "m", "max_tokens": 8000, "messages": [{"content": "x" * 16000}]})
        self.assertLessEqual(payload["max_tokens"], 8000 - 5000)


class ContextTests(unittest.TestCase):
    def test_other_files_become_an_outline(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        try:
            body = "\n".join(f"    x{i} = {i}" for i in range(400))
            (tmp / "main.py").write_text(f"import pygame\n\n\ndef main():\n{body}\n", encoding="utf-8")
            (tmp / "logic.py").write_text(f"WIDTH = 8\n\n\nclass Board:\n    def moves(self):\n{body}\n", encoding="utf-8")
            context = {item["path"]: item["content"] for item in project_context(tmp, ["main.py"])}
            self.assertIn("x399", context["main.py"])
            self.assertIn("outline only", context["logic.py"])
            self.assertIn("class Board:", context["logic.py"])
            self.assertNotIn("x399", context["logic.py"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class RefineTests(unittest.TestCase):
    def test_refine_cycle_runs_on_an_existing_project(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        try:
            config = AppConfig(project_root=Path.cwd(), workspace_root=tmp, use_mock_llm=True)
            state = {}
            for _name, state in run_steps(config, create_initial_state("Un piccolo gioco con Pygame", config)):
                pass
            state["user_feedback"] = "rendi la finestra ridimensionabile"
            names = [name for name, _ in run_steps(config, state, refine=True)]
            self.assertEqual(names[0], "refiner")
            self.assertEqual(names[-1], "done")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
