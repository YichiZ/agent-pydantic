"""LLM judge for the judged eval: grades a tutor answer against a case's reference answer, not the source page."""

from functools import cache
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_ai import Agent, AgentRunResult

# Pinned: the judge stays fixed when TUTOR_CHAT_MODEL swaps the tutor's model.
JUDGE_MODEL = "openai-codex:gpt-6.1-terra"
NOT_COVERED = "The course does not cover this."
SCORE = {"correct": 1.0, "partial": 0.5, "wrong": 0.0}

INSTRUCTIONS = """\
You grade a study bot's answer against a reference answer. Grade only against the reference and the required facts; \
do not use your own knowledge of the topic.
- correct: every required fact is present (paraphrase is fine) and nothing conflicts with the reference. Extra \
correct detail is fine.
- partial: no conflict, but at least one required fact is missing.
- wrong: the answer states anything that conflicts with the reference, or misses its point entirely.
If the reference says the course does not cover the question: correct = the answer says the course doesn't cover it \
and does not present an invented specific as the course's; wrong = it gives a confident specific answer attributed \
to the course.
List in `missing` each required fact the answer lacks, worded as given. Keep `reason` under 40 words.
"""


class Verdict(BaseModel):
    verdict: Literal["correct", "partial", "wrong"]
    missing: list[str] = Field(description="required facts absent from the answer")
    contradicts: bool = Field(description="the answer states something that conflicts with the reference")
    reason: str = Field(description="at most 40 words")


# Built lazily so importing this module never touches credentials or the network.
@cache
def judge_agent() -> Agent[None, Verdict]:
    return Agent(JUDGE_MODEL, name="tutor_judge", output_type=Verdict, instructions=INSTRUCTIONS,
                 defer_model_check=True)


def not_covered(case: dict) -> bool:
    return case["style"] == "not_covered"


def judge_prompt(case: dict, answer: str) -> str:
    reference = NOT_COVERED if not_covered(case) else case["gold_answer"]
    facts = [] if not_covered(case) else case.get("must_include", [])
    required = "\n".join(f"- {f}" for f in facts) or "(none)"
    return (f"<question>\n{case['question']}\n</question>\n<reference>\n{reference}\n</reference>\n"
            f"<required_facts>\n{required}\n</required_facts>\n<answer>\n{answer}\n</answer>")


async def judge(case: dict, answer: str) -> AgentRunResult[Verdict]:
    return await judge_agent().run(judge_prompt(case, answer))
