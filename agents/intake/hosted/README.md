# The staff app's server

For members of staff who sign in: a dashboard, every referral, the work queue, new runs of the 42 committed sample
referrals, and questions about them. Nobody else gets a referral, a fax page or an answer. **For synthetic data only.**
There are no uploads. Real patient data would need signed agreements with every vendor below, an access log, and no page
text in Logfire, nor the names and birth dates in the addresses of its traced requests (`instrument_httpx`). The reasons for each choice are in [staff-app-design.md](../docs/staff-app-design.md) and
[temporal-chat-design.md](../docs/temporal-chat-design.md).

```
page (Amplify) ── POST /api/runs ─► app.py ─► a task in Cloud Tasks
                                                    │ POST /internal/work, open until the run ends
                                                    ▼
                                    app.py ─► run.py ─► Temporal workflow: read, agent, finish
page ── GET /api/runs/{id}, every 1.5 s ─► Postgres, schema intake_public ◄─┘
page ── POST /api/chat ─► the chat agent, read-only
```

| File | What it does |
|---|---|
| `app.py` | The routes and the start of the server |
| `settings.py` | The environment variables, and the key derived from `INTAKE_SECRET` |
| `errors.py` | One plain answer for each kind of error |
| `views.py` | A run, a fax page's image, and a chat answer with its citations named, as the page gets them |
| `tasks.py` | Queues a run in Cloud Tasks |
| `run.py`, `workflow.py`, `activities.py` | One run, as a Temporal workflow |
| `records.py` | Asks the patient records again when they don't answer, and ends the run if they stay away |
| `store.py` | The tables, and the limits on runs, questions and money |
| `queue_routes.py`, `reviews.py` | The work queue's routes and its rules |
| `dashboard.py` | The dashboard's numbers |
| `staff.py` | Who may use the app. Every route asks it, except the two at the end of the next table |
| `setup.py` | Creates the tables, publishes the samples' results and keeps the staff list; run by hand |

