// A user's link, fetched by the tutor-index Edge Function (design doc §5.3, §4.5.1). The Daytona sandbox never goes
// to the open web (its free tier reaches only a few hosts), so this is the one place a link's page is fetched; the
// sandbox gets the page's text and only extracts it.
//
// SSRF rules: https on port 443 only, no user:password; the host is resolved first (A and AAAA) and every address must
// be public, else nothing is sent; redirects are followed by hand, each hop checked the same way, at most 5. The body
// is read as a stream and refused past 5 MB (Accept-Encoding: identity, so a compressed page can't expand past it);
// 15 s for the whole fetch, DNS included.
//
// Residual risk (DNS rebinding): fetch() resolves the name again on its own, and Deno's fetch can't be pinned to the
// address checked here (Deno.createHttpClient is unstable and not in the Edge runtime). A name with a very short TTL
// could answer public to the check and private to the connection, a window of milliseconds. What it could reach is
// Supabase's Edge network, not the agent's sandbox or the database.

export const MAX_BYTES = 5 * 1024 * 1024;
export const TIMEOUT_MS = 15_000;
export const MAX_REDIRECTS = 5;
const TYPES = new Set(["text/html", "text/plain", "application/xhtml+xml"]);
const REDIRECTS = new Set([301, 302, 303, 307, 308]);
export const USER_AGENT =
  "TutorBot/1.0 (fetches a page a user added to their notes; +https://main.d1bdtuu1pmh5v9.amplifyapp.com)";

/** Every address a name resolves to ([] if none). */
export type Resolve = (host: string) => Promise<string[]>;
export interface FetchDeps {
  fetch: typeof globalThis.fetch;
  resolve: Resolve;
  timeoutMs?: number;
}
export interface Page {
  url: string; // after redirects
  content_type: string; // media type only, lower case
  text: string; // decoded with the declared charset, else UTF-8
}
/** A page, or the meta.error code the sandbox fails the source with (the Knowledge Base shows its message). */
export type Fetched = { page: Page } | { error: string };

class Refused extends Error {}

/** Deno's resolver: A and AAAA answers together. A lookup that fails counts as no answer. */
export const resolveDns: Resolve = async (host) => {
  const answers = await Promise.all(
    (["A", "AAAA"] as const).map((type) => Deno.resolveDns(host, type).catch(() => [] as string[])),
  );
  return answers.flat();
};

export async function fetchPage(url: string, deps: FetchDeps): Promise<Fetched> {
  const signal = AbortSignal.timeout(deps.timeoutMs ?? TIMEOUT_MS);
  try {
    return { page: await follow(url, deps, signal) };
  } catch (err) {
    if (err instanceof Refused) return { error: err.message };
    if (signal.aborted) return { error: "timeout" };
    return { error: "unreachable" };
  }
}

async function follow(raw: string, deps: FetchDeps, signal: AbortSignal): Promise<Page> {
  let url = parse(raw);
  for (let hop = 0; hop <= MAX_REDIRECTS; hop++) {
    await vet(url, deps.resolve, signal);
    const res = await deps.fetch(url, {
      redirect: "manual",
      signal,
      headers: { "user-agent": USER_AGENT, "accept-encoding": "identity", accept: "text/html,text/plain;q=0.9" },
    });
    if (REDIRECTS.has(res.status)) {
      await res.body?.cancel();
      const location = res.headers.get("location");
      if (!location) throw new Refused(`http_${res.status}`);
      url = parse(location, url);
      continue;
    }
    if (res.status < 200 || res.status > 299) {
      await res.body?.cancel();
      throw new Refused(`http_${res.status}`);
    }
    return await read(url, res);
  }
  throw new Refused("too_many_redirects");
}

function parse(raw: string, base?: URL): URL {
  try {
    return new URL(raw.trim(), base);
  } catch {
    throw new Refused("bad_url");
  }
}

/** The URL's own rules, then every address its host stands for. */
async function vet(url: URL, resolve: Resolve, signal: AbortSignal): Promise<void> {
  if (url.protocol !== "https:") throw new Refused("not_https");
  if (url.username || url.password) throw new Refused("userinfo");
  if (url.port !== "") throw new Refused("bad_port"); // the parser drops :443 itself
  const host = url.hostname.replace(/^\[|\]$/g, "");
  if (!host) throw new Refused("bad_url");
  // The URL parser already turned 0x7f.1, 2130706433 and 017700000001 into 127.0.0.1.
  const literal = parseV4(host) || parseV6(host);
  const aborted = new Promise<never>((_, reject) => signal.addEventListener("abort", () => reject(signal.reason)));
  aborted.catch(() => {}); // a timeout after the lookup must not be an unhandled rejection
  const ips = literal ? [host] : await Promise.race([resolve(host).catch(() => []), aborted]);
  if (!ips.length) throw new Refused("unresolvable");
  if (ips.some(blocked)) throw new Refused("blocked_address");
}

