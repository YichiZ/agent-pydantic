"""Copy the intake agent's patients, coverage and payers from local Medplum to a Google Healthcare API FHIR store.

Ids stay the same, and only the fields the agent's client uses are kept, plus gender. Safe to run twice: a record that
already matches is not sent again. With --check nothing is written: every search is run on both servers and each
difference is listed.

Usage: GOOGLE_FHIR_STORE=<store URL ending in /fhir> uv run python -m providers.google_fhir.copy_from_medplum [--check]
(reads the Medplum credentials from .env and signs in to Google with `gcloud auth print-access-token`)
"""

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import httpx

from agents.intake.medplum import GOOGLE_STORE_VAR, GoogleFhir, Medplum, MedplumError, dotenv_settings

EVENTS = Path(__file__).parents[2] / "agents" / "intake" / "events"
READ_PAGE_SIZE = 100
INDEX_TRIES, INDEX_WAIT_SECONDS = 12, 10  # Google indexes writes for search a little later
# In load order: a Coverage refers to the other two, and the store checks references.
KEPT_FIELDS = {
    "Organization": ("identifier", "active", "type", "name"),
    "Patient": ("name", "gender", "birthDate", "deceasedBoolean", "deceasedDateTime"),
    "Coverage": ("identifier", "status", "subscriberId", "beneficiary", "relationship", "period", "payor"),
}
# How the referral summaries write a patient's name and date of birth.
NAME_PATTERNS = (
    r"^# Referral: ([^,]+),",
    r"(?:Matched|match:) ([^,]+), DOB",
    r"(?:Patient|Member|Dependent|Name): ([^”;(]+?)(?= Sex:| DOB:|[”;(])",
    r"referral for ([^”(]+)",
    r"^- [^“\n]*\b[Nn]ame\b[^“\n]*“([^”:]+)”",
)
DOB_PATTERNS = (r"\b\d\d/\d\d/\d{4}\b|\b\d{4}-\d\d-\d\d\b", r"“DOB:? ([^”\[]+)")  # the second for smudged dates

Records = dict[str, dict[str, dict]]  # resource type -> id -> resource
Search = tuple[str, ...]  # a method name of the client, then its arguments


def gcloud_token() -> str:
    command = ["gcloud", "auth", "print-access-token"]
    return subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True).stdout.strip()


def trim(resource: dict) -> dict:
    kept = ("resourceType", "id", *KEPT_FIELDS[resource["resourceType"]])
    return {field: resource[field] for field in kept if field in resource}


def read_all(server: Medplum) -> Records:
    """Every Patient, Coverage and payer Organization on the server, trimmed to the kept fields."""
    found: Records = {kind: {} for kind in KEPT_FIELDS}
    for kind, params in (("Patient", {}), ("Coverage", {"_include": "Coverage:payor"})):
        url, query = server.fhir_path + kind, {**params, "_count": READ_PAGE_SIZE}
        while url:
            bundle = server._get(url, query)
            for entry in bundle.get("entry", []):
                resource = trim(entry["resource"])
                found[resource["resourceType"]][resource["id"]] = resource
            # The next link carries the whole query, so the parameters are not sent again.
            url = next((link["url"] for link in bundle.get("link", []) if link["relation"] == "next"), None)
            query = None
    return found


def put_batch(client: httpx.Client, resources: list[dict]) -> None:
    """PUT the resources in one batch bundle. Raises MedplumError unless every one was stored."""
    urls = [f"{r['resourceType']}/{r['id']}" for r in resources]
    entries = [{"resource": r, "request": {"method": "PUT", "url": url}} for r, url in zip(resources, urls)]
    response = client.post(
        "",
        json={"resourceType": "Bundle", "type": "batch", "entry": entries},
        headers={"content-type": "application/fhir+json"},
    )
    if not response.is_success:
        raise MedplumError(f"batch refused: {response.status_code} {response.text[:300]}")
    statuses = [e.get("response", {}).get("status", "no status") for e in response.json().get("entry", [])]
    if len(statuses) != len(urls):
        raise MedplumError(f"sent {len(urls)} records, got {len(statuses)} answers")
    failed = [f"{url}: {status}" for url, status in zip(urls, statuses) if not status.startswith("2")]
    if failed:
        raise MedplumError(f"{len(failed)} of {len(urls)} records failed: {'; '.join(failed[:5])}")


