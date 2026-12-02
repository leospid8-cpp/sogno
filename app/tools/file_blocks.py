"""Read and write the plain-text format the builder uses for code.

    SUMMARY: one line about what was done
    === FILE: main.py ===
    ...full content...
    === END FILE ===

Code travels as plain text, so quotes, backslashes and long files need no
escaping (inside JSON they often broke the model's answer).
"""

from __future__ import annotations

import re

_START = re.compile(r"^[ \t]*={3,}[ \t]*FILE:[ \t]*(?P<path>[^\n=]+?)[ \t]*={3,}[ \t]*$", re.MULTILINE)
_END = re.compile(r"^[ \t]*={3,}[ \t]*END[ \t]*FILE[ \t]*={3,}[ \t]*$", re.MULTILINE)
_FENCE = re.compile(r"^\s*```[\w+-]*[ \t]*\n(?P<body>.*?)\n?```\s*$", re.DOTALL)


def format_file_blocks(files: list[dict[str, str]], summary: str = "") -> str:
    parts = [f"SUMMARY: {summary}"] if summary else []
    for item in files:
        parts.append(f"=== FILE: {item['path']} ===\n{item['content'].rstrip()}\n=== END FILE ===")
    return "\n".join(parts) + "\n"


def _strip_fence(content: str) -> str:
    match = _FENCE.match(content)
    return match.group("body") if match else content


def parse_file_blocks(text: str) -> tuple[list[dict[str, str]], str]:
    """Return ([{path, content}], summary). A block without its END line
    (an answer cut short) is still read up to the end of the text."""
    summary = ""
    summary_match = re.search(r"^\s*SUMMARY:\s*(.+)$", text, re.MULTILINE)
    if summary_match:
        summary = summary_match.group(1).strip()

    files: list[dict[str, str]] = []
    starts = list(_START.finditer(text))
    for index, start in enumerate(starts):
        limit = starts[index + 1].start() if index + 1 < len(starts) else len(text)
        end = _END.search(text, start.end(), limit)
        body = text[start.end() : end.start() if end else limit]
        content = _strip_fence(body.strip("\n")).rstrip() + "\n"
        path = start.group("path").strip().strip("`'\"").replace("\\", "/")
        files.append({"path": path, "content": content})

    if not files:
        # Some models ignore the markers and answer with a single fenced block.
        fence = re.search(r"```(?:python|py)?[ \t]*\n(.*?)```", text, re.DOTALL)
        if fence:
            files.append({"path": "", "content": fence.group(1).rstrip() + "\n"})
    return files, summary
