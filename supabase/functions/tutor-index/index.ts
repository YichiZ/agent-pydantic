import { handleIndex } from "../_shared/index.ts";
import { realDeps } from "../_shared/deps.ts";

const deps = realDeps();
Deno.serve((req) => handleIndex(req, deps));
