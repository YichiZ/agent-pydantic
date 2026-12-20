// The daily clean-up job (tutor-cleanup, §4.7 and the implementation plan's step 7 rules): warn accounts idle 38+
// days, delete those warned 7+ days ago and still idle, act on Delete my account, remove stuck uploads and orphan
// files, alert at 80% capacity. Database, Auth admin, Storage and email are injected so the tests run offline.
//
// Safety rules (binding, stricter than §4.7):
// - dry_run is the default; only {"mode": "live"} changes anything.
// - Sending is on only with CLEANUP_SENDING=on, RESEND_API_KEY and CLEANUP_FROM (a verified Resend domain). With
//   sending off no one is warned and no inactive account is deleted; the report lists who would be.
// - warned_at is written only after Resend accepts the email. Only a failure about that address (a refused `to`, or
//   no email at all) counts toward the 3 failed days after which warned_at is set anyway; a missing key, an
//   unverified domain, a quota or an outage never does, and stops sending for the rest of the run.
// - The brake: more than 20 accounts and more than 20% of free accounts due at once, or the very first warning run,
//   needs the owner's {"approve_bulk": true} on that one call. At most 50 emails and 50 deletions per run.
// - never_delete accounts are never listed (SQL). Files are removed only under the deleted user's own {uid}/.

import type { Env } from "./agent.ts";

export type AccountState = "warn" | "delete_inactive" | "delete_request";
export interface Account {
  id: string;
  email: string | null;
  state: AccountState;
  last_active: string;
  warned_at: string | null;
  failed_days: string[];
  passages: number;
  file_bytes: number;
}
export interface Accounts {
  free_accounts: number;
  ever_warned: boolean;
  accounts: Account[];
}
export interface Capacity {
  db_bytes: number;
  db_max: number;
  file_bytes: number;
  file_max: number;
}
export interface FileWork {
  stuck: { id: string; user_id: string }[];
  orphans: string[];
}
export interface Mail {
  to: string;
  subject: string;
  text: string;
  idempotencyKey: string;
}
export type SendResult = { ok: true } | { ok: false; perAddress: boolean; reason: string };

export interface CleanupDeps {
  env: Env;
  now: () => number;
  log: (line: string) => void;
  /** A tutor schema function, as service_role. */
  rpc: (fn: string, args?: Record<string, unknown>) => Promise<unknown>;
  deleteUser: (id: string) => Promise<void>;
  /** Merges keys into the user's app_metadata. */
  setAppMetadata: (id: string, meta: Record<string, unknown>) => Promise<void>;
  /** Whether the kb-files bucket exists (step 5 creates it). */
  bucketExists: () => Promise<boolean>;
  /** Every object path under this folder ("{uid}/"), all pages. */
  listFiles: (folder: string) => Promise<string[]>;
  removeFiles: (paths: string[]) => Promise<void>;
  send: (mail: Mail) => Promise<SendResult>;
}

export const MAX_EMAILS = 50;
export const MAX_DELETIONS = 50;
const BRAKE_ACCOUNTS = 20;
const BRAKE_SHARE = 0.2;
const FAILED_DAYS = 3;
const ALERT_AT = 0.8;
const DAY_MS = 86_400_000;
const DELETE_AFTER_DAYS = 45;
const WARNING_DAYS = 7;
const APP_URL = "https://main.d1bdtuu1pmh5v9.amplifyapp.com";
const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
const KB_PATH = new RegExp(`^(${UUID})/${UUID}\\.(pdf|md)$`);

export interface Options {
  mode: "dry_run" | "live";
  approveBulk: boolean;
}

type Entry = { id: string; email: string | null; [k: string]: unknown };
export interface Report {
  mode: Options["mode"];
  at: string;
  sending: boolean;
  notes: string[];
  alerts: string[];
  errors: string[];
  capacity: Capacity & { db_share: number; file_share: number };
  free_accounts: number;
  due: Record<AccountState, number>;
  deleted: Entry[];
  would_delete: Entry[];
  skipped: Entry[];
  deferred: number;
  warned: Entry[];
  would_warn: Entry[];
  warn_failed: Entry[];
  files: { bucket: boolean; stuck: string[]; orphans: string[]; removed: number; unexpected: string[] };
}

