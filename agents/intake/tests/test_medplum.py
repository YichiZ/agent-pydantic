import httpx
import pytest

from agents.intake.medplum import ENV_VARS, GoogleFhir, Medplum, MedplumError, dotenv_settings, metadata_token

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


STORE = 'https://healthcare.test/v1/fhirStores/s/fhir'


def google(*responses, tokens=('g1', 'g2')):
    server, supply = Server(*responses), iter(tokens)
    return server, GoogleFhir(STORE, lambda: next(supply), transport=httpx.MockTransport(server))


def found_by(name, *patients):
    _, client = google(httpx.Response(200, json=bundle(*patients)))
    with client:
        return [p['id'] for p in client.search_patients(name, '1980-04-02')]


def test_google_searches_by_birthdate_and_sorts():
    server, client = google(httpx.Response(200, json=bundle(patient(1, given=('Zoe',)), patient(2, given=('Ann',)))))
    with client:
        results = client.search_patients('Garcia', '1980-04-02')
    assert [p['name'] for p in results] == ['Ann Garcia', 'Zoe Garcia']
    [request] = server.requests
    assert str(request.url) == f'{STORE}/Patient?birthdate=1980-04-02&_count=100'
    assert request.headers['authorization'] == 'Bearer g1'


@pytest.mark.parametrize('name, found', [
    ("Deandre O'Connell", True), ('CONNELL', True), ('Conn', True), ('Deandre,', True), ('Mr.', True),
    ('OConnell', False), ('onnell', False), ('O-Connell', False), ('Jr.', False), ("O'Connéll", False), ('-', False),
])
def test_google_matches_names_as_medplum_does(name, found):
    oconnell = patient(1, given=('Deandre',), family="O'Connell")
    oconnell = {**oconnell, 'name': [{**oconnell['name'][0], 'prefix': ['Mr.']}]}
    assert found_by(name, oconnell) == (['p1'] if found else [])


def test_google_matches_the_maiden_name_but_not_both_names_joined():
    friesen = patient(1, name=[{'given': ['Alexandra'], 'family': 'Friesen'}, {'given': ['Alexandra'], 'family': 'Sipes'}])
    assert found_by('Alexandra Sipes', friesen) == ['p1']
    assert found_by('Alexandra Sipes-Friesen', friesen) == []


@pytest.mark.parametrize('birthdate, message', [
    ('1985', '400 Invalid date value: 1985'),
    ('1985-05', '400 Invalid date value: 1985-05'),
    ('05/28/1985', '400 Invalid format for date search parameter: 05/28/1985'),
    ('1985-02-30', '400 Invalid format for date search parameter: 1985-02-30'),
    ('19850528', '400 Invalid format for date search parameter: 19850528'),
])
def test_google_refuses_the_birthdates_medplum_refuses(birthdate, message):
    _, client = google()
    with client, pytest.raises(MedplumError) as err:
        client.search_patients('Rogahn', birthdate)
    assert str(err.value) == message


def test_google_coverage_is_oldest_first():
    coverages = [{'resourceType': 'Coverage', 'id': i, 'period': {'start': start}}
                 for i, start in (('new', '2020-01-01'), ('old', '1999-01-01'))]
    server, client = google(httpx.Response(200, json=bundle(*coverages)))
    with client:
        assert [c['id'] for c in client.get_coverage('p1')] == ['old', 'new']
    assert server.requests[0].url.path.endswith('/fhir/Coverage')


def test_google_refreshes_its_token_and_reports_errors():
    outcome = {'resourceType': 'OperationOutcome', 'issue': [{'diagnostics': 'store not found'}]}
    server, client = google(httpx.Response(401, json={}), httpx.Response(404, json=outcome))
    with client, pytest.raises(MedplumError, match='^404 store not found$'):
        client.get_coverage('p1')
    assert [r.headers['authorization'] for r in server.requests] == ['Bearer g1', 'Bearer g2']


def test_from_env_picks_google_without_medplum_settings(monkeypatch):
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('GOOGLE_FHIR_STORE', STORE)
    with Medplum.from_env() as client:
        assert isinstance(client, GoogleFhir)


def test_metadata_token_asks_the_metadata_server(monkeypatch):
    def get(url, headers, timeout):
        assert url.startswith('http://metadata.google.internal/') and headers == {'Metadata-Flavor': 'Google'}
        return httpx.Response(200, json={'access_token': 'sa'})

    monkeypatch.setattr('agents.intake.medplum.httpx.get', get)
    assert metadata_token() == 'sa'
    monkeypatch.setattr('agents.intake.medplum.httpx.get', lambda *a, **k: httpx.Response(404, text='no account'))
    with pytest.raises(MedplumError, match='404 no account'):
        metadata_token()
