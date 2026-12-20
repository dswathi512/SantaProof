"""Participant-safe recovery/draw notifications.

All ``announce_*`` helpers are called ONLY after the state change they
describe has committed. Notifications are generic by construction:
kind, exchange and generation/event key only — never assignment
mappings, recipient identities, gift status or recovery diagnostics.
``notification_id`` is deterministic per (exchange, event, kind) so
retries and duplicate activations are idempotent.

Email is a secondary, best-effort channel: when a ``users`` repo and
an ``EmailSender`` are supplied, each notified user is emailed their
profile address. Email failures are swallowed per-recipient — they
never roll back the committed state change or block in-app delivery.
"""

from __future__ import annotations

from collections.abc import Iterable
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
    UserRepository,
)

from ._email import EmailSender


def assignment_updated_notification_id(
    exchange_id: str, generation: int
) -> str:
    return f"{exchange_id}:{generation}:{NotificationKind.ASSIGNMENT_UPDATED.value}"


def _notification_id(exchange_id: str, event_key: str, kind: NotificationKind) -> str:
    return f"{exchange_id}:{event_key}:{kind.value}"


# Generic, participant-safe email copy per kind — mirrors the in-app
# notification text shown on the dashboard. Never includes mappings,
# recipients or diagnostics.
_EMAIL_COPY: dict[NotificationKind, tuple[str, str]] = {
    NotificationKind.DRAW_COMPLETE: (
        "Your Secret Santa draw is complete",
        "Your Secret Santa draw is complete. Your assignment is ready! "
        "Open SantaProof to view your assignment.",
    ),
    NotificationKind.ASSIGNMENT_UPDATED: (
        "Your Secret Santa assignment has been updated",
        "Your Secret Santa assignment has changed. Please check your "
        "updated assignment in SantaProof.",
    ),
    NotificationKind.RECOVERY_PROPOSED: (
        "A recovery is in progress for your exchange",
        "A participant update is being reviewed for your Secret Santa "
        "exchange. Your assignment may be updated once recovery is "
        "approved — no action is needed from you.",
    ),
    NotificationKind.ORGANIZER_REVIEW: (
        "A recovery request needs your review",
        "A recovery request needs your review. Open your exchange to "
        "review the proposal and take action.",
    ),
}


def _dispatch_email(
    *,
    users: UserRepository | None,
    sender: EmailSender | None,
    user_ids: Iterable[str],
    kind: NotificationKind,
) -> None:
    """Best-effort email for each notified user. Every failure mode —
    missing user, missing email field, sender error — is isolated per
    recipient and never propagated."""
    if users is None or sender is None:
        return
    subject, body = _EMAIL_COPY[kind]
    for user_id in user_ids:
        try:
            email = users.get(user_id).email
        except Exception:
            continue
        if not email:
            continue
        try:
            sender.send(to=email, subject=subject, body=body)
        except Exception:
            # Email is best-effort: a failed send must not affect the
            # committed state change or other recipients.
            continue


def _joined_user_ids(
    participants: ParticipantRepository, exchange_id: str
) -> dict[str, str]:
    """participant_id -> user_id for currently-JOINED participants."""
    return {
        p.participant_id: p.user_id
        for p in participants.list_by_exchange(exchange_id)
        if p.participation_status is ParticipantStatus.JOINED
    }


def _create_for_users(
    *,
    notifications: NotificationRepository,
    user_ids: Iterable[str],
    exchange_id: str,
    event_key: str,
    kind: NotificationKind,
    generation: int,
    users: UserRepository | None = None,
    sender: EmailSender | None = None,
) -> int:
    """Create one deterministic notification per user. Duplicate IDs
    are skipped, making retries safe. Returns the count created and
    dispatches best-effort email for the users actually notified."""
    created_user_ids: list[str] = []
    now = datetime.now(UTC)
    for user_id in user_ids:
        notification = Notification(
            notification_id=_notification_id(exchange_id, event_key, kind),
            user_id=user_id,
            exchange_id=exchange_id,
            kind=kind,
            generation=generation,
            created_at=now,
        )
        try:
            notifications.add(notification)
            created_user_ids.append(user_id)
        except DuplicateError:
            continue
    _dispatch_email(
        users=users, sender=sender, user_ids=created_user_ids, kind=kind
    )
    return len(created_user_ids)


def announce_draw_complete(
    *,
    notifications: NotificationRepository,
    participants: ParticipantRepository,
    exchange_id: str,
    generation: int,
    users: UserRepository | None = None,
    sender: EmailSender | None = None,
) -> int:
    """Notify every JOINED participant that the draw completed.

    Called only after the initial-draw activation commits. The message
    is generic — it never reveals who anyone is assigned to."""
    user_ids = _joined_user_ids(participants, exchange_id).values()
    return _create_for_users(
        notifications=notifications,
        user_ids=user_ids,
        exchange_id=exchange_id,
        event_key=f"gen{generation}:draw_complete",
        kind=NotificationKind.DRAW_COMPLETE,
        generation=generation,
        users=users,
        sender=sender,
    )


def announce_recovery_proposed(
    *,
    notifications: NotificationRepository,
    participants: ParticipantRepository,
    exchange_id: str,
    generation: int,
    proposal_key: str,
    users: UserRepository | None = None,
    sender: EmailSender | None = None,
) -> int:
    """Notify remaining JOINED participants that a recovery proposal is
    pending organizer review — explicitly NOT that a new assignment is
    ready. The dropped participant is excluded automatically (their
    status is already DROPPED_OUT after the commit)."""
    user_ids = _joined_user_ids(participants, exchange_id).values()
    return _create_for_users(
        notifications=notifications,
        user_ids=user_ids,
        exchange_id=exchange_id,
        event_key=f"{proposal_key}:recovery_proposed",
        kind=NotificationKind.RECOVERY_PROPOSED,
        generation=generation,
        users=users,
        sender=sender,
    )


def announce_organizer_review(
    *,
    notifications: NotificationRepository,
    organizer_user_id: str,
    exchange_id: str,
    generation: int,
    event_key: str,
    users: UserRepository | None = None,
    sender: EmailSender | None = None,
) -> int:
    """Notify the organizer that their action is required (pending
    proposal or failed recovery). Aggregate-safe content only."""
    return _create_for_users(
        notifications=notifications,
        user_ids=[organizer_user_id],
        exchange_id=exchange_id,
        event_key=event_key,
        kind=NotificationKind.ORGANIZER_REVIEW,
        generation=generation,
        users=users,
        sender=sender,
    )


def announce_assignment_changes(
    *,
    notifications: NotificationRepository,
    participants: ParticipantRepository,
    assignments: AssignmentRepository,
    exchange_id: str,
    previous_generation: int,
    new_assignments: tuple[Assignment, ...] | list[Assignment],
    users: UserRepository | None = None,
    sender: EmailSender | None = None,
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
    user_by_participant = _joined_user_ids(participants, exchange_id)

    created = 0
    now = datetime.now(UTC)
    created_user_ids: list[str] = []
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
            created_user_ids.append(user_id)
        except DuplicateError:
            # Already delivered for this generation — idempotent no-op.
            continue
    _dispatch_email(
        users=users,
        sender=sender,
        user_ids=created_user_ids,
        kind=NotificationKind.ASSIGNMENT_UPDATED,
    )
    return created
