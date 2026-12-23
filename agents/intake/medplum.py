"""A small FHIR client: patient search and coverage lookup, shaped for the intake agent's tools. It reads Medplum, or a
Google Healthcare API store holding a copy of the same patients when GOOGLE_FHIR_STORE is set."""

import os
import re
from collections.abc import Callable
from datetime import date

import httpx
from dotenv import dotenv_values, find_dotenv

ENV_VARS = ('MEDPLUM_BASE_URL', 'MEDPLUM_CLIENT_ID', 'MEDPLUM_CLIENT_SECRET')
GOOGLE_STORE_VAR = 'GOOGLE_FHIR_STORE'  # the store's full URL, ending in /fhir
METADATA_TOKEN_URL = 'http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token'
PAGE_SIZE = 10
BIRTHDATE_PAGE_SIZE = 100  # everyone born on one day fits in one page
COVERAGE_PAGE_SIZE = 100  # every coverage period a Synthea patient has fits in one page


def dotenv_settings() -> dict[str, str]:
    """The MEDPLUM_* values, LOGFIRE_TOKEN and DATABASE_URL (the viewer's jobs table) from the repo's .env (found by
    walking up from here, so a worktree finds the main checkout's), minus any already set. Only these: the rest of
    .env holds paid API keys and other services."""
    return {k: v for k, v in dotenv_values(find_dotenv()).items()
            if (k.startswith('MEDPLUM_') or k in ('LOGFIRE_TOKEN', 'DATABASE_URL')) and v and k not in os.environ}


class MedplumError(Exception):
    """A non-2xx response from the FHIR server."""


def _error_message(response: httpx.Response) -> str:
    try:
        issue = response.json()['issue'][0]
        detail = issue.get('diagnostics') or issue['details']['text']
    except (ValueError, KeyError, IndexError, TypeError):
        detail = response.text[:200]
    return f'{response.status_code} {detail}'


def _check(response: httpx.Response) -> httpx.Response:
    if not response.is_success:
        raise MedplumError(_error_message(response))
    return response


def _resources(bundle: dict, mode: str) -> list[dict]:
    return [e['resource'] for e in bundle.get('entry', []) if e.get('search', {}).get('mode', 'match') == mode]


def _patient(resource: dict) -> dict:
    name = (resource.get('name') or [{}])[0]
    full_name = ' '.join([*name.get('given', []), name.get('family', '')]).strip()
    return {
        'id': resource['id'],
        'name': full_name,
        'birthdate': resource.get('birthDate'),
        'deceased': 'deceasedDateTime' in resource or resource.get('deceasedBoolean') is True,
    }


def _coverage(resource: dict, orgs: dict[str, str]) -> dict:
    payor = (resource.get('payor') or [{}])[0]
    period = resource.get('period', {})
    return {
        'id': resource['id'],
        'payer': orgs.get(payor.get('reference')) or payor.get('display'),
        'member_id': resource.get('subscriberId'),
        'status': resource.get('status'),
        'start': period.get('start'),
        'end': period.get('end'),
    }


class Medplum:
    fhir_path = 'fhir/R4/'

    def __init__(self, base_url: str, client_id: str, client_secret: str,
                 transport: httpx.BaseTransport | None = None):
        self._client = httpx.Client(base_url=base_url, timeout=30, transport=transport)
        self._credentials = {'grant_type': 'client_credentials', 'client_id': client_id,
                             'client_secret': client_secret}
        self._token: str | None = None

    @classmethod
    def from_env(cls) -> 'Medplum':
        """The Google store when GOOGLE_FHIR_STORE is set, else Medplum."""
        if store := os.environ.get(GOOGLE_STORE_VAR):
            return GoogleFhir(store)
        missing = [name for name in ENV_VARS if not os.environ.get(name)]
        if missing:
            raise RuntimeError(f'Missing environment variable: {", ".join(missing)}')
        return cls(*(os.environ[name] for name in ENV_VARS))

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> 'Medplum':
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _fetch_token(self) -> str:
        # ponytail: token lives until a 401; no expiry tracking (expires_in is 3600, the retry covers it)
        response = _check(self._client.post('oauth2/token', data=self._credentials))
        return response.json()['access_token']

    def _get(self, path: str, params: dict) -> dict:
        if self._token is None:
            self._token = self._fetch_token()
        response = self._client.get(path, params=params, headers={'Authorization': f'Bearer {self._token}'})
        if response.status_code == 401:
            self._token = self._fetch_token()
            response = self._client.get(path, params=params, headers={'Authorization': f'Bearer {self._token}'})
        return _check(response).json()

    def search_patients(self, name: str, birthdate: str) -> list[dict]:
        """Patients with this birthdate whose name matches the last word of `name`; the caller compares full names."""
        family = (name.split() or [name])[-1]
        bundle = self._get(f'{self.fhir_path}Patient', {'name': family, 'birthdate': birthdate, '_count': PAGE_SIZE})
        return [_patient(r) for r in _resources(bundle, 'match')[:PAGE_SIZE]]

    def get_coverage(self, patient_id: str) -> list[dict]:
        """Every Coverage for the patient, with the payer's name; the caller decides which plan is active."""
        bundle = self._get(f'{self.fhir_path}Coverage', {
            'beneficiary': f'Patient/{patient_id}', '_include': 'Coverage:payor', '_count': COVERAGE_PAGE_SIZE})
        orgs = {f'Organization/{o["id"]}': o.get('name') for o in _resources(bundle, 'include')
                if o.get('resourceType') == 'Organization'}
        return [_coverage(r, orgs) for r in _resources(bundle, 'match') if r.get('resourceType') == 'Coverage']


