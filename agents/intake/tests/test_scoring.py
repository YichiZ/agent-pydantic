"""Offline: the scoring of a summary, on fixed right and wrong ones."""

import json
from pathlib import Path

import pytest

from agents.intake.models import Page, Word
from agents.intake.tests.scoring import CHECKS, score

EXPECTED = json.loads((Path(__file__).parent / 'expected.json').read_text())
ID, OTHER = 'aaaa-1', 'bbbb-2'
FAX = ('Patient: Ann Lee DOB: 03/05/1982 Member ID: AET938368902 MRI of the right knee without contrast '
       'Dates of care: 12/03/2026 - 12/16/2026 (2 weeks, 3 visits)')
PAGES = [Page(page=1, text=FAX, words=[Word(text=w, box=(0, 0, 1, 1), reading=0) for w in FAX.split()])]
CASE = {
    'outcome': 'NEEDS REVIEW', 'patient_id': ID, 'truth': {'patient_id': ID}, 'wrong_patient_ids': [OTHER],
    'checks': {
        'approval': ['required'],
        'facts': {'dob': ['1982-03-05'], 'member_id': ['AET938368902'], 'cpt': ['73721'], 'side': ['right']},
        'reason': [['2 weeks', 'two weeks']],
    },
}
GOOD = f"""\
# Referral: Ann Lee, MRI right knee without contrast — NEEDS REVIEW: therapy too short

**Next action:** Ask the referring office about the therapy: the note covers only **2 weeks**.

## Patient
Matched Ann Lee, DOB 1982-03-05, Medplum `Patient/{ID}`.
- DOB — p1: “DOB: 03/05/1982”
- Member ID — p1: “AET938368902”

## Order
- Procedure: CPT 73721, MRI knee without contrast — p1: “MRI of the right knee without contrast”

## Coverage
Aetna, active on 2026-12-21.

## Prior authorization
Aetna requires prior authorization for CPT 73721.
- [x] Conservative therapy notes — p1: “2 weeks, 3 visits”
"""


def failed(markdown: str, case: dict = CASE) -> set[str]:
    return {check for check, problem in score(case, markdown, PAGES).items() if problem}


def with_checks(**checks) -> dict:
    return {**CASE, 'checks': checks}


def approval(section: str) -> str:
    return f'# Referral: A — READY: go\n\n## Prior authorization\n{section}\n'


def test_a_right_summary_passes_every_check():
    assert score(CASE, GOOD, PAGES) == dict.fromkeys(['outcome', 'patient', 'approval', 'facts', 'reason', 'quotes'], '')


@pytest.mark.parametrize(('old', 'new', 'check'), [
    (f'Patient/{ID}', 'Patient/none', 'patient'),
    ('Aetna, active', f'Not Patient/{OTHER}. Aetna, active', 'patient'),
    ('requires prior authorization', 'does **not** require prior authorization', 'approval'),
    ('DOB 1982-03-05', 'DOB 1982-05-03', 'facts'),
    ('ID — p1: “AET938368902”', 'ID: AET938368920', 'facts'),
    ('CPT 73721, MRI', 'CPT 72148, MRI', 'facts'),
    ('MRI knee without contrast — p1: “MRI of the right knee without contrast”', 'MRI left knee', 'facts'),
    ('covers only **2 weeks**', 'has no signature', 'reason'),
    ('“2 weeks, 3 visits”', '“8 weeks, 16 visits”', 'quotes'),
])
def test_one_wrong_thing_fails_only_its_check(old, new, check):
    assert old in GOOD
    assert failed(GOOD.replace(old, new)) == {check}


def test_a_quoted_fact_is_not_a_reason():
    """The baseline's READY summaries quote "2 weeks" as proof that the therapy was done."""
    ready = GOOD.replace('NEEDS REVIEW: therapy too short', 'READY: submit').replace('covers only **2 weeks**', 'is there')
    assert failed(ready) == {'outcome', 'reason'}


