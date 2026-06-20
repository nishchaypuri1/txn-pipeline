# AI-Powered Transaction Processing Pipeline

A backend service that accepts a dirty CSV of financial transactions, processes
it asynchronously through a Celery/Redis job queue, cleans the data, flags
anomalies, classifies uncategorised transactions with an LLM (Gemini 1.5
Flash), generates a narrative spending summary, and exposes everything
through a polling REST API.

Architecture diagram: [`docs/architecture.svg`](docs/architecture.svg)

## Stack

| Concern        | Choice                                   |
|-----------------|-------------------------------------------|
| API framework   | FastAPI                                   |
| Database        | PostgreSQL (SQLAlchemy + Alembic)         |
| Job queue       | Celery + Redis                            |
| LLM             | Google Gemini 1.5 Flash (free tier)       |
| Containerised   | Docker + Docker Compose                   |

The entire system — API, worker, Redis, Postgres, and migrations — starts
with a single `docker compose up`. No manual setup steps.

## Project layout

```
app/
  api/         FastAPI routers (jobs.py — the 4 required endpoints)
  core/        Settings / configuration
  db/          SQLAlchemy engine + session
  models/      Job, Transaction, JobSummary ORM models
  schemas/     Pydantic request/response schemas
  services/    Pure business logic: cleaning, anomaly detection, LLM client, aggregation
  workers/     Celery app + the orchestrating pipeline task
  main.py      FastAPI app entrypoint
alembic/       DB migrations (one initial migration creating all tables)
tests/         Unit tests for cleaning + anomaly detection (pytest)
docs/          Architecture diagram
transactions.csv   Sample input file from the assignment
```

**Why this layout:** `services/` holds pure, synchronous, side-effect-free
functions (clean a list of dicts in, get cleaned rows out) so they're trivial
to unit test without a database or network call. `workers/tasks.py` is the
only place that wires those services together with DB writes — it's the
orchestrator, not the logic. This keeps the Celery task itself thin and the
actual pipeline steps independently testable and reusable (e.g. from a
script, or a future second entrypoint).

## Quickstart

```bash
git clone <your-repo-url>
cd txn-pipeline
cp .env.example .env
# (optional) put a free Gemini key in .env — see below. Works without one too.
docker compose up --build
```

That's it. On first run, `docker compose` will:
1. Start Postgres and Redis, waiting for healthchecks.
2. Run `alembic upgrade head` once (the `migrate` service) to create all tables.
3. Start the FastAPI API on `http://localhost:8000`.
4. Start the Celery worker, ready to process jobs.

API docs (Swagger UI) are available at `http://localhost:8000/docs` once
running.

### Getting a free Gemini API key (optional)

1. Go to https://aistudio.google.com/app/apikey
2. Create a key (no billing required for the free tier of `gemini-1.5-flash`).
3. Put it in `.env` as `GEMINI_API_KEY=...`.

**If you skip this step**, the pipeline still runs end-to-end: classification
falls back to a deterministic keyword-based classifier, and the narrative
summary falls back to a templated summary computed from the same aggregated
stats. Both fallback paths are exercised by the same code path retries would
take, so the job still completes successfully and `llm_failed` is set to
`true` on the affected rows/summary so you can see fallback was used.

## API Endpoints

### `POST /jobs/upload`
Upload a CSV. Validates required columns, creates a `Job` row
(`status=pending`), enqueues the Celery task, and returns immediately.

```bash
curl -X POST http://localhost:8000/jobs/upload \
  -F "file=@transactions.csv"
```

Response:
```json
{
  "job_id": "5efe47d4-141a-4628-b275-ce3513ef848d",
  "status": "pending",
  "filename": "transactions.csv",
  "row_count_raw": 95
}
```

### `GET /jobs/{job_id}/status`
Poll job status. Once `completed`, includes a `summary` field with
high-level stats.

```bash
curl http://localhost:8000/jobs/5efe47d4-141a-4628-b275-ce3513ef848d/status
```

Response (completed):
```json
{
  "job_id": "5efe47d4-141a-4628-b275-ce3513ef848d",
  "status": "completed",
  "filename": "transactions.csv",
  "row_count_raw": 95,
  "row_count_clean": 85,
  "created_at": "2026-06-20T15:46:10.891581",
  "started_at": "2026-06-20T15:46:10.950000",
  "completed_at": "2026-06-20T15:46:12.300000",
  "error_message": null,
  "summary": {
    "total_transactions": 85,
    "anomaly_count": 5,
    "risk_level": "high",
    "total_spend_inr": 1339923.0,
    "total_spend_usd": 74185.14
  }
}
```

