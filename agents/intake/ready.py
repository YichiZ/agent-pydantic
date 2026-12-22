"""The check_criteria tool, and the check that refuses a READY that this run's tool calls do not support."""

import re
from dataclasses import dataclass, field
from typing import Protocol

from pydantic_ai import ModelRetry, RunContext

from agents.intake import rules
from agents.intake.criteria import OTHER_PLAN, Facts, Verdict, check, has_criteria, unsupported
from agents.intake.models import OUTCOMES, TITLE_ENDING, Event

Exam = tuple[str | None, str | None]  # payer key, CPT code
PATIENT_ID = re.compile(r'\bPatient/([\w-]+)')
# Names of Medicare and Medicaid plans that don't say so. Only for insurers' names: in a page they could mean anything.
PLAN_NAME = re.compile(r'\bbetter\W*health\b|\bD\W?SNP\b|\bMCR\b', re.IGNORECASE)


class Ehr(Protocol):
    def search_patients(self, name: str, birthdate: str) -> list[dict]: ...

    def get_coverage(self, patient_id: str) -> list[dict]: ...


@dataclass
class Deps:
    """The EHR, and what one run's tools found. `run_event` makes a new one for each event."""
    ehr: Ehr
    event: Event | None = None
    patients: set[str] = field(default_factory=set)  # ids that search_patients returned
    coverage: dict[str, list[dict]] = field(default_factory=dict)  # by patient id
    rules: list[dict] = field(default_factory=list)
    plans: dict[str | None, str] = field(default_factory=dict)  # payer key -> Medicare or Medicaid name given to a tool
    verdicts: dict[Exam, Verdict] = field(default_factory=dict)  # the first one stands
    corrected: dict[Exam, int] = field(default_factory=dict)  # the step in which bad quotes were sent back


def outcome_of(markdown: str) -> str:
    title = next((line for line in markdown.splitlines() if line.startswith('# ')), '')
    match = TITLE_ENDING.search(title.rstrip())
    return match[1] if match else 'UNKNOWN'


def _active_payers(coverage: list[dict], event: Event) -> list[str]:
    """The insurers' names, as the EHR has them, whose coverage was active when the referral arrived. A date may have
    only a year or a month: an end then lasts to the end of it."""
    received = event.received_at.date().isoformat()
    return [c['payer'] for c in coverage
            if c['payer'] and c['start'] and c['start'][:10] <= received
            and (not c['end'] or c['end'][:10] >= received[:len(c['end'])])]


def _other_plan(payer: str) -> bool:
    """Whether the name is of a Medicare or Medicaid plan, which the commercial criteria are not for."""
    return bool(OTHER_PLAN.search(re.sub(r'[\W_]+', '', payer).lower()) or PLAN_NAME.search(payer))


def remember_plan(deps: Deps, payer: str) -> None:
    """Keep a Medicare or Medicaid name given to a tool, so that naming only the insurer later doesn't hide it."""
    if _other_plan(payer):
        deps.plans.setdefault(rules.payer_key(payer), payer)


def _ehr_says_other_plan(deps: Deps, key: str) -> bool:
    """Whether every looked-up patient with this insurer has a Medicare or Medicaid plan of it. If only some do, one may
    be a namesake: the check on READY, which knows the patient, decides."""
    active = [_active_payers(coverage, deps.event) for coverage in deps.coverage.values()]
    plans = [[name for name in names if rules.payer_key(name) == key] for names in active]
    return any(plans) and all(any(map(_other_plan, names)) for names in plans if names)


