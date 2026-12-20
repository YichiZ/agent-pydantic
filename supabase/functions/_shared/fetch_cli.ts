// The Edge Function's link fetch from the command line, for the link evals (agents/tutor/link_evals.py):
//   deno run --allow-net supabase/functions/_shared/fetch_cli.ts URL...
// One JSON line per URL: {"url", "page": {url, content_type, text}} or {"url", "error"}, plus "secs".
import { fetchPage, resolveDns } from "./fetch.ts";

for (const url of Deno.args) {
  const started = performance.now();
  const out = await fetchPage(url, { fetch: globalThis.fetch, resolve: resolveDns });
  console.log(JSON.stringify({ url, ...out, secs: Math.round(performance.now() - started) / 1000 }));
}
