"""The six queries over the tiny world: scope rules, the clock, headers, spans of calls, threads and safe search."""
import pytest

from agents.revenue.queries import (Ctx, NotFound, accounts_in_scope, get_account, get_field_history, list_accounts,
                                    list_items, read_item, search)
from agents.revenue.tests.tiny_world import (ACME, ACME_DEAL, ACME_PLAN, ALICE, BOB, BOT, CAROL, CHAT_POST, CHAT_REPLY,
                                             CHIEF, DANA, ELI, FUTURE_EMAIL, FUTURE_MEETING, GLOBEX, GLOBEX_DEAL,
                                             GLOBEX_ORDER, HOOLI, INITECH, LONG_CALL, LONG_CALL_TURNS, MANAGER,
                                             PAST_MEETING, PLANTED_WORD, SDR, SHORT_CALL, SHORT_CALL_TURNS)

HEADER_KEYS = {'id', 'kind', 'at', 'title', 'turns', 'duration_ms'}


def ids(page: dict) -> list[str]:
    return [row['id'] for row in page['rows']]


# Scope

@pytest.mark.parametrize(('user', 'expected'), [
    (ALICE, {ACME, GLOBEX}),  # owner
    (CAROL, {INITECH}),  # account_team; her Hooli membership ended before now
    (MANAGER, {ACME, GLOBEX}),  # reports: accounts of Alice, who reports to her
    (SDR, {ACME}),  # sourced: the Acme pilot
    (CHIEF, None),  # all
    (BOT, set()),  # none
])
def test_each_scope_rule_gives_its_own_accounts(world, user, expected):
    mine = accounts_in_scope(Ctx(world, user), 'mine')
    assert mine is None if expected is None else mine == frozenset(expected)


def test_a_user_whose_role_has_no_roles_row_has_no_accounts(world):
    world.execute("INSERT INTO users (id, role, team_id) VALUES ('usr_queue', 'queue_user', NULL)")
    assert accounts_in_scope(Ctx(world, 'usr_queue'), 'mine') == frozenset()


@pytest.mark.parametrize(('user', 'expected'), [
    (ALICE, {ACME, GLOBEX}),  # east: Alice, the manager and the SDR own Acme and Globex
    (BOB, {INITECH, HOOLI}),  # west
    (MANAGER, {ACME, GLOBEX}),  # a reports role: team equals mine
    (BOT, set()),  # no team
])
def test_team_is_accounts_owned_by_the_askers_team(world, user, expected):
    assert accounts_in_scope(Ctx(world, user), 'team') == frozenset(expected)


def test_company_is_every_account(world):
    assert accounts_in_scope(Ctx(world, BOT), 'company') is None


def test_an_unknown_user_is_not_found(world):
    with pytest.raises(NotFound, match='usr_nobody'):
        accounts_in_scope(Ctx(world, 'usr_nobody'), 'mine')


# list_accounts

def test_list_accounts_mine_for_an_owner(world):
    page = list_accounts(Ctx(world, ALICE))
    assert ids(page) == [ACME, GLOBEX] and page['truncated'] is False
    assert page['rows'][0] == {'id': ACME, 'name': 'Acme Rockets', 'type': 'Prospect', 'industry': 'logistics',
                               'arr': 0.0, 'owner_id': ALICE}


def test_list_accounts_names_the_owners(world):
    page = list_accounts(Ctx(world, BOT), 'company')
    assert page['names'] == {ALICE: 'Alice Arden', BOB: 'Bob Brandt'}


def test_list_accounts_scope_none_asking_mine_is_an_empty_page(world):
    assert list_accounts(Ctx(world, BOT), 'mine') == {'rows': [], 'truncated': False}


def test_list_accounts_filters_by_name_and_type(world):
    ctx = Ctx(world, BOT)
    assert ids(list_accounts(ctx, 'company', name_contains='TECH')) == [INITECH]
    assert ids(list_accounts(ctx, 'company', type='Customer')) == [GLOBEX, HOOLI]
    assert ids(list_accounts(ctx, 'company', name_contains='100%_')) == []


def test_list_accounts_truncated_exactly_when_rows_were_cut(world):
    ctx = Ctx(world, CHIEF)
    assert list_accounts(ctx, 'mine', limit=3)['truncated'] is True
    assert len(list_accounts(ctx, 'mine', limit=3)['rows']) == 3
    assert list_accounts(ctx, 'mine', limit=4)['truncated'] is False


# get_account

