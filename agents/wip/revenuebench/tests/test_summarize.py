import json
import shutil
from pathlib import Path

from agents.wip.revenuebench.evals.summarize import main, summarize

JOB = Path(__file__).parent / 'fixtures' / 'job'


def _rows():
    return {row.task: row for row in summarize(JOB)}


def test_skips_job_level_result():
    assert sorted(_rows()) == ['task-a', 'task-b']


def test_reads_scored_trial():
    row = _rows()['task-a']
    assert row.config == 'habits'
    assert row.reward == 0.82
    assert row.all_pass is False
    assert row.failed_ids == ['C3', 'C11']  # natural order, not 'C11' before 'C3'
    assert row.events_delivered == 2
    assert row.events_total == 3
    assert row.agent_seconds == 150.0
    assert (row.input_tokens, row.output_tokens, row.cost_usd) == (1000, 300, 0.05)
    assert row.error is None


def test_errored_trial_is_kept_as_zero():
    row = _rows()['task-b']
    assert row.config == 'baseline'
    assert row.reward == 0.0
    assert row.error == 'AgentTimeoutError'
    assert row.stopped == 'time_budget'
    assert row.agent_seconds is None
    assert row.events_total is None


def test_missing_judge_cost_is_unknown(capsys):
    assert main([str(JOB)]) == 0
    out = capsys.readouterr().out
    header, _, *body = [line for line in out.splitlines() if line.startswith('|')]
    cost_col = [c.strip() for c in header.split('|')].index('judge cost')
    assert [[c.strip() for c in line.split('|')][cost_col] for line in body[:2]] == ['unknown', 'unknown']


def test_config_summary_lines(capsys):
    main([str(JOB)])
    out = capsys.readouterr().out
    assert '**habits**' in out and '**baseline**' in out
    assert 'all late messages delivered: n/a' in out  # trial A misses E3, trial B has no events


def _one_trial_job(tmp_path: Path, report: dict | None = None) -> Path:
    trial = tmp_path / 'job' / 'task-c__CCC'
    shutil.copytree(JOB / 'task-a__AAA', trial)
    report_path = trial / 'verifier' / 'grading_report.json'
    if report is None:
        report_path.unlink()
    else:
        report_path.write_text(json.dumps(report))
    return trial.parent


def test_all_events_delivered_gives_a_numeric_mean(tmp_path, capsys):
    events = '- E1 delivered to /app/evidence/x.md after `cmd`\n- E2 delivered to /app/evidence/y.md after `cmd`'
    job = _one_trial_job(tmp_path, {'reward': 0.5, 'judges': [], 'mid_task_events': events})
    [row] = summarize(job)
    assert (row.events_delivered, row.events_total) == (2, 2)
    main([str(job)])
    assert 'all late messages delivered: 0.500' in capsys.readouterr().out


def test_unrecognised_event_text_is_unknown(tmp_path):
    [row] = summarize(_one_trial_job(tmp_path, {'reward': 0.5, 'mid_task_events': 'no events'}))
    assert row.events_total is None


def test_corrupt_report_is_a_row_with_an_error(tmp_path):
    job = _one_trial_job(tmp_path, {})
    (job / 'task-c__CCC' / 'verifier' / 'grading_report.json').write_text('{not json')
    [row] = summarize(job)
    assert (row.reward, row.error) == (0.0, 'unreadable verifier/grading_report.json')


def test_corrupt_result_is_a_row_with_an_error(tmp_path):
    job = _one_trial_job(tmp_path, {'reward': 0.5})
    (job / 'task-c__CCC' / 'result.json').write_text('')
    [row] = summarize(job)
    assert (row.task, row.reward, row.error) == ('task-c__CCC', 0.0, 'unreadable result.json')


def test_missing_report_falls_back_to_reward_txt(tmp_path):
    [row] = summarize(_one_trial_job(tmp_path))
    assert (row.reward, row.error, row.failed_ids, row.events_total) == (0.82, None, [], None)
