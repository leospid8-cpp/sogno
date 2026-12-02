"""Minimal file contents used when the model gives no usable answer (and in mock runs).

Every main.py produced here respects the contract checked by the reviewer.
"""

from __future__ import annotations

_CLI_MAIN = '''"""{goal}."""

import argparse


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="{goal}")
    parser.parse_args(argv)
    print("{goal}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

_TKINTER_MAIN = '''"""{goal}."""

import tkinter as tk


def main() -> int:
    root = tk.Tk()
    root.title("{title}")
    tk.Label(root, text="{goal}").pack(padx=24, pady=24)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

_PYGAME_MAIN = '''"""{goal}."""

import pygame


def main() -> int:
    pygame.init()
    screen = pygame.display.set_mode((640, 480))
    pygame.display.set_caption("{title}")
    clock = pygame.time.Clock()
    running = True
    while running:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
        screen.fill((20, 20, 30))
        pygame.display.flip()
        clock.tick(60)
    pygame.quit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

_CLI_TEST = '''import unittest

import main


class MainTests(unittest.TestCase):
    def test_help_exits_cleanly(self) -> None:
        with self.assertRaises(SystemExit) as ctx:
            main.main(["--help"])
        self.assertEqual(ctx.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
'''

_IMPORT_TEST = '''import unittest


class MainTests(unittest.TestCase):
    def test_module_imports(self) -> None:
        import main

        self.assertTrue(callable(main.main))


if __name__ == "__main__":
    unittest.main()
'''


def fallback_content(path: str, spec: dict) -> str:
    goal = str(spec.get("goal", "Generated project")).replace("\\", "/").replace('"', "'").replace("\n", " ")
    project_name = spec.get("project_name", "project")
    framework = str(spec.get("framework", "none")).lower()

    if path == "README.md":
        return f"# {project_name}\n\n{goal}\n"
    if path == "requirements.txt":
        if framework == "pygame":
            return "pygame\n"
        return "# No external dependencies required.\n"
    if path.endswith(".py"):
        if "test" in path.lower():
            return _CLI_TEST if framework == "none" else _IMPORT_TEST
        if path == "main.py":
            template = {"tkinter": _TKINTER_MAIN, "pygame": _PYGAME_MAIN}.get(framework, _CLI_MAIN)
            return template.format(goal=goal, title=goal[:40])
        return f'"""{goal}."""\n'
    return f"{goal}\n"
