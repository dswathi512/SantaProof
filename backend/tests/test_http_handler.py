"""Phase 6D.4 — API Gateway v2 Lambda handler tests.

Exercises the real ``create_handler`` composition with in-memory
repositories and the real auth stack. Events mimic the exact
structures API Gateway HTTP API v2 emits.
"""

from __future__ import annotations

import dataclasses
import json
from datetime import date
from types import SimpleNamespace

import pytest

from auth import (
    AuthenticatedIdentity,
    IdentityResolver,
    LambdaRequestAuthenticator,
    TokenUse,
)
from handlers.api import ServiceRegistry, create_handler
from models import ParticipantStatus
from repositories import (
    InMemoryAssignmentRepository,
    InMemoryExchangeRepository,
    InMemoryGiftProgressRepository,
    InMemoryIdentityLinkRepository,
    InMemoryParticipantRepository,
    InMemoryPendingRecoveryRepository,
    InMemoryRestrictionRepository,
    InMemoryUserRepository,
    InMemoryWishlistRepository,
)
from repositories.errors import NotFoundError
from services import (
    AssignmentService,
    ExchangeService,
    ParticipantService,
    RecoveryService,
    UserService,
    WishlistService,
)

NOW = date(2027, 1, 1)
ISSUER = "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_test"
CLIENT_ID = "santaproof-web-client"
ALLOWED_ORIGIN = "https://app.example.com"

ORG_SUB = "sub-org-0001"
ALICE_SUB = "sub-alice-0002"
BOB_SUB = "sub-bob-0003"


class _Spy:
    """Wraps a service; records every call — proves auth failures
    result in ZERO service invocations."""

    def __init__(self, service):
        self._service = service
        self.calls: list[str] = []

    def __getattr__(self, name):
        attr = getattr(self._service, name)
        if not callable(attr):
            return attr

        def wrapper(*args, **kwargs):
            self.calls.append(name)
            return attr(*args, **kwargs)

        return wrapper


@pytest.fixture
def stack():
    participants = InMemoryParticipantRepository()
    users = InMemoryUserRepository()
    links = InMemoryIdentityLinkRepository(users)
    repos = {
        "users": users,
        "exchanges": InMemoryExchangeRepository(),
        "participants": participants,
        "restrictions": InMemoryRestrictionRepository(),
        "wishlists": InMemoryWishlistRepository(participants),
        "assignments": InMemoryAssignmentRepository(),
        "gifts": InMemoryGiftProgressRepository(),
    }
    services = ServiceRegistry(
        users=UserService(users=users, identity_links=links),
        exchanges=ExchangeService(
            users=users,
            exchanges=repos["exchanges"],
            participants=participants,
        ),
        participants=ParticipantService(
            users=users,
            exchanges=repos["exchanges"],
            participants=participants,
            restrictions=repos["restrictions"],
        ),
        wishlists=WishlistService(
            exchanges=repos["exchanges"],
            participants=participants,
            wishlists=repos["wishlists"],
        ),
        assignments=AssignmentService(
            exchanges=repos["exchanges"],
            participants=participants,
            restrictions=repos["restrictions"],
            assignments=repos["assignments"],
            wishlists=repos["wishlists"],
        ),
        recovery=RecoveryService(
            exchanges=repos["exchanges"],
            participants=participants,
            restrictions=repos["restrictions"],
            assignments=repos["assignments"],
            wishlists=repos["wishlists"],
            gifts=repos["gifts"],
            proposals=InMemoryPendingRecoveryRepository(),
        ),
    )
    resolver = IdentityResolver(users=users, identity_links=links)
    authenticator = LambdaRequestAuthenticator(
        resolver, expected_issuer=ISSUER, expected_client_id=CLIENT_ID
    )
    handler = create_handler(
        services, authenticator, cors_origins=(ALLOWED_ORIGIN,)
    )
    return SimpleNamespace(
        handler=handler,
        services=services,
        repos=repos,
        users=users,
        links=links,
        resolver=resolver,
    )


def _claims(sub: str, **overrides):
    claims = {
        "sub": sub,
        "iss": ISSUER,
        "token_use": "access",
        "client_id": CLIENT_ID,
        "exp": "1893456000",
    }
    claims.update(overrides)
    return claims


