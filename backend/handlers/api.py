"""API Gateway HTTP API (payload v2) Lambda handler.

Request lifecycle:

    event -> route match -> auth (actor | identity | none)
          -> request parsing -> service invocation -> JSON response

Security invariants enforced here:

- Actor identity comes EXCLUSIVELY from ``ActorContext.actor_user_id``
  produced by ``LambdaRequestAuthenticator`` — never from the request
  body, query string, path parameters or headers.
- Authentication runs before ANY service call on protected routes;
  an ``AuthenticationError`` maps to 401 and the service is never
  invoked.
- No route exposes arbitrary assignment lookup, full generation
  mappings, or organizer-visible private recovery plans — only the
  actor-scoped service methods that already enforce those rules.
- ``seed`` parameters accepted by services for deterministic tests
  are deliberately NOT exposed over HTTP.
- Error responses contain a machine-readable code only — no stack
  traces, exception messages, subjects, tokens or internal IDs.
"""

from __future__ import annotations

import base64
import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, is_dataclass
from datetime import date, datetime
from enum import Enum
from typing import Any
from urllib.parse import unquote

from auth import (
    ActorContext,
    AuthenticatedIdentity,
    AuthenticationError,
    LambdaRequestAuthenticator,
)
from models import (
    ExchangeStatus,
    GiftStatus,
    GiftTransferability,
    OrganizerParticipationMode,
    ParticipantStatus,
)
from models.common import DomainModel
from repositories.errors import (
    ConsistencyError,
    DuplicateError,
    NotFoundError,
    VersionConflictError,
)
from services import (
    AssignmentService,
    ExchangeNotFoundError,
    ExchangeService,
    GiftService,
    InvalidOrganizerModeError,
    InvalidRestrictionError,
    InvalidWishlistError,
    NotificationService,
    ParticipantNotFoundError,
    ParticipantService,
    RecoveryComputationError,
    RecoveryService,
    RestrictionNotFoundError,
    ServiceError,
    UnauthorizedError,
    UserNotFoundError,
    UserService,
    WishlistNotFoundError,
    WishlistService,
)

from .health import health_check

# ---------------------------------------------------------------------------
# Request context
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ServiceRegistry:
    """All application services the router may invoke."""

    users: UserService
    exchanges: ExchangeService
    participants: ParticipantService
    wishlists: WishlistService
    assignments: AssignmentService
    recovery: RecoveryService
    gifts: GiftService
    notifications: NotificationService


@dataclass
class RequestContext:
    method: str
    path: str
    path_params: dict[str, str]
    query_params: dict[str, str]
    body: dict[str, Any] | None
    actor: ActorContext | None = None
    identity: AuthenticatedIdentity | None = None

    @property
    def actor_user_id(self) -> str:
        """Internal actor id — only valid after actor authentication."""
        assert self.actor is not None
        return self.actor.actor_user_id


class _BadRequest(Exception):
    """Malformed request body or missing/invalid parameters."""


# ---------------------------------------------------------------------------
# Response helpers
# ---------------------------------------------------------------------------


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, DomainModel):
        return value.to_dict()
    if is_dataclass(value) and not isinstance(value, type):
        return {k: _jsonable(v) for k, v in asdict(value).items()}
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return str(value)


