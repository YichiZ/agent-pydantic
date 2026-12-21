# Medplum (local EHR)

A local [Medplum](https://www.medplum.com) FHIR R4 server loaded with [Synthea](https://synthetichealth.github.io/synthea/)
synthetic patients. Agents read and write it over plain FHIR with `httpx`.

| | |
|---|---|
| FHIR API | http://localhost:8103/fhir/R4 |
| Web app | http://localhost:3000 |
| Project | `EHR Sandbox` |
| Credentials | `providers/medplum/.env.medplum` (gitignored): `MEDPLUM_BASE_URL`, `MEDPLUM_CLIENT_ID`, `MEDPLUM_CLIENT_SECRET`, plus a web app login |

## Start

```bash
docker compose -f providers/medplum/docker-compose.yml up -d --wait
```

On a fresh server, create the project and API client once. This writes `.env.medplum`:

```bash
uv run python -m providers.medplum.bootstrap
```

Data lives in the `medplum_medplum-postgres-data` volume, so it survives restarts. `down -v` wipes it, including the
project and client: delete `.env.medplum` and bootstrap again.

## Generate patients

Synthea needs Java 17; this runs it in a container. The seed is fixed, so the same patients come out every time.
Keep `-s 42 -cs 42 -p 50`: the intake agent's tests use these patients by name.

From the repo root:

```bash
mkdir -p providers/medplum/.synthea && (cd providers/medplum/.synthea \
  && gh release download master-branch-latest -R synthetichealth/synthea -p synthea-with-dependencies.jar \
  && docker run --rm -v "$PWD":/work -w /work eclipse-temurin:17-jre java -jar synthea-with-dependencies.jar \
    -s 42 -cs 42 -p 50 --exporter.baseDirectory=/work/output \
    --exporter.csv.export=false --exporter.ccda.export=false Massachusetts)
```

`-p 50` asks for 50 living patients; the run also keeps the ones who died during the simulation (57 in total).

## Load

```bash
uv run --env-file providers/medplum/.env.medplum python -m providers.medplum.load_synthea
```

Hospitals and practitioners load first, because patient bundles point to them by identifier, then payers, then one
transaction per patient. Re-running skips patients already on the server. About 3 minutes for 57 patients.

Before upload, [synthea_transform.py](synthea_transform.py) makes the data look like a clinic's:

- **Names lose Synthea's digits**: `Aron520 Hammes673` becomes `Aron Hammes`, in Patient and Practitioner names and in
  reference displays.
- **Payer Organizations**: Synthea has none (payers are only text in `Claim.insurance`). One Organization per payer,
  `type` = `pay`, identifier `urn:agent-pydantic:payer-id|<slug>` (e.g. `aetna`, `unitedhealthcare`, `medicare`).
- **Coverage**: one per patient per continuous run of claims with the same payer, from the first to the last claim
  date. A living patient's latest run has no end date. `NO_INSURANCE` runs get none. `subscriberId` is a stable fake
  member ID (`AET212644445`). Identifier `urn:agent-pydantic:coverage-id|<synthea id>:<payer>:<start>`.

## What the data has

Seed 42 gives 57 patients (50 living), 3,219 encounters, 20,775 observations, 3,219 clinical notes
(DocumentReference), claims and EOBs, 155 practitioners with NPIs, 9 payers and 111 Coverage resources. Living patients
with coverage active on 2026-12-21: Aetna 3, UnitedHealthcare 4, Medicare 5.

Useful searches: `Patient?name=Kiehn&birthdate=2012-04-01`, `Coverage?beneficiary=Patient/<id>`,
`Coverage?payor=Organization/<id>`, `Organization?type=pay`, `Practitioner?identifier=http://hl7.org/fhir/sid/us-npi|<npi>`.
R4 has no search on `Coverage.period`, so check the period yourself.

Known gaps: the clinical note text (base64 in `DocumentReference`) and the mother's-maiden-name extension still
carry Synthea's digits (`Aron520`). If `bootstrap` fails partway, the dev user already exists: `down -v` and run it
again.

The default per-minute FHIR quota is raised in `docker-compose.yml`: one patient bundle is thousands of writes.
Hosted Medplum's free tier can't raise it.