def _event(
    method: str,
    path: str,
    *,
    sub: str | None = ORG_SUB,
    claims: dict | None = None,
    omit_authorizer: bool = False,
    body: dict | str | None = None,
    headers: dict | None = None,
    query: dict | None = None,
) -> dict:
    event = {
        "version": "2.0",
        "routeKey": f"{method} {path}",
        "rawPath": path,
        "headers": headers or {},
        "queryStringParameters": query,
        "requestContext": {"http": {"method": method, "path": path}},
    }
    if not omit_authorizer:
        event["requestContext"]["authorizer"] = {
            "jwt": {"claims": claims if claims is not None else _claims(sub)}
        }
    if body is not None:
        event["body"] = body if isinstance(body, str) else json.dumps(body)
    return event


def _call(stack, method, path, **kwargs):
    return stack.handler(_event(method, path, **kwargs))


def _body(resp) -> dict:
    return json.loads(resp["body"]) if resp["body"] else {}


def _identity(sub: str) -> AuthenticatedIdentity:
    return AuthenticatedIdentity(
        subject=sub, issuer=ISSUER, token_use=TokenUse.ACCESS
    )


def _provision(stack, sub: str, email: str | None = None):
    return stack.services.users.provision(
        _identity(sub),
        email=email or f"{sub}@example.com",
        display_name=sub,
    )


def _exchange_body(**overrides):
    body = {
        "name": "Xmas",
        "budget_amount": 50.0,
        "currency": "USD",
        "exchange_date": "2027-01-01",
        "organizer_mode": "organizer_only",
    }
    body.update(overrides)
    return body


def _setup_drawn_exchange(stack):
    """Provision org+alice+bob, create+open exchange, join two
    participants, run the draw. Returns (exchange_id, actor_ids)."""
    org = _provision(stack, ORG_SUB)
    alice = _provision(stack, ALICE_SUB)
    bob = _provision(stack, BOB_SUB)
    ex = _body(
        _call(stack, "POST", "/exchanges", body=_exchange_body())
    )
    eid = ex["exchange_id"]
    _call(stack, "POST", f"/exchanges/{eid}/transition",
          body={"target": "open"})
    _call(stack, "POST", f"/exchanges/{eid}/join", sub=ALICE_SUB)
    _call(stack, "POST", f"/exchanges/{eid}/join", sub=BOB_SUB)
    draw = _call(stack, "POST", f"/exchanges/{eid}/draw")
    assert draw["statusCode"] == 200
    return eid, {"org": org.actor_user_id, "alice": alice.actor_user_id,
                 "bob": bob.actor_user_id}


# === Happy path ==========================================================


def test_health_is_public(stack):
    resp = _call(stack, "GET", "/health", omit_authorizer=True)
    assert resp["statusCode"] == 200
    assert _body(resp)["status"] == "ok"


def test_provision_then_create_exchange_full_path(stack):
    # First-time provisioning through the identity route.
    resp = _call(
        stack, "POST", "/users/provision",
        body={"email": "org@example.com", "display_name": "Org"},
    )
    assert resp["statusCode"] == 201
    user = _body(resp)
    assert user["user_id"].startswith("usr-")
    assert user["email_verified"] is False

    # Now the actor can create an exchange. organizer_id/version are
    # internal fields and are NOT serialized; authorization still binds
    # the resolved internal id internally (never the sub).
    resp = _call(stack, "POST", "/exchanges", body=_exchange_body())
    assert resp["statusCode"] == 201
    ex = _body(resp)
    assert "organizer_id" not in ex and "version" not in ex
    internal = stack.repos["exchanges"].get(ex["exchange_id"])
    assert internal.organizer_id == user["user_id"] != ORG_SUB

    # And read it back.
    resp = _call(stack, "GET", f"/exchanges/{ex['exchange_id']}")
    assert resp["statusCode"] == 200
    assert _body(resp)["exchange_id"] == ex["exchange_id"]


def test_get_me_returns_actor_profile(stack):
    _provision(stack, ORG_SUB)
    resp = _call(stack, "GET", "/users/me")
    assert resp["statusCode"] == 200
    assert _body(resp)["user_id"].startswith("usr-")


# === Authentication failures ==============================================


def test_missing_authorizer_context_is_401(stack):
    spy = _Spy(stack.services.exchanges)
    services = dataclasses.replace(stack.services, exchanges=spy)
    handler = create_handler(
        services,
        LambdaRequestAuthenticator(
            stack.resolver,
            expected_issuer=ISSUER,
            expected_client_id=CLIENT_ID,
        ),
    )
    resp = handler(_event("GET", "/exchanges", omit_authorizer=True))
    assert resp["statusCode"] == 401
    assert spy.calls == []