const day = (ms: number) => new Date(ms).toISOString().slice(0, 10);
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** More than 20 accounts and more than 20% of free accounts at once: probably a bug (lost activity rows). */
export const brakeTrips = (n: number, free: number) => n > BRAKE_ACCOUNTS && n > BRAKE_SHARE * free;

/** The only way files are removed: every path must lie under {uid}/ (no "..", no other folder). */
export async function removeUnder(deps: CleanupDeps, uid: string, paths: string[]): Promise<void> {
  const bad = paths.filter((p) => !p.startsWith(`${uid}/`) || p.includes(".."));
  if (bad.length) throw new Error(`refused to remove outside ${uid}/: ${bad.join(", ")}`);
  if (paths.length) await deps.removeFiles(paths);
}

export function warningMail(a: Account, now: number, appUrl: string): Mail {
  const on = day(Math.max(Date.parse(a.last_active) + DELETE_AFTER_DAYS * DAY_MS, now + WARNING_DAYS * DAY_MS));
  return {
    to: a.email ?? "",
    subject: "Your Tutor account will be deleted",
    text: `Your Tutor account will be deleted on ${on} because it hasn't been used.\n\n` +
      `Sign in to keep it: ${appUrl}\n\nFree accounts inactive for 45 days are deleted.`,
    idempotencyKey: `tutor-warning-${a.id}-${day(now)}`,
  };
}

export async function runCleanup(deps: CleanupDeps, opts: Options): Promise<Report> {
  const { env, now: clock } = deps;
  const now = clock();
  const live = opts.mode === "live";
  const r: Report = {
    mode: opts.mode,
    at: new Date(now).toISOString(),
    sending: false,
    notes: [],
    alerts: [],
    errors: [],
    capacity: { db_bytes: 0, db_max: 0, file_bytes: 0, file_max: 0, db_share: 0, file_share: 0 },
    free_accounts: 0,
    due: { warn: 0, delete_inactive: 0, delete_request: 0 },
    deleted: [],
    would_delete: [],
    skipped: [],
    deferred: 0,
    warned: [],
    would_warn: [],
    warn_failed: [],
    files: { bucket: false, stuck: [], orphans: [], removed: 0, unexpected: [] },
  };

  const missing = ["RESEND_API_KEY", "CLEANUP_FROM"].filter((k) => !env[k]);
  r.sending = live && env.CLEANUP_SENDING === "on" && missing.length === 0;
  if (!live) r.notes.push("dry run: nothing changed");
  else if (env.CLEANUP_SENDING !== "on") {
    r.notes.push("sending off (CLEANUP_SENDING is not on): no warnings, no inactive deletions");
  } else if (missing.length) r.notes.push(`sending off: ${missing.join(", ")} missing`);

  // Capacity (§4.5.1): alert at 80%; step 5 pauses uploads at 95%.
  const cap = (await deps.rpc("capacity_usage")) as Capacity;
  r.capacity = { ...cap, db_share: cap.db_bytes / cap.db_max, file_share: cap.file_bytes / cap.file_max };
  for (const [what, share] of [["database", r.capacity.db_share], ["file storage", r.capacity.file_share]] as const) {
    if (share >= ALERT_AT) r.alerts.push(`Supabase ${what} is at ${Math.round(share * 100)}% of the Free plan`);
  }

  const accounts = (await deps.rpc("cleanup_accounts")) as Accounts;
  r.free_accounts = accounts.free_accounts;
  const of = (s: AccountState) => accounts.accounts.filter((a) => a.state === s);
  const requests = of("delete_request"), inactive = of("delete_inactive"), warns = of("warn");
  r.due = { warn: warns.length, delete_inactive: inactive.length, delete_request: requests.length };

  const deleteBrake = brakeTrips(inactive.length, accounts.free_accounts);
  const warnBrake = brakeTrips(warns.length, accounts.free_accounts);
  const firstRun = !accounts.ever_warned && warns.length > 0;
  if (deleteBrake && !opts.approveBulk) {
    r.alerts.push(
      `brake: ${inactive.length} of ${accounts.free_accounts} free accounts due for deletion; ` +
        `approve with {"mode": "live", "approve_bulk": true}`,
    );
  }
  if ((warnBrake || firstRun) && !opts.approveBulk) {
    r.alerts.push(
      `brake: ${warns.length} of ${accounts.free_accounts} free accounts due a warning` +
        `${firstRun ? " (first warning run)" : ""}; approve with {"mode": "live", "approve_bulk": true}`,
    );
  }
  const mayDeleteInactive = r.sending && (!deleteBrake || opts.approveBulk);
  const mayWarn = r.sending && ((!warnBrake && !firstRun) || opts.approveBulk);

  try {
    r.files.bucket = await deps.bucketExists();
  } catch (e) {
    r.errors.push(`kb-files bucket check: ${errText(e)}`);
  }
  if (!r.files.bucket) r.notes.push("kb-files bucket not found: file work skipped");

  await deleteAccounts(deps, r, live, [...requests, ...(mayDeleteInactive ? inactive : [])]);
  if (!mayDeleteInactive) r.would_delete.push(...inactive.map(entry));
  await warnAccounts(deps, r, mayWarn, warns, now);
  await cleanFiles(deps, r, live);

  for (const a of r.alerts) deps.log(`ALERT tutor-cleanup: ${a}`);
  if (r.alerts.length && r.sending && env.OWNER_EMAIL) {
    const sent = await deps.send({
      to: env.OWNER_EMAIL,
      subject: "Tutor clean-up needs you",
      text: r.alerts.join("\n"),
      idempotencyKey: `tutor-alert-${day(now)}`,
    });
    if (!sent.ok) r.errors.push(`owner alert email: ${sent.reason}`);
  }
  return r;
}

