"""Fill the values setup.sh owns in an env file. Standard library only.

Only a value that is absent, empty or still the placeholder is written. Existing values are never
replaced, and no value is ever printed.
"""

import base64
import os
import re
import secrets
import sys
import tempfile
from pathlib import Path

_PLACEHOLDER = re.compile(r"your-[a-z0-9\-]*here")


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
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    wanted = {
        "DATABASE_URL": lambda: database_url,
        "PII_ENCRYPTION_KEY": lambda: base64.b64encode(secrets.token_bytes(32)).decode(),
    }
    written = []
    for name, make in wanted.items():
        pattern = _line_pattern(name)
        matches = [i for i, line in enumerate(lines) if pattern.match(line.rstrip("\r\n"))]
        if matches:
            last = matches[-1]  # the last definition is the one that is read
            if not _is_unset(pattern.match(lines[last].rstrip("\r\n"))[1]):
                continue
            lines[last] = f"{name}={make()}\n"
        else:
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += "\n"
            lines.append(f"{name}={make()}\n")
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
    if len(sys.argv) != 3:
        sys.exit("usage: env_setup.py ENV_FILE DATABASE_URL")
    written = fill_env(Path(sys.argv[1]), sys.argv[2])
    print(f"env: filled {', '.join(written)}" if written else "env: nothing to fill")


if __name__ == "__main__":
    main()
