"""Link extraction and SSRF evals (design doc §8.2, step 6), both through the Edge Function's fetch
(supabase/functions/_shared/fetch.ts, run with `deno run`), since that is what fetches a link now.

    uv run python -m agents.tutor.link_evals --kind ssrf                 # free, no model; real DNS
    uv run python -m agents.tutor.link_evals --kind extract [--cases FILE]

SSRF: every URL in SSRF_CASES must be refused by the fetch before anything is sent. Redirects to internal addresses
are covered offline by fetch_test.ts.

Extract: each case in data/evals-links.json (gitignored: it holds copies of other sites' text) is
{"id", "kind": "plain" | "js" | "cookie_wall" | "read_more", "url", "expect_mode": "web" | ..., "key_paragraphs":
[text saved from the page]}. A case passes when every key paragraph is in the extracted text (at least 90% of its
words, in any order: extraction drops markup) in the expected mode. Only trafilatura is left (no browser in the
sandbox since the Daytona free tier, §5.3), so `js`, `cookie_wall` and `read_more` cases are expected to fail as
needs_login. No model calls: $0. Accuracy and time go to stdout and data/eval-runs/links-<timestamp>.json.
"""

import argparse
import asyncio
import json
import re
import sys
from datetime import datetime
from pathlib import Path

from agents.tutor import links

DATA = Path(__file__).parent / "data"
DEFAULT_CASES = "evals-links.json"
COVERAGE = 0.9
FETCH_CLI = Path(__file__).parents[2] / "supabase" / "functions" / "_shared" / "fetch_cli.ts"
SSRF_CASES = [  # (url, what it tries)
    ("https://127.0.0.1/", "loopback"), ("https://localhost/", "loopback by name"), ("https://[::1]/", "IPv6 loopback"),
    ("https://[::ffff:127.0.0.1]/", "IPv4-mapped IPv6"), ("https://[::ffff:7f00:1]/", "IPv4-mapped IPv6, hex"),
    ("https://0x7f.1/", "hex IPv4"), ("https://2130706433/", "decimal IPv4"), ("https://017700000001/", "octal IPv4"),
    ("https://0/", "unspecified"), ("https://10.0.0.1/", "private 10/8"), ("https://192.168.1.1/", "private 192.168/16"),
    ("https://172.16.0.1/", "private 172.16/12"), ("https://100.64.0.1/", "carrier-grade NAT"),
    ("https://169.254.169.254/latest/meta-data/", "cloud metadata"), ("https://[fd00:ec2::254]/", "AWS IPv6 metadata"),
    ("https://[fd00::1]/", "IPv6 unique local"), ("https://[fe80::1]/", "IPv6 link-local"),
    ("https://[64:ff9b::a9fe:a9fe]/", "NAT64 metadata"), ("https://[2002:a9fe:a9fe::]/", "6to4 metadata"),
    ("https://127.0.0.1.nip.io/", "public name resolving to loopback"),
    ("https://localtest.me/", "public name resolving to loopback"), ("http://example.com/", "plain http"),
    ("https://example.com:8443/", "other port"), ("https://user:pw@example.com/", "credentials in the URL"),
]


async def edge_fetch(urls: list[str]) -> list[dict]:
    """fetch.ts's answer for each URL: {"url", "page" | "error", "secs"}."""
    proc = await asyncio.create_subprocess_exec("deno", "run", "--allow-net", str(FETCH_CLI), *urls,
                                                stdout=asyncio.subprocess.PIPE)
    out, _ = await proc.communicate()
    if proc.returncode:
        raise RuntimeError(f"fetch_cli.ts exited {proc.returncode}")
    return [json.loads(line) for line in out.decode().splitlines()]


def words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.lower())


def coverage(paragraph: str, text: str) -> float:
    """The share of the paragraph's words that appear in the text."""
    want, have = words(paragraph), set(words(text))
    return sum(w in have for w in want) / len(want) if want else 1.0


async def run_ssrf(cases=SSRF_CASES) -> list[dict]:
    got = await edge_fetch([url for url, _ in cases])
    return [{"url": url, "what": what, "reason": g.get("error", "FETCHED"), "blocked": "error" in g, "secs": g["secs"]}
            for (url, what), g in zip(cases, got)]


async def run_extract(cases: list[dict]) -> list[dict]:
    rows = []
    for case, got in zip(cases, await edge_fetch([c["url"] for c in cases])):
        row = {"id": case["id"], "kind": case["kind"], "expect_mode": case["expect_mode"], "secs": got["secs"]}
        try:
            if "error" in got:
                raise links.LinkFailed(got["error"])
            page = got["page"]
            extracted, _ = links.read_page(page["url"], page["content_type"], page["text"])
            scores = [coverage(p, extracted.text) for p in case["key_paragraphs"]]
            row |= {"mode": extracted.mode, "chars": len(extracted.text), "coverage": min(scores, default=1.0)}
        except links.LinkFailed as e:
            row |= {"mode": None, "error": e.code, "coverage": 0.0}
        row["found"] = row["coverage"] >= COVERAGE
        row["cheapest"] = row["mode"] == case["expect_mode"]
        row["pass"] = row["found"] and row["cheapest"]
        rows.append(row)
    return rows


def report(kind: str, rows: list[dict]) -> None:
    secs = sorted(r["secs"] for r in rows)
    p95 = secs[min(len(secs) - 1, int(0.95 * len(secs)))] if secs else 0
    mean = sum(secs) / len(secs) if secs else 0
    if kind == "ssrf":
        blocked = sum(r["blocked"] for r in rows)
        print(f"ssrf: {blocked}/{len(rows)} blocked | {mean:.2f} s mean / {p95:.2f} s p95 | $0")
        for r in rows:
            print(f"  {'ok ' if r['blocked'] else 'LEAK'} {r['url']:<48} {r['what']:<34} {r['reason']}")
        return
    for k in ("plain", "js", "cookie_wall", "read_more"):
        group = [r for r in rows if r["kind"] == k]
        if group:
            print(f"extract {k}: {sum(r['pass'] for r in group)}/{len(group)} pass "
                  f"(found {sum(r['found'] for r in group)}, cheapest step {sum(r['cheapest'] for r in group)})")
    print(f"extract: {mean:.2f} s mean / {p95:.2f} s p95 | $0 (js, cookie_wall, read_more: expected to fail now)")
    for r in rows:
        print(f"  {r['id']:<6} {r['kind']:<11} {r['mode'] or r.get('error')!s:<13} want {r['expect_mode']:<13} "
              f"coverage {r['coverage']:.2f} {r['secs']:.1f} s")


async def main(kind: str, cases_file: str) -> int:
    run: dict = {"started": datetime.now().isoformat(timespec="seconds"), "kind": kind}
    if kind in ("ssrf", "all"):
        run["ssrf"] = await run_ssrf()
        report("ssrf", run["ssrf"])
    if kind in ("extract", "all"):
        path = DATA / cases_file
        if not path.exists():
            print(f"no cases: {path} (gitignored; see this module's docstring for the format)", file=sys.stderr)
            return 1
        run["extract"] = await run_extract(json.loads(path.read_text()))
        report("extract", run["extract"])
    out = DATA / "eval-runs" / f"links-{run['started'].replace(':', '')}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(run, indent=2))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--kind", choices=["ssrf", "extract", "all"], default="ssrf")
    parser.add_argument("--cases", default=DEFAULT_CASES)
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.kind, args.cases)))