const entry = (a: Account): Entry => ({
  id: a.id,
  email: a.email,
  reason: a.state,
  last_active: a.last_active,
  passages: a.passages,
  file_bytes: a.file_bytes,
});

async function deleteAccounts(deps: CleanupDeps, r: Report, live: boolean, due: Account[]): Promise<void> {
  r.deferred = Math.max(0, due.length - MAX_DELETIONS);
  for (const a of due.slice(0, MAX_DELETIONS)) {
    if (!live) {
      r.would_delete.push(entry(a));
      continue;
    }
    try {
      // Re-check just before deleting: they may have come back since the list was made.
      const now = (await deps.rpc("cleanup_accounts", { only_user: a.id })) as Accounts;
      if (!now.accounts.some((x) => x.state === a.state)) {
        r.skipped.push({ ...entry(a), why: "no longer due" });
        continue;
      }
      let files = 0;
      if (r.files.bucket) {
        const paths = await deps.listFiles(`${a.id}/`);
        await removeUnder(deps, a.id, paths); // Supabase won't delete a user who still owns objects
        files = paths.length;
      }
      await deps.deleteUser(a.id); // ON DELETE CASCADE takes projects, sources, passages, chats, attempts
      r.deleted.push({ ...entry(a), files });
    } catch (e) {
      r.skipped.push({ ...entry(a), why: errText(e) });
    }
  }
}

async function warnAccounts(deps: CleanupDeps, r: Report, mayWarn: boolean, due: Account[], now: number) {
  const appUrl = deps.env.APP_URL || APP_URL;
  let sent = 0;
  for (const a of due) {
    if (!mayWarn || sent >= MAX_EMAILS) {
      r.would_warn.push(entry(a));
      continue;
    }
    sent++;
    const res: SendResult = a.email
      ? await deps.send(warningMail(a, now, appUrl))
      : { ok: false, perAddress: true, reason: "no email address" };
    try {
      if (res.ok) {
        await deps.setAppMetadata(a.id, { warned_at: new Date(now).toISOString() });
        r.warned.push(entry(a));
        continue;
      }
      if (!res.perAddress) { // key, domain, quota or outage: not the user's fault; try again tomorrow
        r.errors.push(`sending stopped: ${res.reason}`);
        r.would_warn.push(...due.slice(due.indexOf(a)).map(entry));
        return;
      }
      const since = day(Date.parse(a.last_active));
      const days = [...new Set([...a.failed_days.filter((d) => d >= since), day(now)])].sort();
      const giveUp = days.length >= FAILED_DAYS; // undeliverable: count it as warned so it can't stay forever
      await deps.setAppMetadata(a.id, {
        warn_failed_days: days,
        ...(giveUp ? { warned_at: new Date(now).toISOString(), warn_undeliverable: true } : {}),
      });
      r.warn_failed.push({ ...entry(a), why: res.reason, failed_days: days.length, warned_anyway: giveUp });
    } catch (e) {
      r.errors.push(`warning ${a.id}: ${errText(e)}`);
    }
  }
}