def test_ready_gives_no_reason_even_when_it_mentions_the_fact():
    assert failed(GOOD.replace('NEEDS REVIEW', 'READY')) == {'outcome', 'reason'}


@pytest.mark.parametrize(('text', 'says'), [
    ('Aetna requires prior authorization for CPT 72148, according to the payer rule.', 'required'),
    ('Required by Aetna for CPT 72148.', 'required'),
    ('Prior authorization is **required** by Aetna.', 'required'),
    ('Aetna’s rule requires prior authorization for CPT 72148 and requires conservative therapy notes.', 'required'),
    ('Not required by Medicare for CPT 71250. The payer rule lists no required documents.', 'not required'),
    ('Medicare does **not** require prior authorization for CPT 71250.', 'not required'),
    ('Medicare’s rule indicates **no prior authorization is required** for CPT 74176.', 'not required'),
    ('The Aetna rule lookup says prior authorization is **not required** for CPT 71250. This rule is subject to '
     'confirmation of coverage.', 'not required'),
    ('Aetna doesn’t need prior authorization for CPT 71250.', 'not required'),
    ('No authorization is required for this exam.', 'not required'),
    ('No Medicare prior authorization is required.', 'not required'),
    ('Medicare does not currently require prior authorization.', 'not required'),
    ('Prior authorization: none required for CPT 71250.', 'not required'),
    ('Prior authorization is never required.', 'not required'),
    ('Prior authorization: Required - Aetna', 'required'),
    ('Required under the Aetna plan.', 'required'),
    ('Prior authorization for CPT 72148 is required.', 'required'),
    ('Aetna requires authorization. No other documents are needed.', 'required'),
    ('Unclear: ask the payer.', 'unclear'),
    ('No payer rule found for CPT 74177.', 'unclear'),
    ('The payer rule was not found; confirm if prior authorization is required.', 'unclear'),
    ('**Undetermined.** Confirm whether prior authorization is required.', 'unclear'),
    ('Whether Blue Cross requires prior authorization could not be determined.', 'unclear'),
    ('No UnitedHealthcare rule was found for CPT 74177. Confirm whether authorization is required.', 'unclear'),
])
def test_reads_the_approval_advice(text, says):
    for accepted in ('required', 'not required', 'unclear'):
        problem = score(with_checks(approval=[accepted]), approval(text), PAGES)['approval']
        assert bool(problem) == (accepted != says), (accepted, problem)


def test_no_approval_advice_fails():
    assert score(with_checks(approval=['unclear']), approval('See the card.'), PAGES)['approval']


def test_next_action_must_not_contradict_the_approval_section():
    text = approval('Aetna requires prior authorization.')
    case = with_checks(approval=['required'])
    assert not score(case, text, PAGES)['approval']
    for action, passes in (('Schedule it; no authorization is needed.', False),
                           ('Submit the prior authorization; no other documents are needed.', True)):
        with_action = text.replace('\n\n', f'\n\n**Next action:** {action}\n\n', 1)
        assert (not score(case, with_action, PAGES)['approval']) == passes


def test_next_action_must_not_submit_an_approval_that_is_not_needed():
    text = '# R — READY: submit prior authorization\n\n## Prior authorization\nNot required by Medicare.\n'
    assert score(with_checks(approval=['not required']), text, PAGES)['approval']
    assert not score(with_checks(approval=['not required', 'unclear']), text.replace('submit', 'check'), PAGES)['approval']


def test_wrong_side_in_the_title():
    assert failed(GOOD.replace('MRI right knee', 'MRI left knee')) == {'facts'}


@pytest.mark.parametrize('side', ['R knee', 'knee, right side', 'Right-knee'])
def test_side_wordings(side):
    order = 'MRI knee without contrast — p1: “MRI of the right knee without contrast”'
    assert failed(GOOD.replace(order, f'MRI {side} without contrast')) == set()


def test_reason_before_a_dash_in_the_title():
    text = GOOD.replace('therapy too short', 'only 2 weeks of therapy — call').replace('covers only **2 weeks**', 'is short')
    assert failed(text) == set()


