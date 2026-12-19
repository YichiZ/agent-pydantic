"""Evals for the study bot: retrieval (does db.search find the right section?) and answer behaviour (cites, admits
gaps, quizzes without grading early). Cases live in the gitignored data/evals.json; each run writes detail JSON to
data/eval-runs/. Run: uv run python -m agents.tutor.evals [--kind retrieval|answer|all] [--project NAME]
"""

import argparse
import asyncio
import json
import math
import random
import re
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

from pydantic_ai.messages import ToolCallPart, ToolReturnPart

from agents.tutor import db, ingest
from agents.tutor.agent import Deps, study_agent
from agents.tutor.ingest import SEP

DATA = Path(__file__).parent / "data"
EMBED_USD_PER_TOKEN = 0.02 / 1_000_000  # text-embedding-3-small
K = 6
# PDF [Source › path, p. N] / [Source › path, pp. N–M]; web [Source › path](url)
CITATION = re.compile(r"\[([^\[\]]+?)(?:,\s*pp?\.\s*\d+|\]\(https?://)")


def hit_rank(paths: list[str], expected: list[str]) -> int | None:
    """1-based rank of the first path starting with any expected prefix, else None."""
    return next((i for i, p in enumerate(paths, 1) if any(p.startswith(e) for e in expected)), None)


def mrr(ranks: list[int | None]) -> float:
    return sum(1 / r for r in ranks if r) / len(ranks) if ranks else 0.0


def citations(text: str) -> list[str]:
    """Section paths of PDF and web citations, in order, without the leading source name."""
    return [m.split(SEP, 1)[-1].strip() for m in CITATION.findall(text)]


def admits_gap(text: str) -> bool:
    """Says "doesn't cover" before its first citation (or has none)."""
    t = text.replace("’", "'").lower()
    i = t.find("doesn't cover")
    first = CITATION.search(text)
    return i >= 0 and (first is None or i < first.start())


def p95(xs: list[float]) -> float:
    return sorted(xs)[math.ceil(0.95 * len(xs)) - 1] if xs else 0.0


def _stats(name: str, n: int, acc: str, secs: list[float], usd: float, extra: str = "") -> str:
    mean = sum(secs) / len(secs) if secs else 0.0
    return f"{name:<22} n={n:<3} {acc:<34} mean {mean:6.2f}s  p95 {p95(secs):6.2f}s  ${usd:.6f} {extra}"


async def run_retrieval(conn, project_id: uuid.UUID, cases: list[dict]) -> list[dict]:
    rows = []
    for c in cases:
        t0 = time.perf_counter()
        hits = db.search(conn, project_id, c["question"], await ingest.embed_query(c["question"]), k=K,
                         section_prefix=c.get("section_prefix"))
        rows.append({"id": c["id"], "style": c["style"], "secs": time.perf_counter() - t0,
                     "tokens": ingest._n_tokens(c["question"]),
                     "rank": hit_rank([h.node_path for h in hits], c["expected"]),
                     "returned": [h.node_path for h in hits]})
    return rows


def report_retrieval(rows: list[dict]) -> None:
    groups = {"all": rows} | {s: [r for r in rows if r["style"] == s] for s in sorted({r["style"] for r in rows})}
    for name, rs in groups.items():
        ranks = [r["rank"] for r in rs]
        acc = (f"hit@1 {sum(r == 1 for r in ranks) / len(rs):.2f} hit@{K} {sum(r is not None for r in ranks) / len(rs):.2f}"
               f" MRR {mrr(ranks):.2f}")
        tokens = sum(r["tokens"] for r in rs)
        print(_stats(f"retrieval/{name}", len(rs), acc, [r["secs"] for r in rs], tokens * EMBED_USD_PER_TOKEN,
                     f"({tokens} embed tokens)"))
    print("  misses:", ", ".join(f"{r['id']}({r['style']})" for r in rows if r["rank"] is None) or "none")


def _db_now(conn) -> datetime:
    """The database clock; attempts made after this have a later asked_at (clock_timestamp())."""
    return conn.execute("SELECT clock_timestamp()").fetchone()[0]


async def run_answer(conn, project_id: uuid.UUID, cases: list[dict]) -> list[dict]:
    rows = []
    for c in cases:
        before = _db_now(conn)
        t0 = time.perf_counter()
        try:
            result = await study_agent().run(c["question"], deps=Deps(conn, random.Random(0), project_id))
        finally:  # the user's quiz history must stay exactly as it was
            created = conn.execute("DELETE FROM attempts WHERE asked_at > %s", (before,)).rowcount
        secs = time.perf_counter() - t0
        out = result.output
        parts = [p for m in result.all_messages() for p in m.parts]
        calls = [p for p in parts if isinstance(p, ToolCallPart)]
        # start_quiz must have found a section (it returns "Source: ..."), not just been called
        quiz_ok = any(isinstance(p, ToolReturnPart) and p.tool_name == "start_quiz"
                      and str(p.content).startswith("Source:") for p in parts)
        queries = [p.args_as_dict().get("query", "") for p in calls if p.tool_name == "search_sources"]
        if c["expect"] == "cite":
            passed = hit_rank(citations(out), c["expected"]) is not None
        elif c["expect"] == "not_covered":
            passed = admits_gap(out)
        else:
            passed = quiz_ok and out.rstrip().endswith("?") and created == 0
        usage = result.usage
        rows.append({"id": c["id"], "expect": c["expect"], "passed": passed, "secs": secs,
                     "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens,
                     "embed_tokens": sum(ingest._n_tokens(q) for q in queries), "attempts_created": created,
                     "tools": [p.tool_name for p in calls], "output": out})
    return rows


def report_answer(rows: list[dict]) -> None:
    for name in ["all", *sorted({r["expect"] for r in rows})]:
        rs = [r for r in rows if name in ("all", r["expect"])]
        acc = f"pass {sum(r['passed'] for r in rs)}/{len(rs)}"
        toks = f"(chat {sum(r['input_tokens'] for r in rs)} in / {sum(r['output_tokens'] for r in rs)} out, Codex $0)"
        usd = sum(r["embed_tokens"] for r in rs) * EMBED_USD_PER_TOKEN
        print(_stats(f"answer/{name}", len(rs), acc, [r["secs"] for r in rs], usd, toks))
    print("  failures:", ", ".join(f"{r['id']}({r['expect']})" for r in rows if not r["passed"]) or "none")


async def main(kind: str, project: str) -> int:
    conn = db.connect()
    db.init_db(conn)
    try:
        pid = db.project_id(conn, project)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    if not (DATA / "evals.json").exists():
        print(f"no eval cases: write {DATA / 'evals.json'}", file=sys.stderr)
        return 1
    cases = json.loads((DATA / "evals.json").read_text())
    run: dict = {"started": datetime.now().isoformat(timespec="seconds"), "kind": kind, "project": project}
    if kind in ("retrieval", "all"):
        run["retrieval"] = await run_retrieval(conn, pid, [c for c in cases if c["kind"] == "retrieval"])
        report_retrieval(run["retrieval"])
    if kind in ("answer", "all"):
        run["answer"] = await run_answer(conn, pid, [c for c in cases if c["kind"] == "answer"])
        report_answer(run["answer"])
    out = DATA / "eval-runs" / f"{datetime.now():%Y%m%d-%H%M%S}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(run, indent=1, ensure_ascii=False))
    print(f"detail: {out}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--kind", choices=["retrieval", "answer", "all"], default="all")
    parser.add_argument("--project", default=db.DEFAULT_EVAL_PROJECT, help=f"default {db.DEFAULT_EVAL_PROJECT!r}")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.kind, args.project)))
