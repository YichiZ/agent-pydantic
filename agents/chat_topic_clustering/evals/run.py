"""Search eval: for each case, where does its conversation rank when you search its query?

    uv run --env-file <main checkout>/.env python -m agents.chat_topic_clustering.evals.run

Pass = the conversation is in the top K. Writes runs/<UTC time>.json (gitignored) and prints the summary.
--index picks which vectors to search: `transcript` (what /search uses), or the first-message experiment
(`first`, `both`; needs evals.first_message run first). --cases scores another cases file.
"""

import argparse
import asyncio
import json
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import tiktoken

from agents.chat_topic_clustering import db
from agents.chat_topic_clustering.api import nearest
from agents.chat_topic_clustering.models import embed_texts

HERE = Path(__file__).parent
CASES = HERE / "cases.jsonl"
RUNS = HERE / "runs"
K = 10
EMBED_USD_PER_M = 0.02  # text-embedding-3-small
# distance expressions for the first-message experiment; `transcript` goes through nearest(), the /search path
EXPERIMENT = {
    "first": "c.first_embedding <=> %(v)s",
    "both": "LEAST(c.embedding <=> %(v)s, c.first_embedding <=> %(v)s)",  # whichever vector is closer
}


def search(conn, vector: list[float], index: str) -> list[dict]:
    if index == "transcript":
        return nearest(conn, vector, K)
    rows = conn.execute(
        f"SELECT c.id, {EXPERIMENT[index]} AS distance FROM conversations c ORDER BY distance LIMIT %(k)s",
        {"v": np.array(vector), "k": K},
    )
    return [{"conversation_id": cid, "distance": d} for cid, d in rows]


def rank_of(conversation_id: str, hits: list[dict]) -> int | None:
    """1-based rank of the conversation in the hits, or None if it is not there."""
    return next((i for i, h in enumerate(hits, 1) if h["conversation_id"] == conversation_id), None)


def summarize(ranks: list[int | None]) -> dict:
    n = len(ranks)

    def within(k: int) -> float:
        return sum(r is not None and r <= k for r in ranks) / n

    return {
        "cases": n,
        "pass_rate": within(K),
        "recall@1": within(1),
        "recall@5": within(5),
        "mrr": sum(1 / r for r in ranks if r) / n,
    }


async def search_all(cases: list[dict], index: str = "transcript") -> list[dict]:
    """One query at a time, the way /search runs it: embed, then nearest. Times both."""
    enc = tiktoken.get_encoding("cl100k_base")
    results = []
    with db.connect() as conn:
        for case in cases:
            start = time.perf_counter()
            [vector] = await embed_texts([case["query"]])
            hits = search(conn, vector, index)
            ms = (time.perf_counter() - start) * 1000
            rank = rank_of(case["conversation_id"], hits)
            results.append({
                **case,
                "rank": rank,
                # how far ahead of the runner-up the target was; the easiest cases have the biggest margin
                "margin": hits[1]["distance"] - hits[0]["distance"] if rank == 1 else None,
                "top": hits[0]["conversation_id"],
                "ms": round(ms),
                "tokens": len(enc.encode(case["query"], disallowed_special=())),
            })
    return results


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m agents.chat_topic_clustering.evals.run")
    parser.add_argument("--index", choices=["transcript", *EXPERIMENT], default="transcript")
    parser.add_argument("--cases", type=Path, default=CASES)
    args = parser.parse_args(argv)
    cases = [json.loads(line) for line in args.cases.read_text().splitlines()]
    results = asyncio.run(search_all(cases, args.index))
    ms = sorted(r["ms"] for r in results)
    summary = {"index": args.index, "cases_file": args.cases.name} | summarize([r["rank"] for r in results]) | {
        "p50_ms": ms[len(ms) // 2],
        "p95_ms": ms[min(len(ms) - 1, int(len(ms) * 0.95))],
        "cost_usd": sum(r["tokens"] for r in results) / 1e6 * EMBED_USD_PER_M,
    }
    RUNS.mkdir(exist_ok=True)
    out = RUNS / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
    out.write_text(json.dumps({"summary": summary, "results": results}, indent=1))
    print(json.dumps(summary, indent=1))
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
