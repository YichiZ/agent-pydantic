import { createClient } from "npm:@supabase/supabase-js@2.119.2";
import type { Deps } from "./agent.ts";
import { resolveDns } from "./fetch.ts";

/** Real dependencies for the deployed functions. SUPABASE_URL and SUPABASE_ANON_KEY come from the Edge runtime. */
export function realDeps(): Deps {
  const env = Deno.env.toObject();
  const supabase = createClient(env.SUPABASE_URL ?? "", env.SUPABASE_ANON_KEY ?? "");
  return {
    env,
    fetch: globalThis.fetch,
    resolve: resolveDns,
    sleep: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
    now: Date.now,
    getUser: async (token) => (await supabase.auth.getUser(token)).data.user?.id ?? null,
  };
}
