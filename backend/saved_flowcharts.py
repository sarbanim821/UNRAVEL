"""Routes to save, list, open and delete flowcharts stored in MongoDB.

Documents live in ``flowapp.flowcharts``:
    {_id: ObjectId, title, code, mermaid, created_at, updated_at}

The Mermaid text is always generated here from the saved code (never taken
from the client), so a stored chart always matches its code.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, StringConstraints
from pymongo.asynchronous.collection import AsyncCollection

from api_errors import flowchart_error_response
from db import DatabaseNotConfigured, get_flowcharts_collection
from flowchart import MAX_CODE_CHARS, FlowchartError, python_to_mermaid

MAX_TITLE_CHARS = 200
DEFAULT_LIST_LIMIT = 50
MAX_LIST_LIMIT = 200

router = APIRouter(prefix="/flowcharts", tags=["flowcharts"])

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TITLE_CHARS)]


class FlowchartCreate(BaseModel):
    title: Title
    code: str = Field(..., max_length=MAX_CODE_CHARS, description="Python source code")


class FlowchartSummary(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime


class FlowchartDetail(FlowchartSummary):
    code: str
    mermaid: str


async def flowcharts_collection() -> AsyncCollection:
    """Dependency: the flowcharts collection, or 503 if MongoDB isn't configured."""
    try:
        return await get_flowcharts_collection()
    except DatabaseNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None


Collection = Annotated[AsyncCollection, Depends(flowcharts_collection)]


def _object_id(flowchart_id: str) -> ObjectId:
    """Parse an id from the URL; malformed ids are reported as not found."""
    if not ObjectId.is_valid(flowchart_id):
        raise HTTPException(status_code=404, detail="Flowchart not found")
    return ObjectId(flowchart_id)


def _summary(doc: dict) -> FlowchartSummary:
    return FlowchartSummary(
        id=str(doc["_id"]),
        title=doc["title"],
        created_at=doc["created_at"],
        updated_at=doc["updated_at"],
    )


def _detail(doc: dict) -> FlowchartDetail:
    return FlowchartDetail(**_summary(doc).model_dump(), code=doc["code"], mermaid=doc["mermaid"])


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=FlowchartDetail,
    responses={
        400: {"description": "Code has a syntax error (includes line/column)"},
        422: {"description": "Invalid request, or code too large/complex"},
        503: {"description": "MongoDB is unreachable or not configured"},
    },
)
async def save_flowchart(payload: FlowchartCreate, collection: Collection, response: Response):
    """Save Python code and its generated flowchart. The code is never executed."""
    try:
        mermaid = python_to_mermaid(payload.code)
    except FlowchartError as exc:
        return flowchart_error_response(exc)

    now = datetime.now(timezone.utc)
    doc = {
        "title": payload.title,
        "code": payload.code,
        "mermaid": mermaid,
        "created_at": now,
        "updated_at": now,
    }
    result = await collection.insert_one(doc)
    doc["_id"] = result.inserted_id
    response.headers["Location"] = f"/flowcharts/{result.inserted_id}"
    return _detail(doc)


@router.get("", response_model=list[FlowchartSummary])
async def list_flowcharts(
    collection: Collection,
    limit: Annotated[int, Query(ge=1, le=MAX_LIST_LIMIT)] = DEFAULT_LIST_LIMIT,
):
    """List saved flowcharts, most recently updated first (without code/mermaid)."""
    cursor = (
        collection.find({}, {"title": 1, "created_at": 1, "updated_at": 1})
        .sort([("updated_at", -1), ("_id", -1)])
        .limit(limit)
    )
    return [_summary(doc) for doc in await cursor.to_list()]


@router.get("/{flowchart_id}", response_model=FlowchartDetail, responses={404: {"description": "Not found"}})
async def open_flowchart(flowchart_id: str, collection: Collection):
    """Return one saved flowchart, including its code and Mermaid text."""
    doc = await collection.find_one({"_id": _object_id(flowchart_id)})
    if doc is None:
        raise HTTPException(status_code=404, detail="Flowchart not found")
    return _detail(doc)


@router.delete(
    "/{flowchart_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "Not found"}},
)
async def delete_flowchart(flowchart_id: str, collection: Collection):
    """Delete a saved flowchart."""
    result = await collection.delete_one({"_id": _object_id(flowchart_id)})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Flowchart not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
