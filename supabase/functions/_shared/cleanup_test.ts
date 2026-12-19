import { assert, assertEquals, assertRejects } from "jsr:@std/assert@1.0.13";
import {
  type Account,
  type Accounts,
  type CleanupDeps,
  handleCleanup,
  type Mail,
  MAX_DELETIONS,
  MAX_EMAILS,
  removeUnder,
  resendSend,
  runCleanup,
  type SendResult,
} from "./cleanup.ts";

const NOW = Date.parse("2027-01-26T03:00:00Z");
const DAY = 86_400_000;
const SENDING = {
  CLEANUP_SECRET: "s3cret",
  CLEANUP_SENDING: "on",
  RESEND_API_KEY: "re_x",
  CLEANUP_FROM: "t@x.test",
  OWNER_EMAIL: "owner@x.test",
};
const uid = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;

function acct(n: number, state: Account["state"], extra: Partial<Account> = {}): Account {
  return {
    id: uid(n),
    email: `u${n}@x.test`,
    state,
    last_active: new Date(NOW - 50 * DAY).toISOString(),
    warned_at: null,
    failed_days: [],
    passages: 10,
    file_bytes: 0,
    ...extra,
  };
}

type World = {
  accounts: Account[];
  free?: number;
  everWarned?: boolean;
  bucket?: boolean;
  files?: Record<string, string[]>;
  stuck?: { id: string; user_id: string }[];
  orphans?: string[];
  capacity?: { db: number; file: number };
  send?: (m: Mail) => SendResult;
  /** Accounts that came back between the list and the re-check. */
  cameBack?: string[];
};

/** Fake database, Auth admin, Storage and mailer; records every write. */
function fake(w: World, env: Record<string, string> = SENDING) {
  const calls = {
    deleted: [] as string[],
    removed: [] as string[],
    meta: [] as [string, Record<string, unknown>][],
    mails: [] as Mail[],
    failedStuck: [] as string[],
    logs: [] as string[],
  };
  const deps: CleanupDeps = {
    env,
    now: () => NOW,
    log: (l) => calls.logs.push(l),
    rpc: (fn, args) => {
      if (fn === "capacity_usage") {
        const c = w.capacity ?? { db: 0.1, file: 0.1 };
        return Promise.resolve({ db_bytes: c.db * 500, db_max: 500, file_bytes: c.file * 1000, file_max: 1000 });
      }
      if (fn === "cleanup_accounts") {
        const only = args?.only_user as string | undefined;
        const list = only ? w.accounts.filter((a) => a.id === only && !w.cameBack?.includes(only)) : w.accounts;
        const out: Accounts = { free_accounts: w.free ?? 100, ever_warned: w.everWarned ?? true, accounts: list };
        return Promise.resolve(out);
      }
      if (fn === "cleanup_files") return Promise.resolve({ stuck: w.stuck ?? [], orphans: w.orphans ?? [] });
      if (fn === "fail_stuck_sources") {
        calls.failedStuck.push(...(args!.ids as string[]));
        return Promise.resolve(1);
      }
      throw new Error(`unexpected rpc ${fn}`);
    },
    deleteUser: (id) => (calls.deleted.push(id), Promise.resolve()),
    setAppMetadata: (id, meta) => (calls.meta.push([id, meta]), Promise.resolve()),
    bucketExists: () => Promise.resolve(w.bucket ?? true),
    listFiles: (folder) => Promise.resolve(w.files?.[folder] ?? []),
    removeFiles: (paths) => (calls.removed.push(...paths), Promise.resolve()),
    send: (m) => (calls.mails.push(m), Promise.resolve(w.send ? w.send(m) : { ok: true })),
  };
  return { deps, calls };
}

const LIVE = { mode: "live", approveBulk: false } as const;
const DRY = { mode: "dry_run", approveBulk: false } as const;

Deno.test("dry run changes nothing and lists who would be warned and deleted", async () => {
  const { deps, calls } = fake({
    accounts: [acct(1, "warn"), acct(2, "delete_inactive"), acct(3, "delete_request")],
    stuck: [{ id: uid(9), user_id: uid(1) }],
    orphans: [`${uid(1)}/${uid(8)}.pdf`],
  });
  const r = await runCleanup(deps, DRY);
  assertEquals([calls.deleted, calls.removed, calls.meta, calls.mails, calls.failedStuck], [[], [], [], [], []]);
  assertEquals(r.would_warn.map((e) => e.id), [uid(1)]);
  assertEquals(r.would_delete.map((e) => e.id).sort(), [uid(2), uid(3)]);
  assertEquals([r.files.stuck, r.files.orphans], [[uid(9)], [`${uid(1)}/${uid(8)}.pdf`]]);
  assertEquals(r.sending, false);
});