@pytest.mark.parametrize(
    "claims",
    [
        _claims(ORG_SUB, token_use="id"),
        _claims(ORG_SUB, iss="https://evil.example.com"),
        _claims(ORG_SUB, client_id="other-client"),
        _claims("", ),
    ],
)
def test_invalid_claims_are_401(stack, claims):
    resp = _call(stack, "GET", "/exchanges", claims=claims)
    assert resp["statusCode"] == 401
    assert _body(resp) == {"error": "unauthenticated"}


def test_unknown_subject_is_401(stack):
    resp = _call(stack, "GET", "/exchanges", sub="unlinked-sub")
    assert resp["statusCode"] == 401
    assert _body(resp) == {"error": "unknown_identity"}


def test_provisioning_route_accepts_unlinked_subject(stack):
    """POST /users/provision is the ONE route that works without a
    prior link — it creates it from verified claims only."""
    resp = _call(
        stack, "POST", "/users/provision",
        body={"email": "new@example.com", "display_name": "New"},
    )
    assert resp["statusCode"] == 201


# === Spoofing =============================================================


def test_request_supplied_actor_ids_are_ignored(stack):
    org = _provision(stack, ORG_SUB)
    _provision(stack, ALICE_SUB)
    ex = _body(
        _call(stack, "POST", "/exchanges", body=_exchange_body())
    )

    # Alice's verified claims + every spoof vector claiming to be org.
    event = _event(
        "PATCH",
        f"/exchanges/{ex['exchange_id']}/settings",
        sub=ALICE_SUB,
        body={"name": "hacked"},
        headers={"x-user-id": org.actor_user_id},
        query={"actor_user_id": org.actor_user_id},
    )
    # Path param can't carry identity either — it's the exchange id.
    resp = stack.handler(event)
    # Alice is authenticated but not the organizer -> 403, not success.
    assert resp["statusCode"] == 403
    unchanged = _body(
        _call(stack, "GET", f"/exchanges/{ex['exchange_id']}")
    )
    assert unchanged["name"] == "Xmas"


# === Request validation ====================================================


def test_malformed_json_is_400(stack):
    _provision(stack, ORG_SUB)
    resp = _call(stack, "POST", "/exchanges", body="{not json")
    assert resp["statusCode"] == 400


def test_non_object_body_is_400(stack):
    _provision(stack, ORG_SUB)
    resp = _call(stack, "POST", "/exchanges", body="[1,2,3]")
    assert resp["statusCode"] == 400


def test_missing_required_fields_is_400(stack):
    _provision(stack, ORG_SUB)
    resp = _call(
        stack, "POST", "/exchanges",
        body={"name": "X"},  # missing budget/currency/date/mode
    )
    assert resp["statusCode"] == 400


def test_invalid_enum_and_date_are_400(stack):
    _provision(stack, ORG_SUB)
    resp = _call(
        stack, "POST", "/exchanges",
        body=_exchange_body(organizer_mode="bogus", exchange_date="not-a-date"),
    )
    assert resp["statusCode"] == 400


# === Routing ================================================================


def test_unknown_route_is_404(stack):
    resp = _call(stack, "GET", "/nope")
    assert resp["statusCode"] == 404
    assert _body(resp) == {"error": "not_found"}


def test_wrong_method_is_405(stack):
    resp = _call(stack, "DELETE", "/exchanges")
    assert resp["statusCode"] == 405
    assert "GET" in resp["headers"].get("Allow", "")
    assert "POST" in resp["headers"].get("Allow", "")


def test_options_preflight(stack):
    resp = _call(
        stack, "OPTIONS", "/exchanges",
        headers={"origin": ALLOWED_ORIGIN},
        omit_authorizer=True,
    )
    assert resp["statusCode"] == 204
    assert resp["headers"]["Access-Control-Allow-Origin"] == ALLOWED_ORIGIN
    assert "GET" in resp["headers"]["Access-Control-Allow-Methods"]


def test_cors_rejects_unlisted_origin(stack):
    resp = _call(
        stack, "GET", "/health",
        headers={"origin": "https://evil.example.com"},
        omit_authorizer=True,
    )
    assert resp["statusCode"] == 200
    assert "Access-Control-Allow-Origin" not in resp["headers"]


