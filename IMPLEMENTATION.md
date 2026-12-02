# Implementation map (Phase 1)

This file connects the product documentation in `docs/` to the code, records the
seam between the Rust adapter and the Python agent, and lists how the Phase 1
"Done When" checks are covered.

## 1. The seam

`contract/` is the only thing both services agree on.

| File | Used by | Purpose |
|---|---|---|
| `common-message.schema.json` | adapter → agent | channel-neutral inbound message |
| `agent-job.schema.json` | agent internal | a closed batch handed to the worker |
| `outbound.schema.json` | agent → adapter | reply with text, choices, attachments, idempotency key |

`message_id` is included in the common message even though the doc example does
not show it: the adapter uses it for deduplication and the agent stores it as
`messages.channel_message_id` with a unique constraint.

`reply_context` is optional and channel-neutral. Facebook comments use
`{"mode": "public", "comment_id": ...}`; the adapter's profile decides what
`mode: public` means. No platform name appears in the contract.

## 2. Message path

1. `adapter/src/inbound/mod.rs` verifies the profile's verification method
   (HMAC-SHA256 for Facebook), maps the body with `inbound.events`
   (`adapter/src/mapper.rs`), drops duplicates, rate-limits per customer and
   appends to `inbox_stream`. It answers 200 immediately.
2. `agent/app/worker.py::ingest_loop` stores the message in PostgreSQL
   (`open_conversation`, `record_inbound`), then adds it to the conversation
   batch (`agent/app/batcher.py`) with the code-only wait from F44.
3. `close_loop` claims a due batch (lock + atomic list move), builds an
   `AgentJob`, and pushes it to `agent_jobs_stream`.
4. `worker_loop` runs `agent/app/pipeline.py`: Gemini call 1 (`understanding`),
   code routing (`handlers.route`), Gemini call 2 (`composer.compose`),
   validation (`validator.py`), policy check (`policy_engine.py`), late-message
   check (Redis epoch), then a durable outbox write.
5. `outbox.publish` commits `outbound_outbox` and appends to `outbox_stream`.
   A background flusher retries rows whose stream write failed.
6. `adapter/src/outbound/` renders the profile's request, sends it, deduplicates
   by idempotency key, retries transient errors, and maps platform errors to
   standard codes.

## 3. Facts and AI

Facts come from PostgreSQL in `order_engine.py` and `handlers.py`. Gemini never
sets a price, stock count, delivery charge or total:

- call 1 returns language, intents, product words, variant guess, quantity,
  temperature and confidence;
- code resolves the product/variant, reads price and stock, computes the offer
  and zone charge;
- call 2 receives the code-owned `Plan` and may only phrase it;
- `validator.py` rejects any number in the reply that is not present in the
  plan or in code-owned prompt text, then retries once and finally falls back to
  `composer.template`.

## 4. Order state machine

`orders` is created only from `order_drafts`:

```
product → variant (only if the product has variants)
        → quantity
        → name → phone (validated) → address (validated)
        → summary (Confirm / Edit / Cancel)
        → confirmed  → outbound message + owner notification
```

`order_drafts.conversation_id` is unique. `orders.draft_key` is unique, so the
same draft cannot produce two orders. Stock is decremented through
`variants.sold_by_assistant` at confirmation, keeping the sheet's stock number
authoritative.

## 5. Batching (F44)

- Wait per message: button/human/anger 0 s; complete question 3 s; other 5 s;
  unfinished 8 s (`understanding.message_wait`).
- Redis sorted set of deadlines; each new message restarts the timer.
- Batch closes at the deadline, at 20 s after the first message, or at 10
  messages.
- `batch:epoch:{conversation}` increments on every message. If it changes after
  the batch closed but before sending, the draft is discarded, the messages are
  pushed back in front of the new batch, and processing repeats (late-message
  rule). Nothing partial is sent.
- The batch lock has a 60 s lease, matching the documented stuck-lock recovery.
- If Redis timers are unavailable, ingest logs it and processes the message
  inline with a safe fallback rather than dropping it.

## 6. Phase 1 exit checks

| "Done When" | Evidence / implementation |
|---|---|
| Ask price/stock and confirm an order that is saved | `scripts/replay.py`, dashboard Orders, `orders` table |
| 20/20 correct price and stock answers | `scripts/acceptance.py` (20 questions through the adapter, checked against PostgreSQL); all values read from DB in `handlers.product_plan` |
| Duplicate Facebook events never duplicate orders | adapter dedupe + `messages.channel_message_id` unique + `orders.draft_key` unique |
| Owner notification within 10 s | `notify_owner` runs before the pipeline commits; Telegram or dashboard |
| Invalid phone/address asked again | `validate_phone`, `validate_address`, `advance_order` |
| New chat greeting and style presets | `shop.yaml`, `agent/app/style.py`, `composer.compose`, `validator` greeting/emoji rules |
| Shop setup from a configuration file | `shop.yaml` applied by `agent/app/shop_config.py` on start and by `make seed` |
| Facebook works only through the profile | no platform names in `adapter/src` outside generic code; `profiles/facebook.yaml` |
| Four messages → one reply | `batcher.py`; demo replay sends four with 1 s gaps |
| Late message joins the batch | epoch check + `batcher.requeue` |
| Timer stopped → no message lost | ingest catches timer failure and processes inline |
| Adapter test kit passes | `scripts/adapter_test_kit.py` against `mock_platform/` |
| Policy blocks outside the window | `policy_engine.check_reply` + audit log |
| Sheet price change used within 5 min | `google_sync.run_forever` (default 300 s) writes only valid rows and audits skipped rows |
| Confirmed order appears in Sheets once | `schedule_order_write` on confirmation + `_write_orders` + `orders.sheet_synced` |

## 7. Deliberate Phase 1 gaps

- No voice/image/document understanding (Phase 2). Media messages are stored and
  answered with a text fallback.
- No knowledge base: policy questions hand over to a human instead of guessing.
- COD only; no bKash/Nagad/courier integrations.
- No follow-ups, no live-sale engine, no Google Docs/Drive, no multi-shop UI.
- Approval mode exists as a conversation field but the approval UI is Phase 2.
- Alembic is not wired yet; tables are created from SQLAlchemy metadata. Add
  migrations before the first production deploy.