def test_get_account_returns_the_account_its_contacts_and_opportunities(world):
    result = get_account(Ctx(world, BOB), ACME)
    assert set(result) == {'account', 'owner', 'team', 'contacts', 'opportunities', 'names'}
    assert result['account']['id'] == ACME
    assert result['account']['fields']['tech_stack'] == ['kafka', 'postgres']  # JSON text decoded
    assert 'customer_since' not in result['account']  # None dropped
    assert [contact['id'] for contact in result['contacts']] == [DANA, ELI]
    [deal] = result['opportunities']
    assert deal['id'] == ACME_DEAL and deal['fields']['products'] == ['gateway']
    assert deal['contact_roles'] == [{'id': 'cor_dana_acme', 'contact_id': DANA, 'fields': {'buying_role': 'champion'},
                                      'primary': 1, 'role': 'champion'}]


def test_get_account_names_the_owner_and_the_current_account_team(world):
    world.execute("INSERT INTO account_team (id, account_id, role, since, user_id) "
                  "VALUES ('atm_sdr_initech', ?, 'sdr', '2026-10-15', ?)", (INITECH, SDR))  # starts after now
    result = get_account(Ctx(world, ALICE), INITECH)
    assert result['owner'] == {'id': BOB, 'name': 'Bob Brandt', 'title': 'Account Executive'}
    assert result['team'] == [{'id': CAROL, 'name': 'Carol Chen', 'title': 'Account Manager',
                               'role': 'account_manager'}]
    assert get_account(Ctx(world, ALICE), HOOLI)['team'] == []  # Carol's membership ended before now


def test_get_account_names_people_it_refers_to_but_does_not_list(world):
    # The owner and the contacts are listed with their names; the deal's sourcer is only referred to by id.
    assert get_account(Ctx(world, ALICE), ACME)['names'] == {SDR: 'Sam Diaz'}


def test_get_account_hides_a_contact_not_yet_available(world):
    world.execute("INSERT INTO contacts (id, account_id, name, available_at) "
                  "VALUES ('con_later', ?, 'Later Person', '2026-10-01T09:00:00-07:00')", (ACME,))
    assert 'con_later' not in [contact['id'] for contact in get_account(Ctx(world, ALICE), ACME)['contacts']]


def test_get_account_unknown_is_not_found(world):
    with pytest.raises(NotFound, match='acc_nope'):
        get_account(Ctx(world, ALICE), 'acc_nope')


# get_field_history

def test_field_history_in_time_order_decoded_and_hiding_the_future(world):
    page = get_field_history(Ctx(world, ALICE), ACME_DEAL)
    assert ids(page) == ['fh_acme_1', 'fh_acme_2', 'fh_acme_3', 'fh_acme_4', 'fh_acme_5']  # fh_acme_6 is after now
    assert page['rows'][0] == {'id': 'fh_acme_1', 'changed_at': '2026-06-01T09:00:00-07:00', 'field': 'stage',
                               'new_value': 'discovery'}
    assert (page['rows'][2]['old_value'], page['rows'][2]['new_value']) == (10.0, 40.0)


def test_field_history_truncated_exactly_when_rows_were_cut(world):
    ctx = Ctx(world, ALICE)
    assert get_field_history(ctx, ACME_DEAL, limit=4)['truncated'] is True
    assert get_field_history(ctx, ACME_DEAL, limit=5)['truncated'] is False


# list_items

def test_list_items_headers_newest_first_across_every_kind_but_activity(world):
    page = list_items(Ctx(world, ALICE), ACME)
    # Ties on time (the call and its meeting) fall back to id order. Activities are CRM logs of these same emails
    # and meetings, so they come only when asked for.
    assert ids(page) == [LONG_CALL, PAST_MEETING, CHAT_POST, 'msg_acme_3', 'msg_acme_2', 'msg_acme_1', ACME_PLAN]
    assert all(set(row) <= HEADER_KEYS and {'id', 'kind', 'at', 'title'} <= set(row) for row in page['rows'])
    call = page['rows'][0]
    assert call == {'id': LONG_CALL, 'kind': 'call', 'at': '2026-09-20T10:00:00-07:00',
                    'title': 'Acme Rockets: pilot review', 'turns': LONG_CALL_TURNS, 'duration_ms': 3_000_000}


def test_list_items_hides_the_future_but_shows_a_scheduled_meeting(world):
    page = list_items(Ctx(world, ALICE), INITECH)
    assert ids(page) == [FUTURE_MEETING, 'msg_initech_1']  # the later email and the later activity are hidden


def test_list_items_hides_a_meeting_until_it_is_available(world):
    assert FUTURE_MEETING not in ids(list_items(Ctx(world, ALICE, now='2026-08-15T00:00:00-07:00'), INITECH))


