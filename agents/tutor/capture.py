"""Capture web pages under a URL prefix to Markdown files with YAML front matter (read back by `web.read_nodes`).

Drives a real browser with a persistent profile, so the user signs in themselves once; page text never leaves
this machine.
"""

import os
import re
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from playwright.sync_api import Page, sync_playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeout

PAUSE_S = 1.0  # between pages, to stay polite
NAV_TIMEOUT_MS = 30_000  # a page whose load event takes longer is skipped as "timeout"
IDLE_WAIT_MS = 5_000  # then wait this long, at most, for client-rendered content to settle
_SIGNIN = re.compile(r"login|signin|sign-in|(^|/)(auth|oauth|authorize)($|/|[-_.])")

EXTRACT_JS = r"""() => {
  // #markdown: Hello Interview's lesson body, without its banner, comments and footer
  const root = document.querySelector("#markdown") || document.querySelector("main") || document.querySelector("article")
    || document.body;
  // header/footer inside main or article often hold the lesson's own h1; on body they are site chrome.
  // [id^="quiz-"]: Hello Interview's in-lesson quiz widget, which shows only its first question
  const DROP = 'nav, aside, script, style, button, noscript, svg, [id^="quiz-"]'
    + (root === document.body ? ", header, footer" : "");
  const out = [];
  const squash = s => s.replace(/\s+/g, " ").trim();
  const inline = el => {
    let s = "";
    for (const n of el.childNodes) {
      if (n.nodeType === Node.TEXT_NODE) s += n.textContent;
      else if (n.nodeType !== Node.ELEMENT_NODE || n.matches(DROP)) continue;
      else if (n.tagName === "BR") s += " ";
      else if (n.tagName === "CODE") s += "`" + n.textContent + "`";
      else s += inline(n);
    }
    return s;
  };
  const list = (el, depth) => {
    for (const li of el.children) {
      if (li.tagName !== "LI") continue;
      const own = [...li.childNodes].filter(n => !(n.nodeType === Node.ELEMENT_NODE && n.matches("ul, ol")));
      const text = squash(own.map(n => n.nodeType === Node.ELEMENT_NODE ? (n.matches(DROP) ? "" : inline(n)) : n.textContent).join(""));
      if (text) out.push("  ".repeat(depth) + "- " + text);
      for (const sub of li.querySelectorAll(":scope > ul, :scope > ol")) list(sub, depth + 1);
    }
  };
  const block = el => {
    let loose = "";
    const flush = () => { const t = squash(loose); if (t) out.push(t, ""); loose = ""; };
    for (const n of el.childNodes) {
      if (n.nodeType === Node.TEXT_NODE) { loose += n.textContent; continue; }
      if (n.nodeType !== Node.ELEMENT_NODE || n.matches(DROP)) continue;
      const tag = n.tagName;
      if (/^H[1-4]$/.test(tag)) { flush(); const t = squash(inline(n)); if (t) out.push("#".repeat(+tag[1]) + " " + t, ""); }
      else if (tag === "P" || /^H[5-6]$/.test(tag)) { flush(); const t = squash(inline(n)); if (t) out.push(t, ""); }
      else if (tag === "PRE") { flush(); out.push("```", n.textContent.replace(/\n+$/, ""), "```", ""); }
      else if (tag === "UL" || tag === "OL") { flush(); list(n, 0); out.push(""); }
      else if (tag === "TABLE") {
        flush();
        for (const tr of n.querySelectorAll("tr")) {
          const cells = [...tr.querySelectorAll("th, td")].map(c => squash(inline(c)).replace(/\|/g, "\\|"));
          if (cells.length) out.push("| " + cells.join(" | ") + " |");
        }
        out.push("");
      }
      else if (["A", "SPAN", "STRONG", "EM", "B", "I", "CODE", "BR", "SMALL", "MARK", "SUP", "SUB"].includes(tag)) {
        loose += tag === "CODE" ? "`" + n.textContent + "`" : tag === "BR" ? " " : inline(n);
      }
      else { flush(); block(n); }
    }
    flush();
  };
  block(root);
  const h1 = root.querySelector("h1");
  return {
    title: (h1 ? squash(h1.textContent) : "") || squash(document.title || ""),
    markdown: out.join("\n").replace(/\n{3,}/g, "\n\n").trim(),
  };
}"""

_LINKS_JS = "() => [...document.querySelectorAll('a[href]')].map(a => a.href)"


