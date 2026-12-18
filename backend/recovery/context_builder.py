"""Immutable recovery context construction and validation."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from matching import validate_matching, validate_restrictions
from models import (
    Assignment,
    GiftProgress,
    Participant,
    ParticipantStatus,
    Restriction,
)


@dataclass(frozen=True)
class RecoveryContext:
    """Everything the recovery engine needs, snapshotted immutably.

    ``previous_mapping`` covers ALL active participants including the
    dropped one. ``remaining_participant_ids`` excludes the dropped
    participant and is the giver/recipient set for the new generation.
    """

    exchange_id: str
    generation: int
    next_generation: int
    active_participant_ids: tuple[str, ...]
    remaining_participant_ids: tuple[str, ...]
    dropped_participant_id: str
    previous_mapping: Mapping[str, str]
    restrictions: tuple[Restriction, ...]
    gift_progress: Mapping[str, GiftProgress]
    exchange_version: int | None = None


def build_recovery_context(
    *,
    exchange_id: str,
    participants: Iterable[Participant],
    assignments: Iterable[Assignment],
    restrictions: Iterable[Restriction] = (),
    dropped_participant_id: str,
    gift_progress: Iterable[GiftProgress] = (),
    exchange_version: int | None = None,
) -> RecoveryContext:
    """Build and validate an immutable recovery context.

    Raises ``TypeError`` for wrong input types and ``ValueError`` for
    inconsistent or ineligible state. Inputs are never mutated.

    ``gift_progress`` contract: callers SHOULD supply one ``GiftProgress``
    record per active participant. A giver with NO record is treated as
    "gift state unknown" (conservative MEDIUM disruption, reported as
    unknown — never silently assumed ``not_started``). Whether the
    collection was omitted entirely or a record is merely absent for one
    giver is not distinguished; both mean "no data".
    """
    participant_list = list(participants)
    active_ids = _active_ids(participant_list, exchange_id)

    drop = _find_participant(participant_list, dropped_participant_id)
    if drop is None:
        raise ValueError(f"unknown dropout participant: {dropped_participant_id!r}")
    if drop.participation_status is not ParticipantStatus.JOINED:
        raise ValueError(
            f"participant {dropped_participant_id!r} is not eligible to drop out "
            f"(status={drop.participation_status.value})"
        )
    if dropped_participant_id not in active_ids:
        raise ValueError(f"dropout participant {dropped_participant_id!r} is not active")

    assignment_list = list(assignments)
    if not assignment_list:
        raise ValueError("recovery requires a non-empty assignment snapshot")
    generation = _validate_snapshot(
        assignment_list,
        exchange_id=exchange_id,
        active_ids=active_ids,
        restrictions=list(restrictions),
    )

    gift_map = _index_gift_progress(
        list(gift_progress), exchange_id=exchange_id, active_ids=set(active_ids)
    )

    if exchange_version is not None and (
        isinstance(exchange_version, bool)
        or not isinstance(exchange_version, int)
        or exchange_version < 1
    ):
        raise ValueError(f"exchange_version must be a positive integer, got {exchange_version!r}")

    remaining = tuple(pid for pid in active_ids if pid != dropped_participant_id)
    return RecoveryContext(
        exchange_id=exchange_id,
        generation=generation,
        next_generation=generation + 1,
        active_participant_ids=tuple(active_ids),
        remaining_participant_ids=remaining,
        dropped_participant_id=dropped_participant_id,
        previous_mapping=MappingProxyType(
            {a.giver_id: a.recipient_id for a in assignment_list}
        ),
        restrictions=tuple(restrictions),
        gift_progress=MappingProxyType(gift_map),
        exchange_version=exchange_version,
    )


def _active_ids(participants: list[Any], exchange_id: str) -> list[str]:
    from matching.constraints import active_participant_ids

    for participant in participants:
        if isinstance(participant, Participant) and participant.exchange_id != exchange_id:
            raise ValueError(
                f"participant {participant.participant_id!r} belongs to exchange "
                f"{participant.exchange_id!r}, expected {exchange_id!r}"
            )
    return active_participant_ids(participants)


def _find_participant(
    participants: list[Any], participant_id: str
) -> Participant | None:
    for participant in participants:
        if (
            isinstance(participant, Participant)
            and participant.participant_id == participant_id
        ):
            return participant
    return None


def _validate_snapshot(
    assignments: list[Assignment],
    *,
    exchange_id: str,
    active_ids: list[str],
    restrictions: list[Restriction],
) -> int:
    for assignment in assignments:
        if not isinstance(assignment, Assignment):
            raise TypeError(
                f"assignments must be Assignment instances, got {type(assignment).__name__}"
            )
    generations = {a.generation for a in assignments}
    if len(generations) != 1:
        raise ValueError("assignment snapshot mixes multiple generations")
    generation = generations.pop()
    validate_restrictions(
        restrictions, exchange_id=exchange_id, participant_ids=set(active_ids)
    )
    validate_matching(
        assignments,
        exchange_id=exchange_id,
        generation=generation,
        active_participant_ids=active_ids,
        restrictions=restrictions,
    )
    return generation


def _index_gift_progress(
    gift_progress: list[GiftProgress], *, exchange_id: str, active_ids: set[str]
) -> dict[str, GiftProgress]:
    indexed: dict[str, GiftProgress] = {}
    for gift in gift_progress:
        if not isinstance(gift, GiftProgress):
            raise TypeError(
                f"gift_progress must be GiftProgress instances, got {type(gift).__name__}"
            )
        if gift.exchange_id != exchange_id:
            raise ValueError(
                f"gift progress for exchange {gift.exchange_id!r} does not belong "
                f"to {exchange_id!r}"
            )
        if gift.giver_id not in active_ids:
            raise ValueError(
                f"gift progress giver {gift.giver_id!r} is not an active participant"
            )
        if gift.giver_id in indexed:
            raise ValueError(f"duplicate gift progress for giver {gift.giver_id!r}")
        indexed[gift.giver_id] = gift
    return indexed
