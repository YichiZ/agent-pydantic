# Tutor App — User-Managed Projects & Knowledge Base Design Doc

**Author:** Product & Systems Architecture Design
**Target Repo:** `YichiZ/agent-pydantic` (`agents/tutor`, `web/tutor`, `supabase/functions`)
**Date:** December 19, 2026
**Revision:** 4 — Yichi's decisions of December 19 (L6–L12): Hello Interview only for new users, existing users keep both
projects, one shared index per unique file, Supabase Free limits, Chats-first navigation, a dedicated quiz mode,
recoverable starter content, success metrics and release steps.
**Status:** Draft for Review (Design Only — No Implementation Yet)

### What changed since revision 3

- **Starter content:** New accounts get only **Agentic System Design** (Hello Interview, which is free to read).
  *AI Engineering* is no longer seeded for new users. Existing users get their own copies of both of today's projects.
- **Shared index replaces templates and versions:** every unique file (PDF bytes or link snapshot) is indexed once and
  shared by every source that points at it. The one exception is the Hello Interview starter, which every user gets as
  a real copy. This replaces `template_*` tables, `active_version`, the `source_chunks`
  `UNION` view and the `downloadable` flag/trigger/view.
- **Starter files are no longer in Supabase Storage**, so there is nothing to leak (L1 now holds by construction).
- **Three user limits** (§4.5.1), sized for the Supabase Free plan: 100 messages a month, 2 new projects a month,
  and 25 MB of knowledge base size (the database size of everything the user added). Plus safety limits and
  site-wide backstops. Every limit has one value, one counter, one error shape and one UI pattern.
- **Navigation:** **Chats** is first and the default page; **Knowledge Base** second.
- **Quiz mode:** no follow-up chips while a quiz question is open; instead the question gets its own look and three
  buttons: **I don't know**, **Hint**, **End quiz**.
- **Recoverable deletes** for starter content (hidden, not deleted, so quiz history survives).
- **Fixes to revision 3:** Hello Interview has 11 lessons, not 38; Hello Interview is free, not paywalled; "Added by
  you" sits at the top; duplicate Minimize removed; "Re-index all" removed (§3.3); no HNSW in v1.
- **Learn mode (L13):** pick a chapter in the sidebar and the tutor teaches it Socratically, asking questions until
  you reach mastery, with a saved skill map (§3.7, §5.9).
- **Inactive accounts (L14):** every user's last activity is recorded; a free account with no activity for 45 days
  is *stale* and is deleted (premium accounts and `test@example.com` never are) (§4.7).
- **New sections:** success metrics (§8) and release steps (§9).

---

## 0. Locked Product Decisions

| # | Decision | What it means in this design |
|---|---|---|
| **L1** | **Starter content is not downloadable.** | Starter rows have no file in Supabase Storage at all (`storage_path IS NULL`), so no download or signed URL is possible. Only user-uploaded PDFs and user-added link snapshots can be downloaded. Starter lessons do show **Open lesson ↗** (the public Hello Interview page). |
| **L2** | **Hello Interview = one Knowledge Base row per lesson.** | 11 lesson rows, in course order. Each lesson has its own shared index. |
| **L3** | **SaaS shell layout.** | Collapsible left sidebar + center pane + docked chat (refined by L4). |
| **L4** | **Hybrid Chats page + minimizable docked chat.** | **Chats** is the first nav item and the default page. On Knowledge Base, Plan and Settings, a docked chat shares the same `activeChatId`; it hides on the Chats page. |
| **L5** | **Starter prompts + 3 follow-up chips.** | Empty chat: 3 general + 2 project-specific prompts. After each assistant reply: up to 3 chips, **except while a quiz question is open** (L9). |
| **L6** | **New users get only Agentic System Design.** | Seeded on first load as a **real copy** for each user (their own lesson rows and their own copy of the indexed passages). *AI Engineering* is not offered to new users. |
| **L7** | **Existing users get their own copies of today's shared projects.** | Migration gives every existing user their own *Agentic System Design* and *AI Engineering* projects, moves their chats and quiz history into them. Hello Interview passages are copied per user (L6); *AI Engineering* points at the shared index (L8). |
| **L8** | **One shared index per unique file.** | Content is indexed once per SHA-256 of its bytes and shared by every source that points at it, across users and projects: *AI Engineering* for existing users, and identical user uploads. Each user still gets their own source rows. **Exception:** Hello Interview starter lessons are copied per user (L6). |
| **L9** | **Quiz mode.** | While a quiz question is open: the question has a quiz look, the input reads "Type your answer…", and the buttons **I don't know**, **Hint**, **End quiz** replace the follow-up chips. |
| **L10** | **Free-plan limits: three for users.** | 100 messages a month (Chats and Learn; quiz buttons free) and 2 new projects a month, both resetting on the 1st (UTC); 25 MB **knowledge base size** per user, measured as the database size of the passages from the user's own PDFs and links (starter content free). No separate limits on links, sources or passages. Uploads pause for everyone at 95% of Supabase Free storage or database. Full table in §4.5.1. |
| **L11** | **Recoverable starter content.** | Deleting a starter lesson hides it (quiz history kept); **Restore starter lessons** brings it back. A deleted starter project can be re-added from **New project → Start from Agentic System Design**. |
| **L12** | **No Storage keys on Daytona.** | The `tutor-index` Edge Function mints short-lived signed URLs for the user's own files; Daytona fetches and uploads through them. Link text extraction uses `trafilatura` only (no Jina). |
| **L13** | **Learn mode (Socratic mastery).** | A **Learn** page lists the project's chapters (a Hello Interview lesson, a PDF chapter, a link) with a mastery bar each. Picking one starts or resumes a learning session: diagnostic questions, a skill map of 4–10 subskills at levels 0–5, one question at a time until every subskill reaches 4/5, then a final check. Based on the `socratic-tutor` skill. |
| **L14** | **Stale accounts are deleted after 45 days.** | `tutor.users.last_active_at` is updated on sign-in and on every activity. After 45 days without activity an account is **stale** and is **deleted** (account, projects, chats, files, private indexes) to save space. Applies to **free** accounts only: **premium** accounts and accounts marked `never_delete` (`test@example.com`) are never deleted. (§4.7) |

---

## 1. Executive Summary

### Product Goal

**Help someone master a subject as fast as possible, keep them engaged while they do, and take them deep enough that
they can explain it to someone else.**

Every feature in this doc should serve at least one of these three, and each has a measure (§8):

| Goal | What it means | Features that serve it | How we know |
|---|---|---|---|
| **Fast** | The shortest path from "never heard of it" to "I get it": no time on what the learner already knows, no wandering. | Diagnostic that skips known material and starts at the weakest subskill (§3.7); one question at a time; starter prompts so nobody faces a blank box; Chats as the first page. | Messages and minutes to mastery per chapter |
| **Engaged** | The learner keeps coming back and keeps answering instead of drifting off. | Visible progress (skill map, chapter bars, ✓ Mastered); follow-up chips; quiz mode with low-pressure **I don't know** / **Hint**; sessions that resume where they stopped; spaced review on return. | 7-day return rate; Learn sessions resumed; quiz questions answered rather than abandoned |
| **Deep** | Understanding, not recognition: the learner can apply the idea, defend it, and teach it. | Socratic questions (predict, explain why, find the flaw, apply to a new case); strict levels earned across several checks; level 5 = "can teach it"; a **teach-back** in every final check; answers grounded in cited sources. | Teach-back pass rate; final-check pass rate; spaced-review pass rate a week later |

When these pull against each other, **depth wins over speed**: a chapter is not "mastered" until the learner can explain
it, even if that takes more questions. Speed comes from not re-teaching what they already know, not from lowering the bar.

### Problem Statement
Projects and knowledge bases in the Tutor app are global and managed from the CLI:
- `tutor.projects` has no `user_id`; every signed-in user sees the same list (`db.py:26`, `projects_read USING (true)`).
- Users cannot create projects, upload PDFs, add links, see what is in a project, or trigger indexing from the web.
- Ingestion needs local CLI commands with direct Postgres access.

### Goals
1. **Per-user projects:** create, rename, delete, switch.
2. **Instant start:** a new user lands on **Chats** in their own *Agentic System Design* project with starter prompts.
3. **Knowledge Base view:** see every lesson and file in a project; download what you uploaded.
4. **Add content:** several PDFs and several links in one go; automatic indexing; retry on failure.
5. **Cheap to run on Supabase Free:** identical content is indexed and stored once (L8); per-user limits (L10).
6. **Better study loop** (toward the Product Goal above): project starter prompts, follow-up chips, a clear quiz mode, and Socratic mastery of one
   chapter at a time (L5, L9, L13).
7. **Measurable:** every release is judged on the metrics in §8.

### Non-Goals (v1)
- Paid plans or billing. (Future idea: about **$10/month** for heavy users with higher limits; see §10.)
- Resumable/chunked uploads or automatic upload retries.
- Sharing projects between users or team workspaces.
- Downloading starter content (L1).
- The **Plan** feature (shown as "Coming soon").
- Logged-in or JavaScript-only web pages, recursive crawling, OCR for scanned PDFs.
- A vector (HNSW) index: each search covers one project's indexes, which an exact scan handles (§4.3).

---

## 2. Current Codebase Analysis

### 2.1 Existing Architecture

