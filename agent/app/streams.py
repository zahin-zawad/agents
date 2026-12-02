from __future__ import annotations

import json
from typing import Any

import redis.asyncio as redis
from redis.exceptions import ResponseError

MAXLEN = 100_000


def client(url: str) -> redis.Redis:
    return redis.from_url(url, decode_responses=True)


async def ensure_group(conn: redis.Redis, stream: str, group: str) -> None:
    try:
        await conn.xgroup_create(stream, group, id="0", mkstream=True)
    except ResponseError as error:
        if "BUSYGROUP" not in str(error):
            raise


async def add_json(
    conn: redis.Redis, stream: str, field: str, value: Any
) -> str:
    payload = value if isinstance(value, str) else value.model_dump_json()
    return await conn.xadd(
        stream, {field: payload}, maxlen=MAXLEN, approximate=True
    )


async def read_group(
    conn: redis.Redis,
    stream: str,
    group: str,
    consumer: str,
    count: int = 50,
    block_ms: int = 500,
) -> list[tuple[str, dict[str, Any]]]:
    reply = await conn.xreadgroup(
        group,
        consumer,
        {stream: ">"},
        count=count,
        block=block_ms,
    )
    entries: list[tuple[str, dict[str, Any]]] = []
    if not reply:
        return entries
    for _stream, items in reply:
        for entry_id, fields in items:
            entries.append((entry_id, fields))
    return entries


async def ack(conn: redis.Redis, stream: str, group: str, entry_id: str) -> None:
    await conn.xack(stream, group, entry_id)


def decode(value: str | Any) -> Any:
    if isinstance(value, str):
        return json.loads(value)
    return value