def copy(source: Records, google: Medplum, writer: httpx.Client) -> dict[str, int]:
    """Send the records the store lacks or holds differently. Returns how many of each type were sent."""
    stored = read_all(google)
    changed = {
        kind: [r for id, r in source[kind].items() if stored[kind].get(id) != r] for kind in KEPT_FIELDS
    }
    for resources in changed.values():
        if resources:
            put_batch(writer, resources)
    return {kind: len(resources) for kind, resources in changed.items()}


def patient_searches(patients: list[dict]) -> list[Search]:
    """For each patient: the coverage, and searches by full name, last name and "Last, First"."""
    searches: list[Search] = []
    for patient in patients:
        searches.append(("get_coverage", patient["id"]))
        for name in patient["name"]:
            given, family = " ".join(name["given"]), name["family"]
            searches += [
                ("search_patients", spelling, patient["birthDate"])
                for spelling in (f"{given} {family}", family, f"{family}, {given}")
            ]
    return searches


def summary_searches(text: str) -> list[Search]:
    """Every name in a referral summary, and each word of it alone, with every date in it: as written, and as the
    YYYY-MM-DD the agent is told to use."""
    names = {m.strip() for pattern in NAME_PATTERNS for m in re.findall(pattern, text, re.MULTILINE)}
    dates = {m.strip() for pattern in DOB_PATTERNS for m in re.findall(pattern, text)}
    dates |= {re.sub(r"^(\d\d)/(\d\d)/(\d{4})$", r"\3-\1-\2", d) for d in dates}
    spellings = names | {word for name in names for word in name.split()}
    return [("search_patients", name, dob) for name in sorted(spellings) for dob in sorted(dates)]


def answer(server: Medplum, search: Search) -> list[dict] | str:
    """What the agent would see: the results, or the error text."""
    method, *arguments = search
    try:
        return getattr(server, method)(*arguments)
    except MedplumError as e:
        return str(e)


def differences(medplum: Medplum, google: Medplum, searches: list[Search]) -> list[str]:
    found = []
    for search in searches:
        expected, got = answer(medplum, search), answer(google, search)
        if expected != got:
            found.append(f"{search}\n  Medplum: {expected}\n  Google:  {got}")
    return found


def wait_for_copy(source: Records, google: Medplum) -> bool:
    """Whether the store's search shows exactly the source's records, giving its index time to catch up."""
    for attempt in range(INDEX_TRIES):
        if attempt:
            time.sleep(INDEX_WAIT_SECONDS)
        stored = read_all(google)
        if stored == source:
            return True
    for kind in KEPT_FIELDS:
        print(f"{kind}: {len(source[kind])} in Medplum, {len(stored[kind])} in Google")
    return False


def check(source: Records, medplum: Medplum, google: Medplum) -> bool:
    if not wait_for_copy(source, google):
        print("The records differ: run the copy again.")
        return False
    print(f"Same records on both: {counts({kind: len(found) for kind, found in source.items()})}.")
    summaries = sorted(EVENTS.glob("*.md"))
    searches = patient_searches(list(source["Patient"].values()))
    searches += [search for file in summaries for search in summary_searches(file.read_text())]
    searches = list(dict.fromkeys(searches))
    found = differences(medplum, google, searches)
    print(*found, sep="\n", end="\n" if found else "")
    print(f"{len(searches)} searches ({len(summaries)} referral summaries read), {len(found)} differ.")
    return not found


def counts(by_kind: dict[str, int]) -> str:
    return ", ".join(f"{n} {kind}" for kind, n in by_kind.items())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="compare the two servers; write nothing")
    args = parser.parse_args()
    store = os.environ.pop(GOOGLE_STORE_VAR, None)  # taken out, so Medplum.from_env() gives Medplum
    if not store:
        print(f"Set {GOOGLE_STORE_VAR} to the store's URL, ending in /fhir.")
        return 1
    try:
        with Medplum.from_env() as medplum, GoogleFhir(store, gcloud_token) as google:
            source = read_all(medplum)
            if args.check:
                return 0 if check(source, medplum, google) else 1
            headers = {"authorization": f"Bearer {gcloud_token()}"}
            with httpx.Client(base_url=store, timeout=300, headers=headers) as writer:
                sent = copy(source, google, writer)
    except (MedplumError, RuntimeError, httpx.HTTPError, subprocess.CalledProcessError) as e:
        print(f"Stopped: {e}")
        return 1
    print(f"Read from Medplum: {counts({kind: len(found) for kind, found in source.items()})}.")
    print(f"Sent to Google: {counts(sent)}.")
    return 0


if __name__ == "__main__":
    os.environ.update(dotenv_settings())
    sys.exit(main())
