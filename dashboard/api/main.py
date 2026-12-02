"""Dashboard API service.

Reuses the agent's admin router against the same PostgreSQL database, so the
dashboard never needs a second model layer. Deployed as its own container in
front of the React panel.
"""

from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.admin_api import router as admin_router

app = FastAPI(title="Shop Dashboard API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip()
        for origin in os.environ.get(
            "DASHBOARD_ORIGINS", "http://localhost:5173,http://localhost:3000"
        ).split(",")
        if origin.strip()
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(admin_router)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "dashboard-api"}
