// otel-relay: a generic OTLP/HTTP relay to Logfire. A Daytona sandbox on the free tier can't reach Logfire, so its
// OpenTelemetry exporter posts here and this function forwards to Logfire. Nothing here is tied to one sandbox or one
// Logfire project: the caller sends its own Logfire write token, which picks the project (and, by its prefix, the
// region). The relay holds no token, only a list of SHA-256 hashes of the tokens it will forward
// (OTEL_RELAY_ALLOWED_SHA256), so it isn't an open proxy; allowing another project is adding its hash.
//
//   POST /otel-relay/v1/{traces,logs,metrics}  Authorization: <token> or Bearer <token>
//     → POST {region}/v1/{same}, body, Content-Type and Content-Encoding as sent; the upstream status and body back.
//
// The token is never logged or echoed.

export const MAX_BYTES = 5 * 1024 * 1024;
const SIGNALS = new Set(["traces", "logs", "metrics"]);
const PATH = /\/otel-relay\/v1\/([a-z]+)\/?$/;
const TOKEN = /^pylf_v\d+_(us|eu)_/;

export type Env = Readonly<Record<string, string | undefined>>;
export interface RelayDeps {
  env: Env;
  fetch: typeof globalThis.fetch;
}

const text = (status: number, body: string): Response =>
  new Response(body, { status, headers: { "content-type": "text/plain" } });

async function sha256Hex(s: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

function allowedHashes(env: Env): Set<string> {
  return new Set(
    (env.OTEL_RELAY_ALLOWED_SHA256 ?? "").split(",").map((h) => h.trim().toLowerCase()).filter(Boolean),
  );
}

/** The body, or null once it passes MAX_BYTES (read as a stream, so a missing Content-Length can't get past it). */
async function readCapped(req: Request): Promise<Uint8Array<ArrayBuffer> | null> {
  if (Number(req.headers.get("content-length") ?? 0) > MAX_BYTES) return null;
  if (!req.body) return new Uint8Array();
  const chunks: Uint8Array[] = [];
  let size = 0;
  for await (const chunk of req.body) {
    size += chunk.byteLength;
    if (size > MAX_BYTES) return null;
    chunks.push(chunk);
  }
  const out = new Uint8Array(size);
  chunks.reduce((at, c) => (out.set(c, at), at + c.byteLength), 0);
  return out;
}

export async function handleOtelRelay(req: Request, deps: RelayDeps): Promise<Response> {
  const signal = new URL(req.url).pathname.match(PATH)?.[1];
  if (!signal || !SIGNALS.has(signal)) return text(404, "not found");
  if (req.method !== "POST") return text(405, "method not allowed");

  const token = (req.headers.get("authorization") ?? "").replace(/^Bearer\s+/i, "").trim();
  if (!token || !allowedHashes(deps.env).has(await sha256Hex(token))) return text(401, "token not allowed");

  const region = token.match(TOKEN)?.[1];
  if (!region) return text(400, "unrecognized Logfire token format");
  const base = (deps.env.OTEL_RELAY_BASE_URL || `https://logfire-${region}.pydantic.dev`).replace(/\/+$/, "");

  const body = await readCapped(req);
  if (body === null) return text(413, `body over ${MAX_BYTES} bytes`);

  const headers: Record<string, string> = { authorization: token };
  for (const name of ["content-type", "content-encoding"]) {
    const value = req.headers.get(name);
    if (value) headers[name] = value;
  }
  try {
    const res = await deps.fetch(`${base}/v1/${signal}`, { method: "POST", headers, body });
    return new Response(res.body, {
      status: res.status,
      headers: { "content-type": res.headers.get("content-type") ?? "application/octet-stream" },
    });
  } catch (err) {
    console.error(`otel-relay: upstream ${base} unreachable: ${err instanceof Error ? err.name : "error"}`);
    return text(502, "upstream unreachable");
  }
}