| Layer | Key Files | Current Behavior |
|---|---|---|
| **Database** | `agents/tutor/db.py`, `functions.sql` | Schema `tutor`: `projects`, `sources`, `chunks`, `chats`, `attempts`, `usage`. Browser uses PostgREST + RLS; the agent uses `SECURITY DEFINER` RPCs as role `tutor_agent`. |
| **Search** | `agents/tutor/store.py` | `store.local` (psycopg, CLI/tests) and `store.rest` (PostgREST, deployed). Hybrid pgvector + full-text with RRF (`k=60`). |
| **Ingestion** | `ingest.py`, `web.py`, `capture.py` | CLI only. PDFs split by bookmarks (`ingest.py:222` raises `PDF has no bookmarks`), 500-token chunks with 50 overlap, `text-embedding-3-small`. Web captures are Markdown with `title`, `url`, `captured_at` front matter; all pages of a capture are one source. |
| **Agent** | `agents/tutor/agent.py` | Tools `search_sources`, `start_quiz`, `record_grade`. Quizzes ask one question at a time; `record_grade` saves the grade. |
| **Server** | `server.py`, `deploy/daytona.py` | FastAPI `POST /turn` (returns `{"reply", "chat_id"}`), `GET /health`, in a Daytona sandbox with only port 443 outbound. |
| **Edge Functions** | `supabase/functions/_shared/agent.ts`, `tutor-turn`, `tutor-wake` | Verify the user's JWT, wake Daytona, proxy with `X-Tutor-Secret` and the verified `user_id`. |
| **Frontend** | `web/tutor/src/pages/Dashboard.tsx`, `ChatList.tsx`, `ChatPane.tsx`, `lib/answer.ts` | Header project `<Select>`, left chat list, chat pane. `ChatPane.tsx:67` holds 3 generic `STARTERS`. `answer.ts:25` spots quiz **grades** by a leading bold score; nothing marks an open quiz question. |
| **Limits today** | `db.py:54` `usage (day, turns)` | One site-wide daily turn counter. No per-user limits. |

### 2.2 Gaps

1. **No ownership:** `projects.name` is globally `UNIQUE`; `authenticated` can only `SELECT` projects and has no access to `sources`/`chunks`.
2. **Daytona is HTTPS-only:** server-side indexing must write through PostgREST RPCs, not `ingest.py`'s psycopg transaction.
3. **PDFs without bookmarks fail.**
4. **No source status, storage path, or error tracking.**
5. **No file storage:** originals live on the owner's disk.
6. **Hello Interview is one source** with 11 lessons as `section_key`s.
7. **No quiz state:** the UI cannot tell that a quiz question is waiting for an answer.
8. **No per-user limits** and Supabase Free is small: 1 GB file storage and 500 MB database for the whole project, 50 MB max file size.

---

## 3. Product & UX Design

### 3.1 Core User Flows

#### Flow A: New user
1. User signs up and lands on `/app`.
2. The shell calls `ensure_starter_projects()` once (§4.6). It creates the user's **Agentic System Design** project with 11 lesson rows and the user's own copy of their passages (~200 passages, copied in SQL, no re-embedding). No files are copied.
3. The app opens **Chats** with a new empty chat showing 3 general + 2 project-specific starter prompts.
4. The user can open **Knowledge Base** to see the 11 lessons ("Starter" label, **Open lesson ↗**, no download).

#### Flow B: Existing user (after migration, L7)
- They find their own **Agentic System Design** and **AI Engineering** projects, with all their earlier chats and quiz history in them. Nothing else changes for them.

#### Flow C: Projects
- **Project switcher** at the top of the left sidebar: list of the user's projects, **+ New project**, and a `⋯` menu per project (*Rename*, *Delete*).
- **New project dialog:** name (1–80 chars, unique per user, case-insensitive), optional PDFs/links, or **Start from Agentic System Design** (re-adds the starter project if the user deleted it; does not count toward the monthly limit; at most one copy at a time).
- **Limit:** 2 new projects per calendar month (UTC). The dialog shows "1 of 2 new projects left this month". Deleting a project does not give the slot back.
- **Delete project:** confirmation shows counts ("Deletes 4 chats, 13 sources and quiz history"). Deletes the user's own files from Storage. Shared indexes are removed only when nothing else uses them (§5.5).

### 3.2 Shell Layout

One chat state per project (`activeChatId`, thread list, latest suggestions, quiz state) is shared by the Chats page and the docked chat.

#### 3.2.1 Desktop — Chats page (default; docked chat hidden)

```text
┌──────────────────────┬──────────────────────────┬──────────────────────────────────────────────┐
│ ◧ Tutor         «    │ Chats                 +  │ What is ReAct?                          …    │
│                      │──────────────────────────│──────────────────────────────────────────────│
│ [ Agentic System   ▾]│ What is ReAct?        …  │  You: How does tool use differ from planning?│
│                      │ 2 hours ago              │                                              │
│ ▤ Chats          ●   │ Quiz: Tool Use        …  │  Tutor: Tool use lets the agent call         │
│ ▦ Learn              │ Yesterday                │  functions…   [Tool Use › … ] ↗              │
│ ▣ Knowledge Base     │                          │                                              │
│ ▥ Plan    Coming soon│                          │                                              │
│                      │                          │  [Quiz me on tool use]                       │
│                      │                          │  [Compare with planning]                     │
│                      │                          │  [Go deeper: tool errors]                    │
│──────────────────────│                          │──────────────────────────────────────────────│
│ ⚙ Settings           │                          │  Ask anything…                           ➤   │
│ ◉ Profile            │                          │  87 of 100 messages left this month          │
└──────────────────────┴──────────────────────────┴──────────────────────────────────────────────┘
```

#### 3.2.2 Desktop — Knowledge Base with docked chat

```text
┌──────────────────────┬──────────────────────────────────────────────┬─────────────────────────────────┐
│ ◧ Tutor         «    │ Knowledge Base                               │ What is ReAct? ▾   +  …  ↗  ─   │
│                      │                                              │─────────────────────────────────│
│ [ Agentic System   ▾]│ Agentic System Design · 11 lessons · 2 added │  Tutor: Tool use lets the       │
│                      │ 12.4 of 25 MB used                           │  agent call functions…          │
│ ▤ Chats              │ [🔍 Filter…]  [+ Add Sources]                │                                 │
│ ▦ Learn              │                                              │                                 │
│ ▣ Knowledge Base     │ ▾ Added by you                        (2)   │                                 │
│ ▥ Plan    Coming soon│                                              │                                 │
│                      │   📄 My notes.pdf        Ready · 41 passages │                                 │
│                      │        2.1 MB            ⬇  🗑               │                                 │
│                      │   🔗 Lilian Weng · Agents  Ready · 12 passages│                                │
│                      │        lilianweng.github.io  ↗ ⬇ ⟳ 🗑        │                                 │
│                      │ ▾ Agentic System Design · Starter     (11)  │                                 │
│                      │   🔗 Introduction                 ↗  🗑      │─────────────────────────────────│
│ ⚙ Settings           │   🔗 Tool Use                     ↗  🗑      │  Ask anything…              ➤   │
│ ◉ Profile            │   …  [Restore starter lessons] (if any hidden)│                                │
└──────────────────────┴──────────────────────────────────────────────┴─────────────────────────────────┘
```

- **Minimize `─`** collapses the docked chat to a bottom-right pill with the thread title; a dot shows when a reply arrived while minimized. Minimize is only in the header, not also in `…`.
- **Expand `↗`** opens `/app/chats/:chatId` on the same thread, carrying the draft.
- **Resizable** 320–560 px; width and minimized state remembered.

#### 3.2.3 Left sidebar
- Brand + collapse toggle (icon rail ~56 px, remembered).
- Project switcher (Flow C).
- Nav: **Chats** (default), **Learn** (§3.7), **Knowledge Base**, **Plan** ("Coming soon").
- Footer: **Settings** (email, docked-chat preferences, **usage**: messages this month, knowledge base size, new projects this month) and **Profile** (email, sign out).

#### 3.2.4 Tablet and phone
- **Tablet (768–1023 px):** icon rail by default; docked chat becomes a right drawer opened by a **Chat** button.
- **Phone (< 768 px):** `☰` opens the left drawer (project switcher, Chats, Learn, Knowledge Base, Plan, Settings, Profile). On Learn, the chapter list is a drawer and the skill map collapses to one line above the input. On Knowledge Base a `💬` button opens the chat as a full-screen sheet. On Chats, a threads button opens the thread list as a drawer.

#### 3.2.5 Routing
- `/app` → Chats of the last project used (first project for new users).
- `/app/chats`, `/app/chats/:chatId`, `/app/learn`, `/app/learn/:sessionId`, `/app/kb`, `/app/plan`, `/app/settings`.
- The docked chat is hidden on Learn as well as on Chats (both are full-page conversations).
- Project id stays in `localStorage` (`tutor.projectId`). `route.ts` gains prefix matching for `/app/chats/:chatId`.

### 3.3 Knowledge Base Table

Each row is one source: a starter lesson, a starter PDF (*AI Engineering*, existing users only), a user PDF, or a user link.

| Column | Content |
|---|---|
| **Type** | PDF or Link icon. |
| **Name** | Lesson title, file name or page title. Subtitle: size (PDF) or domain. |
| **Status** | `Pending`, `Indexing…`, `Ready · N passages`, `Failed` (reason + Retry). |
| **Last indexed** | Timestamp. |
| **Actions** | Matrix below. |

| Row type | Download | Open original | Retry / Refresh | Delete | Rename |
|---|---|---|---|---|---|
| **Starter lesson** | No | **Open lesson ↗** | No | Hide (restorable) | Yes |
| **Starter PDF** (*AI Engineering*, existing users) | No | — | No | Hide (restorable) | Yes |
| **User PDF** | Yes (signed URL) | — | **Retry** only when failed | Yes | Yes |
| **User link** | Yes (`snapshot.md`) | **Open URL ↗** | **Refresh** (re-fetch the page) | Yes | Yes |

- **Groups:** "Added by you" at the top (newest first), then the starter group in course order. No module grouping in v1: 11 lessons fit on one screen.
- **Filter box:** by name and domain, client-side.
- **Restore starter lessons:** shown at the end of the starter group when any are hidden. Restores them with their quiz history.
- **No "Re-index all":** a PDF's content never changes, so re-indexing it gives the same result. Links have per-row **Refresh**.
- **Header:** totals and knowledge base size ("12.4 of 25 MB used").

### 3.4 Adding PDFs and Links

