import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from pymongo.errors import PyMongoError

from api_errors import flowchart_error_response
from db import DB_NAME, close_database, get_database, ping_database, redact_uri
from flowchart import MAX_CODE_CHARS, FlowchartError, python_to_flowchart_data
from saved_flowcharts import router as saved_flowcharts_router

MAX_BODY_BYTES = 256 * 1024  # 256 KiB hard ceiling on raw HTTP request bodies


class _BodyTooLarge(Exception):
    pass


class BodySizeLimitMiddleware:
    """Reject oversized HTTP request bodies with 413 before JSON parsing."""

    def __init__(self, app, max_bytes: int = MAX_BODY_BYTES):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Fast check on Content-Length header when present.
        for key, value in scope.get("headers", ()):
            if key == b"content-length":
                try:
                    if int(value) > self.max_bytes:
                        await self._send_413(scope, receive, send)
                        return
                except ValueError:
                    pass
                break

        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise _BodyTooLarge()
            return message

        try:
            await self.app(scope, limited_receive, send)
        except _BodyTooLarge:
            await self._send_413(scope, receive, send)

    async def _send_413(self, scope, receive, send):
        response = JSONResponse(
            status_code=413,
            content={
                "error": "payload_too_large",
                "message": (
                    f"Request body exceeds the {self.max_bytes // 1024} KB limit "
                    f"(maximum code length is {MAX_CODE_CHARS:,} characters)."
                ),
                "max_bytes": self.max_bytes,
                "max_code_chars": MAX_CODE_CHARS,
            },
        )
        await response(scope, receive, send)


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        app.state.db = await get_database()
    except Exception:
        # Defer connection errors to /db-health and DB-backed routes so
        # non-DB endpoints (/health, /flowchart) remain available.
        app.state.db = None
    try:
        yield
    finally:
        await close_database()


DEFAULT_CORS_ORIGINS = ["http://localhost:5173"]


def _cors_origins() -> list[str]:
    raw = os.getenv("CORS_ORIGINS", "")
    origins = [origin.strip().rstrip("/") for origin in raw.split(",") if origin.strip()]
    return origins or DEFAULT_CORS_ORIGINS


app = FastAPI(title="Unravel API", lifespan=lifespan)

# Added before CORSMiddleware so CORS stays outermost and 413 responses include CORS headers.
app.add_middleware(BodySizeLimitMiddleware, max_bytes=MAX_BODY_BYTES)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(saved_flowcharts_router)


@app.exception_handler(PyMongoError)
async def mongo_error_handler(request: Request, exc: PyMongoError):
    """Any MongoDB failure (unreachable, bad auth, ...) becomes a 503 without secrets."""
    return JSONResponse(
        status_code=503,
        content={"error": "database_unavailable", "detail": redact_uri(str(exc))},
    )


class FlowchartRequest(BaseModel):
    code: str = Field(..., max_length=MAX_CODE_CHARS, description="Python source code")


class NodeLineSpan(BaseModel):
    start_line: int
    end_line: int


class CodeStatsResponse(BaseModel):
    lines: int
    functions: int
    classes: int
    loops: int
    branches: int
    try_blocks: int
    max_depth: int


class FlowchartResponse(BaseModel):
    mermaid: str
    summary: str
    details: list[str]
    stats: CodeStatsResponse
    node_lines: dict[str, NodeLineSpan]


class SyntaxErrorResponse(BaseModel):
    error: str = "syntax_error"
    message: str
    line: int | None
    column: int | None
    end_line: int | None
    end_column: int | None
    text: str | None


class DbHealthResponse(BaseModel):
    status: str
    database: str = DB_NAME


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get(
    "/db-health",
    response_model=DbHealthResponse,
    responses={503: {"description": "MongoDB is unreachable or misconfigured"}},
)
async def db_health():
    """Ping the MongoDB ``flowapp`` database configured via ``MONGO_URI``."""
    try:
        return await ping_database()
    except Exception as exc:
        return JSONResponse(
            status_code=503,
            content={
                "status": "error",
                "database": DB_NAME,
                "detail": redact_uri(str(exc)),
            },
        )


@app.post(
    "/flowchart",
    response_model=FlowchartResponse,
    responses={
        400: {"model": SyntaxErrorResponse, "description": "Code has a syntax error"},
        422: {"description": "Invalid request, or code too large/complex"},
    },
)
def flowchart(request: FlowchartRequest):
    """Statically parse Python code with `ast` and return a Mermaid flowchart.

    The code is never executed.
    """
    try:
        return FlowchartResponse(**python_to_flowchart_data(request.code))
    except FlowchartError as exc:
        return flowchart_error_response(exc)
