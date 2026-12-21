import copy

from providers.medplum.synthea_transform import (
    NO_INSURANCE,
    payer_organizations_bundle,
    prepare_patient_bundle,
)

PATIENT_URL = "urn:uuid:p1"


def claim(start: str, payer: str) -> dict:
    return {
        "resource": {
            "resourceType": "Claim",
            "billablePeriod": {"start": f"{start}T10:00:00+00:00"},
            "insurance": [{"coverage": {"display": payer}}],
            "patient": {"reference": PATIENT_URL, "display": "Aron520 Hammes673"},
        }
    }


def patient_bundle(deceased: bool = False) -> dict:
    patient = {
        "resourceType": "Patient",
        "identifier": [{"system": "https://github.com/synthetichealth/synthea", "value": "p1"}],
        "name": [{"family": "Hammes673", "given": ["Aron520", "Gary33"], "prefix": ["Mr."]}],
    }
    if deceased:
        patient["deceasedDateTime"] = "2026-01-01"
    encounter = {
        "resource": {
            "resourceType": "Encounter",
            "participant": [
                {"individual": {"reference": "Practitioner?identifier=npi|1", "display": "Dr. Roxanna261 Gleichner915"}}
            ],
        }
    }
    claims = [
        claim("2020-01-01", "Medicaid"),
        claim("2021-06-01", "Medicaid"),
        claim("2022-01-01", NO_INSURANCE),
        claim("2023-01-01", "Aetna"),
        claim("2026-12-01", "Aetna"),
    ]
    return {
        "resourceType": "Bundle",
        "type": "transaction",
        "entry": [{"fullUrl": PATIENT_URL, "resource": patient}, encounter, *claims],
    }


def coverages(bundle: dict) -> list[dict]:
    return [e["resource"] for e in bundle["entry"] if e["resource"]["resourceType"] == "Coverage"]


def test_names_lose_digits_and_input_is_unchanged():
    original = patient_bundle()
    snapshot = copy.deepcopy(original)
    out = prepare_patient_bundle(original)
    assert original == snapshot
    assert out["entry"][0]["resource"]["name"][0] == {"family": "Hammes", "given": ["Aron", "Gary"], "prefix": ["Mr."]}
    assert out["entry"][1]["resource"]["participant"][0]["individual"]["display"] == "Dr. Roxanna Gleichner"
    assert out["entry"][2]["resource"]["patient"]["display"] == "Aron Hammes"


def test_one_coverage_per_payer_run_latest_open_for_living_patient():
    medicaid, aetna = coverages(prepare_patient_bundle(patient_bundle()))
    assert medicaid["period"] == {"start": "2020-01-01", "end": "2021-06-01"}
    assert aetna["period"] == {"start": "2023-01-01"}
    assert aetna["payor"][0]["reference"] == "Organization?identifier=urn:agent-pydantic:payer-id|aetna"
    assert aetna["beneficiary"] == {"reference": PATIENT_URL}
    assert aetna["subscriberId"].startswith("AET") and len(aetna["subscriberId"]) == 12
    assert coverages(prepare_patient_bundle(patient_bundle()))[1]["subscriberId"] == aetna["subscriberId"]


def test_deceased_patient_latest_coverage_is_closed():
    aetna = coverages(prepare_patient_bundle(patient_bundle(deceased=True)))[-1]
    assert aetna["period"] == {"start": "2023-01-01", "end": "2026-12-01"}


def test_payer_bundle_skips_no_insurance_and_is_conditional():
    bundle = payer_organizations_bundle({"Aetna", "Blue Cross Blue Shield", NO_INSURANCE})
    assert [e["resource"]["name"] for e in bundle["entry"]] == ["Aetna", "Blue Cross Blue Shield"]
    assert (
        bundle["entry"][1]["request"]["ifNoneExist"] == "identifier=urn:agent-pydantic:payer-id|blue-cross-blue-shield"
    )
