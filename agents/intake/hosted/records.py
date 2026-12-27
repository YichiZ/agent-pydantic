"""The patient records, as a run looks things up in them. The agent takes a `MedplumError` as an answer, and can only
write "needs review". That is wrong when nothing could be looked up, so an outage ends the run instead."""

import re
import time
from collections.abc import Callable

import httpx

from agents.intake.medplum import MedplumError
from agents.intake.ready import Ehr

PAUSES_S = (1, 3)  # before the second and the third try
PATIENCE_S = 40  # no new try after this long: one that times out takes 30 s
DOWN = "The patient records can't be reached. Try again in a few minutes."


class RecordsDown(Exception):
    """No answer, even after trying again. The message is safe to show."""


def _ask(search: Callable[..., list[dict]], *args: str) -> list[dict]:
    give_up = time.monotonic() + PATIENCE_S
    for pause in (*PAUSES_S, None):
        try:
            return search(*args)
        except httpx.TransportError:  # no connection, or a timeout
            pass
        except MedplumError as e:  # its message starts with the status
            if not re.match(r'5\d\d\b', str(e)):
                raise
        if pause is None or time.monotonic() >= give_up:
            break
        time.sleep(pause)
    raise RecordsDown(DOWN)


class Records:
    """An EHR client that tries again for a moment, then raises `RecordsDown`. Any other answer is passed on."""

    def __init__(self, ehr: Ehr):
        self._ehr = ehr

    def search_patients(self, name: str, birthdate: str) -> list[dict]:
        return _ask(self._ehr.search_patients, name, birthdate)

    def get_coverage(self, patient_id: str) -> list[dict]:
        return _ask(self._ehr.get_coverage, patient_id)
