"""Static checks on the main.py of a generated project."""

from __future__ import annotations

import ast

GUI_FRAMEWORKS = {"tkinter", "pygame"}


def _has_main_guard(tree: ast.Module) -> bool:
    for node in tree.body:
        if not isinstance(node, ast.If):
            continue
        test = node.test
        if (
            isinstance(test, ast.Compare)
            and isinstance(test.left, ast.Name)
            and test.left.id == "__name__"
            and any(isinstance(c, ast.Constant) and c.value == "__main__" for c in test.comparators)
        ):
            return True
    return False


def _imports(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


def _main_function(tree: ast.Module) -> ast.FunctionDef | None:
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "main":
            return node
    return None


def find_contract_issues(content: str, framework: str = "none") -> list[str]:
    """Return the ways main.py breaks the contract for its kind of project."""
    try:
        tree = ast.parse(content)
    except SyntaxError as exc:
        return [f"Syntax error in main.py: {exc.msg} (line {exc.lineno})."]

    issues: list[str] = []
    if "add_subparser(" in content:
        issues.append("Invalid argparse API detected: use add_parser(...) instead of add_subparser(...).")

    main_fn = _main_function(tree)
    if main_fn is None:
        issues.append("main.py must define a top-level function main().")
    if not _has_main_guard(tree):
        issues.append('main.py must end with an `if __name__ == "__main__":` block that calls main().')

    framework = (framework or "none").lower()
    imports = _imports(tree)
    if framework in GUI_FRAMEWORKS:
        if framework not in imports:
            issues.append(f"main.py must import {framework}.")
        return issues

    if "argparse" not in imports:
        issues.append("main.py must use argparse to read the command line.")
    if main_fn is not None:
        params = [a.arg for a in main_fn.args.args]
        if not params or params[0] != "argv":
            issues.append("main() must accept an argv parameter: def main(argv=None) -> int.")
    return issues


def _is_special_symbol(char: str) -> bool:
    code = ord(char)
    # Arrows, technical and miscellaneous symbols, chess pieces, dingbats, emoji.
    return 0x2190 <= code <= 0x2BFF or code >= 0x1F000


def find_symbol_issues(source: str, filename: str) -> list[str]:
    """Windows and games: special symbols in strings usually show as empty boxes,
    because the default font (pygame.font.Font(None, ...)) does not contain them."""
    import io
    import tokenize

    found: set[str] = set()
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type == tokenize.STRING:
                found.update(ch for ch in token.string if _is_special_symbol(ch))
                # Escapes such as "♔" become the symbol only once evaluated.
                try:
                    value = ast.literal_eval(token.string)
                except (ValueError, SyntaxError):
                    value = None
                if isinstance(value, str):
                    found.update(ch for ch in value if _is_special_symbol(ch))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return []
    if not found:
        return []
    sample = " ".join(sorted(found)[:6])
    return [
        f"{filename} draws special symbols ({sample}) that the default font cannot show (they appear as empty boxes): "
        "draw them with shapes or plain letters instead."
    ]


def find_gui_test_issues(test_source: str, filename: str) -> list[str]:
    """Windows and games: a test that calls main() opens the window and runs
    the loop forever, so the tests never finish."""
    try:
        tree = ast.parse(test_source)
    except SyntaxError:
        return []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        called = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
        owner = func.value.id if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) else ""
        # unittest.main() and pytest.main() only start the test runner.
        if owner in {"unittest", "pytest"}:
            continue
        if called in {"main", "mainloop", "run_game", "game_loop"}:
            return [
                f"{filename} calls {called}(), which opens the window and runs the game loop forever, so the tests "
                "never finish: test only the rule functions (for example in logic.py), never main() or the loop."
            ]
    return []
