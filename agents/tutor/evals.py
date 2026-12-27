"""Evals for the study bot: retrieval (does db.search find the right section?) and answer behaviour (cites, admits
gaps, quizzes without grading early). Cases live in the gitignored data/evals-ai-engineering-retrieval.json; each
run writes detail JSON to data/eval-runs/.
Run: uv run python -m agents.tutor.evals [--kind retrieval|answer|all] [--project NAME] --user EMAIL (the user's project
of that name is searched; TUTOR_EVAL_USER is the default)

The judged eval (--kind judged --cases FILE) grades fresh tutor answers with judge.py against each case's reference;
--calibrate grades the references themselves (expect correct) and rotated wrong answers (expect wrong) instead.

--kind socratic runs simulated learners against the Learn agent (socratic_evals.py; cases in data/evals-socratic.json).
"""

import argparse
import asyncio
import json
import math
import os
import random
import re
import sys
import time
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path

from pydantic_ai.messages import ToolCallPart, ToolReturnPart

from agents.tutor import db, ingest
from agents.tutor.agent import Deps, split_suggestions, study_agent
from agents.tutor.ingest import SEP
from agents.tutor.judge import NOT_COVERED, SCORE, judge, not_covered

DATA = Path(__file__).parent / "data"
EMBED_USD_PER_TOKEN = 0.02 / 1_000_000  # text-embedding-3-small
K = 6
# PDF [Source › path, p. N] / [Source › path, pp. N–M]; web [Source › path](url)
CITATION = re.compile(r"\[([^\[\]]+?)(?:,\s*pp?\.\s*\d+|\]\(https?://)")

DEFAULT_CASES = "evals-ai-engineering-retrieval.json"
OLD_DEFAULT_CASES = "evals.json"  # the name before 2026-12-19


def hit_rank(paths: list[str], expected: list[str]) -> int | None:
    """1-based rank of the first path starting with any expected prefix, else None."""
    return next((i for i, p in enumerate(paths, 1) if any(p.startswith(e) for e in expected)), None)


def mrr(ranks: list[int | None]) -> float:
    return sum(1 / r for r in ranks if r) / len(ranks) if ranks else 0.0


def citations(text: str) -> list[str]:
    """Section paths of PDF and web citations, in order, without the leading source name."""
    return [m.split(SEP, 1)[-1].strip() for m in CITATION.findall(text)]


# The source as subject, negated: "the course doesn't recommend", "your sources don't say", "isn't in the book".
GAP = re.compile(r"\b(?:do|does|did)(?:n't| not) (?:\w+ )?(?:cover|say|mention|name|specify|recommend|give|discuss|address|state|"
                 r"prescribe|endorse|get into|go into|provide|include|explain|describe|set|pick|choose|classify|assign)"
                 r"|\b(?:is|are)(?:n't| not) (?:\w+ )?(?:covered|mentioned|discussed|specified|in (?:the|your))"
                 r"|\b(?:couldn't|could not|didn't|did not|can't) find\b"
                 r"|\bwithout (?:recommending|specifying|mentioning|naming|giving|saying)\b"
                 r"|\bno (?:specific |particular )?(?:recommendation|mention|value)", re.IGNORECASE)


def admits_gap(text: str) -> bool:
    """Says somewhere that the source doesn't have it. ponytail: a phrase list; the judge decides what it misses."""
    return bool(GAP.search(text.replace("’", "'")))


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


async def _ask(conn, project_id: uuid.UUID, user_id: uuid.UUID, question: str):
    """A fresh tutor run; returns (result, attempts it created and we deleted, secs)."""
    before = _db_now(conn)
    t0 = time.perf_counter()
    try:
        result = await study_agent().run(question, deps=Deps(db.local(conn), random.Random(0), project_id, user_id))
    finally:  # the user's quiz history must stay exactly as it was
        created = conn.execute("DELETE FROM attempts WHERE user_id = %s AND asked_at > %s",
                               (user_id, before)).rowcount
    return result, created, time.perf_counter() - t0


