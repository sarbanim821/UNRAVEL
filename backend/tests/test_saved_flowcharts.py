"""Tests for the save / list / open / delete flowchart routes."""

from datetime import datetime, timedelta, timezone

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient
from pymongo.errors import ServerSelectionTimeoutError

import db
from flowchart import python_to_mermaid
from main import app
from saved_flowcharts import flowcharts_collection

SAMPLE_CODE = "def f(x):\n    if x:\n        return 1\n    return 2\n"


# --------------------------------------------------------------------------- #
# In-memory stand-in for the parts of pymongo's AsyncCollection we use.
# --------------------------------------------------------------------------- #
class _InsertResult:
    def __init__(self, inserted_id):
        self.inserted_id = inserted_id


class _DeleteResult:
    def __init__(self, deleted_count):
        self.deleted_count = deleted_count


class _FakeCursor:
    def __init__(self, docs):
        self._docs = docs
        self._limit = None

    def sort(self, keys):
        for key, direction in reversed(keys):  # stable multi-key sort
            self._docs.sort(key=lambda d: d[key], reverse=direction == -1)
        return self

    def limit(self, n):
        self._limit = n
        return self

    async def to_list(self, length=None):
        docs = self._docs if self._limit is None else self._docs[: self._limit]
        return [dict(d) for d in docs]


class FakeCollection:
    def __init__(self):
        self.docs: list[dict] = []

    async def insert_one(self, doc):
        doc.setdefault("_id", ObjectId())  # pymongo also adds _id to the passed dict
        self.docs.append(dict(doc))
        return _InsertResult(doc["_id"])

    def find(self, filter=None, projection=None):
        assert not filter
        docs = []
        for doc in self.docs:
            if projection:
                doc = {k: v for k, v in doc.items() if k == "_id" or projection.get(k)}
            docs.append(dict(doc))
        return _FakeCursor(docs)

    async def find_one(self, filter):
        return next((dict(d) for d in self.docs if d["_id"] == filter["_id"]), None)

    async def delete_one(self, filter):
        before = len(self.docs)
        self.docs = [d for d in self.docs if d["_id"] != filter["_id"]]
        return _DeleteResult(before - len(self.docs))


@pytest.fixture
def collection():
    fake = FakeCollection()
    app.dependency_overrides[flowcharts_collection] = lambda: fake
    yield fake
    app.dependency_overrides.clear()


@pytest.fixture
def client():
    return TestClient(app)


def stored(collection, title, minutes_ago):
    """Insert a document directly, with a controlled updated_at."""
    when = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    doc = {
        "_id": ObjectId(),
        "title": title,
        "code": "x = 1",
        "mermaid": python_to_mermaid("x = 1"),
        "created_at": when,
        "updated_at": when,
    }
    collection.docs.append(doc)
    return str(doc["_id"])


# --------------------------------------------------------------------------- #
# Save
# --------------------------------------------------------------------------- #
def test_save_returns_201_with_generated_mermaid(client, collection):
    response = client.post("/flowcharts", json={"title": "  My chart  ", "code": SAMPLE_CODE})
    assert response.status_code == 201
    body = response.json()
    assert ObjectId.is_valid(body["id"])
    assert body["title"] == "My chart"  # surrounding whitespace is trimmed
    assert body["code"] == SAMPLE_CODE
    assert body["mermaid"] == python_to_mermaid(SAMPLE_CODE)
    assert body["created_at"] == body["updated_at"]
    assert datetime.fromisoformat(body["created_at"]).tzinfo is not None
    assert response.headers["location"] == f"/flowcharts/{body['id']}"

    [doc] = collection.docs
    assert str(doc["_id"]) == body["id"]
    assert doc["mermaid"] == body["mermaid"]


def test_save_ignores_client_supplied_mermaid(client, collection):
    response = client.post(
        "/flowcharts",
        json={"title": "t", "code": "x = 1", "mermaid": "flowchart TD\n  evil"},
    )
    assert response.status_code == 201
    assert collection.docs[0]["mermaid"] == python_to_mermaid("x = 1")


def test_save_rejects_syntax_error_with_line_and_stores_nothing(client, collection):
    response = client.post("/flowcharts", json={"title": "bad", "code": "x = 1\nif x >:\n    pass\n"})
    assert response.status_code == 400
    body = response.json()
    assert body["error"] == "syntax_error"
    assert body["line"] == 2
    assert collection.docs == []


def test_save_rejects_misplaced_break(client, collection):
    response = client.post("/flowcharts", json={"title": "bad", "code": "break"})
    assert response.status_code == 400
    assert response.json()["message"] == "'break' outside loop"
    assert collection.docs == []


