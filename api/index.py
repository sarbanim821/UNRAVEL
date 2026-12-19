"""Vercel serverless entrypoint for the FastAPI backend.

Mounts ``backend/main.py`` under ``/api`` so requests rewritten from
``/api/<route>`` resolve to the same routes used in local development
(``/health``, ``/db-health``, ``/flowchart``, ``/flowcharts``).
"""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi import FastAPI

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from main import app as backend_app, lifespan  # noqa: E402

app = FastAPI(title="Unravel API", lifespan=lifespan)
app.mount("/api", backend_app)