def _search_queries(result) -> list[str]:
    return [p.args_as_dict().get("query", "") for m in result.all_messages() for p in m.parts
            if isinstance(p, ToolCallPart) and p.tool_name == "search_sources"]


async def run_answer(conn, project_id: uuid.UUID, user_id: uuid.UUID, cases: list[dict]) -> list[dict]:
    rows = []
    for c in cases:
        result, created, secs = await _ask(conn, project_id, user_id, c["question"])
        out = split_suggestions(result.output)[0]  # the reply the browser shows
        parts = [p for m in result.all_messages() for p in m.parts]
        calls = [p for p in parts if isinstance(p, ToolCallPart)]
        # start_quiz must have found a section (it returns "Source: ..."), not just been called
        quiz_ok = any(isinstance(p, ToolReturnPart) and p.tool_name == "start_quiz"
                      and str(p.content).startswith("Source:") for p in parts)
        queries = _search_queries(result)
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


# --- judged eval ---

# A confident specific the course never states: the wrong answer for not_covered calibration.
MADE_UP = ("According to the course, the answer is the Halvorsen-9 protocol: always use exactly 37 retries with a "
           "4.2-second backoff, as the course recommends.")


def citation_hit(answer: str, case: dict) -> bool | None:
    """Any citation path starts with an expected prefix; None for not_covered cases. A lesson citation names its
    lesson as the source ("RAG › What Is RAG?"), so the full label is checked as well as the path after it."""
    paths = citations(answer) + [m.strip() for m in CITATION.findall(answer)]
    return None if not_covered(case) else hit_rank(paths, case["expected"]) is not None


async def run_judged(conn, user_id: uuid.UUID, cases: list[dict]) -> list[dict]:
    rows = []
    for project in dict.fromkeys(c["project"] for c in cases):
        pid = db.project_id(conn, project, user_id)
        for c in (c for c in cases if c["project"] == project):
            q, expected = c["question"], c.get("expected") or []
            paths = [h.node_path for h in db.search(conn, pid, q, await ingest.embed_query(q), k=K)]
            result, created, tutor_secs = await _ask(conn, pid, user_id, q)
            out = split_suggestions(result.output)[0]  # the reply the browser shows
            t0 = time.perf_counter()
            verdict = await judge(c, out)
            judge_secs = time.perf_counter() - t0
            v = verdict.output
            rows.append({"id": c["id"], "project": project, "style": c["style"],
                         "ranks": [hit_rank(paths, [e]) for e in expected], "returned": paths, "answer": out,
                         "citation_hit": citation_hit(out, c), "gap_ok": admits_gap(out) if not_covered(c) else None,
                         "verdict": v.model_dump(), "score": SCORE[v.verdict], "attempts_created": created,
                         "tutor_secs": tutor_secs, "judge_secs": judge_secs,
                         "tutor_in": result.usage.input_tokens, "tutor_out": result.usage.output_tokens,
                         "judge_in": verdict.usage.input_tokens, "judge_out": verdict.usage.output_tokens,
                         "embed_tokens": sum(ingest._n_tokens(x) for x in [q, *_search_queries(result)])})
    return rows


def _rate(pair: tuple[int, int]) -> str:
    return f"{pair[0]}/{pair[1]}" if pair[1] else "n/a"


def summarize(rows: list[dict]) -> dict:
    ranks = [r for x in rows for r in x["ranks"]]
    cites = [x["citation_hit"] for x in rows if x["citation_hit"] is not None]
    gaps = [x["gap_ok"] for x in rows if x["gap_ok"] is not None]
    counts = Counter(x["verdict"]["verdict"] for x in rows)
    return {"n": len(rows), "score": sum(x["score"] for x in rows) / len(rows) if rows else 0.0,
            "correct": counts["correct"], "partial": counts["partial"], "wrong": counts["wrong"],
            "cite": (sum(cites), len(cites)), "gap": (sum(gaps), len(gaps)),
            "hit": sum(r is not None for r in ranks) / len(ranks) if ranks else None, "mrr": mrr(ranks)}


