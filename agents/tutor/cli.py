import argparse
import asyncio
import os
import random
import re
import shutil
import sys
import uuid
from pathlib import Path

import httpx
import openai
import psycopg
import pypdf
from pydantic_ai.exceptions import ModelAPIError, ModelAuthenticationError, UnexpectedModelBehavior, UserError
from pydantic_ai.providers.openai_codex import CredentialsRefreshError

from agents.tutor import db
from agents.tutor.db import mastery
from agents.tutor.ingest import SEP

NO_KEY = "OPENAI_API_KEY is not set: run with `uv run --env-file <main checkout>/.env ...`"
NO_SOURCES = ("Nothing ingested yet: run `project create NAME --user EMAIL`, then "
              "`ingest --project NAME --user EMAIL PATH`.")
CODEX_AUTH = "Codex sign-in failed: run `codex login`, then try again."
BAD_KEY = "OpenAI rejected OPENAI_API_KEY: check the key in your .env."
NO_USER = "pass --user EMAIL: the account whose quiz history to use"
NO_OWNER = "pass --user EMAIL with --project: whose project it is (or --template SLUG for a starter template)"
DATA_DIR = Path(__file__).parent / "data"  # gitignored: captured pages and the browser profile


def _error(msg: str) -> int:
    print(msg, file=sys.stderr)
    return 1


def _connect() -> psycopg.Connection:
    conn = db.connect()
    db.init_db(conn)  # idempotent; lets every command run on a fresh database
    return conn


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def project_create(args) -> int:
    name = args.name.strip()
    if not name:
        return _error("a project needs a name")
    conn = _connect()
    try:
        db.create_project(conn, name, db.user_id_for(conn, args.user))
    except ValueError as e:
        return _error(str(e))
    print(f"created project {name} for {args.user}")
    return 0


def project_list(_args) -> int:
    rows = db.list_projects(_connect())
    if not rows:
        print("no projects yet: run `project create NAME --user EMAIL` or `ingest --template SLUG PATH`")
    for owner, name, n in rows:
        print(f"{owner}: {name} ({_plural(n, 'source')})")
    return 0


def _target_project(conn: psycopg.Connection, args, create_template: bool = False) -> uuid.UUID:
    """--template SLUG's project, or --project NAME of --user EMAIL. ValueError (one line) otherwise."""
    if args.template:
        return db.template_id(conn, args.template, create=create_template)
    if not args.user:
        raise ValueError(NO_OWNER)
    return db.project_id(conn, args.project, db.user_id_for(conn, args.user))


def ingest(args) -> int:
    from agents.tutor.ingest import ingest as run_ingest

    path = Path(args.path)
    if not path.exists():
        return _error(f"no such file or folder: {path}")
    kind = "web" if path.is_dir() else "pdf"
    name = args.source or (path.name if path.is_dir() else path.stem)
    conn = _connect()
    try:
        pid = _target_project(conn, args, create_template=True)
    except ValueError as e:
        return _error(str(e))
    row = conn.execute("SELECT id, kind FROM sources WHERE project_id = %s AND lower(name) = lower(%s)", (pid, name)).fetchone()
    if row and row[1] != kind:
        return _error(f"source {name!r} is a {row[1]} source; pick another --source for a {kind}")
    # A new source exists only while its first ingest runs; an existing one is refreshed only after success.
    sid = row[0] if row else db.upsert_source(conn, pid, name, kind, str(path))
    ok = False
    try:
        count = asyncio.run(run_ingest(conn, sid, path))
        ok = True
    except (pypdf.errors.PdfReadError, FileNotFoundError):
        return _error(f"could not read PDF: {path}")
    except ModelAuthenticationError:
        return _error(BAD_KEY)
    except ValueError as e:  # e.g. a PDF without bookmarks, a folder without captured pages
        return _error(f"Cannot ingest {path}: {e}")
    finally:
        if not ok and row is None:
            db.remove_source(conn, pid, name)
    db.upsert_source(conn, pid, name, kind, str(path))
    print(f"{'replaced' if row else 'created'} source {name}: {_plural(count, 'chunk')}")
    return 0


def remove_source(args) -> int:
    conn = _connect()
    try:
        db.remove_source(conn, _target_project(conn, args), args.name)
    except ValueError as e:
        return _error(str(e))
    print(f"removed source {args.name} with its chunks and quiz history")
    return 0


