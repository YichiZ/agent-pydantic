"""Drop unfair search-eval cases: queries no search could fairly be expected to answer.

    uv run python -m agents.wip.chat_topic_clustering.evals.clean

A Codex judge reads each query with its target conversation and nothing else. It never sees what search
returned, so it cannot excuse a search miss. Fair cases stay in cases.jsonl; dropped ones, with the judge's
reason, are appended to cases-dropped.jsonl.
"""

import asyncio
import json
from collections.abc import Sequence

from pydantic import BaseModel
from pydantic_ai import Agent

from agents.wip.chat_topic_clustering import config
from agents.wip.chat_topic_clustering.evals.cases import conversation
from agents.wip.chat_topic_clustering.evals.run import CASES, HERE

DROPPED = HERE / "cases-dropped.jsonl"

JUDGE = (
    "You check queries for a search eval. Each query is paired with one target conversation, and search should "
    "find that conversation from the query. Judge only the query against the conversation.\n"
    "Fair: a person who remembers this conversation could plausibly type the query, and the query names at least "
    "one specific thing in it (its subject, task, named thing, or situation) that most other conversations on the "
    "same broad subject would not share.\n"
    "Unfair: the query only names a generic task or genre ('write a story', 'help with code'); or it describes "
    "something the conversation does not contain; or it rests on a reading a searcher could not know (a hidden "
    "meta-purpose, an abstraction of the content that no longer names it).\n"
    "Paraphrase is fine. Missing names or numbers is fine if the query still points to this conversation."
)


class Verdict(BaseModel):
    fair: bool
    reason: str


async def judge_all(cases: list[dict]) -> list[Verdict]:
    agent = Agent(config.LABEL_MODEL, output_type=Verdict, instructions=JUDGE)
    sem = asyncio.Semaphore(config.LABEL_CONCURRENCY)

    async def one(case: dict) -> Verdict:
        async with sem:
            prompt = f"Query: {case['query']}\n\nConversation:\n{conversation(case['conversation_id'])}"
            return (await agent.run(prompt)).output

    return await asyncio.gather(*(one(c) for c in cases))


def main(argv: Sequence[str] | None = None) -> int:
    cases = [json.loads(line) for line in CASES.read_text().splitlines()]
    verdicts = asyncio.run(judge_all(cases))
    keep = [c for c, v in zip(cases, verdicts) if v.fair]
    dropped = [c | {"reason": v.reason} for c, v in zip(cases, verdicts) if not v.fair]
    CASES.write_text("".join(json.dumps(c) + "\n" for c in keep))
    with DROPPED.open("a") as f:
        f.writelines(json.dumps(c) + "\n" for c in dropped)
    print(f"kept {len(keep)}, dropped {len(dropped)} -> {DROPPED.name}")
    for c in dropped:
        print(f"  L{c['level']} {c['query']}\n     {c['reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
