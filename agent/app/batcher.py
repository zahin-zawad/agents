"""Quiet-timer message batching (F44).

A batch holds the messages one customer sends in a row. Each new message
restarts the quiet timer using the code-only wait for the newest message. The
batch closes on the timer, the maximum wait, or the maximum size. A batch is
claimed with a per-conversation lock so one conversation has one worker.

Redis layout
------------
`batch:list:{conversation}`      list of common messages, oldest first
`batch:meta:{conversation}`      first_at / last_at / wait_until / size
`batch:deadlines`                sorted set, score = the close time
`batch:epoch:{conversation}`     incremented by every message (late detection)
`batch:lock:{conversation}`      short lease held by the closing worker
`batch:proc:{conversation}`      scratch key used while claiming
"""

from __future__ import annotations

import json
import time
from typing import Any

import redis.asyncio as redis
from redis.exceptions import RedisError

from .config import settings

LOCK_SECONDS = 60


def _keys(conversation_id: str) -> dict[str, str]:
    return {
        "list": f"batch:list:{conversation_id}",
        "meta": f"batch:meta:{conversation_id}",
        "epoch": f"batch:epoch:{conversation_id}",
        "lock": f"batch:lock:{conversation_id}",
        "proc": f"batch:proc:{conversation_id}",
    }


class Batcher:
    def __init__(self, conn: redis.Redis) -> None:
        self.conn = conn
        self.deadlines = "batch:deadlines"

    async def add(self, conversation_id: str, message_json: str, wait: float) -> int:
        """Append a message and move the quiet timer. Returns the new epoch."""
        keys = _keys(conversation_id)
        now = time.time()

        epoch = int(await self.conn.incr(keys["epoch"]))
        await self.conn.expire(keys["epoch"], 7 * 86_400)

        first_at = await self.conn.hget(keys["meta"], "first_at")
        first_at = float(first_at) if first_at else now
        deadline = min(now + max(0.0, wait), first_at + settings.batch_max_wait)

        pipe = self.conn.pipeline(transaction=True)
        pipe.rpush(keys["list"], message_json)
        pipe.hset(
            keys["meta"],
            mapping={
                "first_at": first_at,
                "last_at": now,
                "wait_until": deadline,
                "epoch": epoch,
            },
        )
        pipe.expire(keys["meta"], 3_600)
        pipe.zadd(self.deadlines, {conversation_id: deadline})
        await pipe.execute()

        size = await self.conn.llen(keys["list"])
        await self.conn.hset(keys["meta"], "size", size)
        if size >= settings.batch_max_size:
            await self.conn.zadd(self.deadlines, {conversation_id: now})
        return epoch

    async def due(self, limit: int = 20) -> list[str]:
        try:
            return await self.conn.zrangebyscore(
                self.deadlines, "-inf", time.time(), start=0, num=limit
            )
        except RedisError:
            return []

    async def claim(self, conversation_id: str) -> tuple[list[dict[str, Any]], int, float] | None:
        """Take the lock and move the batch out of the list. None if busy/empty."""
        keys = _keys(conversation_id)

        acquired = await self.conn.set(
            keys["lock"], "1", nx=True, ex=LOCK_SECONDS
        )
        if not acquired:
            return None

        exists = await self.conn.exists(keys["list"])
        if not exists:
            await self.release(conversation_id)
            await self.conn.zrem(self.deadlines, conversation_id)
            return None

        epoch_raw = await self.conn.get(keys["epoch"])
        epoch = int(epoch_raw or 0)
        first_raw = await self.conn.hget(keys["meta"], "first_at")
        first_at = float(first_raw) if first_raw else time.time()

        pipe = self.conn.pipeline(transaction=True)
        pipe.rename(keys["list"], keys["proc"])
        pipe.delete(keys["meta"])
        pipe.zrem(self.deadlines, conversation_id)
        await pipe.execute()

        raw_items = await self.conn.lrange(keys["proc"], 0, -1)
        await self.conn.delete(keys["proc"])

        messages = []
        for raw in raw_items:
            try:
                messages.append(json.loads(raw))
            except json.JSONDecodeError:
                continue
        if not messages:
            await self.release(conversation_id)
            return None
        return messages, epoch, first_at

    async def release(self, conversation_id: str) -> None:
        await self.conn.delete(_keys(conversation_id)["lock"])

    async def epoch(self, conversation_id: str) -> int:
        raw = await self.conn.get(_keys(conversation_id)["epoch"])
        return int(raw or 0)

    async def requeue(
        self,
        conversation_id: str,
        messages: list[dict[str, Any]],
        first_at: float,
    ) -> None:
        """Put a closed-but-unsent batch back in front of newer messages."""
        keys = _keys(conversation_id)
        payloads = [json.dumps(message, ensure_ascii=False) for message in messages]
        if payloads:
            await self.conn.lpush(keys["list"], *reversed(payloads))

        now = time.time()
        current = await self.conn.zscore(self.deadlines, conversation_id)
        deadline = current if current is not None else now + settings.batch_max_wait
        pipe = self.conn.pipeline(transaction=True)
        pipe.hset(
            keys["meta"],
            mapping={
                "first_at": min(first_at, now),
                "last_at": now,
                "wait_until": deadline,
                "epoch": await self.epoch(conversation_id),
                "size": len(messages),
            },
        )
        pipe.expire(keys["meta"], 3_600)
        pipe.zadd(self.deadlines, {conversation_id: deadline})
        await pipe.execute()
