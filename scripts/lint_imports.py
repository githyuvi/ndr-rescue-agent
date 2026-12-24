"""Run import-linter on .importlinter, leaving out app modules that do not exist yet."""

import configparser
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_MODULE_LISTS = ("source_modules", "forbidden_modules", "protected_modules", "allowed_importers")


def exists(module: str, root: Path = ROOT) -> bool:
    if module.split(".")[0] != "app" or "*" in module:
        return True
    path = root.joinpath(*module.split("."))
    return path.with_suffix(".py").is_file() or (path / "__init__.py").is_file()


def filtered(config: configparser.ConfigParser, root: Path = ROOT) -> list[str]:
    """Edits ``config`` in place and returns the module names left out."""
    skipped: set[str] = set()
    for section in [s for s in config.sections() if s.startswith("importlinter:contract:")]:
        for key in _MODULE_LISTS:
            if key not in config[section]:
                continue
            names = config[section][key].split()
            kept = [name for name in names if exists(name, root)]
            skipped.update(set(names) - set(kept))
            if not kept and key == "allowed_importers":
                kept = ["app.core"]  # nobody else may import it yet; app.core imports nothing
            if not kept:
                config.remove_section(section)
                break
            config[section][key] = "\n" + "\n".join(kept)
    return sorted(skipped)


def main() -> None:
    config = configparser.ConfigParser()
    config.read(ROOT / ".importlinter", encoding="utf-8")
    skipped = filtered(config)
    if skipped:
        print(f"not written yet, left out of the rules: {', '.join(skipped)}")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "importlinter.ini"
        with path.open("w", encoding="utf-8") as handle:
            config.write(handle)
        linter = Path(sys.executable).parent / "lint-imports"
        sys.exit(subprocess.call([str(linter), "--no-cache", str(path)], cwd=ROOT))


if __name__ == "__main__":
    main()