Deno.test("sending off: no warnings, no inactive deletions; a requested deletion still happens", async () => {
  for (
    const env of [{ CLEANUP_SECRET: "s" }, { ...SENDING, RESEND_API_KEY: "" }, { ...SENDING, CLEANUP_SENDING: "off" }]
  ) {
    const { deps, calls } = fake(
      { accounts: [acct(1, "warn"), acct(2, "delete_inactive"), acct(3, "delete_request")] },
      env,
    );
    const r = await runCleanup(deps, LIVE);
    assertEquals(calls.mails, []);
    assertEquals(calls.meta, []);
    assertEquals(calls.deleted, [uid(3)]);
    assertEquals(r.would_warn.map((e) => e.id), [uid(1)]);
    assertEquals(r.would_delete.map((e) => e.id), [uid(2)]);
  }
});

Deno.test("live: warned_at is written only after Resend accepts", async () => {
  const { deps, calls } = fake({ accounts: [acct(1, "warn")] });
  const r = await runCleanup(deps, LIVE);
  assertEquals(calls.mails.map((m) => m.to), ["u1@x.test"]);
  assert(calls.mails[0].text.includes("2027-02-02")); // idle since 50 days: deleted 7 days after this warning
  assertEquals(calls.meta, [[uid(1), { warned_at: new Date(NOW).toISOString() }]]);
  assertEquals(r.warned.length, 1);
});

Deno.test("an outage, missing key or unverified domain never counts against the user and stops sending", async () => {
  const { deps, calls } = fake({
    accounts: [acct(1, "warn"), acct(2, "warn")],
    send: () => ({ ok: false, perAddress: false, reason: "403 validation_error: domain is not verified" }),
  });
  const r = await runCleanup(deps, LIVE);
  assertEquals(calls.mails.length, 1);
  assertEquals(calls.meta, []);
  assertEquals(r.would_warn.map((e) => e.id), [uid(1), uid(2)]);
  assert(r.errors[0].startsWith("sending stopped"));
});

Deno.test("a bad address counts one failed day; the third day sets warned_at anyway", async () => {
  const bad = (): SendResult => ({ ok: false, perAddress: true, reason: "422 Invalid `to` field" });
  const old = new Date(NOW - 60 * DAY).toISOString().slice(0, 10); // before the last activity: doesn't count
  const { deps, calls } = fake({
    accounts: [acct(1, "warn", { failed_days: [old] }), acct(2, "warn", { failed_days: ["2027-01-24", "2027-01-25"] })],
    send: bad,
  });
  await runCleanup(deps, LIVE);
  assertEquals(calls.meta, [
    [uid(1), { warn_failed_days: ["2027-01-26"] }],
    [uid(2), {
      warn_failed_days: ["2027-01-24", "2027-01-25", "2027-01-26"],
      warned_at: new Date(NOW).toISOString(),
      warn_undeliverable: true,
    }],
  ]);
});

Deno.test("an account with no email counts as undeliverable, without a send", async () => {
  const { deps, calls } = fake({ accounts: [acct(1, "warn", { email: null })] });
  await runCleanup(deps, LIVE);
  assertEquals(calls.mails, []);
  assertEquals(calls.meta, [[uid(1), { warn_failed_days: ["2027-01-26"] }]]);
});

Deno.test("at most 50 emails and 50 deletions per run", async () => {
  const many = (state: Account["state"], from: number) => Array.from({ length: 60 }, (_, i) => acct(from + i, state));
  const { deps, calls } = fake({ accounts: [...many("warn", 1), ...many("delete_inactive", 100)], free: 10_000 });
  const r = await runCleanup(deps, LIVE);
  assertEquals([calls.mails.length, calls.deleted.length], [MAX_EMAILS, MAX_DELETIONS]);
  assertEquals([r.would_warn.length, r.deferred], [10, 10]);
});

Deno.test("brake: >20 accounts and >20% of free accounts due stops the run until the owner approves", async () => {
  const world = () => ({
    accounts: [
      ...Array.from({ length: 21 }, (_, i) => acct(i + 1, "delete_inactive")),
      ...Array.from({ length: 21 }, (_, i) => acct(i + 50, "warn")),
    ],
    free: 100,
  });
  const held = fake(world());
  const r = await runCleanup(held.deps, LIVE);
  assertEquals([held.calls.deleted, held.calls.mails.map((m) => m.to)], [[], ["owner@x.test"]]); // the alert only
  assertEquals(r.alerts.length, 2);
  assert(held.calls.logs.some((l) => l.startsWith("ALERT")));
  const approved = fake(world());
  await runCleanup(approved.deps, { mode: "live", approveBulk: true });
  assertEquals([approved.calls.deleted.length, approved.calls.mails.length], [21, 21]);
  // 21 of 200 is under 20%: no brake
  const small = fake({ ...world(), free: 200 });
  await runCleanup(small.deps, LIVE);
  assertEquals(small.calls.deleted.length, 21);
});

