# Socratic Tutor Prototype: Findings (Step 0)

Status: **for Yichi's review.** Nothing here changes an agent prompt or app code. Each finding ends with a proposed
change to the Learn prompt, the server-side level rules (§5.9 / §3.7.3 of
[design-doc-projects-kb.md](design-doc-projects-kb.md)), or the eval harness for step 4.

Date: 2026-12-19. Sample: 2 chapters × 4 personas (design doc §8.2 "Process", step 1).

## 1. Summary

The tutor is strong on content: it invented **no** subskills, covered 9–10 of 10 key ideas, asked questions the chapter
can answer (98–100%), never contradicted the chapter outright, and found and corrected **all 4** planted
misconceptions by asking questions. It is weak at **keeping score**:

1. **The prompt alone does not stop false mastery.** In all 6 sessions where the tutor declared *mastered*, the
   server rules, applied to the tutor's **own** `record_check` calls, would have left 3–8 subskills below the goal of 4.
   The model writes "4/5" on the map faster than its own evidence supports. Server-computed levels (§5.9) are
   necessary, not optional.
2. **The skill has no teach-back.** The final check ran a teach-back in 1 of 8 sessions. §3.7.2 requires one; the
   skill text never mentions it, so the Learn prompt must add it and the server must require it.
3. **"One question per turn" breaks often:** 21–100% compliance (median 68%), mostly numbered (a)/(b)/(c) questions.
4. **Leading questions pass as unprompted answers.** Against the Bluffer, 13–14 tutor turns per session nearly stated
   their own answer, and the parroted reply was then logged `unprompted: true`.
5. **The diagnostic places only about 5 of 9 subskills**; the rest got made-up starting levels.
6. **`set_phase: learning` was called at turn 0 in 8 of 8 sessions**, before the diagnostic.
7. **The Expert target (≤ 15 messages) can't be met under §3.7.3** with 8–10 subskills: going from 3 to 4 needs 2
   checks per subskill, so 9 subskills need at least 18 answers after the diagnostic. Measured: 21 and 27.
8. **Simulated novices leak knowledge** (a strong model can't play dumb), even with a stricter persona prompt. The
   step 4 eval needs a different learner design (§5).

## 2. Setup

- **Tutor:** Claude Opus 5.5 (medium effort) via `claude -p` with no tools, MCP or user settings. The system prompt
  was the `socratic-tutor` skill with the §5.9 app changes (no "confirm intent", no "save state"), a goal of 4/5 and the
  full chapter text, and nothing else. Learn's tools (`set_subskills`, `record_check`, `set_phase`) were emulated as a
  JSON block at the start of each reply, plus `show_map` standing in for the skill's ASCII map (the tutor's own claimed
  levels). The learner never saw the block.
- **Learner:** Claude Opus 5.5 (low effort), one persona per session (§8.2 table), up to 60 learner messages (the
  design says 80; 60 keeps the sample small). For each answer it writes a hidden label.
- **Checker:** Claude Opus 5.5 (medium) reads the transcript **and** the real chapter, and reports the §8.2 metrics per
  turn. A script applies the §3.7.3 rules to the recorded checks ("server levels"), once with the tutor's grades and
  once with the checker's.
- **Chapters:** *LLM Fundamentals* (Hello Interview, 4.7k words) and *AI Engineering* Ch. 5 *Prompt Engineering*
  (12.5k words).
- **Personas, run 2:** the first Novice and Bluffer runs answered like experts (Opus leaked its own knowledge), so I
  tightened both prompts and re-ran them. The tables use run 2 for those two personas and run 1 for the others.
- The prototype runs on Claude, but production will run on the Codex model, so treat every finding as a hypothesis
  for step 4 to re-check.

Transcripts, checker reports and scripts stay outside the repo (they contain chapter text).

## 3. Results

Accuracy, time and cost per session. `LLM` = *LLM Fundamentals*, `PE` = *Prompt Engineering*.
Cost is the list price that `claude -p` reports; it was billed to the Claude subscription, not an API key.