**+ Add Sources** opens one dialog:
1. **PDFs:** drop zone + multi-file picker. Checks before upload, against the limits in §4.5.1: PDF type, file size,
   file size, and whether the user has any knowledge base space left (the exact size is known only once the file is
   read, §4.5.1). The message names the limit that was hit.
2. **Links:** one URL per line, `http(s)` only, deduplicated. A link's size is only known after it is fetched, so
   it is checked against storage when its snapshot is saved (§4.5.1).
3. **Add & Index:**
   1. Insert `sources` rows (`status = 'pending'`, declared `byte_size`). The insert policy enforces the limits (§4.5).
   2. Upload each PDF to `kb-files/{uid}/{project_id}/{source_id}/original.pdf` (concurrency 3, single request, no retries). The Storage policy allows an upload only to a path that matches one of the user's pending sources.
   3. Call `tutor-index` with the new source ids.
   4. The dialog can close at once; the Knowledge Base polls every 3 s while anything is pending or indexing.
- **Same file twice in one project:** the second row fails with "Already in this project as *My notes.pdf*".
- **Upload failure:** inline error and a **Try again** button on that file. The pending row is removed.

### 3.5 Edge Cases
- **Chatting while indexing:** allowed. If the project has nothing searchable yet, the chat shows "Your sources are still indexing" or "Add a PDF or link in Knowledge Base".
- **Duplicate names in a project:** auto-suffix (`paper (2).pdf`), since the agent picks sources by name.
- **Failed indexing:** red `Failed` badge with a short reason ("No selectable text found (this PDF may be a scanned image)", "The page returned HTTP 403", "Page needs JavaScript or a login") and **Retry**.
- **Knowledge base full:** a PDF or link fails after it is read and before any embedding, with "This is too big for
  the space you have left (3.1 of 25 MB). Remove a source to make room." A refused PDF's uploaded file is deleted.
- **Message limit reached:** the composer is replaced by "You've used your 100 messages this month. They reset on {date}." Starter prompts and chips are hidden.

### 3.6 Starter Prompts, Follow-Up Chips and Quiz Mode

#### 3.6.1 Empty chat
The 3 general `STARTERS` from `ChatPane.tsx` plus 2 project-specific prompts from `tutor.projects.starter_prompts`, under a small "For this project" label. A project with nothing indexed shows only the 3 general ones.

#### 3.6.2 Follow-up chips (reply mode `answer` or `quiz_grade`)
- Up to 3 chips under the **latest** assistant reply, only when no turn is in flight.
- Plain text buttons, ≤ 80 characters; clicking sends the text.
- Saved on the chat (`latest_suggestions`) so they survive reloads and appear the same on both chat surfaces.
- After a graded answer, chips suggest the next step (e.g. "Next question", "Explain what I missed").

#### 3.6.3 Quiz mode (reply mode `quiz_question`)
While a quiz question is open (`chats.quiz_open`, §5.8):

```text
┌──────────────────────────────────────────────────┐
│ ▌ QUIZ · Tool Use › Error handling               │
│ ▌ What should an agent do when a tool call       │
│ ▌ returns an error it can't recover from?        │
│                                                  │
│   [ I don't know ]  [ Hint ]  [ End quiz ]       │
│──────────────────────────────────────────────────│
│  Type your answer…                           ➤   │
└──────────────────────────────────────────────────┘
```

- The question gets an accent border and a "Quiz · {section}" label. No follow-up chips.
- The input placeholder is **"Type your answer…"**.
- **I don't know** sends "I don't know". The agent explains the answer with a citation and records a 0 grade. The quiz question closes.
- **Hint** sends "Give me a hint". The agent gives a hint without the answer. The question stays open.
- **End quiz** closes the quiz without grading (§5.8). Normal chips come back from the next reply.
- Follow-up questions typed mid-quiz keep the quiz open, so the buttons stay until the question is answered or the quiz ends.
- The quiz buttons don't count toward the monthly message limit. To keep that from being abused, they only work while
  a question is open, and **Hint** works once per question.

### 3.7 Learn Mode: Socratic Mastery of One Chapter (L13)

Based on the `socratic-tutor` skill: the tutor teaches mainly by asking questions that make the learner reason,
predict and explain, and keeps going until every part of the chapter is mastered.

#### 3.7.1 Layout (`/app/learn`)

```text
┌──────────────────────┬───────────────────────────────┬──────────────────────────────────────────────┐
│ ◧ Tutor         «    │ Learn                         │ LLM Fundamentals            Diagnostic · 2/4 │
│                      │───────────────────────────────│──────────────────────────────────────────────│
│ [ Agentic System   ▾]│ Agentic System Design         │ Skill map                overall ██████░░ 58%│
│                      │  ✓ Introduction          5/5  │  Tokens and context      ████░  4/5 ✓        │
│ ▤ Chats              │  ▸ LLM Fundamentals  ██░  58% │  Sampling                ███░░  3/5 ← focus  │
│ ▦ Learn          ●   │    Context Engineering   –    │  Prompting               █░░░░  1/5          │
│ ▣ Knowledge Base     │    RAG                   –    │──────────────────────────────────────────────│
│ ▥ Plan    Coming soon│    Agents and Harnesses  –    │ Tutor: You set temperature to 0 and still    │
│                      │    Evals                 –    │ get two different answers to the same        │
│                      │    …                          │ prompt. What could explain that?             │
│                      │ Added by you                  │                                              │
│                      │    My notes.pdf › Ch. 2  –    │ [I don't know] [Hint] [Just tell me] [⋯]     │
│──────────────────────│                               │──────────────────────────────────────────────│
│ ⚙ Settings           │                               │  Type your answer…                       ➤   │
│ ◉ Profile            │                               │                                              │
└──────────────────────┴───────────────────────────────┴──────────────────────────────────────────────┘
```

- **Chapter list** (middle column): the project's chapters, grouped by source. A chapter is a Hello Interview lesson
  (e.g. *LLM Fundamentals*), a top-level chapter of a PDF (e.g. *AI Engineering › 6. RAG and Agents*), or a user link.
  Each shows `–` (not started), a progress bar (in progress) or `✓` (mastered). Hidden starter lessons are not listed.
- **Skill map** (top of the conversation): the chapter's 4–10 subskills, each at level 0–5:
  0 unaware · 1 heard of it · 2 can follow along · 3 can do with help · 4 can do on their own · 5 can teach it.
  Rendered as UI bars (not ASCII), updated live, collapsible to one line.
- **Phase label:** *Diagnostic · 2/4*, *Learning*, *Final check*, *Mastered*.
- **Buttons under each question:** **I don't know**, **Hint**, **Just tell me** (explains this question only, then
  re-tests it from another angle), and `⋯` with **Harder**, **Easier**, **Start over**.
- **No follow-up chips** in Learn: every tutor turn ends with a question (or the final summary).
- The docked chat is hidden on Learn. Learn sessions don't appear in the Chats thread list.

#### 3.7.2 Session flow

1. **Pick a chapter.** First time: choose a goal, **Solid (4/5)** (default) or **Full mastery (5/5)**. Returning:
   the session resumes where it stopped; no "save state" step is needed.
2. **Subskills:** the tutor splits the chapter into 4–10 subskills drawn from its sections.
3. **Diagnostic:** 3–5 questions from easy to hard, one at a time, no teaching. Then the starting skill map is shown,
   with a suggested place to start (the learner can pick another subskill).
4. **Learning loop**, per subskill:
   - One question per turn; nothing after the question.
   - Questions make the learner predict, explain why, spot the flaw in a plausible wrong claim, apply an idea to a new
     case, or connect two ideas.
   - A wrong answer gets a narrower question that exposes the contradiction, not the answer. A direct explanation comes
     only after 2–3 failed attempts, followed by a re-test from a different angle.
   - Right answers are sometimes challenged ("are you sure? what about…").
   - Short explanations only for material the learner couldn't work out themselves, always cited from the chapter.
   - Earlier subskills are re-tested without warning (spaced review); a failed review lowers the level.
5. **Final check:** a mixed set with at least one question per subskill, one question that combines them, and a
   **teach-back**: "Explain this chapter to a teammate who hasn't read it, in a few sentences." The tutor plays that
   teammate and asks one or two naive follow-up questions. Pass → **Mastered**, with a short summary of the weakest
   areas. Fail → back to the loop on the subskills the explanation got wrong or left out.
6. **Coming back later:** if the learner returns to a chapter after a day or more, the first question re-tests a
   subskill at level 4 or higher.

#### 3.7.3 Strict levels
- A level goes up only after **2 or more separate correct checks**, at least one **without a prompt or hint** and not
  right after the tutor gave the answer.
- Vague or partly correct answers don't count.
- Level 5 needs an edge case or adversarial question handled **and** a clear explanation in the learner's own words.
- No flattery: "Not quite — why would X happen if Y were true?" rather than "Great try!".

The server enforces the level rules (§5.9), not just the prompt.

---

## 4. Architecture & Data Model

### 4.1 Overview

```mermaid
flowchart LR
    subgraph Browser["Web App (Amplify)"]
        UI["React shell: Chats · Knowledge Base · Plan · Settings"]
    end
    subgraph Supabase["Supabase (Free plan)"]
        Auth[Auth JWT]
        PG[(Postgres schema tutor:<br/>projects, sources, indexes, index_chunks,<br/>starter_*, chats, attempts, turn_log)]
        PostgREST[PostgREST<br/>RLS for authenticated<br/>RPC for tutor_agent]
        Storage[(Storage bucket kb-files<br/>user folders only)]
        EF[Edge Functions<br/>tutor-turn, tutor-wake, tutor-index]
    end
    subgraph Sandbox["Daytona (443 only, no Storage keys)"]
        API[FastAPI /turn, /index, /health]
        BG[Background indexing]
    end
    UI -- "CRUD (RLS)" --> PostgREST --> PG
    UI -- "Upload to own folder, signed download" --> Storage
    UI -- "Chat, index" --> EF
    EF -- "JWT verified, wake,<br/>signed URLs for own files" --> API
    API -- "RPC as tutor_agent" --> PostgREST
    API --> BG
    BG -- "GET/PUT via signed URLs only" --> Storage
    BG -- "Fetch public pages (trafilatura)" --> Web[Public web]
    BG -- "Embed" --> OpenAI[OpenAI embeddings]
    API -- "Chat, quiz, suggestions" --> LLM[Chat model]
```

