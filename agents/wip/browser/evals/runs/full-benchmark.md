# Full benchmark runs

Runs of the browser agent on many tasks of BU Bench V2.1 (200 tasks, `bu2-001` to `bu2-200`). Only scores and
numbers are recorded here: no task text, no rubric items, no judge evidence. The per-task lines with the judge's
evidence stay in `../.reports/` (gitignored, local only).

## 2026-12-30: gpt-6.3-astra at medium effort on the Codex subscription, tasks 40 to 80, 20 at once

**Mean score 0.53** over all 41 tasks, none failed. One trial each. Agent run time 356 s per task on average. Agent cost
**$41.23 notional**, not spent. Judge cost $1.50, spent on the OpenAI API key.

### Parameters

As in the extra-high run in the next section, except:

| | |
|---|---|
| Repo commit | `11816e6` plus the `6.3-astra-medium-codex` config entry |
| Command | `uv run --env-file .env python -m agents.wip.browser.evals.run --model 6.3-astra-medium-codex --tasks 40-80 --concurrency 20 --save agents/wip/browser/evals/.reports/2026-12-30-astra63-medium-c20-40-80.jsonl` |
| When | 2026-12-30 06:39 to 07:23 UTC, wall time 2,635 s. No rerun needed. |
| Agent model | `openai-codex:gpt-6.3-astra`, reasoning effort `medium` |

### Results

Terra is the mean of its three rounds at 20 at once.

| Tasks | Run | Mean score | Agent run time, mean | Model requests | Agent cost per task (notional) | Judge cost per task |
|---|---|---|---|---|---|---|
| All 41 | Astra, medium | 0.53 | 356 s | 34.4 | $1.006 | $0.036 |
| All 41 | Astra, extra high, failures as 0 | 0.56 | | | | |
| All 41 | Terra | 0.35 | 58 s | 9.3 | $0.022 | $0.020 |
| The 37 extra high finished | Astra, medium | 0.52 | 296 s | 29.3 | $0.823 | $0.034 |
| The 37 extra high finished | Astra, extra high | 0.62 | 1,192 s | 79.8 | $3.071 | $0.047 |
| The 37 extra high finished | Terra | 0.34 | 58 s | 9.5 | $0.022 | $0.020 |

- **Medium minus terra, all 41:** +0.17 (95% interval +0.09 to +0.26; 22 up, 11 down, 8 within 0.005).
- **Extra high minus medium, the 37:** +0.10 (95% interval +0.02 to +0.18; 18 up, 7 down, 12 within 0.005).
- **Extra high minus medium, all 41, failures as 0:** +0.03 (95% interval -0.07 to +0.13).
- Medium finished the four tasks extra high failed twice: `040` 0.10, `050` 0.86, `071` 0.54, `079` 0.92.
- One trial per task at each Astra effort. Extra high got one rerun of its failures; medium had none.

### Per-task results

| Task | Medium | Extra high | Terra, mean of 3 | Agent run time | Model requests | Agent cost (notional) | Judge cost |
|---|---|---|---|---|---|---|---|
| `bu2-040` | 0.10 | failed | 0.10 | 705 s | 137 | $2.71 | $0.024 |
| `bu2-041` | 0.18 | 0.18 | 0.18 | 105 s | 8 | $0.27 | $0.027 |
| `bu2-042` | 0.75 | 1.00 | 0.83 | 876 s | 67 | $1.73 | $0.056 |
| `bu2-043` | 1.00 | 0.82 | 0.89 | 400 s | 58 | $1.40 | $0.036 |
| `bu2-044` | 0.00 | 0.00 | 0.02 | 119 s | 24 | $0.35 | $0.007 |
| `bu2-045` | 0.56 | 0.71 | 0.74 | 559 s | 61 | $1.90 | $0.056 |
| `bu2-046` | 0.36 | 0.58 | 0.37 | 261 s | 43 | $0.77 | $0.050 |
| `bu2-047` | 0.00 | 0.28 | 0.00 | 78 s | 13 | $0.22 | $0.010 |
| `bu2-048` | 0.20 | 0.50 | 0.39 | 654 s | 59 | $1.75 | $0.072 |
| `bu2-049` | 0.42 | 0.42 | 0.15 | 939 s | 99 | $3.46 | $0.080 |
| `bu2-050` | 0.86 | failed | 0.63 | 728 s | 72 | $2.83 | $0.062 |
| `bu2-051` | 0.28 | 0.28 | 0.14 | 72 s | 5 | $0.18 | $0.025 |
| `bu2-052` | 0.86 | 0.86 | 0.59 | 403 s | 31 | $0.97 | $0.040 |
| `bu2-053` | 0.38 | 0.80 | 0.13 | 939 s | 72 | $2.89 | $0.087 |
| `bu2-054` | 1.00 | 1.00 | 0.54 | 504 s | 37 | $1.46 | $0.054 |
| `bu2-055` | 0.87 | 0.82 | 0.17 | 977 s | 102 | $3.88 | $0.062 |
| `bu2-056` | 0.18 | 0.40 | 0.06 | 24 s | 5 | $0.07 | $0.016 |
| `bu2-057` | 1.00 | 0.90 | 0.40 | 175 s | 21 | $0.48 | $0.031 |
| `bu2-058` | 0.82 | 1.00 | 0.29 | 92 s | 8 | $0.24 | $0.034 |
| `bu2-059` | 0.10 | 0.82 | 0.10 | 94 s | 24 | $0.31 | $0.011 |
| `bu2-060` | 1.00 | 1.00 | 0.26 | 280 s | 18 | $0.76 | $0.045 |
| `bu2-061` | 0.14 | 0.14 | 0.14 | 142 s | 9 | $0.10 | $0.003 |
| `bu2-062` | 0.80 | 0.75 | 0.49 | 172 s | 14 | $0.25 | $0.025 |
| `bu2-063` | 0.07 | 0.45 | 0.07 | 47 s | 12 | $0.14 | $0.009 |
| `bu2-064` | 0.68 | 0.68 | 0.69 | 130 s | 25 | $0.40 | $0.037 |
| `bu2-065` | 0.34 | 0.50 | 0.41 | 256 s | 23 | $0.71 | $0.044 |
| `bu2-066` | 0.70 | 0.34 | 0.21 | 47 s | 8 | $0.20 | $0.050 |
| `bu2-067` | 0.36 | 0.52 | 0.45 | 1513 s | 63 | $1.95 | $0.032 |
| `bu2-068` | 1.00 | 1.00 | 0.80 | 41 s | 5 | $0.14 | $0.009 |
| `bu2-069` | 0.16 | 0.64 | 0.24 | 149 s | 29 | $0.56 | $0.018 |
| `bu2-070` | 0.86 | 0.26 | 0.08 | 115 s | 15 | $0.34 | $0.040 |
| `bu2-071` | 0.54 | failed | 0.57 | 2012 s | 94 | $4.49 | $0.078 |
| `bu2-072` | 0.58 | 0.70 | 0.62 | 102 s | 11 | $0.26 | $0.025 |
| `bu2-073` | 0.38 | 0.90 | 0.35 | 235 s | 30 | $0.55 | $0.022 |
| `bu2-074` | 0.12 | 0.34 | 0.11 | 21 s | 4 | $0.07 | $0.008 |
| `bu2-075` | 1.00 | 1.00 | 1.00 | 36 s | 4 | $0.07 | $0.008 |
| `bu2-076` | 0.44 | 0.89 | 0.06 | 240 s | 44 | $1.03 | $0.078 |
| `bu2-077` | 0.30 | 0.40 | 0.00 | 22 s | 6 | $0.11 | $0.012 |
| `bu2-078` | 1.00 | 0.77 | 0.08 | 115 s | 24 | $0.42 | $0.034 |
| `bu2-079` | 0.92 | failed | 0.80 | 206 s | 25 | $0.73 | $0.068 |
| `bu2-080` | 0.39 | 0.39 | 0.39 | 15 s | 2 | $0.04 | $0.010 |

