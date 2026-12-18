"""Independent validation of a selected recovery plan.

Does NOT trust candidate-generator internals or cached results. Rebuilds
the active participant set from the context, re-checks every assignment
via the Phase 2 matching validator, and verifies plan metadata
consistency (exchange, generation, changed count, dropped participant
exclusion).
"""

from __future__ import annotations

from matching import InvalidMatchingError, validate_matching

from .context_builder import RecoveryContext
from .internal import RecoveryPlan


def validate_recovery_plan(plan: RecoveryPlan, context: RecoveryContext) -> None:
    """Raise ``InvalidMatchingError`` if the plan violates any invariant."""
    if plan.exchange_id != context.exchange_id:
        raise InvalidMatchingError(
            f"plan exchange {plan.exchange_id!r} != context {context.exchange_id!r}"
        )
    if plan.generation != context.next_generation:
        raise InvalidMatchingError(
            f"plan generation {plan.generation} != next generation "
            f"{context.next_generation}"
        )

    dropped = context.dropped_participant_id
    for giver, recipient in plan.mapping:
        if giver == dropped or recipient == dropped:
            raise InvalidMatchingError(
                f"dropped participant {dropped!r} appears in recovery mapping"
            )

    expected_changed = sum(
        1
        for giver, recipient in plan.mapping
        if context.previous_mapping.get(giver) != recipient
    )
    if plan.changed_count != expected_changed:
        raise InvalidMatchingError(
            f"changed_count {plan.changed_count} inconsistent with mapping "
            f"(expected {expected_changed})"
        )

    validate_matching(
        plan.assignments,
        exchange_id=context.exchange_id,
        generation=context.next_generation,
        active_participant_ids=context.remaining_participant_ids,
        restrictions=context.restrictions,
    )
