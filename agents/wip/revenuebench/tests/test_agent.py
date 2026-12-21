import asyncio
import re
from pathlib import Path

import pytest
from pydantic_ai.models.test import TestModel

from agents.wip.revenuebench.agent import Deps, build_agent
from agents.wip.revenuebench.prompts import PROMPTS
from agents.wip.revenuebench.tests.fakes import FakeEnvironment

TASKS_DIR = Path(__file__).parent.parent / 'evals' / '.benchmark' / 'tasks'


def test_both_configs_share_tools_and_model():
    baseline, habits = build_agent('baseline'), build_agent('habits')
    assert list(baseline._function_toolset.tools) == list(habits._function_toolset.tools) == ['bash']
    assert baseline.model == habits.model
    assert baseline._instructions != habits._instructions


def test_effort_is_pinned_to_medium():
    assert build_agent('baseline').model_settings['thinking'] == 'medium'


def test_bash_tool_reaches_environment():
    agent = build_agent('baseline')
    environment = FakeEnvironment()
    with agent.override(model=TestModel(call_tools=['bash'])):
        asyncio.run(agent.run('go', deps=Deps(environment=environment)))
    assert len(environment.calls) == 1


def test_prompts_are_general():
    if not TASKS_DIR.is_dir():
        pytest.skip('benchmark tasks not present')
    names = [p.name.lower() for p in TASKS_DIR.iterdir() if p.is_dir()]
    assert names
    for prompt in PROMPTS.values():
        text = prompt.lower()
        for name in names:
            assert name not in text and name.replace('-', ' ') not in text
        assert not re.search(r'\$\s?\d', prompt)
