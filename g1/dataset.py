"""The gold conversations, the NDR each one is replayed on, and the stratified live sample."""

import json
import random
from collections import defaultdict
from pathlib import Path


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def pick_ndr(events: list[dict], conversation: dict, number: int) -> dict:
    """A real-looking NDR of the same reason, and of the same brand and city where the data has one."""
    reason = [e for e in events if e["reason_code"] == conversation["reason_code"]]
    brand = [e for e in reason if e["brand"] == conversation["brand"]] or reason
    city = [e for e in brand if e["address"]["city"] == conversation["city"]] or brand
    return city[number % len(city)]


def stratified(rows: list[dict], size: int, *, seed: int) -> list[dict]:
    """``size`` conversations: every gold action first, then in proportion, rotating the languages and
    preferring messages not already picked."""
    rng = random.Random(seed)
    strata: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for row in rows:
        strata[row["gold"]["action"]][row["language"]].append(row)
    size = min(size, len(rows))
    total = len(rows)
    actions = sorted(strata)
    counts = {a: sum(map(len, strata[a].values())) for a in actions}
    quota = {a: min(counts[a], 2) for a in actions}
    while sum(quota.values()) < size:  # the action furthest below its share gets the next one
        open_ = [a for a in actions if quota[a] < counts[a]]
        action = max(open_, key=lambda a: counts[a] / total * size - quota[a])
        quota[action] += 1
    picked: list[dict] = []
    seen: set[tuple[str, ...]] = set()
    for action in actions:
        languages = sorted(strata[action])
        pools = {lang: rng.sample(strata[action][lang], len(strata[action][lang])) for lang in languages}
        turn = 0
        for _ in range(quota[action]):
            while not pools[languages[turn % len(languages)]]:
                turn += 1
            pool = pools[languages[turn % len(languages)]]
            index = next((i for i, r in enumerate(pool) if tuple(r["customer_turns"]) not in seen), 0)
            row = pool.pop(index)
            seen.add(tuple(row["customer_turns"]))
            picked.append(row)
            turn += 1
    return sorted(picked[:size], key=lambda r: r["conversation_id"])