## 2026-12-29: gpt-6.3-astra at extra-high effort on the Codex subscription, tasks 40 to 80, 20 at once

**Mean score 0.62** over the 37 tasks judged, **0.56** over all 41 with the four failures counted as 0. One trial each,
after one rerun of the failures. Agent run time 1,192 s per judged task on average. Agent cost **$113.64 notional**, not
spent. Judge cost $1.73, spent on the OpenAI API key.

### Parameters

As in the 2026-11-27 runs below, except:

| | |
|---|---|
| Repo commit | `11816e6` plus the `6.3-astra-xhigh-codex` config entry |
| Command | `uv run --env-file .env python -m agents.wip.browser.evals.run --model 6.3-astra-xhigh-codex --tasks 40-80 --concurrency 20 --save agents/wip/browser/evals/.reports/2026-12-29-astra63-xhigh-c20-40-80.jsonl`, then the same again for the failures |
| When | 2026-12-30 02:34 to 04:02 UTC, wall time 5,258 s. Rerun: 04:02 to 05:02 UTC, wall time 3,602 s. |
| Agent model | `openai-codex:gpt-6.3-astra`, reasoning effort `xhigh`. The terra runs used that model's default effort. |

### Results

Terra is the mean of the three rounds in the next section.

| Tasks | Run | Mean score | Agent run time, mean | Model requests | Agent cost per task (notional) | Judge cost per task |
|---|---|---|---|---|---|---|
| The 37 judged | Astra, extra high | 0.62 | 1,192 s | 79.8 | $3.071 | $0.047 |
| The 37 judged | Terra | 0.34 | 58 s | 9.5 | $0.022 | $0.020 |
| All 41, failures as 0 | Astra, extra high | 0.56 | | | | |
| All 41 | Terra | 0.35 | | | | |

- **Astra minus terra, 37 judged tasks:** +0.29 (95% interval +0.21 to +0.37; 29 up, 4 down, 4 within 0.005).
- **Astra minus terra, all 41, failures as 0:** +0.21 (95% interval +0.10 to +0.31).
- **Failed twice:** `040` and `050` on the 200-request limit, `071` on the 3600-s limit, `079` on a text encoding error (an
  unpaired surrogate). On the first pass `047`, `048` and `067` also hit the 3600-s limit and `074` got an overloaded error.
- The time and tokens of failed attempts are not recorded, so the totals are too low.
- Model and effort both differ from the terra runs, so this does not show how much each contributes. One trial per task.

### Per-task results

| Task | Astra | Terra, mean of 3 | Agent run time | Model requests | Agent cost (notional) | Judge cost |
|---|---|---|---|---|---|---|
| `bu2-040` | failed | 0.10 | | | | |
| `bu2-041` | 0.18 | 0.18 | 445 s | 55 | $1.27 | $0.033 |
| `bu2-042` | 1.00 | 0.83 | 1049 s | 87 | $3.40 | $0.059 |
| `bu2-043` | 0.82 | 0.89 | 3344 s | 149 | $6.24 | $0.052 |
| `bu2-044` | 0.00 | 0.02 | 335 s | 51 | $1.07 | $0.011 |
| `bu2-045` | 0.71 | 0.74 | 1947 s | 139 | $7.65 | $0.075 |
| `bu2-046` | 0.58 | 0.37 | 1511 s | 147 | $4.95 | $0.066 |
| `bu2-047` | 0.28 | 0.00 | 3401 s | 174 | $5.57 | $0.053 |
| `bu2-048` | 0.50 | 0.39 | 2884 s | 181 | $7.90 | $0.084 |
| `bu2-049` | 0.42 | 0.15 | 1600 s | 119 | $5.58 | $0.077 |
| `bu2-050` | failed | 0.63 | | | | |
| `bu2-051` | 0.28 | 0.14 | 113 s | 9 | $0.28 | $0.029 |
| `bu2-052` | 0.86 | 0.59 | 1294 s | 133 | $5.60 | $0.054 |
| `bu2-053` | 0.80 | 0.13 | 3316 s | 91 | $4.75 | $0.084 |
| `bu2-054` | 1.00 | 0.54 | 1183 s | 99 | $4.92 | $0.069 |
| `bu2-055` | 0.82 | 0.17 | 1207 s | 90 | $4.96 | $0.075 |
| `bu2-056` | 0.40 | 0.06 | 556 s | 81 | $2.46 | $0.038 |
| `bu2-057` | 0.90 | 0.40 | 299 s | 33 | $1.06 | $0.036 |
| `bu2-058` | 1.00 | 0.29 | 256 s | 30 | $0.72 | $0.041 |
| `bu2-059` | 0.82 | 0.10 | 1584 s | 120 | $3.97 | $0.059 |
| `bu2-060` | 1.00 | 0.26 | 323 s | 22 | $1.02 | $0.048 |
| `bu2-061` | 0.14 | 0.14 | 310 s | 34 | $0.45 | $0.009 |
| `bu2-062` | 0.75 | 0.49 | 2316 s | 35 | $1.04 | $0.040 |
| `bu2-063` | 0.45 | 0.07 | 1508 s | 139 | $4.36 | $0.053 |
| `bu2-064` | 0.68 | 0.69 | 352 s | 32 | $0.72 | $0.025 |
| `bu2-065` | 0.50 | 0.41 | 2025 s | 64 | $2.12 | $0.058 |
| `bu2-066` | 0.34 | 0.21 | 968 s | 61 | $2.63 | $0.064 |
| `bu2-067` | 0.52 | 0.45 | 2956 s | 108 | $4.97 | $0.052 |
| `bu2-068` | 1.00 | 0.80 | 111 s | 10 | $0.33 | $0.016 |
| `bu2-069` | 0.64 | 0.24 | 676 s | 32 | $0.64 | $0.014 |
| `bu2-070` | 0.26 | 0.08 | 1141 s | 98 | $2.75 | $0.053 |
| `bu2-071` | failed | 0.57 | | | | |
| `bu2-072` | 0.70 | 0.62 | 324 s | 18 | $0.58 | $0.024 |
| `bu2-073` | 0.90 | 0.35 | 1144 s | 123 | $4.20 | $0.044 |
| `bu2-074` | 0.34 | 0.11 | 923 s | 122 | $5.23 | $0.045 |
| `bu2-075` | 1.00 | 1.00 | 33 s | 6 | $0.13 | $0.009 |
| `bu2-076` | 0.89 | 0.06 | 1128 s | 102 | $4.62 | $0.069 |
| `bu2-077` | 0.40 | 0.00 | 1206 s | 118 | $4.27 | $0.067 |
| `bu2-078` | 0.77 | 0.08 | 314 s | 37 | $1.13 | $0.037 |
| `bu2-079` | failed | 0.80 | | | | |
| `bu2-080` | 0.39 | 0.39 | 20 s | 4 | $0.08 | $0.010 |

## 2026-12-29: gpt-6.1-terra on the Codex subscription, tasks 40 to 80, three rounds, 20 at once

**Mean score 0.35** over 41 tasks and three rounds (0.365, 0.350, 0.349). Agent run time 58 s per task on average.
Agent cost **$2.72 notional**, not spent. Judge cost $2.52, spent on the OpenAI API key.

### Parameters

As in the 2026-11-27 runs below, except:

