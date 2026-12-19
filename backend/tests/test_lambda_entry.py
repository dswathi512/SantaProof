"""Phase 7 — Lambda entry point (``handlers.lambda_entry.handler``).

Verifies the production entry point lazily builds the application
handler once per execution environment, caches it across invocations,
passes API Gateway v2 events through unchanged, and rebuilds after
``reset()``. The real ``bootstrap.build_handler`` is never invoked —
``_default_builder`` is monkeypatched.
"""

from __future__ import annotations

import pytest

import handlers.lambda_entry as entry


@pytest.fixture(autouse=True)
def _clean_handler():
    entry.reset()
    yield
    entry.reset()


def _fake_builder(counter: list):
    def build():
        counter.append(1)

        def app(event, context=None):
            return {
                "statusCode": 200,
                "headers": {"Content-Type": "application/json"},
                "body": '{"echo": true}',
            }

        return app

    return build


def test_handler_builds_application_lazily_once(monkeypatch):
    builds: list[int] = []
    monkeypatch.setattr(entry, "_default_builder", _fake_builder(builds))

    event = {"version": "2.0", "rawPath": "/health"}
    first = entry.handler(event, context=object())
    second = entry.handler(event)

    assert first["statusCode"] == 200
    assert second["body"] == first["body"]
    assert builds == [1]  # built once, reused for the warm container


def test_handler_passes_event_and_context_through(monkeypatch):
    seen = []

    def build():
        def app(event, context=None):
            seen.append((event, context))
            return {"statusCode": 204, "body": ""}

        return app

    monkeypatch.setattr(entry, "_default_builder", build)
    event = {"version": "2.0", "rawPath": "/health"}
    ctx = object()
    entry.handler(event, ctx)
    assert seen == [(event, ctx)]


def test_reset_forces_rebuild(monkeypatch):
    builds: list[int] = []
    monkeypatch.setattr(entry, "_default_builder", _fake_builder(builds))

    entry.handler({})
    entry.reset()
    entry.handler({})
    assert builds == [1, 1]


def test_build_failure_propagates_and_retries(monkeypatch):
    attempts: list[int] = []

    def flaky():
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("missing COGNITO_ISSUER")
        return _fake_builder([])()

    monkeypatch.setattr(entry, "_default_builder", flaky)
    with pytest.raises(RuntimeError):
        entry.handler({})
    # A failed build is not cached — the next invocation retries.
    assert entry.handler({"version": "2.0"})["statusCode"] == 200
    assert len(attempts) == 2


def test_package_exports_are_unambiguous():
    """The two Lambda entry points must be distinct, clearly named
    exports — the API handler and the health-only handler can never
    be confused at the package level."""
    import handlers
    import handlers.health

    assert handlers.api_handler is handlers.lambda_entry.handler
    assert handlers.health_lambda_handler is handlers.health.lambda_handler
    assert handlers.api_handler is not handlers.health_lambda_handler
