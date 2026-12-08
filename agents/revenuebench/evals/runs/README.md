# RevenueBench runs

Results from the benchmark's own grader (`verifier/reward.txt`). Harbor's job output stays local and gitignored; only
scores, times and costs are recorded here, with no task text, rubric text or judge reports.

## 2026-12-08: 10 tasks in parallel, habits round 1

- Job `2026-12-08__14-55-51`, `HabitsAgent` at `adcfcfb` (habits round 1, see [diagnosis.md](diagnosis.md)),
  model `openai-codex:gpt-6.1-terra`, `-k 1 -n 10`: one trial per task, all 10 at once.
- Tasks: the first 10 alphabetically that are not a dev task, a held-out task or `prepare-rep-one-on-ones` (grader bug).
  None of them was used to write the prompt. Judge verdicts were not read; these tasks are outside the dev set.
- Wall time 4 min 49 s for the whole job. No trial errors at 10 parallel trials: no Codex rate limiting and no
  memory pressure (each task container used under 200 MB).

| task | reward | ungated | late msgs | agent s | in tok | out tok | agent $ |
|---|---|---|---|---|---|---|---|
| forecast-my-book | 1.00 | 1.00 | 3/3 | 193 | 323,039 | 7,775 | 0.16 |
| draft-multitouch-sequence | 0.91 | - | - | 66 | 94,948 | 2,797 | 0.04 |
| draft-outbound-first-touch | 0.91 | 0.91 | 3/3 | 124 | 139,086 | 3,727 | 0.04 |
| draft-deployment-plan | 0.88 | 0.88 | 3/3 | 151 | 158,901 | 6,024 | 0.06 |
| build-roi-business-case | 0.87 | 0.87 | 3/3 | 140 | 156,636 | 6,108 | 0.08 |
| build-target-list-by-upside | 0.76 | - | - | 66 | 132,728 | 2,870 | 0.05 |
| choose-account-play | 0.75 | - | - | 68 | 89,216 | 2,765 | 0.04 |
| inspect-team-forecast | 0.74 | - | - | 99 | 198,708 | 4,433 | 0.06 |
| diagnose-forecast-accuracy | 0.54 | - | - | 87 | 64,783 | 3,973 | 0.04 |
| audit-deal-stages | 0.03 | - | - | 58 | 89,219 | 2,335 | 0.03 |

- Mean reward 0.74 over 10 trials; 1 of 10 passes every check (forecast-my-book).
- The 4 tasks with late messages (and critical items) got every message and failed no critical item; their mean is
  0.92. The other 6 belong to grading families without late messages or critical items ("-" above); their mean is 0.62.
- Agent cost $0.60 for the job, API-equivalent; billed to the Codex subscription, not charged. Judge cost unknown: the
  grader does not log it.
- audit-deal-stages scored 0.03. Its judge verdicts were not read (not a dev task), so the cause is not known here.
- One trial per task, so each row is a single draw. This is not a leaderboard number (36 tasks x 3 runs).
