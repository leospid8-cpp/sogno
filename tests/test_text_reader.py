from __future__ import annotations

import shutil
import unittest
from pathlib import Path

from app.tools.text import read_text_file


class TextReaderTests(unittest.TestCase):
    def test_read_text_file_supports_cp1252(self) -> None:
        test_root = Path.cwd() / "workspace" / "test_text_reader"
        if test_root.exists():
            shutil.rmtree(test_root)
        test_root.mkdir(parents=True, exist_ok=True)

        try:
            target = test_root / "sample.txt"
            target.write_bytes("Opción de prueba".encode("cp1252"))
            self.assertEqual(read_text_file(target), "Opción de prueba")
        finally:
            if test_root.exists():
                shutil.rmtree(test_root)


if __name__ == "__main__":
    unittest.main()