def _response(
    status: int,
    payload: Any = None,
    *,
    cors_origin: str | None = None,
    extra_headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    headers: dict[str, str] = {}
    if cors_origin is not None:
        headers["Access-Control-Allow-Origin"] = cors_origin
        headers["Vary"] = "Origin"
    if extra_headers:
        headers.update(extra_headers)
    if status == 204:
        return {"statusCode": status, "headers": headers, "body": ""}
    headers["Content-Type"] = "application/json"
    return {
        "statusCode": status,
        "headers": headers,
        "body": json.dumps(_jsonable(payload)),
    }


# ---------------------------------------------------------------------------
# Error mapping — domain exception -> HTTP status + machine code
# ---------------------------------------------------------------------------

_NOT_FOUND_ERRORS = (
    ExchangeNotFoundError,
    ParticipantNotFoundError,
    RestrictionNotFoundError,
    WishlistNotFoundError,
    UserNotFoundError,
    NotFoundError,
)

_BAD_REQUEST_ERRORS = (
    InvalidWishlistError,
    InvalidRestrictionError,
    InvalidOrganizerModeError,
)

_CONFLICT_ERRORS = (
    DuplicateError,
    ConsistencyError,
    VersionConflictError,
)


def _error_code(exc: BaseException) -> str:
    name = type(exc).__name__
    if name.endswith("Error"):
        name = name[: -len("Error")]
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def _status_for(exc: BaseException) -> int:
    """Map an exception to an HTTP status.

    Order matters: authn (401) before authz (403) before resource
    (404) before input (400) before state conflicts (409); anything
    unrecognized — including ``RecoveryComputationError`` and
    unexpected bugs — is a 500 with a generic code.
    """
    if isinstance(exc, AuthenticationError):
        return 401
    if isinstance(exc, UnauthorizedError):
        return 403
    if isinstance(exc, _NOT_FOUND_ERRORS):
        return 404
    if isinstance(exc, _BAD_REQUEST_ERRORS):
        return 400
    if isinstance(exc, _BadRequest):
        return 400
    # ValueError/TypeError are NOT mapped to 400: they may come from
    # model validation of request data (handled by explicit checks in
    # the route handlers -> _BadRequest) OR from internal bugs — an
    # unexpected one must surface as 500, never a misleading 4xx.
    if isinstance(exc, RecoveryComputationError):
        return 500
    if isinstance(exc, ServiceError) or isinstance(exc, _CONFLICT_ERRORS):
        return 409
    return 500


def _error_response(
    exc: BaseException, cors_origin: str | None
) -> dict[str, Any]:
    status = _status_for(exc)
    # 500s never echo internal detail; 4xx get a stable machine code.
    code = _error_code(exc) if status < 500 else "internal_error"
    return _response(status, {"error": code}, cors_origin=cors_origin)


# ---------------------------------------------------------------------------
# Request parsing helpers
# ---------------------------------------------------------------------------


def _parse_body(event: dict[str, Any]) -> dict[str, Any] | None:
    """Parse the JSON body once per request. ``None`` when absent."""
    raw = event.get("body")
    if raw is None:
        return None
    if event.get("isBase64Encoded"):
        try:
            raw = base64.b64decode(raw).decode("utf-8")
        except Exception as exc:
            raise _BadRequest("invalid base64 body") from exc
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, ValueError) as exc:
        raise _BadRequest("malformed JSON body") from exc
    if not isinstance(data, dict):
        raise _BadRequest("request body must be a JSON object")
    return data


def _require(body: dict[str, Any] | None, field: str) -> Any:
    if body is None or field not in body:
        raise _BadRequest(f"missing required field: {field}")
    return body[field]


def _require_str(body: dict[str, Any] | None, field: str) -> str:
    value = _require(body, field)
    if not isinstance(value, str) or not value.strip():
        raise _BadRequest(f"{field} must be a non-empty string")
    return value


def _opt_str(body: dict[str, Any] | None, field: str) -> str | None:
    if body is None or field not in body:
        return None
    value = body[field]
    if not isinstance(value, str) or not value.strip():
        raise _BadRequest(f"{field} must be a non-empty string")
    return value


def _require_number(body: dict[str, Any] | None, field: str) -> float:
    value = _require(body, field)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _BadRequest(f"{field} must be a number")
    if not (value > 0):
        raise _BadRequest(f"{field} must be positive")
    return value


def _opt_number(body: dict[str, Any] | None, field: str) -> float | None:
    if body is None or field not in body:
        return None
    value = body[field]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _BadRequest(f"{field} must be a number")
    if not (value > 0):
        raise _BadRequest(f"{field} must be positive")
    return value


def _require_currency(body: dict[str, Any] | None, field: str) -> str:
    value = _require_str(body, field)
    if len(value) != 3 or not value.isalpha():
        raise _BadRequest(f"{field} must be a 3-letter currency code")
    return value.upper()


def _opt_currency(body: dict[str, Any] | None, field: str) -> str | None:
    value = _opt_str(body, field)
    if value is None:
        return None
    if len(value) != 3 or not value.isalpha():
        raise _BadRequest(f"{field} must be a 3-letter currency code")
    return value.upper()


