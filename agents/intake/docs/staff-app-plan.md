# Staff app: build plan

Builds [staff-app-design.md](staff-app-design.md). Two parts that touch different folders and meet at the contract below: the
server (`agents/intake/`) and the page (`web/intake/`). Tests first in both. Nothing is committed or deployed.

## Contract

Every route below needs `Authorization: Bearer <Supabase access token>`. Refusals are as the queue's today: 401 (sign in, or the
session ended), 403 (no access), 503 (sign-in can't be checked). Errors are `{"error": "..."}`. An employee who tries a manager's action
gets the queue's usual 409 ("Kim has taken this."), not a 403. Every answer, errors included, is
`Cache-Control: private, no-store`.

A person is `{id, name}`. `me` is `{id, name, role}`, with `role` `"employee"` or `"manager"`.

| Route | Answer |
|---|---|
| `GET /api/dashboard` | Below |
| `GET /api/referrals` | `{me, referrals: [...]}`: the published ones, each as `server.listed` gives it |
| `GET /api/referrals/{id}` | As `server.detailed`, with image addresses under `/api/referrals` |
| `GET /api/referrals/{id}/pages/{n}.png` | The image |
| `/api/queue...` | As today. `me` gains `role`; each review gains `closed_by` (a person, or null). The bodies of `release` and `reopen` gain a required `seen` |
| `/api/runs...`, `POST /api/chat` | As today, but staff only. Only the person who started a chat can continue it: for others it has ended (404) |

`/health` stays open and `/internal/work` keeps its secret. Nothing else answers without a member of staff.

`seen` is the `taken_at` of the review on screen, exactly as it came. If the open review is another one, or there is none, the
answer is a 409 that says what is there now, and nothing changes. That goes for managers too.

```
GET /api/dashboard
{ "me":   {id, name, role},
  "now":  {"todo": 6, "urgent": 2, "due": 1, "mine": 2, "taken": 1, "waiting": 3,
           "oldest": "<ISO time>" | null},
  "week": {"referrals": 41, "ready": 29, "needs_review": 9, "missing_docs": 3, "decided": 12, "median_seconds": 11400 | null},
  "team": null | {
    "agent":  {"right": 9, "wrong": 2, "unsure": 1, "mistakes": [{"what": "insurance", "count": 2}]},
    "people": [{"id", "name", "taken": 2, "decided": 7}] } }
```

- `now` counts tasks by the states of `reviews.list_tasks`, so it always agrees with the queue. `urgent` and `due` are parts of
  `todo`. `mine` is what the caller holds, `taken` what others hold: `todo` + `taken` is what the queue's To do list
  shows. `oldest` is the earliest `completed_at` among `todo`.
- `week` is the last 7 × 24 hours: published referrals by `completed_at`, with completed runs only. `decided` counts the runs whose
  first decision fell in it, whichever decision that was; `median_seconds` is from the run's `completed_at` to it, and is null below 5.
  Only a decision about the job's current run counts, because `completed_at` belongs to that run.
- `team` is null for an employee. `agent` counts all time, by the rule of the queries in `hosted/README.md`; `mistakes` has the most
  common first. `people` is the active staff by name: `taken` is held now and not idle, `decided` is the last 7 × 24 hours.

## Server

- `staff.role text NOT NULL DEFAULT 'employee'`, checked; `reviews.closed_by uuid REFERENCES staff`, set by release and reopen.
  Neither table is live yet, so `SCHEMA` changes in place.
- `python -m agents.intake.hosted.setup staff add ... [--manager]`, and a way to change a role later.
- A manager may release a task somebody else holds and reopen somebody else's decision. Nobody decides a task they don't hold.
- Supabase settings become required: the server refuses to start without them. Every route but the two above goes through `Staff`.
- Daily limits use the person's id where they used the network address.
- Remove `export.py`, its command, its tests and its README part. `serve` stays: localhost only, without accounts.
- A test walks `app.routes` and fails if a route answers without a token, so a new route can't be forgotten.

## Page

- Four entries: `index.html` (landing page), `dashboard/index.html`, `queue/index.html`, `viewer/index.html`. The last three are
  `noindex`. `queue.html` goes away.
- `SignedIn` holds what `queue/App.tsx` does now (session, reset link, refusals) and gives `useSession()`: one context.
- Signed out, each of those three shows only the form, and stays at its address, so signing in shows the page asked for.
- One menu: Dashboard, Queue, Viewer, name, Sign out. "(manager)" after a manager's name.
- `/queue/?list=todo|mine|waiting|done` opens that list. The dashboard's numbers link there. (The hash is the open task.)
- The landing page loads neither supabase-js nor TanStack Query. If this browser holds a saved session (one shared storage key), it
  goes to `/dashboard/`, which checks it. Its Sign in button goes there too.
- `/#<id>` and `/#run-<id>` go to `/viewer/` with the same hash. Reset links open at `/dashboard/`.
- TanStack Query for the dashboard only: refreshes each minute and when the tab is shown again. After a failed refresh the old
  numbers stay, with a note.
- Built without the Supabase settings (that is what `serve` uses), the viewer reads `/api/jobs` without accounts, as today, with no
  menu, run or chat, and `/` goes to `/viewer/`. With an API address but no Supabase settings it says it isn't set up.

## Then

Full flow in a browser against the local sign-in server, as employee and as manager; an independent review; docs.
