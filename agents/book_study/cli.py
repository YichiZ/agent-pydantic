import argparse
import asyncio
import os
import random
import sys
from pathlib import Path

import httpx
import openai
import psycopg
import pypdf
from pydantic_ai.exceptions import ModelAPIError, ModelAuthenticationError, UnexpectedModelBehavior, UserError
from pydantic_ai.providers.openai_codex import CredentialsRefreshError

from agents.book_study import db
from agents.book_study.db import mastery
from agents.book_study.ingest import SEP

DB_DOWN = "Postgres not running: docker compose -f agents/book_study/docker-compose.yml up -d"
NO_KEY = "OPENAI_API_KEY is not set: run with `uv run --env-file <main checkout>/.env ...`"
NO_BOOK = "No book ingested yet: run `ingest <pdf>` first."
CODEX_AUTH = "Codex sign-in failed: run `codex login`, then try again."
BAD_KEY = "OpenAI rejected OPENAI_API_KEY: check the key in your .env."


def _error(msg: str) -> int:
    print(msg, file=sys.stderr)
    return 1


def _connect() -> psycopg.Connection:
    conn = db.connect()
    db.init_db(conn)  # idempotent; lets every command run on a fresh database
    return conn


def ingest(args) -> int:
    from agents.book_study.ingest import ingest as run_ingest

    pdf = Path(args.pdf)
    if not pdf.is_file():
        return _error(f"could not read PDF: {pdf}")
    conn = _connect()
    # interim: replaced in Task 7 — the only project; the migrated book is replaced rather than duplicated.
    if conn.execute("SELECT 1 FROM projects LIMIT 1").fetchone() is None:
        db.create_project(conn, db.MIGRATED_PROJECT)
    try:
        pid = db.project_id(conn, None)
    except ValueError as e:
        return _error(str(e))
    migrated = conn.execute("SELECT 1 FROM sources WHERE project_id = %s AND name = %s",
                            (pid, db.MIGRATED_SOURCE)).fetchone()
    sid = db.upsert_source(conn, pid, db.MIGRATED_SOURCE if migrated else pdf.stem, "pdf", str(pdf))
    try:
        count = asyncio.run(run_ingest(conn, sid, pdf))
    except (pypdf.errors.PdfReadError, FileNotFoundError):
        return _error(f"could not read PDF: {pdf}")
    except ModelAuthenticationError:
        return _error(BAD_KEY)
    except ValueError as e:  # e.g. a PDF without bookmarks
        return _error(f"Cannot ingest {pdf}: {e}")
    print(f"ingested {count} chunks")
    return 0


def _turn_failed(e: Exception) -> None:
    """One line about a failed turn; the history stays as it was, so the user can just ask again."""
    detail = str(e).strip().splitlines()[0] if str(e).strip() else ""
    print(f"That turn failed ({type(e).__name__}: {detail}); ask again.", file=sys.stderr)


async def _repl(conn: psycopg.Connection) -> int:
    from agents.book_study.agent import Deps, study_agent

    deps, history = Deps(conn, random.Random(), db.project_id(conn, None)), []  # interim: replaced in Task 7
    while True:
        try:
            line = input("you> ").strip()
        except EOFError:
            return 0
        if line in ("exit", "quit"):
            return 0
        if not line:
            continue
        try:
            result = await study_agent().run(line, deps=deps, message_history=history)
        except CredentialsRefreshError:
            return _error(CODEX_AUTH)
        except UserError as e:
            if "codex" not in str(e).lower():
                raise
            return _error(CODEX_AUTH)
        except ModelAPIError as e:
            status = getattr(e, "status_code", None)
            if status in (401, 403) or isinstance(e, ModelAuthenticationError):
                return _error(f"Model sign-in rejected (HTTP {status}): run `codex login` and check "
                              "OPENAI_API_KEY.")
            _turn_failed(e)
            continue
        except (UnexpectedModelBehavior, openai.OpenAIError, httpx.HTTPError) as e:
            _turn_failed(e)
            continue
        history = result.all_messages()
        print(result.output)


def chat(_args) -> int:
    conn = _connect()
    if conn.execute("SELECT 1 FROM chunks LIMIT 1").fetchone() is None:
        return _error(NO_BOOK)
    try:
        return asyncio.run(_repl(conn))  # one event loop for the session: the cached model client binds to it
    except KeyboardInterrupt:
        return 0


def progress(_args) -> int:
    conn = _connect()
    chapters = [r[0] for r in conn.execute("SELECT chapter FROM chunks GROUP BY chapter ORDER BY min(id)")]
    if not chapters:
        return _error(NO_BOOK)
    # interim: replaced in Task 7 — the only project, keyed back to section paths.
    scores = {s.section_path: m for s, m in mastery(conn, db.project_id(conn, None)).items()}
    for chapter in chapters:
        print(chapter)
        sections = [p for p in scores if p.split(SEP)[0] == chapter]
        # Weakest first; unseen counts as weakest.
        for path in sorted(sections, key=lambda p: (scores[p] is not None, scores[p] or 0.0, p)):
            m = scores[path]
            print(f"  {path.split(SEP, 1)[1]}: {'unseen' if m is None else f'{m:.1f}'}")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m agents book_study")
    sub = parser.add_subparsers(required=True)
    p = sub.add_parser("ingest", help="replace the book with this PDF (quiz history is kept)")
    p.add_argument("pdf")
    p.set_defaults(fn=ingest, model=True)
    sub.add_parser("chat", help="ask about the book or get quizzed").set_defaults(fn=chat, model=True)
    sub.add_parser("progress", help="mastery per section, weakest first").set_defaults(fn=progress, model=False)
    args = parser.parse_args(argv)
    if args.model and not os.environ.get("OPENAI_API_KEY"):
        return _error(NO_KEY)
    try:
        return args.fn(args)
    except psycopg.OperationalError:
        return _error(DB_DOWN)
