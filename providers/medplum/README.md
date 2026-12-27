# Medplum (local EHR)

A local [Medplum](https://www.medplum.com) FHIR R4 server loaded with synthetic patients from
[Synthea](https://synthetichealth.github.io/synthea/). Agents read and write it over plain FHIR with `httpx`.

| | |
|---|---|
| FHIR API | http://localhost:8103/fhir/R4 |
| Web app | http://localhost:3000 |
| Project | `EHR Sandbox` |
| Credentials | the repo's `.env` (gitignored): `MEDPLUM_BASE_URL`, `MEDPLUM_CLIENT_ID`, `MEDPLUM_CLIENT_SECRET`, plus the web app login (`MEDPLUM_DEV_EMAIL`, `MEDPLUM_DEV_PASSWORD`) |

## Where the data comes from

All patients are synthetic; none is a real person. The data is Synthea's ready-made sample, "100 Sample Synthetic
Patient Records, FHIR R4", from [Synthea's downloads page](https://synthetichealth.github.io/synthea/downloads.html).
Synthea is an open-source simulator: it models each person's life, illnesses, visits and insurance from public
health statistics, and writes the result as FHIR R4.

The data files stay on your machine in `providers/medplum/.synthea/`, which is gitignored, like `.env`. Only
the code and these steps are in git.

## 1. Start the server

```bash
docker compose -f providers/medplum/docker-compose.yml up -d --wait
```

Data lives in the `medplum_medplum-postgres-data` Docker volume, so it survives restarts. `down -v` wipes it,
including the project: remove the `MEDPLUM_*` lines from `.env` and start again from step 1; the download can stay.

## 2. Download the data

From the repo root (36 MB zipped, about 470 MB unzipped):

```bash
mkdir -p providers/medplum/.synthea/sample \
  && curl -L -o providers/medplum/.synthea/sample.zip \
    https://synthetichealth.github.io/synthea-sample-data/downloads/latest/synthea_sample_data_fhir_latest.zip \
  && unzip -q providers/medplum/.synthea/sample.zip -d providers/medplum/.synthea/sample
```

This gives one FHIR JSON file per patient, plus one for hospitals and one for practitioners. Each patient file is a
FHIR transaction Bundle holding that person's whole history. Synthea regenerates the "latest" zip from time to time,
so a later download gives different patients than the counts below.

## 3. Create the project

Creates the `EHR Sandbox` project, a dev login and an API client, and adds their credentials to the repo's `.env` (run it from the main checkout,
which holds `.env`; it stops if `.env` already has them):

```bash
cp -n .env.example .env      # only if there is no .env yet; -n never replaces one
uv run python -m providers.medplum.bootstrap
```

## 4. Import

```bash
uv run python -m providers.medplum.load_synthea
```

The loader sends the files to Medplum's FHIR API (`POST /fhir/R4`) as transaction bundles, the same way any app
writes to an EHR. Each bundle is all-or-nothing:

1. The hospital and practitioner files, because patient files point to them by identifier (e.g. a doctor's NPI).
2. One bundle with the payer Organizations (see below).
3. One transaction per patient: the Patient and their whole history (encounters, conditions, labs, notes, claims),
   plus the derived Coverage.

Re-running skips anything already loaded, so it is safe to run twice. A first load takes about 9 minutes: every
patient is a lifetime of care, about 1,300 records each, 156,000 in all.

Before upload, [synthea_transform.py](synthea_transform.py) makes the data look like a clinic's:

- **Names lose Synthea's digits**: `Aron520 Hammes673` becomes `Aron Hammes`, in Patient and Practitioner names and in
  reference displays.
- **Payer Organizations**: Synthea has none (payers are only text in `Claim.insurance`). One Organization per payer,
  `type` = `pay`, identifier `urn:agent-pydantic:payer-id|<slug>` (e.g. `aetna`, `unitedhealthcare`, `medicare`).
- **Coverage**: one per patient per continuous run of claims with the same payer, from the first to the last claim
  date. A living patient's latest run has no end date. `NO_INSURANCE` runs get none. `subscriberId` is a stable fake
  member ID (`AET212644445`). Identifier `urn:agent-pydantic:coverage-id|<synthea id>:<payer>:<start>`.

## What the data has

The zip loaded on 2026-12-20:

| | |
|---|---|
| Patients | 118 (100 living) |
| Encounters | 6,886 |
| Observations (labs, vitals) | 64,460 |
| Clinical notes (DocumentReference) | 6,886 |
| Payers / Coverage | 9 / 290 |
| Living patients with coverage active on 2026-12-21 | Medicare 23, Humana 17, Medicaid 15, Anthem 12, Aetna 8, UnitedHealthcare 7, Blue Cross Blue Shield 6, Dual Eligible 5, Cigna Health 5 |

It also has claims and EOBs, and practitioners with NPIs. The intake agent's tests use some of these patients by
name, so re-downloading a newer zip means updating those tests.

## Using it

- **Web app:** sign in at http://localhost:3000 with `MEDPLUM_DEV_EMAIL` and `MEDPLUM_DEV_PASSWORD` from
  `.env`.
- **Code:** the loader and the intake agent read `.env` themselves (python-dotenv), so no `--env-file` is needed.
  From a worktree they find the main checkout's `.env` by walking up the folders.
- **Useful searches:** `Patient?name=<family>&birthdate=<YYYY-MM-DD>`, `Coverage?beneficiary=Patient/<id>`,
  `Coverage?payor=Organization/<id>`, `Organization?type=pay`,
  `Practitioner?identifier=http://hl7.org/fhir/sid/us-npi|<npi>`. R4 has no search on `Coverage.period`, so check the
  period yourself.

## Notes

- Known gaps: the clinical note text (base64 in `DocumentReference`) and the mother's-maiden-name extension still
  carry Synthea's digits (`Aron520`).
- If `bootstrap` fails partway, its dev user already exists: `down -v` and start again from step 1; the download can stay.
- `docker-compose.yml` raises the default per-minute FHIR quota, because one patient bundle is thousands of writes.
  Hosted Medplum's free tier can't raise it.