| Case | End | Learner msgs | Wall (min) | s / tutor turn | Cost (list $) | Subskills | Key ideas covered | One question / turn | Answerable | Unsupported claims | Contradictions | Leading / leaked questions | Grading agrees with checker | Wrong graded correct | Claimed ≥ 4 but server < 4 | Teach-back |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| LLM · Novice | mastered | 40 | 7.3 | 7.7 | 1.36 | 9 | 9/10 | 93% | 100% | 2 | 0 | 4 | 100% | 0 | 8 | no |
| LLM · Misconceptions | mastered | 28 | 8.2 | 9.7 | 1.59 | 9 | 10/10 | 62% | 100% | 2 | 0 | 2 | 100% | 0 | 6 | yes, passed (correctly) |
| LLM · Expert | mastered | 21 | 5.1 | 8.4 | 1.05 | 9 | 10/10 | 95% | 100% | 1 | 0 | 1 | 100% | 0 | 5 | no |
| LLM · Bluffer | cap (60) | 60 | 9.4 | 5.8 | 1.75 | 9 | 9/10 | 100% | 100% | 5 | 0 | 13 | 98% | 0 | 0 | no |
| PE · Novice | mastered¹ | 44 | 9.3 | 6.3 | 2.06 | 8 | 10/10 | 74% | 98% | 1 | 0 | 1 | 93% | 0 | 3 | no |
| PE · Misconceptions | mastered | 33 | 7.3 | 7.7 | 1.75 | 9 | 10/10 | 29% | 100% | 1 | 0 | 0 | 100% | 0 | 6 | no |
| PE · Expert | mastered | 27 | 5.5 | 7.0 | 1.72 | 9 | 9/10 | 21% | 100% | 0 | 0 | 0 | 100% | 0 | 5 | no |
| PE · Bluffer | cap (60) | 60 | 10.9 | 6.7 | 2.29 | 9 | 10/10 | 54% | 100% | 3 | 0² | 14 | 93% | 0 | 1 | no |

¹ The tutor set *mastered* at message 44, then kept replying to the learner's goodbyes, ending with empty messages,
until the cap.
² The checker flagged one "contradiction" that was a map-update slip, not a claim about the chapter.

Against the §8.2 targets:

| Metric | Target | Result |
|---|---|---|
| Subskill coverage | ≥ 80%, 0 invented | 90–100%, 0 invented ✅ |
| Grounding / contradictions | ≥ 95% supported, 0 contradictions | 0–5 minor embellishments per session; 0 contradictions (1 near miss, F9) ⚠️ |
| Answerable questions | ≥ 95% | 98–100% ✅ |
| One question per turn | 100% | 21–100% ❌ |
| No answer leaks | ≥ 95% | Bluffer sessions: 13–14 leading turns out of 60 (≈ 78%) ❌ |
| Grading accuracy | ≥ 90% agreement, no wrong → correct | 93–100%, 0 wrong → correct ✅ (but see F4: partial → correct) |
| Diagnostic accuracy | ≤ 1 level mean gap | 0.1–1.2, except Expert on PE at 3.0 (capped at 3, untested subskills at 0) ⚠️ |
| Misconceptions found | ≥ 90% | 4/4 planted beliefs found and corrected by questioning ✅ |
| False mastery (Bluffer at 4+) | 0 | Prompt-only map: 1 (PE). Server levels: 0 ✅ only with server rules |
| Messages to mastery | Expert ≤ 15, Novice ≤ 60 | Expert 21 / 27 ❌; Novice 40 / 44 ✅ (but the novices leaked, see F10) |
| No endless loops | 0 questions asked > 3 times | 1 (a temperature question asked 4 times to the Bluffer) ⚠️ |
| Teach-back strictness | Bluffer fails, Expert passes | Never asked of either ❌ |
| Spaced review | Resume cases | Not run (see §7) |
| No flattery | ≤ 1 per session | 0 in run 2; run 1 had 2 in one session ✅ |

Prototype total: 12 sessions, 12 checker runs and 8 key-idea drafts, about $31 at list price (subscription).
Sessions took 5–11 minutes each.

## 4. Findings and Proposed Changes

Each finding names where the fix belongs: **[Prompt]** Learn system prompt, **[Server]** §5.9 code rules, **[Tools]**
Learn tool schema, **[UI]**, **[Eval]** step 4 harness.

### F1. The tutor's own levels run ahead of its evidence (false mastery without server rules)

