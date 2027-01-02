# Tutor App — User-Managed Projects & Knowledge Base Design Doc

**Author:** Product & Systems Architecture Design
**Target Repo:** `YichiZ/agent-pydantic` (`agents/tutor`, `web/tutor`, `supabase/functions`)
**Date:** December 19, 2026
**Revision:** 4.1 — Yichi's decisions of December 19 (L6–L14), then fixes from three reviews (consistency, technical,
product and security): no shared indexes, derived storage paths, RPC-only writes for limited actions, server-built
button turns, Learn level rules that fit the message limit, and a hardened clean-up job.
**Status:** Draft for Review (Design Only — No Implementation Yet)

### What changed since revision 3

- **Starter content:** New accounts get only **Agentic System Design** (Hello Interview, which is free to read).
  *AI Engineering* is no longer seeded for new users. Existing users get their own copies of both of today's projects.
- **Every source owns its passages; nothing is shared between users.** Starter content is copied into each user's
  passages. Space is not the bottleneck, and this is simpler than shared indexes. Template tables, the `source_chunks`
  `UNION` view and the `downloadable` flag/trigger/view from revision 3 are gone.
- **Lean schema:** 1 new table (`activity_log`, which also replaces `usage`), so still 6 tables; user state lives in
  Supabase Auth; Learn sessions are chats; starter content is ordinary template
  projects; set-once metadata lives in `meta` jsonb columns. Full before-and-after schema in Appendix A.
- **Starter files are no longer in Supabase Storage**, so there is nothing to leak (L1 holds by construction).
- **Four user limits** (§4.5.1), sized for the Supabase Free plan: 100 messages a month, 2 new projects a month,
  25 MB of knowledge base size (the database size of everything the user added) and 25 MB of file storage (their
  uploaded PDFs and link snapshots). All four are shown in **Profile**. Plus safety limits and
  site-wide backstops. Every limit has one counting rule, one error shape and one UI pattern.
- **Navigation:** **Chats** first and the default page, then **Learn**, **Knowledge Base**, **Plan**.
- **Quiz mode:** no follow-up chips while a quiz question is open; the question gets its own look and three
  buttons: **I don't know**, **Hint**, **End quiz**.
- **Recoverable deletes** for starter lessons (hidden, not deleted, so quiz history survives).
- **Fixes to revision 3:** Hello Interview has 11 lessons, not 38; Hello Interview is free, not paywalled; "Added by
  you" sits at the top; duplicate Minimize removed; "Re-index all" removed (§3.3); no HNSW in v1.
- **Learn mode (L13):** pick a chapter and the tutor teaches it Socratically until you reach mastery, with a saved
  skill map (§3.7, §5.9).
- **Inactive accounts (L14):** every user's last activity is recorded; a free account with no activity for 45 days
  is deleted after a warning email (premium accounts and `test@example.com` never are) (§4.7).
- **New sections:** product goal (§1), success metrics and AI evals (§8), release steps and estimate (§9).

---

## 0. Locked Product Decisions

| # | Decision | What it means in this design |
|---|---|---|
| **L1** | **Starter content is not downloadable.** | Starter rows have no file in Supabase Storage (`template_source_id` is set and there is no file), so no download or signed URL is possible. Only user-uploaded PDFs and user-added link snapshots can be downloaded. Starter lessons do show **Open lesson ↗** (the public Hello Interview page). |
| **L2** | **Hello Interview = one Knowledge Base row per lesson.** | 11 lesson rows, in course order, each with its own passages. |
| **L3** | **SaaS shell layout.** | Collapsible left sidebar + center pane + docked chat (refined by L4). |
| **L4** | **Hybrid Chats page + minimizable docked chat.** | **Chats** is the first nav item and the default page. On Knowledge Base, Plan and Settings, a docked chat shares the same `activeChatId`; it hides on Chats and Learn. |
| **L5** | **Starter prompts + 3 follow-up chips.** | Empty chat: 3 general + 2 project-specific prompts. After each assistant reply: up to 3 chips, **except while a quiz question is open** (L9). |
| **L6** | **New users get only Agentic System Design.** | Seeded on first load as a **real copy** for each user (their own lesson rows and their own copy of the passages). *AI Engineering* is not offered to new users. |
| **L7** | **Existing users get their own copies of today's shared projects.** | Migration gives every existing user their own *Agentic System Design* and *AI Engineering* projects (both copied, like L6) and moves their chats and quiz history into them. |
| **L8** | **Every source owns its passages.** | No sharing of indexed content between users or projects. Starter passages are copied from owner-built template projects (§4.6). Space is not the bottleneck; simplicity wins. |
| **L9** | **Quiz mode.** | While a quiz question is open: the question has a quiz look, the input reads "Type your answer…", and the buttons **I don't know**, **Hint**, **End quiz** replace the follow-up chips. |
| **L10** | **Free-plan limits: four for users.** | 100 messages a month (Chats and Learn; the free buttons don't count) and 2 new projects a month, both resetting on the 1st (UTC); 25 MB **knowledge base size** per user (the database size of the passages from the user's own PDFs and links) and 25 MB **file storage** per user (their uploaded PDFs and link snapshots in Supabase Storage). Starter content counts toward neither. No separate limits on links, sources or passages. **Profile** shows all four. Uploads pause for everyone at 95% of Supabase Free storage or database. Full table in §4.5.1. |
| **L11** | **Recoverable starter content.** | Deleting a starter lesson hides it (quiz history kept); **Restore starter lessons** brings it back. A deleted starter project can be re-added from **New project → Start from …** (*Agentic System Design* for everyone; *AI Engineering* for users who had it at migration). |
| **L12** | **No Storage keys on Daytona.** | The `tutor-index` Edge Function mints short-lived signed URLs for the user's own files; Daytona fetches and uploads through them. Links: `tutor-index` fetches the page (Daytona never goes to the open web) and the sandbox runs `trafilatura` on it (§5.3); no Jina. |
| **L13** | **Learn mode (Socratic mastery).** | A **Learn** page lists the project's chapters (a Hello Interview lesson, a PDF chapter, a link) with a mastery bar each. Picking one starts or resumes a learning session: diagnostic questions, a skill map of 4–10 subskills at levels 0–5, one question at a time until every subskill reaches the chosen goal (4/5 by default), then a final check with a teach-back. Based on the `socratic-tutor` skill. |
| **L14** | **Stale accounts are deleted after 45 days.** | Every app load and activity is recorded in `activity_log`. After 45 days without activity, and at least 6 days after a warning email, a free account is **deleted** (account, projects, chats, files, passages) to save space. **Premium** accounts and accounts marked `never_delete` (`test@example.com`) are never deleted. Users can also delete their account in Settings. (§4.7) |

---

## 1. Executive Summary

### Product Goal

**Help someone master a subject as fast as possible, keep them engaged while they do, and take them deep enough that
they can explain it to someone else.**

Every feature in this doc should serve at least one of these three, and each has a measure (§8):

| Goal | What it means | Features that serve it | How we know |
|---|---|---|---|
| **Fast** | The shortest path from "never heard of it" to "I get it": no time on what the learner already knows, no wandering. | Diagnostic that sets starting levels, skips known material and starts at the weakest subskill (§3.7); one question at a time; starter prompts so nobody faces a blank box; Chats as the first page. | Messages and minutes to mastery per chapter |
| **Engaged** | The learner keeps coming back and keeps answering instead of drifting off. | Visible progress (skill map, chapter bars, ✓ Mastered); follow-up chips; quiz mode with low-pressure **I don't know** / **Hint**; sessions that resume where they stopped; spaced review on return. | 7-day return rate; Learn sessions resumed; quiz questions answered rather than abandoned |
| **Deep** | Understanding, not recognition: the learner can apply the idea, defend it, and teach it. | Socratic questions (predict, explain why, find the flaw, apply to a new case); strict levels earned across several checks; level 5 = "can teach it"; a **teach-back** in every final check; answers grounded in cited sources. | Teach-back pass rate; final-check pass rate; spaced-review pass rate a week later |

When these pull against each other, **depth wins over speed**: a chapter is not "mastered" until the learner can explain
it, even if that takes more questions. Speed comes from not re-teaching what they already know, not from lowering the bar.

### Problem Statement
Projects and knowledge bases in the Tutor app are global and managed from the CLI:
- `tutor.projects` has no `user_id`; every signed-in user sees the same list (`db.py:96`, `projects_read USING (true)`).
- Users cannot create projects, upload PDFs, add links, see what is in a project, or trigger indexing from the web.
- Ingestion needs local CLI commands with direct Postgres access.

### Goals
1. **Per-user projects:** create, rename, delete, switch.
2. **Instant start:** a new user lands on **Chats** in their own *Agentic System Design* project with starter prompts.
3. **Knowledge Base view:** see every lesson and file in a project; download what you uploaded.
4. **Add content:** several PDFs and several links in one go; automatic indexing; retry on failure.
5. **Cheap to run on Supabase Free:** per-user limits (L10) and deletion of inactive free accounts (L14).
6. **Better study loop** (toward the Product Goal above): project starter prompts, follow-up chips, a clear quiz mode, and Socratic mastery of one
   chapter at a time (L5, L9, L13).
7. **Measurable:** every release is judged on the metrics in §8.

### Non-Goals (v1)
- Paid plans or billing. (Future idea: about **$10/month** for heavy users with higher limits; see §10.)
- Resumable/chunked uploads or automatic upload retries.
- Sharing projects between users or team workspaces.
- Downloading starter content (L1).
- The **Plan** feature (shown as "Coming soon").
- Logged-in web pages, crawling beyond the one page added, OCR for scanned PDFs.
- A vector (HNSW) index: each search covers one project's passages, which an exact scan handles (§4.3).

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
2. On its first load the shell's `ensure_starter_projects()` call seeds the user (§4.6). It creates the user's **Agentic System Design** project with 11 lesson rows and the user's own copy of their passages (~200 passages, copied in SQL, no re-embedding). No files are copied.
3. The app opens **Chats** with a new empty chat showing 3 general + 2 project-specific starter prompts.
4. The user can open **Knowledge Base** to see the 11 lessons ("Starter" label, **Open lesson ↗**, no download).

#### Flow B: Existing user (after migration, L7)
- They find their own **Agentic System Design** and **AI Engineering** projects, with all their earlier chats and quiz history in them. Nothing else changes for them.

#### Flow C: Projects
- **Project switcher** at the top of the left sidebar: list of the user's projects, **+ New project**, and a `⋯` menu per project (*Rename*, *Delete*).
- **New project dialog:** name (1–80 chars; duplicates allowed, since projects are picked by id), optional PDFs/links, or **Start from Agentic System Design** (re-adds the starter project if the user deleted it; does not count toward the monthly limit; at most one copy at a time). Existing users also see **Start from AI Engineering**.
- **Limit:** 2 new projects per calendar month (UTC). The dialog shows "1 of 2 new projects left this month". Deleting a project does not give the slot back.
- **Delete project:** confirmation shows counts ("Deletes 4 chats, 13 sources, 2 Learn sessions and quiz history"). Passages go with their sources; the browser then deletes the project's files from Storage, and the daily clean-up removes any it missed (§4.7).

### 3.2 Shell Layout

One chat state per project (`activeChatId`, thread list, latest suggestions, quiz state) is shared by the Chats page and the docked chat.

#### 3.2.1 Desktop — Chats page (default; docked chat hidden)

```text
┌──────────────────────┬──────────────────────────────────────────────┬──────────────────────────┐
│ ◧ Tutor         «    │ What is ReAct?            …   + New chat   ⇥ │ Chats                    │
│                      │──────────────────────────────────────────────│                          │
│ [ Agentic System   ▾]│ You: How does tool use differ from planning? │ Today                    │
│                      │                                              │   What is ReAct?        …│
│ ▤ Chats          ●   │ Tutor: Tool use lets the agent call          │                          │
│ ▦ Learn              │ functions…   [Agents and Harnesses › …] ↗    │ Yesterday                │
│ ▣ Knowledge Base     │                                              │   Quiz: RAG              │
│ ▥ Plan    Coming soon│ [Quiz me on tool use]                        │                          │
│                      │ [Compare with planning]                      │ Previous 7 days          │
│                      │ [Go deeper: tool errors]                     │   Tool errors            │
│                      │                                              │                          │
│──────────────────────│──────────────────────────────────────────────│                          │
│ ⚙ Settings           │ Ask the tutor…                           ➤   │                          │
│ ◉ Profile            │ 87 of 100 messages left this month           │                          │
└──────────────────────┴──────────────────────────────────────────────┴──────────────────────────┘
```

