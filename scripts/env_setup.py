"""Fill the values setup.sh owns in an env file. Standard library only.

Two modes: ``--ask`` asks in the terminal for the keys only the user has; without it, the values
setup can work out itself are filled. Only a value that is absent, empty or still the placeholder is
written. Existing values are never replaced, and no value is ever printed.
"""

import base64
import getpass
import os
import re
import secrets
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

# Name, what to ask, and whether the typed value is hidden.
_QUESTIONS = (
    ("TMS_BASE_URL", "URL of the TMS API", False),
    ("TMS_API_KEY", "Your TMS tenant key", True),
    ("LLM_API_KEY", "Your DeepSeek API key", True),
)
# Characters that the env file would read as something else.
_UNSAFE = re.compile(r"""[\s"'#]""")

_PLACEHOLDER = re.compile(r"(?:https://)?your-[a-z0-9\-]*here")


def _line_pattern(name: str) -> re.Pattern[str]:
    return re.compile(rf"^[ \t]*(?:export[ \t]+)?{name}[ \t]*=(.*)$")


def _is_unset(raw: str) -> bool:
    value = raw.strip()
    if value[:1] in ('"', "'"):
        value = value[1:].split(value[0], 1)[0]
    elif value.startswith("#"):
        value = ""
    else:
        value = re.split(r"\s+#", value)[0]
    return not value or bool(_PLACEHOLDER.fullmatch(value))


def fill_env(path: Path, database_url: str) -> list[str]:
    """Returns the names of the variables written."""
    wanted = {
        "DATABASE_URL": lambda: database_url,
        "PII_ENCRYPTION_KEY": lambda: base64.b64encode(secrets.token_bytes(32)).decode(),
    }
    return _fill(path, wanted)


def ask_env(
    path: Path,
    ask: Callable[[str], str] = input,
    ask_hidden: Callable[[str], str] = getpass.getpass,
) -> list[str]:
    """Asks for each unset key; an empty answer leaves it unset. Returns the names written."""

    def question(name: str, text: str, hidden: bool) -> Callable[[], str]:
        def make() -> str:
            while True:
                prompt = f"{name} - {text} (Enter to skip): "
                value = (ask_hidden if hidden else ask)(prompt).strip()
                if not _UNSAFE.search(value):
                    return value
                print("  no spaces, quotes or # allowed, try again")

        return make

    return _fill(path, {name: question(name, text, hidden) for name, text, hidden in _QUESTIONS})


def keep_key(old: Path, new: Path) -> list[str]:
    """Copies the encryption key of ``old`` into ``new``, where it is still unset."""
    name = "PII_ENCRYPTION_KEY"
    pattern = _line_pattern(name)
    found = [m[1] for line in old.read_text(encoding="utf-8").splitlines() if (m := pattern.match(line))]
    if not found or _is_unset(found[-1]):
        return []
    return _fill(new, {name: lambda: found[-1].strip()})


def _fill(path: Path, wanted: dict[str, Callable[[], str]]) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    written = []
    for name, make in wanted.items():
        pattern = _line_pattern(name)
        matches = [i for i, line in enumerate(lines) if pattern.match(line.rstrip("\r\n"))]
        if matches:
            last = matches[-1]  # the last definition is the one that is read
            if not _is_unset(pattern.match(lines[last].rstrip("\r\n"))[1]):
                continue
            if not (value := make()):
                continue
            lines[last] = f"{name}={value}\n"
        else:
            if not (value := make()):
                continue
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += "\n"
            lines.append(f"{name}={value}\n")
        written.append(name)
    if written:
        _replace(path, "".join(lines))
    return written


def _replace(path: Path, content: str) -> None:
    target = path.resolve()  # keep a symlinked .env a symlink
    mode = target.stat().st_mode & 0o777
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".env.")  # .env.* is gitignored
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
        os.chmod(tmp, mode)
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main() -> None:
    if len(sys.argv) == 4 and sys.argv[1] == "--keep-key":
        if keep_key(Path(sys.argv[2]), Path(sys.argv[3])):
            print("env: kept PII_ENCRYPTION_KEY, the database needs it")
        return
    if len(sys.argv) != 3:
        sys.exit("usage: env_setup.py ENV_FILE DATABASE_URL | env_setup.py --ask ENV_FILE")
    if sys.argv[1] == "--ask":
        if not sys.stdin.isatty():
            print("env: no terminal to ask in, add your keys to the env file by hand")
            return
        try:
            written = ask_env(Path(sys.argv[2]))
        except (EOFError, KeyboardInterrupt):
            sys.exit("\nenv: stopped, nothing written")
        print(f"env: saved {', '.join(written)}" if written else "env: no new keys saved")
        return
    written = fill_env(Path(sys.argv[1]), sys.argv[2])
    print(f"env: filled {', '.join(written)}" if written else "env: nothing to fill")


if __name__ == "__main__":
    main()
