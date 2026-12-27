# Insurer Criteria Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** the agent cannot say READY for an Aetna lumbar or knee MRI unless code finds that the fax meets a published criterion.

**Architecture:** the model passes typed facts with quotes to a new tool, `check_criteria`. A pure function in `criteria.py` returns a verdict, reasons and questions. A Pydantic AI output validator refuses a READY that the verdict does not support.

**Tech Stack:** Python 3.13, Pydantic AI 2.75, Pydantic, pytest. No new dependency.

**Spec:** [criteria-design.md](criteria-design.md). It decides wherever this plan is silent.

## Global Constraints

- Start only after the "stricter checks" PR is merged; branch from the fresh `origin/main` and carry over the two criteria docs.
- Change only what the spec lists. `_COMMERCIAL`, `PAYER_NAMES`, `medplum.py`, the model and the viewer stay as they are.
- Limits: 42 days (nerve finding), 28 days (degenerative), 21 days (knee, no injury), both end dates included.
- Expected answers are committed (Task 1) before the new agent code runs live, and are not changed afterwards to match it.
- Live runs use only the default `openai-codex:` model ($0 on the subscription), about 4 at once. Offline tests call no model and no Medplum.
- Synthetic data only. Do not push, open a PR or merge without the user's word.

## Review Focus

1. **The model asks again with changed facts after a verdict** → the first verdict is returned. Task 3, `test_first_verdict_stands`.
2. **A planned end date** ("continue 4 more weeks") → the course is not counted. Task 2, `test_course_ending_after_arrival_is_unknown`.
3. **One `Deps` used for several events** (the CLI does this) → nothing carries over to the next event. Task 3, `test_events_do_not_share_state`.
4. **A length in months or words** ("ibuprofen for three months") → counted, at 28 days a month. Task 2, `test_length_as_written`.
5. **The model never produces an acceptable summary** → one clear error line and a `failed` job, and the next event still runs. Task 3, `test_refused_ready_is_an_error`.

---

### Task 1: Right answers and four new faxes

**Files:**
- Modify: `agents/intake/tests/expected.json`, `agents/intake/tests/test_e2e.py` (`HAPPY`), `agents/intake/tests/test_pdf.py` (`PRIORITIES`)
- Create: four `agents/intake/events/fax-2026-12-21-<time>.{json,pdf}`. Pick times that are free on `main` and on the branch `intake-50-failures`.

**Interfaces:**
- Consumes: the check fields that the stricter-checks PR added to `expected.json`.
- Produces: 42 cases, and `HAPPY = 'fax-2026-12-21-1528.json'`.

- [ ] **Step 1:** Change `0812` and `1449` to `NEEDS REVIEW`. Their reason checks require a question about: the reflex, strength or degenerative diagnosis (0812); the injury (1449).
- [ ] **Step 2:** Add to 2027 that the summary asks whether the knee was injured.
- [ ] **Step 3:** Write the four cases as in the spec's table. Use living patients with active Aetna cover in Medplum; reusing one is fine. The knee READY fax says "No injury" and gives 4 weeks of dates; the degenerative one names degenerative disc disease and gives 5 weeks; the 5-week nerve case does not mention degenerative disease; the cauda equina case has no treatment note.
- [ ] **Step 4:** Draw them with the scripts in `/private/tmp/claude-501/s/393945952082/scratchpad/eval-kit/` (copy first). Each PDF is image-only, and `check.py` reads every piece of text.
- [ ] **Step 5:** Point `HAPPY` at 1528 and update that test's page and patient expectations: the therapy note is on p6.
- [ ] **Step 6:** Run `uv run pytest agents/intake -q -m "not e2e"`. Expected: all pass.
- [ ] **Step 7:** Commit: `test(intake): expected answers and faxes for Aetna's criteria`.

### Task 2: The criteria check

**Files:**
- Create: `agents/intake/criteria.py`, `agents/intake/tests/test_criteria.py`
- Modify: `agents/intake/models.py`, `agents/intake/agent.py`, `agents/intake/citations.py`: move `OUTCOMES` and `TITLE_ENDING` to `models.py`, because `criteria` imports `citations` and `agent` imports `criteria`.

**Interfaces:**
- Consumes: `citations.find(quote: str, page: Page) -> tuple[bool, list]`, `models.Event`.
- Produces:

