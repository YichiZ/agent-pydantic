import { assertEquals, assertRejects } from "jsr:@std/assert@1.0.13";
import { type Deps, handleTurn, handleWake, turn, wake } from "./agent.ts";

type Call = { method: string; url: string; headers: Headers; body: Record<string, unknown> };
type Reply = Response | (() => Response) | Error;

/** Fake fetch: each URL substring maps to a queue of replies (last one repeats). */
function fakeFetch(routes: Record<string, Reply[]>) {
  const calls: Call[] = [];
  const fetch = (input: string | URL | Request, init?: RequestInit) => {
    const url = String(input);
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ method: init?.method ?? "GET", url, headers: new Headers(init?.headers), body });
    const key = Object.keys(routes).find((k) => url.includes(k));
    if (!key) throw new Error(`unexpected fetch ${url}`);
    const queue = routes[key];
    const next = queue.length > 1 ? queue.shift()! : queue[0];
    if (next instanceof Error) return Promise.reject(next);
    return Promise.resolve(typeof next === "function" ? next() : next.clone());
  };
  return { fetch: fetch as typeof globalThis.fetch, calls };
}

const json = (status: number, body: unknown) => () =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const noSleep = () => Promise.resolve();

/** Fake clock: sleep advances time instead of waiting. */
function clock() {
  let t = 0;
  return {
    now: () => t,
    sleep: (ms: number) => ((t += ms), Promise.resolve()),
    advance: (ms: number) => (t += ms),
  };
}

const LOCAL = { AGENT_URL: "http://localhost:8000", TUTOR_SECRET: "s3cret" };
const DAYTONA = { DAYTONA_API_KEY: "dtn_key", DAYTONA_SANDBOX_ID: "sb1", TUTOR_SECRET: "s3cret" };
const PREVIEW = json(201, { url: "https://8000-sb1.proxy.daytona.works/", token: "ptok" });

Deno.test("wake with AGENT_URL: one health call, woke false", async () => {
  const { fetch, calls } = fakeFetch({ "/health": [json(200, { ok: true })] });
  assertEquals(await wake(LOCAL, fetch, noSleep, clock().now), { woke: false });
  assertEquals(calls.map((c) => c.url), ["http://localhost:8000/health"]);
});

Deno.test("wake: Daytona sandbox running → no start call, woke false", async () => {
  const { fetch, calls } = fakeFetch({
    "/ports/8000/preview-url": [PREVIEW],
    "/sandboxes/sb1": [json(200, { id: "sb1", status: "running" })],
    "/health": [json(200, { ok: true })],
  });
  assertEquals(await wake(DAYTONA, fetch, noSleep, clock().now), { woke: false });
  assertEquals(calls.some((c) => c.url.endsWith("/start")), false);
  const health = calls.find((c) => c.url.endsWith("/health"))!;
  assertEquals(health.headers.get("x-daytona-preview-token"), "ptok");
  assertEquals(calls[0].headers.get("authorization"), "Bearer dtn_key");
  const preview = calls.find((c) => c.url.endsWith("/preview-url"))!;
  assertEquals(preview.method, "POST");
  assertEquals(preview.url, "https://api.daytona.com/sandboxes/sb1/ports/8000/preview-url");
});

for (const status of ["stopped", "paused"]) {
  Deno.test(`wake: Daytona sandbox ${status} → start, poll health until 200, woke true`, async () => {
    const { fetch, calls } = fakeFetch({
      "/ports/8000/preview-url": [PREVIEW],
      "/sandboxes/sb1/start": [json(202, { id: "sb1", status: "assigned" })],
      "/sandboxes/sb1": [json(200, { id: "sb1", status })],
      "/health": [new TypeError("connection refused"), json(502, {}), json(200, { ok: true })],
    });
    const sleeps: number[] = [];
    const c = clock();
    const sleep = (ms: number) => (sleeps.push(ms), c.sleep(ms));
    assertEquals(await wake(DAYTONA, fetch, sleep, c.now), { woke: true });
    const start = calls.find((c) => c.url.endsWith("/sandboxes/sb1/start"))!;
    assertEquals(start.method, "POST");
    assertEquals(calls.filter((c) => c.url.endsWith("/health")).length, 3);
    assertEquals(sleeps, [2000, 2000]);
  });
}

