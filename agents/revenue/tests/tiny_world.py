"""A tiny invented sales world with the same tables and column names as SalesWorlds, for offline tests.

Every name, id and line of text here is made up. `TABLES` maps each world table to its rows; columns a row does not
set are None, as in the real data. Named ids are exported so tests read clearly.
"""
import json
from typing import Any

COLUMNS: dict[str, tuple[str, ...]] = {
    'users': ('id', 'active', 'company_id', 'email', 'manager_id', 'name', 'role', 'since', 'team_id', 'title', 'until',
              'license'),
    'teams': ('id', 'duplicate_of', 'fields'),
    'roles': ('id', 'duplicate_of', 'fields'),
    'accounts': ('id', 'arr', 'company_id', 'customer_since', 'duplicate_of', 'fields', 'industry', 'name', 'owner_id',
                 'type'),
    'contacts': ('id', 'account_id', 'duplicate_of', 'email', 'fields', 'name', 'role', 'side', 'title',
                 'available_at'),
    'opportunities': ('id', 'account_id', 'amount', 'close_date', 'closed_at', 'created_at', 'duplicate_of', 'fields',
                      'forecast_category', 'is_closed', 'name', 'owner_id', 'probability', 'sourced_by_id', 'stage',
                      'type'),
    'contact_roles': ('id', 'contact_id', 'duplicate_of', 'fields', 'opportunity_id', 'primary', 'role',
                      'available_at'),
    'account_team': ('id', 'account_id', 'opportunity_id', 'role', 'since', 'until', 'user_id'),
    'activities': ('id', 'account_id', 'duplicate_of', 'external', 'fields', 'kind', 'occurred_at', 'opportunity_id',
                   'user_id'),
    'tasks': ('id', 'account_id', 'assignee_id', 'due_date', 'duplicate_of', 'fields', 'opportunity_id', 'status',
              'text'),
    'field_history': ('id', 'changed_at', 'field', 'new_value', 'old_value', 'record_id'),
    'calendar': ('id', 'calendar_id', 'attendee_emails', 'attendee_ids', 'confirmation', 'declined_ids', 'end',
                 'invitee_ids', 'invitee_responses', 'organiser_id', 'purpose', 'series_id', 'start', 'state',
                 'tentative', 'time_zone', 'title', 'available_at'),
    'calls': ('id', 'duration_ms', 'meeting_id', 'recorded_at', 'recorder', 'turns'),
    'emails': ('id', 'mailbox_id', 'cc_ids', 'headers', 'in_reply_to', 'quoted_blocks', 'sender_id', 'sent_at',
               'subject', 'text', 'thread_id', 'to_ids'),
    'chat': ('id', 'room_id', 'sender_id', 'sent_at', 'text', 'thread_id', 'customer_visible'),
    'documents': ('id', 'account_id', 'fields', 'filed_at', 'kind', 'signed_at', 'start_date', 'text', 'title'),
    'links': ('id', 'basis', 'item_id', 'subject_id'),
}

COMPANY = 'org_tiny'
TEAM_EAST, TEAM_WEST = 'team_east', 'team_west'
ALICE, BOB, CAROL = 'usr_alice', 'usr_bob', 'usr_carol'  # two account executives, one account manager
MANAGER, SDR, CHIEF, BOT = 'usr_manager', 'usr_sdr', 'usr_chief', 'usr_bot'
ACME, GLOBEX, INITECH, HOOLI = 'acc_acme', 'acc_globex', 'acc_initech', 'acc_hooli'  # Alice: Acme, Globex
ACME_DEAL, GLOBEX_DEAL, INITECH_DEAL = 'opp_acme_pilot', 'opp_globex_renewal', 'opp_initech_new'  # Globex closed
DANA, ELI, FAY, GUS = 'con_dana', 'con_eli', 'con_fay', 'con_gus'
PAST_MEETING, FUTURE_MEETING = 'mtg_acme_review', 'mtg_initech_kickoff'
LONG_CALL, SHORT_CALL = 'call_acme_review', 'call_unlinked'  # the short call has no link at all
LONG_CALL_TURNS, SHORT_CALL_TURNS = 300, 12
PLANTED_WORD, PLANTED_TURN = 'quasar', 250
ACME_THREAD, INITECH_THREAD = 'thr_acme', 'thr_initech'
FUTURE_EMAIL = 'msg_initech_2'  # sent after NOW
ACME_PLAN, GLOBEX_ORDER = 'doc_acme_plan', 'doc_globex_order'  # the order form is tied to Globex by account_id only
CHAT_POST, CHAT_REPLY = 'cht_acme_post', 'cht_acme_reply'