def test_list_items_compares_times_across_utc_offsets(world):
    # 10:00 at -07:00 is 17:00 UTC; as raw strings both of these would sort after it.
    assert LONG_CALL in ids(list_items(Ctx(world, ALICE, now='2026-09-20T17:00:00Z'), ACME, kinds=['call']))
    assert LONG_CALL not in ids(list_items(Ctx(world, ALICE, now='2026-09-20T16:59:59Z'), ACME, kinds=['call']))


def test_list_items_filters_by_kind_and_since(world):
    ctx = Ctx(world, ALICE)
    assert ids(list_items(ctx, ACME, kinds=['email', 'document'])) == ['msg_acme_3', 'msg_acme_2', 'msg_acme_1',
                                                                       ACME_PLAN]
    assert ids(list_items(ctx, ACME, since='2026-09-12')) == [LONG_CALL, PAST_MEETING, CHAT_POST, 'msg_acme_3']
    assert ids(list_items(ctx, GLOBEX)) == [GLOBEX_ORDER]  # tied by the document's own account_id
    assert ids(list_items(ctx, ACME, kinds=['activity'])) == ['act_acme_email']


def test_list_items_truncated_exactly_when_rows_were_cut(world):
    ctx = Ctx(world, ALICE)
    assert list_items(ctx, ACME, limit=6) == {'rows': list_items(ctx, ACME)['rows'][:6], 'truncated': True}
    assert list_items(ctx, ACME, limit=7)['truncated'] is False


def test_list_items_rejects_bad_input(world):
    ctx = Ctx(world, ALICE)
    with pytest.raises(NotFound, match='acc_nope'):
        list_items(ctx, 'acc_nope')
    with pytest.raises(ValueError, match='kind'):
        list_items(ctx, ACME, kinds=['fax'])
    with pytest.raises(ValueError, match='since'):
        list_items(ctx, ACME, since='last week')


# read_item

def test_read_item_a_call_with_no_bounds_returns_sixty_turns_and_says_it_was_cut(world):
    result = read_item(Ctx(world, ALICE), LONG_CALL)
    assert (result['from_turn'], result['to_turn'], result['total_turns'], result['truncated']) == (0, 59, 300, True)
    assert [turn['idx'] for turn in result['turns']] == list(range(60))


def test_read_item_a_span_of_turns(world):
    result = read_item(Ctx(world, ALICE), LONG_CALL, 250, 255)
    assert [turn['idx'] for turn in result['turns']] == [250, 251, 252, 253, 254, 255]
    assert result['truncated'] is False and PLANTED_WORD in result['turns'][0]['text']
    assert result['turns'][1] == {'idx': 251, 'speaker': 'Dana Reyes', 'text': 'Point 251: we went through the agenda.'}
    assert {speaker['id'] for speaker in result['speakers']} == {ALICE, DANA}


def test_read_item_a_short_call_whole(world):
    result = read_item(Ctx(world, ALICE), SHORT_CALL)
    assert (len(result['turns']), result['total_turns'], result['truncated']) == (SHORT_CALL_TURNS, 12, False)


def test_read_item_rejects_bad_turn_bounds(world):
    ctx = Ctx(world, ALICE)
    for bounds in ((-1, None), (10, 5), (300, None)):
        with pytest.raises(ValueError, match='turn'):
            read_item(ctx, LONG_CALL, *bounds)


def test_read_item_an_email_returns_its_thread_oldest_first(world):
    result = read_item(Ctx(world, ALICE), 'msg_acme_2')
    assert [email['id'] for email in result['emails']] == ['msg_acme_1', 'msg_acme_2', 'msg_acme_3']
    assert result['emails'][1]['to_ids'] == [ALICE] and 'cc_ids' not in result['emails'][1]


def test_the_email_after_now_never_appears(world):
    ctx = Ctx(world, ALICE)
    assert [email['id'] for email in read_item(ctx, 'msg_initech_1')['emails']] == ['msg_initech_1']
    with pytest.raises(NotFound, match=FUTURE_EMAIL):
        read_item(ctx, FUTURE_EMAIL)
    assert FUTURE_EMAIL not in ids(list_items(ctx, INITECH, kinds=['email']))
    assert FUTURE_EMAIL not in ids(search(ctx, 'October works'))


@pytest.mark.parametrize(('item_id', 'key', 'value'), [
    (ACME_PLAN, 'title', 'Acme Rockets - account history'),
    (PAST_MEETING, 'attendee_ids', [ALICE, DANA]),
    (CHAT_POST, 'room_id', 'chn_deals'),
    ('act_acme_email', 'fields', {'source_item_id': 'msg_acme_1'}),
])
def test_read_item_picks_the_table_from_the_prefix(world, item_id, key, value):
    result = read_item(Ctx(world, ALICE), item_id)
    assert result['id'] == item_id and result[key] == value


