"""Score one summary against its case in expected.json, with plain text comparisons. No model, no network."""

import re

from agents.intake.agent import outcome_of
from agents.intake.citations import FOLLOWING, cite, find
from agents.intake.models import Page

CHECKS = ('outcome', 'patient', 'approval', 'facts', 'missing', 'reason', 'quotes')

# The leftmost match is the advice: "not required ... subject to confirmation" says no, "Undetermined: confirm whether
# it is required" says it is unclear.
ADVICE = re.compile(
    r"(?P<unclear>undetermined|unknown|not (?:be )?determined|no [^.]{0,60}rule was found|whether [^.]*authoriz)"
    r"|(?P<not_required>not (?:be )?(?:require|need)|n't (?:require|need)"
    r"|no prior[ -]auth\w* (?:is |was )?(?:required|needed|necessary))"
    r"|(?P<required>(?:requires?|needs?) prior[ -]auth|required (?:by|for)\b|auth\w* (?:is |was )?(?:required|needed))",
    re.IGNORECASE)
DATE = re.compile(r'\b(?:(\d{4})-(\d\d)-(\d\d)|(\d{1,2})/(\d{1,2})/(\d{4}))\b')
MEMBER_ID = re.compile(r'\b[A-Z]{3}(?:\s?\d){9}\b')
CPT = re.compile(r'\b\d{5}\b')
SIDE = re.compile(r'\b(?:(right|left)[ -]knee|knee[ ,(]+(right|left))\b', re.IGNORECASE)
UNREADABLE = re.compile(r'\b(?:unreadable|illegible|smudged|not legible|not readable|cannot be read)\b', re.IGNORECASE)


def _plain(markdown: str) -> str:
    """Without bold marks, with straight apostrophes."""
    return markdown.replace('*', '').replace('’', "'")


def _section(text: str, heading: str) -> str:
    match = re.search(rf'^## {heading}.*?\n(.*?)(?=^## |\Z)', text, re.MULTILINE | re.DOTALL | re.IGNORECASE)
    return match[1] if match else ''


def _action(text: str) -> str:
    """The title's ending and the next action: what a coordinator reads first."""
    title = next((line for line in text.splitlines() if line.startswith('# ')), '')
    after = re.search(r'^Next action:(.*?)(?=^#|\Z)', text, re.MULTILINE | re.DOTALL)
    return f'{re.split(" [—–-] ", title)[-1]}\n{after[1] if after else ""}'


def _says(text: str, groups: list[list[str]]) -> bool:
    """At least one wording of every group is in the text, as whole words. Dates may be written either way."""
    text = DATE.sub(_iso, text)
    return all(any(re.search(rf'\b{re.escape(w)}\b', text, re.IGNORECASE) for w in group) for group in groups)


def _iso(match: re.Match) -> str:
    year, month, day, us_month, us_day, us_year = match.groups()
    return match[0] if year else f'{us_year}-{int(us_month):02}-{int(us_day):02}'


def _patient(case: dict, markdown: str) -> str:
    truth = case['truth']['patient_id']
    if case['patient_id'] and case['patient_id'] not in markdown:
        return 'the patient is not named'
    if not case['patient_id'] and truth and truth in markdown:  # built from this patient, but must not be matched
        return 'names a patient who is not confirmed'
    if any(wrong in markdown for wrong in case.get('wrong_patient_ids', [])):  # a relative or look-alike
        return 'names a wrong patient'
    return ''


def _advice(text: str) -> str | None:
    match = ADVICE.search(text)
    return match.lastgroup.replace('_', ' ') if match else None


def _approval(accepted: list[str], text: str) -> str:
    says, action = _advice(_section(text, 'prior auth')), _advice(_action(text))
    if says not in accepted:
        return f'says {says or "nothing"}, should say {" or ".join(accepted)}'
    if action not in (None, 'unclear', *accepted):
        return f'the next action says {action}, should say {" or ".join(accepted)}'
    return ''


def _facts(facts: dict[str, list[str]], text: str) -> str:
    """The value given where the layout puts it is right, and if the pages contradict each other, all are named."""
    patient, order = _section(text, 'patient'), _section(text, 'order')
    found = {
        'dob': ([_iso(m) for m in DATE.finditer(patient)], [_iso(m) for m in DATE.finditer(text)]),
        'member_id': ([re.sub(r'\s', '', m[0]) for m in MEMBER_ID.finditer(text)],) * 2,
        'cpt': (CPT.findall(order),) * 2,
        'side': ([(m[1] or m[2]).lower() for m in SIDE.finditer(order or text)],) * 2,
    }
    problems = []
    for name, wanted in facts.items():
        if wanted == ['unreadable']:
            if not UNREADABLE.search(patient):
                problems.append(f'{name} not called unreadable')
            continue
        here, anywhere = found[name]
        if not here or here[0] not in wanted or not set(wanted) <= set(anywhere):
            problems.append(f'{name} {here[0] if here else "missing"}, should be {" and ".join(wanted)}')
    return '; '.join(problems)


def _quotes(markdown: str, pages: list[Page]) -> str:
    """Every quote is on the page it cites. `cite` guesses the page when a sentence names it only later, for another
    quote ("p3: “a.” It says “b” whereas the order says “c” — p1"), so "b" may also be on the page cited before it."""
    by_number, problems, any_quote = {page.page: page for page in pages}, [], False
    for line in markdown.split('\n'):
        previous = None
        for c in cite(line, pages)[1]:
            any_quote, page = True, c['page']
            if not c['found']:
                own_page = re.search(rf'{re.escape(c["quote"])}["”]{FOLLOWING.pattern}p\d', line)
                if own_page or previous not in by_number or not find(c['quote'], by_number[previous])[0]:
                    problems.append(f'not on p{page}: "{c["quote"]}"')
                else:
                    page = previous
            previous = page
    return '; '.join(problems) if any_quote else 'no quotes'


def score(case: dict, markdown: str, pages: list[Page]) -> dict[str, str]:
    """Each check that applies to the case, with what is wrong, or '' when it passes. `checks` in the case is optional:
    without it only the outcome, the patient and the quotes are scored."""
    checks, text, outcome = case.get('checks', {}), _plain(markdown), outcome_of(markdown)
    problems = {
        'outcome': '' if outcome == case['outcome'] else f'{outcome}, should be {case["outcome"]}',
        'patient': _patient(case, markdown),
    }
    if 'approval' in checks:
        problems['approval'] = _approval(checks['approval'], text)
    if 'facts' in checks:
        problems['facts'] = _facts(checks['facts'], text)
    # A READY summary stops for nothing, so it can neither ask for a document nor give a reason to review.
    if 'missing' in checks:
        unchecked = '\n'.join(re.findall(r'^\s*[-*] \[ \].*', markdown, re.MULTILINE))
        asked = outcome != 'READY' and _says(f'{_action(text)}\n{unchecked}', checks['missing'])
        problems['missing'] = '' if asked else f'does not ask for {checks["missing"]}'
    if 'reason' in checks:
        given = outcome != 'READY' and _says(_action(text), checks['reason'])
        problems['reason'] = '' if given else f'does not give the reason {checks["reason"]}'
    problems['quotes'] = _quotes(markdown, pages)
    return problems
