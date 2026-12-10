import time
from pathlib import Path
from typing import Any

import pytest

from equival.data import rapidapi, store


@pytest.fixture(autouse=True)
def fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("UPSTASH_REDIS_REST_URL", "UPSTASH_REDIS_REST_TOKEN", "EQUIVAL_CACHE_DIR"):
        monkeypatch.delenv(var, raising=False)
    store.clear_memory()


def test_disk_survives_a_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EQUIVAL_CACHE_DIR", str(tmp_path))
    store.put("k", {"a": 1}, 60)
    store.clear_memory()  # a new process
    assert store.get("k") == {"a": 1}


def test_disk_entries_expire(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EQUIVAL_CACHE_DIR", str(tmp_path))
    store.put("k", 1, 60)
    store.clear_memory()
    monkeypatch.setattr(time, "time", lambda: 10**12)
    assert store.get("k") is None


def test_redis_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UPSTASH_REDIS_REST_URL", "https://example.upstash.io")
    monkeypatch.setenv("UPSTASH_REDIS_REST_TOKEN", "t")
    db: dict[str, str] = {}
    sent: list[tuple[str, ...]] = []

    def fake(*command: str) -> Any:
        sent.append(command)
        if command[0] == "SET":
            db[command[1]] = command[2]
            return "OK"
        return db.get(command[1])

    monkeypatch.setattr(store, "_redis", fake)
    store.put("k", [1, 2], 3600)
    store.clear_memory()
    assert store.get("k") == [1, 2]
    assert sent[0] == ("SET", "equival:k", "[1, 2]", "EX", "3600")


def test_a_broken_store_is_a_miss(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UPSTASH_REDIS_REST_URL", "https://example.upstash.io")
    monkeypatch.setenv("UPSTASH_REDIS_REST_TOKEN", "t")

    def down(*command: str) -> Any:
        raise OSError("unreachable")

    monkeypatch.setattr(store, "_redis", down)
    store.put("k", 1, 60)  # must not raise
    store.clear_memory()
    assert store.get("k") is None


def test_statements_are_asked_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EQUIVAL_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("RAPIDAPI_KEY", "k")
    sent: list[str] = []

    class Answer:
        def __enter__(self) -> "Answer":
            return self

        def __exit__(self, *a: object) -> None:
            return None

        def read(self) -> bytes:
            return b'{"timeseries": {"result": []}}'

    def fake_urlopen(req: Any, timeout: int) -> Answer:
        sent.append(req.full_url)
        return Answer()

    monkeypatch.setattr(rapidapi.urllib.request, "urlopen", fake_urlopen)
    rapidapi.statements("AAPL")
    store.clear_memory()  # even after a restart
    rapidapi.statements("AAPL")
    assert len(sent) == 1