# === Status mappings =========================================================


def test_authorized_but_forbidden_is_403(stack):
    _provision(stack, ORG_SUB)
    _provision(stack, ALICE_SUB)
    ex = _body(
        _call(stack, "POST", "/exchanges", body=_exchange_body())
    )
    # Alice (not organizer) tries organizer-only transition.
    resp = _call(
        stack, "POST",
        f"/exchanges/{ex['exchange_id']}/transition",
        sub=ALICE_SUB,
        body={"target": "open"},
    )
    assert resp["statusCode"] == 403
    assert _body(resp) == {"error": "unauthorized"}


def test_missing_resource_is_404(stack):
    _provision(stack, ORG_SUB)
    resp = _call(stack, "GET", "/exchanges/ex-does-not-exist")
    assert resp["statusCode"] == 404


def test_duplicate_join_is_409(stack):
    """Joining twice while OPEN is a duplicate-participation conflict."""
    _provision(stack, ORG_SUB)
    _provision(stack, ALICE_SUB)
    ex = _body(
        _call(stack, "POST", "/exchanges", body=_exchange_body())
    )
    eid = ex["exchange_id"]
    _call(stack, "POST", f"/exchanges/{eid}/transition",
          body={"target": "open"})
    assert _call(stack, "POST", f"/exchanges/{eid}/join",
                 sub=ALICE_SUB)["statusCode"] == 201
    resp = _call(stack, "POST", f"/exchanges/{eid}/join", sub=ALICE_SUB)
    assert resp["statusCode"] == 409


def test_unexpected_error_is_500_without_leak(stack, monkeypatch):
    _provision(stack, ORG_SUB)

    def boom(*a, **k):
        raise RuntimeError("secret internal detail: db password hunter2")

    monkeypatch.setattr(
        stack.services.exchanges, "list_exchanges_by_organizer", boom
    )
    resp = _call(stack, "GET", "/exchanges")
    assert resp["statusCode"] == 500
    body = _body(resp)
    assert body == {"error": "internal_error"}
    assert "hunter2" not in resp["body"]
    assert "RuntimeError" not in resp["body"]


# === Assignment privacy ======================================================


def test_no_arbitrary_assignment_lookup_route(stack):
    """There is NO route for giver/recipient/generation assignment
    lookup — only the actor's own assignment."""
    eid, ids = _setup_drawn_exchange(stack)
    for path in (
        f"/exchanges/{eid}/assignments",
        f"/exchanges/{eid}/generations/1/assignments",
        f"/exchanges/{eid}/assignments/{ids['alice']}",
        f"/exchanges/{eid}/draw/results",
    ):
        resp = _call(stack, "GET", path, sub=ORG_SUB)
        assert resp["statusCode"] == 404, path


def test_my_assignment_exposes_only_own_pair(stack):
    eid, ids = _setup_drawn_exchange(stack)
    resp = _call(stack, "GET", f"/exchanges/{eid}/my-assignment",
                 sub=ALICE_SUB)
    assert resp["statusCode"] == 200
    assignment = _body(resp)
    # Participant-safe shape only — no giver id, no full mapping.
    assert set(assignment) == {
        "exchange_id", "generation",
        "recipient_participant_id",
    }
    assert ids["alice"] not in json.dumps(assignment)


def test_organizer_cannot_obtain_full_mapping(stack):
    """Even the organizer has no route returning the generation
    mapping — draw response is the exchange, reads are actor-scoped."""
    eid, ids = _setup_drawn_exchange(stack)
    # Organizer is ORGANIZER_ONLY — not a participant — so even
    # my-assignment is denied.
    resp = _call(stack, "GET", f"/exchanges/{eid}/my-assignment",
                 sub=ORG_SUB)
    assert resp["statusCode"] in (403, 404)


# === Recovery privacy =========================================================


def test_recovery_routes_require_auth_and_return_safe_result(stack):
    """Dropout/retry responses are RecoveryResult only — the private
    plan (mapping, assessments) is never serialized."""
    eid, ids = _setup_drawn_exchange(stack)
    resp = _call(stack, "POST", f"/exchanges/{eid}/recovery/dropout",
                 sub=ALICE_SUB)
    assert resp["statusCode"] == 200
    result = _body(resp)
    # Organizer-safe fields only.
    assert set(result) == {
        "status", "generation", "privacy_risk", "purchase_disruption",
        "changed_count", "gift_issues", "privacy_exceptions",
        "requires_organizer_approval",
    }
    assert "assignments" not in result
    assert "mapping" not in result


