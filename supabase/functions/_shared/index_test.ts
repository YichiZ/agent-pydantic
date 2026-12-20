import { assertEquals } from "jsr:@std/assert@1.0.13";
import type { Deps } from "./agent.ts";
import { handleIndex, REASONS } from "./index.ts";

type Call = { method: string; url: string; headers: Headers; body: Record<string, unknown> | undefined };
const UID = "11111111-1111-4111-8111-111111111111";
const S1 = "aaaaaaaa-0000-4000-8000-000000000001";
const S2 = "aaaaaaaa-0000-4000-8000-000000000002";
const S3 = "aaaaaaaa-0000-4000-8000-000000000003";
const ENV = {
  SUPABASE_URL: "https://ref.supabase.co",
  SUPABASE_ANON_KEY: "anon",
  SUPABASE_SERVICE_ROLE_KEY: "service",
  AGENT_URL: "http://agent:8000",
  TUTOR_SECRET: "s3cret",
};
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

/** A fake Supabase + agent: `rows` are what RLS lets the caller read, `files` what Storage has (name → size). */
function backend(
  rows: { id: string; kind: string; status: string; origin?: string }[],
  files: Record<string, number>,
  agent = 202,
  site: (url: string) => Response = () => new Response("<p>page</p>", { headers: { "content-type": "text/html" } }),
) {
  const calls: Call[] = [];
  const fetch = (input: string | URL | Request, init?: RequestInit) => {
    const url = String(input);
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ method: init?.method ?? "GET", url, headers: new Headers(init?.headers), body });
    if (url.includes("/rest/v1/sources")) return Promise.resolve(json(200, rows));
    if (url.includes("/storage/v1/object/list/kb-files")) {
      const hits = Object.entries(files).filter(([name]) => name.includes(body!.search as string));
      return Promise.resolve(json(200, hits.map(([name, size]) => ({ name, metadata: { size } }))));
    }
    const put = url.match(/\/storage\/v1\/object\/upload\/sign\/kb-files\/(.+)$/);
    if (put) return Promise.resolve(json(200, { url: `/object/upload/sign/kb-files/${put[1]}?token=u` }));
    const sign = url.match(/\/storage\/v1\/object\/sign\/kb-files\/(.+)$/);
    if (sign) return Promise.resolve(json(200, { signedURL: `/object/sign/kb-files/${sign[1]}?token=t` }));
    if (url.endsWith("/health")) return Promise.resolve(json(200, { ok: true }));
    if (url.endsWith("/index")) return Promise.resolve(json(agent, { accepted: [] }));
    if (url.startsWith("https://example.com/")) return Promise.resolve(site(url));
    throw new Error(`unexpected fetch ${url}`);
  };
  const deps: Deps = {
    env: ENV,
    fetch: fetch as typeof globalThis.fetch,
    sleep: () => Promise.resolve(),
    now: () => 0,
    getUser: (token) => Promise.resolve(token === "user-jwt" ? UID : null),
    resolve: (host) =>
      Promise.resolve(host === "example.com" ? ["93.184.216.34"] : host === "inside.test" ? ["10.0.0.1"] : []),
  };
  return { deps, calls };
}

const post = (body: unknown, token = "user-jwt") =>
  new Request("https://fn/tutor-index", {
    method: "POST",
    headers: { authorization: `Bearer ${token}` },
    body: JSON.stringify(body),
  });