| | |
|---|---|
| Repo commit | `b4fb0ec` |
| Command | `uv run --env-file .env python -m agents.wip.browser.evals.run --model 6.1-terra-codex --tasks 40-80 --concurrency 20 --save agents/wip/browser/evals/.reports/2026-12-29-terra-c20-40-80-r1.jsonl`, then `-r2` and `-r3`, one round after another |
| When | 2026-12-30 01:54 to 02:18 UTC. Wall time 413 s, 342 s and 343 s, plus 349 s for the rerun in round 1. |

### Results

| Round | Mean score | Agent run time, mean | Agent run time, median | Model requests | Agent cost, total (notional) | Judge cost, total |
|---|---|---|---|---|---|---|
| 1 | 0.365 | 60 s | 48 s | 9.3 | $0.95 | $0.85 |
| 2 | 0.350 | 57 s | 45 s | 9.5 | $0.91 | $0.85 |
| 3 | 0.349 | 56 s | 44 s | 9.1 | $0.86 | $0.82 |

- **Run-to-run variation:** 16 of the 41 tasks scored the same in all three rounds. The median gap between a task's best
  and worst round was 0.08; two tasks had a gap of 0.3 or more (`057`, `062`).
- **Failures:** four in round 1, all judged in one rerun: model request timeouts on `048`, `075`, `076` and a judge error on
  `053`. None in rounds 2 and 3. The time and tokens of failed attempts are not recorded.
- **Against 40 at once the same day:** +0.06 (95% interval -0.00 to +0.12), and 58 s against 72 s per task.
- **Against November, 5 at once:** -0.01 (95% interval -0.05 to +0.03), and 58 s against 63 s per task.

### Per-task results

Time, requests and costs are means over the three rounds.

| Task | Round 1 | Round 2 | Round 3 | Mean score | Agent run time | Model requests | Agent cost (notional) | Judge cost |
|---|---|---|---|---|---|---|---|---|
| `bu2-040` | 0.10 | 0.10 | 0.10 | 0.10 | 50 s | 11.3 | $0.012 | $0.005 |
| `bu2-041` | 0.18 | 0.18 | 0.18 | 0.18 | 16 s | 4.0 | $0.005 | $0.017 |
| `bu2-042` | 0.86 | 0.86 | 0.78 | 0.83 | 53 s | 9.0 | $0.026 | $0.029 |
| `bu2-043` | 0.94 | 0.94 | 0.79 | 0.89 | 93 s | 19.3 | $0.033 | $0.028 |
| `bu2-044` | 0.05 | 0.00 | 0.00 | 0.02 | 26 s | 6.7 | $0.011 | $0.007 |
| `bu2-045` | 0.74 | 0.74 | 0.74 | 0.74 | 110 s | 15.3 | $0.033 | $0.023 |
| `bu2-046` | 0.38 | 0.22 | 0.50 | 0.37 | 80 s | 12.3 | $0.015 | $0.026 |
| `bu2-047` | 0.00 | 0.00 | 0.00 | 0.00 | 30 s | 6.0 | $0.007 | $0.006 |
| `bu2-048` | 0.48 | 0.41 | 0.29 | 0.39 | 139 s | 11.0 | $0.034 | $0.030 |
| `bu2-049` | 0.20 | 0.04 | 0.20 | 0.15 | 95 s | 16.0 | $0.035 | $0.031 |
| `bu2-050` | 0.68 | 0.60 | 0.62 | 0.63 | 87 s | 9.7 | $0.052 | $0.037 |
| `bu2-051` | 0.16 | 0.10 | 0.16 | 0.14 | 12 s | 3.0 | $0.005 | $0.014 |
| `bu2-052` | 0.54 | 0.58 | 0.66 | 0.59 | 117 s | 12.7 | $0.031 | $0.033 |
| `bu2-053` | 0.10 | 0.10 | 0.18 | 0.13 | 41 s | 7.0 | $0.035 | $0.030 |
| `bu2-054` | 0.64 | 0.45 | 0.52 | 0.54 | 183 s | 21.3 | $0.090 | $0.052 |
| `bu2-055` | 0.12 | 0.20 | 0.20 | 0.17 | 52 s | 8.3 | $0.023 | $0.015 |
| `bu2-056` | 0.06 | 0.06 | 0.06 | 0.06 | 15 s | 3.3 | $0.003 | $0.012 |
| `bu2-057` | 0.20 | 0.50 | 0.50 | 0.40 | 46 s | 8.3 | $0.011 | $0.017 |
| `bu2-058` | 0.26 | 0.36 | 0.26 | 0.29 | 95 s | 21.0 | $0.053 | $0.028 |
| `bu2-059` | 0.10 | 0.10 | 0.10 | 0.10 | 40 s | 9.3 | $0.008 | $0.008 |
| `bu2-060` | 0.32 | 0.26 | 0.20 | 0.26 | 54 s | 12.0 | $0.049 | $0.051 |
| `bu2-061` | 0.14 | 0.14 | 0.14 | 0.14 | 79 s | 4.0 | $0.002 | $0.005 |
| `bu2-062` | 0.34 | 0.80 | 0.34 | 0.49 | 184 s | 19.3 | $0.038 | $0.020 |
| `bu2-063` | 0.07 | 0.07 | 0.07 | 0.07 | 18 s | 6.0 | $0.004 | $0.011 |
| `bu2-064` | 0.68 | 0.56 | 0.82 | 0.69 | 94 s | 18.7 | $0.058 | $0.033 |
| `bu2-065` | 0.45 | 0.40 | 0.37 | 0.41 | 58 s | 6.7 | $0.032 | $0.043 |
| `bu2-066` | 0.40 | 0.12 | 0.12 | 0.21 | 14 s | 4.0 | $0.008 | $0.015 |
| `bu2-067` | 0.48 | 0.48 | 0.40 | 0.45 | 68 s | 10.7 | $0.020 | $0.035 |
| `bu2-068` | 0.80 | 0.80 | 0.80 | 0.80 | 21 s | 5.3 | $0.012 | $0.008 |
| `bu2-069` | 0.24 | 0.24 | 0.24 | 0.24 | 20 s | 6.3 | $0.006 | $0.009 |
| `bu2-070` | 0.24 | 0.00 | 0.00 | 0.08 | 20 s | 6.0 | $0.004 | $0.007 |
| `bu2-071` | 0.60 | 0.50 | 0.60 | 0.57 | 42 s | 5.0 | $0.017 | $0.029 |
| `bu2-072` | 0.58 | 0.70 | 0.58 | 0.62 | 88 s | 17.7 | $0.046 | $0.028 |
| `bu2-073` | 0.38 | 0.30 | 0.38 | 0.35 | 61 s | 9.7 | $0.014 | $0.019 |
| `bu2-074` | 0.12 | 0.12 | 0.09 | 0.11 | 11 s | 2.7 | $0.003 | $0.014 |
| `bu2-075` | 1.00 | 1.00 | 1.00 | 1.00 | 53 s | 14.7 | $0.036 | $0.013 |
| `bu2-076` | 0.06 | 0.06 | 0.06 | 0.06 | 27 s | 6.3 | $0.015 | $0.011 |
| `bu2-077` | 0.00 | 0.00 | 0.00 | 0.00 | 3 s | 1.0 | $0.001 | $0.009 |
| `bu2-078` | 0.08 | 0.08 | 0.08 | 0.08 | 28 s | 3.7 | $0.002 | $0.005 |
| `bu2-079` | 0.80 | 0.80 | 0.80 | 0.80 | 24 s | 5.7 | $0.017 | $0.019 |
| `bu2-080` | 0.39 | 0.39 | 0.39 | 0.39 | 12 s | 2.3 | $0.004 | $0.009 |