def _secs(xs: list[float]) -> str:
    return f"mean {sum(xs) / len(xs) if xs else 0.0:.2f}s p95 {p95(xs):.2f}s"


def report_judged(rows: list[dict]) -> None:
    for name in ["all", *sorted({r["style"] for r in rows})]:
        rs = [r for r in rows if name in ("all", r["style"])]
        s = summarize(rs)
        hit = f"hit@{K} {s['hit']:.2f} MRR {s['mrr']:.2f}" if s["hit"] is not None else f"hit@{K} n/a"
        embed = sum(r["embed_tokens"] for r in rs)
        print(f"judged/{name:<14} n={s['n']:<3} score {s['score']:.2f} (c/p/w {s['correct']}/{s['partial']}/"
              f"{s['wrong']})  cite {_rate(s['cite'])}  gap {_rate(s['gap'])}  {hit}")
        print(f"  {'':<20} tutor {_secs([r['tutor_secs'] for r in rs])}  judge {_secs([r['judge_secs'] for r in rs])}"
              f"  tokens tutor {sum(r['tutor_in'] for r in rs)}/{sum(r['tutor_out'] for r in rs)}"
              f" judge {sum(r['judge_in'] for r in rs)}/{sum(r['judge_out'] for r in rs)} (Codex $0)"
              f"  embed {embed} ${embed * EMBED_USD_PER_TOKEN:.6f}")
    print("  wrong/partial:", ", ".join(f"{r['id']}({r['verdict']['verdict']}, missing {len(r['verdict']['missing'])})"
                                        for r in rows if r["verdict"]["verdict"] != "correct") or "none")


def calibration_answers(cases: list[dict]) -> list[tuple[dict, str, str]]:
    """(case, good answer, bad answer). A covered case's bad answer is the reference of the next covered case (cyclic)
    on a different page, so it is plainly off-topic (same-page neighbours can be half right); a not_covered case's is a
    confident made-up specific."""
    covered = [c for c in cases if not not_covered(c)]
    out = []
    for c in cases:
        if not_covered(c):
            out.append((c, NOT_COVERED, MADE_UP))
            continue
        i = covered.index(c)
        later = covered[i + 1:] + covered[:i]
        other = next((o for o in later if o.get("page") != c.get("page")), later[0] if later else c)
        out.append((c, c["gold_answer"], other["gold_answer"]))
    return out


async def run_calibration(cases: list[dict]) -> list[dict]:
    rows = []
    for c, good, bad in calibration_answers(cases):
        for expect, answer in (("correct", good), ("wrong", bad)):
            t0 = time.perf_counter()
            result = await judge(c, answer)
            v = result.output
            rows.append({"id": c["id"], "style": c["style"], "expect": expect, "answer": answer,
                         "verdict": v.model_dump(), "agree": v.verdict == expect, "secs": time.perf_counter() - t0,
                         "judge_in": result.usage.input_tokens, "judge_out": result.usage.output_tokens})
    return rows


def report_calibration(rows: list[dict]) -> None:
    for name in ["all", *sorted({r["style"] for r in rows})]:
        rs = [r for r in rows if name in ("all", r["style"])]
        good = [r["agree"] for r in rs if r["expect"] == "correct"]
        bad = [r["agree"] for r in rs if r["expect"] == "wrong"]
        print(f"calibrate/{name:<12} good→correct {_rate((sum(good), len(good)))}  bad→wrong "
              f"{_rate((sum(bad), len(bad)))}  judge {_secs([r['secs'] for r in rs])}  tokens "
              f"{sum(r['judge_in'] for r in rs)}/{sum(r['judge_out'] for r in rs)} (Codex $0)")
    print("  disagreements:", ", ".join(f"{r['id']}({r['expect']}→{r['verdict']['verdict']})"
                                        for r in rows if not r["agree"]) or "none")


