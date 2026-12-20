"""Participant-safe recovery/redraw notifications.

``announce_assignment_changes`` is called ONLY after the activation
write has committed. It diffs the previous active generation against
the newly activated one and notifies each still-JOINED giver whose
recipient changed. The dropped participant is never in the new
generation's giver set, so they can never receive an
assignment-change alert.

Notifications are generic by construction: the kind, exchange and
generation only — no old/new recipient, no reason, no diagnostics.
``notification_id`` is deterministic per (exchange, generation, kind)
so retries and duplicate activations are idempotent.
"""

from __future__ import annotations

from datetime import UTC, datetime

from models import (
    Assignment,
    Notification,
    NotificationKind,
    ParticipantStatus,
)
from repositories import (
    AssignmentRepository,
    DuplicateError,
    NotFoundError,
    NotificationRepository,
    ParticipantRepository,
)


def assignment_updated_notification_id(
    exchange_id: str, generation: int
) -> str:
    return f"{exchange_id}:{generation}:{NotificationKind.ASSIGNMENT_UPDATED.value}"


def announce_assignment_changes(
    *,
    notifications: NotificationRepository,
    participants: ParticipantRepository,
    assignments: AssignmentRepository,
    exchange_id: str,
    previous_generation: int,
    new_assignments: tuple[Assignment, ...] | list[Assignment],
) -> int:
    """Create ``assignment_updated`` notifications for every giver
    whose recipient changed between ``previous_generation`` and the
    newly activated generation.

    Returns the number of notifications created. Already-delivered
    notifications (same deterministic ID) are skipped, making the
    call safe to repeat. Must only be invoked after the activation
    has committed — callers guarantee ordering.
    """
    if not new_assignments:
        return 0
    generation = new_assignments[0].generation
    try:
        previous = assignments.get_generation(exchange_id, previous_generation)
    except NotFoundError:
        # Without the previous mapping we cannot prove who changed —
        # fail quiet rather than alerting everyone spuriously.
        return 0
    old_map = {a.giver_id: a.recipient_id for a in previous}
    changed_givers = [
        a.giver_id
        for a in new_assignments
        if old_map.get(a.giver_id) != a.recipient_id
    ]
    if not changed_givers:
        return 0

    # Only still-JOINED participants may be notified — a participant
    # who dropped out concurrently must not receive an
    # assignment-change alert.
    user_by_participant = {
        p.participant_id: p.user_id
        for p in participants.list_by_exchange(exchange_id)
        if p.participation_status is ParticipantStatus.JOINED
    }

    created = 0
    now = datetime.now(UTC)
    for giver_id in changed_givers:
        user_id = user_by_participant.get(giver_id)
        if user_id is None:
            continue
        notification = Notification(
            notification_id=assignment_updated_notification_id(
                exchange_id, generation
            ),
            user_id=user_id,
            exchange_id=exchange_id,
            kind=NotificationKind.ASSIGNMENT_UPDATED,
            generation=generation,
            created_at=now,
        )
        try:
            notifications.add(notification)
            created += 1
        except DuplicateError:
            # Already delivered for this generation — idempotent no-op.
            continue
    return created