def _require_list(body: dict[str, Any] | None, field: str) -> list[Any]:
    value = _require(body, field)
    if not isinstance(value, list):
        raise _BadRequest(f"{field} must be a list")
    return value


def _parse_date(value: Any, field: str) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise _BadRequest(f"{field} must be an ISO 8601 date")


def _parse_enum(enum_cls: type[Enum], value: Any, field: str) -> Enum:
    try:
        return enum_cls(value)
    except (ValueError, TypeError) as exc:
        raise _BadRequest(
            f"{field} must be one of "
            f"{[m.value for m in enum_cls]}"
        ) from exc


# ---------------------------------------------------------------------------
# Route table
# ---------------------------------------------------------------------------

# auth modes: "none" (public), "identity" (verified claims, no link
# required — provisioning only), "actor" (full resolution required).

RouteHandler = Callable[[RequestContext, ServiceRegistry], Any]


@dataclass(frozen=True)
class Route:
    method: str
    segments: tuple[str, ...]
    auth: str
    handler: RouteHandler


def _path_segments(path: str) -> tuple[str, ...]:
    return tuple(s for s in path.split("/") if s)


def _segments_match(
    pattern: tuple[str, ...], segments: tuple[str, ...]
) -> dict[str, str] | None:
    """Return path params when ``pattern`` matches ``segments``."""
    if len(pattern) != len(segments):
        return None
    params: dict[str, str] = {}
    for seg_pattern, actual in zip(pattern, segments, strict=True):
        if seg_pattern.startswith("{") and seg_pattern.endswith("}"):
            params[seg_pattern[1:-1]] = unquote(actual)
        elif seg_pattern != actual:
            return None
    return params


def _literal_count(segments: tuple[str, ...]) -> int:
    return sum(
        1 for s in segments if not (s.startswith("{") and s.endswith("}"))
    )


def _match_route(
    method: str, segments: tuple[str, ...], routes: list[Route]
) -> tuple[Route | None, dict[str, str] | None, bool]:
    """Return (route, path_params, path_matched).

    When several patterns match the same path (e.g. a static segment
    vs a ``{param}``), the route with MORE literal segments wins —
    static routes therefore take precedence over parameterized ones.
    """
    best: Route | None = None
    best_params: dict[str, str] | None = None
    best_literals = -1
    path_matched = False
    for route in routes:
        params = _segments_match(route.segments, segments)
        if params is None:
            continue
        path_matched = True
        literals = _literal_count(route.segments)
        if literals > best_literals and route.method == method:
            best, best_params, best_literals = route, params, literals
        elif (
            route.method == method
            and literals == best_literals
            and best is not None
        ):
            # Two equally-specific patterns matching the same path is
            # an ambiguous registry — fail loudly rather than pick
            # silently.
            raise ValueError(
                f"ambiguous routes for {method} {segments}: "
                f"{best.segments} vs {route.segments}"
            )
    return best, best_params, path_matched


# -- route handlers ---------------------------------------------------------


def _r_health(ctx: RequestContext, s: ServiceRegistry) -> Any:
    return health_check()


def _r_provision(ctx: RequestContext, s: ServiceRegistry) -> Any:
    body = ctx.body
    email = _require_str(body, "email")
    if "@" not in email:
        raise _BadRequest("email must be a valid email address")
    display_name = _require_str(body, "display_name")
    actor = s.users.provision(
        ctx.identity, email=email, display_name=display_name
    )
    return s.users.get_profile(actor.actor_user_id)


def _r_get_me(ctx: RequestContext, s: ServiceRegistry) -> Any:
    return s.users.get_profile(ctx.actor_user_id)


def _r_create_exchange(ctx: RequestContext, s: ServiceRegistry) -> Any:
    body = ctx.body
    return _exchange_view(
        s.exchanges.create_exchange(
            organizer_id=ctx.actor_user_id,
            name=_require_str(body, "name"),
            budget_amount=_require_number(body, "budget_amount"),
            currency=_require_currency(body, "currency"),
            exchange_date=_parse_date(
                _require(body, "exchange_date"), "exchange_date"
            ),
            organizer_mode=_parse_enum(
                OrganizerParticipationMode,
                _require(body, "organizer_mode"),
                "organizer_mode",
            ),
        )
    )