def capture_web(args) -> int:
    from playwright.sync_api import Error as PlaywrightError

    from agents.tutor import capture  # lazy: playwright is only needed here

    slug = re.sub(r"[^a-z0-9]+", "-", args.source.lower()).strip("-")
    if not slug:
        return _error(f"--source {args.source!r} needs a letter or digit to name its folder")
    out = DATA_DIR / "web" / slug
    if args.replace and out.exists():
        shutil.rmtree(out)
    try:
        result = capture.capture(args.url, out, args.prefix, set(args.exclude), args.single, args.max_pages,
                                 DATA_DIR / "browser-profile")
    except PlaywrightError as e:
        return _error(f"capture failed: {str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__}")
    print(f"saved {_plural(len(result.saved), 'page')} to {out}")
    for url, reason in result.skipped:
        print(f"skipped {url}: {reason}")
    print(f'next: ingest --project PROJECT --source "{args.source}" {out}')
    return 0


def _study_project(conn: psycopg.Connection, name: str | None, user_id: uuid.UUID) -> uuid.UUID:
    """The user's project to chat about or report on. ValueError (one line) when it can't be picked or holds
    nothing."""
    if name is None and conn.execute("SELECT 1 FROM projects WHERE user_id = %s LIMIT 1", (user_id,)).fetchone() is None:
        raise ValueError(NO_SOURCES)
    pid = db.project_id(conn, name, user_id)
    if conn.execute("SELECT 1 FROM chunks c JOIN sources s ON s.id = c.source_id WHERE s.project_id = %s LIMIT 1",
                    (pid,)).fetchone() is None:
        raise ValueError(NO_SOURCES)
    return pid


def _turn_failed(e: Exception) -> None:
    from agents.tutor.agent import turn_failed

    print(turn_failed(e), file=sys.stderr)


async def _repl(conn: psycopg.Connection, project_id: uuid.UUID, user_id: uuid.UUID) -> int:
    from agents.tutor.agent import Deps, split_suggestions, study_agent, without_suggestions

    deps, history = Deps(db.local(conn), random.Random(), project_id, user_id), []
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
        history, suggestions = without_suggestions(result.all_messages())
        print(split_suggestions(result.output)[0])
        print("".join(f"  › {s}\n" for s in suggestions), end="")


def chat(args) -> int:
    if not args.user:
        return _error(NO_USER)
    conn = _connect()
    try:
        uid = db.user_id_for(conn, args.user)
        pid = _study_project(conn, args.project, uid)
    except ValueError as e:
        return _error(str(e))
    try:
        return asyncio.run(_repl(conn, pid, uid))  # one event loop for the session: the cached model client binds to it
    except KeyboardInterrupt:
        return 0


SECTIONS_SQL = """
SELECT s.name, s.kind, c.source_id, c.section_key, c.section_path, c.chapter
FROM chunks c JOIN sources s ON s.id = c.source_id WHERE s.project_id = %s
GROUP BY s.name, s.kind, s.ingested_at, c.source_id, c.section_key, c.section_path, c.chapter
ORDER BY s.ingested_at, s.name, min(c.ord)
"""


def _weakest(m: float | None) -> tuple[bool, float]:
    return m is not None, m or 0.0  # unseen counts as weakest


def _score(m: float | None) -> str:
    return "unseen" if m is None else f"{m:.1f}"


def _print_source(kind: str, chapters: dict[str, list[tuple[str, float | None]]]) -> None:
    """PDF chapters in book order, web lessons weakest first; sections weakest first within each."""
    groups = list(chapters.items())
    if kind == "web":
        groups.sort(key=lambda g: (min(_weakest(m) for _, m in g[1]), g[0]))
    for chapter, sections in groups:
        if [p for p, _ in sections] == [chapter]:  # a lesson, or a chapter without sections
            print(f"  {chapter}: {_score(sections[0][1])}")
            continue
        print(f"  {chapter}")
        for path, m in sorted(sections, key=lambda s: (_weakest(s[1]), s[0])):
            print(f"    {path.split(SEP, 1)[1] if SEP in path else path}: {_score(m)}")


def progress(args) -> int:
    if not args.user:
        return _error(NO_USER)
    conn = _connect()
    try:
        uid = db.user_id_for(conn, args.user)
        pid = _study_project(conn, args.project, uid)
    except ValueError as e:
        return _error(str(e))
    scores = {(s.source_id, s.section_key): m for s, m in mastery(conn, pid, uid).items()}
    by_source: dict[tuple[str, str], dict[str, list]] = {}
    for name, kind, sid, key, path, chapter in conn.execute(SECTIONS_SQL, (pid,)):
        by_source.setdefault((name, kind), {}).setdefault(chapter, []).append((path, scores.get((sid, key))))
    for (name, kind), chapters in sorted(by_source.items()):
        print(name)
        _print_source(kind, chapters)
    return 0


def migrate(_args) -> int:
    db.migrate(db.connect())
    print("tutor schema migrated")
    return 0