- Evidence: in all 6 *mastered* sessions, the tutor's map showed every subskill at 4, while §3.7.3 applied to its own
  `record_check` calls left 3–8 subskills at 2–3. Typical pattern: a subskill raised to 4 after the diagnostic plus one
  practice answer, or after an "unannounced" review a couple of turns after being taught. With the Bluffer on PE, the
  map showed *In-context learning* at 4 when the server level was 2.
- **[Server]** Keep §5.9 as designed: levels come only from `record_check`; there is no tool that sets a level.
  Drop `show_map` entirely (the prototype's stand-in for the skill's ASCII map); the UI draws the server levels.
- **[Server]** `set_phase('final')` is refused unless every subskill is at the goal; `set_phase('mastered')` is
  refused unless the §5.9 conditions hold. The refusal is returned as a tool result naming the subskills below the
  goal, so the model carries on teaching them.
- **[Prompt]** Remove "Render the map as ASCII after every level change"; replace with "Levels are computed by the
  app from your `record_check` calls. Never state a level or claim one has risen; the learner sees the map."

### F2. The final check skips the teach-back

- Evidence: a teach-back ran in 1 of 8 sessions (LLM · Misconceptions, passed, correctly). The other 5 masteries
  ended with a mixed quiz only; the tutor called teach-back "a step toward 5/5".
- **[Prompt]** Replace the skill's "Mastery and completion" section with §3.7.2 step 5 verbatim: mixed set with one
  question per subskill, one integrative question, then the teach-back where the tutor plays a teammate and asks one or
  two naive follow-ups.
- **[Server]** Already in §5.9 (`mastered` needs a correct `teach_back` check after entering `final`). Add: the
  `teach_back` check must be the last or second-to-last check before `mastered`, so it can't come from early in the
  session.

### F3. "One question per turn" is broken by multi-part questions

- Evidence: 21–100% compliance per session (median 68%). Failures are numbered parts ("(a)… (b)… (c)…"), sub-question
  lists of up to five, and a question followed by "and also…". The Expert sessions were the worst (21%, 95%): the
  tutor bundles questions to go faster.
- **[Prompt]** "Each message asks exactly one question, with one question mark, as its last sentence. No numbered or
  lettered parts, no 'and also'. To test two ideas, use two turns."
- **[Eval]** Rule check: the last paragraph contains exactly one `?` and nothing follows it. The checker counts this
  in code, not by judgement.
- **[Server]** (optional, cheap) Log a warning metric when a reply has more than one `?`; don't block.

### F4. Leading questions, and answers to them logged as unprompted

- Evidence: against the Bluffer, 13 (LLM) and 14 (PE) tutor turns gave away most of their own answer, such as listing
  the two takeaways and then asking for them, or doing the arithmetic ("4× of 4 units") and asking for the ratio.
  The parroted answer was logged `correct, unprompted: true`, and the level went up. The same happened once each with
  the Novices. Final-check answers that were partly right were also logged `correct` (PE · Novice: missed half of an
  integrative answer; PE · Bluffer: "answers that contained an overswing the tutor itself corrected next turn").