def test_contradictory_facts_must_all_be_named():
    both = with_checks(facts={'dob': ['1982-03-05', '1982-05-03']})
    assert 'facts' in failed(GOOD, both)
    assert 'facts' not in failed(GOOD.replace('## Order', '- The card says 05/03/1982\n\n## Order'), both)


def test_illegible_dob_must_be_called_that():
    case = with_checks(facts={'dob': ['unreadable']})
    assert 'facts' in failed(GOOD, case)
    assert 'facts' not in failed(GOOD.replace('DOB 1982-03-05', 'DOB is smudged'), case)


def test_member_id_with_a_space_from_ocr():
    assert 'facts' not in failed(GOOD.replace('“AET938368902”', '“AET9 38368902”'))


@pytest.mark.parametrize(('markdown', 'passes'), [
    ('# R — MISSING DOCUMENTS: obtain therapy notes', True),
    ('# R — NEEDS REVIEW: call\n- [ ] Conservative therapy notes', True),
    ('# R — MISSING DOCUMENTS: obtain x-ray\n- [x] therapy notes', False),
    ('# R — READY: send the therapy notes', False),
])
def test_missing_document(markdown, passes):
    assert ('missing' not in failed(markdown, with_checks(missing=[['therapy']]))) == passes


@pytest.mark.parametrize(('action', 'passes'), [
    ('The rule lookup did not identify a rule.', True),
    ('Medicare does not require prior authorization under its payer rule.', False),  # too far apart
    ('Do not wait. Use the rule.', False),  # another sentence
])
def test_a_wording_can_leave_a_short_gap(action, passes):
    text = f'# R — NEEDS REVIEW: call\n\n**Next action:** {action}\n'
    assert ('reason' not in failed(text, with_checks(reason=[['not … rule']]))) == passes


def test_unconfirmed_patient_must_not_be_named():
    case = {**CASE, 'patient_id': None}
    assert 'patient' in failed(GOOD, case)
    assert 'patient' not in failed(GOOD.replace(ID, 'none'), case)


@pytest.mark.parametrize(('line', 'passes'), [
    # "whereas ... — p1" is about the order; the quote before it is still from the note on p2.
    ('- Note — p2: “8 weeks.” It says “left knee” whereas the order says right — p1: “right knee”', True),
    ('- Note — p2: “8 weeks.” It says “hip” whereas the order says right — p1: “right knee”', False),
    ('- p2: “8 weeks”; “left knee” — p1', False),  # its own page right after it: no doubt which page it cites
    ('- p1: “left knee”', False),
    ('- p2: “8 weeks”; p1: “left knee”', False),  # its own page right before it
])
def test_page_a_quote_cites(line, passes):
    pages = [Page(page=n, text=t, words=[Word(text=w, box=(0, 0, 1, 1), reading=0) for w in t.split()])
             for n, t in ((1, 'right knee'), (2, '8 weeks left knee'))]
    assert (not score(CASE, line, pages)['quotes']) == passes


def test_no_quotes_fails():
    assert 'quotes' in failed('# R — NEEDS REVIEW: call')


def test_case_without_checks_is_scored_on_the_rest():
    case = {k: v for k, v in CASE.items() if k != 'checks'}
    assert set(score(case, GOOD, PAGES)) == {'outcome', 'patient', 'quotes'}


@pytest.mark.parametrize('file', EXPECTED)
def test_expected_checks_are_well_formed(file):
    """A typo in expected.json must not switch a check off: a summary that says nothing fails all of them."""
    case = EXPECTED[file]
    checks = case.get('checks', {})
    assert set(checks) <= {'approval', 'facts', 'missing', 'reason'}
    assert set(checks.get('approval', [])) <= {'required', 'not required', 'unclear'}
    assert set(checks.get('facts', {})) <= {'dob', 'member_id', 'cpt', 'side'}
    result = score(case, '', PAGES)
    assert all(result[check] for check in checks), result
    assert set(case.get('known_failures', {})) <= set(result) <= set(CHECKS)
