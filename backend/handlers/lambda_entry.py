"""Lambda entry point for API Gateway HTTP API (payload format 2.0).

Deployment target::

    handlers.lambda_entry.handler

The application handler is built lazily on the FIRST invocation and
cached for the lifetime of the execution environment.
``bootstrap.build_handler`` constructs boto3 resources/clients, the
KMS envelope cipher, DynamoDB repositories and the Cognito-claims
authenticator — expensive work that must not repeat per request.

Local development and tests keep using ``bootstrap.build_local_handler``
or ``handlers.api.create_handler`` directly; this module is the
production wiring point only.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

Handler = Callable[[dict[str, Any], Any], dict[str, Any]]

_handler: Handler | None = None


def _default_builder() -> Handler:
    # Deferred import: keeps boto3 and the production dependency graph
    # out of the import path for in-memory tests and tooling.
    from bootstrap import build_handler

    return build_handler()


def handler(event: dict[str, Any], context: Any = None) -> dict[str, Any]:
    """API Gateway HTTP API v2 event -> application response."""
    global _handler
    if _handler is None:
        _handler = _default_builder()
    return _handler(event, context)


def reset() -> None:
    """Drop the cached handler so the next invocation rebuilds.

    Intended for tests and local reconfiguration — production Lambda
    environments never call this (a warm container keeps its handler).
    """
    global _handler
    _handler = None
