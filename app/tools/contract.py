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