Deno.test("index: own pending PDFs get signed URLs and real sizes; the agent gets no key", async () => {
  const { deps, calls } = backend([{ id: S1, kind: "pdf", status: "pending" }, {
    id: S2,
    kind: "pdf",
    status: "failed",
  }], { [`${S1}.pdf`]: 1234, [`${S2}.pdf`]: 99 });
  const res = await handleIndex(post({ source_ids: [S1, S2.toUpperCase(), S1] }), deps);
  assertEquals(res.status, 200);
  assertEquals(await res.json(), { queued: [S1, S2], skipped: [] });
  const read = calls[0];
  assertEquals(read.headers.get("authorization"), "Bearer user-jwt"); // RLS checks ownership
  assertEquals(read.headers.get("accept-profile"), "tutor");
  const list = calls.find((c) => c.url.includes("/object/list/"))!;
  assertEquals(list.body, { prefix: UID, search: `${S1}.pdf`, limit: 10 });
  assertEquals(list.headers.get("authorization"), "Bearer service");
  const agent = calls.find((c) => c.url === "http://agent:8000/index")!;
  assertEquals(agent.headers.get("x-tutor-secret"), "s3cret");
  assertEquals(agent.body, {
    user_id: UID,
    sources: [
      {
        id: S1,
        kind: "pdf",
        byte_size: 1234,
        get_url: `https://ref.supabase.co/storage/v1/object/sign/kb-files/${UID}/${S1}.pdf?token=t`,
      },
      {
        id: S2,
        kind: "pdf",
        byte_size: 99,
        get_url: `https://ref.supabase.co/storage/v1/object/sign/kb-files/${UID}/${S2}.pdf?token=t`,
      },
    ],
  });
  const text = JSON.stringify(agent);
  assertEquals(text.includes("service") || text.includes("user-jwt"), false);
});

Deno.test("index: own links (pending, failed or ready: Refresh) are fetched here and sent one per call", async () => {
  const { deps, calls } = backend(
    [
      { id: S1, kind: "web", status: "pending", origin: "https://example.com/a" },
      { id: S2, kind: "web", status: "ready", origin: "https://example.com/b" },
      { id: S3, kind: "web", status: "indexing", origin: "https://example.com/c" },
    ],
    {},
    202,
    (url) => new Response(`<p>${url}</p>`, { headers: { "content-type": "text/html; charset=utf-8" } }),
  );
  const res = await handleIndex(post({ source_ids: [S1, S2, S3] }), deps);
  assertEquals(await res.json(), { queued: [S1, S2], skipped: [{ id: S3, reason: REASONS.busy }] });
  assertEquals(calls[0].url.includes("select=id,kind,status,origin"), true);
  const signs = calls.filter((c) => c.url.includes("/upload/sign/"));
  assertEquals(signs.map((c) => [c.url, c.headers.get("x-upsert"), c.headers.get("authorization")]), [
    [`https://ref.supabase.co/storage/v1/object/upload/sign/kb-files/${UID}/${S1}.md`, "true", "Bearer service"],
    [`https://ref.supabase.co/storage/v1/object/upload/sign/kb-files/${UID}/${S2}.md`, "true", "Bearer service"],
  ]);
  const page = calls.find((c) => c.url === "https://example.com/a")!;
  assertEquals(page.headers.get("authorization"), null); // the site gets no key or token
  const agent = calls.filter((c) => c.url === "http://agent:8000/index").map((c) => c.body);
  assertEquals(
    agent.sort((a, b) => String(a!.sources).localeCompare(String(b!.sources))),
    [S1, S2].map((id, i) => ({
      user_id: UID,
      sources: [{
        id,
        kind: "web",
        origin: `https://example.com/${"ab"[i]}`,
        put_url: `https://ref.supabase.co/storage/v1/object/upload/sign/kb-files/${UID}/${id}.md?token=u`,
        page: {
          url: `https://example.com/${"ab"[i]}`,
          content_type: "text/html",
          text: `<p>https://example.com/${"ab"[i]}</p>`,
        },
      }],
    })),
  );
  assertEquals(JSON.stringify(agent).includes("service"), false);
});

Deno.test("index: a link that can't be fetched still goes to the agent, with the reason to fail it", async () => {
  const { deps, calls } = backend(
    [
      { id: S1, kind: "web", status: "pending", origin: "https://inside.test/" },
      { id: S2, kind: "web", status: "pending", origin: "https://example.com/gone" },
    ],
    {},
    202,
    () => new Response("no", { status: 404, headers: { "content-type": "text/html" } }),
  );
  const res = await handleIndex(post({ source_ids: [S1, S2] }), deps);
  assertEquals(await res.json(), { queued: [S1, S2], skipped: [] });
  assertEquals(calls.some((c) => c.url.includes("inside.test")), false); // refused before any request
  const sent = calls.filter((c) => c.url === "http://agent:8000/index").map((c) => c.body!.sources as unknown[]);
  const errors = Object.fromEntries(
    sent.flat().map((s) => [(s as { id: string }).id, (s as { error?: string }).error]),
  );
  assertEquals(errors, { [S1]: "blocked_address", [S2]: "http_404" });
});