def test_recovery_unauthenticated_is_401(stack):
    eid, _ = _setup_drawn_exchange(stack)
    resp = _call(stack, "POST", f"/exchanges/{eid}/recovery/approve",
                 omit_authorizer=True)
    assert resp["statusCode"] == 401


# === Security-review regressions (6D.4 audit) =============================


def test_service_valueerror_is_500_not_400(stack, monkeypatch):
    """An unexpected ValueError inside a service is an internal
    failure — it must NOT be misreported as a client error."""
    _provision(stack, ORG_SUB)

    def boom(*a, **k):
        raise ValueError("internal invariant violated")

    monkeypatch.setattr(
        stack.services.exchanges, "list_exchanges_by_organizer", boom
    )
    resp = _call(stack, "GET", "/exchanges")
    assert resp["statusCode"] == 500
    assert _body(resp) == {"error": "internal_error"}
    assert "invariant" not in resp["body"]


def test_service_typeerror_is_500_not_400(stack, monkeypatch):
    _provision(stack, ORG_SUB)

    def boom(*a, **k):
        raise TypeError("unexpected arg type internally")

    monkeypatch.setattr(
        stack.services.exchanges, "list_exchanges_by_organizer", boom
    )
    resp = _call(stack, "GET", "/exchanges")
    assert resp["statusCode"] == 500
    assert _body(resp) == {"error": "internal_error"}


@pytest.mark.parametrize(
    "overrides",
    [
        {"budget_amount": "fifty"},
        {"budget_amount": -10},
        {"budget_amount": True},
        {"currency": "US"},
        {"currency": "US1"},
        {"name": 123},
        {"name": ""},
    ],
)
def test_invalid_exchange_fields_are_400(stack, overrides):
    _provision(stack, ORG_SUB)
    resp = _call(
        stack, "POST", "/exchanges",
        body=_exchange_body(**overrides),
    )
    assert resp["statusCode"] == 400, overrides


def test_invalid_provision_email_is_400(stack):
    resp = _call(
        stack, "POST", "/users/provision",
        body={"email": "not-an-email", "display_name": "X"},
    )
    assert resp["statusCode"] == 400


def test_wishlist_items_must_be_list(stack):
    eid, _ = _setup_drawn_exchange(stack)
    # CLOSED exchange would 403 anyway — use DRAFT/OPEN exchange.
    _provision(stack, ORG_SUB)
    _provision(stack, ALICE_SUB)
    ex = _body(_call(stack, "POST", "/exchanges",
                     body=_exchange_body()))
    eid2 = ex["exchange_id"]
    _call(stack, "POST", f"/exchanges/{eid2}/transition",
          body={"target": "open"})
    _call(stack, "POST", f"/exchanges/{eid2}/join", sub=ALICE_SUB)
    resp = _call(
        stack, "PUT", f"/exchanges/{eid2}/wishlist",
        sub=ALICE_SUB, body={"items": "not-a-list"},
    )
    assert resp["statusCode"] == 400


def test_static_route_beats_parameterized(stack):
    """GET /users/me is static; /users/provision is a different
    method+literal — neither can be shadowed by a param route."""
    _provision(stack, ORG_SUB)
    assert _call(stack, "GET", "/users/me")["statusCode"] == 200
    # 'me' is not treated as a user id anywhere.
    assert _call(stack, "GET", "/users/whatever")["statusCode"] == 404


def test_wishlist_assigned_route_not_shadowed(stack):
    """/wishlist/assigned is a distinct literal route — it must reach
    the assigned-recipient handler, not a generic wishlist param."""
    eid, _ = _setup_drawn_exchange(stack)
    resp = _call(stack, "GET", f"/exchanges/{eid}/wishlist/assigned",
                 sub=ALICE_SUB)
    # 200 with null (no wishlist) — proves correct route matched.
    assert resp["statusCode"] == 200
    assert _body(resp) is None


def test_405_allow_lists_supported_methods(stack):
    _provision(stack, ORG_SUB)
    ex = _body(_call(stack, "POST", "/exchanges",
                     body=_exchange_body()))
    eid = ex["exchange_id"]
    resp = _call(stack, "POST", f"/exchanges/{eid}/wishlist")
    assert resp["statusCode"] == 405
    allow = resp["headers"]["Allow"]
    assert "GET" in allow and "PUT" in allow and "DELETE" in allow
    assert "POST" not in allow