async function cleanFiles(deps: CleanupDeps, r: Report, live: boolean): Promise<void> {
  const work = (await deps.rpc("cleanup_files")) as FileWork;
  r.files.stuck = work.stuck.map((s) => s.id);
  r.files.orphans = work.orphans.filter((p) => KB_PATH.test(p));
  r.files.unexpected = work.orphans.filter((p) => !KB_PATH.test(p)); // not our layout: reported, never removed
  if (!live) return;
  // Stuck uploads: their files first, then the rows (a retry after a failed removal finds them still pending).
  const failed: string[] = [];
  for (const s of work.stuck) {
    try {
      if (r.files.bucket) await removeUnder(deps, s.user_id, [`${s.user_id}/${s.id}.pdf`, `${s.user_id}/${s.id}.md`]);
      failed.push(s.id);
    } catch (e) {
      r.errors.push(`stuck source ${s.id}: ${errText(e)}`);
    }
  }
  if (failed.length) await deps.rpc("fail_stuck_sources", { ids: failed });
  if (!r.files.bucket) return;
  for (const path of r.files.orphans) {
    try {
      await removeUnder(deps, KB_PATH.exec(path)![1], [path]);
      r.files.removed++;
    } catch (e) {
      r.errors.push(`orphan ${path}: ${errText(e)}`);
    }
  }
}

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

/** Constant-time string comparison, so the secret can't be guessed byte by byte from timings. */
function same(a: string, b: string): boolean {
  let diff = a.length ^ b.length;
  for (let i = 0; i < Math.max(a.length, b.length); i++) diff |= (a.charCodeAt(i) || 0) ^ (b.charCodeAt(i) || 0);
  return diff === 0;
}

/** POST with header x-cleanup-secret = CLEANUP_SECRET; body {"mode": "dry_run" | "live", "approve_bulk": bool}. */
export async function handleCleanup(req: Request, deps: CleanupDeps): Promise<Response> {
  if (req.method !== "POST") return json(405, { error: "POST only" });
  const secret = deps.env.CLEANUP_SECRET;
  if (!secret) return json(500, { error: "server misconfigured: CLEANUP_SECRET missing" });
  if (!same(req.headers.get("x-cleanup-secret") ?? "", secret)) return json(401, { error: "unauthorized" });
  let body: Record<string, unknown> = {};
  try {
    const text = await req.text();
    if (text.trim()) body = JSON.parse(text);
  } catch {
    return json(400, { error: "body must be JSON" });
  }
  const mode = body.mode ?? "dry_run";
  if (mode !== "dry_run" && mode !== "live") return json(400, { error: "mode must be dry_run or live" });
  try {
    const report = await runCleanup(deps, { mode, approveBulk: body.approve_bulk === true });
    deps.log(`tutor-cleanup report ${JSON.stringify(report)}`);
    return json(200, report);
  } catch (e) {
    deps.log(`tutor-cleanup failed: ${errText(e)}`);
    return json(500, { error: errText(e) });
  }
}

/** Resend's HTTP API (https://resend.com/docs/api-reference/emails/send-email). A 400/422 validation_error naming
 * the `to` field is about this address; everything else (401 key, 403 domain or test-only sending, 429 quota, 5xx,
 * network) is ours or Resend's. A bounce after Resend accepted arrives later and isn't seen here. */
export async function resendSend(
  fetch: typeof globalThis.fetch,
  apiKey: string,
  from: string,
  mail: Mail,
): Promise<SendResult> {
  let res: Response;
  try {
    res = await fetch("https://api.resend.com/emails", {
      method: "POST",
      headers: {
        authorization: `Bearer ${apiKey}`,
        "content-type": "application/json",
        "idempotency-key": mail.idempotencyKey,
      },
      body: JSON.stringify({ from, to: [mail.to], subject: mail.subject, text: mail.text }),
    });
  } catch (e) {
    return { ok: false, perAddress: false, reason: `network: ${errText(e)}` };
  }
  if (res.ok) return { ok: true };
  const body = await res.json().catch(() => ({})) as { name?: string; message?: string };
  const message = String(body.message ?? "");
  const perAddress = (res.status === 400 || res.status === 422) && /[`'"]to[`'"]|\bto field\b/i.test(message);
  return { ok: false, perAddress, reason: `${res.status} ${body.name ?? ""}: ${message}`.trim() };
}
