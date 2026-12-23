"""`python -m agents.intake run PATH [PATH ...]`: run the intake agent over events (each a PDF and a JSON of the same
name; give either) or folders of them. `python -m agents.intake serve`: the viewer's local server."""

import argparse
import os
import sys
from collections import Counter
from collections.abc import Callable
from contextlib import closing, nullcontext
from pathlib import Path

import logfire
import psycopg
import uvicorn
from pydantic import ValidationError

from agents.intake import jobs
from agents.intake.agent import Deps, Result, run_event
from agents.intake.export import export
from agents.intake.medplum import Medplum, dotenv_settings
from agents.intake.models import OUTCOMES
from agents.intake.pdf import load_event, sha256
from agents.intake.ready import outcome_of

HOST = '127.0.0.1'  # the viewer has no login, so it is never served to other machines
PORT = 8010


def trace_to_logfire() -> None:
    """Send each run (model and tool calls, Medplum requests) to Logfire when LOGFIRE_TOKEN or .logfire/ is present;
    otherwise send and print nothing."""
    logfire.configure(send_to_logfire='if-token-present', service_name='intake', console=False)
    logfire.instrument_pydantic_ai()
    logfire.instrument_httpx()


def event_files(paths: list[Path]) -> list[Path]:
    return [file for path in paths for file in (sorted(path.glob('*.json')) if path.is_dir() else [path])]


def one_line(error: Exception) -> str:
    if isinstance(error, ValidationError):
        return '; '.join(f'{".".join(map(str, e["loc"])) or "event"}: {e["msg"]}' for e in error.errors())
    return ' '.join(f'{type(error).__name__}: {error}'.split())


def money(cost: float | None) -> str:
    return '$-' if cost is None else f'${cost:.4f}'


class Recorder:
    """Writes each event's job for the viewer. The viewer is optional: a database problem is printed, never raised.
    With no `connect` it records nothing."""

    def __init__(self, connect: Callable[[], psycopg.Connection] | None):
        self._connect, self._conn = connect, None

    def _open(self) -> None:
        self._conn = self._connect()
        jobs.init_db(self._conn)

    def write(self, event_id: str, action: Callable, *args):
        """`action(conn, *args)`, or None if it can't be written. An agent call can outlive an idle connection, so a
        dropped one is reopened once; after an outage the next write tries again."""
        for retry in (True, False):
            if self._connect is None:
                return None
            reused = self._conn is not None
            try:
                if not reused:
                    self._open()
                return action(self._conn, *args)
            except Exception as e:
                dropped = self._conn is None or self._conn.closed
                if dropped or not reused:
                    self.close()
                if not (retry and reused and dropped):
                    # Only the type of a driver error: its message can hold the connection's details.
                    reason = e if isinstance(e, jobs.Unavailable) else type(e).__name__
                    print(f'viewer: {event_id} not recorded: {reason}')
                    return None

    def finish(self, event_id: str, job_id, result: Result) -> None:
        saved = self.write(event_id, jobs.complete_job, job_id, result)
        if not saved and self._conn is not None:  # the database is up but refused the result
            self.write(event_id, jobs.fail_job, job_id, "The summary could not be recorded. Run this event again.")

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None


def remove_summary(file: Path) -> None:
    """Remove the summary of an earlier run, which may say READY. Only a summary: the path may be a typing mistake."""
    saved = file.with_suffix('.md')
    try:
        if saved != file and saved.is_file() and outcome_of(saved.read_text()) != 'UNKNOWN':
            saved.unlink()
    except (OSError, ValueError) as e:
        print(f'{saved}  not removed, and may be out of date: {one_line(e)}')


def run_file(file: Path, deps: Deps, model, recorder: Recorder) -> Result | None:
    job_id = None
    try:
        event, pdf = load_event(file), file.with_suffix('.pdf').resolve()
        job_id = recorder.write(event.event_id, jobs.start_job, event, str(pdf), sha256(pdf))
        result = run_event(event, deps, model=model)
        if job_id:
            recorder.finish(event.event_id, job_id, result)
            job_id = None  # the job is settled: a summary file that can't be saved doesn't undo it
        print(result.markdown)
        file.with_suffix('.md').write_text(result.markdown)
    except Exception as e:  # a bad file, a model or EHR failure, or a failed save ends this event, not the run
        print(f'{file}  ERROR  {one_line(e)}')
        remove_summary(file)
        if job_id:
            recorder.write(event.event_id, jobs.fail_job, job_id, one_line(e))
        return None
    except BaseException:  # Ctrl-C
        if job_id:
            recorder.write(event.event_id, jobs.cancel_job, job_id)
        raise
    print(f'{result.event_id}  {result.outcome}  {result.seconds:.1f}s  {money(result.cost_usd)}  '
          f'{result.tool_calls} tool calls')
    return result


def totals(results: list[Result | None]) -> str:
    done = [r for r in results if r]
    counts = Counter(r.outcome for r in done) | Counter(ERROR=len(results) - len(done))
    order = [*OUTCOMES, 'UNKNOWN', 'ERROR']
    parts = [f'{name} {counts[name]}' for name in order if counts[name]]
    costs = [r.cost_usd for r in done if r.cost_usd is not None]
    mean = f'{sum(r.seconds for r in done) / len(done):.1f}s' if done else '-'
    return '  '.join([f'{len(results)} events', *parts, money(sum(costs) if costs else None), f'mean {mean}'])


def main(argv: list[str] | None = None, deps: Deps | None = None, model=None,
         connect: Callable[[], psycopg.Connection] | None = None) -> int:
    """`connect` opens the jobs database. Given `deps` but no `connect` (offline tests), no job is recorded."""
    parser = argparse.ArgumentParser(prog='python -m agents.intake', description='Run the referral intake agent.')
    commands = parser.add_subparsers(dest='command', required=True)
    run = commands.add_parser('run', help='run each event (its .json or .pdf), or every *.json in a folder')
    run.add_argument('paths', nargs='+', type=Path)
    serve = commands.add_parser('serve', help='serve the viewer on this machine')
    serve.add_argument('--port', type=int, default=PORT)
    site = commands.add_parser('export', help='write the viewer and its synthetic referrals as static files')
    site.add_argument('out', type=Path, help='a folder that does not exist yet')
    args = parser.parse_args(argv)
    if args.command == 'serve':
        uvicorn.run('agents.intake.server:app', host=HOST, port=args.port)
        return 0
    if args.command == 'export':
        print(f'{export(args.out)} referrals written to {args.out}')
        return 0
    trace_to_logfire()

    files = event_files(args.paths)
    if deps is None:
        try:
            ehr = Medplum.from_env()
        except RuntimeError as e:
            for file in files:
                print(f'{file}  ERROR  {one_line(e)}')
                remove_summary(file)
            print(totals([None] * len(files)))
            return 1
        deps, owned = Deps(ehr=ehr), ehr
        if connect is None and os.environ.get('DATABASE_URL'):
            connect = jobs.connect
        elif connect is None:
            print('viewer: events not recorded: DATABASE_URL is not set')
    else:
        owned = nullcontext()
    with owned, closing(Recorder(connect)) as recorder:
        results = [run_file(file, deps, model, recorder) for file in files]
    print(totals(results))
    return 0 if all(results) else 1


if __name__ == '__main__':
    os.environ.update(dotenv_settings())  # from the repo's .env
    sys.exit(main())