| Route | Answer |
|---|---|
| `POST /api/runs` `{event_id}` | 202 `{id}`; 404 not a sample; 429 a limit; 503 paused or not queued |
| `GET /api/runs/{id}` | A run or a published result, with its steps; 404 |
| `GET /api/runs/{id}/pages/{n}.png` | A page's image; 404 |
| `GET /api/dashboard` | What needs someone now, the last 7 days and, for a manager, the team |
| `GET /api/referrals`, `/{id}`, `/{id}/pages/{n}.png` | The published referrals; one of them, with `queue_state` and `review` (null if it isn't in the queue); a page's image; 404 |
| `/api/queue...` | The work queue, below |
| `POST /api/chat` `{question, chat_id?, run_id?}` | `{chat_id, answer}`, with `chat_id` null if a new chat couldn't be saved; 404 no such chat or referral; 409 the last question is still being answered, or the open fax is still being read; 422 the question's length; 429 a limit; 503 paused or no answer |
| `POST /internal/work` `{job_id}` | For Cloud Tasks only. 200 when the run has ended, or was shown as failed before it could start; 403 wrong secret; 5xx to be called again |
| `GET /health` | 200 |

Any of them answers 408 if the request's body takes more than 5 seconds to arrive, and tells the browser to keep no
copy of the answer. All but the last two need
`Authorization: Bearer <Supabase access token>` of a member of staff: 401 without one or when the session has ended, 403
if the account is not on the staff list, 503 if Supabase can't be asked. A test goes through every route and fails if a
new one is open.

## Settings

A missing one stops the server at start, with a message that names it. A newline at the end of a value is ignored.

| Variable | Needed | What |
|---|---|---|
| `DATABASE_URL` | Always | The login `intake_public_app`, never the owner. On Supabase use the **session** pooler (port 5432): the transaction pooler drops the timeouts we set. On Cloud Run it must end in `?sslmode=require` (or `verify-ca`, `verify-full`): by default Postgres goes on without encryption if TLS is refused |
| `INTAKE_SECRET` | Always | At least 32 random characters: `openssl rand -hex 32`. Cloud Tasks proves itself with a key made from it |
| `ALLOWED_ORIGIN` | Always | The page's address, `https://priorclear.lifeopsapp.com`, with no trailing slash. Only one is accepted, so change it when the page moves |
| `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` | Always | The project that holds the staff's accounts. Never the secret key |
| `TEMPORAL_ADDRESS` | Always | `localhost:7233` locally |
| `TEMPORAL_NAMESPACE`, `TEMPORAL_API_KEY` | Cloud Run | Without them: namespace `default`, no key and no TLS |
| `OPENAI_API_KEY` | Cloud Run | Also locally if the model is `openai:…` |
| `GOOGLE_FHIR_STORE` | Cloud Run | The store's URL, ending in `/fhir`. Without it the server reads Medplum, from the `MEDPLUM_*` variables |
| `TASKS_QUEUE` | Cloud Run | `projects/P/locations/L/queues/Q`. Without it runs happen inside the server's own process |
| `PUBLIC_URL` | Cloud Run | This service's own address, for Cloud Tasks to call |
| `LOGFIRE_TOKEN` | Cloud Run | |
| `INTAKE_MODEL` | No | `openai:gpt-6.1-terra`. Cloud Run takes no other, because the daily limit counts in its prices |
| `INTAKE_PAUSED` | No | `1` refuses new runs and questions |

## Who can do what

Each request asks Supabase whose token it carries, then looks for that account in the staff list. Signing out, `staff off`
or a new role therefore works at once, and nobody gets in while Supabase is down (503).

| Role | Can |
|---|---|
| `employee` | See every referral, run samples, ask questions, take tasks, and release or reopen their own |
| `manager` | Also release a task that someone else has taken, reopen someone else's decision, and see the team's numbers |

Nobody can decide on a task they haven't taken, managers included. The history says who released or reopened a task. An
employee who tries gets a 409 that names who has the task. Release and reopen change only what the person saw: if someone
else has taken or decided the task since, they get a 409 and nothing changes.

## The work queue

| Route | What it does |
|---|---|
| `GET /api/queue` | Every task, in the order to work on them |
| `GET /api/queue/{job_id}` | One task, with its referral and its history |
| `GET /api/queue/{job_id}/pages/{n}.png` | A page's image |
| `POST /api/queue/{job_id}/take` | Take a task |
| `POST /api/queue/{job_id}/decide` | Record the decision on a task you have taken |
| `POST /api/queue/{job_id}/release` | Give a task back |
| `POST /api/queue/{job_id}/reopen` | Put a decided task back in To do |

What each `POST` expects is in [queue_routes.py](queue_routes.py). `INTAKE_PAUSED` doesn't stop the queue.

| Table | What | The server's login may |
|---|---|---|
| `staff` | Who may use the app: the Supabase account's id, a name, a role, on or off | Only read it |
| `reviews` | Who took which run of a referral, and what they decided. Never deleted | Read, add and change it |

Publishing a sample's new run puts it back in To do. Its earlier reviews stay as history.

A question to the doctor's office waits until its follow-up date, by New York's calendar, and is then back in To do.
Nothing runs on that day: the list compares the dates each time. Anyone can take it earlier.

Each decision says whether the agent was right. A manager's dashboard counts the
answers, and what was wrong (one answer can name several things), as these queries do:

```sql
SELECT agent, count(*) FROM intake_public.reviews WHERE decided_at IS NOT NULL GROUP BY agent;
SELECT unnest(agent_wrong) AS wrong, count(*) FROM intake_public.reviews GROUP BY wrong ORDER BY count(*) DESC;
```

Both include the history, so a referral decided twice counts twice.

Run these yourself, as the database's owner. The secret key must not be on the server:

```bash
export DATABASE_URL="$OWNER_URL" SUPABASE_URL=https://PROJECT.supabase.co
read -rs SUPABASE_SECRET_KEY && export SUPABASE_SECRET_KEY      # paste it, then Enter
uv run python -m agents.intake.hosted.setup init                # safe to repeat; stops if a column is missing
uv run python -m agents.intake.hosted.setup staff add ana@example.com "Ana"              # an employee
uv run python -m agents.intake.hosted.setup staff add mia@example.com "Mia" --manager
uv run python -m agents.intake.hosted.setup staff off ana@example.com
uv run python -m agents.intake.hosted.setup staff list
```

- `add` creates the account if there is none; its owner sets a password through "Forgot password". It refuses an account
  whose email address isn't confirmed. It marks the account `never_delete`, so that the tutor's clean-up keeps it, and
  adds nobody if that can't be confirmed. Repeat it to switch someone on again, or to change their name or role.
- The role is what the last `add` said: **without `--manager` a manager becomes an employee.** It works at once.
- `off` finds the account by its present email address. If that has changed, take the id from `staff list` and run
  `UPDATE intake_public.staff SET active = false WHERE user_id = '...'`.
- `add` replaces the password of an account that isn't on the list yet, in the tutor too: a stranger may have signed up
  with that address first. The employee then uses "Forgot password".
- If the person who decided has left, a manager can reopen the referral.
- Run `init` at a quiet moment. If it answers `DeadlockDetected`, nothing has changed: run it again.

## Running it on your machine

Free: the model runs on the Codex login. It needs Postgres, Medplum (`providers/medplum/`), Tesseract and the `temporal`
command. The Postgres on port 5434 is the tutor's test database. From the repo's root, start it with
`docker compose -f agents/tutor/docker-compose.yml up -d db`.

```bash
temporal server start-dev --headless

# Once: the login, the tables and, if healthcare_intake.jobs has all 42 results here, the published ones.
export DATABASE_URL=postgresql://postgres:postgres@localhost:5434/book_study_test
psql "$DATABASE_URL" -c "CREATE ROLE intake_public_app LOGIN PASSWORD 'local'"
uv run python -m agents.intake.hosted.setup init
uv run python -m agents.intake.hosted.setup publish

# With the MEDPLUM_* variables in the environment:
DATABASE_URL=postgresql://intake_public_app:local@localhost:5434/book_study_test \
TEMPORAL_ADDRESS=localhost:7233 INTAKE_SECRET=$(openssl rand -hex 32) ALLOWED_ORIGIN=http://localhost:5173 \
SUPABASE_URL=https://PROJECT.supabase.co SUPABASE_PUBLISHABLE_KEY=sb_publishable_... \
INTAKE_MODEL=openai-codex:gpt-6.1-terra PORT=8020 uv run python -m agents.intake.hosted.app

cd web/intake && VITE_API_URL=http://localhost:8020 VITE_SUPABASE_URL=https://PROJECT.supabase.co \
  VITE_SUPABASE_ANON_KEY=sb_publishable_... npm run dev
```

You need an account on this database's staff list: `staff add`, above, with this `DATABASE_URL`. A local Supabase sign-in
server works too: `SUPABASE_URL` may be `http://localhost:PORT`.

The tests drop schema `intake_public` in that database. Published results name the PDFs' place in the image, so their
page images are missing here; a new run's are not.

## Deploying

Names in capitals are placeholders. Once:

1. **Database.** As the owner, create the login with a random password, then the tables and the results:
   ```bash
   psql "$OWNER_URL" -c "CREATE ROLE intake_public_app LOGIN PASSWORD '...'"
   DATABASE_URL="$OWNER_URL" uv run python -m agents.intake.hosted.setup init
   DATABASE_URL="$OWNER_URL" uv run python -m agents.intake.hosted.setup publish
   ```
   `publish` only reads `healthcare_intake.jobs`. It publishes all 42 or none, and names those that must be run again.
   Repeat it after running the samples again.
2. **Service account**, with nothing but what the server needs:
   ```bash
   gcloud iam service-accounts create ACCOUNT
   SA=ACCOUNT@PROJECT.iam.gserviceaccount.com
   gcloud healthcare fhir-stores add-iam-policy-binding STORE --dataset=DATASET --location=us-central1 \
     --member=serviceAccount:$SA --role=roles/healthcare.fhirResourceReader
   ```
3. **Queue.** At most 3 runs at a time:
   ```bash
   gcloud tasks queues create QUEUE --location=us-central1 --max-concurrent-dispatches=3 \
     --max-attempts=5 --min-backoff=10s --max-backoff=60s
   gcloud tasks queues add-iam-policy-binding QUEUE --location=us-central1 \
     --member=serviceAccount:$SA --role=roles/cloudtasks.enqueuer
   ```
4. **Secrets**: `DATABASE_URL`, `OPENAI_API_KEY`, `LOGFIRE_TOKEN`, `TEMPORAL_API_KEY`, `INTAKE_SECRET`. For each:
   ```bash
   gcloud secrets create NAME --data-file=-      # paste the value, then Ctrl-D
   gcloud secrets add-iam-policy-binding NAME --member=serviceAccount:$SA --role=roles/secretmanager.secretAccessor
   ```

Each time, from the repo's root:

```bash
IMAGE=us-central1-docker.pkg.dev/PROJECT/REPOSITORY/intake-public:$(git rev-parse --short HEAD)
docker build --platform linux/amd64 -f agents/intake/hosted/Dockerfile -t $IMAGE . && docker push $IMAGE

gcloud run deploy SERVICE --image=$IMAGE --region=us-central1 --service-account=$SA --no-invoker-iam-check \
  --min-instances=0 --max-instances=1 --concurrency=80 --cpu=1 --memory=1Gi --timeout=900 \
  --set-secrets=DATABASE_URL=DATABASE_URL:latest,OPENAI_API_KEY=OPENAI_API_KEY:latest,LOGFIRE_TOKEN=LOGFIRE_TOKEN:latest,TEMPORAL_API_KEY=TEMPORAL_API_KEY:latest,INTAKE_SECRET=INTAKE_SECRET:latest \
  --update-env-vars=TEMPORAL_ADDRESS=ADDRESS:7233,TEMPORAL_NAMESPACE=NAMESPACE,GOOGLE_FHIR_STORE=https://healthcare.googleapis.com/v1/projects/PROJECT/locations/us-central1/datasets/DATASET/fhirStores/STORE/fhir,TASKS_QUEUE=projects/PROJECT/locations/us-central1/queues/QUEUE,PUBLIC_URL=https://SERVICE-PROJECT_NUMBER.us-central1.run.app,ALLOWED_ORIGIN=https://priorclear.lifeopsapp.com,SUPABASE_URL=https://PROJECT.supabase.co,SUPABASE_PUBLISHABLE_KEY=sb_publishable_...
```

`--update-env-vars` leaves the other variables alone, so a paused server stays paused; `--set-env-vars` would remove
`INTAKE_PAUSED` and start paid runs again.

The first time with the staff list: run `setup init` again and add yourself with `staff add ... --manager` before you
deploy. Without the two `SUPABASE_` settings the server doesn't start.

**The page.** Publish the built files and nothing else. They hold no referrals:

```bash
cd web/intake && npm ci && VITE_API_URL=https://SERVICE-PROJECT_NUMBER.us-central1.run.app \
  VITE_SUPABASE_URL=https://PROJECT.supabase.co VITE_SUPABASE_ANON_KEY=sb_publishable_... npm run build
```

Zip what is inside `dist` and upload it to the Amplify app as a manual deployment. In Supabase, allow
`https://priorclear.lifeopsapp.com/dashboard/` as a redirect address, for the password reset links. The Amplify app's old rewrites
for `/api/jobs` can go; keep the redirect from its old address.

- `--timeout=900` matters: the call that holds a run open can take 12 minutes.
- `--max-instances=1` matters: a chat's "one question at a time" is kept in memory.
- `--no-invoker-iam-check` lets anyone reach the service. The server itself refuses whoever isn't staff, and
  `/internal/work` checks its own secret.
- Runs in progress survive a deployment. Any change to the order of steps in `workflow.py` needs Temporal's patching.
- Old images count towards the free 0.5 GB of storage. Each is about 0.18 GB, so keep two.

## Pausing it

```bash
gcloud run services update SERVICE --region=us-central1 --update-env-vars=INTAKE_PAUSED=1    # 0 to go on
```

New runs and questions get a polite refusal. Runs already queued finish. The dashboard, the referrals and the queue
keep working. To stop all cost, delete the service; then nothing works any more:
`gcloud run services delete SERVICE --region=us-central1`.

## Replacing the Temporal key

**The key expires on 2027-03-23.** After that every new run fails; chat and results keep working. Before then:

1. In Temporal Cloud, create a new API key for the same namespace.
2. `gcloud secrets versions add TEMPORAL_API_KEY --data-file=-`
3. Start a new version of the service, which reads it:
   `gcloud run services update SERVICE --region=us-central1 --update-secrets=TEMPORAL_API_KEY=TEMPORAL_API_KEY:latest`
4. Run a sample on the page. Then delete the old key in Temporal Cloud, and write the new date here.

## Going back to an earlier version

Deploy the old image again:

```bash
gcloud run revisions list --service=SERVICE --region=us-central1
gcloud run revisions describe REVISION --region=us-central1      # shows its image
gcloud run services update SERVICE --region=us-central1 --image=OLD_IMAGE
```

Don't move the traffic to an old revision instead. That pins it there: later changes, such as pausing, make a new revision
that gets no visitors. If the traffic is already pinned, this undoes it:

```bash
gcloud run services update-traffic SERVICE --region=us-central1 --to-latest
```

**Never go back to a version from before the staff list:** it answers anyone. The page needs this server.

## Backup

The staff's names and roles, and every decision, are only in schema `intake_public`. Nothing can rebuild them. Save the schema as
the database's owner, with a `pg_dump` at least as new as the server:

```bash
umask 077      # only you can read the file
pg_dump "$OWNER_URL" --schema=intake_public --format=custom --file="$HOME/intake_public-$(date +%F).dump"
```

**Keep the file private and out of the repo.** It holds staff names, their notes, the referrals and the questions asked.

To restore it into a database without this schema, create the login first, because the file doesn't hold it:

```bash
psql "$OWNER_URL" -c "CREATE ROLE intake_public_app LOGIN PASSWORD '...'"      # only if it is missing
pg_restore --dbname="$OWNER_URL" --no-owner --single-transaction FILE
```

If the schema is still there, the restore stops and changes nothing. Move the old one aside first:
`ALTER SCHEMA intake_public RENAME TO intake_public_old`. The sign-in accounts are in Supabase, not in this file.

Tested on Postgres 17, not on Supabase.

## Limits and costs

| What | Cost | Limit |
|---|---|---|
| OpenAI | About $0.01 a run | $5 a UTC day for everyone together, reserved before each call; $1.50, 100 runs and 30 questions a person. Runs that could not be started don't count |
| Cloud Run | About $0 when idle | None: one instance kept busy all month is about $65. A budget email goes out at $5 |
| Cloud Tasks, Healthcare API, Secret Manager, image storage | Within the free amounts at this size | None |
| Temporal Cloud, Supabase, Logfire | The plans already in use | |

The $5 is our own count, so a mistake in it would go unnoticed. Set a hard monthly limit in OpenAI's own settings too.

**Nobody is told yet when runs start to fail.** Look at the page or Logfire now and then, above all before the Temporal key
expires on 2027-03-23 ([how to replace it](#replacing-the-temporal-key)).

A failed run or question keeps its whole reservation, unless it is clear what it cost: OpenAI may have billed it. Requests
that OpenAI refuses are not charged. Timeouts and lost connections keep the reservation, and a run tries up to three times,
so a day of those can use up the $5 with little spent. One run that times out three times holds $1.13 of that person's $1.50,
which can end their runs until midnight UTC. For the first 5 minutes such a reservation counts as in progress, and the page
says that it is busy; after that, that the budget is used up.

Questions stay in Logfire as long as its plan keeps them (30 days on Personal and Team), and in the database until the
first new run after 30 days. The page says "at least 30 days": change that line if either gets shorter.
