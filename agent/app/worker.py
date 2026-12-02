"""Background loops: ingest, batch close, agent worker, outbox flusher."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone

import redis.asyncio as redis

from .batcher import Batcher
from .config import settings
from .conversation import open_conversation, record_inbound
from .db import SessionLocal
from .gemini import GeminiClient
from .models import AuditLog
from .outbox import flush_pending
from .pipeline import process_job
from .schemas import AgentJob, CommonMessage
from .streams import ack, ensure_group, read_group
from .understanding import message_wait

log = logging.getLogger(__name__)

CONSUMER = "agent-1"


class Runtime:
    def __init__(self, conn: redis.Redis) -> None:
        self.conn = conn
        self.batcher = Batcher(conn)
        self.gemini = GeminiClient()
        self.tasks: list[asyncio.Task] = []

    async def start(self) -> None:
        from .shop_config import apply_from_file

        apply_from_file()
        await ensure_group(self.conn, settings.inbox_stream, settings.stream_group)
        await ensure_group(
            self.conn, settings.agent_jobs_stream, settings.stream_group
        )
        self.tasks = [
            asyncio.create_task(self.ingest_loop(), name="ingest"),
            asyncio.create_task(self.close_loop(), name="batch-close"),
            asyncio.create_task(self.worker_loop(), name="agent-worker"),
            asyncio.create_task(self.flush_loop(), name="outbox-flush"),
        ]
        if settings.google_service_account_file:
            from .google_sync import run_forever as google_loop

            self.tasks.append(asyncio.create_task(google_loop(), name="google-sync"))

    async def stop(self) -> None:
        for task in self.tasks:
            task.cancel()
        for task in self.tasks:
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        self.tasks = []

    # ---- ingest ----

    async def ingest_loop(self) -> None:
        while True:
            try:
                entries = await read_group(
                    self.conn,
                    settings.inbox_stream,
                    settings.stream_group,
                    CONSUMER,
                    block_ms=1000,
                )
            except Exception as error:  # noqa: BLE001
                log.warning("inbox read failed: %s", error)
                await asyncio.sleep(1)
                continue

            for entry_id, fields in entries:
                try:
                    await self.ingest(fields)
                except Exception:  # noqa: BLE001
                    log.exception("ingest failed for entry %s", entry_id)
                finally:
                    await ack(
                        self.conn,
                        settings.inbox_stream,
                        settings.stream_group,
                        entry_id,
                    )

    async def ingest(self, fields: dict) -> None:
        raw = fields.get("payload")
        if not raw:
            return
        if isinstance(raw, str):
            raw = json.loads(raw)
        message = CommonMessage.model_validate(raw)

        session = SessionLocal()
        try:
            turn = open_conversation(session, message)
            fresh = record_inbound(session, message)
            session.commit()

            if not fresh:
                log.info("duplicate message %s dropped at the agent", message.message_id)
                return
            if turn.conversation.mode == "human":
                session.add(
                    AuditLog(
                        shop_id=message.shop_id,
                        actor="agent",
                        action="human_mode_message",
                        detail={"conversation_id": message.conversation_id},
                    )
                )
                session.commit()
                return
        finally:
            session.close()

        wait = message_wait(message)
        try:
            await self.batcher.add(
                message.conversation_id,
                message.model_dump_json(),
                wait,
            )
        except Exception as error:  # noqa: BLE001 - timer down: answer at once
            log.warning("batch timer unavailable, processing immediately: %s", error)
            await self._process_inline([message])

    async def _process_inline(self, messages: list[CommonMessage]) -> None:
        now = datetime.now(timezone.utc)
        job = AgentJob(
            shop_id=messages[0].shop_id,
            channel=messages[0].channel,
            conversation_id=messages[0].conversation_id,
            customer_channel_id=messages[0].customer_channel_id,
            messages=messages,
            first_at=now,
            closed_at=now,
        )
        await process_job(job, self.conn, self.batcher, self.gemini, epoch=-1)

    # ---- batch close ----

    async def close_loop(self) -> None:
        while True:
            try:
                due = await self.batcher.due()
            except Exception as error:  # noqa: BLE001
                log.warning("deadline poll failed: %s", error)
                await asyncio.sleep(1)
                continue

            for conversation_id in due:
                try:
                    await self.close_one(conversation_id)
                except Exception:  # noqa: BLE001
                    log.exception("batch close failed for %s", conversation_id)
                    await self.batcher.release(conversation_id)
            await asyncio.sleep(settings.batch_close_poll)

    async def close_one(self, conversation_id: str) -> None:
        claimed = await self.batcher.claim(conversation_id)
        if claimed is None:
            return
        messages, epoch, first_at = claimed

        now = datetime.now(timezone.utc)
        job = AgentJob(
            shop_id=messages[0]["shop_id"],
            channel=messages[0]["channel"],
            conversation_id=messages[0]["conversation_id"],
            customer_channel_id=messages[0]["customer_channel_id"],
            messages=messages,
            first_at=datetime.fromtimestamp(first_at, tz=timezone.utc),
            closed_at=now,
        )

        try:
            await self.conn.xadd(
                settings.agent_jobs_stream,
                {"payload": job.model_dump_json(), "epoch": epoch},
                maxlen=100_000,
                approximate=True,
            )
        except Exception:  # noqa: BLE001
            log.exception("could not enqueue agent job; requeueing batch")
            await self.batcher.requeue(conversation_id, messages, first_at)
            await self.batcher.release(conversation_id)

    # ---- agent worker ----

    async def worker_loop(self) -> None:
        while True:
            try:
                entries = await read_group(
                    self.conn,
                    settings.agent_jobs_stream,
                    settings.stream_group,
                    CONSUMER,
                    block_ms=1000,
                )
            except Exception as error:  # noqa: BLE001
                log.warning("job read failed: %s", error)
                await asyncio.sleep(1)
                continue

            for entry_id, fields in entries:
                conversation_id = ""
                try:
                    raw = fields.get("payload")
                    if isinstance(raw, str):
                        raw = json.loads(raw)
                    job = AgentJob.model_validate(raw)
                    conversation_id = job.conversation_id
                    epoch = int(fields.get("epoch") or 0)
                    await process_job(job, self.conn, self.batcher, self.gemini, epoch)
                except Exception:  # noqa: BLE001
                    log.exception("agent job failed for entry %s", entry_id)
                finally:
                    if conversation_id:
                        await self.batcher.release(conversation_id)
                    await ack(
                        self.conn,
                        settings.agent_jobs_stream,
                        settings.stream_group,
                        entry_id,
                    )

    # ---- outbox ----

    async def flush_loop(self) -> None:
        while True:
            session = SessionLocal()
            try:
                count = await flush_pending(self.conn, session)
                if count:
                    log.info("flushed %s queued outbound messages", count)
            except Exception:  # noqa: BLE001
                log.exception("outbox flush failed")
            finally:
                session.close()
            await asyncio.sleep(5)
