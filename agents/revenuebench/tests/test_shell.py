import asyncio

import pytest

from harbor.environments.base import ExecResult

from agents.revenuebench.shell import run_command
from agents.revenuebench.tests.fakes import FakeEnvironment


def run(environment, command='ls'):
    return asyncio.run(run_command(environment, command))


def test_formats_exit_code_stdout_stderr():
    result = run(FakeEnvironment(ExecResult(stdout='hello out', stderr='late message', return_code=1)))
    assert 'exit code: 1' in result
    assert 'hello out' in result
    assert 'stderr:\nlate message' in result


def test_runs_in_app_with_timeout():
    environment = FakeEnvironment()
    run(environment, 'cat x')
    [call] = environment.calls
    assert call['command'] == 'cat x'
    assert call['cwd'] == '/app'
    assert call['timeout_sec'] == 120


def test_truncates_long_output():
    result = run(FakeEnvironment(ExecResult(stdout='a' * 50_000, stderr='', return_code=0)))
    assert len(result) <= 20_000 + 200
    assert '[output cut: 30000 more characters]' in result


def test_none_streams_are_empty():
    result = run(FakeEnvironment(ExecResult(stdout=None, stderr=None, return_code=0)))
    assert 'None' not in result


def test_timeout_returns_message():
    result = run(FakeEnvironment(error=asyncio.TimeoutError()))
    assert result.startswith('command timed out after 120s')


def test_harbor_timeout_runtimeerror_returns_message():
    # Harbor's Docker environment turns its own timeout into this RuntimeError.
    result = run(FakeEnvironment(error=RuntimeError('Command timed out after 120 seconds')))
    assert result.startswith('command timed out after 120s')


def test_other_runtimeerror_propagates():
    with pytest.raises(RuntimeError, match='container gone'):
        run(FakeEnvironment(error=RuntimeError('container gone')))
