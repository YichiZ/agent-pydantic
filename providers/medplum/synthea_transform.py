"""Make Synthea bundles look like a real clinic's data before upload.

- Strip Synthea's digits from people's names ("Aron520 Hammes673" -> "Aron Hammes").
- Synthea has no payer Organizations or standalone Coverage; payers exist only as text in Claim.insurance.
  Derive one payer Organization per payer, and one Coverage per continuous run of claims with the same payer.

Every function returns new dicts; inputs are not changed.
"""

import hashlib
import re
import uuid

SYNTHEA_ID_SYSTEM = "https://github.com/synthetichealth/synthea"
PAYER_ID_SYSTEM = "urn:agent-pydantic:payer-id"
COVERAGE_ID_SYSTEM = "urn:agent-pydantic:coverage-id"
NO_INSURANCE = "NO_INSURANCE"

_NAME_DIGITS = re.compile(r"(?<=[A-Za-z])\d+")


def strip_name_digits(text: str) -> str:
    return _NAME_DIGITS.sub("", text)


def _clean_human_name(name: dict) -> dict:
    out = {**name}
    for key in ("given", "prefix", "suffix"):
        if key in out:
            out[key] = [strip_name_digits(part) for part in out[key]]
    for key in ("family", "text"):
        if key in out:
            out[key] = strip_name_digits(out[key])
    return out


def _clean(node, patient_ref: str | None):
    if isinstance(node, list):
        return [_clean(item, patient_ref) for item in node]
    if not isinstance(node, dict):
        return node
    out = {key: _clean(value, patient_ref) for key, value in node.items()}
    if out.get("resourceType") in ("Patient", "Practitioner") and "name" in out:
        out["name"] = [_clean_human_name(n) for n in out["name"]]
    ref = out.get("reference")
    if "display" in out and isinstance(ref, str) and (ref == patient_ref or ref.startswith("Practitioner")):
        out["display"] = strip_name_digits(out["display"])
    return out


def clean_names(bundle: dict) -> dict:
    """Strip digits from Patient and Practitioner names, and from the displays of references to them."""
    first = bundle["entry"][0]
    patient_ref = first["fullUrl"] if first["resource"]["resourceType"] == "Patient" else None
    return _clean(bundle, patient_ref)


def payer_slug(payer: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", payer.lower()).strip("-")


def claim_payers(bundle: dict) -> list[tuple[str, str]]:
    """(claim start date, payer name) for every Claim, oldest first."""
    return sorted(
        (entry["resource"]["billablePeriod"]["start"][:10], entry["resource"]["insurance"][0]["coverage"]["display"])
        for entry in bundle["entry"]
        if entry["resource"]["resourceType"] == "Claim"
    )


def payer_runs(claims: list[tuple[str, str]]) -> list[tuple[str, str, str]]:
    """Group consecutive claims with the same payer into (payer, first date, last date)."""
    runs: list[tuple[str, str, str]] = []
    for date, payer in claims:
        if runs and runs[-1][0] == payer:
            runs[-1] = (payer, runs[-1][1], date)
        else:
            runs.append((payer, date, date))
    return runs


def payer_organizations_bundle(payers: set[str]) -> dict:
    """Transaction bundle that creates each payer Organization once (conditional create on its identifier)."""
    entries = []
    for payer in sorted(payers - {NO_INSURANCE}):
        ident = f"{PAYER_ID_SYSTEM}|{payer_slug(payer)}"
        org = {
            "resourceType": "Organization",
            "identifier": [{"system": PAYER_ID_SYSTEM, "value": payer_slug(payer)}],
            "active": True,
            "type": [
                {
                    "coding": [
                        {
                            "system": "http://terminology.hl7.org/CodeSystem/organization-type",
                            "code": "pay",
                            "display": "Payer",
                        }
                    ]
                }
            ],
            "name": payer,
        }
        entries.append(
            {
                "resource": org,
                "request": {"method": "POST", "url": "Organization", "ifNoneExist": f"identifier={ident}"},
            }
        )
    return {"resourceType": "Bundle", "type": "transaction", "entry": entries}


def member_id(synthea_id: str, payer: str) -> str:
    """Stable fake member ID: same patient and payer always give the same ID."""
    digits = int(hashlib.sha256(f"{synthea_id}:{payer}".encode()).hexdigest(), 16) % 10**9
    return f"{payer_slug(payer).replace('-', '')[:3].upper()}{digits:09d}"


def coverage_entries(bundle: dict) -> list[dict]:
    """One Coverage per continuous payer run. The latest run of a living patient has no end date."""
    patient_entry = bundle["entry"][0]
    patient = patient_entry["resource"]
    synthea_id = next(i["value"] for i in patient["identifier"] if i.get("system") == SYNTHEA_ID_SYSTEM)
    alive = "deceasedDateTime" not in patient
    runs = payer_runs(claim_payers(bundle))
    entries = []
    for index, (payer, start, end) in enumerate(runs):
        if payer == NO_INSURANCE:
            continue
        is_current = alive and index == len(runs) - 1
        ident_value = f"{synthea_id}:{payer_slug(payer)}:{start}"
        coverage = {
            "resourceType": "Coverage",
            "identifier": [{"system": COVERAGE_ID_SYSTEM, "value": ident_value}],
            "status": "active",
            "subscriberId": member_id(synthea_id, payer),
            "beneficiary": {"reference": patient_entry["fullUrl"]},
            "relationship": {
                "coding": [
                    {
                        "system": "http://terminology.hl7.org/CodeSystem/subscriber-relationship",
                        "code": "self",
                    }
                ]
            },
            "period": {"start": start} if is_current else {"start": start, "end": end},
            "payor": [
                {"reference": f"Organization?identifier={PAYER_ID_SYSTEM}|{payer_slug(payer)}", "display": payer}
            ],
        }
        entries.append(
            {
                "fullUrl": f"urn:uuid:{uuid.UUID(hashlib.md5(ident_value.encode()).hexdigest())}",
                "resource": coverage,
                "request": {
                    "method": "POST",
                    "url": "Coverage",
                    "ifNoneExist": f"identifier={COVERAGE_ID_SYSTEM}|{ident_value}",
                },
            }
        )
    return entries


def prepare_patient_bundle(bundle: dict) -> dict:
    """Cleaned names plus derived Coverage, ready to upload."""
    cleaned = clean_names(bundle)
    return {**cleaned, "entry": cleaned["entry"] + coverage_entries(cleaned)}
