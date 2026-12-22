"""Test doubles: a fake EHR and a scripted model, so agent tests never touch Medplum or a real model."""

from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel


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
