// tutor-index (design doc §4.4, §5.1, L12): the browser sends the ids of its sources to index; this function checks
// they are the caller's, builds each file's path from the caller's id (never from the request or the row), and with
// the service key mints a 1-hour signed download URL for a PDF (after reading its real size) or, for a link (step 6),
// a signed upload URL with upsert for its snapshot {uid}/{id}.md. It wakes Daytona and hands the agent only those
// URLs and the link's own URL. Daytona never holds a Storage key. A ready link may be indexed again (Refresh).
//
// Supabase APIs used (the function's own project: SUPABASE_URL, SUPABASE_ANON_KEY, SUPABASE_SERVICE_ROLE_KEY are set
// by the Edge runtime):
//   GET  /rest/v1/sources?select=…&id=in.(…)   as the caller (their JWT), so RLS returns only their own rows
//   POST /storage/v1/object/list/kb-files       {prefix, search, limit} → [{name, metadata: {size}}]
//   POST /storage/v1/object/sign/kb-files/{path} {expiresIn} → {signedURL: "/object/sign/…?token=…"}
//   POST /storage/v1/object/upload/sign/kb-files/{path} (x-upsert: true) → {url: "/object/upload/sign/…?token=…"},
//        good for 2 hours; the agent PUTs the snapshot to it

import { agentBase, type Deps, type Env, type Fetch, handler, HttpError, jsonResponse, wake } from "./agent.ts";

const BUCKET = "kb-files";
const SIGNED_URL_S = 3600;
const MAX_SOURCES = 20;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
// Shown as is next to the file in the Add Sources dialog.
export const REASONS = {
  missing: "We couldn't find this source. Reload the page.",
  busy: "It's already indexing or indexed.",
  noFile: "The uploaded file is missing. Delete this source and add the PDF again.",
  notSupported: "This kind of source can't be indexed.",
};
const NOT_ACCEPTED = "the indexer didn't take the files; use Retry in a moment";

type Row = { id: string; kind: string; status: string; origin: string | null };
export type Skipped = { id: string; reason: string };
type Job =
  | { id: string; kind: "pdf"; get_url: string; byte_size: number }
  | { id: string; kind: "web"; origin: string; put_url: string };

/** The request's source ids: 1–20 distinct UUIDs, else 400. */
export function sourceIds(body: unknown): string[] {
  const ids = (body as { source_ids?: unknown } | null)?.source_ids;
  if (
    !Array.isArray(ids) || ids.length === 0 || ids.length > MAX_SOURCES ||
    !ids.every((i) => typeof i === "string" && UUID.test(i))
  ) {
    throw new HttpError(400, `send source_ids: 1 to ${MAX_SOURCES} source ids`);
  }
  return [...new Set(ids.map((i: string) => i.toLowerCase()))];
}

function need(env: Env, name: string): string {
  const v = env[name];
  if (!v) throw new HttpError(500, `server misconfigured: ${name} missing`);
  return v;
}

async function ok(res: Response, what: string): Promise<unknown> {
  if (!res.ok) {
    await res.body?.cancel();
    throw new HttpError(502, `${what} answered ${res.status}`);
  }
  return await res.json();
}

/** The caller's own rows among these ids (RLS does the ownership check). */
async function ownRows(env: Env, fetch: Fetch, token: string, ids: string[]): Promise<Row[]> {
  const url = `${need(env, "SUPABASE_URL")}/rest/v1/sources?select=id,kind,status,origin&id=in.(${ids.join(",")})`;
  const res = await fetch(url, {
    headers: { apikey: need(env, "SUPABASE_ANON_KEY"), authorization: `Bearer ${token}`, "accept-profile": "tutor" },
  });
  return await ok(res, "the database") as Row[];
}

function storage(env: Env, fetch: Fetch, path: string, body: unknown, extra = {}): Promise<Response> {
  const key = need(env, "SUPABASE_SERVICE_ROLE_KEY");
  return fetch(`${need(env, "SUPABASE_URL")}/storage/v1/object/${path}`, {
    method: "POST",
    headers: { apikey: key, authorization: `Bearer ${key}`, "content-type": "application/json", ...extra },
    body: JSON.stringify(body),
  });
}