## 2026-12-29: gpt-6.1-terra on the Codex subscription, tasks 1 to 80, 40 at once

**Mean score 0.34** over 80 tasks (median 0.29), one trial each, every task judged after one rerun of nine failures.
Agent run time 94 s per task on average. Agent cost **$2.03 notional**, not spent. Judge cost $1.81, spent on the
OpenAI API key.

### Parameters

As in the 2026-11-27 runs below, except:

| | |
|---|---|
| Repo commit | `b4fb0ec` |
| Command | `uv run --env-file .env python -m agents.wip.browser.evals.run --model 6.1-terra-codex --tasks 1-80 --concurrency 40 --save agents/wip/browser/evals/.reports/2026-12-29-terra-c40-1-80.jsonl`, then the same with `--concurrency 9` for the failures |
| When | 2026-12-30 01:39 to 01:48 UTC, wall time 500 s. Rerun: 01:48 to 01:52 UTC, wall time 263 s. |

### Results

| Same tasks | Tasks | Mean score | Agent run time | Model requests | Agent cost, total (notional) | Judge cost, total |
|---|---|---|---|---|---|---|
| This run, 40 at once | 1 to 80 | 0.34 | 94 s | 10.4 | $2.03 | $1.81 |
| 2026-11-27, 5 at once | 1 to 80 | 0.38 | 72 s | 11.7 | $3.28 | $2.03 |
| This run, 40 at once | 41 to 80 | 0.30 | 71 s | 8.8 | $0.80 | $0.77 |
| Earlier on 2026-12-29, mostly 20 at once | 41 to 80 | 0.32 | 61 s | 9.4 | $0.91 | $0.84 |

- **Against November:** -0.04 (95% interval -0.09 to -0.00; 21 up, 29 down, 30 tied).
- **Against the run earlier the same day:** -0.02 (95% interval -0.07 to +0.03; 9 up, 8 down, 23 tied).
- **Failures at 40 at once:** nine of 80. Eight were model request timeouts (`045`, `055`, `062`, `063`, `064`, `069`,
  `072`, `073`) and one was a judge error (`036`). All nine were judged in the rerun at 9 at once.
- **The Mac:** free memory fell to 31% at the lowest, and the browsers used up to 11.6 GB.
- The runs differ in date as well as in concurrency, so they do not show what 40 at once does to the score.

### Per-task results

| Task | Score | Agent run time | Model requests | Agent cost (notional) | Judge cost |
|---|---|---|---|---|---|
| `bu2-001` | 0.00 | 80 s | 7 | $0.013 | $0.006 |
| `bu2-002` | 0.20 | 52 s | 6 | $0.010 | $0.024 |
| `bu2-003` | 0.54 | 122 s | 12 | $0.034 | $0.028 |
| `bu2-004` | 0.30 | 109 s | 12 | $0.014 | $0.028 |
| `bu2-005` | 0.16 | 72 s | 11 | $0.018 | $0.038 |
| `bu2-006` | 0.18 | 20 s | 4 | $0.006 | $0.020 |
| `bu2-007` | 0.00 | 71 s | 7 | $0.011 | $0.006 |
| `bu2-008` | 0.18 | 242 s | 30 | $0.091 | $0.034 |
| `bu2-009` | 0.34 | 146 s | 9 | $0.029 | $0.025 |
| `bu2-010` | 0.32 | 26 s | 3 | $0.008 | $0.018 |
| `bu2-011` | 0.71 | 127 s | 6 | $0.048 | $0.051 |
| `bu2-012` | 0.42 | 44 s | 9 | $0.024 | $0.018 |
| `bu2-013` | 0.12 | 14 s | 3 | $0.006 | $0.006 |
| `bu2-014` | 0.56 | 111 s | 8 | $0.030 | $0.033 |
| `bu2-015` | 0.68 | 203 s | 28 | $0.047 | $0.036 |
| `bu2-016` | 0.58 | 104 s | 15 | $0.042 | $0.039 |
| `bu2-017` | 0.74 | 103 s | 13 | $0.041 | $0.030 |
| `bu2-018` | 0.04 | 5 s | 1 | $0.004 | $0.004 |
| `bu2-019` | 0.50 | 308 s | 38 | $0.086 | $0.034 |
| `bu2-020` | 0.44 | 142 s | 13 | $0.052 | $0.043 |
| `bu2-021` | 0.32 | 211 s | 28 | $0.087 | $0.042 |
| `bu2-022` | 0.26 | 254 s | 10 | $0.048 | $0.042 |
| `bu2-023` | 0.18 | 16 s | 3 | $0.004 | $0.007 |
| `bu2-024` | 0.54 | 263 s | 28 | $0.052 | $0.047 |
| `bu2-025` | 0.08 | 19 s | 4 | $0.007 | $0.010 |
| `bu2-026` | 0.37 | 234 s | 23 | $0.050 | $0.022 |
| `bu2-027` | 0.62 | 18 s | 3 | $0.005 | $0.041 |
| `bu2-028` | 0.86 | 123 s | 8 | $0.032 | $0.024 |
| `bu2-029` | 0.28 | 91 s | 9 | $0.029 | $0.033 |
| `bu2-030` | 0.17 | 80 s | 7 | $0.011 | $0.017 |
| `bu2-031` | 0.70 | 157 s | 12 | $0.037 | $0.020 |
| `bu2-032` | 0.28 | 52 s | 13 | $0.028 | $0.031 |
| `bu2-033` | 0.78 | 186 s | 16 | $0.059 | $0.030 |
| `bu2-034` | 0.52 | 266 s | 21 | $0.061 | $0.043 |
| `bu2-035` | 0.18 | 41 s | 7 | $0.011 | $0.029 |
| `bu2-036` | 0.14 | 21 s | 5 | $0.007 | $0.010 |
| `bu2-037` | 0.70 | 142 s | 16 | $0.042 | $0.027 |
| `bu2-038` | 0.26 | 16 s | 2 | $0.007 | $0.008 |
| `bu2-039` | 0.43 | 294 s | 18 | $0.032 | $0.025 |
| `bu2-040` | 0.10 | 108 s | 11 | $0.010 | $0.004 |
| `bu2-041` | 0.18 | 11 s | 3 | $0.004 | $0.010 |
| `bu2-042` | 0.37 | 56 s | 9 | $0.019 | $0.034 |
| `bu2-043` | 0.94 | 237 s | 20 | $0.044 | $0.023 |
| `bu2-044` | 0.00 | 35 s | 7 | $0.008 | $0.005 |
| `bu2-045` | 0.74 | 80 s | 18 | $0.031 | $0.024 |
| `bu2-046` | 0.50 | 86 s | 12 | $0.015 | $0.025 |
| `bu2-047` | 0.00 | 44 s | 6 | $0.008 | $0.005 |
| `bu2-048` | 0.53 | 205 s | 9 | $0.028 | $0.033 |
| `bu2-049` | 0.20 | 74 s | 10 | $0.022 | $0.036 |
| `bu2-050` | 0.60 | 133 s | 10 | $0.050 | $0.039 |
| `bu2-051` | 0.16 | 11 s | 3 | $0.004 | $0.011 |
| `bu2-052` | 0.66 | 151 s | 13 | $0.032 | $0.026 |
| `bu2-053` | 0.30 | 46 s | 6 | $0.032 | $0.031 |
| `bu2-054` | 0.37 | 192 s | 13 | $0.053 | $0.043 |
| `bu2-055` | 0.12 | 35 s | 7 | $0.018 | $0.016 |
| `bu2-056` | 0.06 | 13 s | 3 | $0.003 | $0.013 |
| `bu2-057` | 0.44 | 73 s | 8 | $0.014 | $0.017 |
| `bu2-058` | 0.26 | 101 s | 23 | $0.051 | $0.030 |
| `bu2-059` | 0.10 | 82 s | 9 | $0.008 | $0.005 |
| `bu2-060` | 0.32 | 147 s | 24 | $0.083 | $0.063 |
| `bu2-061` | 0.14 | 90 s | 4 | $0.003 | $0.008 |
| `bu2-062` | 0.34 | 182 s | 19 | $0.038 | $0.023 |
| `bu2-063` | 0.07 | 21 s | 7 | $0.004 | $0.010 |
| `bu2-064` | 1.00 | 84 s | 22 | $0.063 | $0.028 |
| `bu2-065` | 0.34 | 61 s | 3 | $0.025 | $0.055 |
| `bu2-066` | 0.12 | 45 s | 6 | $0.011 | $0.014 |
| `bu2-067` | 0.20 | 66 s | 6 | $0.010 | $0.025 |
| `bu2-068` | 0.80 | 26 s | 5 | $0.012 | $0.009 |
| `bu2-069` | 0.24 | 20 s | 7 | $0.006 | $0.005 |
| `bu2-070` | 0.00 | 46 s | 7 | $0.005 | $0.005 |
| `bu2-071` | 0.06 | 52 s | 3 | $0.003 | $0.014 |
| `bu2-072` | 0.70 | 117 s | 19 | $0.052 | $0.022 |
| `bu2-073` | 0.38 | 60 s | 7 | $0.017 | $0.017 |
| `bu2-074` | 0.09 | 13 s | 3 | $0.002 | $0.009 |
| `bu2-075` | 0.12 | 23 s | 5 | $0.004 | $0.006 |
| `bu2-076` | 0.06 | 35 s | 4 | $0.003 | $0.006 |
| `bu2-077` | 0.00 | 20 s | 1 | $0.001 | $0.007 |
| `bu2-078` | 0.08 | 24 s | 3 | $0.002 | $0.004 |
| `bu2-079` | 0.20 | 23 s | 3 | $0.003 | $0.006 |
| `bu2-080` | 0.39 | 26 s | 3 | $0.003 | $0.011 |

