import { assert, assertEquals } from "jsr:@std/assert@1.0.13";
import { blocked, type FetchDeps, fetchPage, MAX_BYTES, USER_AGENT } from "./fetch.ts";

const PUBLIC = "93.184.216.34";
const PUBLIC6 = "2606:2800:220:1:248:1893:25c8:1946";

type Site = (url: string, init: RequestInit) => Response | Promise<Response>;
const html = (body = "<p>hi</p>", status = 200, headers: Record<string, string> = {}) =>
  new Response(body, { status, headers: { "content-type": "text/html; charset=utf-8", ...headers } });
const redirect = (location: string) => new Response(null, { status: 302, headers: { location } });

/** A fake DNS (name → answers, or a list of answers per call) and a fake web; `calls`/`lookups` record use. */
function web(site: Site = () => html(), dns: Record<string, string[] | string[][]> = { "example.com": [PUBLIC] }) {
  const calls: { url: string; init: RequestInit }[] = [];
  const lookups: string[] = [];
  const deps: FetchDeps = {
    resolve: (host) => {
      lookups.push(host);
      const a = dns[host] ?? [];
      const n = lookups.filter((h) => h === host).length;
      return Promise.resolve(Array.isArray(a[0]) ? (a as string[][])[Math.min(n, a.length) - 1] : a as string[]);
    },
    fetch: ((input: string | URL, init?: RequestInit) => {
      calls.push({ url: String(input), init: init ?? {} });
      return Promise.resolve(site(String(input), init ?? {}));
    }) as typeof fetch,
  };
  return { deps, calls, lookups };
}

async function error(url: string, w = web()): Promise<string> {
  const out = await fetchPage(url, w.deps);
  assert("error" in out, `fetched ${url}`);
  return out.error;
}

Deno.test("fetchPage: a page comes back as text with its final URL and media type", async () => {
  const w = web(() => html("<p>café</p>"));
  const out = await fetchPage("https://Example.com/a?b=1", w.deps);
  assertEquals(out, { page: { url: "https://example.com/a?b=1", content_type: "text/html", text: "<p>café</p>" } });
  const sent = new Headers(w.calls[0].init.headers);
  assertEquals([sent.get("user-agent"), sent.get("accept-encoding")], [USER_AGENT, "identity"]);
  assertEquals(w.calls[0].init.redirect, "manual");
  assertEquals(w.lookups, ["example.com"]);
});

Deno.test("fetchPage: the declared charset decodes the page; an unknown one falls back to UTF-8", async () => {
  const latin1 = new Uint8Array([0x63, 0x61, 0x66, 0xe9]); // "café" in ISO-8859-1
  const w = web(() => new Response(latin1, { headers: { "content-type": "text/plain; charset=ISO-8859-1" } }));
  assertEquals(await fetchPage("https://example.com/", w.deps), {
    page: { url: "https://example.com/", content_type: "text/plain", text: "café" },
  });
  const odd = web(() => new Response("ok", { headers: { "content-type": "text/html; charset=nonsense" } }));
  assertEquals("page" in (await fetchPage("https://example.com/", odd.deps)), true);
});

for (const type of ["text/plain", "application/xhtml+xml; charset=utf-8", "TEXT/HTML"]) {
  Deno.test(`fetchPage: accepts ${type}`, async () => {
    const w = web(() => new Response("x", { headers: { "content-type": type } }));
    assert("page" in await fetchPage("https://example.com/", w.deps));
  });
}

for (const type of ["application/pdf", "image/png", "application/json", "text/htmlx", ""]) {
  Deno.test(`fetchPage: refuses content type "${type}"`, async () => {
    const w = web(() => new Response("x", { headers: type ? { "content-type": type } : {} }));
    if (!type) w.deps.fetch = (() => Promise.resolve(new Response(new Blob(["x"])))) as unknown as typeof fetch;
    assertEquals(await error("https://example.com/", w), "bad_type");
  });
}

