"""Mock social platform used by the adapter test kit.

Simulates the parts of the Meta Graph API the Facebook profile needs, plus
scripted failures (rate limit, expired token, closed window) so the adapter's
error mapping can be tested without touching a real Page.
"""

from __future__ import annotations

import itertools
import json
import os
import time
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI(title="Mock Social Platform", version="0.1.0")

ids = itertools.count(1)
sent: list[dict[str, Any]] = []
failures: list[dict[str, Any]] = []
attempts: list[dict[str, Any]] = []


@app.post("/_mock/reset")
def reset() -> dict[str, str]:
    sent.clear()
    failures.clear()
    attempts.clear()
    return {"status": "reset"}


@app.get("/_mock/sent")
def list_sent() -> dict[str, Any]:
    return {
        "count": len(sent),
        "items": sent,
        "attempts": len(attempts),
        "attempt_items": attempts,
    }


@app.post("/_mock/plan")
async def plan(request: Request) -> dict[str, Any]:
    """Queue failures, for example: {"status": 429, "code": 613, "times": 1}."""
    body = await request.json()
    failures.extend(body.get("failures", [body]))
    return {"queued": len(failures)}


def _next_failure(body: Any) -> dict[str, Any] | None:
    """Return the next planned failure that applies to this request.

    A failure can carry `"match": "some text"` so unrelated traffic (for
    example the agent replying to test messages) never consumes it.
    """
    serialized = json.dumps(body)
    for index, failure in enumerate(failures):
        if failure.get("times", 1) <= 0:
            continue
        needle = failure.get("match")
        if needle and needle not in serialized:
            continue
        failure["times"] = failure.get("times", 1) - 1
        if failure["times"] <= 0:
            failures.pop(index)
        return failure
    return None


def _record(request: Request, body: Any) -> None:
    attempts.append(
        {
            "path": request.url.path,
            "at": time.time(),
            "body": body,
        }
    )


@app.get("/{version}/me")
def me(version: str, access_token: str = "") -> JSONResponse:
    if os.environ.get("MOCK_REQUIRE_TOKEN") and not access_token:
        return JSONResponse(
            status_code=401, content={"error": {"code": 190, "message": "expired token"}}
        )
    return JSONResponse({"id": os.environ.get("META_PAGE_ID", "1"), "name": "Mock Page"})


@app.post("/{version}/{target}/messages")
async def messages(version: str, target: str, request: Request) -> JSONResponse:
    body = await request.json()
    _record(request, body)

    failure = _next_failure(body)
    if failure:
        return JSONResponse(
            status_code=int(failure.get("status", 500)),
            content={
                "error": {
                    "code": failure.get("code", 1),
                    "message": failure.get("message", "mock failure"),
                }
            },
        )

    message_id = f"mid.mock.{next(ids)}"
    sent.append(
        {
            "kind": "message",
            "to": body.get("recipient", {}),
            "message": body.get("message", {}),
            "platform_message_id": message_id,
            "at": time.time(),
        }
    )
    return JSONResponse({"message_id": message_id, "recipient_id": body.get("recipient", {}).get("id")})


@app.post("/{version}/{comment_id}/comments")
async def comments(version: str, comment_id: str, request: Request) -> JSONResponse:
    body = await request.json()
    _record(request, body)

    failure = _next_failure(body)
    if failure:
        return JSONResponse(
            status_code=int(failure.get("status", 500)),
            content={
                "error": {
                    "code": failure.get("code", 1),
                    "message": failure.get("message", "mock failure"),
                }
            },
        )

    comment = f"comment.mock.{next(ids)}"
    sent.append(
        {
            "kind": "comment",
            "comment_id": comment_id,
            "message": body.get("message", ""),
            "platform_message_id": comment,
            "at": time.time(),
        }
    )
    return JSONResponse({"id": comment})


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