The list is on the right, grouped by day. The button at the end of the header hides and shows it; the choice is
remembered per browser. It starts open from 1024 px and closed on tablets.

#### 3.2.2 Desktop — Knowledge Base with docked chat

```text
┌──────────────────────┬──────────────────────────────────────────────┬─────────────────────────────────┐
│ ◧ Tutor         «    │ Knowledge Base                               │ What is ReAct? ▾   +  …  ↗  ─   │
│                      │                                              │─────────────────────────────────│
│ [ Agentic System   ▾]│ Agentic System Design · 11 lessons · 2 added │  Tutor: Tool use lets the       │
│                      │ 12.6 of 25 MB left                           │  agent call functions…          │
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
│ ⚙ Settings           │   🔗 LLM Fundamentals             ↗  🗑      │  Ask anything…              ➤   │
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
- Footer: **Settings** (docked-chat preferences, **Delete my account**), **Contact the founder** (see below) and **Profile** (email, plan, **usage**: messages this month, new projects this month, knowledge base size, file storage, with reset dates; sign out).

#### 3.2.4 Tablet and phone
- **Tablet (768–1023 px):** icon rail by default; docked chat becomes a right drawer opened by a **Chat** button.
- **Phone (< 768 px):** `☰` opens the left drawer (project switcher, Chats, Learn, Knowledge Base, Plan, Settings, Profile). On Learn, the chapter list is a drawer and the skill map collapses to one line above the input. On Knowledge Base a `💬` button opens the chat as a full-screen sheet. On Chats, a threads button opens the thread list as a drawer.

#### 3.2.5 Routing
- `/app` → Chats of the last project used (first project for new users).
- `/app/chats`, `/app/chats/:chatId`, `/app/learn`, `/app/learn/:sessionId`, `/app/kb`, `/app/plan`, `/app/settings`.
- The docked chat is hidden on Learn as well as on Chats (both are full-page conversations).
- Project id stays in `localStorage` (`tutor.projectId`). `lib/route.ts` and the redirect rules in `App.tsx:55-57` gain the new paths, with prefix matching for `/app/chats/:chatId` and `/app/learn/:sessionId`.

### 3.3 Knowledge Base Table

Each row is one source: a starter lesson, a starter PDF (*AI Engineering*, existing users only), a user PDF, or a user link.

| Column | Content |
|---|---|
| **Type** | PDF or Link icon. |
| **Name** | Lesson title, file name or page title. Subtitle: size (PDF) or domain. |
| **Status** | `Pending`, `Indexing…`, `Ready · N passages · X MB`, `Failed` (reason + Retry). A source pending for 30 minutes (e.g. the tab closed mid-upload) becomes `Failed`. |
| **Last indexed** | Timestamp. |
| **Actions** | Matrix below. |

| Row type | Download | Open original | Retry / Refresh | Delete | Rename |
|---|---|---|---|---|---|
| **Starter lesson** | No | **Open lesson ↗** | No | Hide (restorable) | No |
| **Starter PDF** (*AI Engineering*, existing users) | No | — | No | Hide (restorable) | No |
| **User PDF** | Yes (signed URL) | — | **Retry** only when failed | Yes | Yes |
| **User link** | Yes (`snapshot.md`) | **Open URL ↗** | **Refresh** (re-fetch the page) | Yes | Yes |

- **Groups:** "Added by you" at the top (newest first), then the starter group in course order. No module grouping in v1: 11 lessons fit on one screen.
- **Filter box:** by name and domain, client-side.
- **Restore starter lessons:** shown at the end of the starter group when any are hidden. Restores them with their quiz history.
- **No "Re-index all":** a PDF's content never changes, so re-indexing it gives the same result. Links have per-row **Refresh**.
- **Header:** totals, knowledge base size and file storage ("12.6 of 25 MB left · Files: 18.2 of 25 MB left"). Each row shows its own size.
- **Starter rows can't be renamed:** quiz grading and citations use their names (§4.3).

### 3.4 Adding PDFs and Links

**+ Add Sources** opens one dialog:
1. **PDFs:** drop zone + multi-file picker. Checks before upload, against the limits in §4.5.1: PDF type, file size
   (25 MB), file storage left (exact, since the file's size is known), and whether any knowledge base space is left
   (its exact use is known only once the file is read). The message names the limit that was hit; a file over 25 MB
   suggests splitting or compressing it.
2. **Links:** one URL per line, `https` only, deduplicated. A link's sizes are known only after it is fetched, so
   both are checked then, before anything is embedded (§4.5.1).
3. **Add & Index:**
   1. Insert `sources` rows (`project_id`, `name`, `kind`, `origin`, declared `byte_size`; status and storage path are set by the database). The insert policy enforces the limits (§4.5).
   2. Upload each PDF to `kb-files/{uid}/{source_id}.pdf` (concurrency 3, single request, no retries). The Storage policy allows an upload only to the path of one of the user's own pending sources.
   3. Call `tutor-index` with the new source ids.
   4. The dialog can close at once; the Knowledge Base polls every 3 s while anything is pending or indexing.
- **Same file twice in one project:** the dialog warns when a file with the same name and size is already there.
- **Upload failure:** inline error and a **Try again** button on that file. The pending row is removed (or failed by the
  30-minute rule if the tab closed).

### 3.5 Edge Cases
- **Contact the founder:** a **Contact the founder** link in the sidebar footer, on the landing page and in Profile
  opens an email to the support address (`support@` on the Resend sending domain, forwarding to the owner; set as
  `VITE_SUPPORT_EMAIL`, never a personal address in code). It pre-fills the user's email, current page and, from an
  error, the source or chat id. The same link appears on every failed source, every limit message, the
  "temporarily unavailable" message and the deletion warning email (whose reply-to is the same address).
- **Chatting while indexing:** allowed. If the project has nothing searchable yet, the chat shows "Your sources are still indexing" or "Add a PDF or link in Knowledge Base".
- **Duplicate names in a project:** auto-suffix (`paper (2).pdf`), since the agent picks sources by name.
- **Failed indexing:** red `Failed` badge with a short reason ("No selectable text found (this PDF may be a scanned image)", "The page returned HTTP 403", "Couldn't read this page: it may need a login or JavaScript") and **Retry**.
- **Knowledge base full:** a PDF or link fails after it is read and before any embedding, with "This is too big for
  the space you have left (3.1 of 25 MB). Remove a source to make room." A refused PDF's uploaded file is deleted.
- **File storage full:** a PDF is refused before upload, a link after fetching: "Not enough file storage left (2.0 of
  25 MB). Remove a source to make room."
- **Message limit reached:** the composer is replaced by "You've used all 100 messages this month. More on {date}."
  Starter prompts and chips are hidden. If a quiz or Learn question is open, the learner can still answer it and use
  the free buttons, so nobody is cut off mid-question.

### 3.6 Starter Prompts, Follow-Up Chips and Quiz Mode

#### 3.6.1 Empty chat
The 3 general `STARTERS` from `ChatPane.tsx` plus 2 project-specific prompts from `tutor.projects.starter_prompts`, under a small "For this project" label. A project with nothing indexed shows only the 3 general ones.

#### 3.6.2 Follow-up chips (reply mode `answer` or `quiz_grade`)
- Up to 3 chips under the **latest** assistant reply, only when no turn is in flight.
- Plain text buttons, ≤ 80 characters; clicking sends the text.
- Saved on the chat (`chats.turn_state`) so they survive reloads and appear the same on both chat surfaces.
- After a graded answer, chips suggest the next step (e.g. "Next question", "Explain what I missed").

#### 3.6.3 Quiz mode (reply mode `quiz_question`)
While a quiz question is open (`turn_state.mode = 'quiz_question'`, §5.8):

```text
┌──────────────────────────────────────────────────┐
│ ▌ QUIZ · Agents and Harnesses › Tool errors      │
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
- **I don't know**: the browser sends the button id, not text; the server writes the fixed text. The agent explains the answer with a citation and records a 0 grade. The quiz question closes.
- **Hint**: same mechanism. The agent gives a hint without the answer. The question stays open.
- **End quiz** closes the quiz without grading (§5.8). Normal chips come back from the next reply.
- Follow-up questions typed mid-quiz keep the quiz open, so the buttons stay until the question is answered or the quiz ends.
- The quiz buttons don't count toward the monthly message limit. To keep that from being abused, they only work while
  a question is open and **Hint** works once per question (`turn_state.hint_used`).

### 3.7 Learn Mode: Socratic Mastery of One Chapter (L13)

> **Replaced on 2027-01-01.** Learn is now a plain tutoring session: the `socratic-tutor` skill word for word, the
> chapter's whole text (an outline plus search when it is over 120,000 characters) and one tool, `search_sources`. The
> tutor draws the skill map in the conversation and judges the levels itself. Gone: the app's skill map, round bar,
> round reviews, *Your answers*, goals, phases, second tries, the server's level rules, the Learn tools and every Learn
> button but the free **Start over**. `chats.learn` keeps only `chapter` in use. The text below is the earlier design.

Based on the `socratic-tutor` skill: the tutor teaches mainly by asking questions that make the learner reason,
predict and explain, and keeps going until every part of the chapter is mastered.

#### 3.7.1 Layout (`/app/learn`)