@dataclass(frozen=True)
class CaptureResult:
    saved: list[Path]  # written files, in crawl order
    # (url, reason): "sign-in", "redirected", "HTTP <status>", "empty", "duplicate slug", "timeout"
    skipped: list[tuple[str, str]]


def _normalize(url: str) -> str:
    parts = urlsplit(url)
    return parts._replace(path=parts.path.rstrip("/"), query="", fragment="").geturl()


def in_scope(url: str, origin: str, prefix: str, exclude: set[str]) -> str | None:
    parts = urlsplit(url)
    prefix = prefix.rstrip("/") + "/"
    if f"{parts.scheme}://{parts.netloc}" != origin.rstrip("/"):
        return None
    if not (parts.path + "/").startswith(prefix) and parts.path != prefix.rstrip("/"):
        return None
    if exclude & set(parts.path.split("/")):
        return None
    return _normalize(url)


def url_slug(url: str, prefix: str) -> str:
    path = urlsplit(url).path.rstrip("/")
    rest = path[len(prefix.rstrip("/")):].strip("/") if path.startswith(prefix.rstrip("/")) else path.strip("/")
    rest = re.sub(r"\.html?$", "", rest)
    return rest.replace("/", "--") or "index"


def is_signin_url(url: str) -> bool:
    return bool(_SIGNIN.search(urlsplit(url).path.lower()))


def _ask_login() -> None:
    input("Sign in in the browser window, then press Enter here.")


def _open(page: Page, url: str) -> int:
    response = page.goto(url, timeout=NAV_TIMEOUT_MS)  # waits for the load event
    try:  # best effort: pages with analytics or live connections never go idle
        page.wait_for_load_state("networkidle", timeout=IDLE_WAIT_MS)
    except PlaywrightTimeout:
        pass
    return response.status if response else 200  # None only for same-document navigation


def _write(path: Path, title: str, url: str, markdown: str) -> None:
    meta = {"title": title, "url": url, "captured_at": datetime.now(UTC).isoformat(timespec="seconds")}
    front = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True)
    path.write_text(f"---\n{front}---\n{markdown}\n", encoding="utf-8")


def capture(start_url: str, out_dir: Path, prefix: str | None, exclude: set[str], single: bool, max_pages: int,
            profile_dir: Path, wait_for_login: Callable[[], None] = _ask_login) -> CaptureResult:
    """Breadth-first crawl from `start_url` over same-origin pages whose path starts with `prefix`.

    `prefix` defaults to the start URL's path up to its last `/`. `max_pages` caps pages opened, not pages saved.
    """
    parts = urlsplit(start_url)
    origin = f"{parts.scheme}://{parts.netloc}"
    prefix = prefix or parts.path[: parts.path.rfind("/") + 1] or "/"
    start = _normalize(start_url)
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    skipped: list[tuple[str, str]] = []
    queue, seen = deque([start]), {start}
    with sync_playwright() as pw:
        context = pw.chromium.launch_persistent_context(
            str(profile_dir), headless=os.environ.get("TUTOR_HEADLESS") == "1")
        try:
            page = context.pages[0] if context.pages else context.new_page()
            opened = 0
            while queue and opened < max_pages:
                url = queue.popleft()
                if opened:
                    time.sleep(PAUSE_S)
                try:
                    status = _open(page, url)
                    if not opened and is_signin_url(page.url):
                        wait_for_login()
                        status = _open(page, url)
                except PlaywrightTimeout:
                    opened += 1
                    skipped.append((url, "timeout"))
                    continue
                opened += 1
                if is_signin_url(page.url):
                    skipped.append((url, "sign-in"))
                    continue
                if in_scope(page.url, origin, prefix, exclude) is None:
                    skipped.append((url, "redirected"))
                    continue
                if status != 200:
                    skipped.append((url, f"HTTP {status}"))
                    continue
                data = page.evaluate(EXTRACT_JS)
                if not data["markdown"]:
                    skipped.append((url, "empty"))
                    continue
                path = out_dir / f"{url_slug(url, prefix)}.md"
                if path in saved:
                    skipped.append((url, "duplicate slug"))
                    continue
                _write(path, data["title"] or path.stem, url, data["markdown"])
                saved.append(path)
                if single:
                    break
                for link in page.evaluate(_LINKS_JS):
                    if (found := in_scope(link, origin, prefix, exclude)) and found not in seen:
                        seen.add(found)
                        queue.append(found)
        finally:
            context.close()
    return CaptureResult(saved, skipped)
