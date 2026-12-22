import httpx
import pytest

from agents.intake.medplum import Medplum, MedplumError, dotenv_settings

BASE = 'http://medplum.test/'


def patient(i, given=('Maria', 'Elena'), family='Garcia', **extra):
    return {'resourceType': 'Patient', 'id': f'p{i}', 'name': [{'given': list(given), 'family': family}],
            'birthDate': '1980-04-02', **extra}


def bundle(*resources, included=()):
    entries = [{'resource': r, 'search': {'mode': 'match'}} for r in resources]
    entries += [{'resource': r, 'search': {'mode': 'include'}} for r in included]
    return {'resourceType': 'Bundle', 'type': 'searchset', 'entry': entries}


class Server:
    """MockTransport handler: serves tokens and canned FHIR responses, recording every request."""

    def __init__(self, *fhir_responses):
        self.fhir_responses = list(fhir_responses)
        self.requests = []
        self.tokens = 0

    def __call__(self, request):
        self.requests.append(request)
        if request.url.path == '/oauth2/token':
            self.tokens += 1
            return httpx.Response(200, json={'access_token': f'tok{self.tokens}', 'expires_in': 3600})
        return self.fhir_responses.pop(0)

    def client(self):
        return Medplum(BASE, 'cid', 'secret', transport=httpx.MockTransport(self))

    def fhir_requests(self):
        return [r for r in self.requests if r.url.path.startswith('/fhir/R4/')]


def test_search_patients_shapes_results():
    server = Server(httpx.Response(200, json=bundle(
        patient(1),
        patient(2, given=('Mario',), deceasedDateTime='2020-01-01'),
        patient(3, deceasedBoolean=True),
        patient(4, deceasedBoolean=False),
    )))
    with server.client() as medplum:
        results = medplum.search_patients('Maria Elena Garcia', '1980-04-02')
    assert results == [
        {'id': 'p1', 'name': 'Maria Elena Garcia', 'birthdate': '1980-04-02', 'deceased': False},
        {'id': 'p2', 'name': 'Mario Garcia', 'birthdate': '1980-04-02', 'deceased': True},
        {'id': 'p3', 'name': 'Maria Elena Garcia', 'birthdate': '1980-04-02', 'deceased': True},
        {'id': 'p4', 'name': 'Maria Elena Garcia', 'birthdate': '1980-04-02', 'deceased': False},
    ]
    [request] = server.fhir_requests()
    assert request.url.path == '/fhir/R4/Patient'
    assert dict(request.url.params) == {'name': 'Garcia', 'birthdate': '1980-04-02', '_count': '10'}
    assert request.headers['authorization'] == 'Bearer tok1'
    token_request = server.requests[0]
    assert token_request.method == 'POST'
    assert dict(httpx.QueryParams(token_request.content.decode())) == {
        'grant_type': 'client_credentials', 'client_id': 'cid', 'client_secret': 'secret'}


def test_search_patients_caps_results():
    server = Server(httpx.Response(200, json=bundle(*[patient(i) for i in range(15)])))
    with server.client() as medplum:
        results = medplum.search_patients('Garcia', '1980-04-02')
    assert len(results) == 10
    assert server.fhir_requests()[0].url.params['_count'] == '10'


def test_search_patients_no_hits():
    server = Server(httpx.Response(200, json={'resourceType': 'Bundle', 'type': 'searchset'}))
    with server.client() as medplum:
        assert medplum.search_patients('Nobody', '1980-04-02') == []


def test_get_coverage_reads_payer_from_include():
    coverages = [
        {'resourceType': 'Coverage', 'id': 'c1', 'status': 'active', 'subscriberId': 'AET212644445',
         'beneficiary': {'reference': 'Patient/p1'},
         'payor': [{'reference': 'Organization/o1', 'display': 'Aetna display'}],
         'period': {'start': '2020-01-01'}},
        {'resourceType': 'Coverage', 'id': 'c2', 'status': 'cancelled', 'subscriberId': 'UHC1',
         'beneficiary': {'reference': 'Patient/p1'},
         'payor': [{'reference': 'Organization/o9', 'display': 'UnitedHealthcare'}],
         'period': {'start': '2015-01-01', 'end': '2019-12-31'}},
    ]
    org = {'resourceType': 'Organization', 'id': 'o1', 'name': 'Aetna'}
    server = Server(httpx.Response(200, json=bundle(*coverages, included=[org])))
    with server.client() as medplum:
        results = medplum.get_coverage('p1')
    assert results == [
        {'id': 'c1', 'payer': 'Aetna', 'member_id': 'AET212644445', 'status': 'active',
         'start': '2020-01-01', 'end': None},
        {'id': 'c2', 'payer': 'UnitedHealthcare', 'member_id': 'UHC1', 'status': 'cancelled',
         'start': '2015-01-01', 'end': '2019-12-31'},
    ]
    [request] = server.fhir_requests()
    assert request.url.path == '/fhir/R4/Coverage'
    assert dict(request.url.params) == {
        'beneficiary': 'Patient/p1', '_include': 'Coverage:payor', '_count': '100'}