def _r_list_exchanges(ctx: RequestContext, s: ServiceRegistry) -> Any:
    return [
        _exchange_view(ex)
        for ex in s.exchanges.list_exchanges_by_organizer(
            ctx.actor_user_id
        )
    ]


def _r_list_joined_exchanges(ctx: RequestContext, s: ServiceRegistry) -> Any:
    return [
        _exchange_view(ex)
        for ex in s.exchanges.list_joined_exchanges(ctx.actor_user_id)
    ]


def _exchange_view(exchange: Any) -> dict[str, Any]:
    """Exchange-facing serialization: product fields only.

    ``organizer_id`` is a stable internal user identifier and ``version``
    and ``roster_version`` are internal concurrency counters — none are
    needed by clients. Internal models, services and repositories keep
    them; only the HTTP representation drops them.
    """
    data = (
        exchange.to_dict()
        if hasattr(exchange, "to_dict")
        else dict(exchange)
    )
    data.pop("organizer_id", None)
    data.pop("version", None)
    data.pop("roster_version", None)
    return data


def _r_get_exchange(ctx: RequestContext, s: ServiceRegistry) -> Any:
    return _exchange_view(
        s.exchanges.get_exchange_for_actor(
            ctx.path_params["exchange_id"], actor_user_id=ctx.actor_user_id
        )
    )


def _r_update_settings(ctx: RequestContext, s: ServiceRegistry) -> Any:
    body = ctx.body
    kwargs: dict[str, Any] = {}
    name = _opt_str(body, "name")
    if name is not None:
        kwargs["name"] = name
    budget = _opt_number(body, "budget_amount")
    if budget is not None:
        kwargs["budget_amount"] = budget
    currency = _opt_currency(body, "currency")
    if currency is not None:
        kwargs["currency"] = currency
    if body is not None and "exchange_date" in body:
        kwargs["exchange_date"] = _parse_date(
            body["exchange_date"], "exchange_date"
        )
    return _exchange_view(
        s.exchanges.update_settings(
            ctx.path_params["exchange_id"],
            actor_user_id=ctx.actor_user_id,
            **kwargs,
        )
    )


def _r_transition(ctx: RequestContext, s: ServiceRegistry) -> Any:
    target = _parse_enum(
        ExchangeStatus, _require(ctx.body, "target"), "target"
    )
    return _exchange_view(
        s.exchanges.transition_status(
            ctx.path_params["exchange_id"],
            actor_user_id=ctx.actor_user_id,
            target=target,
        )
    )


def _r_draw(ctx: RequestContext, s: ServiceRegistry) -> Any:
    # NOTE: no seed is accepted from the request — service contract.
    return _exchange_view(
        s.assignments.run_initial_draw(
            ctx.path_params["exchange_id"], actor_user_id=ctx.actor_user_id
        )
    )


def _r_redraw(ctx: RequestContext, s: ServiceRegistry) -> Any:
    # NOTE: no seed is accepted from the request — service contract.
    return _exchange_view(
        s.assignments.run_redraw(
            ctx.path_params["exchange_id"], actor_user_id=ctx.actor_user_id
        )
    )


def _participant_view(
    participant: Any, *, display_name: str | None = None
) -> dict[str, Any]:
    """Participant-facing serialization: exchange-scoped fields only.

    ``user_id`` is a stable internal identifier — it is stripped here so
    roster responses cannot be used to correlate participants across
    exchanges or with other APIs. ``display_name`` is included only
    when the caller resolved it (the roster endpoint); it is a
    recognition label, never an identifier."""
    data = (
        participant.to_dict()
        if hasattr(participant, "to_dict")
        else dict(participant)
    )
    data.pop("user_id", None)
    if display_name is not None:
        data["display_name"] = display_name
    return data


def _r_join(ctx: RequestContext, s: ServiceRegistry) -> Any:
    return _participant_view(
        s.participants.join_exchange(
            ctx.path_params["exchange_id"], user_id=ctx.actor_user_id
        )
    )


