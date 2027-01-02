"""Run the edge cases.

    DATABASE_URL=postgresql://postgres:postgres@localhost:5434/<db> uv run python -m agents.tutor.edge_evals.run \
        [--only ID-PREFIX ...] [--trials 3] [--concurrency 10]

Each case's prediction (chance of passing, and why) is appended to data/edge-runs/predictions.jsonl before its first
run and never rewritten, so a "surprise" is one we can prove was predicted to pass.
"""

import argparse
import asyncio
import hashlib
import importlib
import json
import pkgutil
import sys
from datetime import UTC, datetime
from pathlib import Path

from agents.tutor.edge_evals import cases as cases_pkg
from agents.tutor.edge_evals.harness import Case, trial

OUT = Path(__file__).parents[1] / "data" / "edge-runs"
LEDGER = OUT / "predictions.jsonl"
RETIRED = {line for line in (Path(__file__).parent / "retired.txt").read_text().splitlines() if line[:1] not in ("", "#")}


def load() -> list[Case]:
    found = [c for m in pkgutil.iter_modules(cases_pkg.__path__)
             for c in importlib.import_module(f"{cases_pkg.__name__}.{m.name}").CASES]
    ids = [c.id for c in found]
    if dup := {i for i in ids if ids.count(i) > 1}:
        raise SystemExit(f"duplicate case ids: {dup}")
    return found


def fingerprint(c: Case) -> str:
    """Changes when what is asked or required changes, so an edited case needs a new prediction."""
    return hashlib.sha256(repr((c.sources, c.turns, c.expect, c.kind, c.chapter)).encode()).hexdigest()[:12]


def predict(cases: list[Case]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    known = {json.loads(line)["fingerprint"] for line in LEDGER.read_text().splitlines()} if LEDGER.exists() else set()
    with LEDGER.open("a") as f:
        for c in cases:
            if fingerprint(c) not in known:
                f.write(json.dumps({"at": datetime.now(UTC).isoformat(timespec="seconds"), "id": c.id,
                                    "fingerprint": fingerprint(c), "p_pass": c.p_pass, "why": c.why,
                                    "expect": c.expect}, ensure_ascii=False) + "\n")


async def main(only: list[str], trials: int, concurrency: int) -> int:
    cases = [c for c in load() if not only or any(c.id.startswith(o) for o in only)]
    if skipped := [c.id for c in cases if c.id in RETIRED]:
        print(f"skipping {len(skipped)} retired: {' '.join(skipped)}")
    cases = [c for c in cases if c.id not in RETIRED]
    predict(cases)
    sem = asyncio.Semaphore(concurrency)
    path = OUT / f"{datetime.now():%Y%m%d-%H%M%S}.json"

    async def one(c: Case) -> dict:
        async def go() -> dict:
            async with sem:
                return await trial(c)
        rows = await asyncio.gather(*(go() for _ in range(trials)))
        failed = [r for r in rows if r["passed"] is False]
        broken = [r for r in rows if r["passed"] is None]
        print(f"{'FAIL' if failed else 'ERR ' if broken else 'ok  '} {c.id:<28} {len(failed)}/{len(rows)} failed "
              f"(predicted pass {c.p_pass:.0%})  {(failed or broken or [{'reason': ''}])[0]['reason'][:230]}", flush=True)
        return {"id": c.id, "title": c.title, "area": c.area, "p_pass": c.p_pass, "expect": c.expect,
                "fingerprint": fingerprint(c), "trials": rows}

    results = await asyncio.gather(*(one(c) for c in cases))
    path.write_text(json.dumps(results, indent=1, ensure_ascii=False, default=str))
    good = [r for x in results for r in x["trials"] if r["passed"] is not None]
    if good:
        secs = sorted(t for r in good for t in r["turn_secs"])
        print(f"{sum(r['passed'] for r in good)}/{len(good)} trials passed; turn time mean {sum(secs) / len(secs):.1f} s, "
              f"p95 {secs[int(0.95 * (len(secs) - 1))]:.1f} s; tutor tokens {sum(r['tokens'][0] for r in good)} in / "
              f"{sum(r['tokens'][1] for r in good)} out\ndetail: {path}")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--only", nargs="*", default=[], help="case id prefixes")
    p.add_argument("--trials", type=int, default=3)
    p.add_argument("--concurrency", type=int, default=10)
    a = p.parse_args()
    sys.exit(asyncio.run(main(a.only, a.trials, a.concurrency)))