def waitlist(_args) -> int:
    rows = db.waiting(_connect())
    if not rows:
        print("nobody is waiting")
    for email, joined, invited in rows:
        print(f"{joined:%Y-%m-%d}  {email}{'  (invited)' if invited else ''}")
    return 0


NO_JWT_SECRET = ("SUPABASE_JWT_SECRET is not set: copy the legacy JWT secret from Supabase → Settings → JWT Keys")


def agent_token(_args) -> int:
    from agents.tutor.agent_token import agent_token

    if not (secret := os.environ.get("SUPABASE_JWT_SECRET")):
        return _error(NO_JWT_SECRET)
    print(agent_token(secret))
    return 0


def serve(args) -> int:
    import uvicorn

    from agents.tutor.server import NO_SECRET

    if not os.environ.get("TUTOR_SECRET"):
        return _error(NO_SECRET)
    uvicorn.run("agents.tutor.server:app", host=args.host, port=args.port)
    return 0


def _positive(value: str) -> int:
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return n


def _add_target(p: argparse.ArgumentParser, template_help: str) -> None:
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("--project", help="a user's project, by name (with --user)")
    target.add_argument("--template", metavar="SLUG", help=template_help)
    p.add_argument("--user", metavar="EMAIL", help="the project's owner (with --project)")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m agents tutor")
    sub = parser.add_subparsers(required=True)

    project = sub.add_parser("project", help="create or list projects").add_subparsers(required=True)
    p = project.add_parser("create", help="start an empty project for a user")
    p.add_argument("name")
    p.add_argument("--user", required=True, metavar="EMAIL", help="the project's owner")
    p.set_defaults(fn=project_create, model=False)
    project.add_parser("list", help="templates and every user's projects, with source counts"
                       ).set_defaults(fn=project_list, model=False)

    p = sub.add_parser("ingest", help="add a PDF or captured folder to a project, or replace a source with it "
                                      "(quiz history is kept)")
    _add_target(p, "the starter template to build (made if missing); users get copies of it, not later changes")
    p.add_argument("--source", help="source name (default: the file stem or folder name)")
    p.add_argument("path", help="a PDF with bookmarks, or a folder written by capture-web")
    p.set_defaults(fn=ingest, model=True)

    p = sub.add_parser("remove-source", help="delete a source with its chunks and quiz history")
    _add_target(p, "a starter template")
    p.add_argument("name")
    p.set_defaults(fn=remove_source, model=False)

    p = sub.add_parser("capture-web", help="save web pages under a URL prefix as Markdown (you sign in yourself)")
    p.add_argument("url")
    p.add_argument("--source", required=True, help="names the folder data/web/<slug>/")
    p.add_argument("--prefix", help="URL path to stay under (default: the start URL's folder)")
    p.add_argument("--exclude", action="extend", nargs="+", default=[], metavar="SEG",
                   help="skip URLs with any of these path segments")
    p.add_argument("--single", action="store_true", help="save only the start page")
    p.add_argument("--max-pages", type=_positive, default=50, help="pages to open at most (default 50)")
    p.add_argument("--replace", action="store_true", help="empty the folder first")
    p.set_defaults(fn=capture_web, model=False)

    for name, fn, help_ in (("chat", chat, "ask about a project's sources or get quizzed"),
                            ("progress", progress, "mastery per source and section, weakest first")):
        p = sub.add_parser(name, help=help_)
        p.add_argument("--project", help="needed when there is more than one project")
        p.add_argument("--user", metavar="EMAIL", help="the account whose quiz history to use (required)")
        p.set_defaults(fn=fn, model=name == "chat")

    sub.add_parser("migrate", help="set up the web app's view, grants and row security (once, and after upgrades)"
                   ).set_defaults(fn=migrate, model=False)

    sub.add_parser("waitlist", help="who is waiting for an account, longest wait first"
                   ).set_defaults(fn=waitlist, model=False)

    sub.add_parser("agent-token", help="print the server's REST API token, role tutor_agent (needs SUPABASE_JWT_SECRET)"
                   ).set_defaults(fn=agent_token, model=False)

    p = sub.add_parser("serve", help="the agent over HTTP for the web app (needs TUTOR_SECRET)")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(fn=serve, model=True)
    args = parser.parse_args(argv)
    if args.model and not os.environ.get("OPENAI_API_KEY"):
        return _error(NO_KEY)
    try:
        return args.fn(args)
    except db.MissingDatabaseURL as e:
        return _error(str(e))
    except psycopg.OperationalError as e:
        first = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
        return _error(f"cannot reach the database ({first}); check DATABASE_URL")
