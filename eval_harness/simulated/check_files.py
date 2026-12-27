"""``python -m eval_harness.simulated.check_files [file ...]``: are the case and event files well formed?"""

import sys
from collections import Counter
from pathlib import Path

import yaml

from .cases import FOLDER, _read
from .catalogue import POOLS, pool_events


def main() -> None:
    paths = [Path(a) for a in sys.argv[1:]] or [*sorted(FOLDER.glob("*.yaml")), *sorted(POOLS.glob("*.yaml"))]
    for path in paths:
        if path.parent.name == "events":
            families = yaml.safe_load(path.read_text(encoding="utf-8")).get("families", [])
            pairs = sum(len(f["codes"]) * len(f["remarks"]) for f in families)
            print(f"{path.name}: {len(families)} families, {pairs} pairs of code and remark")
        else:
            cases = list(_read(path))
            levels = dict(sorted(Counter(c.level for c in cases).items()))
            print(f"{path.name}: {len(cases)} cases, levels {levels}")
    print(f"pools: {len(pool_events(1000))} events built")


if __name__ == "__main__":
    main()