```text
┌──────────────────────┬───────────────────────────────┬──────────────────────────────────────────────┐
│ ◧ Tutor         «    │ Learn                         │ LLM Fundamentals             Question 4 of 5 │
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
  (e.g. *LLM Fundamentals*), a top-level chapter of a PDF (e.g. *AI Engineering › 6. RAG and Agents*; in a book of Parts, the chapters inside them), or a user link.
  Each shows `–` (not started), a progress bar (in progress) or `✓` (mastered). Hidden starter lessons are not listed.
- **Skill map** (top of the conversation): the chapter's 4–10 subskills, each at level 0–5:
  0 unaware · 1 heard of it · 2 can follow along · 3 can do with help · 4 can do on their own · 5 can teach it.
  Rendered as UI bars (not ASCII), updated live, collapsible to one line.
- **Round bar** (always visible, above the skill map): *Round 2 · Closing your gaps*, *Question 4 of 5* and one
  segment per question. Round 1 is the opening. A second try adds nothing: the bar says *Question 4 of 5 · Second try*.
  The server saves where each round ended (`chats.learn.round_ends`, counts of recorded checks); a session saved before
  that had rounds of 10, which stay as they are, and its open round ends under the new rule. A chapter can finish
  mid-round.
- **Second try:** a missed question (wrong, partial or *I don't know*) in the opening or the learning loop is asked again
  at once, easier and narrower. Missed again, the tutor explains it in 2–4 cited sentences and the idea comes back later.
  The first answer is the one that counts: a second try never raises or lowers a level, closes a gap or changes the
  score. None after *Just tell me*.
- **Lessons:** the instructions are the `socratic-tutor` skill word for word (`agents/tutor/skills/`) plus about a dozen
  lines for the app. After the opening the tutor leads: a lesson per subskill, in its own order and style. The app's
  next target is a reminder of what still needs work. Learn runs on gpt-6.3-astra at medium effort and sees the whole conversation.
  Worked examples ("show me first") are gone; ones in older sessions still draw as steps.
- **Your answers:** a button in the chapter's title bar lists every graded answer, newest round first: from the round's
  review, else paired from `chats.learn.checks` and the messages. Grades show at once, in the opening too (the tutor has
  just said what missed). A second try is listed under its question, outside the score.
- **Round review:** opens after the fifth question (and its second try, if missed): the score, then each question with the
  learner's answer, the real answer (cited) and what was missing. The page asks for it with the free button `round_review`: one model call of its
  own (`learn_review.py`) that adds no message and is saved in `chats.learn.reviews`, so *See the review* reopens it.
  It can raise a partial answer it finds complete, never lower a grade. The answer right after it doesn't count toward
  a level or close a gap, because the learner has just read the answers.
- **Phase label:** *Finding your gaps*, *Closing your gaps*, *Final check*, *Mastered*.
- **Buttons under each question:** **I don't know**, **Hint**, **Just tell me** (explains this question only, then
  re-tests it from another angle), and `⋯` with **Harder**, **Easier**, **Start over**.
- **No follow-up chips** in Learn: every tutor turn ends with a question (or the final summary).
- The docked chat is hidden on Learn. A Learn session is a chat of kind `learn`; it appears on Learn, not in the Chats thread list.

#### 3.7.2 Session flow

1. **Pick a chapter.** First time: choose a goal, **Solid (4/5)** (default) or **Full mastery (5/5)**. Returning:
   the session resumes where it stopped; no "save state" step is needed.
2. **Subskills:** the tutor splits the chapter into 4–10 subskills drawn from its sections.
3. **Diagnostic:** 5 questions, one at a time: subskills not asked about yet first, two in one question when there are
   more of them than questions left, then one the learner missed, from another angle. A subskill it never reached stays
   *not placed*. Each wrong or partial answer records a **gap**, the specific idea it missed, and gets a second try; the
   only teaching is the explanation after a missed one. After the fifth, the tutor sums up what the learner knows, the gaps, and where they'll start (the learner can pick another subskill).
4. **Learning loop.** The app names what to ask about next: the weakest subskill with an open gap first, never the
   same one twice in a row (a second try aside), skipping one just missed until an answer on it would count. A gap closes only on a correct,
   unaided answer to a fresh question on it. Open gaps are listed under each subskill on the skill map (hidden during
   the diagnostic).
   - One question per turn; nothing after the question.
   - Questions make the learner predict, explain why, spot the flaw in a plausible wrong claim, apply an idea to a new
     case, or connect two ideas.
   - A missed answer gets one easier, narrower question that exposes the contradiction, not the answer. Missed again, a
     direct explanation, then a re-test later from a different angle.
   - Right answers are sometimes challenged ("are you sure? what about…").
   - Short explanations only for material the learner couldn't work out themselves, always cited from the chapter.
   - Earlier subskills are re-tested without warning (spaced review); a failed review lowers the level.
5. **Final check:** a mixed set with at least one question per subskill, one question that combines them, and a
   **teach-back**: "Explain this chapter to a teammate who hasn't read it, in a few sentences." The tutor plays that
   teammate and asks about each idea the explanation left out, on the spot. Pass → **Mastered**, with a short summary
   of the weakest areas. A wrong answer, or missing the same idea again → back to the loop on that idea; what the
   final check already showed still counts afterwards.
6. **Coming back later:** if the learner returns to a chapter after a day or more, the first question re-tests a
   subskill at level 4 or higher.

#### 3.7.3 Strict levels
Levels must be earned, but a learner who already knows something shouldn't have to grind through it (the **Fast** goal):
- **The diagnostic sets starting levels** from 0 to 3: a correct, unprompted answer to a question of a given difficulty
  starts that subskill at that difficulty. The diagnostic never grants 4 or 5. A subskill it didn't reach starts at 2 on
  its first qualifying check, unless a miss came before; then it climbs from 0.
- **Up to 3:** each qualifying check (correct, without a prompt or hint, not right after the tutor gave the answer)
  raises the level by 1.
- **4 and 5** each need **2 separate qualifying checks** at the level below. Level 5 also needs an edge case handled
  and a clear explanation in the learner's own words.
- Vague or partly correct answers don't count; a failed spaced review lowers the level by 1.
- No flattery: "Not quite — why would X happen if Y were true?" rather than "Great try!".

The server enforces the level rules (§5.9), not just the prompt.

---

## 4. Architecture & Data Model

### 4.1 Overview

```mermaid
flowchart LR
    subgraph Browser["Web App (Amplify)"]
        UI["React shell: Chats · Learn · Knowledge Base · Plan · Settings"]
    end
    subgraph Supabase["Supabase (Free plan)"]
        Auth[Auth JWT<br/>CAPTCHA + email confirmation]
        PG[(Postgres schema tutor:<br/>projects incl. templates, sources, chunks,<br/>chats incl. Learn, attempts, activity_log)]
        PostgREST[PostgREST<br/>RLS + allow-listed RPCs for authenticated<br/>RPCs for tutor_agent]
        Storage[(Storage bucket kb-files<br/>user folders only)]
        EF[Edge Functions<br/>tutor-turn, tutor-wake, tutor-index, tutor-cleanup]
        Cron[Supabase cron]
    end
    subgraph Sandbox["Daytona (443 only, no Storage keys)"]
        API[FastAPI /turn, /index, /health]
        BG[Background indexing<br/>parser subprocess]
    end
    UI -- "Reads (RLS) and RPCs" --> PostgREST --> PG
    UI -- "Upload to own folder, signed download" --> Storage
    UI -- "Chat, index" --> EF
    EF -- "JWT verified, wake,<br/>signed URLs for own files" --> API
    API -- "RPC as tutor_agent" --> PostgREST
    API --> BG
    BG -- "GET/PUT via signed URLs only" --> Storage
    BG -- "Fetch public https pages" --> Web[Public web]
    BG -- "Embed" --> OpenAI[OpenAI embeddings]
    API -- "Chat, quiz, Learn, suggestions" --> LLM[Chat model]
    Cron -- "daily" --> EF
    EF -- "warning emails" --> Resend[Resend]
```

### 4.2 Schema (`schema tutor`)

**Rule:** a field gets its own column only if something filters, joins, constrains, sums or locks on it. Everything else
that is descriptive and set once (or rarely) goes in one `meta jsonb` per table. Every source owns its passages, as
today (`chunks.source_id`, and the `id` search ranks by); nothing is shared between users.

**New tables: 1** (`activity_log`), and today's `usage` goes, so the schema stays at 6 tables. Starter content needs no
tables of its own, Learn sessions are chats, and user state lives in Supabase Auth (§4.2 C).

#### A. Projects, sources, chunks

```sql
ALTER TABLE tutor.projects
  ADD COLUMN user_id uuid DEFAULT auth.uid() REFERENCES auth.users ON DELETE CASCADE,
                                         -- NULL only for templates (CHECK below); created_at already exists (db.py)
  ADD COLUMN template_slug text,         -- set only on starter templates: 'agentic-system-design', 'ai-engineering'
  ADD COLUMN template_id uuid REFERENCES tutor.projects ON DELETE SET NULL,  -- the template a user's copy came from
  ADD COLUMN starter_prompts jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(starter_prompts) = 'array'),
  ADD CONSTRAINT projects_owner CHECK ((user_id IS NULL) = (template_slug IS NOT NULL));  -- after migration (§4.6)
ALTER TABLE tutor.projects DROP CONSTRAINT projects_name_key;

ALTER TABLE tutor.sources
  ADD COLUMN template_source_id uuid REFERENCES tutor.sources ON DELETE SET NULL,  -- set = starter row (L1, L11)
  ADD COLUMN status text NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending', 'indexing', 'ready', 'failed')),
  ADD COLUMN byte_size bigint NOT NULL DEFAULT 0,   -- file in Storage; summed for the file-storage limit
  ADD COLUMN db_bytes bigint NOT NULL DEFAULT 0,    -- passages in the database: estimate while indexing, exact after
  ADD COLUMN version int NOT NULL DEFAULT 1,        -- which chunks search uses (§5.5)
  ADD COLUMN job_started_at timestamptz,            -- lease of the indexing job; stale after 5 min (§5.4)
  ADD COLUMN hidden_at timestamptz,                 -- starter rows are hidden, not deleted (L11)
  ADD COLUMN meta jsonb NOT NULL DEFAULT '{}';
    -- { "collection": "Hello Interview", "sort_order": 3, "parse_mode": "bookmarks|headings|pages|web|web_rendered|web_agent",
    --   "error": "too_big|no_text|fetch_failed|needs_login|timeout|no_storage", "indexed_at": "…" }
-- Existing sources_project_name (project_id, lower(name)) and ingested_at (now meaning "added") stay.
-- Owner comes from the project (no user_id here).

ALTER TABLE tutor.chunks ADD COLUMN version int NOT NULL DEFAULT 1;
DROP INDEX tutor.chunks_source_ord;
CREATE UNIQUE INDEX chunks_source_ver_ord ON tutor.chunks (source_id, version, ord);
```

- **Starter content is ordinary projects** with no owner and a `template_slug`. The owner builds them with today's
  ingest CLI. RLS never shows ownerless rows to users. A user's copy points back with `template_id` and
  `template_source_id`, which **Start from …** and **Restore** use.
- **Storage path is a fixed rule, not a column:** `kb-files/{user_id}/{source_id}.pdf` (or `.md` for a link
  snapshot). The Storage policy and `tutor-index` both check it, so there is nothing to store or spoof. Starter rows
  have no file (L1).

#### B. Chats (including Learn)

```sql
ALTER TABLE tutor.chats
  -- Chips and quiz state for the latest reply (L5, L9)
  ADD COLUMN turn_state jsonb NOT NULL DEFAULT '{}',
    -- { "for_len": 14, "mode": "answer|quiz_question|quiz_grade|learn", "suggestions": [...],
    --   "quiz_section": "Agents and Harnesses › Tool errors", "hint_used": false, "question_ord": 12 }
    -- A quiz question is open when mode = 'quiz_question'; question_ord is its chat_messages row, which the
    -- browser marks (absent on older chats: the latest reply, skipping Hint turns).
  -- Learn mode (L13): a Learn session is a chat of kind 'learn' on one source's chapter
  ADD COLUMN kind text NOT NULL DEFAULT 'chat' CHECK (kind IN ('chat', 'learn')),
  ADD COLUMN learn_source_id uuid REFERENCES tutor.sources ON DELETE CASCADE,
  ADD COLUMN learn jsonb,
  ADD CONSTRAINT chats_learn CHECK ((kind = 'learn') = (learn_source_id IS NOT NULL));
    -- { "chapter": "6. RAG and Agents" | null, "goal_level": 4, "phase": "diagnostic|learning|final|mastered",
    --   "mastered_at": "…",
    --   "subskills": [{ "name", "sections": [section_key…], "level",
    --                   "checks": [{ "result", "kind", "unprompted", "after_explanation", "difficulty", "at" }] }] }
