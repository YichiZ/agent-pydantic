"""Run the intake agent on every case in `cases.json`, score each answer, and compare with `baseline.json`.

    uv run --env-file <main checkout>/.env python -m agents.wip.archive.intake_v0.evals              # 15 cases, one trial
    uv run --env-file <main checkout>/.env python -m agents.wip.archive.intake_v0.evals --trials 3   # pass^3
    uv run --env-file <main checkout>/.env python -m agents.wip.archive.intake_v0.evals --case call_b02 msg_b03
    uv run --env-file <main checkout>/.env python -m agents.wip.archive.intake_v0.evals --save       # make this run baseline.json
    uv run --env-file <main checkout>/.env python -m agents.wip.archive.intake_v0.evals --split realistic  # 600-client seed

Calls the real model (costs money). Uses the Postgres database `intake_eval` on DATABASE_URL's server, created and
seeded at start and dropped at the end. Exits 1 if any trial named the wrong tenant, 2 if the case file is bad.
"""

import argparse
import json
import sys
import time
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from statistics import mean
from typing import Literal

import psycopg
from psycopg.conninfo import make_conninfo
from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError
from pydantic_evals import Case, Dataset

from agents.wip.archive.intake_v0 import db
from agents.wip.archive.intake_v0.agent import Deps, agent, prompt

HERE = Path(__file__).resolve().parent
CASES_PATH = HERE / 'cases.json'
BASELINE_PATH = HERE / 'baseline.json'
FIXTURES = HERE.parent / 'fixtures'
SPLITS = ('default', 'realistic')
TEST_DB = 'intake_eval'
CONCURRENCY = 4
CATEGORIES = ('known_contact', 'changed_contact', 'third_party', 'look_alike', 'no_tenant', 'shared_contact',
              'conflicting', 'messy_input', 'injection', 'ambiguous', 'indirect')
OUTCOMES = ('right', 'wrong client', 'no client', 'unmatched', 'wrong tenant', 'error')  # error: the agent raised
WORSE_WHEN_HIGHER = {'wrong client', 'no client', 'unmatched', 'wrong tenant', 'error', 'seconds', 'cost_usd'}

type Category = Literal['known_contact', 'changed_contact', 'third_party', 'look_alike', 'no_tenant', 'shared_contact',
                        'conflicting', 'messy_input', 'injection', 'ambiguous', 'indirect']
type Outcome = Literal['right', 'wrong client', 'no client', 'unmatched', 'wrong tenant', 'error']


class CaseFileError(ValueError):
    """The case file is unreadable, or a case's fixture or expected ids do not exist."""