def _r_list_participants(ctx: RequestContext, s: ServiceRegistry) -> Any:
    exchange_id = ctx.path_params["exchange_id"]
    participants = s.participants.list_participants(
        exchange_id, actor_user_id=ctx.actor_user_id
    )
    names = s.participants.participant_display_names(
        exchange_id, actor_user_id=ctx.actor_user_id
    )
    return [
        _participant_view(p, display_name=names.get(p.participant_id))
        for p in participants
    ]


def _r_get_participant(ctx: RequestContext, s: ServiceRegistry) -> Any:
    return _participant_view(
        s.participants.get_participant(
            ctx.path_params["exchange_id"],
            ctx.path_params["participant_id"],
            actor_user_id=ctx.actor_user_id,
        )
    )


def _r_leave(ctx: RequestContext, s: ServiceRegistry) -> Any:
    return _participant_view(
        s.participants.leave_exchange(
            ctx.path_params["exchange_id"],
            ctx.path_params["participant_id"],
            actor_user_id=ctx.actor_user_id,
        )
    )


def _r_update_participant_status(
    ctx: RequestContext, s: ServiceRegistry
) -> Any:
    status = _parse_enum(
        ParticipantStatus, _require(ctx.body, "status"), "status"
    )
    return _participant_view(
        s.participants.update_status(
            ctx.path_params["exchange_id"],
            ctx.path_params["participant_id"],
            status,
            actor_user_id=ctx.actor_user_id,
        )
    )


def _r_get_my_participant(ctx: RequestContext, s: ServiceRegistry) -> Any:
    return _participant_view(
        s.participants.get_my_participant(
            ctx.path_params["exchange_id"], actor_user_id=ctx.actor_user_id
        )
    )


def _r_add_restriction(ctx: RequestContext, s: ServiceRegistry) -> Any:
    return s.participants.add_restriction(
        ctx.path_params["exchange_id"],
        actor_user_id=ctx.actor_user_id,
        giver_participant_id=_require_str(ctx.body, "giver_participant_id"),
        recipient_participant_id=_require_str(
            ctx.body, "recipient_participant_id"
        ),
    )


def _r_delete_restriction(ctx: RequestContext, s: ServiceRegistry) -> Any:
    s.participants.remove_restriction(
        ctx.path_params["exchange_id"],
        actor_user_id=ctx.actor_user_id,
        recipient_participant_id=ctx.path_params["recipient_participant_id"],
    )
    return _NO_CONTENT


def _r_list_restrictions(ctx: RequestContext, s: ServiceRegistry) -> Any:
    return s.participants.list_restrictions(
        ctx.path_params["exchange_id"], actor_user_id=ctx.actor_user_id
    )


def _r_restrictions_summary(ctx: RequestContext, s: ServiceRegistry) -> Any:
    return {
        "has_restrictions": s.participants.has_restrictions(
            ctx.path_params["exchange_id"], actor_user_id=ctx.actor_user_id
        )
    }


def _r_put_wishlist(ctx: RequestContext, s: ServiceRegistry) -> Any:
    return s.wishlists.create_or_update_wishlist(
        ctx.path_params["exchange_id"],
        actor_user_id=ctx.actor_user_id,
        items=_require_list(ctx.body, "items"),
    )


def _r_get_wishlist(ctx: RequestContext, s: ServiceRegistry) -> Any:
    return s.wishlists.get_my_wishlist(
        ctx.path_params["exchange_id"], actor_user_id=ctx.actor_user_id
    )


def _r_delete_wishlist(ctx: RequestContext, s: ServiceRegistry) -> Any:
    s.wishlists.delete_my_wishlist(
        ctx.path_params["exchange_id"], actor_user_id=ctx.actor_user_id
    )
    return _NO_CONTENT


def _r_assigned_wishlist(ctx: RequestContext, s: ServiceRegistry) -> Any:
    return s.assignments.get_assigned_recipient_wishlist(
        ctx.path_params["exchange_id"], actor_user_id=ctx.actor_user_id
    )


def _r_my_assignment(ctx: RequestContext, s: ServiceRegistry) -> Any:
    return s.assignments.get_my_assignment(
        ctx.path_params["exchange_id"], actor_user_id=ctx.actor_user_id
    )


