import json

import httpx
import pytest

from agents.intake.medplum import GoogleFhir, MedplumError
from providers.google_fhir.copy_from_medplum import (
    copy,
    differences,
    patient_searches,
    put_batch,
    read_all,
    summary_searches,
)

STORE = "https://healthcare.test/v1/fhirStores/s/fhir"
ORG = {"resourceType": "Organization", "id": "o1", "active": True, "name": "Aetna"}
PATIENT = {
    "resourceType": "Patient",
    "id": "p1",
    "name": [{"given": ["Maria", "Elena"], "family": "Garcia"}],
    "gender": "female",
    "birthDate": "1980-04-02",
}
COVERAGE = {
    "resourceType": "Coverage",
    "id": "c1",
    "status": "active",
    "beneficiary": {"reference": "Patient/p1"},
    "payor": [{"reference": "Organization/o1"}],
}
SOURCE = {"Organization": {"o1": ORG}, "Patient": {"p1": PATIENT}, "Coverage": {"c1": COVERAGE}}


class Store:
    """A FHIR store in memory: one resource per search page, and batches of PUTs."""

    def __init__(self, *resources, put_status="201 Created"):
        self.resources = {r["id"]: r for r in resources}
        self.put_status = put_status
        self.batches = []

    def __call__(self, request):
        if request.method == "POST":
            entries = json.loads(request.content)["entry"]
            self.batches.append([e["request"]["url"] for e in entries])
            self.resources |= {e["resource"]["id"]: e["resource"] for e in entries}
            return httpx.Response(200, json={"entry": [{"response": {"status": self.put_status}} for _ in entries]})
        kinds = ("Coverage", "Organization") if request.url.path.endswith("/Coverage") else ("Patient",)
        found = [r for r in self.resources.values() if r["resourceType"] in kinds]
        page = int(request.url.params.get("page", 0))
        more = [{"relation": "next", "url": str(request.url.copy_set_param("page", page + 1))}]
        entries = [{"resource": r} for r in found[page : page + 1]]
        return httpx.Response(200, json={"entry": entries, "link": more if page + 1 < len(found) else []})

    def client(self):
        return GoogleFhir(STORE, lambda: "tok", transport=httpx.MockTransport(self))

    def writer(self):
        return httpx.Client(base_url=STORE, transport=httpx.MockTransport(self))


def test_read_all_follows_pages_and_keeps_only_the_needed_fields():
    second = {**PATIENT, "id": "p2", "deceasedDateTime": "2020-01-01", "telecom": [{"value": "555"}], "meta": {}}
    found = read_all(Store(ORG, PATIENT, second, COVERAGE).client())
    assert found == {**SOURCE, "Patient": {"p1": PATIENT, "p2": {**PATIENT, "id": "p2", "deceasedDateTime": "2020-01-01"}}}


def test_copy_loads_in_reference_order_and_a_second_run_sends_nothing():
    store = Store()
    assert copy(SOURCE, store.client(), store.writer()) == {"Organization": 1, "Patient": 1, "Coverage": 1}
    assert store.batches == [["Organization/o1"], ["Patient/p1"], ["Coverage/c1"]]
    assert copy(SOURCE, store.client(), store.writer()) == {"Organization": 0, "Patient": 0, "Coverage": 0}
    assert len(store.batches) == 3


def test_put_batch_stops_on_a_failed_or_missing_entry():
    with pytest.raises(MedplumError, match="1 of 1 records failed: Patient/p1: 400 Bad Request"):
        put_batch(Store(put_status="400 Bad Request").writer(), [PATIENT])
    silent = httpx.MockTransport(lambda request: httpx.Response(200, json={}))
    with pytest.raises(MedplumError, match="sent 1 records, got 0 answers"):
        put_batch(httpx.Client(base_url=STORE, transport=silent), [PATIENT])
    refused = httpx.MockTransport(lambda request: httpx.Response(403, text="no access"))
    with pytest.raises(MedplumError, match="403 no access"):
        put_batch(httpx.Client(base_url=STORE, transport=refused), [PATIENT])


def test_patient_searches_cover_each_spelling_and_the_coverage():
    assert patient_searches([PATIENT]) == [
        ("get_coverage", "p1"),
        ("search_patients", "Maria Elena Garcia", "1980-04-02"),
        ("search_patients", "Garcia", "1980-04-02"),
        ("search_patients", "Garcia, Maria Elena", "1980-04-02"),
    ]


def test_summary_searches_take_every_name_and_date_spelling():
    text = (
        "# Referral: DeAndre OConnell, CT chest — NEEDS REVIEW\n"
        "- Name — p1: “Patient: DeAndre OConnell”; card, p4: “Member: DEANDRE A O'CONNELL”\n"
        "- DOB — p1: “DOB: 01/28/1971”; p2: “DOB: Om/m1/19m8 [smudged]”\n"
    )
    searches = summary_searches(text)
    assert {s[1] for s in searches} == {
        "DeAndre OConnell", "DeAndre", "OConnell", "DEANDRE A O'CONNELL", "DEANDRE", "A", "O'CONNELL",
    }  # fmt: skip
    assert {s[2] for s in searches} == {"01/28/1971", "1971-01-28", "Om/m1/19m8"}


def test_differences_lists_only_searches_that_differ():
    searches = [("search_patients", "Garcia", "1980-04-02"), ("get_coverage", "p1")]
    full, empty = Store(ORG, PATIENT, COVERAGE), Store(ORG, COVERAGE)
    assert differences(full.client(), full.client(), searches) == []
    [found] = differences(full.client(), empty.client(), searches)
    assert "Garcia" in found and found.endswith("Google:  []")