## 2026-11-27: gpt-6.1-terra on the Codex subscription, all 200 tasks

**Mean score 0.38** over 200 tasks (median 0.32), one trial each, every task run and judged. Agent run time
11,115 s in all (mean 56 s per task). Agent cost **$7.12 notional**, not spent: the run was on the Codex
subscription. Judge cost $4.42, spent on the OpenAI API key.

### Parameters

As in the pilot section below, except:

| | |
|---|---|
| Repo commit | `2aefd79` for tasks 1 to 20, `bff31db` for tasks 21 to 200 (docs-only difference) |
| Command | `uv run --env-file .env python -m agents.wip.browser.evals.run --model 6.1-terra-codex --tasks 21-200 --concurrency 5 --save agents/wip/browser/evals/.reports/2026-11-27-terra-full.jsonl`, then the same with `--tasks all` to resume |
| When | Tasks 1 to 20: see the pilot. Tasks 21 to 200: 07:21:54 to 08:32:58 UTC, wall time 4,261 s. Resume: 11:52:01 to 12:08:25 UTC, wall time 982 s. |
| Wall time | 6,303 s over the four invocations, about 1 h 45 min, not counting the wait for the limit to reset |

### The usage limit

The 21-to-200 invocation judged 140 tasks and failed 40. Of the failures, 39 were the subscription's 5-hour usage
limit (HTTP 429 `usage_limit_reached`, plan `plus`, 300-minute window), first hit at about 08:29 UTC on `bu2-161`,
and 1 was a server-overloaded error (HTTP 503) on `bu2-146`. Failed tasks are not saved, so the resume after the
11:49 UTC reset ran exactly those 40, and all 40 were judged. No task ran on the API-key entry.

The window was at 100% after about 160 tasks ($5.86 of notional agent cost); how full it was before the first task
is not known. The weekly window stood at 16% at that point.

### Results by block of 20 tasks

Agent cost is **notional**: the API price of the tokens used. Judge cost was spent.

| Tasks | Mean score | Agent run time | Model requests | Agent cost (notional) | Judge cost |
|---|---|---|---|---|---|
| 1 to 20 | 0.43 | 1,563 s | 252 | $0.97 | $0.56 |
| 21 to 40 | 0.35 | 1,668 s | 274 | $0.96 | $0.55 |
| 41 to 60 | 0.36 | 1,642 s | 258 | $0.86 | $0.57 |
| 61 to 80 | 0.38 | 890 s | 153 | $0.49 | $0.34 |
| 81 to 100 | 0.32 | 873 s | 173 | $0.56 | $0.47 |
| 101 to 120 | 0.42 | 931 s | 198 | $0.58 | $0.36 |
| 121 to 140 | 0.37 | 921 s | 214 | $0.67 | $0.42 |
| 141 to 160 | 0.43 | 830 s | 233 | $0.69 | $0.30 |
| 161 to 180 | 0.41 | 1,163 s | 287 | $0.91 | $0.50 |
| 181 to 200 | 0.36 | 633 s | 177 | $0.43 | $0.34 |
| **Mean per task** | **0.38** | 56 s | 11.1 | $0.036 | $0.022 |
| **Total** | | 11,115 s | 2,219 | $7.12 | $4.42 |

Of 1,873 rubric items, 795 were met (42%). Seven tasks scored 0, 65 scored below 0.2, 19 scored 0.8 or more and
6 scored 1.0.

### What the run showed

- **The runs were short.** 2 to 44 model requests per task, and no task came near the 200-request or 3600-s limit:
  the longest agent run was 278 s.
- **Half the tasks stopped within 8 model requests**, and they scored about half as much: mean 0.27 for those 100,
  against 0.49 for the 100 that went on longer.
- **Sites blocked the browser in about half the tasks.** A keyword match on the judge's evidence (CAPTCHA, bot
  check, access denied, blocked and similar) flags 109 of 200 tasks. Their mean score is 0.36, against 0.41 for
  the other 91. Of the 100 early stops, 64 are flagged. The match is approximate: on tasks 1 to 20 it agrees with
  the hand count in the pilot on 12 of 13 tasks.
- **One trial per task.** There is no measure of run-to-run variation, and no solo run to show whether 5 browsers
  from one IP made the blocking worse.
- **Against the projection** in the pilot: judge cost $3.86 for the 180 tasks against about $5 projected, notional
  agent cost $6.15 against about $9, wall time 1.5 hours against 2.5 to 3.5.

### Per-task results, tasks 21 to 200

Tasks 1 to 20 are in the pilot table below.