Deno.test("the first warning run needs the owner's approval even when small", async () => {
  const first = fake({ accounts: [acct(1, "warn")], everWarned: false });
  const r = await runCleanup(first.deps, LIVE);
  assertEquals(first.calls.mails.map((m) => m.to), ["owner@x.test"]);
  assert(r.alerts[0].includes("first warning run"));
  const ok = fake({ accounts: [acct(1, "warn")], everWarned: false });
  await runCleanup(ok.deps, { mode: "live", approveBulk: true });
  assertEquals(ok.calls.mails.map((m) => m.to), ["u1@x.test"]);
});

Deno.test("deletion: re-checks, removes only {uid}/ files, then deletes the user", async () => {
  const { deps, calls } = fake({
    accounts: [acct(1, "delete_request"), acct(2, "delete_inactive"), acct(3, "delete_inactive")],
    files: { [`${uid(1)}/`]: [`${uid(1)}/${uid(7)}.pdf`, `${uid(1)}/${uid(8)}.md`] },
    cameBack: [uid(3)],
  });
  const r = await runCleanup(deps, LIVE);
  assertEquals(calls.removed, [`${uid(1)}/${uid(7)}.pdf`, `${uid(1)}/${uid(8)}.md`]);
  assertEquals(calls.deleted, [uid(1), uid(2)]);
  assertEquals(r.skipped.map((e) => [e.id, e.why]), [[uid(3), "no longer due"]]);
  assertEquals(r.deleted.map((e) => e.files), [2, 0]);
});

Deno.test("a file listed outside the user's folder skips that user: nothing removed, not deleted", async () => {
  const { deps, calls } = fake({
    accounts: [acct(1, "delete_request")],
    files: { [`${uid(1)}/`]: [`${uid(1)}/${uid(7)}.pdf`, `${uid(2)}/${uid(8)}.pdf`] },
  });
  const r = await runCleanup(deps, LIVE);
  assertEquals([calls.removed, calls.deleted], [[], []]);
  assert(String(r.skipped[0].why).includes("refused to remove outside"));
});

Deno.test("removeUnder refuses other folders and ..", async () => {
  const { deps } = fake({ accounts: [] });
  await assertRejects(() => removeUnder(deps, uid(1), [`${uid(1)}/../${uid(2)}/x.pdf`]));
  await assertRejects(() => removeUnder(deps, uid(1), [`${uid(10)}/x.pdf`]));
  await assertRejects(() => removeUnder(deps, uid(1), [`${uid(1)}x/y.pdf`]));
});

Deno.test("no kb-files bucket yet: file work skipped, accounts still deleted", async () => {
  const { deps, calls } = fake({
    accounts: [acct(1, "delete_request")],
    bucket: false,
    stuck: [{ id: uid(9), user_id: uid(1) }],
    orphans: [`${uid(1)}/${uid(8)}.pdf`],
  });
  const r = await runCleanup(deps, LIVE);
  assertEquals([calls.removed, calls.deleted, calls.failedStuck], [[], [uid(1)], [uid(9)]]);
  assert(r.notes.some((n) => n.includes("bucket not found")));
});

Deno.test("stuck uploads lose their files then fail; orphans are removed; odd paths only reported", async () => {
  const odd = "readme.txt";
  const { deps, calls } = fake({
    accounts: [],
    stuck: [{ id: uid(9), user_id: uid(1) }],
    orphans: [`${uid(2)}/${uid(8)}.pdf`, odd],
  });
  const r = await runCleanup(deps, LIVE);
  assertEquals(calls.removed, [`${uid(1)}/${uid(9)}.pdf`, `${uid(1)}/${uid(9)}.md`, `${uid(2)}/${uid(8)}.pdf`]);
  assertEquals(calls.failedStuck, [uid(9)]);
  assertEquals([r.files.removed, r.files.unexpected], [1, [odd]]);
});

Deno.test("capacity alert at 80%: logged always, emailed to the owner only when sending is on", async () => {
  const off = fake({ accounts: [], capacity: { db: 0.81, file: 0.1 } }, { CLEANUP_SECRET: "s" });
  const r = await runCleanup(off.deps, LIVE);
  assertEquals(r.alerts, ["Supabase database is at 81% of the Free plan"]);
  assertEquals(off.calls.mails, []);
  assert(off.calls.logs.some((l) => l.includes("81%")));
  const on = fake({ accounts: [], capacity: { db: 0.5, file: 0.9 } });
  await runCleanup(on.deps, LIVE);
  assertEquals(on.calls.mails.map((m) => [m.to, m.text]), [[
    "owner@x.test",
    "Supabase file storage is at 90% of the Free plan",
  ]]);
  const calm = fake({ accounts: [], capacity: { db: 0.79, file: 0.79 } });
  assertEquals((await runCleanup(calm.deps, LIVE)).alerts, []);
});

