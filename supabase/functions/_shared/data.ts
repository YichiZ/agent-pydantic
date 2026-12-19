// The tutor-data Edge Function: the agent server's database over HTTPS. Daytona Tier 1/2 sandboxes reach only port
// 443, so the server can't open Postgres (5432/6543) itself; this function runs next to the database instead.
//
// POST {op, args} with header x-tutor-secret → 200 {result} | 4xx/500 {error}. Not a SQL proxy: a fixed map of named
// ops, each with the SQL of the db.py function of the same name (agents/tutor/db.py, STORE_OPS). Every chat op takes
// user_id and filters on it, as db.py does. The caller is the server, never a browser: no JWT, no CORS.

export type Env = Readonly<Record<string, string | undefined>>;
/** Runs one statement with positional params ($1, ...) in schema `tutor`; returns rows as arrays. */
export type Query = (sql: string, params: unknown[]) => Promise<unknown[][]>;
export interface DataDeps {
  env: Env;
  query: Query;
}
type Args = Record<string, unknown>;
interface Op {
  args: readonly string[];
  run: (q: Query, a: Args) => Promise<unknown>;
}

class BadRequest extends Error {}

const col = (rows: unknown[][]) => rows.map((r) => r[0]);
const first = (rows: unknown[][]) => rows[0] ?? null;

function vector(v: unknown): string {
  if (!Array.isArray(v) || !v.every((x) => typeof x === "number" && Number.isFinite(x))) {
    throw new BadRequest("vec must be an array of numbers");
  }
  return JSON.stringify(v); // pgvector's text form: [1,2,3]
}

// `$n::text::vector` and `::text::jsonb`: typed as text, postgres.js sends the string as is; typed jsonb, it would
// JSON-encode the string into a jsonb string. Checked by agents/tutor/tests/test_server.py's remote runs.
// db.py's _FILTER with $1 = project, $2 = source or null, $3 = LIKE-escaped section prefix or null.
const FILTER = "source_id IN (SELECT id FROM sources WHERE project_id = $1) " +
  "AND ($2::uuid IS NULL OR source_id = $2) " +
  "AND ($3::text IS NULL OR section_path LIKE $3 || '%')";
const VECTOR_SQL = `SELECT id FROM chunks WHERE ${FILTER} ORDER BY embedding <=> $4::text::vector LIMIT $5`;
const TEXT_SQL = `SELECT id FROM chunks, websearch_to_tsquery('english', $4) q WHERE tsv @@ q AND ${FILTER} ` +
  "ORDER BY ts_rank(tsv, q) DESC LIMIT $5";

const MASTERY_SQL = `
WITH ranked AS (
  SELECT source_id, section_key, score,
         row_number() OVER (PARTITION BY source_id, section_key ORDER BY asked_at DESC) AS rn
  FROM attempts WHERE user_id = $1
)
SELECT c.source_id, c.source, c.section_key, c.section_path, avg(r.score)::float
FROM (SELECT DISTINCT ch.source_id, s.name AS source, ch.section_key, ch.section_path
      FROM chunks ch JOIN sources s ON s.id = ch.source_id WHERE s.project_id = $2) c
LEFT JOIN ranked r ON r.source_id = c.source_id AND r.section_key = c.section_key AND r.rn <= $3
GROUP BY c.source_id, c.source, c.section_key, c.section_path`;

const TODAY = "(now() AT TIME ZONE 'utc')::date";

