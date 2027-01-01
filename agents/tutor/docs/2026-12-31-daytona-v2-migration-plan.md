# Daytona v0 to v2 Migration Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run the live Tutor agent server on Daytona v2, then retire its v0 sandbox.

**Scope (owner, 2026-12-31):** only the live Tutor sandbox. The other two v0 sandboxes are left as they are.

**Architecture:** Recreate Tutor's sandbox on v2 from the same image recipe; don't import it. It keeps no data (chats and
files are in Supabase), and every deploy already makes a new one. The deploy script moves from `Daytona().v0` to `.v2`,
and the Edge Functions' REST calls move from `app.daytona.io/api` to `api.daytona.com`. The v0 sandbox stays, stopped,
as the rollback for a week.

**Tech Stack:** Python SDK `daytona` 2.24.0, Supabase Edge Functions (Deno), Daytona v2 REST API.

**Spec:** Daytona's instructions, read 2026-12-31:
[Migrate from v0](https://www.daytona.com/docs/migrate-from-v0.md),
[SDK MIGRATION.md](https://github.com/daytona/clients/blob/HEAD/upgrade/MIGRATION.md),
[lifecycle](https://www.daytona.com/docs/lifecycle.md), [previews](https://www.daytona.com/docs/preview.md),
[network limits](https://www.daytona.com/docs/network-limits.md),
[OpenAPI contract](https://github.com/daytona/clients/blob/HEAD/contract/api-openapi.json).

## What is there now (checked 2026-12-31, read-only)

| v0 sandbox | State | What it is | Plan |
| --- | --- | --- | --- |
| `af328490…` | stopped | **Live Tutor**: matches the `DAYTONA_SANDBOX_ID` secret | Replace (tasks 1–4), delete after a week |
| Two others | stopped, archived | Not the live Tutor | Out of scope, leave alone |

- No custom v0 snapshots. Volumes and secrets weren't checked: the key may not read them.
- Only archived sandboxes can be imported.
- The existing `tutor` API key already works on v2, with read, write and delete on sandboxes but only read on images.
- Neither the docs nor the SDK repo gives a v0 shutdown date, so there is no known deadline.
- `daytona upgrade` / `uvx daytona-upgrade` is not needed: it moves SDK 0.x code to 2.x's `.v0` namespace, where this
  repo already is. `.v0` to `.v2` is a hand change.

## What changes between v0 and v2

| | v0 | v2 |
| --- | --- | --- |
| API | `https://app.daytona.io/api/sandbox/{id}` | `https://api.daytona.com/sandboxes/{id}` |
| State field | `state`: `started`, `stopped`, `archived` | `status`: `running`, `stopped`, `paused` |
| Preview URL | `GET …/ports/8000/preview-url` | `POST …/ports/8000/preview-url` (201, same `url` and `token`) |
| Stopped sandbox, via the proxy | 400 `SANDBOX_NOT_RUNNING` | 409 `SANDBOX_NOT_RUNNING`, or 503 `SANDBOX_WAKING` |
| Survives a stop | Always | Only with `persistent=True` |
| Default end of life | Stops after 15 idle minutes | Lifetime timeout 300 s after start; `delete` unless persistent |
| Outbound network | Few hosts on the free tier | Open unless a policy restricts it |
| Price | Free tier | Starter plan: $0 plus usage, with one-time credits |

## Global Constraints

- `daytona>=2.24.0`, without the `v0-sdk` extra.
- `persistent=True`; idle stop after 900 s; lifetime timeout 86400 s (Starter's maximum) with `stop`, never `delete`.
- The sandbox still never reaches the open web. Allowed domains: the `SUPABASE_URL` host, `api.openai.com`, and
  `openaipublic.blob.core.windows.net` (`tiktoken` downloads its encoding there, `ingest.py:154`).
  All three are also `passthrough_domains`: otherwise Daytona's proxy decrypts their HTTPS, which carries our keys.
- Port 8000 stays private. Public-port requests don't count as activity, so the idle stop would cut off live use.
- No change to the agent's prompt or tools. Link fetching and Logfire traces keep going through Edge Functions.
- Secrets stay out of the image, git, and command output.

## Review Focus

- Two requests wake the sandbox at once: the second `start` may get 409. Keep polling `/health`, don't fail (task 2).
- A turn reaches a stopped v2 sandbox: 409 must become 503 `asleep`, so the browser wakes it and resends (task 2).
- A policy or lifetime default from the project overrides ours: every lifecycle field is set explicitly (task 1).
- Adding a PDF or link fails while chat works, because a needed host is blocked: test both live (tasks 3 and 4).
- Credits run out: Daytona answers 402 and Tutor shows an error. The owner checks the wallet first (task 0).

---

### Task 0: Account setup (owner, in the dashboard)

- [ ] At <https://app.daytona.com/dashboard/billing/wallet>, check the credit balance. Starter offers up to $200 once:
  $100 for a verified email, $100 for adding a card.
- [ ] In the **default** project, create an API key `tutor-deploy` with read, write and delete on sandboxes and read and
  write on images. Put it in the main checkout's `.env` as `DAYTONA_API_KEY`. Building an image needs `write:images`,
  which the current key lacks.
- [ ] Leave the Supabase secret `DAYTONA_API_KEY` as it is. The functions need only sandbox read and write, and the old
  key works on both platforms, which keeps rollback simple.

Expected cost, from the list prices and before any region multiplier: $0.07–0.13 per running hour (0.5 core, 1 GiB),
plus cents a month for disk and images.

### Task 1: Deploy script creates a v2 sandbox

**Files:** Modify `agents/tutor/deploy/daytona.py`, `pyproject.toml:43`, `uv.lock`; test `agents/tutor/tests/test_deploy.py`

**Interfaces:**
- `build_image(sha: str) -> daytona.v2.ImageBuilder`
- `create_options(env: Mapping[str, str]) -> dict`: the keyword arguments for `v2.create_from_build`
- `client()` returns `Daytona().v2`

- [ ] **Step 1: Write the failing tests.** In the entrypoint test, `importorskip("daytona.v2")` and replace
  `.dockerfile()` with `.to_dockerfile()`; its assertions stay. Add:

```python
def test_v2_sandbox_survives_stops_and_reaches_only_its_own_services():
    from agents.tutor.deploy import daytona

    env = {**dict.fromkeys(daytona.REQUIRED_ENV, "x"), "SUPABASE_URL": "https://ref.supabase.co"}
    options = daytona.create_options(env)
    assert options["persistent"] is True
    assert options["lifecycle_policy"] == {
        "idle_expiry_seconds": 900, "on_idle_timeout": "stop",
        "timeout_seconds": 86400, "on_timeout": "stop", "wake_on_request": False,
    }
    hosts = ["ref.supabase.co", "api.openai.com", "openaipublic.blob.core.windows.net"]
    assert options["network_policy"] == {"block_all": True, "allow_domains": hosts, "passthrough_domains": hosts}
    assert options["env"] == env
```

- [ ] **Step 2:** `uv run --group deploy pytest agents/tutor/tests/test_deploy.py -v`. Expected: the two changed tests FAIL.
- [ ] **Step 3: Implement.**
  - `pyproject.toml`: `"daytona>=2.24.0"`, then `uv lock --upgrade-package daytona`.
  - `build_image`: `ImageBuilder.debian_slim("3.13")` with the same `run_commands` and `workdir`; `entrypoint` now takes
    separate arguments: `.entrypoint(*serve_entrypoint())`.
  - `create_options` also sets `labels={"app": "tutor"}`, `region="us"`, `wait_seconds=300` and
    `resources=Resources(cpu_max=0.5, memory_max_mib=2048, disk_max_mib=10240)`. Without limits, v2 defaults to 16 cores
    and the plan's largest memory. One core is 2 vCPUs, so 0.5 matches today's 1 vCPU.
  - `create` calls `client().create_from_build(build_image(sha), **create_options(os.environ))`.
  - `wait_healthy` uses `sandbox.ports.preview_link(PORT)`; the headers stay.
  - Rewrite the module docstring's v0 facts (namespaces, runner source, auto-stop).
- [ ] **Step 4:** Run step 2 again, plus `uv run --group deploy pytest agents/tutor/tests/test_uploads.py -k sandbox_never_gets`. Expected: PASS.
- [ ] **Step 5:** Commit `feat(tutor): deploy the agent server to Daytona v2`.

### Task 2: Edge Functions call the v2 API

**Files:** Modify `supabase/functions/_shared/agent.ts`; test `supabase/functions/_shared/agent_test.ts`, and any Daytona fakes in `index_test.ts`

**Interfaces:** `agentBase`, `wake` and `turn` keep their signatures, so `index.ts` and the functions don't change.

- [ ] **Step 1: Change the tests.** Fake routes become `/sandboxes/sb1…`; bodies use `status`, with `running` for the
  awake case and `["stopped", "paused"]` for the wake loop. Assert the preview call's method is `POST` and its URL starts
  with `https://api.daytona.com/sandboxes/`. Add:

```ts
Deno.test("wake: start answers 409 (another request woke it) → keeps polling", async () => {
  const { fetch } = fakeFetch({
    "/ports/8000/preview-url": [PREVIEW],
    "/sandboxes/sb1/start": [json(409, { code: "CONFLICT", message: "already starting" })],
    "/sandboxes/sb1": [json(200, { id: "sb1", status: "stopped" })],
    "/health": [json(200, { ok: true })],
  });
  assertEquals(await wake(DAYTONA, fetch, noSleep, clock().now), { woke: true });
});

for (const [status, code] of [[409, "SANDBOX_NOT_RUNNING"], [503, "SANDBOX_WAKING"]] as const) {
  Deno.test(`turn: v2 proxy ${status} ${code} → 503 asleep`, async () => {
    const body = { code, message: "sandbox is not running", source: "DAYTONA_PROXY" };
    const { fetch } = fakeFetch({ "/ports/8000/preview-url": [PREVIEW], "/turn": [json(status, body)] });
    const res = await turn(DAYTONA, fetch, "u1", BODY);
    assertEquals(res.status, 503);
    assertEquals(await res.json(), { error: "asleep" });
  });
}
```

- [ ] **Step 2:** `deno test supabase/functions/_shared/`. Expected: the wake and preview tests FAIL. The two proxy tests
  may already pass: `relay` treats any body without a string `error` this way.
- [ ] **Step 3: Implement.** `DAYTONA_API = "https://api.daytona.com"`, path `/sandboxes/{id}`, read `status`,
  `START_STATES = new Set(["stopped", "paused"])`, `POST` for the preview URL. In `wake`, a 409 from `/start` counts as
  started; every other error still throws. Update the API comment at the top of the file.
- [ ] **Step 4:** Run step 2 again. Expected: PASS.
- [ ] **Step 5:** Commit `feat(tutor): wake and reach the sandbox through Daytona v2`.

### Task 3: Prove it on a v2 sandbox before switching (gate)

Costs a few cents of Daytona credit. Nothing live changes. Push the branch first, because the image clones it from GitHub.

- [x] **Step 1:** Run `create --branch <this branch>` with the usual two env files. Expected: `/health` ok and a new
  sandbox id.
- [x] **Step 2: Check the entrypoint reruns.** Run `stop <id>`, then `start <id>`. Expected: `started, /health ok`.
  **This is the main unknown.** Daytona's v2 docs don't say whether the image's entrypoint runs again after a stop.
  If it doesn't, use `"pause"` for both timeout actions and `POST …/resume` in place of `/start` (in the script,
  `pause()` and `resume()`): a pause keeps memory and processes. Update the tests in tasks 1 and 2, and repeat.
- [x] **Step 3: Check the real Edge code.** Run the functions locally with
  `supabase functions serve --env-file <file>`, where the file has the new id and no `AGENT_URL`. Stop the sandbox, call
  `tutor-wake`, and expect 200 `{"woke": true}`. Note how long it took; v0 took 4 s.
- [x] **Step 4: Check the network policy.** With `sandbox.process.run`, request `https://example.com` (expect failure) and
  load `tiktoken.get_encoding("cl100k_base")` from `/app` (expect success). Also list OpenAI's models (free, no tokens)
  and make one Supabase REST call with the server's own keys (expect success). If `create` gets 503, no capacity in the
  region supports passthrough: stop and ask the owner.
- [x] **Step 5:** Delete the trial sandbox. Record the findings in the deploy script's docstring, and open the PR.

**Result (2026-12-31): passed.** No fallback needed.

- `create` first failed: v2 refuses region `us` for an image build. Now `us-east`; it placed the sandbox in
  `us-east-ash-1`.
- The entrypoint reruns after stop/start. `wake()` took 3.1 s, with two wakes at once both succeeding.
- Step 3 called `wake()` and `turn()` from `agent.ts` with Deno against the real API, not through
  `supabase functions serve`. A stopped sandbox gave 503 `asleep`; a wrong secret gave 500.
- Network: example.com and github.com don't resolve; OpenAI's model list, Supabase and tiktoken work, and OpenAI's own
  certificate arrives (not decrypted). A placeholder agent token was used, so Supabase data calls and a model reply
  are first checked in task 4, step 5.
- Not waited for: the 15-minute idle stop (task 4, step 5 checks it).

### Task 4: Switch production

- [x] **Step 1: Docs, in the same PR.** In `agents/tutor/README.md`, update Deploy steps 1–2, the network reasons (lines
  17, 156 and 365) and Cost (line 431). The server keeps using Supabase's REST API and the relay by choice now.
- [ ] **Step 2:** Merge. The web app redeploys but doesn't change.
- [ ] **Step 3:** Run `create` from `main`. The live site still uses v0 during the build.
- [ ] **Step 4:** Set the `DAYTONA_SANDBOX_ID` secret from a file, and straight after run
  `supabase functions deploy tutor-turn tutor-wake tutor-index --project-ref <ref>`. Between the two, messages fail for a
  few seconds: old code with the new id.
- [ ] **Step 5: Check live**, as the test account: one chat message that cites its source, one small PDF, one link, and a
  trace in Logfire. Leave it 20 minutes, check `status` says `stopped`, then send one more message and see it wake.
  Two messages in all.

**Rollback (about a minute):** set `DAYTONA_SANDBOX_ID` back to the `af328490…` id and deploy the same three functions from
the commit before the merge. The API key secret never changed.

### Task 5: Retire the live sandbox's v0 original

- [ ] `af328490…`: delete a week after task 4 without problems. Deleting is permanent, so confirm with the owner first.