Deno.test("wake: start answers 409 (another request woke it) → keeps polling, woke true", async () => {
  const { fetch, calls } = fakeFetch({
    "/ports/8000/preview-url": [PREVIEW],
    "/sandboxes/sb1/start": [json(409, { code: "CONFLICT", message: "already starting", source: "DAYTONA_API" })],
    "/sandboxes/sb1": [json(200, { id: "sb1", status: "stopped" })],
    "/health": [json(502, {}), json(200, { ok: true })],
  });
  const c = clock();
  assertEquals(await wake(DAYTONA, fetch, c.sleep, c.now), { woke: true });
  assertEquals(calls.filter((c) => c.url.endsWith("/health")).length, 2);
});

Deno.test("wake: any other start error still throws", async () => {
  const { fetch } = fakeFetch({
    "/sandboxes/sb1/start": [json(402, { code: "ORG_SUSPENDED", message: "suspended", source: "DAYTONA_API" })],
    "/sandboxes/sb1": [json(200, { id: "sb1", status: "stopped" })],
  });
  await assertRejects(() => wake(DAYTONA, fetch, noSleep, clock().now), Error, "Daytona said 402");
});

Deno.test("wake: a 409 from any call but start still throws", async () => {
  const { fetch } = fakeFetch({
    "/ports/8000/preview-url": [json(409, { code: "CONFLICT", message: "sandbox failed", source: "DAYTONA_API" })],
    "/sandboxes/sb1": [json(200, { id: "sb1", status: "failed" })],
  });
  await assertRejects(() => wake(DAYTONA, fetch, noSleep, clock().now), Error, "Daytona said 409");
});

Deno.test("wake: health never 200 → the tutor didn't wake up", async () => {
  const { fetch, calls } = fakeFetch({ "/health": [new TypeError("connection refused")] });
  const c = clock();
  await assertRejects(() => wake(LOCAL, fetch, c.sleep, c.now), Error, "the tutor didn't wake up");
  assertEquals(calls.length, 60); // 120 s at one poll per 2 s
});

Deno.test("wake: slow probes still stop at the 120 s wall-clock deadline", async () => {
  const c = clock();
  let probes = 0;
  // Each probe hangs until its abort timeout fires: 5 s, or less when the deadline is nearer.
  const fetch = ((_url: string, init?: RequestInit) => {
    probes++;
    if (c.now() >= 120_000) throw new Error("probe started after the deadline");
    c.advance(Math.min(5000, 120_000 - c.now()));
    void init;
    return Promise.reject(new DOMException("timed out", "TimeoutError"));
  }) as typeof globalThis.fetch;
  const res = await handleWake(req("good", {}), deps({ fetch, sleep: c.sleep, now: c.now }));
  assertEquals(res.status, 504);
  assertEquals(await res.json(), { error: "the tutor didn't wake up" });
  assertEquals(c.now() <= 120_000, true, `stopped at ${c.now()} ms`);
  assertEquals(probes, 18); // 7 s per cycle (5 s probe + 2 s sleep) instead of 2 s
});

const BODY = { chat_id: "c1", text: "what is a load balancer?" };

Deno.test("turn forwards the body with user_id, X-Tutor-Secret, no JWT", async () => {
  const { fetch, calls } = fakeFetch({ "/turn": [json(200, { reply: "hi", chat_id: "c1" })] });
  const res = await turn(LOCAL, fetch, "u1", BODY);
  assertEquals(res.status, 200);
  assertEquals(await res.json(), { reply: "hi", chat_id: "c1" });
  assertEquals(calls[0].url, "http://localhost:8000/turn");
  assertEquals(calls[0].method, "POST");
  assertEquals(calls[0].body, { chat_id: "c1", text: BODY.text, user_id: "u1" });
  assertEquals(calls[0].headers.get("x-tutor-secret"), "s3cret");
  assertEquals(calls[0].headers.get("authorization"), null);
});

Deno.test("turn: a user_id the browser sent is overwritten by the JWT's", async () => {
  const { fetch, calls } = fakeFetch({ "/turn": [json(200, { reply: "hi", chat_id: "c1" })] });
  await turn(LOCAL, fetch, "u1", { ...BODY, user_id: "someone-else" });
  assertEquals(calls[0].body.user_id, "u1");
});

Deno.test("turn: the body is not checked here; the agent's 400 comes back as is", async () => {
  const error = "bad request: invalid chat_id, text";
  const { fetch, calls } = fakeFetch({ "/turn": [json(400, { error })] });
  const res = await turn(LOCAL, fetch, "u1", { text: "" });
  assertEquals(calls[0].body, { text: "", user_id: "u1" });
  assertEquals(res.status, 400);
  assertEquals(await res.json(), { error });
});