@pytest.mark.parametrize(
    "payload",
    [
        {"title": "   ", "code": "x = 1"},  # blank title
        {"title": "t" * 201, "code": "x = 1"},  # title too long
        {"title": "t"},  # missing code
        {"code": "x = 1"},  # missing title
        {"title": "t", "code": "x = 1\n" * 20_000},  # code over 100k chars
    ],
)
def test_save_validates_input(client, collection, payload):
    assert client.post("/flowcharts", json=payload).status_code == 422
    assert collection.docs == []


# --------------------------------------------------------------------------- #
# List
# --------------------------------------------------------------------------- #
def test_list_is_empty_initially(client, collection):
    response = client.get("/flowcharts")
    assert response.status_code == 200
    assert response.json() == []


def test_list_returns_newest_first_without_code(client, collection):
    old = stored(collection, "old", minutes_ago=30)
    new = stored(collection, "new", minutes_ago=1)
    mid = stored(collection, "mid", minutes_ago=10)

    body = client.get("/flowcharts").json()
    assert [item["id"] for item in body] == [new, mid, old]
    assert set(body[0]) == {"id", "title", "created_at", "updated_at"}  # no code/mermaid


def test_list_limit(client, collection):
    for i in range(5):
        stored(collection, f"c{i}", minutes_ago=i)
    body = client.get("/flowcharts", params={"limit": 2}).json()
    assert [item["title"] for item in body] == ["c0", "c1"]


@pytest.mark.parametrize("limit", [0, 201, "abc"])
def test_list_rejects_bad_limit(client, collection, limit):
    assert client.get("/flowcharts", params={"limit": limit}).status_code == 422


# --------------------------------------------------------------------------- #
# Open
# --------------------------------------------------------------------------- #
def test_open_returns_code_and_mermaid(client, collection):
    created = client.post("/flowcharts", json={"title": "open me", "code": SAMPLE_CODE}).json()
    response = client.get(f"/flowcharts/{created['id']}")
    assert response.status_code == 200
    assert response.json() == created


@pytest.mark.parametrize("flowchart_id", [str(ObjectId()), "not-an-id", "123"])
def test_open_unknown_or_malformed_id_is_404(client, collection, flowchart_id):
    response = client.get(f"/flowcharts/{flowchart_id}")
    assert response.status_code == 404
    assert response.json() == {"detail": "Flowchart not found"}


# --------------------------------------------------------------------------- #
# Delete
# --------------------------------------------------------------------------- #
def test_delete_removes_flowchart(client, collection):
    keep = stored(collection, "keep", minutes_ago=5)
    created = client.post("/flowcharts", json={"title": "bye", "code": "x = 1"}).json()

    response = client.delete(f"/flowcharts/{created['id']}")
    assert response.status_code == 204
    assert response.content == b""

    assert client.get(f"/flowcharts/{created['id']}").status_code == 404
    assert [item["id"] for item in client.get("/flowcharts").json()] == [keep]
    assert client.delete(f"/flowcharts/{created['id']}").status_code == 404  # already gone


@pytest.mark.parametrize("flowchart_id", [str(ObjectId()), "not-an-id"])
def test_delete_unknown_or_malformed_id_is_404(client, collection, flowchart_id):
    assert client.delete(f"/flowcharts/{flowchart_id}").status_code == 404


# --------------------------------------------------------------------------- #
# Database problems
# --------------------------------------------------------------------------- #
class _BrokenCollection:
    error = ServerSelectionTimeoutError(
        "cannot reach mongodb+srv://alice:supersecret@cluster0.example.mongodb.net/"
    )

    def find(self, *args, **kwargs):
        raise self.error

    async def find_one(self, *args, **kwargs):
        raise self.error

    async def insert_one(self, *args, **kwargs):
        raise self.error

    async def delete_one(self, *args, **kwargs):
        raise self.error


@pytest.mark.parametrize(
    ("method", "path", "kwargs"),
    [
        ("get", "/flowcharts", {}),
        ("get", f"/flowcharts/{ObjectId()}", {}),
        ("post", "/flowcharts", {"json": {"title": "t", "code": "x = 1"}}),
        ("delete", f"/flowcharts/{ObjectId()}", {}),
    ],
)
def test_database_errors_become_503_without_credentials(client, method, path, kwargs):
    app.dependency_overrides[flowcharts_collection] = lambda: _BrokenCollection()
    try:
        response = getattr(client, method)(path, **kwargs)
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 503
    body = response.json()
    assert body["error"] == "database_unavailable"
    assert "supersecret" not in body["detail"]
    assert "<redacted-mongo-uri>" in body["detail"]


def test_missing_mongo_uri_is_503(client, monkeypatch):
    monkeypatch.setattr(db, "_sync_dotenv", lambda: None)
    monkeypatch.delenv("MONGO_URI", raising=False)
    response = client.get("/flowcharts")
    assert response.status_code == 503
    assert "MONGO_URI" in response.json()["detail"]


def test_cors_allows_delete_from_frontend(client):
    response = client.options(
        f"/flowcharts/{ObjectId()}",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "DELETE"},
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