| Task | Score | Agent run time | Model requests | Agent cost (notional) | Judge cost |
|---|---|---|---|---|---|
| `bu2-021` | 0.34 | 124 s | 22 | $0.074 | $0.032 |
| `bu2-022` | 0.36 | 134 s | 18 | $0.075 | $0.032 |
| `bu2-023` | 0.26 | 37 s | 3 | $0.008 | $0.016 |
| `bu2-024` | 0.52 | 221 s | 35 | $0.131 | $0.076 |
| `bu2-025` | 0.08 | 57 s | 5 | $0.010 | $0.008 |
| `bu2-026` | 0.37 | 43 s | 10 | $0.018 | $0.013 |
| `bu2-027` | 0.17 | 16 s | 3 | $0.009 | $0.018 |
| `bu2-028` | 0.78 | 97 s | 17 | $0.067 | $0.043 |
| `bu2-029` | 0.26 | 101 s | 14 | $0.049 | $0.025 |
| `bu2-030` | 0.17 | 58 s | 12 | $0.037 | $0.020 |
| `bu2-031` | 0.75 | 56 s | 11 | $0.048 | $0.031 |
| `bu2-032` | 0.30 | 52 s | 16 | $0.047 | $0.034 |
| `bu2-033` | 0.78 | 121 s | 18 | $0.073 | $0.047 |
| `bu2-034` | 0.44 | 215 s | 23 | $0.083 | $0.048 |
| `bu2-035` | 0.30 | 86 s | 14 | $0.051 | $0.035 |
| `bu2-036` | 0.14 | 26 s | 5 | $0.012 | $0.009 |
| `bu2-037` | 0.42 | 91 s | 23 | $0.097 | $0.034 |
| `bu2-038` | 0.26 | 17 s | 3 | $0.009 | $0.005 |
| `bu2-039` | 0.23 | 57 s | 9 | $0.036 | $0.025 |
| `bu2-040` | 0.10 | 58 s | 13 | $0.025 | $0.005 |
| `bu2-041` | 0.18 | 20 s | 5 | $0.007 | $0.026 |
| `bu2-042` | 0.86 | 63 s | 13 | $0.056 | $0.021 |
| `bu2-043` | 0.94 | 73 s | 16 | $0.035 | $0.036 |
| `bu2-044` | 0.00 | 27 s | 9 | $0.019 | $0.005 |
| `bu2-045` | 0.59 | 108 s | 19 | $0.046 | $0.024 |
| `bu2-046` | 0.38 | 45 s | 11 | $0.024 | $0.031 |
| `bu2-047` | 0.00 | 31 s | 10 | $0.019 | $0.006 |
| `bu2-048` | 0.46 | 194 s | 12 | $0.053 | $0.053 |
| `bu2-049` | 0.04 | 155 s | 15 | $0.039 | $0.032 |
| `bu2-050` | 0.60 | 149 s | 23 | $0.127 | $0.050 |
| `bu2-051` | 0.28 | 14 s | 3 | $0.011 | $0.015 |
| `bu2-052` | 0.74 | 173 s | 15 | $0.042 | $0.044 |
| `bu2-053` | 0.10 | 50 s | 7 | $0.038 | $0.032 |
| `bu2-054` | 0.52 | 181 s | 22 | $0.103 | $0.044 |
| `bu2-055` | 0.20 | 56 s | 8 | $0.039 | $0.018 |
| `bu2-056` | 0.18 | 10 s | 4 | $0.006 | $0.014 |
| `bu2-057` | 0.26 | 37 s | 11 | $0.024 | $0.020 |
| `bu2-058` | 0.26 | 82 s | 29 | $0.074 | $0.035 |
| `bu2-059` | 0.10 | 29 s | 10 | $0.014 | $0.008 |
| `bu2-060` | 0.52 | 145 s | 16 | $0.077 | $0.057 |
| `bu2-061` | 0.14 | 157 s | 4 | $0.006 | $0.005 |
| `bu2-062` | 0.87 | 65 s | 18 | $0.046 | $0.031 |
| `bu2-063` | 0.07 | 19 s | 6 | $0.016 | $0.007 |
| `bu2-064` | 0.68 | 85 s | 26 | $0.096 | $0.029 |
| `bu2-065` | 0.34 | 70 s | 5 | $0.035 | $0.054 |
| `bu2-066` | 0.12 | 8 s | 2 | $0.008 | $0.012 |
| `bu2-067` | 0.12 | 48 s | 14 | $0.038 | $0.017 |
| `bu2-068` | 0.90 | 28 s | 5 | $0.014 | $0.011 |
| `bu2-069` | 0.16 | 31 s | 7 | $0.018 | $0.006 |
| `bu2-070` | 0.32 | 36 s | 8 | $0.018 | $0.020 |
| `bu2-071` | 0.64 | 31 s | 2 | $0.015 | $0.020 |
| `bu2-072` | 0.70 | 74 s | 12 | $0.058 | $0.029 |
| `bu2-073` | 0.38 | 64 s | 9 | $0.029 | $0.018 |
| `bu2-074` | 0.09 | 18 s | 3 | $0.007 | $0.009 |
| `bu2-075` | 1.00 | 58 s | 13 | $0.036 | $0.012 |
| `bu2-076` | 0.06 | 29 s | 6 | $0.019 | $0.011 |
| `bu2-077` | 0.00 | 6 s | 2 | $0.002 | $0.013 |
| `bu2-078` | 0.08 | 32 s | 4 | $0.010 | $0.005 |
| `bu2-079` | 0.56 | 22 s | 5 | $0.018 | $0.024 |
| `bu2-080` | 0.39 | 7 s | 2 | $0.004 | $0.007 |
| `bu2-081` | 0.57 | 63 s | 7 | $0.060 | $0.031 |
| `bu2-082` | 0.22 | 18 s | 6 | $0.008 | $0.022 |
| `bu2-083` | 1.00 | 69 s | 6 | $0.035 | $0.028 |
| `bu2-084` | 0.12 | 16 s | 4 | $0.008 | $0.027 |
| `bu2-085` | 0.08 | 41 s | 7 | $0.037 | $0.011 |
| `bu2-086` | 0.00 | 10 s | 3 | $0.006 | $0.017 |
| `bu2-087` | 0.71 | 25 s | 8 | $0.016 | $0.019 |
| `bu2-088` | 0.14 | 56 s | 15 | $0.022 | $0.009 |
| `bu2-089` | 0.38 | 14 s | 5 | $0.012 | $0.005 |
| `bu2-090` | 0.54 | 25 s | 6 | $0.019 | $0.050 |
| `bu2-091` | 0.42 | 76 s | 4 | $0.027 | $0.042 |
| `bu2-092` | 0.19 | 9 s | 2 | $0.007 | $0.009 |
| `bu2-093` | 0.56 | 65 s | 20 | $0.041 | $0.043 |
| `bu2-094` | 0.30 | 14 s | 4 | $0.008 | $0.012 |
| `bu2-095` | 0.14 | 59 s | 16 | $0.061 | $0.021 |
| `bu2-096` | 0.48 | 44 s | 8 | $0.021 | $0.034 |
| `bu2-097` | 0.14 | 55 s | 7 | $0.023 | $0.020 |
| `bu2-098` | 0.05 | 49 s | 8 | $0.018 | $0.012 |
| `bu2-099` | 0.36 | 121 s | 29 | $0.106 | $0.043 |
| `bu2-100` | 0.08 | 43 s | 8 | $0.026 | $0.019 |
| `bu2-101` | 0.68 | 131 s | 15 | $0.069 | $0.053 |
| `bu2-102` | 0.51 | 31 s | 8 | $0.054 | $0.010 |
| `bu2-103` | 0.28 | 36 s | 12 | $0.040 | $0.016 |
| `bu2-104` | 0.16 | 36 s | 11 | $0.023 | $0.011 |
| `bu2-105` | 0.22 | 70 s | 16 | $0.039 | $0.026 |
| `bu2-106` | 0.35 | 17 s | 5 | $0.006 | $0.005 |
| `bu2-107` | 0.20 | 67 s | 11 | $0.036 | $0.026 |
| `bu2-108` | 0.47 | 39 s | 9 | $0.042 | $0.045 |
| `bu2-109` | 0.43 | 41 s | 14 | $0.033 | $0.009 |
| `bu2-110` | 0.38 | 41 s | 15 | $0.023 | $0.027 |
| `bu2-111` | 0.92 | 47 s | 9 | $0.024 | $0.013 |
| `bu2-112` | 0.74 | 63 s | 18 | $0.066 | $0.014 |
| `bu2-113` | 0.68 | 26 s | 8 | $0.036 | $0.019 |
| `bu2-114` | 0.08 | 18 s | 6 | $0.008 | $0.005 |
| `bu2-115` | 0.10 | 21 s | 6 | $0.023 | $0.008 |
| `bu2-116` | 0.18 | 48 s | 7 | $0.008 | $0.006 |
| `bu2-117` | 0.74 | 15 s | 5 | $0.006 | $0.015 |
| `bu2-118` | 0.28 | 36 s | 5 | $0.007 | $0.022 |
| `bu2-119` | 0.70 | 114 s | 11 | $0.023 | $0.010 |
| `bu2-120` | 0.24 | 32 s | 7 | $0.013 | $0.022 |
| `bu2-121` | 0.74 | 49 s | 8 | $0.040 | $0.023 |
| `bu2-122` | 0.26 | 55 s | 18 | $0.065 | $0.017 |
| `bu2-123` | 0.23 | 7 s | 2 | $0.006 | $0.007 |
| `bu2-124` | 0.09 | 14 s | 3 | $0.008 | $0.014 |
| `bu2-125` | 0.08 | 7 s | 3 | $0.003 | $0.005 |
| `bu2-126` | 0.24 | 79 s | 25 | $0.062 | $0.042 |
| `bu2-127` | 0.65 | 96 s | 11 | $0.061 | $0.049 |
| `bu2-128` | 0.10 | 25 s | 4 | $0.004 | $0.005 |
| `bu2-129` | 1.00 | 167 s | 34 | $0.122 | $0.040 |
| `bu2-130` | 0.60 | 12 s | 4 | $0.005 | $0.010 |
| `bu2-131` | 0.28 | 113 s | 18 | $0.064 | $0.036 |
| `bu2-132` | 0.14 | 20 s | 7 | $0.006 | $0.010 |
| `bu2-133` | 0.69 | 30 s | 10 | $0.042 | $0.019 |
| `bu2-134` | 0.36 | 43 s | 8 | $0.022 | $0.026 |
| `bu2-135` | 0.00 | 21 s | 8 | $0.027 | $0.015 |
| `bu2-136` | 0.66 | 74 s | 22 | $0.058 | $0.037 |
| `bu2-137` | 0.00 | 12 s | 5 | $0.005 | $0.006 |
| `bu2-138` | 0.68 | 48 s | 10 | $0.041 | $0.031 |
| `bu2-139` | 0.20 | 30 s | 7 | $0.019 | $0.013 |
| `bu2-140` | 0.38 | 20 s | 7 | $0.012 | $0.013 |
| `bu2-141` | 0.20 | 20 s | 8 | $0.016 | $0.010 |
| `bu2-142` | 0.20 | 7 s | 2 | $0.005 | $0.010 |
| `bu2-143` | 0.51 | 37 s | 6 | $0.026 | $0.019 |
| `bu2-144` | 1.00 | 141 s | 40 | $0.156 | $0.015 |
| `bu2-145` | 0.18 | 11 s | 3 | $0.009 | $0.006 |
| `bu2-146` | 0.60 | 18 s | 6 | $0.015 | $0.023 |
| `bu2-147` | 0.08 | 28 s | 8 | $0.021 | $0.006 |
| `bu2-148` | 0.29 | 15 s | 3 | $0.007 | $0.013 |
| `bu2-149` | 0.52 | 41 s | 12 | $0.025 | $0.020 |
| `bu2-150` | 0.10 | 19 s | 6 | $0.007 | $0.016 |
| `bu2-151` | 0.16 | 25 s | 4 | $0.017 | $0.021 |
| `bu2-152` | 1.00 | 81 s | 30 | $0.089 | $0.024 |
| `bu2-153` | 0.27 | 102 s | 23 | $0.056 | $0.021 |
| `bu2-154` | 0.62 | 95 s | 35 | $0.127 | $0.018 |
| `bu2-155` | 0.08 | 29 s | 4 | $0.004 | $0.008 |
| `bu2-156` | 0.96 | 27 s | 10 | $0.024 | $0.020 |
| `bu2-157` | 0.10 | 52 s | 14 | $0.017 | $0.005 |
| `bu2-158` | 0.48 | 14 s | 3 | $0.007 | $0.011 |
| `bu2-159` | 1.00 | 62 s | 13 | $0.061 | $0.025 |
| `bu2-160` | 0.26 | 8 s | 3 | $0.003 | $0.011 |
| `bu2-161` | 0.74 | 133 s | 31 | $0.130 | $0.044 |
| `bu2-162` | 0.34 | 118 s | 31 | $0.084 | $0.024 |
| `bu2-163` | 0.42 | 157 s | 21 | $0.096 | $0.034 |
| `bu2-164` | 0.25 | 46 s | 15 | $0.042 | $0.017 |
| `bu2-165` | 0.42 | 25 s | 7 | $0.013 | $0.020 |
| `bu2-166` | 0.30 | 16 s | 6 | $0.008 | $0.008 |
| `bu2-167` | 0.18 | 26 s | 7 | $0.013 | $0.016 |
| `bu2-168` | 0.42 | 35 s | 8 | $0.017 | $0.015 |
| `bu2-169` | 0.54 | 136 s | 32 | $0.115 | $0.074 |
| `bu2-170` | 0.85 | 79 s | 12 | $0.079 | $0.037 |
| `bu2-171` | 0.66 | 45 s | 14 | $0.053 | $0.025 |
| `bu2-172` | 0.72 | 25 s | 8 | $0.022 | $0.024 |
| `bu2-173` | 0.16 | 26 s | 9 | $0.031 | $0.014 |
| `bu2-174` | 0.16 | 20 s | 6 | $0.008 | $0.019 |
| `bu2-175` | 0.16 | 15 s | 4 | $0.008 | $0.009 |
| `bu2-176` | 0.52 | 10 s | 3 | $0.003 | $0.023 |
| `bu2-177` | 0.87 | 61 s | 17 | $0.056 | $0.027 |
| `bu2-178` | 0.20 | 32 s | 12 | $0.017 | $0.012 |
| `bu2-179` | 0.07 | 79 s | 24 | $0.081 | $0.038 |
| `bu2-180` | 0.23 | 78 s | 20 | $0.035 | $0.023 |
| `bu2-181` | 0.05 | 5 s | 2 | $0.008 | $0.007 |
| `bu2-182` | 0.08 | 23 s | 8 | $0.016 | $0.013 |
| `bu2-183` | 0.58 | 25 s | 5 | $0.014 | $0.019 |
| `bu2-184` | 0.12 | 22 s | 7 | $0.008 | $0.010 |
| `bu2-185` | 0.10 | 9 s | 3 | $0.008 | $0.004 |
| `bu2-186` | 0.95 | 75 s | 14 | $0.035 | $0.021 |
| `bu2-187` | 0.06 | 21 s | 5 | $0.015 | $0.014 |
| `bu2-188` | 0.32 | 27 s | 7 | $0.007 | $0.014 |
| `bu2-189` | 0.21 | 37 s | 9 | $0.017 | $0.033 |
| `bu2-190` | 0.36 | 49 s | 14 | $0.043 | $0.022 |
| `bu2-191` | 0.16 | 23 s | 8 | $0.010 | $0.008 |
| `bu2-192` | 0.06 | 31 s | 8 | $0.013 | $0.008 |
| `bu2-193` | 0.30 | 10 s | 3 | $0.010 | $0.015 |
| `bu2-194` | 0.64 | 46 s | 12 | $0.028 | $0.046 |
| `bu2-195` | 0.50 | 42 s | 5 | $0.024 | $0.021 |
| `bu2-196` | 0.92 | 75 s | 30 | $0.093 | $0.026 |
| `bu2-197` | 0.56 | 26 s | 10 | $0.035 | $0.020 |
| `bu2-198` | 0.09 | 20 s | 7 | $0.011 | $0.004 |
| `bu2-199` | 0.82 | 43 s | 9 | $0.010 | $0.018 |
| `bu2-200` | 0.22 | 25 s | 11 | $0.022 | $0.013 |

