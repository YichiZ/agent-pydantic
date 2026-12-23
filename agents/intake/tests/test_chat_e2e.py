"""Live: the chat on the 15 questions of chat_questions.json, with the real model on the Codex login, the local viewer's
42 results (read-only, through DATABASE_URL) and the local Medplum.

Run with `uv run pytest -m e2e agents/intake/tests/test_chat_e2e.py -v -s`; settings come from the repo's .env. The
expected answers were worked out from the summaries and pages by hand. They hold for the decisions listed in the file:
if an event has been run again and got another decision, the tests stop and say so.
"""

import asyncio
import json
import os
import re
import time
from functools import partial
from pathlib import Path
from threading import Lock

import logfire
import psycopg
import pytest
from psycopg.rows import dict_row

from agents.intake import jobs
from agents.intake.__main__ import trace_to_logfire
from agents.intake.chat import Answer, ChatDeps, ask
from agents.intake.hosted import store
from agents.intake.medplum import Medplum, dotenv_settings

DOTENV = dotenv_settings()  # read at import, set only inside the live fixture
FILE = json.loads((Path(__file__).parent / 'chat_questions.json').read_text())
QUESTIONS = {q['id']: q for q in FILE['questions']}
MODEL = 'openai-codex:gpt-6.1-terra'  # never the API key
SAYS_ABSENT = re.compile(r"\b(?:not|n't|no|doesn't|isn't|without)\b", re.IGNORECASE)

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not all(os.environ.get(k) or DOTENV.get(k) for k in ('MEDPLUM_BASE_URL', 'DATABASE_URL')),
                       reason='needs MEDPLUM_BASE_URL and DATABASE_URL in .env'),
    pytest.mark.skipif(not (Path.home() / '.codex' / 'auth.json').exists(), reason='needs `codex login`'),
]


def find_referrals(conn: psycopg.Connection, text: str, decision: str | None) -> tuple[int, list[dict]]:
    """`store.find` for healthcare_intake, where the results behind the evals are."""
    rows = conn.cursor(row_factory=dict_row).execute("""
        SELECT id, event_id, event - 'pages' AS event, status, decision, output_md, count(*) OVER () AS total
        FROM healthcare_intake.jobs
        WHERE (%(decision)s::text IS NULL OR decision = %(decision)s)
          AND concat_ws(' ', event_id, output_md, (SELECT string_agg(page->>'text', ' ')
                FROM jsonb_array_elements(event->'pages') page)) ~* ALL (%(words)s::text[])
        ORDER BY (event->>'received_at')::timestamptz DESC, event_id LIMIT %(limit)s""",
        {'decision': decision, 'words': [rf'\m{word}' for word in re.findall(r'\w+', text)],
         'limit': store.MAX_FOUND}).fetchall()
    return rows[0]['total'] if rows else 0, rows


def problems(case: dict, answer: Answer, events: dict) -> list[str]:
    """What is wrong with the answer; `events` gives the event of each job id."""
    if case.get('not_found'):
        return [] if answer.not_found else ['should be not_found']
    text = '\n'.join(p.text for p in answer.paragraphs)
    wrong = [f'says {bad}' for bad in case.get('forbidden', []) if re.search(bad, text, re.IGNORECASE)]
    if case.get('absent'):
        return wrong + ([] if answer.not_found or SAYS_ABSENT.search(text) else ['does not say it is absent'])
    cites = [c for p in answer.paragraphs for c in p.cites]
    cited = {events[c.job_id] for c in cites if c.job_id}
    must = set(events.values()) - set(FILE['ready']) if case.get('must') == 'held' else set(case.get('must', []))
    extra = cited - must if case.get('only') else cited & set(case.get('must_not', []))
    wrong += [f'leaves out {event}' for event in sorted(must - cited)] + [f'names {event}' for event in sorted(extra)]
    wrong += [f'lacks {fact}' for fact in case.get('facts', []) if not re.search(fact, text, re.IGNORECASE)]
    if 'patient' in case and case['patient'] not in {c.patient_id for c in cites}:
        wrong.append('does not cite the patient record')
    quoted = {c.page for c in cites if c.quote}
    return wrong + [f'quotes none of pages {pages}' for pages in case.get('quoted_pages', [])
                    if not quoted & set(pages)]


@pytest.fixture(scope='module')
def live():
    """The deps, the event of each job id, a loop shared by all questions, and the turns asked so far."""
    with pytest.MonkeyPatch.context() as env:
        for name, value in DOTENV.items():
            env.setenv(name, value)
        url = os.environ['DATABASE_URL']
        trace_to_logfire()
        with (Medplum.from_env() as ehr, asyncio.Runner() as loop,
              psycopg.connect(url) as conn):
            conn.read_only = True
            one_at_a_time = Lock()  # tools run in threads, and transactions on one connection would nest

            def reading(query, *args):  # each in its own read-only transaction
                with one_at_a_time, conn.transaction():
                    assert conn.execute('SHOW transaction_read_only').fetchone() == ('on',)
                    return query(conn, *args)

            rows = reading(jobs.list_jobs)
            for decision in ('ready', 'missing_docs'):
                assert {r['event_id'] for r in rows if r['decision'] == decision} == set(FILE[decision]), \
                    'an event was run again with another decision: update chat_questions.json'
            deps = ChatDeps(ehr=ehr, find=partial(reading, find_referrals), get=partial(reading, jobs.get_job))
            yield deps, {r['id']: r['event_id'] for r in rows}, loop, {}


@pytest.mark.parametrize('case', QUESTIONS.values(), ids=list(QUESTIONS))
def test_question(live, case):
    deps, events, loop, turns = live
    history = turns.get(case.get('after'), [])
    assert history or 'after' not in case, 'the question before this one was not answered'
    deps = ChatDeps(ehr=deps.ehr, find=deps.find, get=deps.get,
                    run_id=next((job_id for job_id, event in events.items() if event == case.get('open')), None))
    with logfire.span('chat e2e {id}', id=case['id'], aligned=False) as span:  # stays false if ask raises
        start = time.perf_counter()
        answer, turns[case['id']], cost = loop.run(ask(case['question'], history, deps, MODEL))
        seconds = time.perf_counter() - start
        wrong = problems(case, answer, events)
        span.set_attributes({'aligned': not wrong, 'problems': wrong, 'seconds': seconds, 'cost_usd': cost})
    print(f'\nRESULT {case["id"]}  {"wrong" if wrong else "right"}  {seconds:.1f}s  '
          f'{"$-" if cost is None else f"${cost:.4f}"}  {wrong or ""}')
    print(answer.model_dump_json(indent=1, exclude_none=True))
    assert not wrong
