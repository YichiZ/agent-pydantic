// Logic shared by the tutor-turn and tutor-wake Edge Functions. Network, sleep, env and auth are injected so the
// tests run offline.
//
// Daytona v2 REST API (checked 2026-12-31 against the OpenAPI contract
// https://github.com/daytona/clients/blob/HEAD/contract/api-openapi.json, https://www.daytona.com/docs/lifecycle.md and
// https://www.daytona.com/docs/preview.md):
//   GET  /sandboxes/{id}                         → Sandbox {status: "running" | "stopped" | "paused" | ...}
//   POST /sandboxes/{id}/start                   → 202; cold-boots a stopped or paused sandbox; 409 if it can't start now
//   POST /sandboxes/{id}/ports/{port}/preview-url → 201 {url, token}; send token as x-daytona-preview-token
// Auth: Authorization: Bearer <DAYTONA_API_KEY>. A preview token expires after 1 hour, so fetch it per call.

export type Env = Readonly<Record<string, string | undefined>>;
export type Fetch = typeof globalThis.fetch;
export type Sleep = (ms: number) => Promise<void>;
export type Now = () => number;
/** Returns the user id for a valid access token, else null. */
export type GetUser = (token: string) => Promise<string | null>;
export interface Deps {
  env: Env;
  fetch: Fetch;
  /** DNS for the link fetch (fetch.ts): every address a name resolves to. */
  resolve: (host: string) => Promise<string[]>;
  sleep: Sleep;
  now: Now;
  getUser: GetUser;
}
export interface AgentBase {
  url: string;
  headers: Record<string, string>;
}

const DAYTONA_API = "https://api.daytona.com";
const AGENT_PORT = 8000;
const POLL_MS = 2000;
const WAKE_TIMEOUT_MS = 120_000;
const HEALTH_TIMEOUT_MS = 5000;
const START_STATES = new Set(["stopped", "paused"]);
const ASLEEP = "asleep";
const NOT_AWAKE = "the tutor didn't wake up";
// After the request reached the agent it may still be running the turn, so the browser must not resend it blindly.
const NO_ANSWER = "the tutor didn't answer in time; check the chat before resending";
// Deno's fetch errors for a connection that never opened (refused, DNS, connect timeout); "connection reset" doesn't match.
const NOT_CONNECTED = /\bconnect\b|refused|dns|lookup/i;

export class HttpError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
  }
}

export const jsonResponse = (status: number, body: unknown, headers: Record<string, string> = {}): Response =>
  new Response(JSON.stringify(body), { status, headers: { ...headers, "content-type": "application/json" } });

function required(env: Env, name: string): string {
  const value = env[name];
  if (!value) throw new HttpError(500, `server misconfigured: ${name} missing`);
  return value;
}

/** One Daytona API call. An error status throws, except `allowed`. */
async function daytona(
  env: Env,
  fetch: Fetch,
  method: string,
  path: string,
  allowed?: number,
): Promise<Record<string, unknown>> {
  const id = encodeURIComponent(required(env, "DAYTONA_SANDBOX_ID"));
  const res = await fetch(`${DAYTONA_API}/sandboxes/${id}${path}`, {
    method,
    headers: { authorization: `Bearer ${required(env, "DAYTONA_API_KEY")}` },
  });
  if (!res.ok && res.status !== allowed) throw new HttpError(502, `Daytona said ${res.status}`);
  return await res.json();
}

/** Where the agent listens: AGENT_URL locally, else the sandbox's preview URL plus its token. */
export async function agentBase(env: Env, fetch: Fetch): Promise<AgentBase> {
  if (env.AGENT_URL) return { url: env.AGENT_URL.replace(/\/+$/, ""), headers: {} };
  const preview = await daytona(env, fetch, "POST", `/ports/${AGENT_PORT}/preview-url`);
  return {
    url: String(preview.url).replace(/\/+$/, ""),
    headers: { "x-daytona-preview-token": String(preview.token), "x-daytona-skip-preview-warning": "true" },
  };
}

async function healthy(base: AgentBase, fetch: Fetch, timeoutMs: number): Promise<boolean> {
  try {
    const res = await fetch(`${base.url}/health`, {
      headers: base.headers,
      signal: AbortSignal.timeout(timeoutMs),
    });
    await res.body?.cancel();
    return res.status === 200;
  } catch {
    return false;
  }
}