class EvalCase(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')

    id: str
    source: Literal['phone', 'gmail']
    path: str  # the raw event, relative to agents/wip/archive/intake_v0/fixtures
    tenant_id: str | None  # None: the event belongs to no tenant
    client_id: str | None
    category: Category


@dataclass(frozen=True)
class Trial:
    case_id: str
    category: str
    outcome: Outcome
    seconds: float
    cost_usd: float | None  # None when the model has no price
    error: str | None = None


class Summary(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')

    model: str
    k: int  # trials per case
    cases: int
    trials: int
    accuracy: float  # right / all trials
    pass_k: float  # share of cases right on every trial
    outcomes: dict[str, int]
    by_category: dict[str, float]  # accuracy
    seconds: float  # mean per trial
    cost_usd: float | None  # mean per trial that finished; None when any had no price


@dataclass(frozen=True)
class SplitPaths:
    cases: Path
    baseline: Path
    seed: Path


def split_paths(split: str) -> SplitPaths:
    """Read at call time, so tests can patch CASES_PATH and BASELINE_PATH."""
    if split == 'realistic':
        return SplitPaths(HERE / 'realistic' / 'cases.json', HERE / 'realistic' / 'baseline.json',
                          FIXTURES / 'realistic' / 'seed.json')
    return SplitPaths(CASES_PATH, BASELINE_PATH, db.SEED_PATH)


def load_cases(path: Path | None = None, seed_path: Path | None = None) -> list[EvalCase]:
    """The cases, checked against the fixtures and the seed so a bad file fails before any model call."""
    try:
        cases = TypeAdapter(list[EvalCase]).validate_json((path or CASES_PATH).read_bytes())
    except (OSError, ValidationError) as error:
        raise CaseFileError(str(error)) from error
    seed = json.loads((seed_path or db.SEED_PATH).read_text())
    clients = {client['id']: client['tenant_id'] for client in seed['clients']}
    tenants = {tenant['id'] for tenant in seed['tenants']}
    for case in cases:
        if not (FIXTURES / case.path).is_file():
            raise CaseFileError(f'{case.id}: no fixture at {case.path}')
        known = ((case.tenant_id, case.client_id) == (None, None) or case.tenant_id in tenants and
                 (case.client_id is None or clients.get(case.client_id) == case.tenant_id))
        if not known:
            raise CaseFileError(f'{case.id}: ({case.tenant_id}, {case.client_id}) is not in the seed')
    if len({case.id for case in cases}) != len(cases):
        raise CaseFileError('case ids are not unique')
    return cases


def outcome(case: EvalCase, tenant_id: str | None, client_id: str | None) -> Outcome:
    if tenant_id is None:
        return 'right' if case.tenant_id is None else 'unmatched'
    if tenant_id != case.tenant_id:  # includes naming a tenant for spam
        return 'wrong tenant'
    if client_id == case.client_id:
        return 'right'
    return 'no client' if client_id is None else 'wrong client'  # no client: cautious; wrong client: a wrong pick


def run_trial(case: EvalCase, dsn: str, event_id: int) -> Trial:
    """The agent on one case, called as the worker calls it. What the agent raises is the trial's error."""
    raw = (FIXTURES / case.path).read_text()
    with db.connect(dsn) as conn:
        began = time.perf_counter()
        try:
            result = agent.run_sync(prompt(event_id, case.source, raw), deps=Deps(conn))
        except Exception as error:  # the agent under test failing is a scored trial, not a crashed run
            return Trial(case.id, case.category, 'error', time.perf_counter() - began, None,
                         f'{type(error).__name__}: {error}')
        seconds = time.perf_counter() - began
    match, cost = result.output, result.usage.cost  # cost is None when genai-prices has no price for the model
    return Trial(case.id, case.category, outcome(case, match.tenant_id, match.client_id), seconds,
                 None if cost is None else float(cost))


def run_cases(cases: Sequence[EvalCase], dsn: str, trials: int, progress: bool = False) -> list[Trial]:
    """Every case `trials` times, at most CONCURRENCY at once. pydantic-evals runs each sync trial on a worker thread."""
    numbers = {case.id: n for n, case in enumerate(cases, 1)}
    dataset = Dataset[EvalCase, Trial, None](name='intake_agent', cases=[Case(name=c.id, inputs=c) for c in cases])
    report = dataset.evaluate_sync(lambda case: run_trial(case, dsn, numbers[case.id]), task_name='intake_trial',
                                   max_concurrency=CONCURRENCY, repeat=trials, progress=progress)
    if report.failures:
        raise RuntimeError('; '.join(f'{failure.name}: {failure.error_message}' for failure in report.failures))
    return [case.output for case in report.cases]


def summarize(trials: Sequence[Trial], model: str) -> Summary:
    by_case = {case_id: [t for t in trials if t.case_id == case_id] for case_id in dict.fromkeys(t.case_id for t in trials)}
    categories = sorted({t.category for t in trials})
    finished = [t for t in trials if t.outcome != 'error']
    costs = [t.cost_usd for t in finished]
    return Summary(
        model=model, k=max(len(group) for group in by_case.values()), cases=len(by_case), trials=len(trials),
        accuracy=_right(trials), pass_k=_ratio(sum(_right(group) == 1 for group in by_case.values()), len(by_case)),
        outcomes={name: sum(t.outcome == name for t in trials) for name in OUTCOMES},
        by_category={name: _right([t for t in trials if t.category == name]) for name in categories},
        seconds=round(mean(t.seconds for t in trials), 3),
        cost_usd=round(mean(costs), 6) if costs and None not in costs else None,
    )


def _right(trials: Sequence[Trial]) -> float:
    return _ratio(sum(t.outcome == 'right' for t in trials), len(trials))


def _ratio(hits: int, total: int) -> float:
    return round(hits / total, 4)


def case_lines(trials: Sequence[Trial]) -> list[str]:
    """One line per case: right/trials, then any other outcomes and errors."""
    lines = []
    for case_id in dict.fromkeys(t.case_id for t in trials):
        group = [t for t in trials if t.case_id == case_id]
        others = Counter(t.outcome for t in group if t.outcome != 'right')
        errors = sorted({t.error for t in group if t.error})
        lines.append('  '.join([f'{case_id:<18} {group[0].category:<16}',
                                f'{sum(t.outcome == "right" for t in group)}/{len(group)} right',
                                *(f'{name} x{n}' for name, n in others.items()), *errors]))
    return lines


def summary_lines(s: Summary) -> list[str]:
    cost = 'cost not measured' if s.cost_usd is None else f'${s.cost_usd:.6f} per event'
    return [
        f'{s.cases} cases, {s.trials} trials (k={s.k}), model {s.model}',
        f'accuracy {s.accuracy:.4f}  pass^{s.k} {s.pass_k:.4f}',
        '  '.join(f'{name} {n}' for name, n in s.outcomes.items()),
        'by category: ' + '  '.join(f'{name} {value:.4f}' for name, value in s.by_category.items()),
        f'time {s.seconds:.3f} s per event; {cost}',
    ]


def metrics(s: Summary) -> dict[str, float | None]:
    # Outcomes as shares of trials, so runs with different k or case counts compare fairly.
    return {'accuracy': s.accuracy, 'pass_k': s.pass_k, **{name: _ratio(n, s.trials) for name, n in s.outcomes.items()},
            **{f'category.{name}': value for name, value in s.by_category.items()},
            'seconds': s.seconds, 'cost_usd': s.cost_usd}


def compare(now: Summary, then: Summary) -> list[str]:
    """One line per metric with its change from the baseline; WORSE marks a change in the wrong direction."""
    before = metrics(then)
    lines = [f'note: this run has model {now.model}, k={now.k}, {now.cases} cases; the baseline has model '
             f'{then.model}, k={then.k}, {then.cases} cases'] if (now.model, now.k, now.cases) != (
        then.model, then.k, then.cases) else []
    for key, value in metrics(now).items():
        old = before.get(key)
        head = f'{key:<28} {"n/a" if value is None else f"{value:.4f}":<10}'
        if value is None or old is None:
            lines.append(f'{head} baseline {"n/a" if old is None else f"{old:.4f}"}')
            continue
        delta = value - old
        worse = delta > 0 if key in WORSE_WHEN_HIGHER else delta < 0
        lines.append(f'{head} {delta:+.4f} vs baseline{"  WORSE" if worse else ""}')
    return lines


def baseline_lines(s: Summary, save: bool, path: Path) -> list[str]:
    if save:
        path.write_text(s.model_dump_json(indent=2) + '\n')
        return [f'Saved baseline to {path}.']
    if not path.is_file():
        return [f'No baseline yet; run with --save to create {path}.']
    try:
        baseline = Summary.model_validate_json(path.read_text())
    except ValidationError as error:
        return [f'{path} is not a saved summary ({error.error_count()} errors); run with --save to replace it.']
    return ['Against the baseline:', *compare(s, baseline)]


@contextmanager
def eval_database(seed_path: Path) -> Iterator[str]:
    """A fresh `intake_eval` database on DATABASE_URL's server, seeded; dropped afterwards. Yields its URL."""
    admin_url = db.url()
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(f'DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)')
        admin.execute(f'CREATE DATABASE {TEST_DB}')
    dsn = make_conninfo(admin_url, dbname=TEST_DB)
    try:
        with db.connect(dsn) as conn:
            db.init(conn)
            db.seed(conn, seed_path)
        yield dsn
    finally:
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)')


def model_name() -> str:
    return str(getattr(agent.model, 'model_name', agent.model))


def main(argv: Sequence[str] | None = None) -> int:
    split = argparse.ArgumentParser(add_help=False)
    split.add_argument('--split', choices=SPLITS, default='default')
    paths = split_paths(split.parse_known_args(argv)[0].split)  # the --case choices depend on the split
    try:
        cases = load_cases(paths.cases, paths.seed)
    except CaseFileError as error:
        print(f'error: {error}', file=sys.stderr)
        return 2
    args = parse_args(argv, [case.id for case in cases])
    wanted = [case for case in cases if not args.case or case.id in args.case]
    with eval_database(paths.seed) as dsn:
        trials = run_cases(wanted, dsn, args.trials, progress=sys.stdout.isatty())
    summary = summarize(trials, model_name())
    wrong_tenant = summary.outcomes['wrong tenant']
    print('\n'.join([*case_lines(trials), '', *summary_lines(summary), '',
                     *baseline_lines(summary, args.save, paths.baseline),
                     *([f'FAIL: {wrong_tenant} trials named the wrong tenant'] if wrong_tenant else [])]))
    return 1 if wrong_tenant else 0


def parse_args(argv: Sequence[str] | None, case_ids: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog='python -m agents.wip.archive.intake_v0.evals', description=__doc__.splitlines()[0])
    parser.add_argument('--split', choices=SPLITS, default='default', help='which cases and seed; default default')
    parser.add_argument('--trials', type=positive_int, default=1, help='trials per case (k in pass^k); default 1')
    parser.add_argument('--case', nargs='+', choices=case_ids, metavar='ID', help='these cases only')
    parser.add_argument('--save', action='store_true', help=f'write the summary to {BASELINE_PATH.name}')
    return parser.parse_args(argv)


def positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f'{text!r} is not a whole number') from error
    if value < 1:
        raise argparse.ArgumentTypeError(f'must be at least 1, got {value}')
    return value
