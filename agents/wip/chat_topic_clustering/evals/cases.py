"""Write the search-eval cases in cases.jsonl: one query per sampled conversation, written by Codex.

    uv run python -m agents.wip.chat_topic_clustering.evals.cases new --n 100
    uv run python -m agents.wip.chat_topic_clustering.evals.cases harden runs/<run>.json --n 20

`new` samples conversations and writes a query for each. `harden` takes the n easiest cases of a run (ranked
first, biggest lead over the runner-up) and replaces each query with a harder one for the same conversation.
"""

import argparse
import asyncio
import json
from collections.abc import Sequence

from pydantic import BaseModel, Field
from pydantic_ai import Agent

from agents.wip.chat_topic_clustering import config, db
from agents.wip.chat_topic_clustering.evals.run import CASES
from agents.wip.chat_topic_clustering.ingest import read_transcript
from agents.wip.chat_topic_clustering.worker import transcript_text

PROMPT_CHARS = 4000  # how much of the conversation Codex sees

NEW = (
    "You write queries for a search eval. Given a chat conversation, write one search query in English, "
    "at most 12 words, that the person who had this conversation might type weeks later to find it again. "
    "Do not copy whole sentences from the conversation."
)
HARDER = (
    "You write queries for a search eval. The previous query found this conversation too easily. Write a new "
    "search query in English, at most 12 words, that describes the person's underlying goal or situation in your "
    "own words. Avoid the distinctive words, names and numbers in the conversation. The query must still fit this "
    "conversation better than a typical conversation on the same broad subject."
)

# Conversations whose first message is unique and neither tiny nor huge: a query can single them out.
SAMPLE = """
WITH unique_previews AS (SELECT preview FROM conversations GROUP BY preview HAVING count(*) = 1)
SELECT c.id FROM conversations c JOIN unique_previews u USING (preview)
WHERE c.embedding IS NOT NULL AND c.id NOT LIKE 'demo-%%' AND length(c.preview) BETWEEN 30 AND 2000
ORDER BY md5(c.id || 'search-eval-v1') LIMIT %s
"""


class EvalQuery(BaseModel):
    query: str = Field(max_length=200)


async def write_queries(instructions: str, prompts: list[str]) -> list[str]:
    agent = Agent(config.LABEL_MODEL, output_type=EvalQuery, instructions=instructions)
    sem = asyncio.Semaphore(config.LABEL_CONCURRENCY)

    async def one(prompt: str) -> str:
        async with sem:
            return (await agent.run(prompt)).output.query

    return await asyncio.gather(*(one(p) for p in prompts))


def conversation(conversation_id: str) -> str:
    return transcript_text(read_transcript(conversation_id))[:PROMPT_CHARS]


def new(n: int) -> list[dict]:
    with db.connect() as conn:
        ids = [row[0] for row in conn.execute(SAMPLE, (n,))]
    queries = asyncio.run(write_queries(NEW, [conversation(i) for i in ids]))
    return [{"conversation_id": i, "query": q, "level": 0} for i, q in zip(ids, queries)]


def harden(run_file: str, n: int) -> list[dict]:
    results = json.loads(open(run_file).read())["results"]
    easiest = sorted((r for r in results if r["rank"] == 1), key=lambda r: r["margin"], reverse=True)[:n]
    prompts = [f"Previous query: {r['query']}\n\nConversation:\n{conversation(r['conversation_id'])}" for r in easiest]
    queries = asyncio.run(write_queries(HARDER, prompts))
    harder = {r["conversation_id"]: q for r, q in zip(easiest, queries)}
    cases = [json.loads(line) for line in CASES.read_text().splitlines()]
    return [
        {**c, "query": harder[c["conversation_id"]], "level": c["level"] + 1} if c["conversation_id"] in harder else c
        for c in cases
    ]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m agents.wip.chat_topic_clustering.evals.cases")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("new").add_argument("--n", type=int, default=100)
    h = sub.add_parser("harden")
    h.add_argument("run")
    h.add_argument("--n", type=int, default=20)
    args = parser.parse_args(argv)
    cases = new(args.n) if args.cmd == "new" else harden(args.run, args.n)
    CASES.write_text("".join(json.dumps(c) + "\n" for c in cases))
    print(f"{len(cases)} cases -> {CASES}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