```python
class Quote(BaseModel):    page: int; text: str
class Fact(BaseModel):     answer: Literal['yes', 'no', 'unclear'] = 'unclear'; quote: Quote | None = None
class Day(BaseModel):      date: date; quote: Quote
class Length(BaseModel):   count: int; unit: Literal['days', 'weeks', 'months']; quote: Quote
class Course(BaseModel):
    kind: Literal['therapy', 'chiropractic', 'medication', 'home exercise', 'other']
    start: Day | None = None
    end: Day | None = None
    length: Length | None = None
    same_area: Fact
    result: Literal['not improved', 'improved', 'not assessed', 'unclear'] = 'unclear'
    result_quote: Quote | None = None
class WarningSign(BaseModel):
    kind: Literal['cord or cauda equina', 'infection', 'tumor', 'fracture', 'severe or worsening weakness']; quote: Quote
class Facts(BaseModel):
    injury: Fact; nerve_finding: Fact; degenerative: Fact
    courses: list[Course] = []; warning_signs: list[WarningSign] = []
class Verdict(BaseModel):
    status: Literal['met', 'not met', 'unknown']
    outcome: Literal['READY', 'NEEDS REVIEW', 'MISSING DOCUMENTS']  # the best outcome this verdict allows
    reasons: list[str]; questions: list[str]
    policy: str | None; reviewed: str | None

def has_criteria(payer_key: str | None, cpt: str | None) -> bool
def unsupported(facts: Facts, pages: list[Page]) -> list[str]   # quotes not on their page, or without their date or length
def check(payer_key: str, cpt: str, facts: Facts, event: Event) -> Verdict
```

- [ ] **Step 1: Write the failing tests.** Helpers build an `Event` whose pages carry `words`, since `find` reads those. Table tests:

| Test | Asserts |
|---|---|
| `test_spine_nerve_limit` | nerve finding, not improved: 41 days is `not met`, 42 is `met` |
| `test_spine_degenerative_limit` | degenerative: 27 days `not met`, 28 `met` |
| `test_knee_limit` | injury `no`: 20 days `not met`, 21 `met` |
| `test_result_decides` | long enough, by result: not improved `met`; improved `not met`; not assessed and unclear `unknown` |
| `test_one_good_course_is_enough` | a failed 71-day course plus an improved one: `met` |
| `test_courses_are_not_added` | two 25-day courses, nerve finding: not `met` |
| `test_shorter_of_dates_and_length` | dates give 35 days and the text says 8 weeks: counted as 35 |
| `test_length_as_written` | "three months" is 84 days; "6 weeks" is 42 |
| `test_course_ending_after_arrival_is_unknown` | end after `received_at`: that course's length is unknown |
| `test_other_side_does_not_count` | `same_area` `no`: `not met`; `unclear`: `unknown` |
| `test_unsupported_quote_is_unclear` | nerve `yes` with a quote not on its page: `unknown`, and `unsupported` names it |
| `test_date_must_be_in_its_quote` | 12/03/2026 with the quote "since last month": `unsupported` names it; "12/3/26" and "December 3, 2026" are accepted |
| `test_warning_sign_wins` | criteria met plus one sign: `unknown`, outcome `NEEDS REVIEW`; the same with no courses |
| `test_no_treatment_is_missing_documents` | no course with a usable length, no sign: outcome `MISSING DOCUMENTS` |
| `test_injured_knee_goes_to_a_person` | injury `yes`, 60 failed days: `unknown`, asks about X-rays |
| `test_medicare_or_medicaid_anywhere` | "Aetna Medicare Advantage" on any page: `unknown`, reason "no criteria for this plan" |
| `test_questions_only_when_an_answer_helps` | 0812's facts ask about the nerve finding and the diagnosis; 2119's ask nothing; 2027's ask about the injury |
| `test_has_criteria` | only `('aetna', '72148')` and `('aetna', '73721')` |

- [ ] **Step 2:** Run `uv run pytest agents/intake/tests/test_criteria.py -q`. Expected: fails on import.
- [ ] **Step 3: Implement.** The policies are a constant: link, review date, and ways, each a list of conditions with its question. A way is `not met` if any condition is, else `unknown` if any is, else `met`. Unsupported facts become `unclear` first. The length condition takes the best course, never a sum. Questions come only from ways that are `unknown`, plus the injury or X-ray question for a knee whose injury is not `no`. A `not met` reason ends with "by the ways we check".
- [ ] **Step 4:** Run the file again, then `uv run pytest agents/intake -q -m "not e2e"`. Expected: all pass.
- [ ] **Step 5:** Commit: `feat(intake): check Aetna's spine and knee MRI criteria in code`.

### Task 3: The tool, and refusing a wrong READY

