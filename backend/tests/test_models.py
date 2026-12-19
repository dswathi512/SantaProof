"""Domain model validation and serialization tests."""

from datetime import UTC, date, datetime

import pytest

from models import (
    Assignment,
    Exchange,
    ExchangeStatus,
    GiftProgress,
    GiftStatus,
    GiftTransferability,
    Participant,
    ParticipantStatus,
    PrivacyRisk,
    PurchaseDisruption,
    RecoveryResult,
    RecoveryStatus,
    Restriction,
    User,
    Wishlist,
    WishlistItem,
    validate_unique_restrictions,
)

NOW = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)
TODAY = date(2026, 12, 24)


def make_user(**overrides) -> User:
    values = {
        "user_id": "user-1",
        "email": "alice@example.com",
        "display_name": "Alice",
        "created_at": NOW,
    }
    values.update(overrides)
    return User(**values)


def make_exchange(**overrides) -> Exchange:
    values = {
        "exchange_id": "ex-1",
        "organizer_id": "user-1",
        "name": "Family Christmas",
        "budget_amount": 50.0,
        "currency": "USD",
        "exchange_date": TODAY,
        "status": ExchangeStatus.OPEN,
        "version": 1,
        "created_at": NOW,
    }
    values.update(overrides)
    return Exchange(**values)


def make_participant(**overrides) -> Participant:
    values = {
        "participant_id": "part-1",
        "exchange_id": "ex-1",
        "user_id": "user-1",
        "participation_status": ParticipantStatus.JOINED,
        "joined_at": NOW,
    }
    values.update(overrides)
    return Participant(**values)


def make_restriction(**overrides) -> Restriction:
    values = {
        "exchange_id": "ex-1",
        "giver_id": "part-1",
        "recipient_id": "part-2",
    }
    values.update(overrides)
    return Restriction(**values)


def make_wishlist_item(**overrides) -> WishlistItem:
    values = {"item_id": "item-1", "title": "Headphones"}
    values.update(overrides)
    return WishlistItem(**values)


def make_wishlist(**overrides) -> Wishlist:
    values = {
        "wishlist_id": "wish-1",
        "participant_id": "part-1",
        "items": [make_wishlist_item()],
        "updated_at": NOW,
    }
    values.update(overrides)
    return Wishlist(**values)


def make_assignment(**overrides) -> Assignment:
    values = {
        "exchange_id": "ex-1",
        "giver_id": "part-1",
        "recipient_id": "part-2",
        "generation": 1,
        "created_at": NOW,
    }
    values.update(overrides)
    return Assignment(**values)


def make_gift_progress(**overrides) -> GiftProgress:
    values = {
        "exchange_id": "ex-1",
        "giver_id": "part-1",
        "status": GiftStatus.PURCHASED,
    }
    values.update(overrides)
    return GiftProgress(**values)


def make_recovery_result(**overrides) -> RecoveryResult:
    values = {
        "status": RecoveryStatus.SUCCESS,
        "generation": 2,
        "privacy_risk": PrivacyRisk.LOW,
        "purchase_disruption": PurchaseDisruption.NONE,
        "changed_count": 2,
        "gift_issues": [],
        "privacy_exceptions": [],
        "requires_organizer_approval": False,
    }
    values.update(overrides)
    return RecoveryResult(**values)


# --- Successful creation -------------------------------------------------


def test_user_creation():
    user = make_user()
    assert user.user_id == "user-1"
    assert user.email == "alice@example.com"


def test_exchange_creation_normalizes_currency():
    exchange = make_exchange(currency="usd")
    assert exchange.currency == "USD"


def test_participant_creation():
    participant = make_participant()
    assert participant.participation_status is ParticipantStatus.JOINED


def test_wishlist_item_with_optional_fields():
    item = make_wishlist_item(
        description="Wireless, black",
        category="electronics",
        url="https://example.com/item",
        estimated_price=79.99,
    )
    assert item.category == "electronics"
    assert item.estimated_price == 79.99


def test_gift_progress_with_metadata():
    gift = make_gift_progress(
        transferability=GiftTransferability.SOMEWHAT,
        category="books",
        compatible_categories=["books", "stationery"],
        personalized=False,
    )
    assert gift.transferability is GiftTransferability.SOMEWHAT
    assert gift.personalized is False


