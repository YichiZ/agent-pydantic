import { createClient } from "npm:@supabase/supabase-js@2.119.2";
import { type CleanupDeps, resendSend } from "./cleanup.ts";

const BUCKET = "kb-files";
const PAGE = 100;

/** Real dependencies for tutor-cleanup: service_role (SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY come from the Edge
 * runtime) for the tutor functions, Auth admin and Storage; Resend for email. */
export function realCleanupDeps(): CleanupDeps {
  const env = Deno.env.toObject();
  const sb = createClient(env.SUPABASE_URL ?? "", env.SUPABASE_SERVICE_ROLE_KEY ?? "", {
    auth: { persistSession: false, autoRefreshToken: false },
  });
  const ok = <T>(
    what: string,
    out: { data: T; error: { message: string } | null } | { data: unknown; error: { message: string } },
  ): T => {
    if (out.error) throw new Error(`${what}: ${out.error.message}`);
    return out.data as T;
  };
  return {
    env,
    now: Date.now,
    log: (line) => console.log(line),
    rpc: async (fn, args = {}) => ok(`rpc ${fn}`, await sb.schema("tutor").rpc(fn, args)),
    deleteUser: async (id) => void ok("delete user", await sb.auth.admin.deleteUser(id)),
    setAppMetadata: async (id, meta) =>
      void ok("update user", await sb.auth.admin.updateUserById(id, { app_metadata: meta })),
    bucketExists: async () => {
      const { error } = await sb.storage.getBucket(BUCKET);
      if (!error) return true;
      if (/not found/i.test(error.message)) return false;
      throw new Error(`get bucket: ${error.message}`);
    },
    listFiles: async (folder) => {
      const dir = folder.replace(/\/+$/, "");
      const paths: string[] = [];
      for (let offset = 0;; offset += PAGE) {
        const page = ok("list files", await sb.storage.from(BUCKET).list(dir, { limit: PAGE, offset })) ?? [];
        paths.push(...page.filter((o) => o.id !== null).map((o) => `${dir}/${o.name}`)); // id null: a sub-folder
        if (page.length < PAGE) return paths;
      }
    },
    removeFiles: async (paths) => void ok("remove files", await sb.storage.from(BUCKET).remove(paths)),
    send: (mail) => resendSend(globalThis.fetch, env.RESEND_API_KEY ?? "", env.CLEANUP_FROM ?? "", mail),
  };
}