def _rows(table: str, *rows: dict[str, Any]) -> list[dict[str, Any]]:
    """Each row with every column of the table, unset ones None; an unknown column is a mistake in this file."""
    columns = COLUMNS[table]
    unknown = {key for row in rows for key in row} - set(columns)
    if unknown:
        raise ValueError(f'{table}: unknown columns {sorted(unknown)}')
    return [{column: row.get(column) for column in columns} for row in rows]


def _user(user_id: str, name: str, role: str, title: str, team_id: str | None,
          manager_id: str | None) -> dict[str, Any]:
    email = f'{user_id.removeprefix("usr_")}@tiny.example'
    return {'id': user_id, 'active': True, 'company_id': COMPANY, 'email': email, 'manager_id': manager_id,
            'name': name, 'role': role, 'since': '2024-01-02', 'team_id': team_id, 'title': title}


def _role(code: str, scope_rule: str, title: str) -> dict[str, Any]:
    return {'id': f'role_{code}', 'fields': {'code': code, 'scope_rule': scope_rule, 'title': title}}


def _turns(count: int, speakers: tuple[tuple[str, str], tuple[str, str]]) -> list[dict[str, Any]]:
    """`count` alternating turns, 10 seconds apart; turn PLANTED_TURN of a long call holds PLANTED_WORD."""
    def text(index: int) -> str:
        extra = f' The {PLANTED_WORD} rollout needs sign-off.' if index == PLANTED_TURN else ''
        return f'Point {index}: we went through the agenda.{extra}'
    return [{'end_ms': index * 10_000 + 9_000, 'index': index, 'internal': False, 'speaker_id': speakers[index % 2][0],
             'speaker_label': speakers[index % 2][1], 'start_ms': index * 10_000, 'text': text(index)}
            for index in range(count)]


def _email(email_id: str, thread: str, sender: str, to: str, sent_at: str, subject: str, text: str,
           in_reply_to: str | None = None) -> dict[str, Any]:
    return {'id': email_id, 'mailbox_id': sender if sender.startswith('usr_') else to, 'cc_ids': [], 'headers': [],
            'in_reply_to': in_reply_to, 'quoted_blocks': [], 'sender_id': sender, 'sent_at': sent_at,
            'subject': subject, 'text': text, 'thread_id': thread, 'to_ids': [to]}


def _change(index: int, changed_at: str, field: str, old: Any, new: Any) -> dict[str, Any]:
    """A field-history row; values are JSON text, as in the real data."""
    return {'id': f'fh_acme_{index}', 'changed_at': changed_at, 'field': field, 'record_id': ACME_DEAL,
            'old_value': None if old is None else json.dumps(old), 'new_value': json.dumps(new)}


def _link(item_id: str, subject_id: str) -> dict[str, Any]:
    return {'id': f'lnk_{item_id}_{subject_id}', 'basis': 'logged_to_crm', 'item_id': item_id,
            'subject_id': subject_id}