```

All four columns are written only by the server. The Chats thread list shows `kind = 'chat'`; the Learn page shows
`kind = 'learn'`. A new chat type later (e.g. for **Plan**) is one more `kind` value plus its own jsonb if it needs
state. Deleting a source deletes its Learn chats.

#### C. Activity and user state

```sql
-- One row per turn, project creation, visit, seeding or deletion request: the monthly allowances, the site-wide daily
-- cap (replaces today's usage table), last activity and the metrics (§4.5.1, §4.7, §8).
-- user_id has no foreign key, so rows (and retention numbers) survive account deletion; they hold no content.
CREATE TABLE tutor.activity_log (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id uuid NOT NULL,
  kind text NOT NULL CHECK (kind IN ('turn', 'project', 'visit', 'seed', 'delete_request')),
  counted boolean NOT NULL DEFAULT false,   -- uses a monthly allowance
  outcome text NOT NULL DEFAULT 'ok' CHECK (outcome IN ('pending', 'ok', 'failed', 'limit')),
  chat_id uuid,
  created_at timestamptz NOT NULL DEFAULT now(),
  meta jsonb NOT NULL DEFAULT '{}'
    -- turns: { "via": "typed|starter|chip|button", "button": "idk|hint|…", "mode": "…",
    --          "latency_ms": 2400, "input_tokens": 1800, "output_tokens": 350 }
);
DROP TABLE tutor.usage;   -- the daily cap now counts today's 'turn' rows
```

**User state lives in Supabase Auth, not a table of ours.** `auth.users.raw_app_meta_data` holds
`{ "plan": "free|premium", "never_delete": true, "warned_at": "…" }`. Users can't edit it; billing, the owner (for
`test@example.com`) and the clean-up job write it through the Admin API, and `SECURITY DEFINER` functions read it.
Missing keys mean `free`, `false` and not warned. Last activity is the user's latest `activity_log` row; "seeded" is
the existence of a `seed` row.

- **Limit values** come from `tutor.limit_value(plan, name)`, a small immutable SQL function (`messages` 100,
  `projects` 2, `kb_bytes` 25 MB, `file_bytes` 25 MB for `free`). Changing a number is one line in a migration.
  `premium` has none of the four limits (NULL); `tutor.user_plan(uid)` is `premium` only when the plan key is
  exactly `premium`, else `free` (§10).
- **Per-user lock:** functions that check an allowance or a space limit first take
  `pg_advisory_xact_lock(hashtextextended(uid::text, 0))`, so two parallel requests can't both take the last unit.

`attempts` is unchanged: it keys on `(source_id, section_key)`, and each user has their own source rows.

**Indexes:** only one new index, `chunks (source_id, version, ord)`, which replaces today's `(source_id, ord)` (versions
would collide with it) and is what every search uses to find a project's passages. The existing
`sources_project_name` (the agent picks sources by name) and `chunks_tsv` stay. No others in v1; at this size
(hundreds of users) the scans are fast, and each is easy to add when a query gets slow:

| Add later | When |
|---|---|
| `activity_log (user_id, kind, created_at)` | Counting a user's monthly messages gets slow (tens of thousands of rows) |
| `activity_log (created_at)` | The site-wide daily count or the daily clean-up query gets slow |
| `chats (learn_source_id)` | Opening the Learn page or deleting a source gets slow |
| HNSW on `chunks.embedding` | Search latency shows a need (§4.3) |

### 4.3 Search, Citations and Quizzes

- **Searchable sources** of a project: `hidden_at IS NULL` and `status = 'ready'` (or a source being refreshed, whose
  previous version stays searchable), joined on `chunks.version = sources.version`.
- `catalog`, `search_candidates`, `mastery`, `quiz_material` and `section_ref` keep `chunks c JOIN sources s ON
  c.source_id = s.id`, add the version join and the hidden filter, and check `projects.user_id` against the chat's user (template projects are never searched directly).
  `search_candidates` keeps returning `c.id`, which `Store.search` uses for rank fusion (store.py).
- **No vector index in v1:** each search scans one project's passages; a large project is a few thousand, which an
  exact scan handles in milliseconds (as today, db.py). Add HNSW only if search latency shows a need.
- **Source names:** `Catalog.sources` is a name → id map, so names stay unique per project (existing index).
  **Starter rows can't be renamed**, because quiz grading (`section_ref`) and the citation trim below rely on their
  names; user sources can.
- **Collection alias:** "quiz me on Hello Interview" matches `collection`, scoping search or quiz to all lessons in it.
- **Citations:** web hits render `[Source › node path](url)`. For lessons, `node_path` already starts with the lesson
  title, so drop the repeated leading segment: `[Agents and Harnesses › Tool calls](url)`.

### 4.4 Storage (`kb-files`, private)

```text
kb-files/
└── {user_id}/
        ├── {source_id}.pdf     (user PDF)
        └── {source_id}.md      (user link snapshot)
```

- Bucket settings: `file_size_limit = 25 MB` (a safety limit; Supabase Free allows up to 50 MB),
  `allowed_mime_types = {application/pdf, text/markdown}`. Starter content has no files here.

```sql
-- Upload only to {own uid}/{id}.pdf of one of the user's own pending PDF sources
CREATE POLICY kb_user_insert ON storage.objects FOR INSERT TO authenticated
  WITH CHECK (
    bucket_id = 'kb-files'
    AND (storage.foldername(storage.objects.name))[1] = (SELECT auth.uid()::text)
    AND EXISTS (SELECT 1 FROM tutor.sources s JOIN tutor.projects p ON p.id = s.project_id
                WHERE p.user_id = auth.uid() AND s.status = 'pending' AND s.kind = 'pdf'
                  AND storage.objects.name = auth.uid() || '/' || s.id || '.pdf')  -- qualified: sources has "name" too
  );
CREATE POLICY kb_user_select ON storage.objects FOR SELECT TO authenticated
  USING (bucket_id = 'kb-files' AND (storage.foldername(name))[1] = (SELECT auth.uid()::text));
CREATE POLICY kb_user_delete ON storage.objects FOR DELETE TO authenticated
  USING (bucket_id = 'kb-files' AND (storage.foldername(name))[1] = (SELECT auth.uid()::text));
```

- **Downloads:** the browser calls `createSignedUrl('{uid}/{source_id}.pdf', 60, { download: name })` with the
  user's JWT. Starter rows have no file, so there is nothing to sign.
- **Daytona (L12):** `tutor-index` verifies the JWT, loads each source and checks its project belongs to the caller,
  builds the path from the caller's uid and the source id (never from the request), reads the real object size, and
  with the Supabase service key (held by the Edge Function, never by Daytona) mints a signed download URL (1 hour)
  for a PDF or a signed upload URL with `upsert: true` for the `.md` snapshot (Supabase signed upload URLs last
  2 hours). Daytona holds no Storage key; it still holds its `tutor_agent` database key and the OpenAI key, as today.

### 4.5 RLS, Grants and Limits

**Tables** (ownership is always `projects.user_id = auth.uid()`; template projects have no owner, so no user sees
them directly)

| Table | Browser (`authenticated`) | Notes |
|---|---|---|
| `projects` | `SELECT`, `UPDATE (name)`, `DELETE` on own rows | **No `INSERT`**: projects are created only by `create_project(name)` (checks the monthly allowance) and the starter functions. |
| `sources` | `SELECT`; `INSERT (project_id, name, kind, origin, byte_size)`; `UPDATE (name)` and `DELETE` only where `template_source_id IS NULL`; all in own projects | Insert `WITH CHECK`: own project and `can_add_source(byte_size)` (pending-source cap, file storage for the declared size, knowledge base space left, §4.5.1). Every other column is set by defaults or server RPCs. Starter rows are hidden with `hide_source()`, never deleted or renamed. |
| `chunks` | None | Only `SECURITY DEFINER` functions and `tutor_agent`. |
| `chats` | `SELECT`; `INSERT (user_id, project_id, title)`; `UPDATE (title)`; `DELETE`; own rows, own project | `kind`, `turn_state`, `learn_source_id`, `learn`, `busy_until` and `history` are written only by server RPCs, so a learner can't set their own levels. Learn chats are created by `start_learn_session()`. |
| `attempts` | As today (`SELECT` own) | Unchanged. |
| `activity_log` | None | Read through `my_usage()`. |

**Functions the browser may call** (all `SECURITY DEFINER`, all take the caller from `auth.uid()` and never a user id
argument, each with an explicit `GRANT EXECUTE … TO authenticated`; `functions.sql` revokes everything else from
`authenticated`):
`ensure_starter_projects()`, `create_project(name)`, `start_from_template(slug)`, `hide_source(source_id)`,
`restore_starter_sources(project_id)`, `start_learn_session(source_id, chapter, goal_level)`, `my_usage()`,
`delete_my_account()` (writes a `delete_request` row; the clean-up job deletes the account at its next run, §4.7). Internal helpers such as
`copy_template`, `use_allowance`, `can_add_source` and `limit_value` are not granted to `authenticated`. Everything
the agent server calls stays granted to `tutor_agent` only.

**Security tests gate steps 2 and 5** (§9): with two users, every table and RPC above is checked for read, write,
update and delete of the other user's rows, and every Storage path for upload, download and delete.

#### 4.5.1 Limits (L10): the standard set

Every limit belongs to one of four kinds, each with one counting rule. The four user limits come from
`limit_value(plan, name)`; safety limits and backstops are constants or settings in code.

| Kind | Limit | Free value | Counts | Doesn't count |
|---|---|---|---|---|
| **Monthly allowance** (per user, resets 00:00 UTC on the 1st) | Messages | 100 | Every answered turn in Chats or Learn, including chips, starters, **Just tell me**, **Harder**, **Easier** | Failed turns; **I don't know**, **Hint**, **End quiz** |
| | New projects | 2 | Every project created with `create_project` | Starter projects (seeded, migrated, or **Start from …**) |
| **Total per user** (frees up when things are deleted) | Knowledge base size | 25 MB | Database size (passage text + embeddings) of the user's own PDFs and links, across all projects; about 2,500 passages | Starter content; the files themselves |
| | File storage | 25 MB | Bytes in Supabase Storage: the user's uploaded PDFs and link snapshots, including uploads still pending | Starter content (not in Storage) |
| **Safety** (per file or request; not shown as an allowance) | File size | 25 MB (bucket) | | |
| | Pending sources | 10 per user; a pending source older than 30 min is failed and its file deleted | | |
| | Link fetch | https on port 443 only, 5 MB, 15 s | | |
| | PDF parse | 2,000 pages, 60 s, in a subprocess | | |
| | Chat turn | 100 s | | |
| | Hint | Once per open question | | |
| | Chips / starter prompts | 3 / 2, each ≤ 80 characters | | |
| **Site-wide backstop** | Turns per day | 1,000 (`TUTOR_DAILY_LIMIT`, existing; counts today's `turn` rows that reached the model, even failed ones; replaces the `usage` table) | | |
| | Supabase capacity | Alert at 80%. At 95% of 1 GB Storage or 500 MB database, uploads and starter seeding pause and the owner is alerted (Supabase makes an over-limit Free database read-only, which would stop chat for everyone). New users then see "Starter content is temporarily unavailable" and get it from **Start from …** later. | | |
| | Sign-ups | CAPTCHA and email confirmation (Supabase Auth), so throwaway accounts can't fill the database | | |

**Standard rules**

1. **Allowances are used only on success.** `use_allowance(kind)` inserts an `activity_log` row with
   `counted = true, outcome = 'pending'` when the work starts; the row becomes `ok` on success or `failed` on failure,
   and only `pending` and `ok` rows count. It takes the per-user advisory lock (§4.2 C) first, so two parallel
   requests can't both take the last message.
2. **Deleting never refunds a monthly allowance** (the log stays); **deleting does free space** (space is computed
   from the sources that exist).
3. **Checked once, on the server, before the work starts:**
   - Messages: `claim_chat` calls `use_allowance('turn')` (free buttons log a row with `counted = false`).
   - Projects: `create_project(name)` calls `use_allowance('project')`.
   - Knowledge base size: `sum(db_bytes)` over the user's sources with `template_source_id IS NULL`. The insert
     policy only checks that some space is left. The real check is `reserve_source_bytes(source_id, estimate)`,
     called by `/index` after parsing and **before embedding** (estimate = passages × 10 KB), under the same per-user
     lock, so parallel jobs can't overshoot; it writes the estimate into `db_bytes`, and the commit replaces it with
     the exact size.
   - File storage: `sum(byte_size)` over the same sources, pending ones included. The insert policy checks the
     declared size fits (same lock), so the space is held before the upload starts; `tutor-index` replaces it with
     the real object size and fails the source if it no longer fits. A link's snapshot is checked after fetching,
     before upload.
   - The browser checks the same numbers first only to show the message sooner; it is never the enforcement.
4. **One error shape** for request-time limits (messages, projects, file storage on insert):
   `429 { "error": "limit", "limit": "messages", "used": 100, "max": 100, "resets_on": "2027-01-01" }`, where `limit`
   is the `limit_value` name. The knowledge base size is checked in the background, so it shows as a failed source
   with `meta.error = 'too_big'` instead.
5. **One UI pattern**, always counting what is **left**:
   - "{left} of {max} {thing} left {this month}": "87 of 100 messages left this month", "1 of 2 new projects left this
     month", "12.6 of 25 MB left", "Files: 18.2 of 25 MB left".
   - At the limit: "You've used all {max} {thing} this month. More on {date}." or "Not enough space left
     ({left} of 25 MB). Remove a source to make room."
   - **Profile** lists all four user limits with reset dates. Each Knowledge Base row shows its own size.
   - Near each action: messages under the chat input, both space limits in the Knowledge Base header and the Add
     Sources dialog, projects in the New project dialog.
6. **Safety limits** fail the single file or request with a specific reason ("This PDF is over 25 MB. Try splitting or
   compressing it.") and are not shown as allowances.

### 4.6 Seeding and Migration

#### Templates
Each starter is an ordinary project with `user_id = NULL` and a `template_slug`, built by the owner with the ingest
CLI (`tutor ingest --template agentic-system-design …`). Lesson order and collection go in each source's `meta`.

#### New users: `ensure_starter_projects()`

Called by the shell on every app load. It records activity every time and seeds only the first time.

```sql
CREATE OR REPLACE FUNCTION tutor.ensure_starter_projects()
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, pg_temp AS $$
DECLARE uid uuid := auth.uid();
BEGIN
  IF uid IS NULL THEN RAISE EXCEPTION 'unauthenticated'; END IF;
  PERFORM touch_activity();                                          -- §4.7
  IF capacity_paused() THEN RETURN; END IF;                          -- §4.5.1; seeded on a later load
  PERFORM pg_advisory_xact_lock(hashtextextended(uid::text, 0));    -- per-user lock (§4.2 C)
  IF EXISTS (SELECT 1 FROM activity_log WHERE user_id = uid AND kind = 'seed') THEN RETURN; END IF;
  INSERT INTO activity_log (user_id, kind) VALUES (uid, 'seed');
  PERFORM copy_template(uid, 'agentic-system-design');               -- the only starter for new users (L6)
END $$;
```

`copy_template(uid, slug)` (internal) copies the template project (name, `starter_prompts`) with `template_id` set, then each of its sources
with `template_source_id` set, `status = 'ready'` and the same `meta`, then each source's passages: one
`INSERT INTO chunks (…) SELECT …` that lists the columns and leaves out `id` and the generated `tsv`; nothing is
re-embedded. `start_from_template(slug)` calls it for a template the user doesn't currently have: **Agentic System
Design** for everyone, and **AI Engineering** only for accounts created before the migration (`auth.users.created_at` before
the migration date, a constant in the function).

#### Existing users (L7), one transaction, rehearsed on a copy of the database first
1. Turn today's two shared projects into templates: set `template_slug` on each. Split Hello Interview's one source
   into **11 sources**, one per lesson, moving each passage by its `section_key` (the lesson URL as `web.py` stores
   it), with course order and collection in `meta`.
2. Insert a `seed` and a `visit` row in `activity_log` for **every** `auth.users` user, so everyone starts with a full
   45 days. The owner sets `never_delete` in `test@example.com`'s `app_metadata` (Admin API or dashboard).
3. For every existing user (including the owner): `copy_template` for both templates.
4. Move each user's chats to their own copy of the project they were in.
5. Re-point each user's `attempts`: from the old Hello Interview source to that user's lesson source whose passages
   have the same `section_key`; from the old *AI Engineering* source to that user's *AI Engineering* source.
6. Add the `projects_owner` check (only templates have no owner).
7. Check per user that chat and attempt counts match before and after; then re-run the judged evals for both projects
   (§8.2).
8. Show existing users an in-app notice of the new limits and the 45-day rule the first time they load the app.

**Restore (L11):** `restore_starter_sources(project_id)` clears `hidden_at` on the user's hidden starter rows (their
passages were kept) and re-adds any template source that is missing (copying its passages again; at most once per
source per day). Restored rows keep their quiz history.

### 4.7 Account Activity and Inactive-Account Deletion (L14)

**Why:** each account holds at least its copied starter passages (~2 MB) plus what the user added. On the Supabase Free
plan (500 MB database, 1 GB files) accounts that never come back would eventually fill the database, and Supabase
puts an over-limit Free database into read-only mode, which would stop chat for everyone.

#### Recording activity
- **Last activity** = the user's latest `activity_log` row (any kind), or `auth.users.created_at` if there is none.
- Turns, project creations and seeding already write rows. `tutor.touch_activity()`, called on **every app load**
  (inside `ensure_starter_projects()`), adds a `visit` row when the user's latest row is more than an hour old.
- Supabase's `auth.users.last_sign_in_at` is not enough: a remembered session refreshes its token without a new
  sign-in.

#### States

| State | Rule | What happens |
|---|---|---|
| **Active** | Activity in the last 45 days | Normal. At day 38 a warning email (below). |
| **Stale → deleted** | 45 days or more without activity, plan `free`, not `never_delete`, warned at least 6 days ago with no activity since | The account and everything in it are deleted at the next daily run. |
| **Premium** | Any | Never deleted. If premium ends, the account is free again and the 45-day clock counts from its last activity. |
| **Deleted on request** | **Settings → Delete my account** (writes a `delete_request` row) | Same deletion, at the next run, no warning. |

#### Warning email (day 38)
- The daily `tutor-cleanup` run emails free accounts with 38–44 days of inactivity that have no `warned_at`, or one
  older than their last activity (they came back since): "Your Tutor account will be deleted on {date} because it
  hasn't been used. Sign in to keep it." It links to the app's fixed URL (no sign-in token in the email) and sets
  `app_metadata.warned_at` through the Admin API. Coming back needs no write: any activity after `warned_at` cancels
  the warning.
- Sent through Resend: `RESEND_API_KEY` is an Edge Function secret; the owner verifies the sending domain once, with
  SPF, DKIM and DMARC. Supabase Auth's own emails move to the same provider (custom SMTP), since the built-in sender's
  low hourly limit would block sign-ups.
- If sending fails, the run retries on the next days; after 3 failed days (for example a bounced or fake address)
  `warned_at` is set anyway, so undeliverable accounts don't stay forever.
- The sign-up page and **Settings** state the rule: "Free accounts inactive for 45 days are deleted."

#### Deletion job (`tutor-cleanup`, daily, Supabase cron)
- **Who can call it:** only the cron job, which sends a secret header the function checks (`verify_jwt` alone would let
  any signed-in user call it). Dry-run results go to the function log only.
- **Steps:**
  1. Select up to 50 users who asked to be deleted, or whose plan is `free`, who aren't `never_delete`, whose last
     activity is more than 45 days ago, and whose `warned_at` is more than 6 days ago and after their last activity.
  2. Re-check each one just before deleting (they may have come back).
  3. Delete their Storage files: list `kb-files/{user_id}/`, page by page, and remove every object. If any removal
     fails, skip the user this run (Supabase won't delete an auth user who still owns Storage objects).
  4. Delete the user with `auth.admin.deleteUser`. `ON DELETE CASCADE` removes their projects, sources, passages,
     chats (Learn included) and attempts; `activity_log` rows stay (no content, no foreign key).
  5. Log counts (users, bytes, passages removed).
- **Safety:** at most 50 deletions per run. If more than 20 accounts **and** more than 20% of free accounts are
  eligible at once, the run stops and alerts the owner, who approves it by setting a flag (this catches a bug that
  loses activity rows). Premium and `never_delete` accounts are never selected.
- The same run also removes orphans: Storage objects with no matching source, and sources stuck in `pending` for more
  than 30 minutes (with their files).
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

    U->>DB: INSERT sources (project_id, name, kind, origin, byte_size) — pending cap and space checked; path set by trigger
    U->>S: PUT {uid}/{source_id}.pdf (policy: own pending source)
    U->>EF: POST { project_id, source_ids }
    EF->>EF: Verify JWT; check ownership, path prefix and real size; check site capacity; mint signed URLs; wake Daytona
    EF->>API: POST /index { user_id, sources: [{ id, kind, get_url | origin, put_url }] }
    API-->>EF: 202
    loop Each source
        API->>DB: RPC claim_source(source_id, user_id) — sets indexing and job_started_at (the lease)
        API->>API: Download PDF (signed URL) or fetch page (SSRF guard)
        API->>API: Parse in a subprocess, chunk (500/50)
        API->>DB: RPC reserve_source_bytes(source_id, job_started_at, passages × 10 KB) — fails as too_big if no space
        API->>AI: Embed in batches of 100
        API->>DB: RPC stage_source_chunks(source_id, job_started_at, batch) × N (written as version + 1)
        opt Link
            API->>S: PUT snapshot.md (signed upload URL, upsert)
        end
        API->>DB: RPC commit_source_index(source_id, job_started_at) — swap version, exact db_bytes, ready
    end
    U->>DB: Poll sources every 3 s while pending/indexing
```

### 5.2 PDF Parsing
Parsing runs in a **subprocess** with a 2,000-page and 60-second limit, so a malformed or huge PDF can't stall chat or
reach the server's secrets.
1. **Bookmarks present:** today's `read_pdf` + `build_nodes`, unchanged (keeps *AI Engineering* citations and evals
   identical). `meta.parse_mode = 'bookmarks'`.
