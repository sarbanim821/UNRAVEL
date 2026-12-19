from fastapi.testclient import TestClient

import db
from main import app


class _FakeDatabase:
    def __init__(self, name: str, ping_result=None, ping_exc: Exception | None = None):
        self.name = name
        self._ping_result = ping_result if ping_result is not None else {"ok": 1.0}
        self._ping_exc = ping_exc
        self.commands: list[str] = []

    async def command(self, cmd: str):
        self.commands.append(cmd)
        if self._ping_exc is not None:
            raise self._ping_exc
        return self._ping_result


class _FakeMongoClient:
    def __init__(self, uri: str, ping_result=None, ping_exc: Exception | None = None):
        self.uri = uri
        self.closed = False
        self._dbs: dict[str, _FakeDatabase] = {}
        self._ping_result = ping_result
        self._ping_exc = ping_exc

    def __getitem__(self, name: str) -> _FakeDatabase:
        if name not in self._dbs:
            self._dbs[name] = _FakeDatabase(name, self._ping_result, self._ping_exc)
        return self._dbs[name]

    async def close(self) -> None:
        self.closed = True


def test_db_uses_flowapp_and_db_health_succeeds(monkeypatch):
    created: list[_FakeMongoClient] = []

    def fake_factory(uri: str, **kwargs):
        instance = _FakeMongoClient(uri)
        created.append(instance)
        return instance

    monkeypatch.setattr(db, "AsyncMongoClient", fake_factory)
    monkeypatch.setattr(db, "_sync_dotenv", lambda: None)
    monkeypatch.setenv("MONGO_URI", "mongodb://localhost:27017")
    db._client = None

    with TestClient(app) as client:
        response = client.get("/db-health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "database": "flowapp"}
        assert len(created) == 1
        assert "flowapp" in created[0]._dbs
        assert created[0]._dbs["flowapp"].commands == ["ping"]

    assert created[0].closed is True


def test_db_health_returns_503_and_redacts_credentials_on_failure(monkeypatch):
    secret_uri = "mongodb+srv://alice:supersecret@cluster0.example.mongodb.net/flowapp"

    def fake_factory(uri: str, **kwargs):
        return _FakeMongoClient(
            uri,
            ping_exc=RuntimeError(f"Could not connect to {secret_uri}"),
        )

    monkeypatch.setattr(db, "AsyncMongoClient", fake_factory)
    monkeypatch.setattr(db, "_sync_dotenv", lambda: None)
    monkeypatch.setenv("MONGO_URI", secret_uri)
    db._client = None

    with TestClient(app) as client:
        response = client.get("/db-health")
        assert response.status_code == 503
        body = response.json()
        assert body["status"] == "error"
        assert body["database"] == "flowapp"
        assert "supersecret" not in body["detail"]
        assert "<redacted-mongo-uri>" in body["detail"]


def test_db_health_returns_503_when_mongo_uri_missing(monkeypatch):
    monkeypatch.setattr(db, "_sync_dotenv", lambda: None)
    monkeypatch.delenv("MONGO_URI", raising=False)
    db._client = None

    with TestClient(app) as client:
        response = client.get("/db-health")
        assert response.status_code == 503
        body = response.json()
        assert body["status"] == "error"
        assert body["database"] == "flowapp"
        assert "MONGO_URI" in body["detail"]
        # Non-DB endpoints still work when MongoDB is unconfigured
        assert client.get("/health").status_code == 200


def test_loads_mongo_uri_from_dotenv_file(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("MONGO_URI=mongodb://127.0.0.1:27017\n", encoding="utf-8")

    monkeypatch.setattr(db, "ENV_PATH", env_file)
    monkeypatch.setattr(db, "_env_mtime_ns", None)
    monkeypatch.delenv("MONGO_URI", raising=False)

    assert db.get_mongo_uri() == "mongodb://127.0.0.1:27017"