/** Starts the sandbox if it sleeps, then waits until /health answers 200. woke = we had to start it. */
export async function wake(env: Env, fetch: Fetch, sleep: Sleep, now: Now): Promise<{ woke: boolean }> {
  const deadline = now() + WAKE_TIMEOUT_MS; // wall clock, so the Daytona calls count too (Edge limit ~150 s)
  let woke = false;
  if (!env.AGENT_URL) {
    const { status } = await daytona(env, fetch, "GET", "");
    // ponytail: other transitional states (booting, stopping, ...) just wait out the poll; a sandbox caught
    // mid-stop times out and the browser's next wake starts it.
    if (START_STATES.has(String(status))) {
      await daytona(env, fetch, "POST", "/start", 409); // 409: e.g. another request is already starting it
      woke = true;
    }
  }
  const base = await agentBase(env, fetch);
  while (now() < deadline) {
    if (await healthy(base, fetch, Math.min(HEALTH_TIMEOUT_MS, deadline - now()))) return { woke };
    if (now() + POLL_MS >= deadline) break;
    await sleep(POLL_MS);
  }
  throw new HttpError(504, NOT_AWAKE);
}

/** Forwards the browser's JSON body to the agent, which validates it, with user_id from the JWT (overwriting any the
 * browser sent). Sends the shared secret, never the browser's JWT. */
export async function turn(env: Env, fetch: Fetch, userId: string, body: unknown): Promise<Response> {
  const secret = required(env, "TUTOR_SECRET");
  let base: AgentBase;
  try {
    base = await agentBase(env, fetch);
  } catch (err) {
    if (err instanceof HttpError && err.status === 500) throw err;
    return jsonResponse(503, { error: ASLEEP }); // Daytona can't give a preview URL
  }
  let res: Response;
  try {
    res = await fetch(`${base.url}/turn`, {
      method: "POST",
      headers: { ...base.headers, "content-type": "application/json", "x-tutor-secret": secret },
      body: JSON.stringify({ ...(body as object), user_id: userId }),
    });
  } catch (err) {
    const message = `${err instanceof Error ? err.message : err} ${(err as { cause?: unknown })?.cause ?? ""}`;
    if (NOT_CONNECTED.test(message)) return jsonResponse(503, { error: ASLEEP });
    return jsonResponse(502, { error: NO_ANSWER }); // sent, then the connection dropped mid-turn
  }
  return relay(res.status, await res.json().catch(() => undefined));
}

// What the browser gets for the agent's reply. The agent's replies are JSON and its errors carry a string `error`;
// anything else came from the Daytona proxy (whose own errors, JSON or not, have no string `error`).
//   string `error`, 401          → 500 misconfigured (our TUTOR_SECRET is wrong; "sign in again" can't fix it)
//   string `error`, any status   → as is (the agent's errors, 400 bad body included)
//   2xx with a JSON body         → as is (the reply)
//   500 / 502 / 504, no `error`  → as is, NO_ANSWER (a crash or gateway timeout: the turn may still save)
//   anything else                → 503 asleep (e.g. Daytona's JSON 409 SANDBOX_NOT_RUNNING or 503
//                                  SANDBOX_WAKING); the browser wakes it, and resends only if it really was asleep
function relay(status: number, data: unknown): Response {
  const error = (data as { error?: unknown } | undefined)?.error;
  if (status === 401 && typeof error === "string") return jsonResponse(500, { error: "the tutor is misconfigured" });
  if (typeof error === "string" || (status < 300 && data !== undefined)) return jsonResponse(status, data);
  if (status === 500 || status === 502 || status === 504) return jsonResponse(status, { error: NO_ANSWER });
  return jsonResponse(503, { error: ASLEEP });
}

function cors(env: Env): Record<string, string> {
  return {
    "access-control-allow-origin": env.ALLOWED_ORIGIN || "*",
    "access-control-allow-headers": "authorization, content-type, apikey, x-client-info",
    "access-control-allow-methods": "POST, OPTIONS",
  };
}

type Action = (req: Request, deps: Deps, userId: string) => Promise<Response>;

/** CORS, method check, auth and error mapping around one action. */
export function handler(action: Action): (req: Request, deps: Deps) => Promise<Response> {
  return async (req, deps) => {
    const headers = cors(deps.env);
    if (req.method === "OPTIONS") return new Response("ok", { headers });
    try {
      if (req.method !== "POST") throw new HttpError(405, "use POST");
      const token = req.headers.get("authorization")?.match(/^Bearer (.+)$/i)?.[1];
      const userId = token ? await deps.getUser(token) : null;
      if (!userId) throw new HttpError(401, "sign in again");
      const res = await action(req, deps, userId);
      return new Response(res.body, {
        status: res.status,
        headers: { ...headers, ...Object.fromEntries(res.headers) },
      });
    } catch (err) {
      if (err instanceof HttpError) return jsonResponse(err.status, { error: err.message }, headers);
      console.error("tutor function failed:", err instanceof Error ? err.message : "unknown error");
      return jsonResponse(500, { error: "something went wrong" }, headers);
    }
  };
}

export const handleTurn = handler(async (req, deps, userId) => {
  const body: unknown = await req.json().catch(() => {
    throw new HttpError(400, "body must be JSON");
  });
  return turn(deps.env, deps.fetch, userId, body);
});

export const handleWake = handler(async (_req, deps) =>
  jsonResponse(200, await wake(deps.env, deps.fetch, deps.sleep, deps.now))
);
