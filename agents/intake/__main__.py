"""`python -m agents.intake run PATH [PATH ...]`: run the intake agent over event files (JSON or PDF) or folders
of JSON events."""

import argparse
import os
import sys
from collections import Counter
from contextlib import nullcontext
from pathlib import Path

import logfire
from pydantic import ValidationError

from agents.intake.agent import OUTCOMES, Deps, Result, run_event
from agents.intake.medplum import Medplum, dotenv_settings
from agents.intake.models import load_event
from agents.intake.pdf import pdf_to_event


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


def run_file(file: Path, deps: Deps, model) -> Result | None:
    try:
        is_pdf = file.suffix.lower() == '.pdf'
        result = run_event(pdf_to_event(file) if is_pdf else load_event(file), deps, model=model)
        print(result.markdown)
        file.with_suffix('.pdf.md' if is_pdf else '.md').write_text(result.markdown)  # PDF and JSON runs both kept
    except Exception as e:  # a bad file, a model or EHR failure, or a failed save ends this event, not the run
        print(f'{file}  ERROR  {one_line(e)}')
        return None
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


def main(argv: list[str] | None = None, deps: Deps | None = None, model=None) -> int:
    parser = argparse.ArgumentParser(prog='python -m agents.intake', description='Run the referral intake agent.')
    commands = parser.add_subparsers(dest='command', required=True)
    run = commands.add_parser('run', help='run each event file (.json or .pdf), or every *.json in a folder')
    run.add_argument('paths', nargs='+', type=Path)
    args = parser.parse_args(argv)
    trace_to_logfire()

    files = event_files(args.paths)
    if deps is None:
        try:
            ehr = Medplum.from_env()
        except RuntimeError as e:
            for file in files:
                print(f'{file}  ERROR  {one_line(e)}')
            print(totals([None] * len(files)))
            return 1
        deps, owned = Deps(ehr=ehr), ehr
    else:
        owned = nullcontext()
    with owned:
        results = [run_file(file, deps, model) for file in files]
    print(totals(results))
    return 0 if all(results) else 1


if __name__ == '__main__':
    os.environ.update(dotenv_settings())  # Medplum credentials and LOGFIRE_TOKEN from the repo's .env
    sys.exit(main())