Deno.test("index: PDFs and links together: one call for the PDFs, one per link", async () => {
  const { deps, calls } = backend([
    { id: S1, kind: "pdf", status: "pending" },
    { id: S2, kind: "web", status: "pending", origin: "https://example.com/a" },
  ], { [`${S1}.pdf`]: 7 });
  assertEquals(await (await handleIndex(post({ source_ids: [S1, S2] }), deps)).json(), {
    queued: [S1, S2],
    skipped: [],
  });
  const kinds = calls.filter((c) => c.url === "http://agent:8000/index").map((c) =>
    (c.body!.sources as { kind: string }[]).map((s) => s.kind).join()
  );
  assertEquals(kinds.sort(), ["pdf", "web"]);
});

Deno.test("index: someone else's, busy and fileless sources are skipped with a reason", async () => {
  const { deps, calls } = backend([
    { id: S1, kind: "pdf", status: "ready" },
    { id: S2, kind: "pdf", status: "pending" },
  ], { [`${S2}.pdf.old`]: 5 });
  const res = await handleIndex(post({ source_ids: [S1, S2, S3] }), deps);
  assertEquals(await res.json(), {
    queued: [],
    skipped: [{ id: S1, reason: REASONS.busy }, { id: S2, reason: REASONS.noFile }, {
      id: S3,
      reason: REASONS.missing,
    }],
  });
  assertEquals(calls.some((c) => c.url.includes("/sign/") || c.url.endsWith("/index")), false); // nothing signed
});

Deno.test("index: paths come from the caller's id, never the request", async () => {
  const { deps, calls } = backend([{ id: S1, kind: "pdf", status: "pending" }], { [`${S1}.pdf`]: 1 });
  await handleIndex(post({ source_ids: [S1], user_id: "someone-else", path: "../x" }), deps);
  const sign = calls.find((c) => c.url.includes("/sign/"))!;
  assertEquals(sign.url, `https://ref.supabase.co/storage/v1/object/sign/kb-files/${UID}/${S1}.pdf`);
  assertEquals(sign.body, { expiresIn: 3600 });
});

for (
  const bad of [{}, { source_ids: [] }, { source_ids: ["x"] }, { source_ids: "a" }, {
    source_ids: Array.from({ length: 21 }, (_, i) => `aaaaaaaa-0000-4000-8000-${String(i).padStart(12, "0")}`),
  }]
) {
  Deno.test(`index: bad body ${JSON.stringify(bad).slice(0, 40)} → 400`, async () => {
    const { deps, calls } = backend([], {});
    assertEquals((await handleIndex(post(bad), deps)).status, 400);
    assertEquals(calls.length, 0);
  });
}

Deno.test("index: no valid JWT → 401, nothing read", async () => {
  const { deps, calls } = backend([], {});
  assertEquals((await handleIndex(post({ source_ids: [S1] }, "forged"), deps)).status, 401);
  assertEquals(calls.length, 0);
});

Deno.test("index: the agent refusing → 502 with a line to retry", async () => {
  const { deps } = backend([{ id: S1, kind: "pdf", status: "pending" }], { [`${S1}.pdf`]: 1 }, 401);
  const res = await handleIndex(post({ source_ids: [S1] }), deps);
  assertEquals(res.status, 502);
  assertEquals(typeof (await res.json()).error, "string");
});

Deno.test("index: no service key → 500 misconfigured", async () => {
  const { deps } = backend([{ id: S1, kind: "pdf", status: "pending" }], {});
  deps.env = { ...ENV, SUPABASE_SERVICE_ROLE_KEY: undefined };
  assertEquals((await handleIndex(post({ source_ids: [S1] }), deps)).status, 500);
});