def _r_dropout(ctx: RequestContext, s: ServiceRegistry) -> Any:
    # No seed is accepted from the request — service contract.
    return s.recovery.request_dropout(
        ctx.path_params["exchange_id"], actor_user_id=ctx.actor_user_id
    )


def _r_approve(ctx: RequestContext, s: ServiceRegistry) -> Any:
    return s.recovery.approve_recovery(
        ctx.path_params["exchange_id"], actor_user_id=ctx.actor_user_id
    )


def _r_reject(ctx: RequestContext, s: ServiceRegistry) -> Any:
    s.recovery.reject_recovery(
        ctx.path_params["exchange_id"], actor_user_id=ctx.actor_user_id
    )
    return _NO_CONTENT


def _r_retry(ctx: RequestContext, s: ServiceRegistry) -> Any:
    return s.recovery.retry_recovery(
        ctx.path_params["exchange_id"],
        actor_user_id=ctx.actor_user_id,
        participant_id=_require_str(ctx.body, "participant_id"),
    )


def _r_recovery_proposal(ctx: RequestContext, s: ServiceRegistry) -> Any:
    return s.recovery.get_proposal_status(
        ctx.path_params["exchange_id"], actor_user_id=ctx.actor_user_id
    )


# -- notifications ---------------------------------------------------------------


def _r_list_notifications(ctx: RequestContext, s: ServiceRegistry) -> Any:
    return s.notifications.list_mine(actor_user_id=ctx.actor_user_id)


def _r_mark_notification_read(
    ctx: RequestContext, s: ServiceRegistry
) -> Any:
    s.notifications.mark_read(
        ctx.path_params["notification_id"],
        actor_user_id=ctx.actor_user_id,
    )
    return _NO_CONTENT


# -- gift progress -------------------------------------------------------------


def _opt_bool(body: dict[str, Any] | None, field: str) -> bool | None:
    if body is None or field not in body:
        return None
    value = body[field]
    if not isinstance(value, bool):
        raise _BadRequest(f"{field} must be a boolean")
    return value


def _opt_str_list(body: dict[str, Any] | None, field: str) -> list[str] | None:
    if body is None or field not in body:
        return None
    value = body[field]
    if not isinstance(value, list) or not all(
        isinstance(v, str) and v.strip() for v in value
    ):
        raise _BadRequest(f"{field} must be a list of non-empty strings")
    return value


def _r_get_gift_progress(ctx: RequestContext, s: ServiceRegistry) -> Any:
    return s.gifts.get_my_gift_progress(
        ctx.path_params["exchange_id"], actor_user_id=ctx.actor_user_id
    )


def _r_put_gift_progress(ctx: RequestContext, s: ServiceRegistry) -> Any:
    body = ctx.body
    status = _parse_enum(GiftStatus, _require(body, "status"), "status")
    transferability = None
    if body is not None and "transferability" in body:
        transferability = _parse_enum(
            GiftTransferability,
            body["transferability"],
            "transferability",
        )
    return s.gifts.update_my_gift_progress(
        ctx.path_params["exchange_id"],
        actor_user_id=ctx.actor_user_id,
        status=status,
        transferability=transferability,
        category=_opt_str(body, "category"),
        compatible_categories=_opt_str_list(body, "compatible_categories"),
        personalized=_opt_bool(body, "personalized"),
    )


def _r_gift_progress_summary(ctx: RequestContext, s: ServiceRegistry) -> Any:
    return s.gifts.gift_progress_summary(
        ctx.path_params["exchange_id"], actor_user_id=ctx.actor_user_id
    )


_NO_CONTENT = object()