def metadata_token() -> str:
    """An access token for the service account this runs as; only answers on Google Cloud."""
    response = _check(httpx.get(METADATA_TOKEN_URL, headers={'Metadata-Flavor': 'Google'}, timeout=10))
    return response.json()['access_token']


def _check_birthdate(birthdate: str) -> None:
    """Refuse what Medplum refuses, in its words: Google also takes a bare year or month, and finds people by it."""
    if re.fullmatch(r'\d{4}(-\d\d)?', birthdate):
        raise MedplumError(f'400 Invalid date value: {birthdate}')
    try:
        if not re.fullmatch(r'\d{4}-\d\d-\d\d', birthdate):
            raise ValueError
        date.fromisoformat(birthdate)
    except ValueError:
        raise MedplumError(f'400 Invalid format for date search parameter: {birthdate}') from None


def _name_words(text: str) -> list[str]:
    """Lowercase words as Medplum indexes them: "O'Connell" is two words, "Sipes-Friesen" is one."""
    words = re.sub(r'[^\w-]|_', ' ', text.lower()).split()
    return [word.strip('-') or word for word in words]


def _name_matches(resource: dict, query: str) -> bool:
    """Medplum's name search: for some comma-separated part of the query, one of the patient's names (current or
    maiden) has a word starting with each of the part's words. A part with no words matches everyone."""
    # ponytail: a hyphenated name in the EHR matches only as a whole, where Medplum also indexes its halves; the
    # copied patients have none.
    names = [_name_words(' '.join([*n.get('prefix', []), *n.get('given', []), n.get('family', '')]))
             for n in resource.get('name', [])]
    return any(all(any(word.startswith(part) for word in name) for part in _name_words(option))
               for option in query.split(',') for name in names)


class GoogleFhir(Medplum):
    """The same searches, with the same answers, from a Google Healthcare API FHIR store."""

    fhir_path = ''

    def __init__(self, store_url: str, fetch_token: Callable[[], str] = metadata_token,
                 transport: httpx.BaseTransport | None = None):
        self._client = httpx.Client(base_url=store_url, timeout=30, transport=transport)
        self._fetch_token = fetch_token
        self._token: str | None = None

    def search_patients(self, name: str, birthdate: str) -> list[dict]:
        """As Medplum's. Google's own name search also matches inside words, ignores hyphens and accents, and refuses
        a trailing comma, so this asks for the birthdate only and matches the name here."""
        _check_birthdate(birthdate)
        family = (name.split() or [name])[-1]
        bundle = self._get('Patient', {'birthdate': birthdate, '_count': BIRTHDATE_PAGE_SIZE})
        found = [_patient(r) for r in _resources(bundle, 'match') if _name_matches(r, family)]
        return sorted(found, key=lambda p: p['name'])[:PAGE_SIZE]

    def get_coverage(self, patient_id: str) -> list[dict]:
        """As Medplum's, oldest first: Google returns no fixed order."""
        return sorted(super().get_coverage(patient_id), key=lambda c: (c['start'] or '', c['end'] or '9999'))
