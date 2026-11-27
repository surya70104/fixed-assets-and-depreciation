"""A request must be saved BEFORE the caller is told it worked.

FastAPI's default runs the clean-up of a `yield` dependency (where `get_db` commits) AFTER the reply has been sent. Then a
screen that reloads at once can miss what it has just saved, and a failed commit is reported as success. The other tests
cannot see this: their client waits for the clean-up, and they replace `get_db`.
"""
from __future__ import annotations

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import app.db as database
from app.db import get_db
from app.main import app


def _uses_of_get_db(dependant):
    for child in dependant.dependencies:
        if child.call is get_db:
            yield child
        yield from _uses_of_get_db(child)


def _all_routes(routes):
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        else:  # newer FastAPI keeps an included router as one entry
            inner = getattr(route, "original_router", None) or getattr(route, "router", None)
            if inner is not None:
                yield from _all_routes(inner.routes)


def test_every_endpoint_commits_before_it_replies():
    uses = [(route.path, use.scope) for route in _all_routes(app.routes) for use in _uses_of_get_db(route.dependant)]
    assert len(uses) > 50, "the walk over the endpoints found too few to mean anything"
    assert [path for path, scope in uses if scope != "function"] == []


class _Session:
    def __init__(self, log, fail):
        self.log, self.fail = log, fail

    def execute(self, *_args, **_kwargs):
        return None

    def commit(self):
        self.log.append("commit")
        if self.fail:
            raise RuntimeError("the database refused the commit")

    def rollback(self):
        self.log.append("rollback")

    def close(self):
        self.log.append("close")


def _call(monkeypatch, *, fail: bool):
    log: list[str] = []
    monkeypatch.setattr(database, "get_sessionmaker", lambda: lambda: _Session(log, fail))
    monkeypatch.setattr(app, "dependency_overrides", {})

    async def spy(scope, receive, send):
        async def watched(message):
            if message["type"] == "http.response.start":
                log.append(f"reply {message['status']}")
            await send(message)

        await app(scope, receive, watched)

    TestClient(spy, raise_server_exceptions=False).get("/api/health")
    return log


def test_the_commit_happens_before_the_reply_is_sent(monkeypatch):
    assert _call(monkeypatch, fail=False) == ["commit", "close", "reply 200"]


def test_a_commit_that_fails_is_not_reported_as_success(monkeypatch):
    log = _call(monkeypatch, fail=True)
    assert log[:3] == ["commit", "rollback", "close"] and "reply 200" not in log and "reply 500" in log
