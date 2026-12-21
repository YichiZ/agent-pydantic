"""The agent offline: scripted `FunctionModel` runs over the tiny world, the citation check, the request limit and the
`ask` command. No model, no network, no real .env."""
import asyncio
import inspect
import warnings
from collections.abc import Sequence
from typing import Any

import pytest
from pydantic_ai import Agent
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agents.wip.revenue import cli, data, queries
from agents.wip.revenue.agent import MAX_REQUESTS, OUTPUT_TOOL, AskResult, agent, run_ask, tool_ids
from agents.wip.revenue.agent_tools import TOOLS
from agents.wip.revenue.outputs import Answer
from agents.wip.revenue.queries import Ctx
from agents.wip.revenue.tests.tiny_world import ACME, ACME_DEAL, ALICE, DANA, LONG_CALL, MANAGER

QUERY_NAMES = ('list_accounts', 'get_account', 'get_field_history', 'list_items', 'read_item', 'search')
ABSTAIN = {'text': 'The records do not say.', 'claims': [], 'abstained': True}

type Call = tuple[str, dict[str, Any]]


def answer(*source_ids: str) -> dict[str, Any]:
    return {'text': 'Acme is in evaluation.', 'claims': [{'text': 'The pilot is in evaluation.',
                                                         'source_ids': list(source_ids)}]}


class Script:
    """A model that makes each step's tool calls in turn, then gives the answers in turn, repeating the last.

    Records, per request, its instructions and the messages it was sent.
    """

    def __init__(self, *steps: Call | list[Call], answers: Sequence[dict[str, Any]] = (ABSTAIN,)) -> None:
        self.steps = [step if isinstance(step, list) else [step] for step in steps]
        self.answers = list(answers)
        self.instructions: list[str] = []
        self.seen: list[list[ModelMessage]] = []

    def __call__(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        step = len(self.seen)
        self.instructions.append(info.instructions or '')
        self.seen.append(list(messages))
        if step < len(self.steps):
            return ModelResponse(parts=[ToolCallPart(name, args) for name, args in self.steps[step]])
        reply = self.answers[min(step - len(self.steps), len(self.answers) - 1)]
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, reply)])


def ask(script: Script, ctx: Ctx, question: str = 'Where is the Acme pilot?') -> AskResult:
    with agent.override(model=FunctionModel(script)):
        return asyncio.run(run_ask(question, ctx))


def returns(messages: Sequence[ModelMessage], tool_name: str) -> list[ToolReturnPart]:
    return [part for message in messages for part in message.parts
            if isinstance(part, ToolReturnPart) and part.tool_name == tool_name]


# A run.

def test_a_run_that_calls_two_tools_then_answers_returns_that_answer(world):
    reply = answer(ACME, 'msg_acme_2')
    result = ask(Script(('list_accounts', {}), ('read_item', {'item_id': 'msg_acme_2'}), answers=[reply]),
                 Ctx(world, ALICE))
    assert result.answer == Answer.model_validate(reply)
    assert (result.requests, result.cost_usd) == (3, 0.0) and result.seconds > 0
    assert [part.outcome for name in ('list_accounts', 'read_item') for part in returns(result.messages, name)] == \
        ['success', 'success']


def test_an_abstained_answer_with_no_claims_passes(world):
    result = ask(Script(), Ctx(world, ALICE))
    assert result.answer.abstained and result.answer.claims == [] and result.requests == 1


def test_an_answer_citing_an_id_no_tool_returned_is_retried_naming_it_then_succeeds(world):
    script = Script(('get_account', {'account_id': ACME}),
                    answers=[answer(ACME, 'msg_acme_9', 'call_made_up'), answer(ACME, ACME_DEAL, DANA)])
    result = ask(script, Ctx(world, ALICE))
    assert result.answer == Answer.model_validate(answer(ACME, ACME_DEAL, DANA))
    (retry, _) = returns(result.messages, OUTPUT_TOOL)
    assert retry.outcome == 'retried'
    assert 'call_made_up, msg_acme_9' in retry.content and ACME not in retry.content
    assert retry in script.seen[2][-1].parts  # the model was told before its next answer


@pytest.mark.parametrize(('claims', 'message'), [
    ([], 'or set abstained'),  # not abstained, so it needs claims
    ([{'text': 'Acme is fine.', 'source_ids': []}], "these have none: ['Acme is fine.']"),
])
def test_an_answer_without_a_citation_is_retried(world, claims, message):
    result = ask(Script(answers=[{'text': 'Acme is fine.', 'claims': claims}, ABSTAIN]), Ctx(world, ALICE))
    (retry, _) = returns(result.messages, OUTPUT_TOOL)
    assert retry.outcome == 'retried' and message in retry.content
    assert result.answer.abstained and result.requests == 2


def test_a_run_that_never_answers_stops_at_the_request_limit(world):
    script = Script(*[('list_accounts', {})] * (MAX_REQUESTS + 1))
    with pytest.raises(UsageLimitExceeded, match=f'request_limit of {MAX_REQUESTS}'):
        ask(script, Ctx(world, ALICE))
    assert len(script.seen) == MAX_REQUESTS


# Tools.

def test_the_tools_are_the_six_queries_and_none_takes_a_user_or_now():
    assert tuple(tool.name for tool in TOOLS) == QUERY_NAMES
    for tool in TOOLS:
        parameters = set(tool.tool_def.parameters_json_schema['properties'])
        assert parameters == set(inspect.signature(getattr(queries, tool.name)).parameters) - {'ctx'}, tool.name
        assert not parameters & {'user', 'user_id', 'now', 'ctx', 'db'}
        assert tool.tool_def.description