for (
  const [url, code] of [
    ["http://example.com/", "not_https"],
    ["ftp://example.com/", "not_https"],
    ["example.com", "bad_url"],
    ["https://example.com:8443/", "bad_port"],
    ["https://example.com:80/", "bad_port"],
    ["https://user:pw@example.com/", "userinfo"],
    ["https://user@example.com/", "userinfo"],
    ["not a url at all", "bad_url"],
    ["https://127.0.0.1/", "blocked_address"],
    ["https://127.8.9.10/", "blocked_address"],
    ["https://0x7f.1/", "blocked_address"], // the URL parser turns odd notations into 127.0.0.1
    ["https://2130706433/", "blocked_address"],
    ["https://017700000001/", "blocked_address"],
    ["https://127.1/", "blocked_address"],
    ["https://0/", "blocked_address"],
    ["https://[::1]/", "blocked_address"],
    ["https://[::ffff:7f00:1]/", "blocked_address"],
    ["https://[::ffff:127.0.0.1]/", "blocked_address"],
    ["https://169.254.169.254/latest/meta-data/", "blocked_address"],
    ["https://[fd00:ec2::254]/", "blocked_address"],
    ["https://[fd00::1]/", "blocked_address"],
    ["https://[64:ff9b::a9fe:a9fe]/", "blocked_address"],
    ["https://[2002:a9fe:a9fe::]/", "blocked_address"],
    ["https://nope.invalid/", "unresolvable"],
  ]
) {
  Deno.test(`fetchPage: refuses ${url} (${code}) and sends nothing`, async () => {
    const w = web();
    assertEquals(await error(url, w), code);
    assertEquals(w.calls.length, 0);
  });
}

Deno.test("fetchPage: port 443 written out is fine", async () => {
  assert("page" in await fetchPage("https://example.com:443/", web().deps));
});

Deno.test("fetchPage: a name with any internal answer is refused", async () => {
  const w = web(undefined, { "example.com": [PUBLIC, "10.0.0.1"] });
  assertEquals(await error("https://example.com/", w), "blocked_address");
  assertEquals(w.calls.length, 0);
});

Deno.test("fetchPage: IP literals are checked without DNS; public ones are fetched", async () => {
  const w = web();
  assert("page" in await fetchPage(`https://${PUBLIC}/`, w.deps));
  assert("page" in await fetchPage(`https://[${PUBLIC6}]/`, w.deps));
  assertEquals([w.calls.length, w.lookups.length], [2, 0]);
});

Deno.test("fetchPage: DNS that throws counts as unresolvable", async () => {
  const w = web();
  w.deps.resolve = () => Promise.reject(new Error("dns down"));
  assertEquals(await error("https://example.com/", w), "unresolvable");
});

Deno.test("fetchPage: follows redirects and reports the final URL, checking every hop", async () => {
  const hops = ["/b", "https://other.example/c"];
  const w = web(() => hops.length ? redirect(hops.shift()!) : html(), {
    "example.com": [PUBLIC],
    "other.example": [PUBLIC6],
  });
  const out = await fetchPage("https://example.com/a", w.deps);
  assertEquals("page" in out && out.page.url, "https://other.example/c");
  assertEquals(w.calls.map((c) => c.url), [
    "https://example.com/a",
    "https://example.com/b",
    "https://other.example/c",
  ]);
  assertEquals(w.lookups, ["example.com", "example.com", "other.example"]);
});

for (
  const [location, code] of [
    ["https://169.254.169.254/latest/meta-data/", "blocked_address"],
    ["https://[::ffff:a9fe:a9fe]/", "blocked_address"],
    ["https://2130706433/", "blocked_address"],
    ["http://example.com/", "not_https"],
    ["https://example.com:8080/", "bad_port"],
    ["https://u:p@example.com/", "userinfo"],
  ]
) {
  Deno.test(`fetchPage: a redirect to ${location} is refused (${code})`, async () => {
    const w = web(() => redirect(location));
    assertEquals(await error("https://example.com/", w), code);
    assertEquals(w.calls.length, 1);
  });
}

Deno.test("fetchPage: a redirect to a name that now resolves internal is refused (re-resolved per hop)", async () => {
  const w = web(() => redirect("/next"), { "example.com": [[PUBLIC], ["10.1.2.3"]] });
  assertEquals(await error("https://example.com/", w), "blocked_address");
  assertEquals(w.calls.length, 1);
});

