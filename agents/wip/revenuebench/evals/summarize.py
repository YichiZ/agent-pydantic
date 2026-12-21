"""Summarize Harbor job dirs: `python -m agents.wip.revenuebench.evals.summarize <job_dir> [more job dirs]`.

Every trial folder (a subfolder with its own result.json) becomes one row; errored trials count as reward 0.0.
"""

import argparse
import json
import re
import statistics
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

CONFIG_PREFIX = 'revenuebench-'
COLUMNS = ['task', 'config', 'reward', 'ungated', 'all pass', 'critical failed', 'failed ids', 'agent s',
           'in tok', 'out tok', 'agent $', 'judge cost', 'late msgs', 'stopped', 'error']


@dataclass(frozen=True)
class TrialRow:
    task: str
    config: str
    reward: float
    ungated: float | None
    all_pass: bool
    critical_failed: list[str]
    failed_ids: list[str]
    agent_seconds: float | None
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    events_delivered: int | None
    events_total: int | None
    stopped: str | None
    error: str | None


@dataclass(frozen=True)
class Grading:
    reward: float
    ungated: float | None
    critical_failed: list[str]
    failed_ids: list[str]
    events_delivered: int | None
    events_total: int | None
    error: str | None


class Unreadable(Exception):
    """A trial file that exists but cannot be read or parsed; the message is its path inside the trial."""


def _read_json(trial_dir: Path, name: str) -> dict | None:
    path = trial_dir / name
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise Unreadable(name) from exc


def _read_reward_txt(trial_dir: Path) -> float | None:
    path = trial_dir / 'verifier' / 'reward.txt'
    if not path.is_file():
        return None
    try:
        return float(path.read_text().strip())
    except (OSError, ValueError) as exc:
        raise Unreadable('verifier/reward.txt') from exc


def _natural_key(text: str) -> list:
    return [int(part) if part.isdigit() else part for part in re.split(r'(\d+)', text)]


def parse_grading_report(report: dict) -> Grading:
    """The one place that knows the grader's report shape (to be confirmed on a real trial)."""
    critical = sorted(set(report.get('critical_failed') or []))
    failed = {c['id'] for judge in report.get('judges') or [] for c in judge.get('criteria') or []
              if c.get('verdict') == 'FAIL'}
    delivered, total = _count_events(report.get('mid_task_events'))
    return Grading(reward=float(report.get('reward') or 0.0), ungated=report.get('ungated_reward'),
                   critical_failed=critical, failed_ids=sorted(failed | set(critical), key=_natural_key),
                   events_delivered=delivered, events_total=total, error=report.get('error'))


def _count_events(events) -> tuple[int | None, int | None]:
    """Accepts the grader's text (one '- E<n> ...' line per event), {'events': [{'delivered': bool}, ...]} or the
    bare list; any other shape is unknown."""
    if isinstance(events, str):
        lines = [line for line in events.splitlines() if re.match(r'- E\d+ ', line)]
        if not lines:
            return None, None
        return sum(1 for line in lines if re.match(r'- E\d+ delivered\b', line)), len(lines)
    if isinstance(events, dict):
        events = events.get('events')
    if not isinstance(events, list) or not all(isinstance(e, dict) and 'delivered' in e for e in events):
        return None, None
    return sum(1 for e in events if e['delivered']), len(events)


def _seconds(execution: dict | None) -> float | None:
    if not execution or not execution.get('started_at') or not execution.get('finished_at'):
        return None
    start, end = (datetime.fromisoformat(execution[k]) for k in ('started_at', 'finished_at'))
    return (end - start).total_seconds()


def _reward_only(reward: float | None) -> Grading | None:
    if reward is None:
        return None
    return Grading(reward=reward, ungated=None, critical_failed=[], failed_ids=[], events_delivered=None,
                   events_total=None, error=None)


