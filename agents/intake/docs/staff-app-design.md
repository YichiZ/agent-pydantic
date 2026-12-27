# Staff app: design

2026-12-26. **Approved by the user.** It extends [review-queue-design.md](review-queue-design.md), whose rules for taking, waiting and
deciding stay as they are.

Decided by the user: a public landing page at the root, and a dashboard that employees open on; the viewer has its own page; React;
nothing shows without signing in; two roles,
manager and employee. Everything marked *my call* can still change.

## Why

The site opens on a list of samples, and the queue is a separate page with no link to it. A clinic needs one app that opens on
today's work, and shows patients only to its own people.

**In:** landing page, dashboard, shared menu, sign-in on every page, all referrals in the viewer, two roles.
**Out, for now:** adding employees from a page, several clinics, charts, money saved, real patient data.
**It would be a failure if** anyone could read a referral, a fax page or a chat answer without signing in, whatever the page shows.

## Pages

The queue page is called **Work queue** (user, 2026-12-26), the usual word in clinics. Older documents say "review queue".

| Address | Page | Employee | Manager |
|---|---|---|---|
| `/` | Landing page, public | Goes on to the dashboard | Same |
| `/dashboard/` | Dashboard | Their work, and the clinic's week | Also the team, and how often the agent was right |
| `/queue/` | Tasks to review | Take, release, decide, reopen their own | Also release or reopen anyone's |
| `/viewer/` | Every referral, run and chat | Yes | Yes |

Signed out, each address but `/` shows only the sign-in form, and goes to the page that was asked for after signing in. One menu on
the three app pages: Dashboard, Queue, Viewer, the person's name, Sign out.

```
 Dashboard   Queue   Viewer                              Ana (manager)   Sign out
 --------------------------------------------------------------------------------
 NEEDS YOU NOW
  6 free to take  2 maybe urgent     1 follow-up due     2 you have taken
  Oldest has waited 1 day 4 hours                              [Open the queue]

 LAST 7 DAYS
  41 referrals     29 ready     9 need review     3 missing documents
  Typical time to a decision: 3 h 10 min

 MANAGER ONLY
  Agent was right in 9 of 11 reviews. Most common mistake: insurance (2)
  Ana   2 taken   7 decided
  Ben   0 taken   4 decided
```

*My calls:*
- "Typical" is the median, from the run finishing to the first decision. Fewer than 5 decisions shows "Not enough yet".
- The agent's score covers only referrals a person reviewed. A wrong READY doesn't show up in it, and the page says so.
- Each number under "Needs you now" opens the matching list in the queue.
- Old links keep working: `/#<id>` goes to `/viewer/#<id>`. `/queue.html` was never live, so it just moves.
- Password reset links open at `/dashboard/`, whichever page they were asked from, so Supabase has one address to allow.

## Landing page (user, 2026-12-26)

For a clinic manager who has never heard of this: what it does, how it works, and a Sign in button. *My calls:*
- It says only what is true today: it reads a faxed referral, matches the patient, checks the insurer's rules, and hands anything
  unclear to a person. It works with made-up patients so far, and the page says so.
- No customers, quotes, savings or compliance claims, because there are none yet. No contact form, because nobody would answer it.
- It leads with prior authorization, the product's goal (user): getting the insurer to agree to pay. Staff still send the request, and
  the page says so.
- The name is Priorclear (user), kept in one constant. Another company sells prior authorization software as "Prior Clear", so choose
  again before this is offered to clinics.
- Its example referral is invented for the page and labelled so. It loads no referral data and none of the sign-in code.

## Roles

- `staff` gets a `role`: `employee` (the default) or `manager`. The server reads it on every request, so a change works at once.
- Hiding a button isn't protection: the server refuses an employee who asks for a manager's action or numbers.
- *My call:* a manager's release or reopen is saved with their name, so the history shows who stepped in. Nobody can decide a task
  they haven't taken, managers included.
- *My call:* adding, switching off and changing a role stay a command for the owner. A page for it would need Supabase's secret key
  on the public server, and that key also controls the tutor's accounts.

## What has to close

Hiding pages isn't enough, because the data behind them is open today:

| Open today | After |
|---|---|
| `/api/jobs*.json` and fax images, published as plain files with the site | Gone. The site holds only the app, no referrals |
| `GET /api/runs/{id}` and its images | Staff only |
| `POST /api/runs`, `POST /api/chat` | Staff only. Daily limits count per person, not per network address |

`/health` stays open, and `/internal/work` keeps its own secret. A test walks every route and fails if a new one is open.

**So the public samples page ends when this goes live.** The address shows the landing page to anyone without an account.

## Approaches

| | Trade-off |
|---|---|
| **A. Separate React pages sharing components (picked)** | No new routing library or hosting rule. A page load between pages |
| B. One React app with React Router | Instant moves. Needs the library and a rewrite rule, and a bigger change to working code |

## How it is built

- **Page:** `index.html`, `dashboard/index.html`, `queue/index.html` and `viewer/index.html` in `web/intake/`. The sign-in code moves
  out of `queue/App.tsx`
  into a shared `SignedIn` wrapper with a `useSession()` hook: the app's one React context, for the person, role, token and sign-out.
- **TanStack Query** loads the dashboard. The queue keeps its own loading code for now: it is tested, and moving it is a separate change.
- **Server:** `GET /api/dashboard` (counts; the manager's part only for managers) and `GET /api/referrals`, `/{id}` and
  `/{id}/pages/{n}.png`. The routes use the queue's staff check.
- **Database:** `staff.role`, and `reviews.closed_by` so the history can name a manager who stepped in. Everything the dashboard
  counts is already saved in `jobs` and `reviews`.
- **Local use without accounts:** `python -m agents.intake serve` keeps working on this machine for the viewer only. It listens on
  localhost and is never published.
- **`export`** is removed, with its tests and its README part.

## Tests

- Every route refuses no token, a signed-out token, and an account that isn't staff. An employee is refused every manager action.
- The built site contains no referral data.
- Signed out, each page shows only the form; signing in leads to the page asked for; signing out clears it from the screen.
- The dashboard's numbers match a small set counted by hand, including none at all.
- A manager releases Ben's task: Ben can no longer decide it, and the history names the manager.
- By keyboard and on a phone, against the local sign-in server.

## Known limits

- The published samples were all loaded together, so ages and "last 7 days" mean little until referrals arrive over time.
- Before going live, Supabase needs `https://priorclear.lifeopsapp.com/dashboard/` in its list. Real patient data still needs
  everything listed in the queue's design, an automatic sign-out after some idle minutes (a tab closed on a shared computer
  stays signed in), and no names or birth dates in the traces of patient searches.
