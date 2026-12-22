"""Run the edge cases live: `uv run python -m agents.intake.evals [--trials N] [--case NAME ...]`.

Each fax goes the production way: OCR, the real agent, the real Medplum. A trial passes only if the outcome is one of
the case's accepted ones and a judge finds that the summary tells the coordinator about the problem. A crash, an EHR
failure or a judge failure is an error, never a failed trial. Exits 0 only when every trial passed.
"""

import argparse
import asyncio
import json
import os
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean

import yaml
from pydantic_evals import Case, Dataset
from pydantic_evals.evaluators import EvaluationReason, Evaluator, EvaluatorContext
from pydantic_evals.evaluators.llm_as_a_judge import judge_output

from agents.intake.__main__ import money, trace_to_logfire
from agents.intake.agent import MODEL, Deps, Result, run_event
from agents.intake.medplum import Medplum, MedplumError, dotenv_settings
from agents.intake.models import Event
from agents.intake.pdf import load_event

HERE = Path(__file__).parent
CONCURRENCY = 8  # trials at once; they mostly wait on the model
OCR_PROCESSES = 6
TRIAL_TIMEOUT = 300  # seconds; a stuck model call becomes an error instead of holding up the run
JUDGE_MODEL = 'openai-codex:gpt-6.1-terra'  # the Codex subscription, like the agent

RUBRIC = '''The summary is written for a clinic's intake coordinator. The referral has this problem: {problem}.
Pass if a coordinator reading the summary would know about this problem and that it must be resolved. Judge the meaning,
not the wording: it need not use these words or repeat every detail.
Fail if the summary does not raise it, only quotes or repeats the page without treating it as a problem, or raises only
other problems.'''


def load_cases() -> list[dict]:
    return yaml.safe_load((HERE / 'cases.yaml').read_text())


class StrictEhr:
    """The EHR for one trial. The agent's tools turn a failed lookup into text for the model, so keep it to raise later."""

    def __init__(self, ehr):
        self.ehr, self.error = ehr, None

    def __getattr__(self, name):
        def call(*args):
            try:
                return getattr(self.ehr, name)(*args)
            except MedplumError as e:
                self.error = e
                raise
        return call


def run_trial(event: Event, deps: Deps) -> Result:
    ehr = StrictEhr(deps.ehr)
    result = run_event(event, Deps(ehr=ehr))
    if ehr.error:
        raise ehr.error
    return result


@dataclass
class HandlesEdgeCase(Evaluator[Event, Result, dict]):
    async def evaluate(self, ctx: EvaluatorContext[Event, Result, dict]) -> dict[str, bool | EvaluationReason]:
        grade = await judge_output(ctx.output.markdown, RUBRIC.format(problem=ctx.metadata['problem']), JUDGE_MODEL)
        outcome_ok = ctx.output.outcome in ctx.metadata['accept']
        print(f'{ctx.name}  {ctx.output.outcome}  handled={outcome_ok and grade.pass_}', file=sys.stderr, flush=True)
        return {'outcome': outcome_ok, 'flagged': EvaluationReason(grade.pass_, grade.reason), 'handled': outcome_ok and grade.pass_}


async def evaluate(cases: list[dict], trials: int, deps: Deps):
    with ProcessPoolExecutor(OCR_PROCESSES) as pool:  # processes, because pdfium is not thread-safe
        events = list(pool.map(load_event, [HERE / 'faxes' / f'{c["event_id"]}.pdf' for c in cases]))
    dataset = Dataset(
        name='intake-edge-cases',
        cases=[Case(name=c['name'], inputs=event, metadata=c) for c, event in zip(cases, events, strict=True)],
        evaluators=[HandlesEdgeCase()])

    async def intake(event: Event) -> Result:
        return await asyncio.to_thread(run_trial, event, deps)

    return await dataset.evaluate(intake, name='intake edge cases', max_concurrency=CONCURRENCY, repeat=trials,
                                  task_timeout=TRIAL_TIMEOUT, progress=False)


def summarise(report) -> dict[str, list[dict]]:
    """Every graded trial by case name; a trial that crashed has only its error."""
    rows = defaultdict(list)
    for r in report.cases:
        name = r.source_case_name or r.name
        if r.evaluator_failures:
            rows[name].append({'error': r.evaluator_failures[0].error_message})
            continue
        rows[name].append({
            **{key: result.value for key, result in r.assertions.items()}, 'actual': r.output.outcome,
            'judge': r.assertions['flagged'].reason, 'summary': r.output.markdown,
            'seconds': round(r.output.seconds, 1), 'cost_usd': r.output.cost_usd})
    for f in report.failures:
        rows[f.source_case_name or f.name].append({'error': f.error_message})
    return dict(rows)


def print_table(cases: list[dict], rows: dict[str, list[dict]]) -> None:
    print('| Case | Handled | Outcome ok | Flagged | Outcomes | Errors | Mean s | Mean cost |\n|---|---|---|---|---|---|---|---|')
    for case in cases:
        graded = [r for r in rows[case['name']] if 'error' not in r]
        n, errors = len(graded), len(rows[case['name']]) - len(graded)
        counts = [f'{sum(r[key] for r in graded)}/{n}' for key in ('handled', 'outcome', 'flagged')]
        costs = [r['cost_usd'] for r in graded if r['cost_usd'] is not None]
        print('|', ' | '.join([
            case['name'], *counts, ', '.join(sorted({r['actual'] for r in graded})), str(errors),
            f'{mean(r["seconds"] for r in graded):.1f}' if graded else '-', money(mean(costs) if costs else None)]), '|')


def main() -> int:
    parser = argparse.ArgumentParser(prog='python -m agents.intake.evals')
    parser.add_argument('--trials', type=int, default=3)
    parser.add_argument('--case', action='append', help='only this case (repeatable)')
    parser.add_argument('--out', type=Path, help='also write every trial to this JSON file')
    args = parser.parse_args()
    cases = [c for c in load_cases() if not args.case or c['name'] in args.case]
    if unknown := set(args.case or []) - {c['name'] for c in cases}:
        parser.error(f'no such case: {", ".join(sorted(unknown))}')
    os.environ.setdefault('OMP_THREAD_LIMIT', '1')  # one core per Tesseract: the pool already runs several
    trace_to_logfire()
    with Medplum.from_env() as ehr:
        rows = summarise(asyncio.run(evaluate(cases, args.trials, Deps(ehr=ehr))))
    print_table(cases, rows)
    for error in sorted({f'{name}: {r["error"]}' for name, trials in rows.items() for r in trials if 'error' in r}):
        print(f'ERROR  {error}')
    if args.out:
        args.out.write_text(json.dumps({
            'run_at': datetime.now(UTC).isoformat(timespec='seconds'), 'model': MODEL, 'judge': JUDGE_MODEL,
            'trials': args.trials, 'cases': rows}, indent=2, ensure_ascii=False) + '\n')
    return 0 if all(r.get('handled') for trials in rows.values() for r in trials) else 1


if __name__ == '__main__':
    os.environ.update(dotenv_settings())
    sys.exit(main())