// --- the HTTP handler ---

const post = (body: unknown, secret = "s3cret") =>
  new Request("http://x/tutor-cleanup", {
    method: "POST",
    headers: secret ? { "x-cleanup-secret": secret } : {},
    body: body === undefined ? undefined : JSON.stringify(body),
  });

Deno.test("handler: the cron secret is required", async () => {
  const { deps, calls } = fake({ accounts: [acct(1, "delete_request")] });
  for (const req of [post({ mode: "live" }, ""), post({ mode: "live" }, "s3cre"), post({ mode: "live" }, "s3cretX")]) {
    assertEquals((await handleCleanup(req, deps)).status, 401);
  }
  assertEquals((await handleCleanup(new Request("http://x", { method: "GET" }), deps)).status, 405);
  const noSecret = fake({ accounts: [] }, { CLEANUP_SENDING: "on" });
  assertEquals((await handleCleanup(post({}), noSecret.deps)).status, 500);
  assertEquals(calls.deleted, []);
});

Deno.test("handler: dry run by default; live only when asked; bad bodies refused", async () => {
  const { deps, calls } = fake({ accounts: [acct(1, "delete_request")] });
  const dry = await handleCleanup(post(undefined), deps);
  assertEquals([(await dry.json()).mode, calls.deleted], ["dry_run", []]);
  assertEquals((await handleCleanup(post({ mode: "yolo" }), deps)).status, 400);
  assertEquals(
    (await handleCleanup(
      new Request("http://x", { method: "POST", headers: { "x-cleanup-secret": "s3cret" }, body: "{" }),
      deps,
    )).status,
    400,
  );
  const live = await handleCleanup(post({ mode: "live" }), deps);
  assertEquals([live.status, calls.deleted], [200, [uid(1)]]);
  assert(calls.logs.some((l) => l.startsWith("tutor-cleanup report")));
});

Deno.test("handler: a database error is a 500 with the message, logged", async () => {
  const { deps, calls } = fake({ accounts: [] });
  deps.rpc = () => Promise.reject(new Error("rpc cleanup_accounts: boom"));
  const res = await handleCleanup(post({}), deps);
  assertEquals([res.status, (await res.json()).error], [500, "rpc cleanup_accounts: boom"]);
  assert(calls.logs.some((l) => l.includes("boom")));
});

// --- Resend ---

function resendReply(status: number, body: unknown) {
  const seen: Request[] = [];
  const fetch = ((input: string | URL | Request, init?: RequestInit) => {
    seen.push(new Request(String(input), init));
    return Promise.resolve(new Response(JSON.stringify(body), { status }));
  }) as typeof globalThis.fetch;
  return { fetch, seen };
}
const MAIL: Mail = { to: "u@x.test", subject: "s", text: "t", idempotencyKey: "k1" };

Deno.test("resend: sends with the key, idempotency key and from address", async () => {
  const { fetch, seen } = resendReply(200, { id: "e1" });
  assertEquals(await resendSend(fetch, "re_key", "Tutor <t@x.test>", MAIL), { ok: true });
  const req = seen[0];
  assertEquals([req.url, req.headers.get("authorization"), req.headers.get("idempotency-key")], [
    "https://api.resend.com/emails",
    "Bearer re_key",
    "k1",
  ]);
  assertEquals(await req.json(), { from: "Tutor <t@x.test>", to: ["u@x.test"], subject: "s", text: "t" });
});

Deno.test("resend: only a refused `to` is the address's fault", async () => {
  const cases: [number, unknown, boolean][] = [
    [422, { name: "validation_error", message: "Invalid `to` field. The email address needs to follow ..." }, true],
    [400, { name: "validation_error", message: "Invalid `to` field." }, true],
    [403, { name: "validation_error", message: "The x.test domain is not verified." }, false],
    [403, { name: "validation_error", message: "You can only send testing emails to your own email address" }, false],
    [422, { name: "validation_error", message: "Invalid `from` field. The email address needs to follow ..." }, false],
    [401, { name: "missing_api_key", message: "Missing API key" }, false],
    [429, { name: "daily_quota_exceeded", message: "quota" }, false],
    [500, { name: "application_error", message: "oops" }, false],
  ];
  for (const [status, body, perAddress] of cases) {
    const res = await resendSend(resendReply(status, body).fetch, "k", "f", MAIL);
    assertEquals(res.ok === false && res.perAddress, perAddress, JSON.stringify(body));
  }
  const down = (() => Promise.reject(new Error("connection refused"))) as typeof globalThis.fetch;
  assertEquals(await resendSend(down, "k", "f", MAIL), {
    ok: false,
    perAddress: false,
    reason: "network: connection refused",
  });
});
