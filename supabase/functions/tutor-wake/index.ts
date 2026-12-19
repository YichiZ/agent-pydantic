import { handleWake } from "../_shared/agent.ts";
import { realDeps } from "../_shared/deps.ts";

const deps = realDeps();
Deno.serve((req) => handleWake(req, deps));
