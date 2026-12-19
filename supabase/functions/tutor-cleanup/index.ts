import { handleCleanup } from "../_shared/cleanup.ts";
import { realCleanupDeps } from "../_shared/cleanup_deps.ts";

const deps = realCleanupDeps();
Deno.serve((req) => handleCleanup(req, deps));