## 2026-11-27: gpt-6.1-terra on the Codex subscription, pilot on tasks 1 to 20

**Mean score 0.43** over 20 tasks, none failed: 0.29 on tasks 1 to 10 and 0.56 on tasks 11 to 20. This is a pilot
to test running tasks in parallel, not a benchmark result: 20 of 200 tasks, one trial each.

### Parameters

| | |
|---|---|
| Repo commit | `2aefd79` |
| Command | `uv run --env-file .env python -m agents.wip.browser.evals.run --model 6.1-terra-codex --tasks 1-10 --concurrency 5 --save agents/wip/browser/evals/.reports/2026-11-27-terra-full.jsonl`, then the same with `--tasks 11-20` |
| When | Tasks 1 to 10: 06:50:59 to 06:57:22 UTC, wall time 382 s. Tasks 11 to 20: 07:04:26 to 07:15:45 UTC, wall time 678 s. |
| Tasks | `bu2-001` to `bu2-020`, one trial each, 5 at a time |
| Agent | `agents/wip/browser/agent.py`, unchanged: one Pydantic AI `Agent` with `PlaywrightBrowser()` at its defaults (local headless Chromium) |
| Agent model | `openai-codex:gpt-6.1-terra` (config entry `6.1-terra-codex`), default settings. It ran on a Codex/ChatGPT subscription through the Codex CLI login, not on the OpenAI API key. |
| Limits | 200 model requests and 3600 s per task |
| Versions | pydantic-ai 2.75.0, pydantic-ai-harness 0.75.0, pydantic-evals 2.75.0, playwright 1.65.2, Python 3.13.12 |
| Judge | The benchmark's own `judge_trace` at commit `77b4df3`: `gpt-5.6-luna`, reasoning effort `xhigh`, on the OpenAI API key |
| Machine | macOS (Darwin 25.5.0), run locally, one IP address |

