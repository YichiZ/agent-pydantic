import { assertEquals } from "jsr:@std/assert@1.0.13";
import { handleOtelRelay, MAX_BYTES, type RelayDeps } from "./otel_relay.ts";

const US = "pylf_v1_us_abc123";
const EU = "pylf_v2_eu_xyz789";
const sha256 = async (s: string) =>
  Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s))))
    .map((b) => b.toString(16).padStart(2, "0")).join("");

type Call = { url: string; method: string; headers: Headers; body: Uint8Array };

async function setup(
  allowed: string[],
  upstream: () => Promise<Response> = () => Promise.resolve(new Response("ok", { status: 200 })),
  extra: Record<string, string> = {},
) {
  const calls: Call[] = [];
  const fetch = async (input: string | URL | Request, init?: RequestInit) => {
    calls.push({
      url: String(input),
      method: init?.method ?? "GET",
      headers: new Headers(init?.headers),
      body: new Uint8Array(init?.body as ArrayBuffer),
    });
    return await upstream();
  };
  const hashes = await Promise.all(allowed.map(sha256));
  const deps: RelayDeps = {
    env: { OTEL_RELAY_ALLOWED_SHA256: hashes.join(", "), ...extra },
    fetch: fetch as typeof globalThis.fetch,
  };
  return { deps, calls };
}

const req = (
  path: string,
  token: string | null,
  { method = "POST", body = new Uint8Array([1, 2, 3]) as BodyInit | null, headers = {} as Record<string, string> } = {},
) =>
  new Request(`https://ref.supabase.co/functions/v1${path}`, {
    method,
    body: method === "GET" ? null : body,
    headers: {
      "content-type": "application/x-protobuf",
      ...(token === null ? {} : { authorization: token }),
      ...headers,
    },
  });

Deno.test("an allowed US token is forwarded to the US region with its headers and body", async () => {
  const { deps, calls } = await setup([US], () => Promise.resolve(new Response("accepted", { status: 202 })));
  const res = await handleOtelRelay(
    req("/otel-relay/v1/traces", US, { headers: { "content-encoding": "gzip" } }),
    deps,
  );
  assertEquals(res.status, 202);
  assertEquals(await res.text(), "accepted");
  assertEquals(calls.length, 1);
  assertEquals(calls[0].url, "https://logfire-us.pydantic.dev/v1/traces");
  assertEquals(calls[0].method, "POST");
  assertEquals(calls[0].headers.get("authorization"), US);
  assertEquals(calls[0].headers.get("content-type"), "application/x-protobuf");
  assertEquals(calls[0].headers.get("content-encoding"), "gzip");
  assertEquals(calls[0].body, new Uint8Array([1, 2, 3]));
});

Deno.test("logs and metrics paths are forwarded too", async () => {
  const { deps, calls } = await setup([US]);
  assertEquals((await handleOtelRelay(req("/otel-relay/v1/logs", US), deps)).status, 200);
  assertEquals((await handleOtelRelay(req("/otel-relay/v1/metrics", US), deps)).status, 200);
  assertEquals(calls.map((c) => c.url), [
    "https://logfire-us.pydantic.dev/v1/logs",
    "https://logfire-us.pydantic.dev/v1/metrics",
  ]);
});

Deno.test("a Bearer token is accepted and forwarded as the bare token", async () => {
  const { deps, calls } = await setup([US]);
  const res = await handleOtelRelay(req("/otel-relay/v1/traces", `Bearer ${US}`), deps);
  assertEquals(res.status, 200);
  assertEquals(calls[0].headers.get("authorization"), US);
});

Deno.test("an EU token goes to the EU region", async () => {
  const { deps, calls } = await setup([US, EU]);
  assertEquals((await handleOtelRelay(req("/otel-relay/v1/traces", EU), deps)).status, 200);
  assertEquals(calls[0].url, "https://logfire-eu.pydantic.dev/v1/traces");
});

Deno.test("OTEL_RELAY_BASE_URL overrides the region", async () => {
  const { deps, calls } = await setup([US], undefined, { OTEL_RELAY_BASE_URL: "http://localhost:4318/" });
  assertEquals((await handleOtelRelay(req("/otel-relay/v1/traces", US), deps)).status, 200);
  assertEquals(calls[0].url, "http://localhost:4318/v1/traces");
});

Deno.test("an unlisted, missing or empty-list token is 401 and nothing is forwarded", async () => {
  const { deps, calls } = await setup([EU]);
  assertEquals((await handleOtelRelay(req("/otel-relay/v1/traces", US), deps)).status, 401);
  assertEquals((await handleOtelRelay(req("/otel-relay/v1/traces", null), deps)).status, 401);
  const empty = await setup([]);
  assertEquals((await handleOtelRelay(req("/otel-relay/v1/traces", US), empty.deps)).status, 401);
  const unset: RelayDeps = { env: {}, fetch: deps.fetch };
  assertEquals((await handleOtelRelay(req("/otel-relay/v1/traces", US), unset)).status, 401);
  assertEquals(calls.length + empty.calls.length, 0);
});

Deno.test("the response never echoes the token", async () => {
  const { deps } = await setup([]);
  const res = await handleOtelRelay(req("/otel-relay/v1/traces", US), deps);
  assertEquals((await res.text()).includes(US), false);
});

Deno.test("an unknown path is 404 and a non-POST is 405", async () => {
  const { deps, calls } = await setup([US]);
  assertEquals((await handleOtelRelay(req("/otel-relay/v1/other", US), deps)).status, 404);
  assertEquals((await handleOtelRelay(req("/otel-relay", US), deps)).status, 404);
  assertEquals((await handleOtelRelay(req("/otel-relay/v1/traces/x", US), deps)).status, 404);
  assertEquals((await handleOtelRelay(req("/otel-relay/v1/traces", US, { method: "GET" }), deps)).status, 405);
  assertEquals(calls.length, 0);
});

Deno.test("an allowed token with an unknown format is 400", async () => {
  const odd = "not-a-logfire-token";
  const { deps, calls } = await setup([odd]);
  assertEquals((await handleOtelRelay(req("/otel-relay/v1/traces", odd), deps)).status, 400);
  assertEquals(calls.length, 0);
});

Deno.test("a body over 5 MB is 413, by Content-Length or by its real size", async () => {
  const { deps, calls } = await setup([US]);
  const big = new Uint8Array(MAX_BYTES + 1);
  assertEquals((await handleOtelRelay(req("/otel-relay/v1/traces", US, { body: big }), deps)).status, 413);
  const stream = new ReadableStream({
    start(c) {
      c.enqueue(new Uint8Array(MAX_BYTES));
      c.enqueue(new Uint8Array(1));
      c.close();
    },
  });
  assertEquals((await handleOtelRelay(req("/otel-relay/v1/traces", US, { body: stream }), deps)).status, 413);
  assertEquals(calls.length, 0);
});

Deno.test("an upstream network error is 502", async () => {
  const { deps } = await setup([US], () => Promise.reject(new TypeError("connection reset")));
  const res = await handleOtelRelay(req("/otel-relay/v1/traces", US), deps);
  assertEquals(res.status, 502);
});