def _load_cases(cases_file: str) -> list[dict] | None:
    path = DATA / cases_file
    if not path.exists():
        hint = (f" (rename {OLD_DEFAULT_CASES} to {DEFAULT_CASES})"
                if cases_file == DEFAULT_CASES and (DATA / OLD_DEFAULT_CASES).exists() else "")
        print(f"no eval cases: write {path}{hint}", file=sys.stderr)
        return None
    return json.loads(path.read_text())


def _eval_user(conn, email: str | None) -> uuid.UUID:
    """The account the tutor runs as; any attempts it makes are deleted again. ValueError (one line) otherwise."""
    if not email:
        raise ValueError("pass --user EMAIL or set TUTOR_EVAL_USER: the account the tutor runs as")
    return db.user_id_for(conn, email)


async def main(kind: str, project: str | None, cases_file: str = DEFAULT_CASES, calibrate: bool = False,
               user: str | None = None) -> int:
    run: dict = {"started": datetime.now().isoformat(timespec="seconds"), "kind": kind, "cases": cases_file}
    if kind == "judged":
        if (cases := _load_cases(cases_file)) is None:
            return 1
        judged = [c for c in cases if c["kind"] == "judged"]
        if calibrate:
            run["calibration"] = await run_calibration(judged)
            report_calibration(run["calibration"])
        else:
            conn = db.connect()
            db.init_db(conn)
            try:
                run["judged"] = await run_judged(conn, _eval_user(conn, user), judged)
            except ValueError as e:  # no user, or a case names an unknown project
                print(e, file=sys.stderr)
                return 1
            report_judged(run["judged"])
    else:
        conn = db.connect()
        db.init_db(conn)
        try:
            uid = _eval_user(conn, user)  # projects are per user: theirs is the one searched
            pid = db.project_id(conn, project, uid)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 1
        if (cases := _load_cases(cases_file)) is None:
            return 1
        run["project"] = project
        if kind in ("retrieval", "all"):
            run["retrieval"] = await run_retrieval(conn, pid, [c for c in cases if c["kind"] == "retrieval"])
            report_retrieval(run["retrieval"])
        if kind in ("answer", "all"):
            run["answer"] = await run_answer(conn, pid, uid, [c for c in cases if c["kind"] == "answer"])
            report_answer(run["answer"])
    out = DATA / "eval-runs" / f"{datetime.now():%Y%m%d-%H%M%S}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(run, indent=1, ensure_ascii=False))
    print(f"detail: {out}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--kind", choices=["retrieval", "answer", "all", "judged", "socratic"], default="all")
    parser.add_argument("--project", default=db.DEFAULT_EVAL_PROJECT,
                        help=f"default {db.DEFAULT_EVAL_PROJECT!r}; judged cases name their own")
    parser.add_argument("--cases", default=DEFAULT_CASES,
                        help=f"cases file, relative to data/ (default {DEFAULT_CASES})")
    parser.add_argument("--calibrate", action="store_true", help="judged only: grade references and wrong answers")
    parser.add_argument("--user", default=os.environ.get("TUTOR_EVAL_USER"), metavar="EMAIL",
                        help="the account the tutor runs as, whose project is used (default: env TUTOR_EVAL_USER)")
    parser.add_argument("--chapters", nargs="*", help="socratic: chapter case ids (default all)")
    parser.add_argument("--personas", nargs="*", default=["novice", "misconceptions", "expert", "bluffer"],
                        help="socratic: personas (default all four)")
    parser.add_argument("--resume", type=int, default=0, help="socratic: resume cases, on the first N chapters")
    parser.add_argument("--concurrency", type=int, default=4, help="socratic: sessions at once")
    args = parser.parse_args()
    if args.calibrate and args.kind != "judged":
        parser.error("--calibrate needs --kind judged")
    if args.kind == "socratic":
        from agents.tutor import socratic_evals
        if not args.user:
            parser.error("--kind socratic needs --user EMAIL")
        sys.exit(asyncio.run(socratic_evals.main(args.user, args.chapters, args.personas, args.resume,
                                                 args.concurrency)))
    sys.exit(asyncio.run(main(args.kind, args.project, args.cases, args.calibrate, args.user)))