### Results

Agent cost is **notional**: the API price of the tokens used. The run was on the subscription, so no money was
spent on the agent. Judge cost was spent.

| Task | Score | Agent run time | Model requests | Agent cost (notional) | Judge cost |
|---|---|---|---|---|---|
| `bu2-001` | 0.00 | 45 s | 8 | $0.038 | $0.016 |
| `bu2-002` | 0.48 | 37 s | 7 | $0.019 | $0.022 |
| `bu2-003` | 0.78 | 74 s | 12 | $0.031 | $0.023 |
| `bu2-004` | 0.32 | 80 s | 16 | $0.025 | $0.022 |
| `bu2-005` | 0.16 | 64 s | 11 | $0.023 | $0.038 |
| `bu2-006` | 0.12 | 19 s | 4 | $0.006 | $0.023 |
| `bu2-007` | 0.04 | 27 s | 8 | $0.017 | $0.012 |
| `bu2-008` | 0.12 | 66 s | 17 | $0.078 | $0.025 |
| `bu2-009` | 0.54 | 74 s | 7 | $0.035 | $0.032 |
| `bu2-010` | 0.32 | 21 s | 4 | $0.009 | $0.016 |
| `bu2-011` | 0.85 | 121 s | 9 | $0.070 | $0.046 |
| `bu2-012` | 0.32 | 61 s | 10 | $0.056 | $0.025 |
| `bu2-013` | 0.12 | 15 s | 3 | $0.010 | $0.005 |
| `bu2-014` | 0.56 | 94 s | 11 | $0.080 | $0.046 |
| `bu2-015` | 0.76 | 96 s | 15 | $0.057 | $0.037 |
| `bu2-016` | 0.50 | 114 s | 26 | $0.099 | $0.036 |
| `bu2-017` | 0.92 | 107 s | 17 | $0.062 | $0.035 |
| `bu2-018` | 0.55 | 101 s | 11 | $0.043 | $0.023 |
| `bu2-019` | 0.64 | 278 s | 44 | $0.158 | $0.041 |
| `bu2-020` | 0.41 | 71 s | 12 | $0.054 | $0.041 |
| **Mean, 1 to 10** | **0.29** | 51 s | 9.4 | $0.028 | $0.023 |
| **Mean, 11 to 20** | **0.56** | 106 s | 15.8 | $0.069 | $0.033 |
| **Mean, all 20** | **0.43** | 78 s | 12.6 | $0.049 | $0.028 |
| **Total, all 20** | | 1,563 s | 252 | $0.97 | $0.56 |

Per task the agent used about 98,000 input tokens on tasks 1 to 10 and 344,000 on tasks 11 to 20, most of them
read from cache, and 1,200 to 2,900 output tokens. The 20 tasks used about 4.4 million input tokens in all.

### What the runs showed

- **No failures and no limit errors.** All 20 tasks were run and judged. There was no rate-limit, quota, usage-limit
  or auth error from the Codex backend at 5 in parallel.
- **Sites blocked the browser.** In 13 of the 20 tasks the judge's evidence reports a bot check, a CAPTCHA or an
  access-denied page: `001`, `002`, `006`, `007`, `009`, `010`, `011`, `013`, `014`, `015`, `016`, `017`, `018`.
  Some blocks came from the task's target site, some from a search engine the agent tried on the way.
- **Seven runs stopped within 8 model requests** (`001`, `002`, `006`, `007`, `009`, `010`, `013`), and all seven
  are among the blocked ones. Their mean score is 0.23; the other thirteen average 0.53. Where only a search engine
  blocked, the agent usually carried on and scored higher.
- The runs cannot tell whether 5 browsers from one IP made the blocking worse: there is no solo run of these tasks
  to compare with.
- **The runs were short.** The agent made 3 to 44 model requests per task, against 45 to 65 on task `bu2-052`.
  Blocked pages explain part of it. Whether the model also behaves differently on the Codex backend than on the
  API was not tested.
- **Speed per request** was about 6.2 s (1,563 s over 252 requests), against about 4 s on the solo `bu2-052` runs.
  The tasks and pages differ, so this is weak evidence either way.
- **The judge takes much of the wall time.** On tasks 1 to 10 the agent's runs took at most 80 s, but two rounds of
  five tasks took 382 s, so a judge call is on the order of two minutes.

### Projection for the remaining 180 tasks

At 5 in parallel, from these 20 tasks: 53 s of wall time, $0.028 of judge cost, $0.049 of notional agent cost and
about 221,000 input tokens per task.

| | If tasks are like these 20 | If tasks are like `bu2-052` |
|---|---|---|
| Wall time | about 2.5 to 3.5 hours | about 3.5 hours |
| Judge cost (spent) | about $5 | about $8 |
| Agent cost (notional, not spent) | about $9 | about $34 |
| Agent input tokens | about 40 million | about 270 million |

The second column uses the measured `bu2-052` figures: $0.19 agent, $0.045 judge, about 220 s and 1.5 million
input tokens per task. The range in the first column is tasks 1 to 20 against tasks 11 to 20 alone, which ran
longer. These runs give no measure of the subscription's quota: 20 tasks used about 4.4 million input tokens
without a limit signal, which says little about 40 to 270 million.
