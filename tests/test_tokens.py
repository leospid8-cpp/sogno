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
        answer = "=== FILE: main.py ===\nx = 1\n=== END FILE ==="
        ok = json.dumps({"choices": [{"message": {"content": answer}, "finish_reason": "stop"}]})

        def fake_post(url, json=None, headers=None, timeout=None):
            sent.append(json)
            code, body = (413, TOO_LARGE) if len(sent) == 1 else (200, ok)
            return httpx.Response(code, text=body, request=httpx.Request("POST", url))

        original = llm.httpx.post
        llm.httpx.post = fake_post
        self.addCleanup(setattr, llm.httpx, "post", original)
        client = GroqClient(AppConfig(project_root=Path.cwd(), api_key="k", groq_model="m"))
        self.assertIn("x = 1", client.generate_text("prompt", ""))
        self.assertLess(sent[1]["max_tokens"], sent[0]["max_tokens"])
        self.assertEqual(GroqClient.token_limits["m"], 8000)

        # The next request already respects the learned limit.
        payload = client._fit_to_limit({"model": "m", "max_tokens": 8000, "messages": [{"content": "x" * 16000}]})
        self.assertLessEqual(payload["max_tokens"], 8000 - 5000)


DAILY = json.dumps({"error": {
    "message": "Rate limit reached for model `m` on tokens per day (TPD): Limit 200000, Used 199443, Requested 2052. "
               "Please try again in 10m45.84s.", "type": "tokens", "code": "rate_limit_exceeded"}})
OK_TEXT = json.dumps({"choices": [{"message": {"content": "=== FILE: main.py ===\nx = 1\n=== END FILE ==="}, "finish_reason": "stop"}]})


class BackupRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        llm._exhausted_until.clear()
        llm._pause_until.clear()
        self.addCleanup(llm._exhausted_until.clear)
        self.notices = []
        original_notify = llm.notify
        llm.notify = self.notices.append
        self.addCleanup(setattr, llm, "notify", original_notify)

    def _fake(self, answer):
        sent = []

        def fake_post(url, json=None, headers=None, timeout=None):
            sent.append((headers["Authorization"], json["model"]))
            code, body = answer(headers["Authorization"], json["model"])
            return httpx.Response(code, text=body, request=httpx.Request("POST", url))

        original = llm.httpx.post
        llm.httpx.post = fake_post
        self.addCleanup(setattr, llm.httpx, "post", original)
        return sent

    def test_retry_time_with_minutes(self) -> None:
        self.assertAlmostEqual(llm._parse_retry_seconds(DAILY), 645.84, places=2)
        self.assertAlmostEqual(llm._parse_retry_seconds('{"m":"try again in 4.5s"}'), 4.5)

    def test_daily_limit_moves_to_the_backup_key(self) -> None:
        sent = self._fake(lambda auth, model: (429, DAILY) if auth == "Bearer main" else (200, OK_TEXT))
        config = AppConfig(project_root=Path.cwd(), api_key="main", api_keys=["main", "backup"], groq_model="m")
        self.assertIn("x = 1", GroqClient(config).generate_text("p", ""))
        self.assertEqual([a for a, _ in sent], ["Bearer main", "Bearer backup"])
        self.assertTrue(any("riserva" in n for n in self.notices))

    def test_then_moves_to_a_backup_model(self) -> None:
        sent = self._fake(lambda auth, model: (429, DAILY) if model == "m" else (200, OK_TEXT))
        config = AppConfig(project_root=Path.cwd(), api_key="main", groq_model="m", fallback_models=["other"])
        GroqClient(config).generate_text("p", "")
        self.assertEqual(sent[-1][1], "other")
        self.assertEqual(config.groq_model, "other")

    def test_output_limit_lowers_max_tokens(self) -> None:
        otpm = json.dumps({"error": {"message": "Request too large for model `q` on output tokens per minute (OTPM): "
                                                "Limit 1000, Requested 1024.", "code": "rate_limit_exceeded"}})
        sizes = []

        def answer(auth, model):
            return (429, otpm) if not sizes or sizes[-1] > 1000 else (200, OK_TEXT)

        sent = self._fake(lambda auth, model: answer(auth, model))
        original = llm.httpx.post

        def recording(url, json=None, headers=None, timeout=None):
            sizes.append(json["max_tokens"])
            return original(url, json=json, headers=headers, timeout=timeout)

        llm.httpx.post = recording
        GroqClient.output_limits.clear()
        self.addCleanup(GroqClient.output_limits.clear)
        config = AppConfig(project_root=Path.cwd(), api_key="main", groq_model="q")
        self.assertIn("x = 1", GroqClient(config).generate_text("p", ""))
        self.assertLessEqual(sizes[-1], 980)
        self.assertEqual(GroqClient.output_limits["q"], 1000)
        self.assertTrue(sent)

    def test_all_routes_used_is_a_clear_fatal_error(self) -> None:
        self._fake(lambda auth, model: (429, DAILY))
        config = AppConfig(project_root=Path.cwd(), api_key="main", api_keys=["main", "backup"], groq_model="m")
        with self.assertRaises(RuntimeError) as ctx:
            GroqClient(config).generate_text("p", "")
        self.assertIn("retries exhausted", str(ctx.exception))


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

            # A test that already fails becomes the first step of the change.
            broken = config.generated_project_dir / "tests" / "test_broken.py"
            broken.write_text("import unittest\n\n\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.assertEqual((0, 1), (0, 0))\n", encoding="utf-8")
            state["user_feedback"] = "aggiungi il punteggio"
            steps = list(run_steps(config, state, refine=True))
            first_tasks = steps[0][1]["tasks"]
            self.assertEqual(first_tasks[0]["id"], "refine-0")
            self.assertIn("tests/test_broken.py", first_tasks[0]["files"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
