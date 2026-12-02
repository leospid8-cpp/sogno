"""Small reusable widgets."""

from __future__ import annotations

import keyword
import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from app.gui import theme


def _fmt(color: str, bold: bool = False, italic: bool = False) -> QTextCharFormat:
    fmt = QTextCharFormat()
    fmt.setForeground(QColor(color))
    if bold:
        fmt.setFontWeight(600)
    fmt.setFontItalic(italic)
    return fmt


class PythonHighlighter(QSyntaxHighlighter):
    """Light syntax colouring for the code viewer."""

    def __init__(self, document) -> None:
        super().__init__(document)
        self.enabled = True
        kw = r"\b(" + "|".join(keyword.kwlist) + r")\b"
        self.rules = [
            (re.compile(kw), _fmt("#c4a7ff", bold=True)),
            (re.compile(r"\b(self|True|False|None)\b"), _fmt("#fca5a5")),
            (re.compile(r"\b[0-9]+(\.[0-9]+)?\b"), _fmt("#fdba74")),
            (re.compile(r"\bdef\s+(\w+)|\bclass\s+(\w+)"), _fmt("#7dd3fc")),
            (re.compile(r"@\w+"), _fmt("#7dd3fc")),
            (re.compile(r"(\"[^\"\n]*\"|'[^'\n]*')"), _fmt("#86efac")),
            (re.compile(r"#[^\n]*"), _fmt(theme.MUTED, italic=True)),
        ]

    def highlightBlock(self, text: str) -> None:  # noqa: N802 - Qt API
        if not self.enabled:
            return
        for pattern, fmt in self.rules:
            for match in pattern.finditer(text):
                start, end = match.span()
                self.setFormat(start, end - start, fmt)


class AgentStep(QWidget):
    """One row of the agent pipeline: a dot, a name and what it is doing."""

    STATES = {
        "idle": (theme.BORDER, theme.MUTED),
        "active": (theme.ACCENT, theme.TEXT),
        "done": (theme.OK, theme.TEXT),
        "error": (theme.ERROR, theme.TEXT),
        "skipped": (theme.SURFACE_2, theme.MUTED),
    }

    def __init__(self, name: str, description: str) -> None:
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 3, 0, 3)
        layout.setSpacing(10)
        self.dot = QLabel()
        self.dot.setFixedSize(12, 12)
        layout.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(0)
        self.name = QLabel(name)
        self.description = QLabel(description)
        self.description.setObjectName("muted")
        self.description.setWordWrap(False)
        self.description.setToolTip(description)
        # Ignored width: a long description must never make the column wider.
        self.description.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        texts.addWidget(self.name)
        texts.addWidget(self.description)
        layout.addLayout(texts, 1)
        self.set_state("idle")

    def set_state(self, state: str) -> None:
        self.current = state
        dot, text = self.STATES[state]
        self.dot.setStyleSheet(f"background: {dot}; border-radius: 6px;")
        weight = 600 if state == "active" else 400
        self.name.setStyleSheet(f"color: {text}; font-weight: {weight};")


def panel() -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("panel")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(16, 14, 16, 14)
    layout.setSpacing(10)
    return frame, layout


def section(text: str) -> QLabel:
    label = QLabel(text.upper())
    label.setObjectName("section")
    return label