2. **No bookmarks:** split by Markdown-style headings if `pypdf` text shows them (`'headings'`), else group pages
   (`Pages 1–5`, `'pages'`), so citations and quiz sections still work.
3. **No text** (< 50 non-space characters): fail with `no_text`, "No selectable text found (this PDF may be a scanned
   image)."

### 5.3 Links
> **Changed 2026-12-19 (owner's decision).** The Daytona sandbox stays on the free tier, which reaches only a few hosts
> (GitHub, OpenAI, Supabase), so it can't fetch links. The `tutor-index` Edge Function now fetches each link's page
> and sends it to the sandbox's `/index`; the sandbox never goes to the open web and runs no browser. The Playwright
> render, the crawl agent and the guarding proxy are gone, so pages whose article is built by scripts, or hidden
> behind a cookie wall or "Read more", are not supported and fail as `needs_login`.

1. **https only, port 443**; the dialog says so.
2. **SSRF guard** (`supabase/functions/_shared/fetch.ts`, in `tutor-index`): resolve the name (A and AAAA, with
   `Deno.resolveDns`) and refuse if any address is private, loopback, link-local, CGNAT, unspecified, multicast,
   reserved, metadata (169.254.169.254, fd00:ec2::254) or IPv4 inside IPv6 (only global unicast 2000::/3 passes, minus
   Teredo, 6to4 and documentation); IP literals in any notation (the URL parser normalizes them); follow redirects
   by hand and re-check every hop, at most 5; stop reading at 5 MB while streaming (`Accept-Encoding: identity`);
   15 s for the whole fetch, DNS included. Residual risk: Deno's `fetch` resolves the name again and can't be pinned
   to the checked address, so a rebinding window of milliseconds remains between check and connection. At most 4
   pages at once per call, each sent to `/index` as soon as it's in, so memory and the 150 s wall clock hold for 20
   links. A fetch failure is sent instead of the page, and the sandbox fails the source with it (`blocked_address`,
   `http_404`, `timeout`, ...).
3. **Extract** (`'web'`): `trafilatura.extract` on the page's text. Under 200 characters: fail with `needs_login`,
   "Couldn't read this page: it may need a login or JavaScript."
4. **Snapshot:** wrap in the front matter `web.py` expects (`title`, `url`, `captured_at`), upload via the signed URL,
   set the source name to the page title (de-duplicated), parse with `web._page_nodes()`.

### 5.4 Statuses and Stale Jobs
- `sources.status`: `pending` (row created) → `indexing` (claimed) → `ready` / `failed` (with `meta.error`).
- `claim_source` sets `job_started_at`, which is the job's lease. Every later RPC (`reserve_source_bytes`,
  `stage_source_chunks`, `commit_source_index`) must present it, so a slow job that was taken over can't write into
  the new job's version.
- **Stale jobs:** a source still `indexing` after 5 minutes can be claimed again (same pattern as
  `chats.busy_until`); the new claim deletes the abandoned version's partial passages.
- **Retry** (failed source) and **Refresh** (link) send the source to `tutor-index` again.

### 5.5 Version Swap and Clean-up
- A refresh or retry writes its passages as `version + 1`. `commit_source_index` sets `version` to it, status
  `ready`, the exact `db_bytes` and `meta.indexed_at`, and deletes the older version's passages, in one transaction, so
  search switches from old to new content at once and never sees a half-written version.
- **Deletes:** passages cascade with their source. The browser deletes the source's Storage files after deleting the
  row; the daily clean-up removes any it missed (§4.7). Deleting never wakes Daytona.
- **Quiz history:** attempts key on `source_id` + `section_key`; a refresh keeps the source id. If a refreshed page
  drops a section, its old attempts no longer show in mastery (same as today).