def test_url_encoded_path_param_decoded(stack):
    _provision(stack, ORG_SUB)
    ex = _body(_call(stack, "POST", "/exchanges",
                     body=_exchange_body()))
    eid = ex["exchange_id"]
    encoded = eid.replace("-", "%2D")
    resp = _call(stack, "GET", f"/exchanges/{encoded}")
    assert resp["statusCode"] == 200
    assert _body(resp)["exchange_id"] == eid


def test_provisioning_ignores_body_supplied_identity(stack):
    """Body/query/headers naming a different sub or user_id cannot
    influence which identity gets provisioned."""
    resp = _call(
        stack, "POST", "/users/provision",
        sub=ORG_SUB,
        body={
            "email": "org@example.com",
            "display_name": "Org",
            "sub": "attacker-sub",
            "user_id": "usr-attacker",
            "cognito_sub": "attacker-sub",
        },
        query={"sub": "attacker-sub"},
        headers={"x-cognito-sub": "attacker-sub"},
    )
    assert resp["statusCode"] == 201
    # The link was created for the CLAIMS sub, not the body's.
    assert stack.links.get_by_subject(ORG_SUB).user_id == _body(resp)["user_id"]
    with pytest.raises(NotFoundError):
        stack.links.get_by_subject("attacker-sub")


def test_build_handler_requires_config():
    from bootstrap import build_handler

    with pytest.raises(ValueError, match="KMS_KEY_ID"):
        build_handler(environ={})
    with pytest.raises(ValueError, match="COGNITO_ISSUER"):
        build_handler(environ={"KMS_KEY_ID": "k"})


def test_build_local_handler_needs_no_aws():
    """Local mode wires in-memory repos and performs no AWS calls —
    it only needs the claim-validation env vars."""
    from bootstrap import build_local_handler

    handler = build_local_handler(
        environ={
            "COGNITO_ISSUER": ISSUER,
            "COGNITO_CLIENT_ID": CLIENT_ID,
        }
    )
    resp = handler(_event("GET", "/health", omit_authorizer=True))
    assert resp["statusCode"] == 200


# === Phase 6E.2 — authorization enforcement ==============================

CAROL_SUB = "sub-carol-0004"


def _pid_for(stack, eid, user_id):
    return next(
        p.participant_id
        for p in stack.repos["participants"].list_by_exchange(eid)
        if p.user_id == user_id
    )


def test_exchange_metadata_nonmember_404(stack):
    eid, _ = _setup_drawn_exchange(stack)
    _provision(stack, CAROL_SUB)
    resp = _call(stack, "GET", f"/exchanges/{eid}", sub=CAROL_SUB)
    assert resp["statusCode"] == 404
    assert _body(resp) == {"error": "exchange_not_found"}


def test_exchange_metadata_joined_participant_200(stack):
    eid, ids = _setup_drawn_exchange(stack)
    resp = _call(stack, "GET", f"/exchanges/{eid}", sub=ALICE_SUB)
    assert resp["statusCode"] == 200
    assert _body(resp)["exchange_id"] == eid


def test_exchange_metadata_dropped_out_404(stack):
    eid, ids = _setup_drawn_exchange(stack)
    resp = _call(stack, "POST", f"/exchanges/{eid}/recovery/dropout",
                 sub=ALICE_SUB)
    assert resp["statusCode"] == 200
    resp = _call(stack, "GET", f"/exchanges/{eid}", sub=ALICE_SUB)
    assert resp["statusCode"] == 404


def test_exchange_metadata_removed_404(stack):
    eid, ids = _setup_drawn_exchange(stack)
    bob_pid = _pid_for(stack, eid, ids["bob"])
    stack.repos["participants"].update_status(
        eid, bob_pid, ParticipantStatus.REMOVED
    )
    resp = _call(stack, "GET", f"/exchanges/{eid}", sub=BOB_SUB)
    assert resp["statusCode"] == 404


def test_exchange_metadata_organizer_200(stack):
    eid, _ = _setup_drawn_exchange(stack)
    resp = _call(stack, "GET", f"/exchanges/{eid}")
    assert resp["statusCode"] == 200