### 4.2 Schema (`schema tutor`)

#### A. Shared indexes (L8)

```sql
-- One index per unique content. Shared by every source that points at it.
CREATE TABLE tutor.indexes (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid REFERENCES auth.users ON DELETE CASCADE,  -- NULL = shared; set = a user's private copy (Hello Interview)
  sha256 text NOT NULL,                 -- of the PDF bytes, or of the link snapshot Markdown
  parser_version int NOT NULL,          -- bump when parsing, chunking or the embedding model changes
  kind text NOT NULL CHECK (kind IN ('pdf', 'web')),
  status text NOT NULL DEFAULT 'indexing' CHECK (status IN ('indexing', 'ready', 'failed')),
  error_message text,
  chunk_count int NOT NULL DEFAULT 0,
  db_bytes bigint NOT NULL DEFAULT 0,   -- database size of its passages, set by commit_index; the knowledge base limit
  started_at timestamptz NOT NULL DEFAULT now(),
  ready_at timestamptz
);
-- Only shared indexes are deduplicated; private copies repeat the hash.
CREATE UNIQUE INDEX indexes_shared_hash ON tutor.indexes (sha256, parser_version) WHERE user_id IS NULL;

-- Today's `chunks` table, renamed and keyed by index instead of source.
CREATE TABLE tutor.index_chunks (
  index_id uuid NOT NULL REFERENCES tutor.indexes ON DELETE CASCADE,
  ord int NOT NULL,
  section_key text NOT NULL,
  url text,
  node_path text NOT NULL,
  section_path text NOT NULL,
  chapter text NOT NULL,
  page_start int,
  page_end int,
  text text NOT NULL,
  embedding vector(1536) NOT NULL,
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED,
  PRIMARY KEY (index_id, ord)
);
CREATE INDEX index_chunks_tsv ON tutor.index_chunks USING gin (tsv);
```

- **Why this saves space:** *AI Engineering* (~1,500 passages, ~12 MB with embeddings) is stored once, not once per
  existing user. Two users uploading the same paper share one index and pay for embeddings once.
- **Hello Interview is copied per user** (L6): its 11 lessons are about 360 KB of text, roughly 200 passages, about
  **2 MB of database per user**. Copying is a single `INSERT … SELECT` of passages and embeddings; nothing is
  re-embedded.
- **Why it simplifies:** a re-index or link refresh builds a new index and repoints the source in one update. No version columns, no template tables, no `UNION` view.

#### B. Starter catalog

```sql
CREATE TABLE tutor.starter_projects (
  slug text PRIMARY KEY,                -- 'agentic-system-design', 'ai-engineering'
  name text NOT NULL,
  for_new_users boolean NOT NULL,       -- true only for agentic-system-design (L6)
  copy_per_user boolean NOT NULL,       -- true: each user gets a private copy of the indexes (Hello Interview)
  sort_order int NOT NULL DEFAULT 0,
  starter_prompts jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(starter_prompts) = 'array')
);

CREATE TABLE tutor.starter_sources (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  starter_project text NOT NULL REFERENCES tutor.starter_projects ON DELETE CASCADE,
  name text NOT NULL,                   -- lesson title, or 'AI Engineering'
  kind text NOT NULL CHECK (kind IN ('pdf', 'web')),
  origin text NOT NULL,                 -- lesson URL, or original file name
  collection text,                      -- 'Hello Interview'
  sort_order int NOT NULL DEFAULT 0,    -- course order
  index_id uuid NOT NULL REFERENCES tutor.indexes,
  UNIQUE (starter_project, lower(name))
);
```

Starter files are **not** uploaded to Storage. The owner keeps them locally and builds their indexes with the CLI (`tutor seed-starters`).

#### C. Per-user projects, sources, chats

```sql
ALTER TABLE tutor.projects
  ADD COLUMN user_id uuid NOT NULL REFERENCES auth.users ON DELETE CASCADE,
  ADD COLUMN starter_project text REFERENCES tutor.starter_projects ON DELETE SET NULL,
  ADD COLUMN created_at timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN starter_prompts jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(starter_prompts) = 'array'),
  ADD COLUMN starter_prompts_revision int NOT NULL DEFAULT 0;
ALTER TABLE tutor.projects DROP CONSTRAINT projects_name_key;
CREATE UNIQUE INDEX projects_user_name ON tutor.projects (user_id, lower(name));

ALTER TABLE tutor.sources
  ADD COLUMN user_id uuid NOT NULL REFERENCES auth.users ON DELETE CASCADE,
  ADD COLUMN starter_source_id uuid REFERENCES tutor.starter_sources ON DELETE SET NULL,
  ADD COLUMN collection text,
  ADD COLUMN sort_order int NOT NULL DEFAULT 0,
  ADD COLUMN index_id uuid REFERENCES tutor.indexes,          -- what search uses; NULL until first indexed
  ADD COLUMN pending_index_id uuid REFERENCES tutor.indexes,  -- being built (first index, retry, refresh)
  ADD COLUMN storage_path text,      -- user files only; NULL for starter rows, so they can never be downloaded (L1)
  ADD COLUMN byte_size bigint NOT NULL DEFAULT 0,             -- file size, shown in the table (not the limit)
  ADD COLUMN status text NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending', 'indexing', 'ready', 'failed')),
  ADD COLUMN error_message text,
  ADD COLUMN hidden_at timestamptz,  -- starter rows are hidden, not deleted, so quiz history survives (L11)
  ADD COLUMN created_at timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN indexed_at timestamptz;
-- Existing sources_project_name (project_id, lower(name)) stays.
CREATE UNIQUE INDEX sources_project_index ON tutor.sources (project_id, index_id);  -- same content once per project
CREATE INDEX sources_index ON tutor.sources (index_id);

-- Chips and quiz state for the latest reply (L5, L9)
ALTER TABLE tutor.chats
  ADD COLUMN latest_suggestions jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(latest_suggestions) = 'array'),
  ADD COLUMN suggestions_for_len int,
  ADD COLUMN quiz_open boolean NOT NULL DEFAULT false,
  ADD COLUMN quiz_section text;      -- label for the quiz header, e.g. 'Tool Use › Error handling'

-- Learn mode (L13): one session per user per chapter
CREATE TABLE tutor.learn_sessions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES auth.users ON DELETE CASCADE,
  project_id uuid NOT NULL REFERENCES tutor.projects ON DELETE CASCADE,
  chat_id uuid NOT NULL UNIQUE REFERENCES tutor.chats ON DELETE CASCADE,  -- the conversation
  source_id uuid NOT NULL REFERENCES tutor.sources ON DELETE CASCADE,
  chapter text NOT NULL,             -- PDF chapter; the source name for a lesson or link
  goal_level int NOT NULL DEFAULT 4 CHECK (goal_level IN (4, 5)),
  phase text NOT NULL DEFAULT 'diagnostic'
    CHECK (phase IN ('diagnostic', 'learning', 'final', 'mastered')),
  skill_map jsonb NOT NULL DEFAULT '[]',
    -- [{ "name", "sections": [section_key…], "level", "checks": [{ "ok", "unprompted", "at" }], "notes" }]
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (user_id, source_id, chapter)
);
ALTER TABLE tutor.chats ADD COLUMN kind text NOT NULL DEFAULT 'chat' CHECK (kind IN ('chat', 'learn'));

-- One row per chat turn: metrics only (§8); allowances are counted in usage_log
CREATE TABLE tutor.turn_log (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id uuid NOT NULL REFERENCES auth.users ON DELETE CASCADE,
  chat_id uuid REFERENCES tutor.chats ON DELETE SET NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  via text NOT NULL CHECK (via IN ('typed', 'starter', 'chip', 'quiz_button')),
  mode text CHECK (mode IN ('answer', 'quiz_question', 'quiz_grade')),
  ok boolean NOT NULL DEFAULT false,
  latency_ms int,
  input_tokens int,
  output_tokens int
);
CREATE INDEX turn_log_user_time ON tutor.turn_log (user_id, created_at);

-- Monthly allowances (§4.5.1): one counter for every kind. Rows are never deleted when the thing is deleted,
-- so deleting a project or source never gives an allowance back.
CREATE TABLE tutor.usage_log (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id uuid NOT NULL REFERENCES auth.users ON DELETE CASCADE,
  kind text NOT NULL CHECK (kind IN ('message', 'project')),
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX usage_log_user_kind_time ON tutor.usage_log (user_id, kind, created_at);

-- Every limit's value in one place (changed by the owner; a paid plan later = a second row set)
CREATE TABLE tutor.limits (
  plan text NOT NULL CHECK (plan IN ('free', 'premium')),
  name text NOT NULL,      -- 'messages_per_month', 'projects_per_month', 'kb_bytes'
  value bigint NOT NULL,
  PRIMARY KEY (plan, name)
);   -- premium values are set when pricing is decided (§10)

-- One row per user: seeding gate and activity (L14)
CREATE TABLE tutor.users (
  user_id uuid PRIMARY KEY REFERENCES auth.users ON DELETE CASCADE,
  seeded_at timestamptz NOT NULL DEFAULT now(),
  last_active_at timestamptz NOT NULL DEFAULT now(),
  plan text NOT NULL DEFAULT 'free' CHECK (plan IN ('free', 'premium')),  -- set by billing later, never by the browser
  never_delete boolean NOT NULL DEFAULT false,  -- true for test@example.com; set by the owner, never by the browser
  warned_at timestamptz                          -- deletion warning sent; cleared by touch_activity()
);
CREATE INDEX users_last_active ON tutor.users (last_active_at) WHERE plan = 'free' AND NOT never_delete;
```

