import asyncio
import json
import subprocess
from pathlib import Path

import pytest
from harbor.models.agent.context import AgentContext
from pydantic_ai.exceptions import ModelTimeoutError
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from agents.wip.revenuebench import harbor_agent
from agents.wip.revenuebench.harbor_agent import BaselineAgent, HabitsAgent
from agents.wip.revenuebench.tests.fakes import FakeEnvironment

REPO_ROOT = Path(__file__).parents[4]
BENCHMARK = 'agents/wip/revenuebench/evals/.benchmark'
E2E_TASK = 'quote-from-conflicting-sources'


def call_bash_once(messages, info):
    if len(messages) == 1:
        return ModelResponse(parts=[ToolCallPart('bash', {'command': 'ls'})])
    return ModelResponse(parts=[TextPart('done')])


def always_bash(messages, info):
    return ModelResponse(parts=[ToolCallPart('bash', {'command': 'ls'})])


def flaky(fail_times):
    """Calls bash once, but the first `fail_times` model requests after the tool call time out."""
    failures = {'left': fail_times}

    def function(messages, info):
        if len(messages) == 1:
            return ModelResponse(parts=[ToolCallPart('bash', {'command': 'ls'})])
        if failures['left']:
            failures['left'] -= 1
            raise ModelTimeoutError('function', 'Request timed out.')
        return ModelResponse(parts=[TextPart('done')])

    return function


class SlowEnvironment(FakeEnvironment):
    async def exec(self, *args, **kwargs):
        await asyncio.sleep(5)
        return await super().exec(*args, **kwargs)


def run_agent(tmp_path, monkeypatch, function, environment=None):
    pydantic_agent = harbor_agent.build_agent('baseline')
    monkeypatch.setattr(harbor_agent, 'build_agent', lambda config: pydantic_agent)
    context = AgentContext()
    with pydantic_agent.override(model=FunctionModel(function)):
        asyncio.run(BaselineAgent(logs_dir=tmp_path).run('Do the task.', environment or FakeEnvironment(), context))
    run = json.loads((tmp_path / 'run.json').read_text())
    messages = json.loads((tmp_path / 'messages.json').read_text())
    return context, run, messages


def test_run_fills_context_and_saves_messages(tmp_path, monkeypatch):
    context, run, messages = run_agent(tmp_path, monkeypatch, call_bash_once)
    assert context.n_input_tokens > 0
    assert context.n_output_tokens > 0
    assert context.cost_usd is not None
    assert run == {'config': 'baseline', 'requests': 2, 'stopped': None, 'model_errors': 0}
    assert len(messages) == 4


def test_request_limit_still_saves(tmp_path, monkeypatch):
    _, run, messages = run_agent(tmp_path, monkeypatch, always_bash)
    assert run['stopped'] == 'request_limit'
    assert messages


def test_time_budget_still_saves(tmp_path, monkeypatch):
    monkeypatch.setattr(harbor_agent, 'TIME_BUDGET_SEC', 0.1)
    _, run, messages = run_agent(tmp_path, monkeypatch, always_bash, SlowEnvironment())
    assert run['stopped'] == 'time_budget'
    assert messages


def test_model_error_resumes_from_history(tmp_path, monkeypatch):
    context, run, messages = run_agent(tmp_path, monkeypatch, flaky(1))
    assert run['stopped'] is None
    assert run['model_errors'] == 1
    assert messages[-1]['parts'][0]['content'] == 'done'
    assert sum(m['kind'] == 'request' and m['parts'][0]['part_kind'] == 'user-prompt' for m in messages) == 1
    assert context.n_input_tokens


def test_model_errors_past_the_cap_still_save(tmp_path, monkeypatch):
    _, run, messages = run_agent(tmp_path, monkeypatch, flaky(harbor_agent.MODEL_ATTEMPTS))
    assert run['stopped'] == 'model_error'
    assert run['model_errors'] == harbor_agent.MODEL_ATTEMPTS
    assert messages


def test_names():
    assert BaselineAgent.name() == 'revenuebench-baseline'
    assert HabitsAgent.name() == 'revenuebench-habits'
    assert BaselineAgent(logs_dir=Path('.')).version() == '0.1.0'


def _docker_reachable() -> bool:
    try:
        return subprocess.run(['docker', 'info'], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


# Live: one real trial in Docker on the default model, plus one judge call. Run with `uv run pytest -m e2e
# agents/wip/revenuebench` from the repo root, with the benchmark cloned and OPENAI_API_KEY in .env (see README.md).
@pytest.mark.e2e
@pytest.mark.skipif(not _docker_reachable(), reason='docker is not reachable')
def test_one_live_trial_writes_a_reward(tmp_path):
    jobs = tmp_path / 'jobs'
    command = (
        'set -a; . ./.env; set +a; JUDGE_API_KEY=$OPENAI_API_KEY PYTHONPATH=. uv run harbor run '
        f'-c {BENCHMARK}/revbench.yaml -p {BENCHMARK}/tasks/{E2E_TASK} '
        f'-a agents.wip.revenuebench.harbor_agent:BaselineAgent -k 1 -n 1 -y -o {jobs}'
    )
    subprocess.run(['bash', '-c', command], cwd=REPO_ROOT, check=True, timeout=2400)
    assert list(jobs.glob('*/*/verifier/reward.txt'))