def read_trial(trial_dir: Path) -> TrialRow:
    try:
        result = _read_json(trial_dir, 'result.json') or {}
        report = _read_json(trial_dir, 'verifier/grading_report.json')
        run = _read_json(trial_dir, 'agent/run.json') or {}
        grading = parse_grading_report(report) if report else _reward_only(_read_reward_txt(trial_dir))
    except Unreadable as exc:
        return _unreadable_row(trial_dir, str(exc))
    usage = result.get('agent_result') or {}
    exception = result.get('exception_info')
    if exception:
        error = exception.get('exception_type') or 'exception'
    elif grading is None:
        error = 'no verifier output'
    else:
        error = grading.error
    reward = 0.0 if exception or grading is None else grading.reward
    agent_name = (result.get('agent_info') or {}).get('name') or ''
    return TrialRow(
        task=result.get('task_name') or trial_dir.name,
        config=agent_name.removeprefix(CONFIG_PREFIX) or run.get('config') or 'unknown',
        reward=reward,
        ungated=grading.ungated if grading else None,
        all_pass=reward == 1.0,
        critical_failed=grading.critical_failed if grading else [],
        failed_ids=grading.failed_ids if grading else [],
        agent_seconds=_seconds(result.get('agent_execution')),
        input_tokens=usage.get('n_input_tokens'),
        output_tokens=usage.get('n_output_tokens'),
        cost_usd=usage.get('cost_usd'),
        events_delivered=grading.events_delivered if grading else None,
        events_total=grading.events_total if grading else None,
        stopped=run.get('stopped'),
        error=error,
    )


def _unreadable_row(trial_dir: Path, name: str) -> TrialRow:
    return TrialRow(task=trial_dir.name, config='unknown', reward=0.0, ungated=None, all_pass=False,
                    critical_failed=[], failed_ids=[], agent_seconds=None, input_tokens=None, output_tokens=None,
                    cost_usd=None, events_delivered=None, events_total=None, stopped=None,
                    error=f'unreadable {name}')


def summarize(job_dir: Path) -> list[TrialRow]:
    return [read_trial(d) for d in sorted(job_dir.iterdir()) if (d / 'result.json').is_file()]


def _fmt(value) -> str:
    if value is None:
        return '-'
    if isinstance(value, float):
        return f'{value:.2f}'
    if isinstance(value, list):
        return ', '.join(value) or '-'
    return str(value)


def _cells(row: TrialRow) -> list[str]:
    late = '-' if row.events_total is None else f'{row.events_delivered}/{row.events_total}'
    return [_fmt(v) for v in (row.task, row.config, row.reward, row.ungated, row.all_pass, row.critical_failed,
                              row.failed_ids, row.agent_seconds, row.input_tokens, row.output_tokens,
                              row.cost_usd)] + ['unknown', late, _fmt(row.stopped), _fmt(row.error)]


def _mean(values: list[float]) -> str:
    return f'{statistics.mean(values):.3f}' if values else 'n/a'


def _config_line(config: str, rows: list[TrialRow]) -> str:
    delivered = [r.reward for r in rows if r.events_total is not None and r.events_delivered == r.events_total]
    seconds = [r.agent_seconds for r in rows if r.agent_seconds is not None]
    costs = [r.cost_usd for r in rows if r.cost_usd is not None]
    cost = f'${sum(costs):.2f}' if costs else 'unknown'
    if costs and len(costs) < len(rows):
        cost += f' ({len(rows) - len(costs)} unpriced)'
    return (f'- **{config}** ({len(rows)} trials): mean reward {_mean([r.reward for r in rows])}; '
            f'all late messages delivered: {_mean(delivered)}; mean agent s {_mean(seconds)}; '
            f'agent cost {cost}; judge cost unknown')


def render(rows: list[TrialRow]) -> str:
    lines = ['| ' + ' | '.join(COLUMNS) + ' |', '|' + '---|' * len(COLUMNS)]
    lines += ['| ' + ' | '.join(_cells(r)) + ' |' for r in rows]
    lines.append('')
    for config in sorted({r.config for r in rows}):
        lines.append(_config_line(config, [r for r in rows if r.config == config]))
    return '\n'.join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('job_dirs', nargs='+', type=Path)
    args = parser.parse_args(argv)
    missing = [d for d in args.job_dirs if not d.is_dir()]
    if missing:
        parser.error(f'not a directory: {", ".join(map(str, missing))}')
    print(render([row for d in args.job_dirs for row in summarize(d)]))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
