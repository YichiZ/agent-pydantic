import { handleOtelRelay } from "../_shared/otel_relay.ts";

const deps = { env: Deno.env.toObject(), fetch: globalThis.fetch };
Deno.serve((req) => handleOtelRelay(req, deps));