@pytest.mark.parametrize(('item_id', 'names'), [
    ('msg_acme_2', {ALICE: 'Alice Arden', DANA: 'Dana Reyes'}),  # senders and recipients of the thread
    (PAST_MEETING, {ALICE: 'Alice Arden', DANA: 'Dana Reyes'}),  # organiser and attendees
    (CHAT_POST, {ALICE: 'Alice Arden'}),
    ('act_acme_email', {ALICE: 'Alice Arden'}),
])
def test_read_item_names_the_people_it_refers_to(world, item_id, names):
    assert read_item(Ctx(world, BOB), item_id)['names'] == names


def test_read_item_a_call_needs_no_names_its_speakers_carry_them(world):
    assert 'names' not in read_item(Ctx(world, BOB), LONG_CALL)


@pytest.mark.parametrize('item_id', ['call_nope', 'zzz_1', 'nothing', 'act_initech_meeting'])
def test_read_item_unknown_hidden_or_unprefixed_is_not_found(world, item_id):
    with pytest.raises(NotFound):
        read_item(Ctx(world, ALICE), item_id)


# search

def test_search_finds_the_planted_word_in_its_chunk(world):
    page = search(Ctx(world, ALICE), f'where is the {PLANTED_WORD} rollout?')
    top = page['rows'][0]
    assert (top['id'], top['kind'], top['part'], top['account_ids']) == (LONG_CALL, 'call', '240-259', [ACME])
    assert PLANTED_WORD in top['snippet'] and len(top['snippet']) <= 300
    assert all('id' in row for row in page['rows'])


@pytest.mark.parametrize('need', ['"', 'AND', '-', ':', 'quasar AND -', 'NEAR(quasar', '*', '"quasar', 'a:b', '',
                                  '()', '^quasar', 'OR OR', '_'])
def test_search_with_fts_operators_or_punctuation_never_raises(world, need):
    page = search(Ctx(world, ALICE), need)
    assert isinstance(page['rows'], list)


def test_search_filters_by_account_and_kind(world):
    ctx = Ctx(world, ALICE)
    assert {row['id'] for row in search(ctx, 'gateway', account_id=GLOBEX)['rows']} == {GLOBEX_ORDER}
    assert {row['kind'] for row in search(ctx, 'pilot', kinds=['email'])['rows']} == {'email'}
    assert search(ctx, 'pilot', kinds=['meeting'])['rows'] == []


def test_search_returns_chat_without_an_account_unless_one_is_asked_for(world):
    ctx = Ctx(world, ALICE)
    reply = next(row for row in search(ctx, 'security lead')['rows'] if row['id'] == CHAT_REPLY)
    assert 'account_ids' not in reply and 'part' not in reply
    assert CHAT_REPLY not in ids(search(ctx, 'security lead', account_id=ACME))


def test_search_truncated_exactly_when_rows_were_cut(world):
    ctx = Ctx(world, ALICE)
    total = len(search(ctx, 'pilot', limit=200)['rows'])
    assert total > 2
    assert search(ctx, 'pilot', limit=total - 1)['truncated'] is True
    assert search(ctx, 'pilot', limit=total)['truncated'] is False


# limits

@pytest.mark.parametrize('limit', [0, 201])
def test_a_limit_out_of_range_raises(world, limit):
    ctx = Ctx(world, ALICE)
    for call in (lambda: list_accounts(ctx, limit=limit), lambda: get_field_history(ctx, ACME_DEAL, limit=limit),
                 lambda: list_items(ctx, ACME, limit=limit), lambda: search(ctx, 'pilot', limit=limit)):
        with pytest.raises(ValueError, match='limit'):
            call()


def test_no_visibility_wall(world):
    ctx = Ctx(world, BOT)  # scope none, yet reads any account
    assert get_account(ctx, GLOBEX)['opportunities'][0]['id'] == GLOBEX_DEAL
    assert ids(list_items(ctx, GLOBEX)) == [GLOBEX_ORDER]


# Review fixes.

def test_mine_by_account_team_leaves_out_a_membership_that_starts_after_now(world):
    world.execute("INSERT INTO account_team (id, account_id, role, since, user_id) "
                  "VALUES ('at_future', ?, 'Account Manager', '2026-10-15', ?)", (ACME, CAROL))
    assert ACME not in accounts_in_scope(Ctx(world, CAROL), 'mine')


def test_since_with_an_offset_sqlite_cannot_read_still_filters(world):
    # An offset with seconds parses in Python but not in SQLite's julianday, which would silently match nothing.
    assert ids(list_items(Ctx(world, ALICE), ACME, since='2026-09-12T00:00:00+05:30:15')) == \
        ids(list_items(Ctx(world, ALICE), ACME, since='2026-09-12T00:00:00+05:30'))