def test_roster_responses_contain_no_user_id(stack):
    eid, ids = _setup_drawn_exchange(stack)
    for method, path, sub in (
        ("GET", f"/exchanges/{eid}/participants", ALICE_SUB),
        ("GET", f"/exchanges/{eid}/participants/{_pid_for(stack, eid, ids['bob'])}", ALICE_SUB),
    ):
        resp = _call(stack, method, path, sub=sub)
        assert resp["statusCode"] == 200
        assert "user_id" not in resp["body"], path
        assert ids["bob"] not in resp["body"]


def test_join_response_contains_no_user_id(stack):
    _provision(stack, ORG_SUB)
    _provision(stack, CAROL_SUB)
    ex = _body(_call(stack, "POST", "/exchanges", body=_exchange_body()))
    eid = ex["exchange_id"]
    _call(stack, "POST", f"/exchanges/{eid}/transition",
          body={"target": "open"})
    resp = _call(stack, "POST", f"/exchanges/{eid}/join", sub=CAROL_SUB)
    assert resp["statusCode"] == 201
    assert "user_id" not in resp["body"]


def test_post_draw_leave_and_status_denied_409(stack):
    eid, ids = _setup_drawn_exchange(stack)
    alice_pid = _pid_for(stack, eid, ids["alice"])
    cases = (
        ("POST", f"/exchanges/{eid}/participants/{alice_pid}/leave",
         None, ALICE_SUB),
        ("POST", f"/exchanges/{eid}/participants/{alice_pid}/status",
         {"status": "dropped_out"}, ALICE_SUB),
        ("POST",
         f"/exchanges/{eid}/participants/{_pid_for(stack, eid, ids['bob'])}/status",
         {"status": "removed"}, ORG_SUB),
    )
    for method, path, body, sub in cases:
        resp = _call(stack, method, path, sub=sub, body=body)
        assert resp["statusCode"] == 409, (path, resp["body"])


def test_post_draw_restriction_denied_409(stack):
    eid, ids = _setup_drawn_exchange(stack)
    resp = _call(
        stack, "POST", f"/exchanges/{eid}/restrictions",
        sub=ALICE_SUB,
        body={
            "giver_participant_id": _pid_for(stack, eid, ids["alice"]),
            "recipient_participant_id": _pid_for(stack, eid, ids["bob"]),
        },
    )
    assert resp["statusCode"] == 409


def test_recovery_dropout_still_works_via_http(stack):
    eid, _ = _setup_drawn_exchange(stack)
    resp = _call(stack, "POST", f"/exchanges/{eid}/recovery/dropout",
                 sub=ALICE_SUB)
    assert resp["statusCode"] == 200
    assert "mapping" not in resp["body"]


# === Phase 6E.4 — ordering + response privacy =============================


def test_nonmember_post_draw_status_is_403_not_409(stack):
    """Authorization precedes lifecycle: a non-member gets 403 on a
    CLOSED exchange — never a 409 that would reveal the exchange state."""
    eid, ids = _setup_drawn_exchange(stack)
    _provision(stack, CAROL_SUB)
    bob_pid = _pid_for(stack, eid, ids["bob"])
    resp = _call(
        stack, "POST",
        f"/exchanges/{eid}/participants/{bob_pid}/status",
        sub=CAROL_SUB, body={"status": "removed"},
    )
    assert resp["statusCode"] == 403
    resp = _call(
        stack, "POST",
        f"/exchanges/{eid}/participants/{bob_pid}/leave",
        sub=CAROL_SUB,
    )
    assert resp["statusCode"] == 403


def test_nonmember_missing_exchange_status_is_404(stack):
    _provision(stack, CAROL_SUB)
    resp = _call(
        stack, "POST",
        "/exchanges/ex-ghost/participants/prt-x/status",
        sub=CAROL_SUB, body={"status": "removed"},
    )
    assert resp["statusCode"] == 404


def test_cancelled_exchange_leave_denied(stack):
    """CANCELLED is terminal: an authorized participant cannot leave."""
    _provision(stack, ORG_SUB)
    _provision(stack, CAROL_SUB)
    ex = _body(_call(stack, "POST", "/exchanges",
                     body=_exchange_body()))
    eid = ex["exchange_id"]
    _call(stack, "POST", f"/exchanges/{eid}/transition",
          body={"target": "open"})
    _call(stack, "POST", f"/exchanges/{eid}/join", sub=CAROL_SUB)
    carol_pid = _pid_for(stack, eid, _body(
        _call(stack, "GET", "/users/me", sub=CAROL_SUB)
    )["user_id"])
    _call(stack, "POST", f"/exchanges/{eid}/transition",
          body={"target": "cancelled"})
    resp = _call(stack, "POST",
                 f"/exchanges/{eid}/participants/{carol_pid}/leave",
                 sub=CAROL_SUB)
    assert resp["statusCode"] == 409