SAMPLE_CALLS: list[Call] = [
    ('list_accounts', {'scope': 'company', 'type': 'Customer'}),
    ('get_account', {'account_id': ACME}),
    ('get_field_history', {'record_id': ACME_DEAL, 'limit': 3}),
    ('list_items', {'account_id': ACME, 'kinds': ['email'], 'since': '2026-09-11'}),
    ('read_item', {'item_id': LONG_CALL, 'from_turn': 250, 'to_turn': 252}),
    ('search', {'need': 'security review', 'account_id': ACME, 'limit': 2}),
]


def test_every_tool_has_a_sample_call():
    assert {name for name, _ in SAMPLE_CALLS} == set(QUERY_NAMES)


@pytest.mark.parametrize(('name', 'arguments'), SAMPLE_CALLS)
def test_a_tool_returns_exactly_what_its_query_returns(world, name, arguments):
    result = ask(Script((name, arguments)), Ctx(world, ALICE))
    (part,) = returns(result.messages, name)
    assert (part.outcome, part.content) == ('success', getattr(queries, name)(Ctx(world, ALICE), **arguments))


@pytest.mark.parametrize(('call', 'message'), [
    (('read_item', {'item_id': 'zzz_1'}), "no item 'zzz_1'"),  # NotFound
    (('list_items', {'account_id': ACME, 'limit': 500}), 'limit must be from 1 to 200'),  # ValueError
])
def test_a_refused_query_comes_back_to_the_model_as_a_retry_with_its_message(world, call, message):
    result = ask(Script(call), Ctx(world, ALICE))
    (part,) = returns(result.messages, call[0])
    assert part.outcome == 'retried' and message in part.content


# Instructions.

def test_instructions_name_the_asker_the_date_and_what_their_scopes_mean(world):
    alice, manager = Script(), Script()
    ask(alice, Ctx(world, ALICE))
    ask(manager, Ctx(world, MANAGER, now='2026-09-20T09:00:00-07:00'))
    for expected in ('Alice Arden', 'Senior Account Executive', 'role Account Executive', 'East team',
                     'Sunday 27 September 2026', 'accounts you own', 'cite', 'abstain', 'disagree'):
        assert expected in alice.instructions[0], expected
    assert 'Mia Moss' in manager.instructions[0] and 'Sunday 20 September 2026' in manager.instructions[0]
    assert 'report to you' in manager.instructions[0] and 'Alice Arden' not in manager.instructions[0]


# tool_ids.

def test_tool_ids_reads_every_id_key_id_value_and_id_list_in_successful_tool_results_only():
    content = {'id': 'msg_1', 'emails': [{'id': 'msg_2', 'sender_id': 'usr_a', 'to_ids': ['con_b'], 'text': 'acc_x'}],
               'fields': {'source_item_id': 'act_1'}, 'turns': 5}
    refused = [{'type': 'int_parsing', 'loc': ['limit'], 'input': {'account_id': 'acc_made_up'}}]
    messages = [ModelResponse(parts=[ToolCallPart('read_item', {'item_id': 'msg_called'}, tool_call_id='1')]),
                ModelRequest(parts=[ToolReturnPart('read_item', content, tool_call_id='1'),
                                    ToolReturnPart('list_items', refused, tool_call_id='2', outcome='retried')])]
    assert tool_ids(messages) == {'msg_1', 'msg_2', 'usr_a', 'con_b', 'act_1'}


# The ask command.

def test_ask_with_an_unknown_user_returns_2(world_file, capsys):
    assert cli.main(['ask', 'Where is the Acme pilot?', '--as', 'nobody@tiny.example']) == 2
    assert 'nobody@tiny.example' in capsys.readouterr().err


def test_ask_without_the_world_database_says_how_to_build_it(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(data, 'WORLD_DB', tmp_path / 'missing.sqlite')
    assert cli.main(['ask', 'Where is the Acme pilot?', '--as', ALICE]) == 2
    assert data.LOAD_COMMAND in capsys.readouterr().err


def test_ask_prints_the_answer_its_claims_usage_and_with_trace_each_tool_call(world_file, capsys):
    script = Script(('get_account', {'account_id': ACME}), ('read_item', {'item_id': 'zzz_1'}),
                    answers=[answer(ACME_DEAL)])
    with agent.override(model=FunctionModel(script)):
        assert cli.main(['ask', 'Where is the Acme pilot?', '--as', 'ALICE@tiny.example', '--trace']) == 0
    out = capsys.readouterr().out
    assert out.startswith('Acme is in evaluation.\n')
    assert f'- The pilot is in evaluation. [{ACME_DEAL}]' in out
    assert 'requests 3, ' in out and 'cost $0.0000 at API prices' in out
    assert f'get_account {{"account_id":"{ACME}"}} -> ' in out
    assert 'read_item {"item_id":"zzz_1"} -> ' in out and ' chars (retried)' in out
    assert 'Alice Arden' in script.instructions[0]  # found by email, any case


def test_tracing_without_a_token_is_silent(world, monkeypatch, tmp_path, capsys):
    # A fresh clone or CI: no LOGFIRE_TOKEN and no .logfire/ credentials. Nothing may raise, warn or print.
    monkeypatch.delenv('LOGFIRE_TOKEN', raising=False)
    monkeypatch.chdir(tmp_path)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            cli.trace_to_logfire()
            ask(Script(), Ctx(world, ALICE))
    finally:
        Agent.instrument_all(False)  # instrumentation is global; leave the other tests as they were
    assert capsys.readouterr() == ('', '')