### `GET /jobs/{job_id}/results`
Full structured output: cleaned transactions, flagged anomalies, per-category
spend breakdown, and the LLM narrative summary. Returns `409` if the job
hasn't completed yet.

```bash
curl http://localhost:8000/jobs/5efe47d4-141a-4628-b275-ce3513ef848d/results
```

### `GET /jobs`
List all jobs, optionally filtered by status.

```bash
curl http://localhost:8000/jobs
curl "http://localhost:8000/jobs?status=completed"
```

## The processing pipeline (runs in the Celery worker)

1. **Data cleaning** — dates normalised to ISO 8601 (handles both
   `DD-MM-YYYY` and `YYYY/MM/DD`), `$` stripped from amounts, currency/status
   uppercased, blank categories set to `Uncategorised`, exact duplicate rows
   dropped.
2. **Anomaly detection** — flags transactions where `amount > 3x` the
   account's median amount (computed within that job), and flags
   USD-denominated transactions at domestic-only merchants (Swiggy, Ola,
   IRCTC).
3. **LLM classification** — rows missing a category are batched (20 per
   call) and sent to Gemini 1.5 Flash in a single prompt per batch — not one
   call per row.
4. **LLM narrative summary** — one call producing total spend by currency,
   top 3 merchants, anomaly count, a short narrative, and a `risk_level`.
5. **Retry logic** — both LLM call types retry up to 3x with exponential
   backoff (via `tenacity`). If all retries fail, the affected rows/summary
   are marked `llm_failed=true` using the deterministic fallback output, and
   the job still completes — a bad LLM call never fails the whole job.

## Data model

- **Job**: `id, filename, status, row_count_raw, row_count_clean, created_at, started_at, completed_at, error_message`
- **Transaction**: cleaned fields (`date, merchant, amount, currency, status, category, account_id, notes`) plus `is_anomaly, anomaly_reason, llm_category, llm_failed`
- **JobSummary**: `total_spend_inr, total_spend_usd, top_merchants (JSON), category_breakdown (JSON), anomaly_count, narrative, risk_level, llm_summary_failed`

## Running tests

Tests cover the pure business logic (cleaning + anomaly detection) and don't
require Docker:

```bash
pip install -r requirements.txt
pip install pytest
pytest tests/ -v
```

## Local development (without Docker)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # edit DATABASE_URL / REDIS to point at local services
alembic upgrade head
uvicorn app.main:app --reload          # terminal 1
celery -A app.workers.celery_app worker --loglevel=info   # terminal 2
```

## Scaling notes (100x traffic)

Where this would break first, and what would change — see the architecture
diagram for the request lifecycle this reasoning maps onto:

- **Connection pool exhaustion**: the API's SQLAlchemy pool (`pool_size=10,
  max_overflow=20`) and a single Postgres instance would saturate quickly
  under concurrent uploads. Fix: PgBouncer in front of Postgres, read
  replicas for the polling-heavy `GET` endpoints, and a connection pool sized
  per-worker rather than per-process.
- **Synchronous CSV parsing in the request path**: `upload_job` reads and
  parses the whole file in the request handler before enqueueing. At scale,
  move validation to a cheap header-only check and defer full parsing to the
  worker, so the API stays responsive under large/concurrent uploads.
- **Single Redis instance as both broker and result backend**: becomes a
  single point of failure and a throughput ceiling. Fix: Redis Cluster, or
  split broker (RabbitMQ) from result backend, and add dedicated queues by
  job size/priority.
- **One LLM call per batch is still serial per job**: large CSVs with many
  uncategorised rows would serialise many batches per worker. Fix: fan out
  batches as independent Celery subtasks (`group`/`chord`) so they run in
  parallel across workers, then a final callback aggregates and runs the
  summary step.
- **No idempotency / dedup at the API layer**: re-uploading the same file
  creates a new Job each time. At scale, add a content hash check to detect
  and short-circuit duplicate uploads.
- **Vertical worker concurrency**: `--concurrency=2` is fine for a take-home;
  production would run multiple worker replicas behind Kubernetes HPA scaling
  on Redis queue depth, with separate worker pools for CPU-bound cleaning vs
  I/O-bound LLM calls.
