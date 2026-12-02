"""Agent service: FastAPI plus the background loops (ingest, batch, worker).

Run with: `uvicorn app.main:app --host 0.0.0.0 --port 8090`
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

import redis.asyncio as redis
from fastapi import FastAPI

from .admin_api import router as admin_router
from .config import settings
from .db import init_db
from .worker import Runtime

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    conn = redis.from_url(settings.redis_url, decode_responses=True)
    runtime = Runtime(conn)
    await runtime.start()
    app.state.runtime = runtime
    log.info("agent runtime started (gemini=%s)", "on" if runtime.gemini.enabled else "off")
    try:
        yield
    finally:
        await runtime.stop()
        await conn.aclose()
        log.info("agent runtime stopped")


app = FastAPI(title="Shop Agent", version="0.1.0", lifespan=lifespan)
app.include_router(admin_router)


@app.get("/health")
async def health() -> dict:
    runtime: Runtime | None = getattr(app.state, "runtime", None)
    return {
        "status": "ok",
        "gemini": bool(runtime and runtime.gemini.enabled),
        "streams": {
            "inbox": settings.inbox_stream,
            "jobs": settings.agent_jobs_stream,
            "outbox": settings.outbox_stream,
        },
    }


@app.get("/internal/queues")
async def queues() -> dict:
    """Queue depths for monitoring and the dashboard health card."""
    conn = redis.from_url(settings.redis_url, decode_responses=True)
    try:
        sizes = {
            name: await conn.xlen(name)
            for name in (
                settings.inbox_stream,
                settings.agent_jobs_stream,
                settings.outbox_stream,
            )
        }
        pending = {}
        for name in (settings.inbox_stream, settings.agent_jobs_stream):
            try:
                info = await conn.xpending(name, settings.stream_group)
                pending[name] = info.get("pending", 0) if isinstance(info, dict) else 0
            except Exception:  # noqa: BLE001
                pending[name] = -1
        return {"lengths": sizes, "pending": pending}
    finally:
        await conn.aclose()


@app.get("/metrics")
async def metrics():
    """Prometheus text metrics (queue depth + build info)."""
    from fastapi.responses import Response
    from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Gauge, generate_latest

    registry = CollectorRegistry()
    conn = redis.from_url(settings.redis_url, decode_responses=True)
    try:
        for stream, label in (
            (settings.inbox_stream, "inbox"),
            (settings.agent_jobs_stream, "jobs"),
            (settings.outbox_stream, "outbox"),
        ):
            gauge = Gauge(
                f"shop_agent_{label}_stream_length",
                f"Entries in the {label} stream",
                registry=registry,
            )
            try:
                gauge.set(await conn.xlen(stream))
            except Exception:  # noqa: BLE001
                gauge.set(-1)
    finally:
        await conn.aclose()
    return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)