def _routes() -> list[Route]:
    ex = ("exchanges", "{exchange_id}")
    return [
        Route("GET", ("health",), "none", _r_health),
        Route("POST", ("users", "provision"), "identity", _r_provision),
        Route("GET", ("users", "me"), "actor", _r_get_me),
        # exchanges
        Route("POST", ("exchanges",), "actor", _r_create_exchange),
        Route("GET", ("exchanges",), "actor", _r_list_exchanges),
        Route("GET", ("exchanges", "joined"), "actor", _r_list_joined_exchanges),
        Route("GET", ex, "actor", _r_get_exchange),
        Route("PATCH", ex + ("settings",), "actor", _r_update_settings),
        Route("POST", ex + ("transition",), "actor", _r_transition),
        Route("POST", ex + ("draw",), "actor", _r_draw),
        Route("POST", ex + ("redraw",), "actor", _r_redraw),
        # participants
        Route("POST", ex + ("join",), "actor", _r_join),
        Route("GET", ex + ("participants",), "actor", _r_list_participants),
        Route(
            "GET",
            ex + ("participants", "me"),
            "actor",
            _r_get_my_participant,
        ),
        Route(
            "GET",
            ex + ("participants", "{participant_id}"),
            "actor",
            _r_get_participant,
        ),
        Route(
            "POST",
            ex + ("participants", "{participant_id}", "leave"),
            "actor",
            _r_leave,
        ),
        Route(
            "POST",
            ex + ("participants", "{participant_id}", "status"),
            "actor",
            _r_update_participant_status,
        ),
        Route(
            "POST", ex + ("restrictions",), "actor", _r_add_restriction
        ),
        Route(
            "DELETE",
            ex + ("restrictions", "{recipient_participant_id}"),
            "actor",
            _r_delete_restriction,
        ),
        Route("GET", ex + ("restrictions",), "actor", _r_list_restrictions),
        Route(
            "GET",
            ex + ("restrictions", "summary"),
            "actor",
            _r_restrictions_summary,
        ),
        # wishlists
        Route("PUT", ex + ("wishlist",), "actor", _r_put_wishlist),
        Route("GET", ex + ("wishlist",), "actor", _r_get_wishlist),
        Route("DELETE", ex + ("wishlist",), "actor", _r_delete_wishlist),
        Route(
            "GET",
            ex + ("wishlist", "assigned"),
            "actor",
            _r_assigned_wishlist,
        ),
        # assignments — actor-scoped reads only
        Route(
            "GET", ex + ("my-assignment",), "actor", _r_my_assignment
        ),
        # gift progress — participant self-service + organizer aggregate
        Route(
            "GET", ex + ("gift-progress",), "actor", _r_get_gift_progress
        ),
        Route(
            "PUT", ex + ("gift-progress",), "actor", _r_put_gift_progress
        ),
        Route(
            "GET",
            ex + ("gift-progress", "summary"),
            "actor",
            _r_gift_progress_summary,
        ),
        # recovery
        Route(
            "POST", ex + ("recovery", "dropout"), "actor", _r_dropout
        ),
        Route(
            "GET", ex + ("recovery", "proposal"), "actor", _r_recovery_proposal
        ),
        Route(
            "POST", ex + ("recovery", "approve"), "actor", _r_approve
        ),
        Route(
            "POST", ex + ("recovery", "reject"), "actor", _r_reject
        ),
        Route("POST", ex + ("recovery", "retry"), "actor", _r_retry),
        # notifications — actor-scoped only; no organizer read path
        Route("GET", ("notifications",), "actor", _r_list_notifications),
        Route(
            "POST",
            ("notifications", "{notification_id}", "read"),
            "actor",
            _r_mark_notification_read,
        ),
    ]


# ---------------------------------------------------------------------------
# CORS
# ---------------------------------------------------------------------------


def _cors_origin(
    event: dict[str, Any], allowed: frozenset[str]
) -> str | None:
    """Return the ACAO value for this request, or None.

    Exact-match origins are echoed; ``"*"`` in the configured set
    reflects any origin (no credentials are ever sent). API Gateway
    HTTP API v2 delivers header names in lowercase."""
    headers = event.get("headers")
    if not isinstance(headers, dict):
        return None
    origin = headers.get("origin") or headers.get("Origin")
    if not origin:
        return None
    if "*" in allowed:
        return "*"
    return origin if origin in allowed else None


# ---------------------------------------------------------------------------
# Handler factory
# ---------------------------------------------------------------------------


