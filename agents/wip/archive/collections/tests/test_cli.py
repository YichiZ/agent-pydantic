"""`python -m agents.wip.archive.collections.cli`: its commands, dispatch and errors, with no model calls."""
import pytest

from agents.wip.archive.collections import cli
from agents.wip.archive.collections.evals import run, run_event


@pytest.fixture(autouse=True)
def no_dotenv(monkeypatch):
    for module in (run, run_event):
        monkeypatch.setattr(module, 'load_dotenv', lambda: None)  # tests never read a real .env


@pytest.mark.parametrize('argv', [[], ['-h']])
def test_no_command_or_help_lists_its_commands(argv, capsys):
    assert cli.main(argv) == 0
    out = capsys.readouterr().out
    assert '  run ' in out and '  eval ' in out


def test_an_unknown_command_exits_two(capsys):
    assert cli.main(['bogus']) == 2
    assert "unknown command 'bogus'; choose from run, eval" in capsys.readouterr().err


def test_run_list_reaches_run_event(capsys):
    assert cli.main(['run', '--list']) == 0
    assert capsys.readouterr().out.startswith('event_01  ')


def test_eval_help_reaches_the_eval_parser(capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.main(['eval', '-h'])
    assert exit_info.value.code == 0
    out = capsys.readouterr().out
    assert out.startswith('usage: python -m agents.wip.archive.collections.cli eval') and '--trials' in out