def test_exchange_responses_omit_internal_fields(stack):
    """organizer_id and version never appear in ANY exchange HTTP
    response; internal objects retain them."""
    _provision(stack, ORG_SUB)
    _provision(stack, ALICE_SUB)
    _provision(stack, BOB_SUB)
    # create
    resp = _call(stack, "POST", "/exchanges", body=_exchange_body())
    assert resp["statusCode"] == 201
    ex = _body(resp)
    eid = ex["exchange_id"]
    # list
    resp = _call(stack, "GET", "/exchanges")
    assert resp["statusCode"] == 200
    for item in _body(resp):
        assert "organizer_id" not in item and "version" not in item
    # transition to open
    resp = _call(stack, "POST", f"/exchanges/{eid}/transition",
                 body={"target": "open"})
    assert resp["statusCode"] == 200
    transition_body = _body(resp)
    assert "organizer_id" not in transition_body
    assert "version" not in transition_body
    # settings update (still OPEN)
    resp = _call(stack, "PATCH", f"/exchanges/{eid}/settings",
                 body={"name": "Yule"})
    assert resp["statusCode"] == 200
    settings_body = _body(resp)
    assert "organizer_id" not in settings_body
    assert "version" not in settings_body
    # join + draw produce more exchange responses
    _call(stack, "POST", f"/exchanges/{eid}/join", sub=ALICE_SUB)
    _call(stack, "POST", f"/exchanges/{eid}/join", sub=BOB_SUB)
    resp = _call(stack, "POST", f"/exchanges/{eid}/draw")
    assert resp["statusCode"] == 200
    draw_body = _body(resp)
    assert "organizer_id" not in draw_body
    assert "version" not in draw_body
    # detail GET (organizer)
    resp = _call(stack, "GET", f"/exchanges/{eid}")
    assert resp["statusCode"] == 200
    for payload in (
        ex, transition_body, settings_body, draw_body, _body(resp)
    ):
        assert "organizer_id" not in payload
        assert "version" not in payload
    # internal object still has both
    internal = stack.repos["exchanges"].get(eid)
    assert internal.organizer_id and internal.version >= 1


# === API Gateway v2 event-shape edge cases (Phase 7) =======================


def test_base64_encoded_json_body(stack):
    import base64

    _provision(stack, ORG_SUB)
    payload = json.dumps(_exchange_body()).encode()
    event = _event("POST", "/exchanges", body=None)
    event["body"] = base64.b64encode(payload).decode()
    event["isBase64Encoded"] = True
    resp = stack.handler(event)
    assert resp["statusCode"] == 201
    assert _body(resp)["name"] == "Xmas"


def test_invalid_base64_body_is_400(stack):
    _provision(stack, ORG_SUB)  # auth precedes body parsing
    event = _event("POST", "/exchanges", body=None)
    event["body"] = "!!!not-base64!!!"
    event["isBase64Encoded"] = True
    resp = stack.handler(event)
    assert resp["statusCode"] == 400
    assert "error" in _body(resp)


def test_missing_request_context_is_not_500(stack):
    """A malformed event (no requestContext) must not crash into a
    500 — it routes to 404/405 like any unmatched request."""
    event = {"version": "2.0", "rawPath": "/definitely-not-a-route"}
    resp = stack.handler(event)
    assert resp["statusCode"] == 404
    # A known path with no method still resolves cleanly.
    event2 = {"version": "2.0", "rawPath": "/health"}
    resp2 = stack.handler(event2)
    assert resp2["statusCode"] == 405


def test_null_request_context_fields(stack):
    event = _event("GET", "/health", omit_authorizer=True)
    event["requestContext"] = None
    event["queryStringParameters"] = None
    event["headers"] = None
    resp = stack.handler(event)
    # requestContext is gone so no HTTP method is known — the request
    # resolves cleanly to 405 rather than crashing into a 500.
    assert resp["statusCode"] == 405
