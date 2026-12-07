from pathlib import Path

from agents.revenuebench.evals.summarize import main, summarize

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
    assert row.failed_ids == ['C3']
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
