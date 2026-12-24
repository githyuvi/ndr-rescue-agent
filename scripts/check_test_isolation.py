"""Fail when the unit and integration suites are not independent (DEV-002)."""

import ast
import sys
from pathlib import Path

SUITES = ("unit", "integration")


def _imported(path: Path, parts: tuple[str, ...]) -> list[str]:
    """Imported names. ``parts`` is the repo-relative path, used to resolve relative imports."""
    names = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # relative: resolve against the file's package
                base = parts[: len(parts) - node.level]
                module = ".".join([*base, *(node.module or "").split(".")]).strip(".")
            else:
                module = node.module or ""
            names += [f"{module}.{alias.name}" for alias in node.names]
    return names


def violations(root: Path) -> list[str]:
    tests = root / "tests"
    found = [
        f"tests/{name} must not exist: the suites share no code"
        for name in ("fakes", "conftest.py", "contract", "helpers", "common", "shared")
        if (tests / name).exists()
    ]
    for suite in SUITES:
        others = [f"tests.{other}" for other in SUITES if other != suite]
        for path in sorted((tests / suite).rglob("*.py")):
            relative = path.relative_to(root)
            for name in _imported(path, relative.parts):
                # also catches "from unit import x" style imports
                dotted = name if name.startswith("tests.") else f"tests.{name}"
                if any(dotted == o or dotted.startswith(o + ".") for o in others):
                    found.append(f"{relative} imports from another suite: {name}")
    return found


def main() -> None:
    found = violations(Path(__file__).resolve().parents[1])
    for line in found:
        print(line, file=sys.stderr)
    sys.exit(1 if found else 0)


if __name__ == "__main__":
    main()
