"""The patient records as a run sees them, and what a failed run is charged."""

import httpx
import pytest
from pydantic_ai import Agent, capture_run_messages
from pydantic_ai.exceptions import ModelHTTPError, ModelRequestTimeout, UnexpectedModelBehavior, UsageLimitExceeded
from pydantic_ai.usage import RequestUsage, UsageLimits

from agents.intake.hosted import records
from agents.intake.hosted.activities import known_cost
from agents.intake.hosted.records import Records, RecordsDown
from agents.intake.medplum import MedplumError
from agents.intake.tests.fakes import FakeEhr, price_of_one, priced_model
from agents.intake.tests.test_agent import COVERAGE, PATIENT

LOOK = ('look', {})


@pytest.fixture(autouse=True)
def no_pauses(monkeypatch):
    monkeypatch.setattr(records, 'PAUSES_S', (0, 0))


class Flaky(FakeEhr):
    """Raises these errors, one a call, then works."""

    def __init__(self, *errors: Exception):
        super().__init__([PATIENT], {'p1': [COVERAGE]})
        self.errors = list(errors)

    def search_patients(self, name: str, birthdate: str) -> list[dict]:
        self.error = self.errors.pop(0) if self.errors else None
        return super().search_patients(name, birthdate)


OUTAGES = [httpx.ConnectError('secret address'), httpx.ReadTimeout('slow'), MedplumError('502 Bad gateway'),
           MedplumError('503 ')]


@pytest.mark.parametrize('error', OUTAGES)
def test_an_outage_is_tried_again_then_raised(error):
    ehr = Flaky(error, error)
    assert Records(ehr).search_patients('Garcia', PATIENT['birthdate']) == [PATIENT]
    ehr = Flaky(*[error] * 3)
    with pytest.raises(RecordsDown, match="^The patient records can't be reached") as e:
        Records(ehr).search_patients('Garcia', PATIENT['birthdate'])
    assert not isinstance(e.value, MedplumError) and e.value.__context__ is None
    assert len(ehr.calls) == 3


def test_no_new_try_after_a_slow_one(monkeypatch):
    monkeypatch.setattr(records, 'PATIENCE_S', 0)
    ehr = Flaky(httpx.ReadTimeout('slow'))
    with pytest.raises(RecordsDown):
        Records(ehr).search_patients('Garcia', PATIENT['birthdate'])
    assert len(ehr.calls) == 1


@pytest.mark.parametrize('message', ['400 Invalid date value: 500', '401 Unauthorized', '404 Not found', '429 Slow down'])
def test_a_refusal_is_an_answer(message):
    ehr = Flaky(MedplumError(message))
    with pytest.raises(MedplumError, match=message):
        Records(ehr).search_patients('Garcia', PATIENT['birthdate'])
    assert len(ehr.calls) == 1
    assert Records(ehr).search_patients('Garcia', '1900-01-01') == []


# What a failed run is charged

def cost_of(*answers, calls=(LOOK,), usage: RequestUsage | None = None, limits: UsageLimits | None = None,
            down: bool = False) -> float | None:
    agent = Agent(priced_model(list(calls), *answers, usage=usage))

    @agent.tool_plain
    def look() -> str:
        if down:
            raise RecordsDown(records.DOWN)
        return 'nothing'

    with capture_run_messages() as messages, pytest.raises(Exception) as e:
        agent.run_sync('Hello', usage_limits=limits)
    return known_cost(e.value, messages)


@pytest.mark.parametrize('status', [400, 401, 429, 500, 503])
def test_a_refused_request_costs_nothing_and_the_ones_before_it_do(status):
    assert cost_of(ModelHTTPError(status, 'm'), calls=[]) == 0
    assert cost_of(ModelHTTPError(status, 'm')) == pytest.approx(price_of_one())
    assert cost_of(ModelHTTPError(status, 'm'), calls=[LOOK, [LOOK, LOOK]]) == pytest.approx(2 * price_of_one())


def test_a_limit_or_an_outage_between_requests_is_charged_in_full():
    assert cost_of('x', limits=UsageLimits(request_limit=1)) == pytest.approx(price_of_one())
    assert cost_of('x', limits=UsageLimits(per_request_input_tokens_limit=999)) == pytest.approx(price_of_one())
    assert cost_of(down=True, calls=[LOOK, LOOK]) == pytest.approx(price_of_one())
    assert cost_of(down=True, calls=[[LOOK, LOOK]]) == pytest.approx(price_of_one())


@pytest.mark.parametrize('error', [
    ModelRequestTimeout('m', 9), ModelHTTPError(408, 'm'), ModelHTTPError(502, 'm'), ModelHTTPError(504, 'm'),
    ModelHTTPError(524, 'm'), ModelHTTPError(500, 'm', in_stream=True), UnexpectedModelBehavior('unreadable'),
    RuntimeError('?')])
def test_when_openai_may_have_billed_it_nothing_is_known(error):
    assert cost_of(error) is None


def test_a_cost_without_usage_is_not_known():
    assert cost_of(ModelHTTPError(503, 'm'), usage=RequestUsage(input_tokens=5)) is None
    assert known_cost(UsageLimitExceeded('x'), []) == 0
