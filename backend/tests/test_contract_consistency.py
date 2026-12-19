"""Python/TypeScript contract consistency tests.

Parses ``frontend/src/types.ts`` and verifies that enum union values and
interface field names match the Python domain models exactly.
"""

import re
from dataclasses import fields
from pathlib import Path

from models import (
    Assignment,
    Exchange,
    GiftProgress,
    Participant,
    RecoveryResult,
    Restriction,
    User,
    Wishlist,
    WishlistItem,
)
from models.enums import (
    ExchangeStatus,
    GiftStatus,
    GiftTransferability,
    OrganizerParticipationMode,
    ParticipantStatus,
    PrivacyRisk,
    PurchaseDisruption,
    RecoveryStatus,
)

TYPES_TS = (
    Path(__file__).resolve().parents[2] / "frontend" / "src" / "types.ts"
)

ENUM_PAIRS = {
    "ExchangeStatus": ExchangeStatus,
    "ParticipantStatus": ParticipantStatus,
    "GiftStatus": GiftStatus,
    "GiftTransferability": GiftTransferability,
    "OrganizerParticipationMode": OrganizerParticipationMode,
    "RecoveryStatus": RecoveryStatus,
    "PrivacyRisk": PrivacyRisk,
    "PurchaseDisruption": PurchaseDisruption,
}

MODEL_CLASSES = {
    "User": User,
    "Exchange": Exchange,
    "Participant": Participant,
    "Restriction": Restriction,
    "WishlistItem": WishlistItem,
    "Wishlist": Wishlist,
    "Assignment": Assignment,
    "GiftProgress": GiftProgress,
    "RecoveryResult": RecoveryResult,
}


def _ts_source() -> str:
    assert TYPES_TS.exists(), f"types.ts not found at {TYPES_TS}"
    return TYPES_TS.read_text(encoding="utf-8")


def _extract_union_values(source: str, type_name: str) -> set[str]:
    match = re.search(
        rf"export type {type_name}\s*=([\s\S]*?);", source
    )
    assert match, f"type {type_name} not found in types.ts"
    return set(re.findall(r"'([^']+)'", match.group(1)))


def _extract_interface_fields(source: str, interface_name: str) -> set[str]:
    match = re.search(
        rf"export interface {interface_name}\s*\{{([\s\S]*?)\}}", source
    )
    assert match, f"interface {interface_name} not found in types.ts"
    return set(re.findall(r"^\s*(\w+)\s*:", match.group(1), re.MULTILINE))


def test_typescript_file_exists():
    assert TYPES_TS.exists()


def test_enum_values_match_python():
    source = _ts_source()
    for type_name, enum_cls in ENUM_PAIRS.items():
        py_values = {member.value for member in enum_cls}
        ts_values = _extract_union_values(source, type_name)
        assert ts_values == py_values, (
            f"{type_name}: TS={sorted(ts_values)} Python={sorted(py_values)}"
        )


# Fields present on the Python model but intentionally absent from the
# TypeScript API contract. ``Participant.user_id`` is a stable internal
# identifier that participant-facing HTTP responses never serialize
# (see ``handlers.api._participant_view``), so the TS interface — which
# models the wire shape — omits it.
MODEL_FIELD_EXCLUSIONS = {
    "Participant": {"user_id"},
    # ``organizer_id`` is a stable internal user identifier and
    # ``version``/``roster_version`` are internal concurrency counters —
    # exchange HTTP responses omit all three (see
    # ``handlers.api._exchange_view``).
    "Exchange": {"organizer_id", "version", "roster_version"},
}


def test_interface_fields_match_python_models():
    source = _ts_source()
    for model_name, model_cls in MODEL_CLASSES.items():
        excluded = MODEL_FIELD_EXCLUSIONS.get(model_name, set())
        py_fields = {f.name for f in fields(model_cls)} - excluded
        ts_fields = _extract_interface_fields(source, model_name)
        assert ts_fields == py_fields, (
            f"{model_name}: TS-only={sorted(ts_fields - py_fields)} "
            f"Python-only={sorted(py_fields - ts_fields)}"
        )