Deno.test("turn via Daytona sends the preview token", async () => {
  const { fetch, calls } = fakeFetch({
    "/ports/8000/preview-url": [PREVIEW],
    "/turn": [json(200, { reply: "hi", chat_id: "c1" })],
  });
  assertEquals((await turn(DAYTONA, fetch, "u1", BODY)).status, 200);
  const t = calls.find((c) => c.url.endsWith("/turn"))!;
  assertEquals(t.url, "https://8000-sb1.proxy.daytona.works/turn");
  assertEquals(t.headers.get("x-daytona-preview-token"), "ptok");
});

Deno.test("turn: agent connection refused → 503 asleep", async () => {
  const { fetch } = fakeFetch({ "/turn": [new TypeError("connection refused")] });
  const res = await turn(LOCAL, fetch, "u1", BODY);
  assertEquals(res.status, 503);
  assertEquals(await res.json(), { error: "asleep" });
});

Deno.test("turn: Daytona proxy non-JSON error → 503 asleep", async () => {
  const { fetch } = fakeFetch({
    "/ports/8000/preview-url": [PREVIEW],
    "/turn": [() => new Response("<html>sandbox not running</html>", { status: 400 })],
  });
  const res = await turn(DAYTONA, fetch, "u1", BODY);
  assertEquals(res.status, 503);
  assertEquals(await res.json(), { error: "asleep" });
});

for (const [status, code] of [[409, "SANDBOX_NOT_RUNNING"], [503, "SANDBOX_WAKING"]] as const) {
  Deno.test(`turn: Daytona's JSON ${status} ${code} (no string error) → 503 asleep`, async () => {
    const body = { code, message: "sandbox is not running", source: "DAYTONA_PROXY" };
    const { fetch } = fakeFetch({ "/ports/8000/preview-url": [PREVIEW], "/turn": [json(status, body)] });
    const res = await turn(DAYTONA, fetch, "u1", BODY);
    assertEquals(res.status, 503);
    assertEquals(await res.json(), { error: "asleep" });
  });
}

Deno.test("turn: Daytona can't give a preview URL → 503 asleep", async () => {
  const { fetch } = fakeFetch({ "/ports/8000/preview-url": [json(500, {})] });
  const res = await turn(DAYTONA, fetch, "u1", BODY);
  assertEquals(res.status, 503);
  assertEquals(await res.json(), { error: "asleep" });
});

const NO_ANSWER = { error: "the tutor didn't answer in time; check the chat before resending" };

Deno.test("turn: connection reset after the request was sent → 502, not asleep (no resend)", async () => {
  const { fetch } = fakeFetch({ "/turn": [new TypeError("error sending request: connection reset by peer")] });
  const res = await turn(LOCAL, fetch, "u1", BODY);
  assertEquals(res.status, 502);
  assertEquals(await res.json(), NO_ANSWER);
});

for (const status of [500, 502, 504]) {
  Deno.test(`turn: non-JSON ${status} (a crash or a long turn) → ${status}, not asleep`, async () => {
    const { fetch } = fakeFetch({ "/turn": [() => new Response("<html>gateway timeout</html>", { status })] });
    const res = await turn(LOCAL, fetch, "u1", BODY);
    assertEquals(res.status, status);
    assertEquals(await res.json(), NO_ANSWER);
  });
}

for (
  const [status, error] of [
    [409, "this chat is still answering; try again in a moment"],
    [429, "the tutor has reached today's limit for everyone; it resets at midnight UTC"],
    [504, "too slow"],
  ] as const
) {
  Deno.test(`turn: agent JSON ${status} passed through as-is`, async () => {
    const { fetch } = fakeFetch({ "/turn": [json(status, { error })] });
    const res = await turn(LOCAL, fetch, "u1", BODY);
    assertEquals(res.status, status);
    assertEquals(await res.json(), { error });
  });
}

for (const status of [404, 503]) {
  Deno.test(`turn: proxy non-JSON ${status} → 503 asleep`, async () => {
    const { fetch } = fakeFetch({ "/turn": [() => new Response("<html>no sandbox</html>", { status })] });
    const res = await turn(LOCAL, fetch, "u1", BODY);
    assertEquals(res.status, 503);
    assertEquals(await res.json(), { error: "asleep" });
  });
}