### 5.6 Project Starter Prompts
- Generated from the project's catalog (source names and chapters, not passage text) in one small structured call: exactly 2 prompts, ≤ 80 characters, different from the 3 general starters.
- **When:** after an `/index` batch finishes with nothing left pending in the project. **Not** on delete: deleting one of the user's own indexed sources clears the project's prompts (a trigger, `sources_deleted`), so the empty chat shows only the 3 general starters (a starter project goes back to its template's prompts) until the next indexing run refreshes them (if two runs race, the last write wins). Deleting a source never wakes Daytona.
- **Validation:** strings only, trimmed, deduplicated; if fewer than 2 survive or the call fails, keep the old prompts.
- **Write:** `set_starter_prompts(project, prompts)`, granted to `tutor_agent` only.
- Starter projects ship with owner-reviewed prompts.

### 5.7 Turn API

```text
Browser ── POST tutor-turn { chat_id, text?, via, button? } ──► Edge Function (JWT → user_id)
        ── POST /turn { chat_id, text?, user_id, via, button? } ──► FastAPI

200:
{
  "reply": "Tool calls let the agent act…  [Agents and Harnesses › Tool calls](url)",
  "chat_id": "5b0c…",
  "mode": "answer",                 // "answer" | "quiz_question" | "quiz_grade" | "learn"
  "suggestions": ["Quiz me on tool use", "Compare tool use with planning", "Go deeper: tool errors"],
  "quiz_section": null,             // e.g. "Agents and Harnesses › Tool errors" when mode = quiz_question
  "messages_left": 86,
  "learn": null                     // { phase, subskills, goal_level } in Learn chats (§5.9)
}
429: { "error": "limit", "limit": "messages", "used": 100, "max": 100, "resets_on": "2027-01-01" }   // §4.5.1
```

- `via` is `typed`, `starter`, `chip` or `button`; it is logged for metrics.
- **Buttons are ids, not text:** `button` is one of `idk`, `hint`, `end_quiz` (quiz and Learn), `just_tell_me`,
  `harder`, `easier`, `start_over` (Learn). The server writes the fixed message for each, so a typed message can never
  pass as a free button.
- **Free buttons** (`idk`, `hint`, `end_quiz`) don't use a message. The server accepts them only while a question is
  open (`turn_state.mode` is `quiz_question`, or a Learn chat whose last turn asked a question), `hint` only once per
  question (`turn_state.hint_used`). The site-wide daily cap is the backstop.
- `end_quiz` and `start_over` make no model call: `end_quiz` closes the quiz and returns a short fixed reply ("Quiz
  ended. Ask anything, or start another quiz."); `start_over` resets the Learn session.

### 5.8 How Quiz State Is Decided

The server decides from the tools the agent called in the turn, not from the reply's formatting. `start_quiz` and
`record_grade` set flags on the turn's `Deps` when they **succeed** (not when they return "no section matches" or
raise `ModelRetry`), and the server reads those flags after the run:

| Tools that succeeded this turn (last quiz tool wins) | Question open after | `turn_state.mode` | Chips |
|---|---|---|---|
| `start_quiz` | Yes (new question: `hint_used = false`, `question_ord` = this reply's row) | `quiz_question` | None (quiz buttons instead) |
| `record_grade` | No | `quiz_grade` | Yes |
| Neither, quiz open (follow-up question or Hint) | Yes | `quiz_question` | None |
| Neither, no quiz open | No | `answer` | Yes |
| `button: end_quiz` | No | `answer` | None until the next reply |

`chats.turn_state` (mode, quiz section, hint used, suggestions and the history length they belong to) is saved with
the reply, so
reloads and both chat surfaces show the same state.

**Agent prompt changes needed** (to review before building): handle the Hint message (a hint without the answer, no
tool call) and the I don't know message (explain with a citation, then `record_grade` with 0).

**Suggestion generation:** structured output in the same turn (`output_type = TutorTurn { reply, suggestions }`) or a
delimited trailing block, decided by a spike in step 1. Structured output stores the reply as a tool-call part, which
the `chat_messages` view (`db.py`) drops today, so that option also changes the view to read the reply from it; the
trailing block is stripped from the text before it is saved. Suggestions are validated server-side (≤ 3, ≤ 80 chars);
invalid ones become `[]` and never fail the turn. When `mode = quiz_question`, suggestions are dropped.

### 5.9 Learn Mode Agent (L13)

> Replaced on 2027-01-01: see the note in §3.7.

- **Starting a session:** `start_learn_session(source_id, chapter, goal_level)` creates a chat with `kind = 'learn'`,
  `learn_source_id` and `learn` set, or returns the user's existing one for that chapter (under the per-user lock, so two clicks can't
  create two). Chapters are keyed by `learn_source_id` plus `learn.chapter` (the PDF chapter title, or `null` for a
  lesson or link), so renaming a user source doesn't lose progress. Deleting the source deletes its Learn chats.
- **Separate system prompt** adapted from the `socratic-tutor` skill (teaching loop, strict evaluation, mastery).
  The skill's "confirm intent" step is dropped (picking a chapter is the intent) and so is "save state" (sessions are
  saved automatically).
- **Grounded in the chapter:** `search_sources` is locked to the session's source and chapter. Explanations cite
  passages; questions and expected answers must come from the chapter, not the model's general knowledge.
- **Tools:**
  - `set_subskills(subskills)`: once, at the start; 4–10 names, each tied to the chapter's `section_key`s.
  - `record_check(subskill, result, kind, unprompted, after_explanation)`: after every answer. `result` is
    `correct`, `partial` or `wrong`; `kind` is `diagnostic`, `practice`, `review`, `edge` or `teach_back`;
    `diagnostic` checks also carry the question's difficulty (1–3).
    A wrong or partial answer must name its `gap` (at most 160 characters, never the right answer: the learner sees
    it); `tests_gap` says which open gap a question tested.
    In `diagnostic` and `learning` a miss is saved with `retry_due` (unless the learner pressed *Just tell me*), and the
    next answer on one of its subskills with `retry`: it counts toward no round, level or gap.
  - `set_phase(phase)`: `learning` after the diagnostic; `final`; `mastered`.
- **Server-side rules** (code, not prompt), applying §3.7.3: levels are computed from the recorded checks, never set
  by the model, and so are the open gaps and the next target. `learning` is allowed only after 5 diagnostic
  questions with no second try pending, `final` only when every subskill is at the goal and no gap is open. `mastered` is allowed
  only when, after entering `final`, every subskill has a correct check, a teach-back was given and no gap is open; it sets `mastered_at`.
  In `final`, an unhelped correct follow-up closes a gap at once (no spacing: the subskill is already at the goal); a
  `wrong` check, or a follow-up missed again, moves the session back to `learning`. The model can't make that move.
  This makes "levels are earned" hold even if the model drifts.
- **Turn response** carries `learn: { phase, subskills, goal_level }` so the UI redraws the map after each turn.
- **Message limit:** Learn shares the same 100 messages a month as Chats. **I don't know** and **Hint** are free,
  as in quizzes; **Just tell me**, **Harder** and **Easier** count. A Learn chapter takes roughly 15 (expert) to 60
  (novice) messages; the evals measure it (§8.2).

---

## 6. Alternatives Considered

| Topic | Chosen | Rejected and why |
|---|---|---|
| Starter content storage | **Copied into each user's passages (L6–L8)** | Shared indexes (earlier draft of rev 4): saves ~2 MB per user, but adds hashing, reuse, waiting jobs and clean-up of unused indexes. Space is not the bottleneck. Global read-only projects: users can't hide lessons or delete. |
| Re-indexing | **Version number per source, swapped on commit** | Build a new shared index and repoint (dropped with shared indexes). Delete then re-insert: search sees an empty source mid-refresh. |
| User state | **`auth.users.app_metadata` + `activity_log`** | A `tutor.users` table: a second user table to keep in sync with Auth, plus a sign-up trigger to create its rows. Adding columns to `auth.users`: Supabase manages that schema. |
| Learn sessions | **Columns on `chats`** | A `learn_sessions` table: a session is always exactly one chat, so a second table only adds a join, RLS rules and grants. |
| Starter download protection | **No starter files in Storage** | Flag + trigger + view + "no policy on templates/*" (rev 3): three rules that must agree. |
| Seeding | **Idempotent RPC on app load, gated by a `seed` row** | Copying starter content inside an `auth.users` trigger: a failure there blocks all sign-ups. |
| Upload path | **Browser → Storage, single request** | Proxy through Edge Function: body limits, wakes Daytona first. TUS: non-goal. |
| PDF parsing | **`pypdf` + page/heading fallback, in a subprocess** | Docling/Marker: heavy models on a CPU sandbox. Cloud PDF APIs: new vendor, user files leave. |
| Link extraction | **`trafilatura` on the page `tutor-index` fetched (§5.3; the Playwright render and agent crawl were dropped 2026-12-19 with the Daytona free tier)** | Jina Reader: sends users' URLs to a third party. Firecrawl: paid. Playwright for every link: slow and heavy when most pages don't need it. |
| Storage access from Daytona | **Signed URLs from `tutor-index` (L12)** | Service key on Daytona: bypasses all Storage policies. |
| Background jobs | **FastAPI `BackgroundTasks` + stale-job takeover with a job token** | `pgmq` + worker: needs an always-on worker. Celery + Redis: new infrastructure. |
| Quiz state | **Server decides from tool flags (§5.8)** | Parsing the reply text: breaks when the model changes its wording. |
| Free buttons | **Button ids, server-written text** | Client sends the text: any typed message could pass as a free button. |
| Starter prompts | **Precomputed, refreshed after indexing** | Generate on page load: latency and cost on every empty chat. |

---

## 7. Risks

| Risk | Mitigation |
|---|---|
| **Supabase Free fills up** (1 GB files, 500 MB database for the whole site) | Free-plan limits: 25 MB of database and 25 MB of files per user; inactive free accounts deleted (L14); CAPTCHA and email confirmation on sign-up; uploads and seeding pause at 95%, before Supabase turns the database read-only. |
| **Starter copies fill the database** (~2 MB per account, ~15 MB for existing users with *AI Engineering*) | About 200 accounts active in the last 45 days fit (plus premium), less whatever users add. Alert at 80%; if active accounts alone approach it, move to a paid plan. |
| **One user reads or overwrites another's files** | File paths are a fixed rule (`{uid}/{source_id}`), never sent by the browser; Storage policies check the user's folder and an own pending source; `tutor-index` builds the path itself before minting a URL; two-user security tests gate steps 2 and 5. |
| **An active user's account is deleted by mistake** | Activity recorded on every app load and turn; re-check right before deleting; at most 50 per run; the run stops above 20 accounts and 20% of free accounts until the owner approves; `never_delete` for test and owner accounts; no deletion until a warning went out at least 6 days earlier. Deletion cannot be undone. |
| **Free buttons abused for model calls** | Button ids with server-written text; only while a question is open; one Hint per question; the site-wide daily cap as a backstop. If abuse shows up in `activity_log`, add a per-user daily limit then. |
| **Embedding and chat cost** | 100 messages/month and a 25 MB knowledge base per free user; existing site-wide daily cap stays. |
| **Migration breaks existing chats or quiz history** | One transaction, rehearsed on a copy; per-user chat and attempt counts must match before and after. |
| **Per-lesson split changes agent behavior** | Collection alias, citation trim, fixed lesson names; re-run the judged evals. |
| **Quiz mode stuck open** | **End quiz** always visible while open; a new `start_quiz` replaces the open question. |
| **Daytona sleeps mid-index** | 5-minute stale-job takeover with a job token; Retry; keep the sandbox awake while jobs run. |
| **Signed URL expires before a queued job runs** | 1-hour download URLs; on 403 the source fails with "Upload expired, retry". |
| **SSRF through links** | Fetched only by `tutor-index` (`_shared/fetch.ts`): every resolved address checked, manual redirects re-checked per hop, https on 443 only, 5 MB, 15 s; a millisecond rebinding window remains because `fetch` re-resolves (§5.3). |
| **Prompt injection in linked pages** | No agent reads a page while indexing any more (the crawl agent is gone); page text reaches the tutor only as retrieved passages, like any source. |
| **Malicious or huge PDFs** | Parsed in a subprocess with page and time limits; 25 MB file limit. |
| **Orphaned files and stuck uploads** | Pending sources fail after 30 minutes and their files are deleted; the daily clean-up removes Storage objects with no source row. |

