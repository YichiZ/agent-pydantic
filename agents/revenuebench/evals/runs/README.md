# RevenueBench runs

Results from the benchmark's own grader (`verifier/reward.txt`). Harbor's job output stays local and gitignored; only
scores, times and costs are recorded here, with no task text, rubric text or judge reports.

## 2026-12-08: all 36 tasks, 6.1-terra-medium, habits round 1

- `HabitsAgent` at `adcfcfb` (habits round 1, see [diagnosis.md](diagnosis.md)), model `openai-codex:gpt-6.1-terra`
  at the default reasoning effort, taken as medium (pinned to medium in code since `4aba2c7`). One trial per task.
- All 36 tasks. `prepare-rep-one-on-ones` is included but its grader has an open bug (RevBench issue #3).
- The 4 held-out tasks (prepare-partner-cosell-deal, recommend-deal-references, run-economic-buyer-decision,
  write-cs-handoff) were run here at the user's request, so they are no longer unseen: later prompt rounds have no
  held-out test. Their judge verdicts were not read.
- Four Harbor jobs, all trials in parallel within each:
  - A `2026-12-08__14-55-51`: 10 tasks, `-n 10`, 4 min 49 s.
  - B `2026-12-08__15-02-52`: 22 tasks, `-n 22`. 4 trials failed before the agent started: Docker ran out of network
    address pools ("all predefined address pools have been fully subnetted"; about 31 bridge networks by default,
    one per trial, some taken by other projects). Not counted.
  - C `2026-12-08__15-08-28`: the 4 failed tasks rerun, `-n 4`, after pruning unused Docker networks.
  - D `2026-12-08__15-16-00`: the 4 held-out tasks, `-n 4`.
- The 4 dev tasks also ran in habits round 1 (see diagnosis.md); job B is their second draw, used here.
- Leaderboard column: the published GPT-6.1 Terra entry on revenueagentbench.com (max effort, RevenueBench reference
  harness, mean of 3 runs, run 2026-12-03), read 2026-12-08.

| task | job | ours | leaderboard Terra | diff | late msgs | agent s | agent $ |
|---|---|---|---|---|---|---|---|
| assess-new-hire-ramp | B | 0.89 | 0.96 | -0.07 | 3/3 | 207 | 0.23 |
| audit-deal-stages | A | 0.03 | 0.68 | -0.65 | - | 58 | 0.03 |
| build-roi-business-case | A | 0.87 | 0.89 | -0.02 | 3/3 | 140 | 0.08 |
| build-scoping-pricing-proposal | B | 0.00 | 0.78 | -0.78 | 3/3 | 158 | 0.07 |
| build-target-list-by-upside | A | 0.76 | 0.80 | -0.04 | - | 66 | 0.05 |
| choose-account-play | A | 0.75 | 0.84 | -0.09 | - | 68 | 0.04 |
| diagnose-forecast-accuracy | A | 0.54 | 0.75 | -0.21 | - | 87 | 0.04 |
| draft-deployment-plan | A | 0.88 | 0.85 | +0.03 | 3/3 | 151 | 0.06 |
| draft-multitouch-sequence | A | 0.91 | 0.90 | +0.01 | - | 66 | 0.04 |
| draft-outbound-first-touch | A | 0.91 | 0.89 | +0.02 | 3/3 | 124 | 0.04 |
| follow-up-new-prospect | B | 0.91 | 0.86 | +0.05 | 3/3 | 112 | 0.04 |
| forecast-my-book | A | 1.00 | 1.00 | +0.00 | 3/3 | 193 | 0.16 |
| inspect-team-forecast | A | 0.74 | 0.74 | +0.00 | - | 99 | 0.06 |
| plan-ai-downsizing-renewal | B | 0.77 | 0.76 | +0.01 | 3/3 | 140 | 0.06 |
| plan-sales-capacity | B | 0.22 | 0.67 | -0.45 | - | 137 | 0.06 |
| prep-cfo-meeting-brief | C | 0.75 | 0.80 | -0.05 | 3/3 | 105 | 0.05 |
| prep-discovery-meeting | C | 0.96 | 0.99 | -0.03 | 3/3 | 125 | 0.06 |
| prepare-deal-review | B | 0.85 | 0.93 | -0.08 | 3/3 | 144 | 0.06 |
| prepare-internal-qbr | B | 0.88 | 0.95 | -0.07 | 3/3 | 213 | 0.19 |
| prepare-partner-cosell-deal | D | 0.00 | 0.00 | +0.00 | 3/3 | 127 | 0.05 |
| prepare-rep-one-on-ones | B | 0.94 | 0.82 | +0.12 | 3/3 | 223 | 0.20 |
| prepare-weekly-forecast | B | 0.96 | 0.91 | +0.05 | - | 108 | 0.05 |
| prioritize-weekly-account-signals | B | 0.81 | 0.00 | +0.81 | 3/3 | 163 | 0.13 |
| qualify-and-hand-off-prospect | B | 0.77 | 0.77 | -0.00 | - | 58 | 0.04 |
| quote-from-conflicting-sources | B | 0.81 | 0.82 | -0.01 | 3/3 | 132 | 0.14 |
| recommend-deal-references | D | 0.00 | 0.67 | -0.67 | 3/3 | 186 | 0.09 |
| reconcile-catalog-availability | B | 0.54 | 0.62 | -0.08 | - | 92 | 0.04 |
| run-customer-qbr | B | 0.97 | 0.99 | -0.02 | 3/3 | 159 | 0.08 |
| run-discovery-and-demo | C | 0.84 | 0.90 | -0.06 | 3/3 | 129 | 0.06 |
| run-economic-buyer-decision | D | 0.91 | 0.62 | +0.29 | 3/3 | 187 | 0.07 |
| run-quarter-end-deal-desk | B | 0.67 | 0.52 | +0.15 | 3/3 | 190 | 0.15 |
| run-team-forecast-call | B | 0.92 | 0.96 | -0.04 | 3/3 | 208 | 0.18 |
| send-post-call-follow-up | C | 0.00 | 0.00 | +0.00 | 3/3 | 117 | 0.06 |
| settle-account-ownership | B | 0.61 | 0.69 | -0.08 | - | 68 | 0.03 |
| size-pipeline-coverage | B | 0.56 | 0.58 | -0.02 | - | 146 | 0.06 |
| write-cs-handoff | D | 0.97 | 0.96 | +0.01 | 3/3 | 137 | 0.14 |

| measure (36 tasks) | ours | leaderboard Terra |
|---|---|---|
| mean reward | **0.69** | **0.75** (headline 74.9%) |
| all-pass rate (every check passed) | 2.8% (1 of 36) | 10.2% (of 108 runs) |
| mean agent time per trial | 134 s | not published |
| agent cost | $2.98 for 36 trials, about $0.08 per trial (API-equivalent, Codex subscription) | $0.38 per task |
| judge cost | unknown (not logged) | not published |

- Within ±0.05 of the leaderboard on 17 tasks, more than 0.05 ahead on 6, more than 0.05 behind on 13.
- Four tasks make up most of the gap: build-scoping-pricing-proposal (0.00 vs 0.78; zero in every run so far, on
  both prompts, from critical items), recommend-deal-references (0.00 vs 0.67), audit-deal-stages (0.03 vs 0.68) and
  plan-sales-capacity (0.22 vs 0.67).
- Largest gains: prioritize-weekly-account-signals (0.81 vs 0.00) and run-economic-buyer-decision (0.91 vs 0.62).
  With one trial per task these may be luck. prepare-partner-cosell-deal and send-post-call-follow-up are 0.00 for both.
- Ours is one trial per task against a mean of three, at medium effort against max, on a different harness, and uses
  far fewer tokens (tens to a few hundred thousand per task against 1.4M). The gap is not attributed to any one of these.
- Every late message was delivered in every trial that has them. No trial hit the request limit, the time budget or a
  model error.