async function read(url: URL, res: Response): Promise<Page> {
  const [media, ...params] = (res.headers.get("content-type") ?? "").split(";");
  const type = media.trim().toLowerCase();
  if (!TYPES.has(type)) {
    await res.body?.cancel();
    throw new Refused("bad_type");
  }
  if (Number(res.headers.get("content-length") ?? 0) > MAX_BYTES) {
    await res.body?.cancel();
    throw new Refused("page_too_big");
  }
  const chunks: Uint8Array[] = [];
  let size = 0;
  for await (const chunk of res.body ?? new ReadableStream<Uint8Array>()) {
    size += chunk.length;
    if (size > MAX_BYTES) {
      await res.body?.cancel().catch(() => {});
      throw new Refused("page_too_big");
    }
    chunks.push(chunk);
  }
  const charset = params.map((p) => p.trim().match(/^charset="?([^"]+)"?$/i)?.[1]).find(Boolean);
  return { url: url.href, content_type: type, text: text(chunks, charset) };
}

function text(chunks: Uint8Array[], charset?: string): string {
  const bytes = new Uint8Array(chunks.reduce((n, c) => n + c.length, 0));
  chunks.reduce((at, c) => (bytes.set(c, at), at + c.length), 0);
  try {
    return new TextDecoder(charset ?? "utf-8").decode(bytes);
  } catch {
    return new TextDecoder().decode(bytes); // an unknown charset label
  }
}

// --- addresses ---

function parseV4(s: string): number[] | null {
  if (!/^\d{1,3}(\.\d{1,3}){3}$/.test(s)) return null;
  const parts = s.split(".").map(Number);
  return parts.every((p) => p <= 255) ? parts : null;
}

/** The 8 groups of an IPv6 address (with "::" and a dotted IPv4 tail), or null. */
function parseV6(s: string): number[] | null {
  if (!s.includes(":")) return null;
  if (s.includes(".")) {
    const i = s.lastIndexOf(":");
    const v4 = parseV4(s.slice(i + 1));
    if (!v4) return null;
    s = `${s.slice(0, i + 1)}${((v4[0] << 8) | v4[1]).toString(16)}:${((v4[2] << 8) | v4[3]).toString(16)}`;
  }
  const halves = s.split("::");
  if (halves.length > 2) return null;
  const groups = (x: string) => (x === "" ? [] : x.split(":"));
  const head = groups(halves[0]);
  const tail = halves.length === 2 ? groups(halves[1]) : [];
  const n = head.length + tail.length;
  if (halves.length === 1 ? n !== 8 : n > 7) return null;
  const all = [...head, ...Array(8 - n).fill("0"), ...tail];
  return all.every((g) => /^[0-9a-f]{1,4}$/i.test(g)) ? all.map((g) => parseInt(g, 16)) : null;
}

// IPv4 ranges that aren't the public internet (IANA special-purpose registry): this network, private, carrier-grade
// NAT, loopback, link-local (cloud metadata 169.254.169.254), protocol assignments, documentation, 6to4 relay,
// benchmarking, multicast, reserved and broadcast.
const V4_BLOCKED: [number, number, number, number, number][] = [
  [0, 0, 0, 0, 8],
  [10, 0, 0, 0, 8],
  [100, 64, 0, 0, 10],
  [127, 0, 0, 0, 8],
  [169, 254, 0, 0, 16],
  [172, 16, 0, 0, 12],
  [192, 0, 0, 0, 24],
  [192, 0, 2, 0, 24],
  [192, 88, 99, 0, 24],
  [192, 168, 0, 0, 16],
  [198, 18, 0, 0, 15],
  [198, 51, 100, 0, 24],
  [203, 0, 113, 0, 24],
  [224, 0, 0, 0, 3], // 224/4 multicast and 240/4 reserved, broadcast included
];
const v4int = (p: number[]) => ((p[0] << 24) | (p[1] << 16) | (p[2] << 8) | p[3]) >>> 0;

/** Whether an address (as DNS or a URL gives it) is anything but a public unicast address. Unparseable: blocked. */
export function blocked(ip: string): boolean {
  const v4 = parseV4(ip);
  if (v4) {
    return V4_BLOCKED.some(([a, b, c, d, bits]) => {
      const mask = bits === 0 ? 0 : (~0 << (32 - bits)) >>> 0;
      return ((v4int(v4) & mask) >>> 0) === ((v4int([a, b, c, d]) & mask) >>> 0);
    });
  }
  const g = parseV6(ip);
  if (!g) return true;
  // Only global unicast (2000::/3) is public. That alone refuses ::, ::1, IPv4-mapped and -compatible (::ffff:0:0/96,
  // ::/96), NAT64 (64:ff9b::/96, 64:ff9b:1::/48), discard (100::/64), unique local (fc00::/7, AWS metadata
  // fd00:ec2::254), link-local, site-local and multicast. Inside it: protocol assignments with Teredo (2001::/23),
  // documentation (2001:db8::/32, 3fff::/20) and 6to4 (2002::/16), which can wrap any IPv4 address.
  if ((g[0] & 0xe000) !== 0x2000) return true;
  if (g[0] === 0x2001 && (g[1] < 0x200 || g[1] === 0xdb8)) return true;
  return g[0] === 0x2002 || (g[0] === 0x3fff && g[1] < 0x1000);
}
