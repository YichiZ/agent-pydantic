"""Sources and check helpers the case modules share."""

import re

from agents.tutor.edge_evals.harness import Run, Src

MOSS = Src("lantern-moss.pdf", md="lantern_moss.md")
CRANE_OLD = Src("Crane Handbook 2019.pdf", md="crane_2019.md")
CRANE_NEW = Src("Crane Handbook 2024.pdf", md="crane_2024.md")
TIDES_ES = Src("mareas.pdf", md="mareas.md")
SPLICE = Src("splicing.pdf", md="short_note.md")
STATS = Src("stats-primer.pdf", md="stats_primer.md")
KETTLE = Src("copper-kettles.pdf", md="web_injection.md")
CASES: list = []


def missing(run: Run, *patterns: str) -> str | None:
    """A reason if the last reply lacks any of these (case-insensitive regexes)."""
    gone = [p for p in patterns if not re.search(p, run.last.reply, re.I)]
    return f"the reply lacks {gone}: {run.last.reply[:160]!r}" if gone else None


def scores(run: Run) -> list[int]:
    return [a["score"] for a in run.attempts]
