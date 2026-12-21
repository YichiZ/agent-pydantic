"""Load Synthea FHIR transaction bundles into the local Medplum server.

Before upload, names lose Synthea's digits, and payer Organizations and Coverage are derived from claims
(see synthea_transform.py). Safe to run twice.

Usage: uv run python -m providers.medplum.load_synthea [fhir_dir]   (reads the Medplum credentials from .env)
"""

import json
import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

from providers.medplum.synthea_transform import (
    SYNTHEA_ID_SYSTEM,
    claim_payers,
    clean_names,
    payer_organizations_bundle,
    prepare_patient_bundle,
)

DEFAULT_DIR = Path(__file__).parent / ".synthea" / "sample"
# Patient bundles reference practitioners and hospitals by identifier, so those load first.
SHARED_PREFIXES = ("hospitalInformation", "practitionerInformation")


def get_token(client: httpx.Client) -> str:
    resp = client.post(
        "oauth2/token",
        data={
            "grant_type": "client_credentials",
            "client_id": os.environ["MEDPLUM_CLIENT_ID"],
            "client_secret": os.environ["MEDPLUM_CLIENT_SECRET"],
        },
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def split_files(fhir_dir: Path) -> tuple[list[Path], list[Path]]:
    files = sorted(fhir_dir.glob("*.json"))
    shared = [f for p in SHARED_PREFIXES for f in files if f.name.startswith(p)]
    return shared, [f for f in files if f not in shared]


def already_loaded(client: httpx.Client, bundle: dict) -> bool:
    """Whether the bundle's first resource is already on the server.

    Bundles mix conditional creates with plain POSTs (every Patient-bundle resource, every PractitionerRole),
    so a resent bundle would duplicate those. Transactions are all-or-nothing, so the first resource stands
    for the whole bundle.
    """
    first = bundle["entry"][0]
    query = first["request"].get("ifNoneExist")
    if query is None:
        ident = next(i for i in first["resource"]["identifier"] if i.get("system") == SYNTHEA_ID_SYSTEM)
        query = f"identifier={SYNTHEA_ID_SYSTEM}|{ident['value']}"
    resp = client.get(f"fhir/R4/{first['resource']['resourceType']}?{query}&_count=1")
    resp.raise_for_status()
    return bool(resp.json().get("entry"))


def post_bundle(client: httpx.Client, bundle: dict) -> str | None:
    """Send one transaction bundle. Returns an error message, or None on success."""
    resp = client.post("fhir/R4", json=bundle, headers={"content-type": "application/fhir+json"})
    if resp.is_success:
        return None
    issues = resp.json().get("issue", []) if "json" in resp.headers.get("content-type", "") else []
    detail = "; ".join(i.get("details", {}).get("text", "") for i in issues)[:300]
    return f"HTTP {resp.status_code}: {detail or resp.text[:300]}"


def load_one(client: httpx.Client, label: str, bundle: dict) -> bool:
    error = post_bundle(client, bundle)
    print(f"{'FAIL ' + error if error else 'ok'}  {label}")
    return error is None


def main() -> int:
    fhir_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_DIR
    shared, patients = split_files(fhir_dir)
    if not patients:
        print(f"No patient bundles in {fhir_dir}. Download the sample first (see providers/medplum/README.md).")
        return 1
    with httpx.Client(base_url=os.environ["MEDPLUM_BASE_URL"], timeout=600) as client:
        client.headers["authorization"] = f"Bearer {get_token(client)}"
        ok = True
        for path in shared:
            bundle = json.loads(path.read_bytes())
            if already_loaded(client, bundle):
                print(f"skip (already loaded)  {path.name}")
            else:
                ok = load_one(client, path.name, clean_names(bundle)) and ok

        payers = {payer for f in patients for _, payer in claim_payers(json.loads(f.read_bytes()))}
        ok = (
            load_one(client, f"payer organizations ({len(payers)} payers seen)", payer_organizations_bundle(payers))
            and ok
        )

        loaded = skipped = failed = 0
        for i, path in enumerate(patients, 1):
            bundle = json.loads(path.read_bytes())
            if already_loaded(client, bundle):
                skipped += 1
                print(f"[{i}/{len(patients)}] skip (already loaded)  {path.name}")
                continue
            print(f"[{i}/{len(patients)}] ", end="")
            if load_one(client, path.name, prepare_patient_bundle(bundle)):
                loaded += 1
            else:
                failed += 1
    print(f"Patients: {loaded} loaded, {skipped} already there, {failed} failed.")
    return 0 if ok and not failed else 1


if __name__ == "__main__":
    load_dotenv()  # the repo's .env, where bootstrap.py writes the Medplum credentials
    sys.exit(main())
