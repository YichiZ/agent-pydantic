"""`python -m agents`: listing, dispatch and errors, with no model calls."""
import sys

import pytest

from agents.__main__ import main


@pytest.mark.parametrize('argv', [[], ['-h'], ['--help']])
def test_no_agent_or_help_lists_the_agents_without_importing_their_cli(argv, monkeypatch, capsys):
    monkeypatch.delitem(sys.modules, 'agents.wip.revenue.cli', raising=False)
    assert main(argv) == 0
    lines = capsys.readouterr().out.splitlines()
    assert '  wip.revenue' in lines
    assert '  wip.browser' in lines  # no cli.py: found by its agent.py
    assert 'agents.wip.revenue.cli' not in sys.modules


def test_archived_agents_are_not_listed(capsys):
    assert main([]) == 0
    out = capsys.readouterr().out
    assert 'archive' not in out and 'collections' not in out


def test_an_unknown_agent_exits_two_and_names_the_available_ones(capsys):
    assert main(['nope']) == 2
    assert ("unknown agent 'nope'; available: intake, personal_assistant, tutor, wip.browser, "
            "wip.chat_topic_clustering, wip.revenue, wip.revenuebench"
            in capsys.readouterr().err)


def test_an_agent_gets_the_rest_of_the_arguments(capsys):
    assert main(['wip.revenue', '-h']) == 0
    assert capsys.readouterr().out.startswith('usage: python -m agents wip.revenue')