Deno.test("fetchPage: at most 5 redirects", async () => {
  const five = Array(5).fill("/r");
  const ok = web(() => five.length ? redirect(five.shift()!) : html());
  assert("page" in await fetchPage("https://example.com/", ok.deps));
  assertEquals(await error("https://example.com/", web(() => redirect("/r"))), "too_many_redirects");
});

Deno.test("fetchPage: HTTP errors and a redirect without Location carry the status", async () => {
  assertEquals(await error("https://example.com/", web(() => html("no", 404))), "http_404");
  assertEquals(await error("https://example.com/", web(() => html("no", 500))), "http_500");
  assertEquals(await error("https://example.com/", web(() => new Response(null, { status: 302 }))), "http_302");
});

Deno.test("fetchPage: over 5 MB is refused while streaming, or by Content-Length before reading", async () => {
  let pulled = 0;
  const endless = () =>
    new Response(
      new ReadableStream({
        pull(c) {
          pulled++;
          c.enqueue(new Uint8Array(65536));
        },
      }),
      { headers: { "content-type": "text/html" } },
    );
  assertEquals(await error("https://example.com/", web(endless)), "page_too_big");
  assert(pulled * 65536 <= MAX_BYTES + 2 * 65536);
  const declared = web(() => html("x", 200, { "content-length": String(MAX_BYTES + 1) }));
  assertEquals(await error("https://example.com/", declared), "page_too_big");
  const exact = await fetchPage("https://example.com/", web(() => html("x".repeat(MAX_BYTES))).deps);
  assertEquals("page" in exact && exact.page.text.length, MAX_BYTES);
});

Deno.test("fetchPage: a site that can't be reached, or is too slow (DNS included)", async () => {
  const down = web(() => {
    throw new TypeError("connection reset");
  });
  assertEquals(await error("https://example.com/", down), "unreachable");
  const hang = (_: unknown, init: RequestInit) =>
    new Promise<Response>((_, reject) => init.signal!.addEventListener("abort", () => reject(init.signal!.reason)));
  const slow = web();
  slow.deps.timeoutMs = 20;
  slow.deps.fetch = hang as unknown as typeof fetch;
  assertEquals(await error("https://example.com/", slow), "timeout");
  const slowDns = web();
  slowDns.deps.timeoutMs = 20;
  slowDns.deps.resolve = () => new Promise(() => {});
  assertEquals(await error("https://example.com/", slowDns), "timeout");
});

for (
  const ip of [
    "10.0.0.1",
    "172.16.0.1",
    "192.168.1.1",
    "127.0.0.1",
    "127.8.9.10",
    "::1",
    "169.254.169.254",
    "169.254.1.1",
    "fe80::1",
    "224.0.0.1",
    "ff02::1",
    "240.0.0.1",
    "255.255.255.255",
    "0.0.0.0",
    "::",
    "100.64.0.1",
    "100.127.255.254",
    "198.18.0.1",
    "192.0.2.1",
    "192.0.0.1",
    "2001:db8::1",
    "fc00::1",
    "fd12:3456::1",
    "fd00:ec2::254",
    "::ffff:127.0.0.1",
    "::ffff:10.0.0.1",
    "::ffff:169.254.169.254",
    "::ffff:8.8.8.8", // IPv4-mapped is never a real AAAA answer: refused whatever it wraps
    "::127.0.0.1",
    "::a9fe:a9fe",
    "2002:7f00:1::1",
    "2002:a9fe:a9fe::",
    "2001:0:4136:e378:8000:63bf:80ff:fffe",
    "64:ff9b::a9fe:a9fe",
    "64:ff9b::7f00:1",
    "64:ff9b:1::1",
    "100::1",
    "fec0::1",
    "fe80::1%eth0",
    "not an ip",
  ]
) {
  Deno.test(`blocked: ${ip}`, () => assert(blocked(ip)));
}

for (const ip of [PUBLIC, "8.8.8.8", "1.1.1.1", "172.32.0.1", PUBLIC6, "2001:4860:4860::8888", "2a00:1450:4001::1"]) {
  Deno.test(`not blocked: ${ip}`, () => assert(!blocked(ip)));
}
