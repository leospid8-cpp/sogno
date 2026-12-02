"""Tests for the plain-text code format and the builder that reads it."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from app.agents.builder_agent import BuilderAgent
from app.config import AppConfig
import app.llm as llm_module
from app.llm import GroqClient, is_fatal_service_error
from app.tools.file_blocks import format_file_blocks, parse_file_blocks

TRICKY = 'print("quotes \\" and backslashes \\\\ and {braces}")\npath = r"C:\\temp"\n'


class FileBlockTests(unittest.TestCase):
    def test_round_trip_keeps_tricky_code(self) -> None:
        text = format_file_blocks([{"path": "main.py", "content": TRICKY}, {"path": "README.md", "content": "# Hi\n"}], "done")
        files, summary = parse_file_blocks(text)
        self.assertEqual(summary, "done")
        self.assertEqual(files[0], {"path": "main.py", "content": TRICKY})
        self.assertEqual(files[1]["path"], "README.md")

    def test_fences_inside_a_block_are_removed(self) -> None:
        files, _ = parse_file_blocks("=== FILE: main.py ===\n```python\nx = 1\n```\n=== END FILE ===\n")
        self.assertEqual(files[0]["content"], "x = 1\n")

    def test_block_cut_short_is_still_read(self) -> None:
        files, _ = parse_file_blocks("SUMMARY: s\n=== FILE: main.py ===\nx = 1\ny = 2\n")
        self.assertEqual(files[0]["content"], "x = 1\ny = 2\n")

    def test_single_fence_without_markers(self) -> None:
        files, _ = parse_file_blocks("Here it is:\n```python\nx = 1\n```\n")
        self.assertEqual(files, [{"path": "", "content": "x = 1\n"}])


class FakeClient(GroqClient):
    def __init__(self, config: AppConfig, answer: str = "", error: Exception | None = None) -> None:
        super().__init__(config)
        self.answer = answer
        self.error = error

    def generate_text(self, prompt: str, fallback: str, max_continuations: int = 2) -> str:
        if self.error:
            raise self.error
        return self.answer


class BuilderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.config = AppConfig(project_root=Path.cwd(), workspace_root=self.tmp)
        self.config.ensure_directories()
        self.state = {
            "spec": {"goal": "demo", "framework": "none", "file_structure": ["main.py", "README.md"]},
            "tasks": [{"id": "task-1", "title": "t", "files": ["main.py", "README.md"]}],
            "current_task_index": 0,
            "attempt_count": 0,
        }

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, client: GroqClient) -> dict:
        return BuilderAgent(client, self.config).run(self.state)

    def test_writes_files_from_text_answer(self) -> None:
        answer = format_file_blocks([{"path": "main.py", "content": TRICKY}, {"path": "README.md", "content": "# x\n"}], "ok")
        result = self._run(FakeClient(self.config, answer))
        self.assertEqual((self.config.generated_project_dir / "main.py").read_text(encoding="utf-8"), TRICKY)
        self.assertNotIn("builder_error", result["last_builder_output"])

    def test_missing_file_is_not_replaced_by_a_placeholder(self) -> None:
        answer = format_file_blocks([{"path": "README.md", "content": "# x\n"}])
        self._run(FakeClient(self.config, answer))
        self.assertFalse((self.config.generated_project_dir / "main.py").exists())

    def test_unreadable_answer_becomes_a_format_error(self) -> None:
        result = self._run(FakeClient(self.config, "sorry, I cannot"))
        self.assertIn("format", result["last_builder_output"]["builder_error"])

    def test_service_error_is_marked(self) -> None:
        result = self._run(FakeClient(self.config, error=RuntimeError("Groq returned HTTP 500: boom")))
        self.assertTrue(result["last_builder_output"]["service_error"])

    def test_fatal_error_stops_the_run(self) -> None:
        with self.assertRaises(RuntimeError):
            self._run(FakeClient(self.config, error=RuntimeError("Groq authentication failed: check GROQ_API_KEY.")))
        self.assertTrue(is_fatal_service_error("Groq model not found: x"))


class ContinuationTests(unittest.TestCase):
    def test_cut_answer_is_continued_and_joined(self) -> None:
        config = AppConfig(project_root=Path.cwd(), api_key="test")
        client = GroqClient(config)
        replies = [("=== FILE: main.py ===\nx = ", "length"), ("1\n=== END FILE ===\n", "stop")]
        sent = []

        def fake_call(payload, api_key):
            sent.append(payload)
            content, reason = replies[len(sent) - 1]
            return json.dumps({"choices": [{"message": {"content": content}, "finish_reason": reason}]})

        client._call_api = fake_call
        text = client.generate_text("prompt", "")
        self.assertEqual(parse_file_blocks(text)[0][0]["content"], "x = 1\n")
        self.assertEqual(len(sent), 2)
        self.assertNotIn("response_format", sent[0])


class RateLimitTests(unittest.TestCase):
    def _client_with(self, responses):
        import httpx

        import app.llm as llm

        config = AppConfig(project_root=Path.cwd(), api_key="test")
        client = GroqClient(config)
        sent = []

        def fake_post(url, json=None, headers=None, timeout=None):
            sent.append(json)
            code, body = responses[min(len(sent) - 1, len(responses) - 1)]
            return httpx.Response(code, text=body, request=httpx.Request("POST", url))

        self._orig = (llm.httpx.post, llm.time.sleep)
        llm.httpx.post = fake_post
        llm.time.sleep = lambda s: None
        self.addCleanup(lambda: setattr(llm.httpx, "post", self._orig[0]))
        self.addCleanup(lambda: setattr(llm.time, "sleep", self._orig[1]))
        return client, sent

    def test_persistent_rate_limit_stops_with_a_fatal_error(self) -> None:
        client, sent = self._client_with([(429, '{"error":{"message":"try again in 1s"}}')])
        with self.assertRaises(RuntimeError) as ctx:
            client.generate_text("p", "")
        self.assertTrue(is_fatal_service_error(str(ctx.exception)))
        self.assertLessEqual(len(sent), llm_module.RATE_LIMIT_WAITS + 1)

    def test_request_too_large_asks_for_fewer_tokens(self) -> None:
        answer = "=== FILE: main.py ===\nx = 1\n=== END FILE ==="
        ok = json.dumps({"choices": [{"message": {"content": answer}, "finish_reason": "stop"}]})
        client, sent = self._client_with([(413, '{"error":{"message":"Request too large"}}'), (200, ok)])
        text = client.generate_text("p", "")
        self.assertIn("x = 1", text)
        self.assertLess(sent[1]["max_tokens"], sent[0]["max_tokens"])


if __name__ == "__main__":
    unittest.main()
