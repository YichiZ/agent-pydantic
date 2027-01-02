"""Test doubles: a fake EHR, a scripted model and a fake Supabase, so tests never touch the real ones."""

from uuid import UUID

import httpx
from genai_prices import Usage, calc_price
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.usage import RequestUsage

ANA, BEN, GONE, STRANGER, MIA = (UUID(int=n) for n in range(1, 6))
IDS = {'e30.ana.sig': ANA, 'e30.ben.sig': BEN, 'e30.gone.sig': GONE, 'e30.stranger.sig': STRANGER, 'e30.mia.sig': MIA}


class FakeEhr:
    """Stands in for Medplum: canned patients and coverage, recording every call."""

    def __init__(self, patients: list[dict], coverage: dict[str, list[dict]], error: Exception | None = None):
        self.patients = patients
        self.coverage = coverage
        self.error = error
        self.calls: list[tuple] = []

    def search_patients(self, name: str, birthdate: str) -> list[dict]:
        self.calls.append(('search_patients', name, birthdate))
        if self.error:
            raise self.error
        return [p for p in self.patients if p['birthdate'] == birthdate]

    def get_coverage(self, patient_id: str) -> list[dict]:
        self.calls.append(('get_coverage', patient_id))
        if self.error:
            raise self.error
        return self.coverage.get(patient_id, [])


def scripted_model(calls: list[tuple[str, dict] | list[tuple[str, dict]]], *answers: str) -> FunctionModel:
    """Makes the listed tool calls in order, one per turn (or a list of them in one turn), then gives the answers in
    order, repeating the last."""

    def respond(messages, _info):
        turn = sum(isinstance(m, ModelResponse) for m in messages)
        if turn < len(calls):
            together = calls[turn] if isinstance(calls[turn], list) else [calls[turn]]
            return ModelResponse(parts=[ToolCallPart(name, args) for name, args in together])
        return ModelResponse(parts=[TextPart(answers[min(turn - len(calls), len(answers) - 1)])])

    return FunctionModel(respond)


def priced_model(calls: list, *answers: str | Exception, usage: RequestUsage | None = None) -> FunctionModel:
    """As `scripted_model`, but its requests have a price, and an answer can be an error to raise."""
    inner = scripted_model(calls, *map(str, answers)).function

    def respond(messages, info):
        turn = sum(isinstance(m, ModelResponse) for m in messages) - len(calls)
        if turn >= 0 and isinstance(error := answers[min(turn, len(answers) - 1)], Exception):
            raise error
        response = inner(messages, info)
        response.usage = usage or RequestUsage(input_tokens=1_000, output_tokens=100)
        return response

    return FunctionModel(respond, model_name='gpt-6.1-terra')


def price_of_one() -> float:
    """What OpenAI charges for one request of `priced_model`."""
    return float(calc_price(Usage(input_tokens=1_000, output_tokens=100), 'gpt-6.1-terra').total_price)


def add_staff(owner) -> None:
    """Two employees, one who left, and Mia, a manager. `owner` is the database owner's connection."""
    owner.execute("""INSERT INTO intake_public.staff (user_id, name, active, role) VALUES (%s, 'Ana', true, 'employee'),
        (%s, 'Ben', true, 'employee'), (%s, 'Gone', false, 'manager'), (%s, 'Mia', true, 'manager')""",
                  (ANA, BEN, GONE, MIA))


def signed_in(name: str) -> dict:
    return {'Authorization': f'Bearer e30.{name}.sig'}


class FakeSupabase:
    """Answers /auth/v1/user as Supabase does, or with `broken`, a response or an error."""

    def __init__(self):
        self.asked, self.broken = [], None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        if isinstance(self.broken, Exception):
            raise self.broken
        if self.broken:
            return self.broken
        user = IDS.get(request.headers['authorization'].removeprefix('Bearer '))
        if user is None:
            return httpx.Response(403, json={'error_code': 'session_not_found', 'msg': 'secret detail'})
        return httpx.Response(200, json={'id': str(user), 'email': 'someone@secret.example'})
