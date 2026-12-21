"""The `chat` command offline: scripted `FunctionModel` turns over the tiny world, with typed lines fed to `input`."""
import sqlite3
from collections.abc import Iterator

import pytest
from pydantic_ai.exceptions import UserError
from pydantic_ai.messages import ModelRequest, ToolReturnPart, UserPromptPart
from pydantic_ai.models.function import FunctionModel

from agents.wip.revenue import cli, data
from agents.wip.revenue.agent import MAX_REQUESTS, agent
from agents.wip.revenue.tests.test_agent import ABSTAIN, Script, answer
from agents.wip.revenue.tests.tiny_world import ACME, ACME_DEAL, ALICE


def typed(monkeypatch: pytest.MonkeyPatch, *lines: str) -> None:
    """Feed `lines` to the chat prompt, then end of input."""
    remaining: Iterator[str] = iter(lines)

    def read(prompt: str = '') -> str:
        try:
            return next(remaining)
        except StopIteration:
            raise EOFError from None

    monkeypatch.setattr('builtins.input', read)


def chat(script: Script, *arguments: str) -> int:
    with agent.override(model=FunctionModel(script)):
        return cli.main(['chat', *arguments])


def prompts(messages: list) -> list[str]:
    return [part.content for message in messages if isinstance(message, ModelRequest) for part in message.parts
            if isinstance(part, UserPromptPart)]


def test_the_second_turn_sees_the_first_and_may_cite_a_record_the_first_read(world_file, monkeypatch, capsys):
    # Turn 1 reads Acme and abstains; turn 2 calls no tool and cites the opportunity turn 1's read returned.
    script = Script(('get_account', {'account_id': ACME}), answers=[ABSTAIN, answer(ACME_DEAL)])
    typed(monkeypatch, 'Where is the Acme pilot?', '', 'And its stage?')
    assert chat(script, '--as', 'alice@tiny.example') == 0
    assert len(script.seen) == 3  # two requests for turn 1, one for turn 2: the citation passed first time
    assert prompts(script.seen[2]) == ['Where is the Acme pilot?', 'And its stage?']
    assert any(isinstance(part, ToolReturnPart) and part.tool_name == 'get_account'
               for message in script.seen[2] for part in message.parts)
    assert all('Alice Arden' in instructions for instructions in script.instructions)
    out = capsys.readouterr().out
    assert 'The records do not say.' in out and f'- The pilot is in evaluation. [{ACME_DEAL}]' in out
    assert out.count('requests ') == 2


@pytest.mark.parametrize('word', ['exit', 'QUIT', ' /exit '])
def test_an_exit_word_ends_the_chat_before_any_later_line(world_file, monkeypatch, word):
    script = Script()
    typed(monkeypatch, word, 'Where is the Acme pilot?')
    assert chat(script, '--as', ALICE) == 0
    assert script.seen == []


def test_end_of_input_ends_the_chat(world_file, monkeypatch):
    script = Script()
    typed(monkeypatch)
    assert chat(script, '--as', ALICE) == 0
    assert script.seen == []


def test_a_turn_over_the_request_limit_is_reported_and_dropped_and_the_chat_goes_on(world_file, monkeypatch, capsys):
    script = Script(*[('list_accounts', {})] * MAX_REQUESTS)
    typed(monkeypatch, 'Loop.', 'Again?')
    assert chat(script, '--as', ALICE) == 0
    captured = capsys.readouterr()
    assert f'request_limit of {MAX_REQUESTS}' in captured.err
    assert len(script.seen) == MAX_REQUESTS + 1 and prompts(script.seen[-1]) == ['Again?']
    assert 'The records do not say.' in captured.out


def test_chat_opens_the_world_read_only(world_file, monkeypatch):
    opened: list[sqlite3.Connection] = []
    connect = data.connect

    def recording(*args, **kwargs):
        opened.append(connect(*args, **kwargs))
        return opened[-1]

    def read(prompt: str = '') -> str:
        with pytest.raises(sqlite3.OperationalError, match='readonly'):
            opened[-1].execute('DELETE FROM users')
        raise EOFError

    monkeypatch.setattr(data, 'connect', recording)
    monkeypatch.setattr('builtins.input', read)
    assert chat(Script(), '--as', ALICE) == 0 and len(opened) == 1