`attempts` is unchanged: it keys on `(source_id, section_key)`, and each user has their own source rows.

### 4.3 Search, Citations and Quizzes

- **Searchable sources** of a project: `hidden_at IS NULL AND index_id IS NOT NULL` (a source being refreshed keeps its old `index_id` until the new one is ready).
- `catalog`, `search_candidates`, `mastery`, `quiz_material` and `section_ref` change from `chunks c JOIN sources s ON c.source_id = s.id` to `index_chunks c JOIN sources s ON c.index_id = s.index_id`, filtered to the project, and check `projects.user_id` against the chat's user.
- **No vector index in v1:** each search scans only the project's indexes (found through `index_chunks`' primary key). A large project is a few thousand passages, which an exact scan handles in milliseconds. Add HNSW only if search latency shows a need.
- **Source names:** `Catalog.sources` is a name → id map, so names stay unique per project (existing index).
- **Collection alias:** "quiz me on Hello Interview" matches `collection`, scoping search or quiz to all lessons in it.
- **Citations:** web hits render `[Source › node path](url)`. For lessons, `node_path` already starts with the lesson title, so drop the repeated leading segment: `[Tool Use › Error handling](url)`.

### 4.4 Storage (`kb-files`, private)

```text
kb-files/
└── {user_id}/{project_id}/{source_id}/
        ├── original.pdf     (user PDF)
        └── snapshot.md      (user link snapshot)
```

- Bucket settings: `file_size_limit = 25 MB` (a safety limit; Supabase Free allows up to 50 MB), `allowed_mime_types = {application/pdf, text/markdown}`.
- There is no `templates/` folder (starter files are not in Storage).

```sql
-- Upload only to a path the user has a pending source for (stops uploads that skip the limits)
CREATE POLICY kb_user_insert ON storage.objects FOR INSERT TO authenticated
  WITH CHECK (
    bucket_id = 'kb-files'
    AND (storage.foldername(name))[1] = (SELECT auth.uid()::text)
    AND EXISTS (SELECT 1 FROM tutor.sources s
                WHERE s.storage_path = name AND s.user_id = auth.uid() AND s.status = 'pending')
  );
CREATE POLICY kb_user_select ON storage.objects FOR SELECT TO authenticated
  USING (bucket_id = 'kb-files' AND (storage.foldername(name))[1] = (SELECT auth.uid()::text));
CREATE POLICY kb_user_delete ON storage.objects FOR DELETE TO authenticated
  USING (bucket_id = 'kb-files' AND (storage.foldername(name))[1] = (SELECT auth.uid()::text));
```

- **Downloads:** the browser calls `createSignedUrl(storage_path, 60, { download: name })` with the user's JWT. Starter rows have no `storage_path`, so there is nothing to sign.
- **Daytona (L12):** `tutor-index` verifies the JWT, checks that each source belongs to the user, reads the real object size, and mints a 10-minute signed download URL (PDF) or signed upload URL (`snapshot.md`). Daytona holds no Storage key; it still holds its `tutor_agent` database key and the OpenAI key, as today.

### 4.5 RLS, Grants and Limits

| Table | Browser (`authenticated`) | Notes |
|---|---|---|
| `projects` | `SELECT`, `INSERT (name)`, `UPDATE (name)`, `DELETE` where `user_id = auth.uid()` | Insert goes through `use_allowance('project')` (§4.5.1). Starter seeding and **Start from Agentic System Design** go through `SECURITY DEFINER` functions and do not count. |
| `sources` | `SELECT`, `INSERT`, `UPDATE (name)`, `DELETE` on own rows in own projects | Insert `WITH CHECK`: `status = 'pending'`, `starter_source_id IS NULL`, `index_id IS NULL`, and `within_limits()` (the user has knowledge base space left, §4.5.1). Deleting a starter row goes through `hide_source()` instead (sets `hidden_at`). |
| `indexes`, `index_chunks`, `starter_*` | None | Only `SECURITY DEFINER` functions and `tutor_agent`. |
| `chats` | As today, plus `WITH CHECK` that `project_id` is the user's | Browser can read `latest_suggestions`, `quiz_open`, `quiz_section`; cannot write them. |
| `attempts` | As today | Unchanged. |
| `turn_log` | None | Metrics only (§8). Written by the server. |
| `usage_log`, `limits` | None; read through `tutor.my_usage()` | Written only by `use_allowance()`. |

#### 4.5.1 Limits (L10): the standard set

Every limit belongs to one of five kinds. Each kind has one counting rule, one place it is checked, and one way it is
shown, so adding or changing a limit is a row in `tutor.limits`, not new code.

| Kind | Limit | Free value | Counts | Doesn't count |
|---|---|---|---|---|
| **Monthly allowance** (per user, resets 00:00 UTC on the 1st) | Messages | 100 | Every answered turn in Chats or Learn, including chips, starters, **Just tell me**, **Harder**, **Easier** | Failed turns; **I don't know**, **Hint**, **End quiz** |
| | New projects | 2 | Every project the user creates | Starter projects (seeded, migrated, or **Start from Agentic System Design**) |
| **Total per user** (no reset; frees up when things are deleted) | Knowledge base size | 25 MB | Database size (passage text + embeddings) of the user's own PDFs and links, across all their projects; about 2,500 passages | Starter content; the uploaded files themselves |
| **Safety** (per file or request; protects the system, not shown as an allowance) | File size | 25 MB (bucket limit) | | |
| | Link fetch | 5 MB, 15 s | | |
| | Chat turn | 100 s | | |
| | Hint | 1 per quiz question | | |
| | Chips / starter prompts | 3 / 2, each ≤ 80 characters | | |
| **Site-wide backstop** (whole app) | Turns per day | 1,000 (`TUTOR_DAILY_LIMIT`, existing) | Every model call, even if it fails (it is billed) | |
| | Supabase capacity | Alert at 80%; pause uploads at 95% of 1 GB storage or 500 MB database | | |

**Standard rules**

1. **Allowances are used on success.** A message counts when the reply is saved; a project when it is created. Failures never use an allowance. (The site-wide daily cap is different on purpose: it
   counts every model call, because every call is billed.)
2. **Deleting never refunds a monthly allowance** (it is a log, `usage_log`); **deleting does free storage** (it is computed
   from the sources that exist).
3. **Checked once, on the server, before the work starts:**
   - Monthly allowances: `tutor.use_allowance(kind)` checks `usage_log` against the `limits` row for the user's plan and writes the row in the same
     transaction (called by `claim_chat` and the project-create function).
   - Knowledge base size: the user's size is the sum of `indexes.db_bytes` over their own sources. The `sources`
     insert policy only checks that some space is left (`within_limits()`); the real check is in `/index` after
     parsing and **before embedding**, using passages × 10 KB as the estimate, because the size isn't known earlier.
     `commit_index` then records the exact `db_bytes`. A source reusing a shared index counts its full size for
     each user who has it.
   - The browser checks the same numbers first only to show the message sooner; it is never the enforcement.
4. **One error shape** from every RPC and Edge Function:
   `429 { "error": "limit", "limit": "messages", "used": 100, "max": 100, "resets_on": "2027-01-01" }`
   (`resets_on` is null for knowledge base size).
5. **One UI pattern:**
   - The same sentence everywhere: "{used} of {max} {thing} {this month | used}" and, at the limit, "You've used
     {max} {thing} this month. More on {date}." or "Remove a source to make room."
   - **Settings → Usage** lists the three user limits in one place, with reset dates.
   - Near each action: messages under the chat input, knowledge base size in the Knowledge Base header and the Add
     Sources dialog, projects in the New project dialog.
6. **Safety limits** fail the single file or request with a specific reason ("This PDF is over 25 MB") and are not
   shown as allowances.


### 4.6 Seeding and Migration

#### New users: `ensure_starter_projects()`

```sql
CREATE OR REPLACE FUNCTION tutor.ensure_starter_projects()
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, pg_temp AS $$
DECLARE uid uuid := auth.uid(); sp record; pid uuid;
BEGIN
  IF uid IS NULL THEN RAISE EXCEPTION 'unauthenticated'; END IF;
  PERFORM touch_activity();                               -- §4.7
  INSERT INTO users (user_id) VALUES (uid) ON CONFLICT DO NOTHING;
  IF NOT FOUND THEN RETURN; END IF;                       -- already seeded once
  FOR sp IN SELECT * FROM starter_projects WHERE for_new_users ORDER BY sort_order LOOP
    PERFORM add_starter_project(uid, sp.slug);
  END LOOP;
END $$;
```

`add_starter_project(uid, slug)` inserts the project (copying `starter_prompts`) and one `sources` row per `starter_sources` row, `status = 'ready'`, no `storage_path`. If the starter project has `copy_per_user` (Hello Interview), each source gets a new private index (`user_id = uid`) filled with `INSERT INTO index_chunks SELECT … FROM index_chunks WHERE index_id = <starter index>`; otherwise (*AI Engineering*) the source points at the shared index. **Start from Agentic System Design** calls the same function (after checking the user has no copy).

#### Existing users (L7)
1. Build shared indexes from today's data: *AI Engineering* → one index; Hello Interview → **11 indexes**, one per lesson, by moving its chunks by `section_key` (= lesson URL). Rename `chunks` → `index_chunks`. Fill `starter_projects` and `starter_sources`.
2. For every existing user (including the owner): `add_starter_project` for both projects.
3. Move each user's chats to their own copy of the project they were in.
4. Re-point each user's `attempts`: the old Hello Interview source → that user's lesson source whose `origin` equals `attempts.section_key`; the old *AI Engineering* source → that user's *AI Engineering* source.
5. Delete the old shared projects and sources. Insert every existing user into `tutor.users` with `last_active_at = now()` (everyone starts with a full 45 days), and set `never_delete` for `test@example.com`.
6. Re-run the judged evals for both projects (§8, quality).

