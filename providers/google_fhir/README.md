# Google Healthcare API (hosted EHR copy)

An R4 FHIR store with the records the intake agent reads: 118 patients, their 290 coverages and 9 payers, copied from
[local Medplum](../medplum/README.md) with the same ids. **Synthetic data only**: every patient comes from Synthea, and
no real person's record may be put here. Medplum stays the EHR for local work and evals.

The store needs `enableUpdateCreate` (so ids can be kept) and referential integrity on.

```bash
export GOOGLE_FHIR_STORE=https://healthcare.googleapis.com/v1/projects/<project>/locations/<region>/datasets/<dataset>/fhirStores/<store>/fhir

uv run python -m providers.google_fhir.copy_from_medplum          # copy; a second run sends nothing
uv run python -m providers.google_fhir.copy_from_medplum --check  # run every search on both servers, list differences
```

Both need local Medplum running and `gcloud auth login`. `--check` also searches the names and dates in the summaries in
`agents/intake/events/*.md`; those files are local only, and it prints how many it read.

With `GOOGLE_FHIR_STORE` set, the agent's client (`agents/intake/medplum.py`) reads this store instead of Medplum, signed
in as the Cloud Run service account, and needs no `MEDPLUM_*` settings.

Google's name search is looser than Medplum's: it matches inside words and ignores hyphens, so `Sipes-Friesen` finds a
patient Medplum doesn't. The client therefore asks Google for the birthdate only and applies Medplum's name rule itself.