def test_chat_with_an_unknown_user_returns_2(world_file, capsys):
    assert cli.main(['chat', '--as', 'nobody@tiny.example']) == 2
    assert 'nobody@tiny.example' in capsys.readouterr().err


def test_chat_without_the_world_database_says_how_to_build_it(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(data, 'WORLD_DB', tmp_path / 'missing.sqlite')
    assert cli.main(['chat', '--as', ALICE]) == 2
    assert data.LOAD_COMMAND in capsys.readouterr().err


def test_chat_reads_the_env_file_before_it_starts_tracing(world_file, monkeypatch):
    order: list[str] = []
    monkeypatch.setattr(cli, 'load_dotenv', lambda: order.append('env'))
    monkeypatch.setattr(cli, 'trace_to_logfire', lambda: order.append('trace'))
    typed(monkeypatch)
    assert chat(Script(), '--as', ALICE) == 0
    assert order == ['env', 'trace']


# Failures that are not the model's: reported on stderr, never a traceback.

def no_login(messages, info):
    raise UserError('No Codex CLI credentials found')


def test_ask_reports_a_model_that_cannot_start_and_returns_1(world_file, capsys):
    with agent.override(model=FunctionModel(no_login)):
        assert cli.main(['ask', 'Where is the Acme pilot?', '--as', ALICE]) == 1
    assert 'UserError: No Codex CLI credentials found' in capsys.readouterr().err


def test_ask_reports_a_run_over_the_request_limit_and_returns_1(world_file, capsys):
    with agent.override(model=FunctionModel(Script(*[('list_accounts', {})] * MAX_REQUESTS))):
        assert cli.main(['ask', 'Loop.', '--as', ALICE]) == 1
    assert f'request_limit of {MAX_REQUESTS}' in capsys.readouterr().err


def test_chat_ends_with_1_when_the_model_cannot_start(world_file, monkeypatch, capsys):
    typed(monkeypatch, 'Where is the Acme pilot?', 'Again?')
    with agent.override(model=FunctionModel(no_login)):
        assert cli.main(['chat', '--as', ALICE]) == 1
    assert capsys.readouterr().err.count('No Codex CLI credentials found') == 1  # it did not go on to 'Again?'


def test_a_database_error_in_a_chat_turn_is_reported_and_the_chat_goes_on(world_file, monkeypatch, capsys):
    conn = data.connect(world_file, read_only=False)
    conn.execute("UPDATE activities SET fields = '{bad'")
    conn.commit()
    conn.close()
    script = Script(('list_items', {'account_id': ACME, 'kinds': ['activity']}))
    typed(monkeypatch, 'What was logged?', 'Again?')
    assert chat(script, '--as', ALICE) == 0
    captured = capsys.readouterr()
    assert 'OperationalError' in captured.err and 'The records do not say.' in captured.out


def test_ctrl_c_during_a_turn_drops_the_turn_and_the_chat_goes_on(world_file, monkeypatch, capsys):
    interrupted = []

    def model(messages, info):
        if not interrupted:
            interrupted.append(True)
            raise KeyboardInterrupt
        return Script()(messages, info)

    typed(monkeypatch, 'Slow one.', 'Again?')
    with agent.override(model=FunctionModel(model)):
        assert cli.main(['chat', '--as', ALICE]) == 0
    captured = capsys.readouterr()
    assert 'interrupted' in captured.err and 'The records do not say.' in captured.out


@pytest.mark.parametrize('command', [['ask', 'Where?'], ['chat']])
def test_a_file_that_is_not_a_world_database_returns_2(tmp_path, monkeypatch, capsys, command):
    path = tmp_path / 'world.sqlite'
    path.write_text('not a database')
    monkeypatch.setattr(data, 'WORLD_DB', path)
    monkeypatch.setattr(cli, 'load_dotenv', lambda: None)
    monkeypatch.setattr(cli, 'trace_to_logfire', lambda: None)
    assert cli.main([*command, '--as', ALICE]) == 2
    assert 'cannot read the world database' in capsys.readouterr().err
