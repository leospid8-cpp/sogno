"""Safe text reading helpers for Windows-friendly decoding."""

from __future__ import annotations

from pathlib import Path


TEXT_ENCODINGS = ("utf-8", "utf-8-sig", "cp1252", "latin-1")


def read_text_file(path: Path) -> str:
    """Read text trying a small list of common encodings."""

    last_error: UnicodeDecodeError | None = None

    for encoding in TEXT_ENCODINGS:
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError as exc:
            last_error = exc

    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        raise
    except Exception as exc:
        if last_error is not None:
            raise last_error from exc
        raise
