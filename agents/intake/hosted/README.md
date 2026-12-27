# The public server

Lets a visitor of the public page run one of the 42 committed sample referrals again, watch its steps, and ask questions
about the referrals. **For synthetic data only.** There are no logins and no uploads. Real patient data would need
signed agreements with every vendor below, logins, an access log, and no page text in Logfire. The reasons for each
choice are in [temporal-chat-design.md](../docs/temporal-chat-design.md).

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
| `settings.py` | The environment variables, and the two keys derived from `INTAKE_SECRET` |
| `errors.py` | One plain answer for each kind of error |
| `views.py` | The JSON the page gets, and the names of a chat answer's citations |
| `tasks.py` | Queues a run in Cloud Tasks |
| `run.py`, `workflow.py`, `activities.py` | One run, as a Temporal workflow |
| `store.py` | The tables, and the limits on runs, questions and money |
| `setup.py` | Creates the tables and publishes the samples' results; run by hand |

| Route | Answer |
|---|---|
| `POST /api/runs` `{event_id}` | 202 `{id}`; 404 not a sample; 429 a limit; 503 paused or not queued |
| `GET /api/runs/{id}` | A run or a published result, with its steps; 404 |
| `GET /api/runs/{id}/pages/{n}.png` | A page's image, kept by the browser for a year; 404 |
| `POST /api/chat` `{question, chat_id?, run_id?}` | `{chat_id, answer}`; 404 no such chat or referral; 409 the last question is still being answered, or the open fax is still being read; 422 the question's length; 429 a limit; 503 paused or no answer |
| `POST /internal/work` `{job_id}` | For Cloud Tasks only. 200 when the run has ended, or was shown as failed before it could start; 403 wrong secret; 5xx to be called again |
| `GET /health` | 200 |

Any of them answers 408 if the request's body takes more than 10 seconds to arrive.

## Settings

A missing one stops the server at start, with a message that names it. A newline at the end of a value is ignored.

| Variable | Needed | What |
|---|---|---|
| `DATABASE_URL` | Always | The login `intake_public_app`, never the owner. On Supabase use the **session** pooler (port 5432): the transaction pooler drops the timeouts we set. On Cloud Run it must end in `?sslmode=require` (or `verify-ca`, `verify-full`): by default Postgres goes on without encryption if TLS is refused |
| `INTAKE_SECRET` | Always | At least 32 random characters: `openssl rand -hex 32`. Changing it gives every visitor a new day's limits |
| `ALLOWED_ORIGIN` | Always | The page's address, `https://priorclear.lifeopsapp.com`, with no trailing slash. Only one is accepted, so change it when the page moves |
| `TEMPORAL_ADDRESS` | Always | `localhost:7233` locally |
| `TEMPORAL_NAMESPACE`, `TEMPORAL_API_KEY` | Cloud Run | Without them: namespace `default`, no key and no TLS |
| `OPENAI_API_KEY` | Cloud Run | Also locally if the model is `openai:…` |
| `GOOGLE_FHIR_STORE` | Cloud Run | The store's URL, ending in `/fhir`. Without it the server reads Medplum, from the `MEDPLUM_*` variables |
| `TASKS_QUEUE` | Cloud Run | `projects/P/locations/L/queues/Q`. Without it runs happen inside the server's own process |
| `PUBLIC_URL` | Cloud Run | This service's own address, for Cloud Tasks to call |
| `LOGFIRE_TOKEN` | Cloud Run | |
| `INTAKE_MODEL` | No | `openai:gpt-6.1-terra`. Cloud Run takes no other, because the daily limit counts in its prices |
| `INTAKE_PAUSED` | No | `1` refuses new runs and questions |

## Running it on your machine

Free: the model runs on the Codex login. It needs Postgres, Medplum (`providers/medplum/`), Tesseract and the `temporal`
command.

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
INTAKE_MODEL=openai-codex:gpt-6.1-terra PORT=8020 uv run python -m agents.intake.hosted.app

cd web/intake && VITE_API_URL=http://localhost:8020 npm run dev
```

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
  --set-env-vars=TEMPORAL_ADDRESS=ADDRESS:7233,TEMPORAL_NAMESPACE=NAMESPACE,GOOGLE_FHIR_STORE=https://healthcare.googleapis.com/v1/projects/PROJECT/locations/us-central1/datasets/DATASET/fhirStores/STORE/fhir,TASKS_QUEUE=projects/PROJECT/locations/us-central1/queues/QUEUE,PUBLIC_URL=https://SERVICE-PROJECT_NUMBER.us-central1.run.app,ALLOWED_ORIGIN=https://priorclear.lifeopsapp.com
```

- `--timeout=900` matters: the call that holds a run open can take 12 minutes.
- `--max-instances=1` matters: a chat's "one question at a time" is kept in memory.
- `--no-invoker-iam-check` makes the service public. `/internal/work` checks its own secret.
- Runs in progress survive a deployment. Any change to the order of steps in `workflow.py` needs Temporal's patching.
- Old images count towards the free 0.5 GB of storage. Each is about 0.18 GB, so keep two.

## Pausing it

```bash
gcloud run services update SERVICE --region=us-central1 --update-env-vars=INTAKE_PAUSED=1    # 0 to go on
```

New runs and questions get a polite refusal. Runs already queued finish. The page's list and results are static files
and keep working. To stop all cost, delete the service: `gcloud run services delete SERVICE --region=us-central1`.

## Replacing the Temporal key

**The key expires on 2027-03-23.** After that every new run fails; chat and results keep working. Before then:

1. In Temporal Cloud, create a new API key for the same namespace.
2. `gcloud secrets versions add TEMPORAL_API_KEY --data-file=-`
3. Start a new version of the service, which reads it:
   `gcloud run services update SERVICE --region=us-central1 --update-secrets=TEMPORAL_API_KEY=TEMPORAL_API_KEY:latest`
4. Run a sample on the page. Then delete the old key in Temporal Cloud, and write the new date here.

## Going back to an earlier version

```bash
gcloud run revisions list --service=SERVICE --region=us-central1
gcloud run services update-traffic SERVICE --region=us-central1 --to-revisions=REVISION=100
```

Later deployments don't get traffic until `--to-latest`. The page alone still works without this server: build it
without `VITE_API_URL`.

## Costs

| What | Cost | Limit |
|---|---|---|
| OpenAI | About $0.006 a run | $5 a UTC day for everyone together, reserved before each call; $1.50, 5 runs and 30 questions a visitor |
| Cloud Run | About $0 when idle | None: one instance kept busy all month is about $65. A budget email goes out at $5 |
| Cloud Tasks, Healthcare API, Secret Manager, image storage | Within the free amounts at this size | None |
| Temporal Cloud, Supabase, Logfire | The plans already in use | |

A failed run or question keeps its whole reservation, because OpenAI may have billed it. So a bad day at OpenAI can use
up the $5 with little spent. For the first 5 minutes such a reservation counts as in progress, and the page says that it
is busy; after that, that the budget is used up.

Questions stay in Logfire as long as its plan keeps them (30 days on Personal and Team), and in the database until the
first new run after 30 days. The page says "at least 30 days": change that line if either gets shorter.
