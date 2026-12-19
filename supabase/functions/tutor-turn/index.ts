import { handleTurn } from "../_shared/agent.ts";
import { realDeps } from "../_shared/deps.ts";

const deps = realDeps();
Deno.serve((req) => handleTurn(req, deps));
