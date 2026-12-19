import postgres from "npm:postgres@3.4.10";
import { handleData, type Query } from "../_shared/data.ts";

// SUPABASE_DB_URL is provided by the Edge runtime. prepare: false works behind a transaction-mode pooler too.
const sql = postgres(Deno.env.get("SUPABASE_DB_URL") ?? "", { prepare: false, max: 1, connect_timeout: 10 });

// One transaction per op, so SET LOCAL scopes the search_path to it whatever pooler sits in between (agents/tutor/db.py
// _SEARCH_PATH: Supabase keeps extensions in schema `extensions`).
const query: Query = (text, params) =>
  sql.begin(async (tx) => {
    await tx.unsafe("SET LOCAL search_path TO tutor, extensions, public");
    // deno-lint-ignore no-explicit-any
    return await tx.unsafe(text, params as any[]).values();
  }) as Promise<unknown[][]>;

const env = Deno.env.toObject();
Deno.serve((req) => handleData(req, { env, query }));
