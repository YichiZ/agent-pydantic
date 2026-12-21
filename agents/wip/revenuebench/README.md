# RevenueBench agent

An agent for [RevBench](https://github.com/snorkel-ai/RevBench) sales tasks, run by Harbor in each task's Docker
container. It is a [Pydantic AI](https://pydantic.dev/docs/ai/overview/) `Agent` with one tool, a shell in the
container (`shell.py`), and a system prompt per config (`prompts.py`): `baseline`, or `habits` with general
sales-work habits added. Harbor picks the config by class: `harbor_agent:BaselineAgent` or `HabitsAgent`.

The model comes from [config.yaml](config.yaml); Harbor's `-m` is ignored. The default, `6.1-terra-codex`, runs on
the Codex CLI login, so the agent cost a trial reports is the API-equivalent price, not money spent. A trial stops
at the request limit in `agent.py` or after 1500 s, under the tasks' 1800 s timeout.

## Running one task

Needs Docker running, the Codex CLI login (`~/.codex/auth.json`) and `OPENAI_API_KEY` in `.env`: the task's grader
calls an OpenAI judge with it, passed in as `JUDGE_API_KEY`. Each trial costs that judge call. From the repo root:

```bash
git clone https://github.com/snorkel-ai/RevBench agents/wip/revenuebench/evals/.benchmark   # once; gitignored
git -C agents/wip/revenuebench/evals/.benchmark checkout 12742c0bb9923315504916745fda53a1b8de2942

set -a; . .env; set +a; JUDGE_API_KEY=$OPENAI_API_KEY PYTHONPATH=. uv run harbor run \
  -c agents/wip/revenuebench/evals/.benchmark/revbench.yaml \
  -p agents/wip/revenuebench/evals/.benchmark/tasks/<task> \
  -a agents.wip.revenuebench.harbor_agent:BaselineAgent -k 1 -n 1 -y -o agents/wip/revenuebench/evals/.jobs
```

Each run writes a job folder under `evals/.jobs/` (gitignored), with one folder per trial: `result.json`,
`agent/` (the messages and `run.json`) and `verifier/` (`reward.txt` and the judge's `grading_report.json`).

```bash
uv run python -m agents.wip.revenuebench.evals.summarize agents/wip/revenuebench/evals/.jobs/<job>   # one row per trial
uv run pytest agents/wip/revenuebench                                                         # offline tests
uv run pytest -m e2e agents/wip/revenuebench                                                  # one live trial, as above
```

The summary shows reward, failed rubric ids, agent time, tokens and agent cost per trial, and a mean per config.
Errored or unreadable trials count as reward 0. The judge's cost is not in Harbor's output, so it shows as unknown.

## No peeking

- Never open a task's `solution/` or `tests/` folder. The agent and its prompts are written from the agent-facing
  workspace, our own transcripts and scores only.
- Judge reports (`verifier/grading_report.json`) are read for the 4 dev tasks only: `assess-new-hire-ramp`,
  `quote-from-conflicting-sources`, `build-scoping-pricing-proposal` and `follow-up-new-prospect`. The other tasks'
  reports are not read before the final comparison.
- Never commit task text, rubric text or judge reports. Findings go into the repo in our own words, without task
  facts.