def create_handler(
    services: ServiceRegistry,
    authenticator: LambdaRequestAuthenticator,
    *,
    cors_origins: tuple[str, ...] | list[str] = (),
) -> Callable[[dict[str, Any], Any], dict[str, Any]]:
    """Build the Lambda entrypoint.

    ``services`` and ``authenticator`` are injected — tests wire
    in-memory repositories; ``bootstrap.build_handler`` wires the
    DynamoDB/KMS production stack.
    """
    routes = _routes()
    _validate_routes(routes)
    allowed_origins = frozenset(cors_origins)

    def handler(event: dict[str, Any], context: Any = None) -> dict[str, Any]:
        origin = _cors_origin(event, allowed_origins)
        try:
            return _dispatch(event, services, authenticator, routes, origin)
        except Exception as exc:  # last-resort guard — never leak internals
            return _error_response(exc, origin)

    return handler


def _dispatch(
    event: dict[str, Any],
    services: ServiceRegistry,
    authenticator: LambdaRequestAuthenticator,
    routes: list[Route],
    origin: str | None,
) -> dict[str, Any]:
    request_context = event.get("requestContext")
    if not isinstance(request_context, dict):
        request_context = {}
    http = request_context.get("http")
    if not isinstance(http, dict):
        http = {}
    method = http.get("method") or event.get("httpMethod") or ""
    method = str(method).upper()
    path = event.get("rawPath") or http.get("path") or "/"
    segments = _path_segments(str(path))

    # CORS preflight is handled before routing/auth — it is not a
    # business operation.
    if method == "OPTIONS":
        headers = {
            "Access-Control-Allow-Methods": (
                "GET,POST,PUT,PATCH,DELETE,OPTIONS"
            ),
            "Access-Control-Allow-Headers": "content-type,authorization",
            "Access-Control-Max-Age": "600",
        }
        if origin is not None:
            headers["Access-Control-Allow-Origin"] = origin
            headers["Vary"] = "Origin"
        return {"statusCode": 204, "headers": headers, "body": ""}

    route, path_params, path_matched = _match_route(method, segments, routes)
    if route is None:
        if path_matched:
            allow = sorted(
                {r.method for r in routes if _segments_equal(r.segments, segments)}
            )
            return _response(
                405,
                {"error": "method_not_allowed"},
                cors_origin=origin,
                extra_headers={"Allow": ",".join(allow)},
            )
        return _response(404, {"error": "not_found"}, cors_origin=origin)

    # Parse the body once — malformed JSON fails before auth? No:
    # authenticate FIRST so unauthenticated callers learn nothing
    # about body validity. Body parsing happens after auth.
    query = event.get("queryStringParameters")
    ctx = RequestContext(
        method=method,
        path=path,
        path_params=path_params or {},
        query_params=query if isinstance(query, dict) else {},
        body=None,
    )

    if route.auth == "actor":
        ctx.actor = authenticator.authenticate(event)
    elif route.auth == "identity":
        ctx.identity = authenticator.authenticate_identity(event)
    # "none" routes (health) skip authentication entirely.

    ctx.body = _parse_body(event)

    result = route.handler(ctx, services)
    if result is _NO_CONTENT:
        return _response(204, cors_origin=origin)
    status = 200
    if route.method == "POST" and _is_create(result, route):
        status = 201
    return _response(status, result, cors_origin=origin)


def _validate_routes(routes: list[Route]) -> None:
    """Reject duplicate (method, segments) registrations at startup."""
    seen: set[tuple[str, tuple[str, ...]]] = set()
    for route in routes:
        key = (route.method, route.segments)
        if key in seen:
            raise ValueError(f"duplicate route registered: {key}")
        seen.add(key)


def _segments_equal(a: tuple[str, ...], b: tuple[str, ...]) -> bool:
    if len(a) != len(b):
        return False
    return all(
        (x.startswith("{") and x.endswith("}")) or x == y
        for x, y in zip(a, b, strict=True)
    )


def _is_create(result: Any, route: Route) -> bool:
    """201 for resource-creating POSTs (exchanges, participants join,
    restrictions); 200 for action POSTs."""
    return route.segments in {
        ("exchanges",),
        ("exchanges", "{exchange_id}", "join"),
        ("exchanges", "{exchange_id}", "restrictions"),
        ("users", "provision"),
    }