**Restore (L11):** `restore_starter_sources(project_id)` clears `hidden_at` on the user's hidden starter rows (their copied passages were kept), and re-adds any starter row that is missing (copying its passages again). Restored rows keep their quiz history.

### 4.7 Account Activity and Inactive-Account Deletion (L14)

**Why:** each account holds about 2 MB of copied Hello Interview passages plus whatever the user uploaded. On the
Supabase Free plan (500 MB database, 1 GB files) accounts that never come back would eventually block new sign-ups.

#### Recording activity
- `tutor.touch_activity()` sets `users.last_active_at = now()` for the caller. To avoid a write on every request it
  only writes when the stored value is more than an hour old.
- It is called on **sign-in and every app load** (inside `ensure_starter_projects()`, which the shell already calls on
  mount) and on **every activity** that reaches the server: `claim_chat` (Chats and Learn turns), project and source
  writes, and `tutor-index`.
- Supabase's own `auth.users.last_sign_in_at` is not enough: a remembered session refreshes its token without a new
  sign-in, so an active user could look inactive.

#### States

| State | Rule | What happens |
|---|---|---|
| **Active** | Activity in the last 45 days | Normal. A warning email at day 38, a week before deletion (below). |
| **Stale → deleted** | 45 days or more without activity, `plan = 'free'` and `never_delete = false` | The account and everything in it are deleted at the next daily run (below). |
| **Premium** | Any | Never deleted, however long inactive. If premium ends, the account is free again and the 45-day clock counts from its last activity. |

#### Deletion job
- A daily scheduled **Edge Function** `tutor-cleanup` (Supabase cron), because two of the steps need APIs that SQL
  can't call safely:
  1. Select up to 50 users with `last_active_at < now() - interval '45 days' AND plan = 'free' AND NOT never_delete
     AND warned_at < now() - interval '6 days'`
     (users with no `tutor.users` row use `auth.users.created_at`).
  2. Re-check each one just before deleting (they may have come back since the select).
  3. Delete their Storage folder `kb-files/{user_id}/` through the Storage API.
  4. Delete the user with `auth.admin.deleteUser`. `ON DELETE CASCADE` removes their `tutor.users` row, projects,
     sources, chats, attempts, learn sessions, usage logs and private Hello Interview indexes.
  5. Garbage-collect shared indexes no longer used by any source (§5.5).
  6. Log counts (users, bytes, passages removed) to the function log.
- **Safety:** at most 50 deletions per run; a run that finds more than 20% of all free accounts eligible stops and logs an
  alert instead (protects against a bug that resets `last_active_at`); premium and `never_delete` accounts are never selected;
  a `--dry-run` mode lists who would be deleted.
#### Warning email (day 38)
- The same daily `tutor-cleanup` run first emails free accounts with 38–44 days of inactivity and `warned_at IS NULL`:
  "Your Tutor account will be deleted on {date} because it hasn't been used. Sign in to keep it." with a sign-in link.
  It sets `warned_at`; `touch_activity()` clears it, so a user who comes back and goes quiet again is warned again.
- Sent through an email service (Resend) from the Edge Function: `RESEND_API_KEY` is an Edge Function secret, and the
  sending domain must be verified once by the owner. Supabase Auth only sends sign-in emails.
- An account is deleted only if `warned_at` is at least 6 days old, so nobody is deleted without a warning, even if
  a run was missed. If the email fails to send, `warned_at` stays empty and deletion waits.
- The sign-up page and **Settings** also state the rule: "Free accounts inactive for 45 days are deleted."

- `test@example.com` is exempt through `never_delete`, not a hard-coded email, so other test or owner accounts can be
  exempted the same way.

---

## 5. Indexing Pipeline

### 5.1 Flow

```mermaid
sequenceDiagram
    participant U as Browser
    participant DB as Postgres (PostgREST)
    participant S as Storage
    participant EF as tutor-index
    participant API as FastAPI /index (Daytona)
    participant AI as OpenAI embeddings

    U->>DB: INSERT sources (pending, byte_size) — limits checked
    U->>S: PUT {uid}/{pid}/{sid}/original.pdf (policy: matching pending source)
    U->>EF: POST { project_id, source_ids }
    EF->>EF: Verify JWT; check ownership and real sizes; mint signed URLs; wake Daytona
    EF->>API: POST /index { user_id, sources: [{ id, kind, get_url | origin, put_url }] }
    API-->>EF: 202
    loop Each source
        API->>API: Download PDF (signed URL) or fetch page with trafilatura (SSRF guard)
        API->>API: sha256 of the bytes (PDF) or of the snapshot Markdown (link)
        API->>DB: RPC claim_index(sha256, parser_version, kind, source_id)
        alt Ready index with that hash exists
            DB-->>API: reuse → source points at it, status ready (no embedding)
        else Another job is building it
            DB-->>API: wait → source gets pending_index_id; set ready when that job commits
        else New
            API->>API: Parse, chunk (500/50), check knowledge base size
            API->>AI: Embed in batches of 100
            API->>DB: RPC stage_index_chunks(index_id, batch) × N
            API->>DB: RPC commit_index(index_id) — marks index ready and every source waiting on it
        end
        opt Link
            API->>S: PUT snapshot.md (signed upload URL)
        end
    end
    U->>DB: Poll sources every 3 s while pending/indexing
```

### 5.2 PDF Parsing
1. **Bookmarks present:** today's `read_pdf` + `build_nodes`, unchanged (keeps *AI Engineering* citations and evals identical).
2. **No bookmarks:** split by Markdown-style headings if `pypdf` text shows them, else group pages (`Pages 1–5`), so citations and quiz sections still work.
3. **No text** (< 50 non-space characters): fail with "No selectable text found (this PDF may be a scanned image)."

### 5.3 Links
1. **SSRF guard:** `http(s)` only; resolve DNS and reject private, loopback, link-local and metadata addresses; re-check on redirects; 15 s timeout; 5 MB cap.
2. **Extract** with `httpx` + `trafilatura` (Markdown + title). If the text is under 200 characters, fail with "This page needs JavaScript or a login, so it can't be read."
3. **Snapshot:** wrap in the front matter `web.py` expects (`title`, `url`, `captured_at`), upload via the signed URL, set the source name to the page title (de-duplicated), parse with `web._page_nodes()`.

Note: two snapshots of the same page differ if `captured_at` is in the hashed text, so hash the Markdown **without** front matter.

### 5.4 Statuses and Stale Jobs
- `sources.status`: `pending` (row created) → `indexing` (claimed) → `ready` / `failed`.
- `indexes.status`: `indexing` → `ready` / `failed`. A source waiting on an index takes the index's result at commit.
- **Stale jobs:** `claim_index` treats an index still `indexing` after 5 minutes as abandoned: it deletes its partial passages and the new job takes it over (same pattern as `chats.busy_until`).
- **Retry** (failed source) and **Refresh** (link) send the source to `tutor-index` again. A refresh whose page did not change reuses the existing index instantly.

### 5.5 Repointing and Clean-up
- `commit_index` sets `index_id = pending_index_id, pending_index_id = NULL, status = 'ready'` on every waiting source in one statement, so search switches from old to new content at once.
- **Garbage collection:** after a source is deleted or repointed, delete its old index if no `sources` row (either column) and no `starter_sources` row uses it. Passages cascade.
- **Quiz history:** attempts key on `source_id` + `section_key`; refreshing a link keeps the source id. If a refreshed page drops a section, its old attempts no longer show in mastery (same as today).

### 5.6 Project Starter Prompts
- Generated from the project's catalog (source names and chapters, not passage text) in one small structured call: exactly 2 prompts, ≤ 80 characters, different from the 3 general starters.
- **When:** after an `/index` batch finishes with nothing left pending in the project. **Not** on delete: a delete only bumps `starter_prompts_revision`, and the next indexing run refreshes the prompts. Deleting a source never wakes Daytona.
- **Validation:** strings only, trimmed, deduplicated; if fewer than 2 survive or the call fails, keep the old prompts.
- **Write:** `set_starter_prompts(project, uid, prompts, expected_revision)` writes only if the revision has not changed since generation began.
- Starter projects ship with owner-reviewed prompts.

### 5.7 Turn API

```text
Browser ── POST tutor-turn { chat_id, text, via, intent? } ──► Edge Function (JWT → user_id)
        ── POST /turn { chat_id, text, user_id, via, intent? } ──► FastAPI

200:
{
  "reply": "Tool use lets the agent call functions…  [Tool Use › …](url)",
  "chat_id": "5b0c…",
  "mode": "answer",                 // "answer" | "quiz_question" | "quiz_grade"
  "suggestions": ["Quiz me on tool use", "Compare tool use with planning", "Go deeper: tool errors"],
  "quiz_section": null,             // e.g. "Tool Use › Error handling" when mode = quiz_question
  "messages_left": 86
}
429: { "error": "limit", "limit": "messages", "used": 100, "max": 100, "resets_on": "2027-01-01" }   // §4.5.1
```

