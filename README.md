# AI Sales and Order Assistant (Phase 1)

A working vertical slice of the system in `docs/`: a Rust **Universal Social
Adapter** driven by YAML channel profiles, a Python **agent** that batches
messages, understands Bangla / English / Banglish, answers from PostgreSQL only,
takes Cash-on-Delivery orders, and a FastAPI + React owner dashboard.

The adapter contains no platform-specific code. Facebook differences live in
`profiles/facebook.yaml`; a second channel is a second profile.

## What works in this slice

| Feature | Where |
|---|---|
| F01 message gateway, verification, dedupe, rate limit | `adapter/src/inbound/` |
| F02/F03 understanding + intent/detail extraction | `agent/app/gemini.py`, `agent/app/understanding.py` |
| F09 product/price/stock answers from the DB | `agent/app/handlers.py`, `agent/app/order_engine.py` |
| F10/F11 COD order flow, phone/address checks, zones | `agent/app/order_engine.py` |
| F15 owner notifications (Telegram, DB fallback) | `agent/app/notify.py` |
| F25 simple shop setup from `shop.yaml` | `shop.yaml`, `agent/app/shop_config.py` |
| F29 style presets and greeting rule | `agent/app/style.py`, `agent/app/composer.py` |
| F30 universal adapter + common message format | `contract/`, `adapter/` |
| F31 policy engine (reply window, human mode) | `agent/app/policy_engine.py` |
| F36–F38 basic Google Sheets sync and order write-back | `agent/app/google_sync.py` |
| F43 profile library + adapter test kit | `profiles/`, `scripts/adapter_test_kit.py` |
| F44 quiet-timer batching | `agent/app/batcher.py`, `agent/app/worker.py` |
| Owner dashboard (inbox, orders, products, alerts) | `dashboard/` |

At most **two Gemini calls per batch**: one understanding call and one reply
call. With `GEMINI_API_KEY` empty the deterministic fallback keeps the whole
flow runnable and testable offline.

## Architecture

```
 Facebook / other platform
        │  webhook (signed)
        ▼
 ┌──────────────────────────┐        profiles/*.yaml
 │ Rust Universal Adapter   │◄────── (mapping, sends, rules)
 │ verify → map → dedupe    │
 └──────────┬───────────────┘
            │ common message (contract/common-message.schema.json)
            ▼
      Redis Stream: inbox_stream
            │
 ┌──────────┴───────────────┐
 │ Python agent             │
 │ ingest → batch timer     │  Redis: quiet timers, locks, epochs
 │ close → separate stream  │
 │ understand → decide      │──── PostgreSQL (facts only)
 │ compose → validate       │
 │ policy engine            │
 └──────────┬───────────────┘
            │ outbound (contract/outbound.schema.json)
            ▼
      Redis Stream: outbox_stream
            │
 ┌──────────┴───────────────┐
 │ Rust Universal Adapter   │──► platform send API (or mock platform)
 └──────────────────────────┘
```

Reliability rules: inbound messages are stored in PostgreSQL before batching;
the outbox row is committed before the stream write; the adapter deduplicates by
message id and by outbound idempotency key; a conversation is handled by one
worker at a time (Redis lock, 60 s lease).

## Repository layout

```
adapter/            Rust (Axum/Tokio) Universal Social Adapter
agent/              Python agent (FastAPI + background loops)
  app/              config, models, batching, pipeline, order engine, admin API
  tests/            unit tests (understanding, policy, order engine)
contract/           versioned JSON Schemas: the Rust↔Python seam
profiles/           channel profiles (facebook.yaml, _template.yaml)
catalog/            optional CSV catalog (same columns as the Sheets templates)
dashboard/api/      FastAPI app serving the admin router
dashboard/web/      React + Vite owner panel
mock_platform/      fake Graph API for the adapter test kit
scripts/            seed, import_catalog, replay, adapter test kit, acceptance
infra/              docker-compose, Dockerfiles, Prometheus, Grafana, nginx
docs/               product and engineering documentation (v8)
```

## Quick start (Docker Compose)

Prerequisites: Docker with Compose v2.

```bash
cp .env.example .env          # optional; defaults work for local demos
docker compose -f infra/docker-compose.yml up -d --build
docker compose -f infra/docker-compose.yml --profile tools run --rm seed
```

The seed script loads a small demo catalog (Black Polo, Oversized T-shirt,
Cotton Panjabi) with variants, delivery zones and a weekend offer. To load the
owner's CSV catalog instead (same headers as the Google Sheet templates):

```bash
make import-catalog
```

The stack exposes:

| Service | URL |
|---|---|
| Adapter | http://localhost:8080/health |
| Agent | http://localhost:8090/health |
| Dashboard API | http://localhost:8091/api/admin/overview |
| Dashboard | http://localhost:3000 |
| Mock platform | http://localhost:8081/_mock/sent |
| Prometheus / Grafana | http://localhost:9090 · http://localhost:3001 |

Send a demo conversation (four short messages → one batched reply):

```bash
python3 scripts/replay.py --scenario chat --delay 1
```

Then open the dashboard, go to **Inbox**, pick the conversation, and watch the
agent answer. Confirm the order with:

```bash
python3 scripts/replay.py --scenario button --payload confirm
```

Orders appear under **Orders** and in the `orders` table. With no
`GEMINI_API_KEY` the replies come from deterministic templates, so the demo is
fully offline.

**Important:** the local compose file points the adapter at the mock platform
`http://mock:8080` so nothing is sent to Facebook. For a real Page, set
`META_GRAPH_BASE=https://graph.facebook.com`, `META_PAGE_TOKEN`,
`META_APP_SECRET` and `META_PAGE_ID`, and register the webhook at
`https://your-domain/webhook/facebook`.

## Local development

- Python 3.11+ (3.12 recommended), PostgreSQL 16 with pgvector, Redis 7.
- Rust 1.85+ for the adapter (`cargo run --manifest-path adapter/Cargo.toml`).

```bash
cp .env.example .env
# terminal 1: infrastructure
docker compose -f infra/docker-compose.yml up -d postgres redis mock

# terminal 2: agent (from the repository root, so profiles/ is found)
PYTHONPATH=agent uvicorn app.main:app --port 8090

# terminal 3: adapter
cargo run --manifest-path adapter/Cargo.toml

# terminal 4: dashboard
cd dashboard/web && npm install && npm run dev
```

## Configuration

Everything runtime-specific is environment configuration (`.env.example`).
Channel differences are data, in `profiles/`:

- secrets are references (`secret://...`), never literals; the loader rejects
  a profile that embeds a secret.
- `capabilities` tell the agent what the channel can render (buttons, text
  limit); the agent degrades gracefully when buttons are unavailable.
- `errors` maps platform error codes to standard codes used for retry
  decisions.
- `policy` describes the reply window and escalation requirements.

`agent/app/capabilities.py` reads the same profiles the adapter uses, so the
two halves cannot drift.

## Tests

```bash
make test-python    # unit tests in a python:3.12 container
make testkit        # adapter test kit against the mock platform
make acceptance     # 20 price/stock questions checked against the database
make test-web       # React production build
```

The adapter test kit checks: handshake accept/reject, signature rejection, text,
button and comment mapping, duplicate suppression, text/button/comment sends,
rate-limit retry, expired-token and closed-window no-retry, health, absence of
literal secrets in profiles, and a 20-event load run. `make acceptance` sends 20
fresh price and stock questions through the adapter and checks every reply
against PostgreSQL.

## Shop setup

`shop.yaml` is the Phase 1 owner configuration (F25): shop name, style preset,
greeting, address style, closing line, and per-channel style overrides. It is
applied on agent start and by `make seed`. Channel tokens never go in this file;
they stay behind `secret://` references in `profiles/`.

## Operating notes

- **Reply window:** the agent blocks replies when `reply_window_expires_at` has
  passed and logs an audit entry. Phase 1 only answers customers who just
  messaged, so this is a guard not a normal path.
- **Human handoff:** a handoff switches the conversation to `human` mode; the
  agent stops replying and the message appears in the dashboard inbox. Press
  *Hand back* to return it to `auto`.
- **Encryption:** phone numbers and addresses are encrypted with
  `DATA_ENCRYPTION_KEY`. Without a key they are stored with a `plain:` prefix
  for local development only.
- **Google Sheets:** put the service-account JSON in `secrets/`, set
  `GOOGLE_SERVICE_ACCOUNT_FILE=/srv/secrets/<file>.json` and the sheet ids to
  enable sync; otherwise the agent reads PostgreSQL only. Catalog rows are read
  every `GOOGLE_SYNC_INTERVAL` seconds (default 300), invalid rows are skipped
  and audited, and a confirmed order is appended to the Orders tab immediately
  and only once (`orders.sheet_synced`).
- **Phase 1 scope:** voice, images, documents, payment methods other than COD,
  knowledge base, couriers and proactive follow-ups are deliberately not
  implemented yet (see `docs/21_Phase_1_Core_Agent.md`).

See `IMPLEMENTATION.md` for the doc-to-code map and the Phase 1 exit checks.