def test_refreshes_token_on_401():
    server = Server(httpx.Response(401, json={}), httpx.Response(200, json=bundle(patient(1))))
    with server.client() as medplum:
        results = medplum.search_patients('Garcia', '1980-04-02')
    assert [r['id'] for r in results] == ['p1']
    assert server.tokens == 2
    first, second = server.fhir_requests()
    assert first.headers['authorization'] == 'Bearer tok1'
    assert second.headers['authorization'] == 'Bearer tok2'


def test_token_reused_across_calls():
    server = Server(httpx.Response(200, json=bundle()), httpx.Response(200, json=bundle()))
    with server.client() as medplum:
        medplum.search_patients('Garcia', '1980-04-02')
        medplum.get_coverage('p1')
    assert server.tokens == 1


def test_second_401_raises():
    server = Server(httpx.Response(401, text='nope'), httpx.Response(401, text='nope'))
    with server.client() as medplum, pytest.raises(MedplumError, match='401'):
        medplum.get_coverage('p1')


def test_other_errors_raise_medplum_error():
    outcome = {'resourceType': 'OperationOutcome',
               'issue': [{'severity': 'error', 'code': 'invalid', 'details': {'text': 'Unknown search parameter'}}]}
    server = Server(httpx.Response(400, json=outcome))
    with server.client() as medplum, pytest.raises(MedplumError) as err:
        medplum.search_patients('Garcia', '1980-04-02')
    assert str(err.value) == '400 Unknown search parameter'

    outcome = {'resourceType': 'OperationOutcome', 'issue': [{'diagnostics': 'boom', 'details': {'text': 'x'}}]}
    server = Server(httpx.Response(500, json=outcome))
    with server.client() as medplum, pytest.raises(MedplumError, match='^500 boom$'):
        medplum.get_coverage('p1')

    server = Server(httpx.Response(502, text='Bad Gateway' * 50))
    with server.client() as medplum, pytest.raises(MedplumError) as err:
        medplum.get_coverage('p1')
    assert str(err.value) == '502 ' + ('Bad Gateway' * 50)[:200]


def test_token_failure_raises_medplum_error():
    def handler(request):
        return httpx.Response(401, json={'error': 'invalid_client'})

    with Medplum(BASE, 'cid', 'bad', transport=httpx.MockTransport(handler)) as medplum:
        with pytest.raises(MedplumError, match='^401 '):
            medplum.get_coverage('p1')


def test_from_env_names_missing_variable(monkeypatch):
    monkeypatch.setenv('MEDPLUM_BASE_URL', BASE)
    monkeypatch.setenv('MEDPLUM_CLIENT_ID', 'cid')
    monkeypatch.delenv('MEDPLUM_CLIENT_SECRET', raising=False)
    with pytest.raises(RuntimeError, match='MEDPLUM_CLIENT_SECRET'):
        Medplum.from_env()
    monkeypatch.setenv('MEDPLUM_CLIENT_SECRET', 'secret')
    Medplum.from_env().close()


def test_dotenv_settings_takes_only_what_intake_needs(tmp_path, monkeypatch):
    env = tmp_path / '.env'
    env.write_text('MEDPLUM_BASE_URL=http://ehr\nLOGFIRE_TOKEN=t\nDATABASE_URL=postgresql://db\n'
                   'OPENAI_API_KEY=paid\nMEDPLUM_CLIENT_ID=from-file\n')
    monkeypatch.setattr('agents.intake.medplum.find_dotenv', lambda: str(env))
    for name in ('MEDPLUM_BASE_URL', 'LOGFIRE_TOKEN', 'DATABASE_URL'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('MEDPLUM_CLIENT_ID', 'already-set')

    assert dotenv_settings() == {
        'MEDPLUM_BASE_URL': 'http://ehr', 'LOGFIRE_TOKEN': 't', 'DATABASE_URL': 'postgresql://db'}