def check_criteria(ctx: RunContext[Deps], payer: str, cpt: str, facts: Facts) -> dict:
    """Check the facts in the pages against the insurer's published criteria for the exam. `payer` is the insurer's
    name as the EHR gives it. Returns status (met, not met or unknown), outcome, reasons, questions, policy and
    reviewed. The first verdict for an exam stands. If there are no criteria, looked_for says for which payer and exam:
    call again only if one of them was wrong. If a quote does not support its fact, returns {'error': ...} once
    instead, so that you can correct the quote.

    The facts. Every date is YYYY-MM-DD, whatever the page shows; its quote is as on the page.
    - injury: an injury caused the problem.
    - nerve_finding: the exam found a reflex or strength change in the leg.
    - degenerative: degenerative spine disease or spondylolisthesis is diagnosed.
    - courses: each course of treatment that happened. Give start and end whenever the pages have them: a length alone
      can only show that treatment was too short. Never leave out a date to clear an error. For a course still running,
      end is the date of the note that describes it. same_area: it was for the same body part and side as the exam.
      result: as the clinician states it.
    - warning_signs: only those the pages report as possible or present; otherwise an empty list."""
    deps, key, code = ctx.deps, rules.payer_key(payer), rules.cpt_code(cpt)
    exam = key, code
    remember_plan(deps, payer)
    if not has_criteria(key, code):
        return {**check(key, code, facts, deps.event).model_dump(), 'looked_for': f'payer {payer}, exam {cpt}'}
    if key in deps.plans or _ehr_says_other_plan(deps, key):
        return check(None, code, facts, deps.event).model_dump()
    if exam in deps.verdicts:
        return deps.verdicts[exam].model_dump()
    problems = unsupported(facts, deps.event.pages)
    if problems and deps.corrected.setdefault(exam, ctx.run_step) == ctx.run_step:  # a later step is the correction
        return {'error': 'No verdict yet. Correct these quotes from the pages, or answer "unclear" if the pages do not '
                         f'say, then call check_criteria once more: {"; ".join(problems)}'}
    # Tool calls can run in parallel threads: setdefault keeps the first verdict.
    return deps.verdicts.setdefault(exam, check(key, code, facts, deps.event)).model_dump()


def refuse_unsupported_ready(ctx: RunContext[Deps], markdown: str) -> str:
    """Send back a summary whose title has no outcome, or a READY that this run's tool calls do not support."""
    outcome = outcome_of(markdown)
    if outcome == 'UNKNOWN':
        raise ModelRetry('The title must be one line, "# Referral: <patient>, <procedure> — <OUTCOME>: <next action>", '
                         f'with <OUTCOME> exactly one of {", ".join(OUTCOMES)}, not bold and followed by a colon.')
    gaps = _gaps(ctx.deps, markdown) if outcome == 'READY' else []
    if gaps:
        raise ModelRetry('\n- '.join(['READY is not supported:', *gaps]) + '\nMake any missing call first. If a gap '
                         'remains, the title must be NEEDS REVIEW or MISSING DOCUMENTS.')
    return markdown


def _gaps(deps: Deps, markdown: str) -> list[str]:
    """Everything READY still needs: active coverage, a rule for it, and the criteria met for every such insurer."""
    # Only ids the tools have seen: "Patient/Guardian signature" names no patient.
    named = set(PATIENT_ID.findall(markdown)) & (deps.patients | deps.coverage.keys())
    patient = named.pop() if len(named) == 1 else None
    coverage = deps.coverage.get(patient)
    active = _active_payers(coverage or [], deps.event)
    # Without active coverage, still say what the looked-up rules need.
    insurers = dict.fromkeys(map(rules.payer_key, active) if active else (rule['payer'] for rule in deps.rules))
    gaps = []
    if coverage is None:
        gaps.append('The summary must name exactly one patient, whose coverage was looked up. Call get_coverage for '
                    'the matched patient, name them by their id, such as Patient/123, and name no other Patient id.')
    elif not active:
        gaps.append(f'get_coverage found no coverage of Patient/{patient} that is active on the received date.')
    if not any(rule['rule_found'] and rule['payer'] in insurers for rule in deps.rules):
        gaps.append(f'No rule was found for an insurer with active coverage ({", ".join(active) or "none known yet"}). '
                    'Call payer_rule for it and the exam, then check_criteria if the rule says criteria: true.')
    exams = dict.fromkeys(rule['cpt'] for rule in deps.rules)
    checks = [_criteria_gap(deps, active, (key, cpt)) for key in insurers for cpt in exams if has_criteria(key, cpt)]
    return gaps + [gap for gap in checks if gap]


def _criteria_gap(deps: Deps, active: list[str], exam: Exam) -> str | None:
    key, cpt = exam
    in_ehr = (name for name in active if rules.payer_key(name) == key and _other_plan(name))
    plan = deps.plans.get(key) or next(in_ehr, None)
    if plan:
        return (f'The insurer was named "{plan}". There are no criteria for a Medicare or Medicaid plan; a person must '
                'check it.')
    verdict = deps.verdicts.get(exam)
    if verdict is None:
        return f'There is no verdict for {key}, CPT {cpt}. Call check_criteria with the facts in the pages.'
    if verdict.status == 'met':
        return None
    return (f'check_criteria says "{verdict.status}" for {key}, CPT {cpt}, with outcome {verdict.outcome}. Put these '
            f'in Next action. Reasons: {" ".join(verdict.reasons)} '
            f'Questions for the ordering provider: {" ".join(verdict.questions) or "none"}')
