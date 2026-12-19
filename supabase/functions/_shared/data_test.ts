import { assertEquals, assertMatch } from "jsr:@std/assert@1.0.13";
import { handleData, OPS, type Query } from "./data.ts";

const ENV = { TUTOR_SECRET: "s3cret" };
const UID = "00000000-0000-0000-0000-000000000001";
const CHAT = "00000000-0000-0000-0000-000000000002";

/** Fake query: records each call and answers with the queued rows (last one repeats). */
function fakeQuery(...replies: unknown[][][]) {
  const calls: { sql: string; params: unknown[] }[] = [];
  const query: Query = (sql, params) => {
    calls.push({ sql, params });
    return Promise.resolve(replies.length > 1 ? replies.shift()! : replies[0] ?? []);
  };
  return { query, calls };
}

const post = (body: unknown, headers: Record<string, string> = { "x-tutor-secret": "s3cret" }) =>
  new Request("http://localhost/tutor-data", {
    method: "POST",
    headers: { "content-type": "application/json", ...headers },
    body: typeof body === "string" ? body : JSON.stringify(body),
  });

async function call(req: Request, query: Query, env: Record<string, string> = ENV) {
  const res = await handleData(req, { env, query });
  return { status: res.status, body: await res.json(), headers: res.headers };
}

for (
  const headers of [{} as Record<string, string>, { "x-tutor-secret": "wrong" }, {
    "x-tutor-secret": "s3cret-and-more",
  }]
) {
  Deno.test(`missing or wrong secret → 401, no query (${JSON.stringify(headers)})`, async () => {
    const { query, calls } = fakeQuery();
    const out = await call(post({ op: "count_turn", args: {} }, headers), query);
    assertEquals(out.status, 401);
    assertEquals(typeof out.body.error, "string");
    assertEquals(calls.length, 0);
  });
}

Deno.test("no TUTOR_SECRET in env → 500, even with an empty header", async () => {
  const { query, calls } = fakeQuery();
  const out = await call(post({ op: "count_turn", args: {} }, { "x-tutor-secret": "" }), query, {});
  assertEquals(out.status, 500);
  assertEquals(calls.length, 0);
});

Deno.test("unknown op → 400 naming it, no query; no CORS headers", async () => {
  const { query, calls } = fakeQuery();
  const out = await call(post({ op: "drop_everything", args: {} }), query);
  assertEquals(out.status, 400);
  assertMatch(out.body.error, /unknown op/);
  assertEquals(calls.length, 0);
  assertEquals(out.headers.get("access-control-allow-origin"), null);
});

Deno.test("an inherited property name is not an op", async () => {
  const { query } = fakeQuery();
  assertEquals((await call(post({ op: "constructor", args: {} }), query)).status, 400);
  assertEquals((await call(post({ op: "toString", args: {} }), query)).status, 400);
});

Deno.test("GET → 405; body not JSON → 400; missing args → 400 naming them", async () => {
  const { query, calls } = fakeQuery();
  const get = new Request("http://localhost/tutor-data", { headers: { "x-tutor-secret": "s3cret" } });
  assertEquals((await call(get, query)).status, 405);
  assertEquals((await call(post("not json"), query)).status, 400);
  const out = await call(post({ op: "load_chat", args: { chat_id: CHAT } }), query);
  assertEquals(out.status, 400);
  assertMatch(out.body.error, /user_id/);
  assertEquals(calls.length, 0);
});

Deno.test("load_chat filters on the user and returns the row or null", async () => {
  const row = [CHAT, UID, "p1", "T", [{ kind: "request" }]];
  const { query, calls } = fakeQuery([row], []);
  const args = { chat_id: CHAT, user_id: UID };
  assertEquals((await call(post({ op: "load_chat", args }), query)).body, { result: row });
  assertEquals(calls[0].params, [CHAT, UID]);
  assertMatch(calls[0].sql, /WHERE id = \$1 AND user_id = \$2/);
  assertEquals((await call(post({ op: "load_chat", args }), query)).body, { result: null });
});

Deno.test("append_history: true only when a row changed; length guard and owner in the SQL", async () => {
  const { query, calls } = fakeQuery([[1]], []);
  const args = { chat_id: CHAT, user_id: UID, expected_len: 4, messages: "[]" };
  assertEquals((await call(post({ op: "append_history", args }), query)).body, { result: true });
  assertEquals((await call(post({ op: "append_history", args }), query)).body, { result: false });
  assertMatch(calls[0].sql, /user_id = \$3 AND jsonb_array_length\(history\) = \$4/);
  assertEquals(calls[0].params, ["[]", CHAT, UID, 4]);
});

Deno.test("search_legs: two ranked queries, vector sent as pgvector text", async () => {
  const { query, calls } = fakeQuery([["a"], ["b"]], [["b"]]);
  const args = { project_id: "p", query: "gears", vec: [0, 0.5], n: 30, source_id: null, prefix: null };
  assertEquals((await call(post({ op: "search_legs", args }), query)).body, { result: [["a", "b"], ["b"]] });
  assertEquals(calls.map((c) => c.params), [["p", null, null, "[0,0.5]", 30], ["p", null, null, "gears", 30]]);
});

Deno.test("search_legs rejects a vector that isn't numbers", async () => {
  const { query, calls } = fakeQuery();
  const args = { project_id: "p", query: "q", vec: ["1); DROP"], n: 30, source_id: null, prefix: null };
  assertEquals((await call(post({ op: "search_legs", args }), query)).status, 400);
  assertEquals(calls.length, 0);
});

Deno.test("a failing query → 500 with a fixed line (no SQL or DB detail)", async () => {
  const query: Query = () => Promise.reject(new Error('password authentication failed for user "postgres"'));
  const out = await call(post({ op: "count_turn", args: {} }), query);
  assertEquals(out.status, 500);
  assertEquals(out.body, { error: "data op failed" });
});

Deno.test("count_turn returns the number", async () => {
  const { query } = fakeQuery([[7]]);
  assertEquals((await call(post({ op: "count_turn", args: {} }), query)).body, { result: 7 });
});

Deno.test("the op list is exactly the server path's (db.STORE_OPS)", () => {
  assertEquals(Object.keys(OPS).sort(), [
    "append_history",
    "chapters",
    "count_turn",
    "hits",
    "load_chat",
    "mastery",
    "recent_questions",
    "record_attempt",
    "search_legs",
    "section_chunks",
    "section_ref",
    "sources",
    "uncount_turn",
  ]);
});