TABLES: dict[str, list[dict[str, Any]]] = {
    'users': _rows(
        'users',
        _user(ALICE, 'Alice Arden', 'account_executive', 'Senior Account Executive', TEAM_EAST, MANAGER),
        _user(BOB, 'Bob Brandt', 'account_executive', 'Account Executive', TEAM_WEST, CHIEF),
        _user(CAROL, 'Carol Chen', 'account_manager', 'Account Manager', TEAM_WEST, CHIEF),
        _user(MANAGER, 'Mia Moss', 'sales_manager', 'Sales Manager, East', TEAM_EAST, CHIEF),
        _user(SDR, 'Sam Diaz', 'sdr', 'Sales Development Representative', TEAM_EAST, CHIEF),
        _user(CHIEF, 'Cy Hale', 'cro', 'Chief Revenue Officer', TEAM_WEST, None),
        _user(BOT, 'Sync Bot', 'integration_user', 'Integration User', None, None),
    ),
    'teams': _rows(
        'teams',
        {'id': TEAM_EAST, 'fields': {'label': 'East team', 'manager_id': MANAGER}},
        {'id': TEAM_WEST, 'fields': {'label': 'West team', 'manager_id': CHIEF}},
    ),
    'roles': _rows(
        'roles',
        _role('account_executive', 'owner', 'Account Executive'),
        _role('account_manager', 'account_team', 'Account Manager'),
        _role('sales_manager', 'reports', 'Sales Manager'),
        _role('sdr', 'sourced', 'Sales Development Representative'),
        _role('cro', 'all', 'Chief Revenue Officer'),
        _role('integration_user', 'none', 'Integration User'),
    ),
    'accounts': _rows(
        'accounts',
        {'id': ACME, 'arr': 0.0, 'company_id': COMPANY, 'fields': {'region': 'east', 'segment': 'commercial',
         'tech_stack': ['kafka', 'postgres']}, 'industry': 'logistics', 'name': 'Acme Rockets', 'owner_id': ALICE,
         'type': 'Prospect'},
        {'id': GLOBEX, 'arr': 120000.0, 'company_id': COMPANY, 'customer_since': '2025-03-01',
         'fields': {'region': 'east', 'segment': 'enterprise'}, 'industry': 'freight', 'name': 'Globex Freight',
         'owner_id': ALICE, 'type': 'Customer'},
        {'id': INITECH, 'arr': 0.0, 'company_id': COMPANY, 'fields': {'region': 'west', 'segment': 'commercial'},
         'industry': 'software', 'name': 'Initech Labs', 'owner_id': BOB, 'type': 'Prospect'},
        {'id': HOOLI, 'arr': 45000.0, 'company_id': COMPANY, 'customer_since': '2024-11-15',
         'fields': {'region': 'west', 'segment': 'commercial'}, 'industry': 'health', 'name': 'Hooli Health',
         'owner_id': BOB, 'type': 'Customer'},
    ),
    'contacts': _rows(
        'contacts',
        {'id': DANA, 'account_id': ACME, 'email': 'dana@acme.example', 'fields': {'seniority': 4, 'active': True},
         'name': 'Dana Reyes', 'role': 'vp_engineering', 'side': 'buyer', 'title': 'VP Engineering'},
        {'id': ELI, 'account_id': ACME, 'email': 'eli@acme.example', 'fields': {'seniority': 2, 'active': True},
         'name': 'Eli Novak', 'role': 'platform_lead', 'side': 'buyer', 'title': 'Platform Lead'},
        {'id': FAY, 'account_id': INITECH, 'email': 'fay@initech.example', 'fields': {'seniority': 3, 'active': True},
         'name': 'Fay Okafor', 'role': 'cto', 'side': 'buyer', 'title': 'CTO'},
        {'id': GUS, 'account_id': GLOBEX, 'email': 'gus@globex.example', 'fields': {'seniority': 3, 'active': True},
         'name': 'Gus Lind', 'role': 'it_director', 'side': 'buyer', 'title': 'IT Director'},
    ),
    'opportunities': _rows(
        'opportunities',
        {'id': ACME_DEAL, 'account_id': ACME, 'amount': 60000.0, 'close_date': '2026-11-30',
         'created_at': '2026-06-01', 'fields': {'next_step': 'Security review', 'products': ['gateway']},
         'forecast_category': 'Pipeline', 'is_closed': False, 'name': 'Acme Rockets - Pilot', 'owner_id': ALICE,
         'probability': 40.0, 'sourced_by_id': SDR, 'stage': 'evaluation', 'type': 'new_business'},
        {'id': GLOBEX_DEAL, 'account_id': GLOBEX, 'amount': 120000.0, 'close_date': '2026-03-01',
         'closed_at': '2026-02-27', 'created_at': '2025-12-01', 'fields': {'products': ['gateway', 'trace']},
         'forecast_category': 'Closed', 'is_closed': True, 'name': 'Globex Freight - Renewal', 'owner_id': ALICE,
         'probability': 100.0, 'stage': 'closed_won', 'type': 'renewal'},
        {'id': INITECH_DEAL, 'account_id': INITECH, 'amount': 30000.0, 'close_date': '2026-12-15',
         'created_at': '2026-08-20', 'fields': {'next_step': 'Kickoff'}, 'forecast_category': 'Pipeline',
         'is_closed': False, 'name': 'Initech Labs - New business', 'owner_id': BOB, 'probability': 10.0,
         'stage': 'discovery', 'type': 'new_business'},
    ),
    'contact_roles': _rows(
        'contact_roles',
        {'id': 'cor_dana_acme', 'contact_id': DANA, 'fields': {'buying_role': 'champion'}, 'opportunity_id': ACME_DEAL,
         'primary': True, 'role': 'champion'},
    ),
    'account_team': _rows(
        'account_team',
        {'id': 'atm_carol_initech', 'account_id': INITECH, 'role': 'account_manager', 'since': '2026-01-01',
         'user_id': CAROL},
        {'id': 'atm_carol_hooli', 'account_id': HOOLI, 'role': 'account_manager', 'since': '2025-01-01',
         'until': '2026-06-30', 'user_id': CAROL},  # ended before NOW
    ),
    'activities': _rows(
        'activities',
        {'id': 'act_acme_email', 'account_id': ACME, 'external': True, 'fields': {'source_item_id': 'msg_acme_1'},
         'kind': 'email', 'occurred_at': '2026-09-10T09:00:00-07:00', 'user_id': ALICE},
        {'id': 'act_initech_meeting', 'account_id': INITECH, 'external': True,
         'fields': {'source_item_id': FUTURE_MEETING}, 'kind': 'meeting', 'occurred_at': '2026-10-05T10:00:00-07:00',
         'opportunity_id': INITECH_DEAL, 'user_id': BOB},  # after NOW
    ),
    'tasks': _rows(
        'tasks',
        {'id': 'tsk_acme_plan', 'account_id': ACME, 'assignee_id': ALICE, 'due_date': '2026-09-30', 'fields': '{}',
         'opportunity_id': ACME_DEAL, 'status': 'open', 'text': 'Send the pilot plan to Dana.'},
    ),
    'field_history': _rows(
        'field_history',
        _change(1, '2026-06-01T09:00:00-07:00', 'stage', None, 'discovery'),
        _change(2, '2026-07-01T09:00:00-07:00', 'stage', 'discovery', 'evaluation'),
        _change(3, '2026-07-01T09:00:00-07:00', 'probability', 10.0, 40.0),
        _change(4, '2026-08-15T09:00:00-07:00', 'amount', 50000.0, 60000.0),
        _change(5, '2026-09-01T09:00:00-07:00', 'close_date', '2026-10-31', '2026-11-30'),
        _change(6, '2026-10-01T09:00:00-07:00', 'stage', 'evaluation', 'negotiation'),  # after NOW
    ),
    'calendar': _rows(
        'calendar',
        {'id': PAST_MEETING, 'calendar_id': ALICE, 'attendee_emails': [], 'attendee_ids': [ALICE, DANA],
         'confirmation': 'confirmed', 'declined_ids': [], 'end': '2026-09-20T11:00:00-07:00', 'invitee_responses': [],
         'organiser_id': ALICE, 'purpose': 'check_in', 'start': '2026-09-20T10:00:00-07:00', 'state': 'held',
         'tentative': False, 'title': 'Acme Rockets: pilot review'},
        {'id': FUTURE_MEETING, 'calendar_id': BOB, 'attendee_emails': [], 'attendee_ids': [BOB, FAY],
         'confirmation': 'confirmed', 'declined_ids': [], 'end': '2026-10-05T10:30:00-07:00', 'invitee_responses': [],
         'organiser_id': BOB, 'purpose': 'discovery_call', 'start': '2026-10-05T10:00:00-07:00', 'state': 'scheduled',
         'tentative': False, 'title': 'Initech Labs: kickoff', 'available_at': '2026-09-01T09:00:00-07:00'},
    ),
    'calls': _rows(
        'calls',
        {'id': LONG_CALL, 'duration_ms': LONG_CALL_TURNS * 10_000, 'meeting_id': PAST_MEETING,
         'recorded_at': '2026-09-20T10:00:00-07:00', 'recorder': '{}',
         'turns': _turns(LONG_CALL_TURNS, ((ALICE, 'Alice Arden'), (DANA, 'Dana Reyes')))},
        {'id': SHORT_CALL, 'duration_ms': SHORT_CALL_TURNS * 10_000, 'recorded_at': '2026-09-22T15:00:00-07:00',
         'recorder': '{}', 'turns': _turns(SHORT_CALL_TURNS, ((BOB, 'Bob Brandt'), (FAY, 'Fay Okafor')))},
    ),
    'emails': _rows(
        'emails',
        _email('msg_acme_1', ACME_THREAD, ALICE, DANA, '2026-09-10T09:00:00-07:00', 'Pilot scope',
               'Dana, here is the pilot scope we discussed.'),
        _email('msg_acme_2', ACME_THREAD, DANA, ALICE, '2026-09-11T09:00:00-07:00', 'Re: Pilot scope',
               'Thanks Alice. Security needs two weeks to review.', in_reply_to='msg_acme_1'),
        _email('msg_acme_3', ACME_THREAD, ALICE, DANA, '2026-09-12T09:00:00-07:00', 'Re: Pilot scope',
               'Understood. I will move the close date.', in_reply_to='msg_acme_2'),
        _email('msg_initech_1', INITECH_THREAD, BOB, FAY, '2026-09-15T09:00:00-07:00', 'Kickoff',
               'Fay, can we book a kickoff in early October?'),
        _email(FUTURE_EMAIL, INITECH_THREAD, FAY, BOB, '2026-10-02T09:00:00-07:00', 'Re: Kickoff',
               'October 5 works for us.', in_reply_to='msg_initech_1'),
    ),
    'chat': _rows(
        'chat',
        {'id': CHAT_POST, 'room_id': 'chn_deals', 'sender_id': ALICE, 'sent_at': '2026-09-18T10:00:00-07:00',
         'text': 'Acme wants a security review before the pilot.'},
        {'id': CHAT_REPLY, 'room_id': 'chn_deals', 'sender_id': MANAGER, 'sent_at': '2026-09-18T10:05:00-07:00',
         'text': 'Loop in the security lead this week.', 'thread_id': CHAT_POST},
    ),
    'documents': _rows(
        'documents',
        {'id': ACME_PLAN, 'account_id': ACME, 'fields': {'author_id': ALICE}, 'filed_at': '2026-08-01',
         'kind': 'account_history', 'text': 'Acme Rockets is evaluating a pilot of the gateway.',
         'title': 'Acme Rockets - account history'},
        {'id': GLOBEX_ORDER, 'account_id': GLOBEX, 'fields': {'signed': True, 'term_months': 12},
         'filed_at': '2026-02-27', 'kind': 'order_form', 'signed_at': '2026-02-27', 'start_date': '2026-03-01',
         'text': 'Order form for the gateway and trace, twelve months.', 'title': 'Globex Freight - order form'},
    ),
    'links': _rows(
        'links',
        _link(LONG_CALL, ACME), _link(LONG_CALL, ACME_DEAL), _link(PAST_MEETING, ACME), _link(FUTURE_MEETING, INITECH),
        _link('msg_acme_1', ACME), _link('msg_acme_2', ACME), _link('msg_acme_3', ACME),
        _link('msg_initech_1', INITECH), _link(FUTURE_EMAIL, INITECH), _link(CHAT_POST, ACME), _link(ACME_PLAN, ACME),
    ),
}