**Files:**
- Modify: `agents/intake/agent.py`, `agents/intake/rules.py`
- Test: `agents/intake/tests/test_agent.py`, `test_rules.py`, `test_cli.py`

**Interfaces:**
- Consumes: everything Task 2 produces.
- Produces:
  - `rules.payer_key(payer: str) -> str | None` (today's `_payer_key`, normalising its input). `rules.payer_rule` returns one more field, `criteria: bool`.
  - `Deps(ehr, event=None, coverage=[], rules=[], verdicts={}, corrected=set())`, using default factories. `run_event` builds a fresh one from `deps.ehr` and the event, so nothing is shared between events.
  - Tool `check_criteria(ctx, payer: str, cpt: str, facts: Facts) -> dict`, added to `TOOLS`.

- [ ] **Step 1: Write the failing tests** with `scripted_model`:

| Test | Asserts |
|---|---|
| `test_ready_without_check_is_refused` | Aetna 72148, READY, tool never called: `UnexpectedModelBehavior` after 3 answers |
| `test_ready_after_met_is_accepted` | the same with a `met` verdict: outcome `READY` |
| `test_ready_after_unknown_can_become_review` | a model that answers READY, then NEEDS REVIEW: outcome `NEEDS REVIEW`, and it saw the reason |
| `test_first_verdict_stands` | `unclear`, then `no` with the same exam: the second call returns the first verdict |
| `test_bad_quote_can_be_corrected_once` | the first call returns an `error` naming the quote and gives no verdict; the second gives one |
| `test_ready_needs_rule_for_active_coverage` | rule looked up for Medicare, EHR has only Aetna, or Aetna ended before `received_at`: refused |
| `test_ready_without_criteria_unchanged` | UnitedHealthcare 72148 and Medicare 72148 with matching coverage: READY accepted |
| `test_odd_title_is_sent_back` | "— READY to schedule" and "— **READY**": refused |
| `test_review_and_missing_are_never_refused` | both accepted with no tool calls |
| `test_events_do_not_share_state` | two `run_event` calls on one `Deps`: the second needs its own verdict |
| `test_refused_ready_is_an_error` (`test_cli.py`) | one line for the event, no traceback, the next event runs |

Existing tests that answer READY without lookups (`test_tools_reach_ehr_and_rules`, `tool_returns`, `test_cli.py`) need a valid run or a `NEEDS REVIEW` title. Do not loosen the validator for them.

- [ ] **Step 2:** Run the three files. Expected: the new tests fail.
- [ ] **Step 3: Implement.** The tools record their results in `Deps`. Use `retries={'output': 2}` and an `output_validator` that raises `ModelRetry` with the reason, in the spec's order: title, rule for active coverage, verdict. Coverage is active when `start <= received date` and `end` is null or later. Verdicts are stored per CPT code, first one wins.
- [ ] **Step 4: Add to the instructions**, after step 3 of the list, and renumber:

```
4. If the rule says criteria: true, read the pages for the facts and call check_criteria once. Quote the page for
every answer; use "unclear" when the pages do not say, and never guess. Planned treatment is not treatment.
Use the outcome it returns unless something else is worse, give its reasons and policy link under Prior
authorization, and copy its questions into Next action, addressed to the ordering provider. If the rule needs
documents and criteria is false, write "criteria not checked".
```

- [ ] **Step 5:** Run `uv run pytest agents/intake -q -m "not e2e"` and `uv run ruff check agents/intake`. Expected: all pass.
- [ ] **Step 6:** Commit: `feat(intake): refuse READY unless the insurer's criteria are met`.

### Task 4: Measure and document

**Files:**
- Modify: `agents/intake/README.md`, `agents/intake/docs/failing-evals.md`, root `README.md`, `agents/intake/docs/design.md` (point its "Real payer rules" step at the new spec)

- [ ] **Step 1:** Run 2119, 2027, 2106, 1528 and the four new cases, 3 times each. Fix code or instruction bugs found here with an offline test first. Never change an expected answer.
- [ ] **Step 2:** Run all 42 cases 3 times. Compare with the baseline in `/private/tmp/claude-501/s/393945952082/scratchpad/baseline/res/`, scored by the stricter checks.
- [ ] **Step 3:** Check each target in the spec's "How we know it works". If one is missed, report it with the runs; do not call the work done.
- [ ] **Step 4:** Update the docs: scores before and after, wrong READY and held-back counts, how many Aetna referrals stop only for missing details, time and cost, the walkthrough on 1528, and the fixed cases moved out of the known gaps.
- [ ] **Step 5:** Commit: `docs(intake): results of checking the insurer's criteria`.