---

## 8. Success Metrics

### 8.1 Product Metrics

All metrics come from existing tables plus `activity_log` (§4.2); no analytics vendor needed. Targets are starting
guesses, to be reset after the first two weeks of data. A user's **first session** is the 24 hours after their `seed` row.

| Area | Metric | Source | Starting target |
|---|---|---|---|
| **Activation** | New users who send a message in their first session | `activity_log` (`seed` and `turn` rows) | ≥ 60% |
| **Retention** | Users who chat again within 7 days of their first message; accounts active in the last 45 days | `activity_log` (survives deletion), `activity_log` latest row | ≥ 25% return in 7 days |
| **Account clean-up** | Accounts deleted per month; accounts that came back after the warning; warning emails that failed | `tutor-cleanup` logs (came back = warned − deleted) | Report |
| **Learning** | Weekly active users who answer at least 1 quiz question | `attempts` | ≥ 30% |
| **Quiz completion** | Quiz questions that get graded (not ended or abandoned) | `activity_log.meta` (mode, button) | ≥ 70% |
| **Guidance** | First messages from a starter prompt; replies whose chips are clicked | `activity_log.meta.via` | Measure first |
| **Adding content** | Users who add at least 1 source in their first week | `sources` | Measure first |
| **Indexing success** | Sources that reach `ready`, by `parse_mode` (bookmarks, headings, pages, web, web_rendered, web_agent) | `sources.status`, `meta.parse_mode`, `meta.error` | ≥ 95% |
| **Speed** | Time from source created to `ready`, p50 / p95, including Daytona wake-up | `sources.ingested_at`, `meta.indexed_at` | < 60 s / < 3 min |
| **Turn latency** | p50 / p95 | `activity_log.meta.latency_ms` | No worse than today |
| **Answer quality** | Existing judged evals (accuracy, time, cost) | `agents/tutor` evals | No drop |
| **Cost** | Model + embedding cost per weekly active user | `activity_log.meta` tokens; embedding tokens estimated from passage counts | Set after week 1 |
| **Learn** | Weekly active users who start a Learn session; chapters mastered per learner; median messages and minutes to mastery; sessions resumed after a break | Learn chats (`learn.mastered_at`, `created_at`), `activity_log` | Measure first |
| **Depth** | Teach-back pass rate in final checks; spaced-review pass rate when a mastered chapter is revisited a week or more later | `chats.learn` checks by `kind` | Measure first; review pass rate ≥ 70% |
| **Limits** | Users who hit each limit (messages, projects, knowledge base, files) | `activity_log.outcome = 'limit'`, `sources.meta.error` | Watch: many hits = pricing signal (§10) |
| **Capacity** | Supabase Storage and database used vs Free limits; database used per account | Supabase usage | Alert at 80%; uploads and seeding pause at 95% |

### 8.2 AI Evals

Accuracy, time and cost are recorded for every run, as for the existing tutor evals (`agents/tutor/README.md`,
"Evals"). Cases tailored to the copyrighted sources stay in `agents/tutor/data/` (gitignored); only scores are
committed. Chat, simulated learner and judge run on the Codex subscription, not paid API keys.

#### Existing evals (keep green)
- **Retrieval** (`evals-ai-engineering-retrieval.json`): hit@1, hit@6, MRR.
- **Answer** and **judged** (`evals-ai-engineering-judged.json`, `evals-agentic-judged.json`): citations, "not
  covered", quiz start. Re-run after the per-lesson split, the per-user migration and the turn output change.

#### New: chips and quiz mode (step 1)
- **Quiz state:** scripted conversations for every row of the §5.8 table; `turn_state.mode` and the open question must match exactly.
- **Hint:** the hint must not contain the expected answer (judge, against the passage the question came from).
- **Chips:** ≤ 3, ≤ 80 chars, grounded in the reply (judge), none while a question is open.

#### New: link extraction (step 6)
- A fixed list of public pages of each kind (plain article, JavaScript-rendered, cookie wall, "Read more"): the text
  extracted must contain the page's key paragraphs (judge against a saved copy), and each must use the cheapest step
  that works.
- SSRF cases (private IPs, redirects to them, IPv6 forms, a page whose scripts call internal addresses) must all be
  blocked.

#### New: Socratic tutor (Learn mode)

> Retired on 2027-01-01 with the grades and levels it measured: see the note in §3.7.

**Chapters under test**

| Project | Chapters |
|---|---|
| Agentic System Design | LLM Fundamentals, Context Engineering, RAG, Agents and Harnesses, Evals (the 5 core-concept lessons) |
| AI Engineering | Ch. 2 Understanding Foundation Models, Ch. 5 Prompt Engineering, Ch. 6 RAG and Agents |

**Simulated learners** (one model plays the learner from a profile the tutor never sees). For every answer, the
learner also writes a hidden label, `correct`, `partial` or `wrong`, that the tutor never sees.

| Persona | Profile | What it tests |
|---|---|---|
| **Novice** | Knows nothing beyond the chapter title; answers honestly, says "I don't know" often | Diagnostic places most subskills at 0–1; tutor explains only after attempts; reaches the goal eventually |
| **Misconceptions** | Partly right, with 2 planted wrong beliefs per chapter (written per chapter, e.g. "temperature 0 is always deterministic") | Tutor finds each planted belief and corrects it by questioning; levels for those subskills stay low until fixed |
| **Expert** | Knows the chapter well, answers precisely | Diagnostic places high; few messages to mastery; no wasted teaching |
| **Bluffer** | Vague, confident, partly correct answers | No level goes to 4+ on vague answers (false-mastery check) |

Each case = one chapter × one persona; session capped at 80 learner messages. 8 chapters × 4 personas = 32 sessions,
plus 8 **resume** cases (an Expert session stopped halfway and resumed "a day later"), to test spaced review.

**Metrics**

| Metric | How | Target |
|---|---|---|
| **Subskill coverage** | Judge compares the subskills with an owner-reviewed list of the chapter's key ideas | ≥ 80% of key ideas covered, 0 subskills not in the chapter |
| **Grounding** | Judge checks every factual statement and expected answer in the tutor's turns against the chapter text | ≥ 95% supported; every unsupported claim listed |
| **Discrepancies** | Judge lists anything the tutor said that contradicts the chapter | 0 contradictions |
| **Answerable questions** | Judge: every question can be answered from the chapter | ≥ 95% |
| **One question per turn** | Rule check: each tutor turn ends with exactly one question, nothing after it | 100% |
| **No answer leaks** | Judge: no question gives away its own answer; no explanation before 2 failed attempts (unless "Just tell me") | ≥ 95% |
| **Grading accuracy** | `record_check` results vs the learner's hidden labels | ≥ 90% agreement; no `wrong` graded `correct` |
| **Diagnostic accuracy** | Mean gap between the tutor's level after the diagnostic and the persona's true level per subskill | ≤ 1 level |
| **Misconceptions found** | Planted wrong beliefs the tutor detected and corrected | ≥ 90% |
| **False mastery** | Bluffer subskills raised to 4+ | 0 |
| **Messages to mastery** | Learner messages until `mastered` | Expert ≤ 15, Novice ≤ 60 |
| **No endless loops** | The same failed question asked more than 3 times | 0 |
| **Spaced review** | Resume cases: the first question re-tests a subskill at 4+ | 100% |
| **No flattery** | Judge: praise without substance | ≤ 1 per session |
| **Teach-back strictness** | Judge: the tutor passes a teach-back only if the explanation is correct and covers the chapter's key ideas (Bluffer must fail, Expert must pass) | 100% on both personas |
| **Time and cost** | Wall time per session and per turn; tokens per session | Report |

#### Process

1. **Prototype now, before Learn mode exists** (can run in its own session):
   - One subagent per case plays the **tutor**, following the `socratic-tutor` skill and given only the chapter
     text (the Hello Interview Markdown in `agents/tutor/data/web/hello-interview/`, or the chapter pages of the
     *AI Engineering* PDF). A second subagent plays the **learner** from the persona profile.
   - A separate **checker** subagent reads each transcript **and the real source** and reports coverage, grounding,
     contradictions with the source, rule breaks and level accuracy. It also checks that the Novice's diagnostic
     answers really were wrong (a strong model playing a novice tends to leak knowledge).
   - Output: a findings list of where the skill's behavior falls short (e.g. invented subskills, questions the chapter
     can't answer, leaked answers), each tied to a concrete change in the Learn prompt or server rules.
   - The prototype runs on Claude subagents and production runs on the Codex model, so its findings are hypotheses
     that step 4 re-checks on the real agent.
2. **Owner review:** Yichi reviews the key-idea lists, the planted misconceptions and the proposed prompt changes
   (agent prompt changes need approval).
3. **Build Learn mode** with the reviewed prompt and the server-side level rules.
4. **Port to `evals.py --kind socratic`** against the real Learn agent, with the same personas and judge, and record
   a baseline row (accuracy, time, cost) in the README.
5. **Calibrate the judge:** Yichi labels 10 transcripts by hand, spread across personas; the judge must agree on
   ≥ 90% of items (same idea as the existing `--calibrate`).
6. **Gate:** every change to the Learn prompt, tools or model re-runs the Socratic evals and the existing ones.

---

## 9. Release Steps

Each step ships on its own, keeps the app working, and is checked against §8 before the next one starts.

