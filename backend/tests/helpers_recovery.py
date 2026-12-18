"""Shared helpers for recovery engine tests."""

from datetime import UTC, datetime

from models import (
    Assignment,
    GiftProgress,
    GiftStatus,
    GiftTransferability,
    Participant,
    ParticipantStatus,
    Restriction,
)

NOW = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)
EXCHANGE = "ex-1"


def mk_participant(
    pid: str,
    *,
    status: ParticipantStatus = ParticipantStatus.JOINED,
    exchange_id: str = EXCHANGE,
) -> Participant:
    return Participant(
        participant_id=pid,
        exchange_id=exchange_id,
        user_id=f"user-{pid}",
        participation_status=status,
        joined_at=NOW,
    )


def mk_group(ids: list[str]) -> list[Participant]:
    return [mk_participant(pid) for pid in ids]


def rotation_mapping(ids: list[str]) -> dict[str, str]:
    """Cycle mapping: ids[i] -> ids[i+1], last -> first."""
    return {ids[i]: ids[(i + 1) % len(ids)] for i in range(len(ids))}


def mk_assignments(
    mapping: dict[str, str],
    *,
    exchange_id: str = EXCHANGE,
    generation: int = 1,
) -> list[Assignment]:
    return [
        Assignment(
            exchange_id=exchange_id,
            giver_id=giver,
            recipient_id=recipient,
            generation=generation,
            created_at=NOW,
        )
        for giver, recipient in mapping.items()
    ]


def mk_restriction(giver: str, recipient: str, exchange_id: str = EXCHANGE) -> Restriction:
    return Restriction(exchange_id=exchange_id, giver_id=giver, recipient_id=recipient)


def mk_gift(
    giver: str,
    *,
    status: GiftStatus = GiftStatus.PURCHASED,
    transferability: GiftTransferability | None = GiftTransferability.YES,
    category: str | None = None,
    compatible_categories: list[str] | None = None,
    personalized: bool | None = None,
    exchange_id: str = EXCHANGE,
) -> GiftProgress:
    return GiftProgress(
        exchange_id=exchange_id,
        giver_id=giver,
        status=status,
        transferability=transferability,
        category=category,
        compatible_categories=compatible_categories,
        personalized=personalized,
    )
