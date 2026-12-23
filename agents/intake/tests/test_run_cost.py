"""What a hosted run can cost at most. The model is scripted to use all it is allowed."""

import json
import shutil
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pytest
from genai_prices import Usage, calc_price
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.usage import RequestUsage

from agents.intake import pdf
from agents.intake.agent import prompt, run_event
from agents.intake.hosted import activities as steps
from agents.intake.hosted.activities import RUN_RESERVE_USD
from agents.intake.ready import Deps
from agents.intake.tests.fakes import FakeEhr
from agents.intake.tests.test_agent import PATIENT

EVENTS = Path(__file__).parents[1] / 'events'
CHARS_PER_TOKEN = 2.5  # the faxes have at least 2.6 in OpenAI's o200k_base


def spend(event, growth: int) -> tuple[float, int]:
    """What a run costs that never answers: each turn uses all its output tokens, puts `growth` of them in the history
    and makes a tool call. Also the number of requests it was allowed."""
    usages = []

    def respond(messages, info):
        tools = json.dumps([[t.name, t.description, t.parameters_json_schema] for t in info.function_tools])
        size = (len(info.instructions or '') + len(tools) + sum(len(str(p.content if hasattr(p, 'content') else p.args))
                for m in messages for p in m.parts)) / CHARS_PER_TOKEN
        usages.append(RequestUsage(input_tokens=int(size), cache_write_tokens=int(size), output_tokens=4_000))
        words = 'x' * int(growth * CHARS_PER_TOKEN)
        return ModelResponse(parts=[TextPart(words), ToolCallPart('search_patients', {
            'name': 'Garcia', 'birthdate': '1961-04-07'})], usage=usages[-1])

    with pytest.raises(UsageLimitExceeded):
        run_event(event, Deps(ehr=FakeEhr([PATIENT] * 10, {})), FunctionModel(respond), steps.SETTINGS, steps.LIMITS)
    return sum(float(calc_price(Usage(input_tokens=u.input_tokens, cache_write_tokens=u.cache_write_tokens,
                                      output_tokens=u.output_tokens), 'gpt-6.1-terra', provider_id='openai').total_price)
               for u in usages), len(usages)


@pytest.mark.skipif(not shutil.which('tesseract'), reason='needs tesseract')
def test_the_dearest_run_costs_no_more_than_its_reservation(monkeypatch):
    monkeypatch.setenv('OMP_THREAD_LIMIT', '1')  # as on the server: one Tesseract per core already fills the machine
    faxes = sorted(EVENTS.glob('*.pdf'))
    assert len(faxes) == 42
    with ProcessPoolExecutor() as pool:
        events = list(pool.map(pdf.load_event, faxes))
    assert max(len(prompt(e)) for e in events) / CHARS_PER_TOKEN < 5_000
    runs = [spend(event, growth) for event in events for growth in (0, 1_000, 2_000, 4_000)]
    assert max(requests for _, requests in runs) == steps.MAX_REQUESTS
    assert 0.5 * RUN_RESERVE_USD < max(cost for cost, _ in runs) <= RUN_RESERVE_USD