export const OPS: Readonly<Record<string, Op>> = {
  sources: {
    args: ["project_id"],
    run: async (q, a) => await q("SELECT name, id FROM sources WHERE project_id = $1 ORDER BY name", [a.project_id]),
  },
  chapters: {
    args: ["project_id", "source_id"],
    run: async (q, a) =>
      col(
        await q(
          "SELECT DISTINCT chapter FROM chunks c JOIN sources s ON s.id = c.source_id " +
            "WHERE s.project_id = $1 AND ($2::uuid IS NULL OR c.source_id = $2) ORDER BY 1",
          [a.project_id, a.source_id],
        ),
      ),
  },
  search_legs: {
    args: ["project_id", "query", "vec", "n", "source_id", "prefix"],
    run: async (q, a) => {
      const filter = [a.project_id, a.source_id, a.prefix];
      const vec = vector(a.vec);
      return [
        col(await q(VECTOR_SQL, [...filter, vec, a.n])),
        col(await q(TEXT_SQL, [...filter, a.query, a.n])),
      ];
    },
  },
  hits: {
    args: ["ids"],
    run: async (q, a) =>
      await q(
        "SELECT c.id, node_path, section_path, page_start, page_end, text, s.name, url " +
          "FROM chunks c JOIN sources s ON s.id = c.source_id WHERE c.id = ANY($1::uuid[])",
        [a.ids],
      ),
  },
  mastery: {
    args: ["project_id", "user_id", "last_n"],
    run: async (q, a) => await q(MASTERY_SQL, [a.user_id, a.project_id, a.last_n]),
  },
  section_chunks: {
    args: ["source_id", "section_key"],
    run: async (q, a) =>
      await q(
        "SELECT node_path, section_path, page_start, page_end, text, url FROM chunks " +
          "WHERE source_id = $1 AND section_key = $2 ORDER BY ord",
        [a.source_id, a.section_key],
      ),
  },
  recent_questions: {
    args: ["user_id", "source_id", "section_key", "n"],
    run: async (q, a) =>
      col(
        await q(
          "SELECT question FROM attempts WHERE user_id = $1 AND source_id = $2 AND section_key = $3 " +
            "ORDER BY asked_at DESC LIMIT $4",
          [a.user_id, a.source_id, a.section_key, a.n],
        ),
      ),
  },
  section_ref: {
    args: ["project_id", "source", "section_path"],
    run: async (q, a) =>
      first(
        await q(
          "SELECT c.source_id, c.section_key FROM chunks c JOIN sources s ON s.id = c.source_id " +
            "WHERE s.project_id = $1 AND lower(s.name) = lower($2) AND c.section_path = $3 ORDER BY c.ord LIMIT 1",
          [a.project_id, a.source, a.section_path],
        ),
      ),
  },
  record_attempt: {
    args: [
      "user_id",
      "chat_id",
      "source_id",
      "section_key",
      "section_path",
      "question",
      "user_answer",
      "score",
      "feedback",
    ],
    run: async (q, a) => {
      await q(
        "INSERT INTO attempts (user_id, chat_id, source_id, section_key, section_path, question, user_answer, " +
          "score, feedback) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)",
        [
          a.user_id,
          a.chat_id,
          a.source_id,
          a.section_key,
          a.section_path,
          a.question,
          a.user_answer,
          a.score,
          a.feedback,
        ],
      );
      return null;
    },
  },
  load_chat: {
    args: ["chat_id", "user_id"],
    run: async (q, a) =>
      first(
        await q("SELECT id, user_id, project_id, title, history FROM chats WHERE id = $1 AND user_id = $2", [
          a.chat_id,
          a.user_id,
        ]),
      ),
  },
  append_history: {
    // `messages` is ModelMessagesTypeAdapter JSON text of the new messages only.
    args: ["chat_id", "user_id", "expected_len", "messages"],
    run: async (q, a) =>
      (await q(
        "UPDATE chats SET history = history || $1::text::jsonb, updated_at = now() " +
          "WHERE id = $2 AND user_id = $3 AND jsonb_array_length(history) = $4 RETURNING 1",
        [a.messages, a.chat_id, a.user_id, a.expected_len],
      )).length === 1,
  },
  count_turn: {
    args: [],
    run: async (q) =>
      first(
        await q(
          `INSERT INTO usage (day, turns) VALUES (${TODAY}, 1) ` +
            "ON CONFLICT (day) DO UPDATE SET turns = usage.turns + 1 RETURNING turns",
          [],
        ),
      )?.[0],
  },
  uncount_turn: {
    args: [],
    run: async (q) => {
      await q(`UPDATE usage SET turns = turns - 1 WHERE day = ${TODAY}`, []);
      return null;
    },
  },
};

const json = (status: number, body: unknown): Response =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

/** Constant-time compare: hashing first makes both sides the same length, so length doesn't leak either. */
async function sameSecret(given: string, expected: string): Promise<boolean> {
  const digest = async (s: string) =>
    new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s)));
  const [a, b] = await Promise.all([digest(given), digest(expected)]);
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}

function parse(body: unknown): { op: Op; args: Args } {
  if (typeof body !== "object" || body === null) throw new BadRequest("body must be {op, args}");
  const { op: name, args } = body as Record<string, unknown>;
  const op = typeof name === "string" && Object.hasOwn(OPS, name) ? OPS[name] : undefined;
  if (!op) throw new BadRequest(`unknown op ${JSON.stringify(name)}`);
  if (typeof args !== "object" || args === null || Array.isArray(args)) throw new BadRequest("args must be an object");
  const missing = op.args.filter((k) => !Object.hasOwn(args, k));
  if (missing.length) throw new BadRequest(`missing args: ${missing.join(", ")}`);
  return { op, args: args as Args };
}

export async function handleData(req: Request, deps: DataDeps): Promise<Response> {
  if (req.method !== "POST") return json(405, { error: "use POST" });
  const secret = deps.env.TUTOR_SECRET;
  if (!secret) return json(500, { error: "server misconfigured: TUTOR_SECRET missing" });
  if (!(await sameSecret(req.headers.get("x-tutor-secret") ?? "", secret))) {
    return json(401, { error: "bad or missing x-tutor-secret" });
  }
  try {
    const { op, args } = parse(await req.json().catch(() => null));
    return json(200, { result: await op.run(deps.query, args) });
  } catch (err) {
    if (err instanceof BadRequest) return json(400, { error: err.message });
    console.error("tutor-data op failed:", err instanceof Error ? err.message : "unknown error");
    return json(500, { error: "data op failed" });
  }
}