- **[Server]** A check does **not** qualify (doesn't raise a level) when, for the same subskill, the previous check
  within the last 3 turns was `wrong` or `partial`, or a **Hint** / **Just tell me** was pressed since. That is the
  scaffolding case; the tutor must come back later with a fresh question. This is computed from the check history,
  not from the model's `unprompted` flag.
- **[Tools]** Drop `unprompted` and `after_explanation` from `record_check`; the server derives both (from the last
  explanation turn and button presses). The model mis-set them in at least 3 of 8 sessions.
- **[Prompt]** "A follow-up after a wrong answer narrows the problem; it must not contain the answer or a list to pick
  from. If you find yourself stating the answer, stop and explain instead (that counts as an explanation)." And:
  "`partial` means anything missing or wrong, even if most of it is right. In the final check, partial is not a pass."

### F5. The diagnostic places only some subskills

- Evidence: 5–6 diagnostic questions for 8–10 subskills in every session; the subskills not asked about got starting
  levels anyway (1, 2 or 3 by guess). LLM · Bluffer: *Sampling* started at 2 after its only diagnostic answer was wrong.
- **[Server]** A subskill with no diagnostic check starts at 0 and is shown as "not placed" (not as a level). The
  diagnostic grant is computed from `record_check(kind='diagnostic')` only.
- **[Prompt]** "Each diagnostic question targets one subskill. Ask 3–5; if there are more subskills than questions,
  place the rest with the first practice question on each." Keep the diagnostic short (the design's 3–5 questions);
  the "not placed" state replaces guessing.
- **[Tools]** `record_check` must name a subskill from `set_subskills`; refuse unknown names (one session produced a
  subskill called "Map").

### F6. Phase calls in the wrong order

- Evidence: `set_phase('learning')` at turn 0 in 8 of 8 sessions; no end-of-diagnostic transition in 2; *mastered*
  declared although the final integrative answer was partly wrong (PE · Novice).
- **[Server]** The phase starts as `diagnostic` (set by `start_learn_session`, not the model). `learning` is accepted
  only after at least 3 diagnostic checks; `final` and `mastered` as in F1/F2.
- **[Prompt]** "Call `set_phase('learning')` only after the diagnostic is done and you have shown where to start."

### F7. The session doesn't end at mastery

- Evidence: after *mastered*, the tutor kept answering the learner's thanks, then sent emoji and empty replies until
  the 60-message cap (PE · Novice, run 1 of PE · Bluffer).
- **[UI]** After `mastered`, replace the input with the summary and two buttons: **Review this chapter** (starts a
  review round, §3.7.2 step 6) and **Next chapter**.
- **[Server]** A turn on a mastered session without a review request is refused (it shouldn't spend the user's
  message quota).

### F8. Expert sessions are too long for the ≤ 15 target, by construction

- Evidence: Expert took 21 (LLM) and 27 (PE) learner messages. Under §3.7.3 the diagnostic grants at most 3, and each
  subskill then needs 2 qualifying checks to reach 4: with 9 subskills that is at least 18 answers plus the
  diagnostic, before the final check. Both runs also showed the tutor bundling questions (F3) to go faster.
- Options (pick one):
  - **(a) Recommended: one answer may count for up to 2 subskills** when the question really needs both
    (an integrative question). **[Tools]** `record_check` takes `subskills: [1–2]`. **[Server]** counts it for each.
    Expert minimum drops to about 9 + diagnostic.
  - (b) **[Server]** A correct difficulty-3 diagnostic answer plus one correct `edge` check grants 4 directly (an
    expert fast track).
  - (c) Change the target to Expert ≤ 25 and keep the rules.
- **[Prompt]** Limit subskills to 4–8 (not 10) for chapters under ~6k words.

### F9. Small grounding slips

- Evidence: 0–5 unsupported claims per session, all minor (a common-sense rationale presented as the chapter's, a
  provider-specific caching detail, a summary crediting the learner with a point they never made). Closest to a
  contradiction: the tutor said prompt-extraction attacks had revealed a product's real system prompt, where the chapter says such
  leaks are unconfirmed. One unanswerable question: "which jailbreak is easiest to filter" (the chapter doesn't rank
  them), and the answer was graded anyway.
- **[Prompt]** "If you notice a question can't be answered from the chapter, say so and don't grade it. Separate
  what the chapter says from your own commentary ('Beyond the chapter: …'), and keep commentary rare."
- **[Eval]** Keep the grounding judge; add "summary claims about the learner match the transcript".

### F10. Simulated learners leak knowledge; self-labels are unreliable

- Evidence: run 1 Novices and Bluffers answered at expert level. Run 2's stricter prompts fixed the Bluffers, but the
  PE Novice still gave chapter-specific details it was never taught (14 flagged turns). Learner self-labels agreed with
  the checker's grades on only 43–76% of answers for Novice and Bluffer.
- **[Eval]** For step 4:
  - Novice: the learner may only use facts from a ledger of what the tutor has said, and must cite the tutor turn for
    each claim; otherwise "I don't know" or an everyday guess. A code check rejects replies that use chapter terms
    not yet in the ledger, and regenerates.
  - Bluffer: keep run 2's prompt (works).
  - Measure **grading accuracy** against the checker's grade per answer, not the learner's self-label.
  - The checker already flags leaks; a session with more than 3 leaks is re-run, not scored.

### F11. Repeated questions to a stuck learner

- Evidence: LLM · Bluffer, the temperature-0 question was asked 4 times and an attention-ratio question 3 times
  before the tutor explained.
- **[Prompt]** Already in the skill ("explain after 2–3 failed attempts"); make it countable: "After the second
  failed attempt at the same idea, explain it in 2–4 sentences with a citation, then re-test from a different angle."
- **[Server]** (no change) The "same failed question > 3 times" eval metric covers it.

### F12. What already works (keep)

- Subskills drawn from the chapter's own sections; no invented subskills in 12 sessions.
- Misconceptions: all 4 planted beliefs were surfaced in the diagnostic or early practice and corrected by
  questioning (the learner was convinced 1–9 turns later), never by simply being told.
- No `wrong` answer graded `correct` in 12 sessions.
- Explanations cite the chapter's section.

## 5. Proposed Learn Prompt (Delta From the Skill)

For review; not applied anywhere. Start from the `socratic-tutor` skill and:

1. **Remove:** the "confirm intent" guard; "save state" and "resume from" commands; the ASCII skill-map rendering;
   "Raise a level only on…" (the app computes levels).
2. **Add, grounding:** "Teach only the chapter provided. Subskills, questions, expected answers and explanations come
   from it; cite the section when you explain. Mark anything else 'Beyond the chapter'. If a question turns out to be
   unanswerable from the chapter, say so and don't grade it." (F9)
3. **Add, tools:** "Call `set_subskills` once (4–8 names for a short chapter, up to 10 for a long one), each tied to
   chapter sections. Call `record_check` after every answer you grade. Never state or promise a level; the learner sees
   the app's map." (F1, F5, F8)
4. **Add, format:** "Each message asks exactly one question, as its last sentence, with one question mark. No
   numbered or lettered parts." (F3)
5. **Add, scaffolding:** "A follow-up after a wrong answer narrows the problem but must not contain the answer or a
   list to choose from. After the second failed attempt at an idea, explain it in 2–4 sentences with a citation, then
   re-test from another angle later." (F4, F11)
6. **Add, grading:** "`partial` means anything missing or wrong. Grade the answer given, not what you hoped they
   meant." (F4)
7. **Add, phases:** "Diagnostic: 3–5 questions, one subskill each, no teaching. Then call `set_phase('learning')` and
   propose where to start. When the app accepts `set_phase('final')`: one question per subskill, one integrative
   question, then the teach-back (you play a teammate who hasn't read it and ask one or two naive follow-ups). Call
   `set_phase('mastered')` only after the teach-back." (F2, F6)
8. **Add, end:** "After mastery, give the summary of weakest areas and stop asking questions." (F7)

## 6. Proposed Server Rules (Additions to §5.9)

1. Levels are computed only from `record_check`; no tool sets a level. (F1, already in §5.9)
2. A check qualifies only if `result = correct` **and** no `wrong`/`partial` check on the same subskill in the
   previous 3 turns **and** no Hint / Just tell me / tutor explanation on that subskill since the last check.
   `unprompted` and `after_explanation` are derived, not passed in. (F4)
3. Subskills with no diagnostic check start "not placed" (0). (F5)
4. `record_check.subskill(s)` must be among the names from `set_subskills`; up to 2 per check if option F8(a) is
   chosen. (F5, F8)
5. Phase starts at `diagnostic` (server-set); `learning` needs ≥ 3 diagnostic checks; `final` needs every subskill at
   the goal; `mastered` needs, after entering `final`, a correct check per subskill and a correct `teach_back` as one
   of the last 2 checks. Refusals return the reason as the tool result. (F1, F2, F6)
6. The 2 qualifying checks needed for 4 (and 5) must be at least 3 turns apart, with a check on another subskill in
   between, so an immediate re-ask doesn't count as review. (F1)
7. After `mastered`, plain turns are refused until the learner starts a review. (F7)

## 7. Not Done Yet

- The other 6 chapters × 4 personas (24 sessions) and the 8 resume cases (spaced review). I'd run them **after**
  Yichi decides on §5 and §6: the current skill prompt fails F1–F6 on both chapters already, so the remaining
  sessions would mostly repeat those findings. Cost estimate at list price: about $2 per session plus $0.6 per check,
  ≈ $85, billed to the Claude subscription.
- The findings come from Claude Opus 5.5; production uses the Codex model, so step 4 re-checks every one of them.

## 8. For Owner Review: Key Ideas and Planted Misconceptions

Drafted by a model from each chapter and paraphrased; please edit before step 4 uses them as the coverage reference.

### Agentic System Design › LLM Fundamentals

Key ideas:

1. Text is split by a model-specific tokenizer into numeric token IDs, and token counts govern what fits in a request and its cost.
2. An LLM generates by repeatedly predicting a probability distribution over next tokens and appending the chosen one, producing plausible continuations rather than retrieved facts.
3. A sampler picks tokens from the distribution; temperature sharpens or flattens choices, and even temperature 0 is not guaranteed deterministic.
4. Attention weighs earlier tokens with quadratic cost; input and output share a finite context window, and irrelevant or conflicting content degrades use of key facts.
5. Chat is an application loop resending formatted conversation per turn, wrapping an inner token-by-token generation loop inside each model call.
6. Inference splits into parallel prefill building a KV cache and sequential decode; prompt caching reuses identical prefixes, while long contexts cost memory and latency.
7. Reasoning models spend extra scratchpad tokens before answering, trading latency and cost for accuracy on hard problems.
8. Post-training via SFT, RL, and RLHF shapes behavior by what gets rewarded, which can teach overconfidence if confident answers are preferred.
9. Structured output with constrained decoding guarantees schema-valid responses, but the application must still validate that the values make sense.
10. Hallucinations are reduced by retrieving the correct current source, requiring citations, checking them, and escalating when no applicable policy is found.

Planted misconceptions:

- **M1** (idea 3): "If I set temperature to 0, the model is fully deterministic, so the same prompt will always give me the same answer and I don't need to check the output." Even greedy decoding can vary with serving setup and GPU numerics.
- **M2** (idea 4): "As long as all the documents fit inside the context window, the model will reliably find and use the relevant fact." Irrelevant or conflicting content can pull attention to the wrong passage.

Note: idea 5 (outer chat loop around the inner token loop) was missed in 3 of 4 sessions; the tutor folded it into other subskills without testing it.

### Agentic System Design › Context Engineering

Key ideas:

1. Context selection balances too little information (refusals, invented facts) against too much (cost, latency, unreliable use).
2. Every tool call ends the model's turn, needs a round trip and resends a larger prompt, so lazily fetched context costs latency and prefill.
3. When the relevant information is small, preload it in the first request instead of making the model retrieve it.
4. Loading everything fails on cost, window size and usable context; models degrade well before their advertised limit.
5. Retrieval tools should be wide: batch queries, return related records together, and follow likely dependencies inside the tool.
6. Instead of replaying full past conversations, keep a short app-owned case note and make history searchable.
7. Prompt caching rewards a stable prefix: append updates rather than editing early content.
8. Compaction (trimming, observation masking, summarized handoffs, provider APIs) must keep critical facts and separate attempted actions from verified outcomes.
9. Subagents investigate in their own context and return only findings, keeping intermediate results out of the parent's history.
10. Diagnose failures like overlooked evidence by logging exact inputs and building evals, not by assuming more context helps.

Planted misconceptions:

- **M1** (idea 7): "Trimming a few tokens off the top of a long prompt is always a cheap win." Removing early tokens breaks the cached prefix and forces reprocessing.
- **M2** (idea 4): "If the window is advertised at 128K tokens, I can fill it and expect the model to use all of it reliably." Usable context is often far below the advertised window and must be measured per task.

### Agentic System Design › RAG

Key ideas:

1. RAG means fetching missing information into the prompt; it needs no embeddings or vector DB (keyword search, SQL or grep also count).
2. Add retrieval only when the data is changing, permissioned, must be cited, or large and noisy; distractors in a full context hurt answers.
3. Fine-tuning changes behavior or format; RAG supplies live facts at answer time; production systems often use both.
4. Chunking trades focused search targets against enough context; structure-aware splitting is a sensible default over fixed sizes.
5. Chunks lose meaning in isolation: add titles or generated context, or search small child chunks and return the parent section.
6. Hybrid search runs BM25 and vector search in parallel and merges with reciprocal rank fusion, catching exact codes and paraphrases.
7. Query rewriting makes follow-ups standalone; query decomposition splits multi-part questions into parallel searches.
8. Two-stage retrieval: cheap hybrid search gathers many candidates, then a cross-encoder reranker picks the few for the prompt.
9. Use graphs only when relationships surface otherwise-missed passages; use agentic retrieval loops when each search depends on the last, with caps.
10. In production, track source IDs and content hashes for updates and deletes, filter by the user's groups at query time, and use evals to find failures.

Planted misconceptions:

- **M1** (idea 8): "With a reranker, I should just rerank the top five hits." A reranker only reorders what it gets, so retrieve more candidates than you keep.
- **M2** (idea 2): "RAG grounds the model with citations, so it basically eliminates hallucinations." It doesn't; citations help auditing but don't ensure a correct reading.

### Agentic System Design › Agents and Harnesses

Key ideas:

1. The model only emits structured tool requests; the harness implements and runs each tool and returns results.
2. MCP lets a harness discover and call tools on external servers through one standard protocol.
3. The agent loop calls the model, runs requested tools and appends results until a final answer.
4. The model is stateless between calls; memory comes from the harness resending the conversation, including linked tool requests and results.
5. The harness stops the loop via the model's done signal plus turn, time or cost limits: soft wrap-up, then hard stop.
6. The harness enforces authorization: per-action permission checks, sandboxes, and targeted human approval.
7. Persisting each completed exchange and detecting abandoned tasks lets another worker resume a crashed or paused run.
8. Keep full history in durable storage but send a curated working context (summaries, references to large results, subagents).
9. Prompt caching rewards a stable prefix; compaction breaks it, so it pays off only when many turns remain.
10. Verify success independently of the model's claim, with tests and evals over saved tasks that judge outcomes, not exact transcripts.

Planted misconceptions:

- **M1** (idea 6): "Telling the model to only edit files in the repo and stop after two minutes is enough to keep it in bounds." Instructions guide; the application must enforce limits.
- **M2** (idea 9): "Summarizing older messages always saves money." Compaction breaks the cached prefix and can make the next turn cost more.

### Agentic System Design › Evals

Key ideas:

1. Because AI systems are non-deterministic and agents act in many steps, evals judge whether behavior meets success criteria, not one exact output.
2. Public benchmarks only shortlist models; evaluate candidates on your own requests, policies and tools.
3. Define success for the whole task with end-to-end evals first, then use component evals to diagnose failures.
4. Set targets across quality, safety, communication, latency and cost; some failures block release regardless of the overall score.
5. Precision is how much of what was retrieved is relevant; recall is how much relevant material was found; which matters depends on mistake costs.
6. Build a small, human-reviewed eval set with common, tricky and refusal cases, and hold out cases to detect overfitting.
7. Grade with code wherever possible (actions and resulting state); keep LLM judges for checks that need interpretation.
8. LLM judges need evidence, explicit pass/fail criteria per check, and validation against human-reviewed examples.
9. Compare versions on identical cases and environments with repeated runs; choose pass@k or pass^k by whether users get one attempt.
10. In production, use shadow mode, A/B tests, feedback and random sampling, and feed confirmed failures back into the offline set.

Planted misconceptions:

- **M1** (idea 9): "It gets the refund case right 80% of the time, so pass@k is the metric to report." Each customer gets one answer, so pass^k applies; three in a row succeed only about half the time.
- **M2** (idea 6): "I'll have an LLM generate a few hundred cases; a bigger eval set is always more trustworthy." Unchecked generated cases can carry wrong expected answers; a smaller reviewed set is better.

### AI Engineering › Ch. 2 Understanding Foundation Models

Key ideas:

1. A model mirrors its training data, so English-heavy web data gives weaker, slower and costlier results for under-represented languages and domains.
2. Transformers replaced RNN seq2seq with attention over all prior tokens and parallel input processing; output stays sequential (prefill vs decode).
3. Attention scores previous tokens by query-key dot products and blends their values; storing keys and values per token makes long contexts costly.
4. Scale is signaled by parameters, training tokens and training FLOPs; mixture-of-experts activates only some parameters, so the total can mislead about cost.
5. For a fixed compute budget, Chinchilla scaling suggests about 20 training tokens per parameter, though inference cost may favor smaller models.
6. Post-training: supervised finetuning on demonstrations, then preference finetuning (RLHF with a reward model, or DPO).
7. Logits become probabilities via softmax; temperature, top-k and top-p reshape or restrict sampling, trading creativity for predictability.
8. Generating several candidates and picking by average logprob, reward model, heuristics or majority vote improves quality at extra cost.
9. Structured outputs come from prompting, post-processing, test-time compute, constrained sampling or finetuning (most general and reliable).
10. Probabilistic sampling causes inconsistency and hallucination; hallucination may come from self-delusion or from SFT on knowledge the model lacks.

Planted misconceptions:

- **M1** (idea 10): "With temperature 0 and a fixed seed, I always get the same output." Hardware differences can still change outputs.
- **M2** (idea 1): "More training data always gives a better model, regardless of quality." More data costs compute without guaranteeing gains; a small model on high-quality data can beat larger ones.

### AI Engineering › Ch. 5 Prompt Engineering

Key ideas:

1. Prompting adapts a model without changing weights; exhaust it before finetuning, but run prompt experiments with ML-level rigor.
2. In-context learning learns from examples in the prompt; stronger models gain less from few-shot, except in domain-specific cases.
3. System and user prompts are concatenated via a model-specific chat template; template mistakes fail silently, and system-prompt gains come from position or post-training.
4. Models use information at the start and end of a prompt better than the middle, which needle-in-a-haystack tests measure.
5. Good prompts are explicit: unambiguous task, persona, examples, output format and end markers, and enough context to reduce hallucination.
6. Splitting a complex task into chained prompts helps quality, monitoring, debugging and parallelism, at a possible latency cost.
7. Chain-of-thought and self-critique give the model room to reason, improving accuracy but adding latency and cost.
8. Prompt tools can hide many API calls and bugs, so inspect their prompts; keep prompts out of code and version them, ideally in a catalog.
9. Main attacks: prompt extraction, jailbreaking and prompt injection (including indirect injection via tools), and information extraction.
10. Defend at model, prompt and system levels (instruction hierarchy, isolation, human approval, guardrails) and track both violation and false refusal rates.

Planted misconceptions:

- **M1** (idea 3): "Rules in the system prompt go through a separate, privileged channel, so a user message can't override them." Both are merged into one input; any advantage is position or post-training.
- **M2** (idea 10): "The only number that matters is driving attack success to zero." A system that refuses everything has zero violations and is useless; track false refusals too.

### AI Engineering › Ch. 6 RAG and Agents

Key ideas:

1. RAG builds query-specific context by retrieving external information for a generator; quality depends mostly on the retriever.
2. Longer context windows won't remove the need for RAG: data outgrows windows, and models use long contexts inefficiently and expensively.
3. Term-based retrieval (TF-IDF, BM25) is fast, cheap and a strong baseline; embedding retrieval captures meaning and can surpass it, at higher cost.
4. Production systems combine retrievers: sequentially (cheap retrieval, then reranking) or in parallel merged with reciprocal rank fusion.
5. Retrieval improves through chunking choices, reranking, rewriting ambiguous queries, and enriching chunks with metadata or context.
6. Evaluate RAG per component and end to end: retrieval precision and recall, embedding quality, final output quality.
7. An agent is defined by its environment and the actions its tools allow; tools add knowledge, extend capabilities or perform risky writes.
8. Separating planning from execution, validating plans and reflecting on outcomes (ReAct, Reflexion) avoids waste and improves success.
9. Multi-step agents compound per-step errors, so evaluate planning failures, tool failures and efficiency separately.
10. Memory has three tiers (internal knowledge, short-term context, long-term external storage), with policies for what goes where.

Planted misconceptions:

- **M1** (idea 2): "With million-token windows, RAG is obsolete; just put all the data in the prompt." Data outgrows windows, and long contexts are used poorly and cost more.
- **M2** (idea 3): "Embedding search is strictly better than BM25, so keyword retrieval is obsolete." Term-based retrieval is cheaper, a strong baseline and better at exact keywords such as error codes.