/** The object's real size, or null if there is no such file. */
async function objectSize(env: Env, fetch: Fetch, uid: string, file: string): Promise<number | null> {
  const list = await ok(
    await storage(env, fetch, `list/${BUCKET}`, { prefix: uid, search: file, limit: 10 }),
    "Storage",
  );
  const hit = (list as { name: string; metadata?: { size?: unknown } }[]).find((o) => o.name === file);
  const size = hit?.metadata?.size;
  return typeof size === "number" ? size : null;
}

async function signedUrl(env: Env, fetch: Fetch, path: string): Promise<string> {
  const out = await ok(await storage(env, fetch, `sign/${BUCKET}/${path}`, { expiresIn: SIGNED_URL_S }), "Storage");
  const signed = (out as { signedURL?: unknown }).signedURL;
  if (typeof signed !== "string") throw new HttpError(502, "Storage gave no signed URL");
  return `${need(env, "SUPABASE_URL")}/storage/v1${signed.startsWith("/") ? "" : "/"}${signed}`;
}

/** A signed upload URL for the link snapshot at `path`, replacing the old one on Refresh. */
async function uploadUrl(env: Env, fetch: Fetch, path: string): Promise<string> {
  const out = await ok(
    await storage(env, fetch, `upload/sign/${BUCKET}/${path}`, {}, { "x-upsert": "true" }),
    "Storage",
  );
  const signed = (out as { url?: unknown }).url;
  if (typeof signed !== "string") throw new HttpError(502, "Storage gave no signed upload URL");
  return `${need(env, "SUPABASE_URL")}/storage/v1${signed.startsWith("/") ? "" : "/"}${signed}`;
}

/** The job for one of the caller's rows, or why it's skipped. Paths come from the caller's id and the row's id. */
async function job(env: Env, fetch: Fetch, uid: string, row: Row): Promise<Job | string> {
  if (row.kind === "web" && row.origin) {
    if (!["pending", "failed", "ready"].includes(row.status)) return REASONS.busy;
    return { id: row.id, kind: "web", origin: row.origin, put_url: await uploadUrl(env, fetch, `${uid}/${row.id}.md`) };
  }
  if (row.kind !== "pdf") return REASONS.notSupported;
  if (row.status !== "pending" && row.status !== "failed") return REASONS.busy;
  const file = `${row.id}.pdf`;
  const size = await objectSize(env, fetch, uid, file);
  if (size === null) return REASONS.noFile;
  return { id: row.id, kind: "pdf", get_url: await signedUrl(env, fetch, `${uid}/${file}`), byte_size: size };
}

/** {queued, skipped}: what was handed to the agent's /index, and why the rest wasn't. */
export async function index(deps: Deps, uid: string, token: string, body: unknown): Promise<Response> {
  const { env, fetch } = deps;
  const ids = sourceIds(body);
  const rows = new Map((await ownRows(env, fetch, token, ids)).map((r) => [r.id, r]));
  const jobs: Job[] = [];
  const skipped: Skipped[] = [];
  for (const id of ids) {
    const row = rows.get(id);
    const out = row ? await job(env, fetch, uid, row) : REASONS.missing;
    if (typeof out === "string") skipped.push({ id, reason: out });
    else jobs.push(out);
  }
  if (jobs.length) {
    await wake(env, fetch, deps.sleep, deps.now);
    const base = await agentBase(env, fetch);
    const res = await fetch(`${base.url}/index`, {
      method: "POST",
      headers: { ...base.headers, "content-type": "application/json", "x-tutor-secret": need(env, "TUTOR_SECRET") },
      body: JSON.stringify({ user_id: uid, sources: jobs }),
    });
    await res.body?.cancel();
    if (res.status !== 202) throw new HttpError(502, NOT_ACCEPTED);
  }
  return jsonResponse(200, { queued: jobs.map((j) => j.id), skipped });
}

export const handleIndex = handler(async (req, deps, userId) => {
  const body: unknown = await req.json().catch(() => {
    throw new HttpError(400, "body must be JSON");
  });
  const token = req.headers.get("authorization")!.replace(/^Bearer /i, "");
  return await index(deps, userId, token, body);
});