def test_recovery_result_creation():
    result = make_recovery_result(gift_issues=["gift-a may not transfer"])
    assert result.changed_count == 2
    assert result.gift_issues == ["gift-a may not transfer"]


# --- Required fields ------------------------------------------------------


@pytest.mark.parametrize(
    "field",
    ["user_id", "email", "display_name", "created_at"],
)
def test_user_missing_required_field(field):
    values = {
        "user_id": "u",
        "email": "a@b.com",
        "display_name": "A",
        "created_at": NOW,
    }
    del values[field]
    with pytest.raises((ValueError, KeyError, TypeError)):
        User(**values)


def test_exchange_missing_required_field():
    with pytest.raises((ValueError, TypeError)):
        Exchange(
            exchange_id="ex",
            organizer_id="u",
            name="X",
            budget_amount=10,
            currency="USD",
            exchange_date=TODAY,
            status=ExchangeStatus.OPEN,
            version=1,
            # created_at missing
        )


def test_empty_string_id_rejected():
    with pytest.raises(ValueError):
        make_user(user_id="   ")


# --- Enum validation ------------------------------------------------------


def test_invalid_exchange_status():
    with pytest.raises(ValueError):
        make_exchange(status="bogus")


def test_invalid_participant_status():
    with pytest.raises(ValueError):
        make_participant(participation_status="active")


def test_invalid_gift_status():
    with pytest.raises(ValueError):
        make_gift_progress(status="bought")


def test_invalid_transferability():
    with pytest.raises(ValueError):
        make_gift_progress(transferability="maybe")


def test_invalid_recovery_status():
    with pytest.raises(ValueError):
        make_recovery_result(status="partial")


def test_invalid_privacy_risk():
    with pytest.raises(ValueError):
        make_recovery_result(privacy_risk="extreme")


def test_invalid_purchase_disruption():
    with pytest.raises(ValueError):
        make_recovery_result(purchase_disruption="total")


def test_enum_accepts_string_value():
    exchange = make_exchange(status="open")
    assert exchange.status is ExchangeStatus.OPEN


# --- Budget and currency ---------------------------------------------------


@pytest.mark.parametrize("budget", [0, -1, -0.01, float("nan"), float("inf"), "50"])
def test_invalid_budget_values(budget):
    with pytest.raises(ValueError):
        make_exchange(budget_amount=budget)


@pytest.mark.parametrize("currency", ["US", "USDT", "12$", "", 840])
def test_invalid_currency_values(currency):
    with pytest.raises(ValueError):
        make_exchange(currency=currency)


# --- Dates and timestamps ---------------------------------------------------


def test_exchange_rejects_datetime_as_date():
    with pytest.raises(ValueError):
        make_exchange(exchange_date=datetime(2026, 12, 24, 10, 0))


def test_user_rejects_string_timestamp():
    with pytest.raises(ValueError):
        make_user(created_at="2026-12-18T12:00:00")


# --- Restrictions ------------------------------------------------------------


def test_self_restriction_rejected():
    with pytest.raises(ValueError):
        make_restriction(giver_id="part-1", recipient_id="part-1")


def test_duplicate_restrictions_rejected():
    r1 = make_restriction()
    r2 = make_restriction()
    with pytest.raises(ValueError):
        validate_unique_restrictions([r1, r2])


def test_directed_restrictions_are_distinct():
    """A -> B does not imply B -> A; both directions may coexist."""
    forward = make_restriction(giver_id="part-1", recipient_id="part-2")
    reverse = make_restriction(giver_id="part-2", recipient_id="part-1")
    validate_unique_restrictions([forward, reverse])
    assert forward.to_dict() != reverse.to_dict()


def test_same_pair_in_different_exchanges_not_duplicate():
    r1 = make_restriction(exchange_id="ex-1")
    r2 = make_restriction(exchange_id="ex-2")
    validate_unique_restrictions([r1, r2])


# --- Wishlist ---------------------------------------------------------------


def test_duplicate_wishlist_item_ids_rejected():
    with pytest.raises(ValueError):
        make_wishlist(items=[make_wishlist_item(item_id="i1"), make_wishlist_item(item_id="i1")])