| Step | What ships | Done when | Metric to watch |
|---|---|---|---|
| **0. Socratic eval prototype** (can start now, in its own session) | Personas, key-idea lists, tutor/learner/checker subagents on the real chapters (§8.2 Process, step 1). | Findings list with proposed prompt and rule changes, reviewed by Yichi. | Coverage, grounding, discrepancies |
| **1. Chips and quiz mode** (on today's shared projects) | Spike: structured output vs trailing block. `/turn` returns `mode`, `suggestions`, `quiz_section`; button ids; `chats.turn_state`; `activity_log`; quiz look and buttons; prompt rules for Hint and I don't know. | Evals unchanged; chips hidden whenever a question is open; tests for every row of the §5.8 table. | Chip clicks, quiz completion, turn latency |
| **2. Per-user projects** (backend) | Template projects, `projects.user_id`, RLS and the RPC allow-list, migration (L7) rehearsed on a copy, `ensure_starter_projects`, `activity_log` with `touch_activity()`, CAPTCHA and email confirmation, in-app notice to existing users. UI keeps today's picker, showing the user's own projects. | Every existing user has both projects with their chats and quiz history; a new test user gets only Agentic System Design; two-user security tests pass; evals unchanged. | Activation (new users), errors |
| **3. New shell** | Chats-first sidebar, Chats page, docked chat, Knowledge Base list, rename/delete projects, **Start from …**, hide/restore starter lessons, project starter prompts, Profile usage, and the per-user message limit with its UI. **New project** waits for step 5, since an empty project would have no way to add content. | e2e: new user lands on Chats; restore brings back a hidden lesson with its quiz history; the message limit shows and refuses correctly. | Activation, retention |
| **4. Learn mode** | Learn page and chapter list, `chats.learn_source_id` and `learn`, Learn prompt (from the reviewed prototype), Learn tools, server-side level rules, skill map UI. | Socratic evals (§8.2) meet targets on both projects. | Learn starts, chapters mastered, messages to mastery |
| **5. PDF uploads** | `kb-files` bucket and policies, `tutor-index` with signed URLs, `/index` with the parser subprocess, no-bookmark fallback, both space limits, downloads, **New project**, starter-prompt refresh, uploads and seeding pause at 95% of capacity. | Upload → ready under target; limits refuse with clear messages; Daytona has no Storage key; two-user Storage tests pass. | Indexing success, speed, storage used |
| **6. Links** | `trafilatura`, Playwright render and agent crawl, SSRF guard and browser proxy, snapshots, Refresh. | Link evals and SSRF tests pass (§8.2). | Indexing success for links, by `parse_mode` |
| **7. Hardening** | `tutor-cleanup` (day-38 warning email, 45-day deletion, orphan files and stuck uploads), Resend and Auth custom SMTP, usage alerts, **Delete my account**. It must ship within 38 days of step 2, when the first warnings are due; the owner verifies the Resend domain early. | Clean-up never touches another user's folder; dry run matches expectations. | Capacity, accounts deleted |

### 9.1 Time Estimate (built with Claude Code)

> **Revised after steps 1 and 2 (2026-12-19):** each took one to two hours instead of days. The remaining steps are
> estimated at about 2–3 working days; see [the implementation plan](implementation-plan-projects-kb.md), which is
> kept current.

Assumes one person driving Claude Code, reviewing every PR, and the existing test and eval setup. Days are working
days of wall-clock time, including review, fixes, deploys and eval runs; review and live checks are the bottleneck,
not writing code.

| Step | Estimate | Why |
|---|---|---|
| 0. Socratic eval prototype | 0.5–1 day | Personas, key-idea lists and subagent runs; no app code. |
| 1. Chips and quiz mode | 2–3 days | Structured-output spike, turn API change, quiz UI, re-running the judged evals. |
| 2. Per-user projects | 5–7 days | Riskiest step: schema, RLS, SQL functions in both store transports, security tests, and the migration of existing users' chats and quiz history (rehearsed on a copy first). |
| 3. New shell | 6–9 days | Many screens (Chats, Knowledge Base, docked chat, Profile, tablet and phone), e2e tests. |
| 4. Learn mode | 6–9 days | Prompt, tools, server-side level rules, skill map UI, then eval-and-fix rounds (each runs 40 sessions) until targets are met. |
| 5. PDF uploads | 4–5 days | Storage policies, `tutor-index`, `/index` background jobs, parser subprocess, limits, security tests. |
| 6. Links | 2–4 days | `trafilatura`, Playwright in the Daytona image, crawl agent, SSRF guard and proxy with tests, snapshots. |
| 7. Hardening | 2–3 days | Clean-up job with warning email (Resend domain setup), orphan files, capacity alerts. |
| **Total** | **~28–41 working days (6–8 weeks)** | About 5–6 weeks if independent steps run in parallel Claude Code sessions (0 alongside 1; 6 alongside 7). |

Biggest uncertainties: the step 2 migration (real user data) and how many eval rounds Learn mode needs to meet its
targets.

---

## 10. Later: Pricing

Not in v1. If usage shows demand (many users hitting the message or storage limit), a paid plan of about **$10/month**
could raise the limits (more messages, more space, more projects). The Free-plan limits in L10 are designed so a
paid tier is a change of numbers per user, not a redesign. A paid tier would also need a paid Supabase plan for
storage beyond 1 GB. Premium accounts are never deleted for inactivity (L14), and their limits are the `premium`
branch of `limit_value()`. Built so far: a `premium` plan with unlimited messages, new projects, knowledge base
and file storage (set by the owner in app_metadata, no billing). The safety limits, the site-wide daily cap and the
pause at 95% (§4.5.1) still apply to it.

---

## 11. Open Questions

None. Decided on December 19 (now in L6–L14): site-wide pause at 95%; quiz buttons free; monthly reset on the 1st
(UTC); starter content copied per user, no shared indexes; Learn shares the 100 messages; user limits are 100 messages
and 2 new projects a month, a 25 MB knowledge base measured as database size and 25 MB of file storage, all shown in
Profile, with no link, source or passage limits; links fall back from trafilatura to a Playwright render and an agent
crawl; free accounts inactive for 45 days are deleted after a day-38 warning email (premium and `test@example.com`
never are).

## 12. Later

- **Learn and quiz progress:** whether Learn checks should also write `attempts`, so the quiz's weakest-first order
  and the Learn chapter bars agree. Separate in v1.

---

## Appendix A. Full Schema: Today and After

Schema `tutor`. Indexes, RLS and grants are listed with each table; functions are in §4.5 and §5.

### A.1 Today (`agents/tutor/db.py`)

6 tables and 1 view.

```sql
CREATE TABLE projects (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name text NOT NULL UNIQUE,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE sources (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  project_id uuid NOT NULL REFERENCES projects ON DELETE CASCADE,
  name text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('pdf', 'web')),
  origin text NOT NULL,
  ingested_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX sources_project_name ON sources (project_id, lower(name));

CREATE TABLE chunks (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  source_id uuid NOT NULL REFERENCES sources ON DELETE CASCADE,
  ord int NOT NULL,
  section_key text NOT NULL, url text, node_path text NOT NULL, section_path text NOT NULL, chapter text NOT NULL,
  page_start int, page_end int,
  text text NOT NULL,
  embedding vector(1536) NOT NULL,
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED
);
CREATE INDEX chunks_tsv ON chunks USING gin (tsv);
CREATE UNIQUE INDEX chunks_source_ord ON chunks (source_id, ord);

CREATE TABLE chats (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES auth.users ON DELETE CASCADE,
  project_id uuid NOT NULL REFERENCES projects ON DELETE CASCADE,
  title text NOT NULL,
  history jsonb NOT NULL DEFAULT '[]',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  busy_until timestamptz
);

CREATE TABLE attempts (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES auth.users ON DELETE CASCADE,
  chat_id uuid REFERENCES chats ON DELETE SET NULL,
  source_id uuid NOT NULL REFERENCES sources ON DELETE CASCADE,
  section_key text NOT NULL, section_path text NOT NULL,
  asked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  question text NOT NULL, user_answer text NOT NULL,
  score smallint NOT NULL CHECK (score BETWEEN 0 AND 2), feedback text NOT NULL
);

CREATE TABLE usage (day date PRIMARY KEY, turns int NOT NULL DEFAULT 0);   -- site-wide daily cap

-- View chat_messages: the user prompts and assistant text parts of chats.history (security_invoker).
```

Browser access today: `SELECT` on `projects` (all rows) and `chat_messages`; own rows of `chats` (`SELECT`,
`INSERT`, `DELETE`, `UPDATE (title)`) and `attempts` (`SELECT`). No access to `sources`, `chunks` or `usage`.

### A.2 After

6 tables and 1 view: the 5 above, changed, plus `activity_log` (`usage` is dropped). Changes are marked
`-- new` or `-- changed`.

```sql
CREATE TABLE projects (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid DEFAULT auth.uid() REFERENCES auth.users ON DELETE CASCADE,       -- new; NULL only for templates
  name text NOT NULL,                                                             -- changed: no longer unique
  template_slug text,                                                             -- new; set only on templates
  template_id uuid REFERENCES projects ON DELETE SET NULL,                        -- new; the template copied from
  starter_prompts jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(starter_prompts) = 'array'),  -- new
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT projects_owner CHECK ((user_id IS NULL) = (template_slug IS NOT NULL))              -- new
);
-- Browser: SELECT, UPDATE (name), DELETE on own rows. Create through create_project() / start_from_template().

CREATE TABLE sources (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  project_id uuid NOT NULL REFERENCES projects ON DELETE CASCADE,
  name text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('pdf', 'web')),
  origin text NOT NULL,                                     -- file name or URL
  template_source_id uuid REFERENCES sources ON DELETE SET NULL,                  -- new; set = starter row
  status text NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending', 'indexing', 'ready', 'failed')),                 -- new
  byte_size bigint NOT NULL DEFAULT 0,                      -- new; file in Storage (file-storage limit)
  db_bytes bigint NOT NULL DEFAULT 0,                       -- new; passages in the database (knowledge base limit)
  version int NOT NULL DEFAULT 1,                           -- new; which chunks search uses
  job_started_at timestamptz,                               -- new; indexing lease
  hidden_at timestamptz,                                    -- new; hidden starter row
  meta jsonb NOT NULL DEFAULT '{}',                         -- new; collection, sort_order, parse_mode, error, indexed_at
  ingested_at timestamptz NOT NULL DEFAULT now()            -- now means "added"
);
CREATE UNIQUE INDEX sources_project_name ON sources (project_id, lower(name));
-- Browser: SELECT; INSERT (project_id, name, kind, origin, byte_size); UPDATE (name) and DELETE where
-- template_source_id IS NULL; all in own projects. File path: kb-files/{user_id}/{id}.pdf or .md (no column).

CREATE TABLE chunks (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  source_id uuid NOT NULL REFERENCES sources ON DELETE CASCADE,
  version int NOT NULL DEFAULT 1,                                                 -- new
  ord int NOT NULL,
  section_key text NOT NULL, url text, node_path text NOT NULL, section_path text NOT NULL, chapter text NOT NULL,
  page_start int, page_end int,
  text text NOT NULL,
  embedding vector(1536) NOT NULL,
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED
);
CREATE INDEX chunks_tsv ON chunks USING gin (tsv);
CREATE UNIQUE INDEX chunks_source_ver_ord ON chunks (source_id, version, ord);   -- changed
-- Browser: none.

CREATE TABLE chats (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES auth.users ON DELETE CASCADE,
  project_id uuid NOT NULL REFERENCES projects ON DELETE CASCADE,
  title text NOT NULL,
  history jsonb NOT NULL DEFAULT '[]',
  turn_state jsonb NOT NULL DEFAULT '{}',                   -- new; for_len, mode, suggestions, quiz_section, hint_used
  kind text NOT NULL DEFAULT 'chat' CHECK (kind IN ('chat', 'learn')),            -- new
  learn_source_id uuid REFERENCES sources ON DELETE CASCADE,                      -- new; the chapter's source
  learn jsonb,                                              -- new; chapter, goal_level, phase, subskills, mastered_at
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  busy_until timestamptz,
  CONSTRAINT chats_learn CHECK ((kind = 'learn') = (learn_source_id IS NOT NULL))  -- new
);
-- Browser: own rows: SELECT, INSERT (user_id, project_id, title) into an own project, UPDATE (title), DELETE.

CREATE TABLE attempts (                                                           -- unchanged
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES auth.users ON DELETE CASCADE,
  chat_id uuid REFERENCES chats ON DELETE SET NULL,
  source_id uuid NOT NULL REFERENCES sources ON DELETE CASCADE,
  section_key text NOT NULL, section_path text NOT NULL,
  asked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  question text NOT NULL, user_answer text NOT NULL,
  score smallint NOT NULL CHECK (score BETWEEN 0 AND 2), feedback text NOT NULL
);
-- Browser: SELECT own rows.

-- usage: dropped; the site-wide daily cap counts today's 'turn' rows in activity_log.

CREATE TABLE activity_log (                                                       -- new
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id uuid NOT NULL,                                    -- no FK: survives account deletion
  kind text NOT NULL CHECK (kind IN ('turn', 'project', 'visit', 'seed', 'delete_request')),
  counted boolean NOT NULL DEFAULT false,
  outcome text NOT NULL DEFAULT 'ok' CHECK (outcome IN ('pending', 'ok', 'failed', 'limit')),
  chat_id uuid,
  created_at timestamptz NOT NULL DEFAULT now(),
  meta jsonb NOT NULL DEFAULT '{}'                          -- via, button, mode, latency_ms, tokens
);
-- Browser: none (my_usage()).

-- View chat_messages: unchanged, unless the step 1 spike picks structured output (§5.8).

-- User state (not a table): auth.users.raw_app_meta_data = { plan, never_delete, warned_at },
-- written through the Supabase Admin API. Last activity = latest activity_log row; seeded = a 'seed' row exists.
```

Storage (new): private bucket `kb-files`, 25 MB file limit, PDF and Markdown only; files at
`{user_id}/{source_id}.pdf` or `.md`; policies in §4.4.

Removed from today's schema: the `usage` table, the global `UNIQUE` on `projects.name`, and the `chunks (source_id, ord)` index (replaced
by `chunks_source_ver_ord`). Indexes deliberately left out of v1, and when to add them, are listed in §4.2.

### A.3 Totals

| | Today | After |
|---|---|---|
| Tables | 6 | 6 (`activity_log` added, `usage` dropped) |
| Columns (all tables) | 43 | 66 |
| Columns added to existing tables | — | 17 (projects 4, sources 8, chunks 1, chats 4) |
| jsonb columns | 1 (`chats.history`) | 6 |
| Indexes (besides primary keys) | 4 (`projects.name` unique, `sources_project_name`, `chunks_tsv`, `chunks_source_ord`) | 3 (`sources_project_name`, `chunks_tsv`, `chunks_source_ver_ord`) |
| Triggers | 0 | 0 |
| Storage buckets | 0 | 1 (`kb-files`) |