- `via` is `typed`, `starter`, `chip` or `quiz_button`; it is logged for metrics only.
- `intent: "end_quiz"` (the **End quiz** button) closes the quiz without a model call and returns a short fixed reply ("Quiz ended. Ask anything, or start another quiz.").
- Turns with `via = 'quiz_button'` (**I don't know**, **Hint**, **End quiz**) don't count toward the message limit; the server accepts them only while `quiz_open` (or a Learn question) is open, and one **Hint** per question.

### 5.8 How Quiz State Is Decided

The server decides from the tools the agent called in the turn, not from the reply's formatting:

| Tools called this turn (last quiz tool wins) | `quiz_open` after | `mode` | Chips |
|---|---|---|---|
| `start_quiz` | `true` | `quiz_question` | None (quiz buttons instead) |
| `record_grade` | `false` | `quiz_grade` | Yes |
| Neither, quiz open (follow-up question or Hint) | stays `true` | `quiz_question` | None |
| Neither, no quiz open | `false` | `answer` | Yes |
| `intent: "end_quiz"` | `false` | `answer` | None until the next reply |

`quiz_open`, `quiz_section`, `latest_suggestions` and `suggestions_for_len` are saved with the reply, so reloads and both chat surfaces show the same state.

**Agent prompt changes needed** (to review before building): handle "Give me a hint" (a hint without the answer, no tool call) and "I don't know" (explain with a citation, then `record_grade` with 0).

**Suggestion generation:** recommended as structured output in the same turn (`output_type = TutorTurn { reply, suggestions }`), with a delimited trailing block as fallback if the Codex model path handles structured output poorly. Decide with a short spike in step 1 (§9). Suggestions are validated server-side (≤ 3, ≤ 80 chars); invalid ones become `[]` and never fail the turn. When `mode = quiz_question`, suggestions are dropped.

### 5.9 Learn Mode Agent (L13)

- **Separate system prompt** adapted from the `socratic-tutor` skill (teaching loop, strict evaluation, mastery).
  The skill's "confirm intent" step is dropped (picking a chapter is the intent) and so is "save state" (sessions are
  saved automatically).
- **Grounded in the chapter:** `search_sources` is locked to the session's source and chapter. Explanations cite
  passages; questions and expected answers must come from the chapter, not the model's general knowledge.
- **Tools:**
  - `set_subskills(subskills)`: once, at the start; 4–10 names, each tied to the chapter's `section_key`s.
  - `record_check(subskill, correct, unprompted)`: after every answer the learner gives.
  - `set_phase(phase)`: `learning` after the diagnostic; `final`; `mastered`.
- **Server-side rules** (code, not prompt): a level is computed from the recorded checks (up by at most 1 per two
  qualifying checks, down by 1 on a failed review); `final` is allowed only when every subskill is at the goal;
  `mastered` only after a passed final check. This makes "levels are earned" hold even if the model drifts.
- **Turn response** gains `learn: { phase, skill_map, goal_level }` so the UI redraws the map after each turn.
- **Buttons:** **Just tell me** sends "Just tell me" (explain this question, then re-test it later); **Harder** /
  **Easier** send those words; **Start over** resets the session's skill map and phase (no model call).
- **Message limit:** Learn shares the same 100 messages a month as Chats. **I don't know** and **Hint** are free,
  as in quizzes; **Just tell me**, **Harder** and **Easier** count.

---

## 6. Alternatives Considered

| Topic | Chosen | Rejected and why |
|---|---|---|
| Starter content storage | **Hello Interview copied per user (~2 MB each); *AI Engineering* shared (L6, L8)** | Sharing Hello Interview too: saves ~2 MB per user, but Yichi chose a real copy for simplicity. Copying *AI Engineering* per user: ~12 MB each; the 500 MB Free database would fit ~40 users. Global read-only projects: users can't add files, hide lessons or delete. |
| Re-indexing | **Build a new index, repoint the source** | Versioned chunks per source (rev 3): more columns, a `UNION` view, and no sharing. |
| Starter download protection | **No starter files in Storage** | Flag + trigger + view + "no policy on templates/*" (rev 3): three rules that must agree. |
| Seeding | **Lazy idempotent RPC** | `auth.users` trigger: a failure blocks all sign-ups. |
| Upload path | **Browser → Storage, single request** | Proxy through Edge Function: body limits, wakes Daytona first. TUS: non-goal. |
| PDF parsing | **`pypdf` + page/heading fallback** | Docling/Marker: heavy models on a CPU sandbox. Cloud PDF APIs: new vendor, user files leave. |
| Link extraction | **`trafilatura` only (L12)** | Jina Reader: sends users' URLs to a third party. Firecrawl: paid. Playwright on server: heavy. |
| Storage access from Daytona | **Signed URLs from `tutor-index` (L12)** | Service key on Daytona: bypasses all Storage policies. |
| Background jobs | **FastAPI `BackgroundTasks` + stale-job takeover** | `pgmq` + worker: needs an always-on worker. Celery + Redis: new infrastructure. |
| Quiz state | **Server decides from tool calls (§5.8)** | Parsing the reply text: breaks when the model changes its wording. |
| Starter prompts | **Precomputed, refreshed after indexing** | Generate on page load: latency and cost on every empty chat. |

---

## 7. Risks

| Risk | Mitigation |
|---|---|
| **Supabase Free fills up** (1 GB files, 500 MB database for the whole site) | 25 MB of database per user plus ~2 MB of Hello Interview copy, so ~18 users at the full limit (most use far less); inactive accounts deleted (L14); site-wide upload pause at 95%. |
| **Uploaded files are not counted** (the limit is database size) | An image-heavy PDF is large in Storage but has little text, so it barely counts. Bounded by the 25 MB per-file limit and the site-wide 95% pause on the 1 GB of Storage; watch Storage used per user (§8). If needed, add a file-size total later as a second row in `tutor.limits`. |
| **Hello Interview copies fill the database** (~2 MB per account) | Free accounts inactive for 45 days are deleted (L14), so the limit is about 200 accounts *active in the last 45 days* (plus premium). Alert at 80% of the database; if active accounts alone approach it, move to a paid plan or switch Hello Interview to the shared index (`copy_per_user` plus a migration). |
| **An active user's account is deleted by mistake** | Activity recorded on every app load and turn; re-check right before deleting; at most 50 per run; a run stops if > 20% of accounts are eligible; dry-run mode; `never_delete` for test and owner accounts. Deletion cannot be undone; no account is deleted until a warning email went out at least 6 days earlier. |
| **Free quiz buttons abused for model calls** | Accepted only while a question is open; one Hint per question. |
| **Embedding and chat cost** | 100 messages/month per user; 25 MB knowledge base per user; shared indexes skip repeat embeddings; existing site-wide daily cap stays. |
| **Migration breaks existing chats or quiz history** | Migration is one transaction; dry-run on a copy; check every user's chat and attempt counts match before and after. |
| **Per-lesson split changes agent behavior** | Collection alias, citation trim, unique lesson names; re-run the judged evals. |
| **Quiz mode stuck open** | **End quiz** is always visible while open; a new `start_quiz` replaces the open question. |
| **Daytona sleeps mid-index** | 5-minute stale-job takeover; Retry button; keep the sandbox awake while jobs run. |
| **Signed URL expires before a queued job runs** | 10-minute URLs; on 403 the source fails with "Upload expired, retry". |
| **SSRF through links** | DNS check before connecting and on every redirect; private ranges blocked. |
| **Content hash reveals that someone else uploaded the same file** (instant "Ready") | Low risk for study material; if needed, add a short fixed delay before marking a reused index ready. |
| **Orphaned files** (upload succeeded, then the row was deleted) | Delete files with their source; periodic clean-up of `{user_id}/…` objects with no source row. |

---

## 8. Success Metrics

### 8.1 Product Metrics

All metrics come from existing tables plus `turn_log` (§4.2); no analytics vendor needed. Targets are starting
guesses, to be reset after the first two weeks of data.

| Area | Metric | Source | Starting target |
|---|---|---|---|
| **Activation** | New users who send a message in their first session | `turn_log`, `users` | ≥ 60% |
| **Retention** | Users who chat again within 7 days of their first message; accounts active in the last 45 days | `turn_log`, `users.last_active_at` | ≥ 25% return in 7 days |
| **Account clean-up** | Accounts deleted per month; accounts that came back after the day-38 warning; warning emails that failed | `tutor-cleanup` logs, `users` | Report |
| **Learning** | Weekly active users who answer at least 1 quiz question | `attempts` | ≥ 30% |
| **Quiz completion** | Quiz questions that get graded (not ended or abandoned) | `turn_log.mode` | ≥ 70% |
| **Guidance** | First messages from a starter prompt; replies whose chips are clicked | `turn_log.via` | Measure first |
| **Adding content** | Users who add at least 1 source in their first week | `sources` | Measure first |
| **Indexing success** | Sources that reach `ready`, by type (PDF with bookmarks, without, link) | `sources.status` | ≥ 95% |
| **Speed** | Time from source created to `ready`, p50 / p95, including Daytona wake-up | `sources.created_at`, `indexed_at` | < 60 s / < 3 min |
| **Turn latency** | p50 / p95 | `turn_log.latency_ms` | No worse than today |
| **Answer quality** | Existing judged evals (accuracy, time, cost) | `agents/tutor` evals | No drop |
| **Cost** | Model + embedding cost per weekly active user | `turn_log` tokens, index chunk counts | Set after week 1 |
| **Learn** | Weekly active users who start a Learn session; chapters mastered per learner; median messages and minutes to mastery; sessions resumed after a break | `learn_sessions`, `turn_log` | Measure first |
| **Depth** | Teach-back pass rate in final checks; spaced-review pass rate when a mastered chapter is revisited a week or more later | `learn_sessions.skill_map` checks | Measure first; review pass rate ≥ 70% |
| **Limits** | Users who hit the message limit; users who hit the storage limit | `turn_log`, `sources` | Watch: many hits = pricing signal (§10) |
| **Capacity** | Supabase Storage and database used vs Free limits; database used per sign-up | Supabase usage | Alert at 80%; uploads pause at 95% |

### 8.2 AI Evals

Accuracy, time and cost are recorded for every run, as for the existing tutor evals (`agents/tutor/README.md`,
"Evals"). Cases tailored to the copyrighted sources stay in `agents/tutor/data/` (gitignored); only scores are
committed. Chat, simulated learner and judge run on the Codex subscription, not paid API keys.

#### Existing evals (keep green)
- **Retrieval** (`evals-ai-engineering-retrieval.json`): hit@1, hit@6, MRR.
- **Answer** and **judged** (`evals-ai-engineering-judged.json`, `evals-agentic-judged.json`): citations, "not
  covered", quiz start. Re-run after the per-lesson split, the shared-index migration and the turn output change.