Deno.test("turn: agent 401 (wrong TUTOR_SECRET) → 500 misconfigured", async () => {
  const { fetch } = fakeFetch({ "/turn": [json(401, { error: "bad secret" })] });
  const res = await turn(LOCAL, fetch, "u1", BODY);
  assertEquals(res.status, 500);
  assertEquals(await res.json(), { error: "the tutor is misconfigured" });
});

for (const [status, error] of [[404, "no such chat"], [502, "model failed"], [200, "odd but JSON"]] as const) {
  Deno.test(`turn: agent ${status} passed through with its error`, async () => {
    const { fetch } = fakeFetch({ "/turn": [json(status, { error })] });
    const res = await turn(LOCAL, fetch, "u1", BODY);
    assertEquals(res.status, status);
    assertEquals(await res.json(), { error });
  });
}

const LIMIT = { error: "limit", limit: "messages", used: 100, max: 100, resets_on: "2027-01-01" };

Deno.test("handleTurn: the agent's monthly-limit 429 reaches the browser unchanged", async () => {
  const res = await handleTurn(req("good"), deps({ fetch: fakeFetch({ "/turn": [json(429, LIMIT)] }).fetch }));
  assertEquals(res.status, 429);
  assertEquals(await res.text(), JSON.stringify(LIMIT));
  assertEquals(res.headers.get("access-control-allow-origin"), "*");
});

// --- HTTP handlers: auth, CORS, status mapping ---

function deps(over: Partial<Deps> = {}): Deps {
  const c = clock();
  return {
    env: LOCAL,
    fetch: fakeFetch({ "/turn": [json(200, { reply: "hi", chat_id: "c1" })], "/health": [json(200, {})] }).fetch,
    sleep: c.sleep,
    now: c.now,
    getUser: (token) => Promise.resolve(token === "good" ? "u1" : null),
    resolve: () => Promise.resolve([]),
    ...over,
  };
}
const req = (auth: string | null, body: unknown = BODY, method = "POST") =>
  new Request("http://x/fn", {
    method,
    headers: auth ? { authorization: `Bearer ${auth}` } : {},
    body: method === "POST" ? JSON.stringify(body) : undefined,
  });

Deno.test("handlers: OPTIONS → CORS preflight", async () => {
  const res = await handleTurn(
    req(null, null, "OPTIONS"),
    deps({ env: { ...LOCAL, ALLOWED_ORIGIN: "https://a.app" } }),
  );
  assertEquals(res.status, 200);
  assertEquals(res.headers.get("access-control-allow-origin"), "https://a.app");
  assertEquals(res.headers.get("access-control-allow-headers"), "authorization, content-type, apikey, x-client-info");
});

Deno.test("handlers: missing or bad token → 401 sign in again", async () => {
  for (const handler of [handleTurn, handleWake]) {
    for (const token of [null, "bad"]) {
      const res = await handler(req(token), deps());
      assertEquals(res.status, 401);
      assertEquals(await res.json(), { error: "sign in again" });
      assertEquals(res.headers.get("access-control-allow-origin"), "*");
    }
  }
});

Deno.test("handleTurn: good token → agent reply with CORS", async () => {
  const res = await handleTurn(req("good"), deps());
  assertEquals(res.status, 200);
  assertEquals(await res.json(), { reply: "hi", chat_id: "c1" });
  assertEquals(res.headers.get("access-control-allow-origin"), "*");
});

Deno.test("handleTurn: invalid JSON → 400", async () => {
  const r = new Request("http://x/fn", { method: "POST", headers: { authorization: "Bearer good" }, body: "{" });
  assertEquals((await handleTurn(r, deps())).status, 400);
});

Deno.test("handleWake: woke → 200, timeout → 504", async () => {
  const ok = await handleWake(req("good", {}), deps());
  assertEquals(await ok.json(), { woke: false });
  const down = fakeFetch({ "/health": [new TypeError("refused")] }).fetch;
  const res = await handleWake(req("good", {}), deps({ fetch: down }));
  assertEquals(res.status, 504);
  assertEquals(await res.json(), { error: "the tutor didn't wake up" });
});

Deno.test("handleWake: Daytona API error → 502 one line", async () => {
  const { fetch } = fakeFetch({ "/sandboxes/sb1": [json(401, { message: "bad key" })] });
  const res = await handleWake(req("good", {}), deps({ env: DAYTONA, fetch }));
  assertEquals(res.status, 502);
  assertEquals(await res.json(), { error: "Daytona said 401" });
});