def test_wishlist_item_missing_title_rejected():
    with pytest.raises((ValueError, TypeError)):
        make_wishlist_item(title="")


# --- Assignment -------------------------------------------------------------


def test_self_assignment_rejected():
    with pytest.raises(ValueError):
        make_assignment(giver_id="part-1", recipient_id="part-1")


@pytest.mark.parametrize("generation", [0, -1, 1.5, "1"])
def test_invalid_assignment_generation(generation):
    with pytest.raises(ValueError):
        make_assignment(generation=generation)


# --- Gift progress ------------------------------------------------------------


def test_gift_progress_minimal():
    gift = make_gift_progress()
    assert gift.transferability is None
    assert gift.compatible_categories is None
    assert gift.personalized is None


def test_gift_progress_rejects_bad_compatible_categories():
    with pytest.raises(ValueError):
        make_gift_progress(compatible_categories="books")


def test_purchased_does_not_imply_transferable():
    """A purchased gift with no metadata must not claim transferability."""
    gift = make_gift_progress(status=GiftStatus.PURCHASED)
    assert gift.status is GiftStatus.PURCHASED
    assert gift.transferability is None


# --- Recovery result -----------------------------------------------------------


def test_recovery_result_negative_changed_count_rejected():
    with pytest.raises(ValueError):
        make_recovery_result(changed_count=-1)


def test_recovery_result_invalid_generation_rejected():
    with pytest.raises(ValueError):
        make_recovery_result(generation=0)


def test_recovery_result_requires_approval_must_be_bool():
    with pytest.raises(ValueError):
        make_recovery_result(requires_organizer_approval="yes")


def test_recovery_result_has_no_assignment_mapping():
    """Organizer-facing contract must not leak the assignment mapping."""
    payload = make_recovery_result().to_dict()
    forbidden = {"assignments", "mapping", "giver_id", "recipient_id", "edges"}
    assert forbidden.isdisjoint(payload.keys())


# --- Serialization -------------------------------------------------------------


@pytest.mark.parametrize(
    "factory",
    [
        make_user,
        make_exchange,
        make_participant,
        make_restriction,
        make_wishlist,
        make_assignment,
        make_gift_progress,
        make_recovery_result,
    ],
)
def test_serialization_round_trip(factory):
    model = factory()
    payload = model.to_dict()
    # payload must be JSON-serializable
    import json

    json.dumps(payload)
    restored = type(model).from_dict(payload)
    assert restored == model


def test_serialized_dates_are_iso8601():
    payload = make_exchange().to_dict()
    assert payload["exchange_date"] == "2026-12-24"
    assert payload["created_at"].startswith("2026-12-18T12:00:00")


def test_from_dict_parses_iso_strings():
    payload = make_exchange().to_dict()
    restored = Exchange.from_dict(payload)
    assert restored.exchange_date == TODAY
    assert restored.created_at == NOW
    assert restored.status is ExchangeStatus.OPEN


def test_from_dict_rejects_non_object():
    with pytest.raises((ValueError, TypeError)):
        User.from_dict(["not", "a", "dict"])


def test_nested_wishlist_items_serialize():
    wishlist = make_wishlist(
        items=[
            make_wishlist_item(item_id="i1", title="Mug", category="kitchen"),
            make_wishlist_item(item_id="i2", title="Book"),
        ]
    )
    payload = wishlist.to_dict()
    assert len(payload["items"]) == 2
    assert payload["items"][0]["category"] == "kitchen"
    assert Wishlist.from_dict(payload) == wishlist


def test_user_email_verified_defaults_false():
    user = User("usr-1", "a@example.com", "A", NOW)
    assert user.email_verified is False


def test_user_email_verified_roundtrip():
    user = User("usr-1", "a@example.com", "A", NOW, email_verified=True)
    assert User.from_dict(user.to_dict()) == user


def test_user_from_dict_missing_email_verified_defaults_false():
    data = User("usr-1", "a@example.com", "A", NOW).to_dict()
    del data["email_verified"]
    assert User.from_dict(data).email_verified is False


def test_user_email_verified_must_be_bool():
    with pytest.raises(ValueError):
        User("usr-1", "a@example.com", "A", NOW, email_verified="yes")