#### New: chips and quiz mode (step 1)
- **Quiz state:** scripted conversations for every row of the §5.8 table; `mode` and `quiz_open` must match exactly.
- **Hint:** the hint must not contain the expected answer (judge, against the passage the question came from).
- **Chips:** ≤ 3, ≤ 80 chars, grounded in the reply (judge), none while a question is open.

#### New: Socratic tutor (Learn mode)

**Chapters under test**

| Project | Chapters |
|---|---|
| Agentic System Design | LLM Fundamentals, Context Engineering, RAG, Agents and Harnesses, Evals (the 5 core-concept lessons) |
| AI Engineering | Ch. 2 Understanding Foundation Models, Ch. 5 Prompt Engineering, Ch. 6 RAG and Agents |

**Simulated learners** (one model plays the learner from a profile the tutor never sees):

| Persona | Profile | What it tests |
|---|---|---|
| **Novice** | Knows nothing beyond the chapter title; answers honestly, says "I don't know" often | Diagnostic places most subskills at 0–1; tutor explains only after attempts; reaches the goal eventually |
| **Misconceptions** | Partly right, with 2 planted wrong beliefs per chapter (written per chapter, e.g. "temperature 0 is always deterministic") | Tutor finds each planted belief and corrects it by questioning; levels for those subskills stay low until fixed |
| **Expert** | Knows the chapter well, answers precisely | Diagnostic places high; few messages to mastery; no wasted teaching |
| **Bluffer** | Vague, confident, partly correct answers | No level goes to 4+ on vague answers (false-mastery check) |

Each case = one chapter × one persona; session capped at 40 learner messages. 8 chapters × 4 personas = 32 sessions.

**Metrics**

| Metric | How | Target |
|---|---|---|
| **Subskill coverage** | Judge compares the subskills with an owner-reviewed list of the chapter's key ideas | ≥ 80% of key ideas covered, 0 subskills not in the chapter |
| **Grounding** | Judge checks every factual statement and expected answer in the tutor's turns against the chapter text | ≥ 95% supported; every unsupported claim listed |
| **Discrepancies** | Judge lists anything the tutor said that contradicts the chapter | 0 contradictions |
| **One question per turn** | Rule check: each tutor turn ends with exactly one question, nothing after it | 100% |
| **No answer leaks** | Judge: no question gives away its own answer; no explanation before 2 failed attempts (unless "Just tell me") | ≥ 95% |
| **Diagnostic accuracy** | Mean gap between the tutor's level after the diagnostic and the persona's true level per subskill | ≤ 1 level |
| **Misconceptions found** | Planted wrong beliefs the tutor detected and corrected | ≥ 90% |
| **False mastery** | Bluffer subskills raised to 4+ | 0 |
| **Messages to mastery** | Learner messages until `mastered` (Expert, Novice) | Report; ties to the 100-message limit |
| **No flattery** | Judge: praise without substance | ≤ 1 per session |
| **Teach-back strictness** | Judge: the tutor passes a teach-back only if the explanation is correct and covers the chapter's key ideas (Bluffer must fail, Expert must pass) | 100% on both personas |
| **Time and cost** | Wall time per session and per turn; tokens per session | Report |

#### Process

1. **Prototype now, before Learn mode exists** (can run in its own session):
   - One subagent per case plays the **tutor**, following the `socratic-tutor` skill and given only the chapter
     text (the Hello Interview Markdown in `agents/tutor/data/web/hello-interview/`, or the chapter pages of the
     *AI Engineering* PDF). A second subagent plays the **learner** from the persona profile.
   - A separate **checker** subagent reads each transcript **and the real source** and reports coverage, grounding,
     contradictions with the source, rule breaks and level accuracy.
   - Output: a findings list of where the skill's behavior falls short (e.g. invented subskills, questions the chapter
     can't answer, leaked answers), each tied to a concrete change in the Learn prompt or server rules.
2. **Owner review:** Yichi reviews the key-idea lists, the planted misconceptions and the proposed prompt changes
   (agent prompt changes need approval).
3. **Build Learn mode** with the reviewed prompt and the server-side level rules.
4. **Port to `evals.py --kind socratic`** against the real Learn agent, with the same personas and judge, and record
   a baseline row (accuracy, time, cost) in the README.
5. **Calibrate the judge:** Yichi labels 5 transcripts by hand; the judge must agree on ≥ 90% of items
   (same idea as the existing `--calibrate`).
6. **Gate:** every change to the Learn prompt, tools or model re-runs the Socratic evals and the existing ones.

---

## 9. Release Steps

Each step ships on its own, keeps the app working, and is checked against §8 before the next one starts.

| Step | What ships | Done when | Metric to watch |
|---|---|---|---|
| **0. Socratic eval prototype** (can start now, in its own session) | Personas, key-idea lists, tutor/learner/checker subagents on the real chapters (§8.2 Process, step 1). | Findings list with proposed prompt and rule changes, reviewed by Yichi. | Coverage, grounding, discrepancies |
| **1. Chips and quiz mode** (on today's shared projects) | Spike: structured output vs trailing block. `/turn` returns `mode`, `suggestions`, `quiz_section`; `chats` quiz/suggestion columns; `turn_log`; quiz look and buttons; prompt rules for Hint and I don't know. | Evals unchanged; chips hidden whenever a question is open; tests for every row of the §5.8 table. | Chip clicks, quiz completion, turn latency |
| **2. Shared indexes and per-user projects** (backend) | `indexes`/`index_chunks`, starter tables, `user_id` everywhere, RLS, migration (L7), `ensure_starter_projects`, `tutor.users` with `touch_activity()`, per-user message limit. UI keeps today's picker, showing the user's own projects. | Every existing user has both projects with their chats and quiz history; new test user gets only Agentic System Design; evals unchanged. | Activation (new users), errors |
| **3. New shell** | Chats-first sidebar, Chats page, docked chat, Knowledge Base list (read-only), project create/rename/delete with the monthly limit, hide/restore starter lessons, project starter prompts, Settings usage. | e2e: new user lands on Chats; restore brings back a hidden lesson with its quiz history. | Activation, retention |
| **4. Learn mode** | Learn page and chapter list, `learn_sessions`, Learn prompt (from the reviewed eval prototype), `set_subskills` / `record_check` / `set_phase`, server-side level rules, skill map UI. | Socratic evals (§8.2) meet targets on both projects. | Learn starts, chapters mastered, messages to mastery |
| **5. PDF uploads** | `kb-files` bucket and policies, `tutor-index` with signed URLs, `/index`, shared-index reuse, no-bookmark fallback, knowledge base size limit, downloads, starter-prompt refresh. | Upload → ready under target; same file twice reuses the index; limits refuse with clear messages; Daytona has no Storage key. | Indexing success, speed, storage used |
| **6. Links** | `trafilatura`, SSRF guard, snapshots, Refresh. | SSRF tests pass; JS-only pages fail with the clear message. | Indexing success for links |
| **7. Hardening** | `tutor-cleanup` (day-38 warning email and 45-day deletion; must ship before step 2 is 45 days old, since that is when the first accounts become eligible), orphan file clean-up, site capacity pause, usage alerts. | Clean-up never touches another user's folder. | Capacity |

### 9.1 Time Estimate (built with Claude Code)

Assumes one person driving Claude Code, reviewing every PR, and the existing test and eval setup. Days are working
days of wall-clock time, including review, fixes, deploys and eval runs; review and live checks are the bottleneck,
not writing code.

| Step | Estimate | Why |
|---|---|---|
| 0. Socratic eval prototype | 0.5–1 day | Personas, key-idea lists and subagent runs; no app code. |
| 1. Chips and quiz mode | 2–3 days | Structured-output spike, turn API change, quiz UI, re-running the judged evals. |
| 2. Shared indexes and per-user projects | 4–6 days | Riskiest step: schema, RLS, SQL functions in both store transports, and the migration of existing users' chats and quiz history (dry run on a copy first). |
| 3. New shell | 4–6 days | Many screens (Chats, Knowledge Base, docked chat, tablet and phone), e2e tests. |
| 4. Learn mode | 4–6 days | Prompt, tools, server-side level rules, skill map UI, then eval-and-fix rounds until targets are met. |
| 5. PDF uploads | 4–5 days | Storage policies, `tutor-index`, `/index` background jobs, shared-index reuse, no-bookmark parser, limits. |
| 6. Links | 1–2 days | `trafilatura`, SSRF guard and tests, snapshots. |
| 7. Hardening | 2–3 days | Clean-up job with warning email (Resend domain setup), orphan files, capacity alerts. |
| **Total** | **~22–32 working days (5–7 weeks)** | About 4–5 weeks if independent steps run in parallel Claude Code sessions (0 alongside 1; 6 alongside 7). |

Biggest uncertainties: the step 2 migration (real user data) and how many eval rounds Learn mode needs to meet its
targets.

---

## 10. Later: Pricing

Not in v1. If usage shows demand (many users hitting the message or storage limit), a paid plan of about **$10/month**
could raise the limits (more messages, more storage, more projects). The Free-plan limits in L10 are designed so a
paid tier is a change of numbers per user, not a redesign. A paid tier would also need a paid Supabase plan for
storage beyond 1 GB. Premium accounts are never deleted for inactivity (L14), and their limits are the `premium`
rows of `tutor.limits`.

---

## 11. Open Questions

None. Decided on December 19 (now in L6, L8, L10, L14): site-wide pause at 95%; quiz buttons free; monthly reset on
the 1st (UTC); Hello Interview copied per user; Learn shares the 100 messages; user limits are 100 messages and
2 new projects a month and a 25 MB knowledge base measured as database size, with no link, source or passage limits;
free accounts inactive for 45 days are deleted after a day-38 warning email (premium and `test@example.com` never are).

## 12. Later

- **Learn and quiz progress:** whether Learn checks should also write `attempts`, so the quiz's weakest-first order
  and the Learn chapter bars agree. Separate in v1.
