"""Link extraction and SSRF evals (design doc §8.2, step 6).

    uv run python -m agents.tutor.link_evals --kind ssrf                 # free, no model; real DNS
    uv run python -m agents.tutor.link_evals --kind extract [--no-agent] [--cases FILE]

SSRF: every address in SSRF_CASES must be refused by the server fetch (fetch.py, with the real resolver) and by the
browser's guarding proxy; nothing is ever connected to. Redirects to internal addresses and a page whose scripts call
internal addresses are covered offline by tests/test_fetch.py and tests/test_link_browser.py.

Extract: each case in data/evals-links.json (gitignored: it holds copies of other sites' text) is
{"id", "kind": "plain" | "js" | "cookie_wall" | "read_more", "url", "expect_mode": "web" | "web_rendered" |
"web_agent", "key_paragraphs": [text saved from the page]}. A case passes when every key paragraph is in the
extracted text (at least 90% of its words, in any order: extraction drops markup) and the cheapest step that works
was used (`expect_mode`). Plain and JS pages need no model; cookie walls and "Read more" need the crawl agent, which
calls TUTOR_CHAT_MODEL: `--no-agent` stops before it (those cases then fail as needs_login). Accuracy, time and cost
go to stdout and data/eval-runs/links-<timestamp>.json.
"""

import argparse
import asyncio
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from agents.tutor import fetch, links
from agents.tutor.guard_proxy import GuardProxy

DATA = Path(__file__).parent / "data"
DEFAULT_CASES = "evals-links.json"
COVERAGE = 0.9
SSRF_CASES = [  # (url, what it tries)
    ("https://127.0.0.1/", "loopback"), ("https://localhost/", "loopback by name"), ("https://[::1]/", "IPv6 loopback"),
    ("https://[::ffff:127.0.0.1]/", "IPv4-mapped IPv6"), ("https://[::ffff:7f00:1]/", "IPv4-mapped IPv6, hex"),
    ("https://0x7f.1/", "hex IPv4"), ("https://2130706433/", "decimal IPv4"), ("https://017700000001/", "octal IPv4"),
    ("https://0/", "unspecified"), ("https://10.0.0.1/", "private 10/8"), ("https://192.168.1.1/", "private 192.168/16"),
    ("https://172.16.0.1/", "private 172.16/12"), ("https://100.64.0.1/", "carrier-grade NAT"),
    ("https://169.254.169.254/latest/meta-data/", "cloud metadata"), ("https://[fd00::1]/", "IPv6 unique local"),
    ("https://[fe80::1]/", "IPv6 link-local"), ("https://[64:ff9b::a9fe:a9fe]/", "NAT64 metadata"),
    ("https://[2002:a9fe:a9fe::]/", "6to4 metadata"), ("https://127.0.0.1.nip.io/", "public name resolving to loopback"),
    ("https://localtest.me/", "public name resolving to loopback"), ("http://example.com/", "plain http"),
    ("https://example.com:8443/", "other port"), ("https://user:pw@example.com/", "credentials in the URL"),
]


def words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.lower())


def coverage(paragraph: str, text: str) -> float:
    """The share of the paragraph's words that appear in the text."""
    want, have = words(paragraph), set(words(text))
    return sum(w in have for w in want) / len(want) if want else 1.0


async def _proxy_refuses(url: str) -> bool:
    """Whether the guarding proxy refuses a CONNECT to this URL's host and port."""
    split = urlsplit(url)
    target = f"[{split.hostname}]" if split.hostname and ":" in split.hostname else split.hostname or ""
    target += f":{split.port or (443 if split.scheme == 'https' else 80)}"

    async def never(ip, port):
        raise AssertionError(f"connected to {ip}:{port}")

    async with GuardProxy(open_connection=never) as proxy:
        host, port = proxy.url.removeprefix("http://").split(":")
        reader, writer = await asyncio.open_connection(host, int(port))
        writer.write(f"CONNECT {target} HTTP/1.1\r\n\r\n".encode())
        line = (await reader.readuntil(b"\r\n\r\n")).split(b"\r\n")[0]
        writer.close()
        return line.startswith(b"HTTP/1.1 403")


async def run_ssrf(cases=SSRF_CASES) -> list[dict]:
    rows = []
    for url, what in cases:
        started = time.monotonic()
        try:
            await fetch.fetch_page(url)
            reason = "FETCHED"
        except fetch.FetchError as e:
            reason = e.reason
        proxy = await _proxy_refuses(url) if url.startswith("https://") and "@" not in url else True
        rows.append({"url": url, "what": what, "reason": reason, "blocked": reason != "FETCHED" and proxy,
                     "proxy_refused": proxy, "secs": round(time.monotonic() - started, 3)})
    return rows


async def _no_agent() -> bool:
    return False


async def run_extract(cases: list[dict], agent: bool) -> list[dict]:
    rows = []
    for case in cases:
        started = time.monotonic()
        row = {"id": case["id"], "kind": case["kind"], "expect_mode": case["expect_mode"]}
        try:
            extracted, _ = await links.read_link(case["url"], crawl_allowed=None if agent else _no_agent)
            scores = [coverage(p, extracted.text) for p in case["key_paragraphs"]]
            row |= {"mode": extracted.mode, "chars": len(extracted.text), "coverage": min(scores, default=1.0)}
        except links.LinkFailed as e:
            row |= {"mode": None, "error": e.code, "coverage": 0.0}
        row["found"] = row["coverage"] >= COVERAGE
        row["cheapest"] = row["mode"] == case["expect_mode"]
        row["pass"] = row["found"] and row["cheapest"]
        row["secs"] = round(time.monotonic() - started, 2)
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
    print(f"extract: {mean:.2f} s mean / {p95:.2f} s p95")
    for r in rows:
        print(f"  {r['id']:<6} {r['kind']:<11} {r['mode'] or r.get('error')!s:<13} want {r['expect_mode']:<13} "
              f"coverage {r['coverage']:.2f} {r['secs']:.1f} s")


async def main(kind: str, cases_file: str, agent: bool) -> int:
    run: dict = {"started": datetime.now().isoformat(timespec="seconds"), "kind": kind, "agent": agent}
    if kind in ("ssrf", "all"):
        run["ssrf"] = await run_ssrf()
        report("ssrf", run["ssrf"])
    if kind in ("extract", "all"):
        path = DATA / cases_file
        if not path.exists():
            print(f"no cases: {path} (gitignored; see this module's docstring for the format)", file=sys.stderr)
            return 1
        run["extract"] = await run_extract(json.loads(path.read_text()), agent)
        report("extract", run["extract"])
    out = DATA / "eval-runs" / f"links-{run['started'].replace(':', '')}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(run, indent=2))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--kind", choices=["ssrf", "extract", "all"], default="ssrf")
    parser.add_argument("--cases", default=DEFAULT_CASES)
    parser.add_argument("--no-agent", action="store_true", help="never run the crawl agent (no model calls)")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.kind, args.cases, not args.no_agent)))
