import asyncio
import json
from pathlib import Path

from harbor.models.agent.context import AgentContext
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from agents.revenuebench import harbor_agent
from agents.revenuebench.harbor_agent import BaselineAgent, HabitsAgent
from agents.revenuebench.tests.fakes import FakeEnvironment


def call_bash_once(messages, info):
    if len(messages) == 1:
        return ModelResponse(parts=[ToolCallPart('bash', {'command': 'ls'})])
    return ModelResponse(parts=[TextPart('done')])


def always_bash(messages, info):
    return ModelResponse(parts=[ToolCallPart('bash', {'command': 'ls'})])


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
    assert run == {'config': 'baseline', 'requests': 2, 'stopped': None}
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


def test_names():
    assert BaselineAgent.name() == 'revenuebench-baseline'
    assert HabitsAgent.name() == 'revenuebench-habits'
    assert BaselineAgent(logs_dir=Path('.')).version() == '0.1.0'
