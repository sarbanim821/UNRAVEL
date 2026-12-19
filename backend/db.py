"""Async MongoDB connection management for the ``flowapp`` database."""

from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path

from dotenv import load_dotenv
from pymongo import AsyncMongoClient
from pymongo.asynchronous.collection import AsyncCollection
from pymongo.asynchronous.database import AsyncDatabase

DB_NAME = "flowapp"
FLOWCHARTS_COLLECTION = "flowcharts"
ENV_PATH = Path(__file__).resolve().parent / ".env"

_URI_RE = re.compile(r"mongodb(?:\+srv)?://\S+", re.IGNORECASE)

_client: AsyncMongoClient | None = None
_client_uri: str | None = None
_client_loop: asyncio.AbstractEventLoop | None = None
_env_mtime_ns: int | None = None


def _sync_dotenv() -> None:
    """Load ``backend/.env``, reloading automatically if the file changed on disk."""
    global _env_mtime_ns
    try:
        mtime_ns = ENV_PATH.stat().st_mtime_ns
    except OSError:
        return

    if _env_mtime_ns is None:
        load_dotenv(ENV_PATH, override=False)
        _env_mtime_ns = mtime_ns
    elif mtime_ns != _env_mtime_ns:
        load_dotenv(ENV_PATH, override=True)
        _env_mtime_ns = mtime_ns


class DatabaseNotConfigured(RuntimeError):
    """``MONGO_URI`` is missing from the environment and ``backend/.env``."""


def get_mongo_uri() -> str:
    """Return ``MONGO_URI`` from the environment / ``backend/.env``."""
    _sync_dotenv()
    uri = (os.getenv("MONGO_URI") or "").strip()
    if not uri:
        raise DatabaseNotConfigured("MONGO_URI is not configured in backend/.env")
    return uri


def redact_uri(message: str) -> str:
    """Strip any MongoDB connection URI (and embedded credentials) from text."""
    return _URI_RE.sub("<redacted-mongo-uri>", message)


async def get_client() -> AsyncMongoClient:
    """Return a shared ``AsyncMongoClient`` bound to the current event loop."""
    global _client, _client_uri, _client_loop

    uri = get_mongo_uri()
    loop = asyncio.get_running_loop()

    if (
        _client is None
        or _client_uri != uri
        or _client_loop is not loop
        or _client_loop.is_closed()
    ):
        if _client is not None and _client_loop is loop and not loop.is_closed():
            await _client.close()
        # tz_aware: datetimes come back as UTC-aware, so the API emits "+00:00".
        _client = AsyncMongoClient(uri, serverSelectionTimeoutMS=5000, tz_aware=True)
        _client_uri = uri
        _client_loop = loop

    return _client


async def get_database() -> AsyncDatabase:
    """Return the ``flowapp`` database handle."""
    client = await get_client()
    return client[DB_NAME]


async def get_flowcharts_collection() -> AsyncCollection:
    """Return the ``flowapp.flowcharts`` collection."""
    db = await get_database()
    return db[FLOWCHARTS_COLLECTION]


async def ping_database() -> dict:
    """Ping the ``flowapp`` database to verify connectivity."""
    db = await get_database()
    result = await db.command("ping")
    if not result or result.get("ok") != 1:
        raise RuntimeError("MongoDB ping did not return ok=1")
    return {"status": "ok", "database": db.name}


async def close_database() -> None:
    """Close the active ``AsyncMongoClient`` if open on the current loop."""
    global _client, _client_uri, _client_loop
    client, loop = _client, _client_loop
    _client = None
    _client_uri = None
    _client_loop = None
    if client is not None and loop is not None and not loop.is_closed():
        try:
            if loop is asyncio.get_running_loop():
                await client.close()
        except RuntimeError:
            pass
