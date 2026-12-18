"""Privacy / inference-risk evaluation for recovery candidates.

Threat model (documented heuristic — NOT a mathematical anonymity
guarantee):

An ordinary participant ``p`` can observe:
  - their own previous assignment (who they were buying for),
  - their own new assignment after recovery (or that it did not change),
  - the public dropout event,
  - their own restrictions,
  - publicly observable recovery information.

They CANNOT observe other participants' assignments, and notification
timing is not treated as a secret-bearing channel.

Observer model: for candidate ``c`` and observer ``p``, the plausible
worlds are the pool candidates that assign ``p`` the SAME new
recipient ``c[p]`` — i.e., the worlds consistent with everything ``p``
can see (own previous assignment, own new assignment, the public
dropout event, own restrictions, public recovery information).

Inference risk is then measured per observer-TARGET pair: for every
other active participant ``q``, count the DISTINCT recipients ``q``
could have across ``p``'s consistent candidates. If ``q``'s recipient
is identical in every consistent world, ``p`` can uniquely infer it —
that is HIGH risk even when many global candidates exist. The
candidate's inference risk is the WORST pair over all observers and
targets, because the most-informed observer sets the ceiling.

Agreed heuristic per (observer, target) pair, by number of distinct
recipients ``q`` could have:
  1 possible recipient  -> HIGH inference risk
  2                     -> MEDIUM
  3 or more             -> LOW (heuristic floor)

Escalation indicators (each raises risk by one level, capped at HIGH):
  - direct_substitution_pattern: the candidate is the "obvious" minimal
    repair — the dropped giver's old target goes to the dropped
    recipient's old giver, everything else frozen. Observers' best guess.
  - short_obvious_chain: the repair touches only 2-3 assignments.
  - forced_assignments_present: candidate edges that are the ONLY
    eligible option under restrictions are certain to be inferable.

If the candidate pool was truncated, per-observer alternative counts are
LOWER BOUNDS on the true number of consistent worlds — computed risk is
conservative (pessimistic), and confidence is reported as "limited".
A truncated pool is never described as exhaustive.
"""

from __future__ import annotations

from dataclasses import dataclass

from models import PrivacyRisk

from .candidate_generator import CandidateMapping
from .context_builder import RecoveryContext

_RISK_ORDER = {PrivacyRisk.LOW: 0, PrivacyRisk.MEDIUM: 1, PrivacyRisk.HIGH: 2}
_SHORT_CHAIN_MAX = 3


@dataclass(frozen=True)
class PrivacyAssessment:
    risk: PrivacyRisk
    indicators: tuple[str, ...]
    explanation: str
    candidate_pool_size: int
    min_plausible_alternatives: int
    search_exhausted: bool
    confidence: str  # "high" | "limited"


def evaluate_candidate(
    candidate: CandidateMapping,
    context: RecoveryContext,
    pool: tuple[CandidateMapping, ...],
    *,
    search_exhausted: bool,
) -> PrivacyAssessment:
    """Assess inference risk for one candidate against the candidate pool."""
    mapping = dict(candidate)
    previous = context.previous_mapping
    changed = {
        giver: recipient
        for giver, recipient in mapping.items()
        if previous.get(giver) != recipient
    }

    indicators: list[str] = []

    # --- structural indicators -------------------------------------------
    old_recipient = previous[context.dropped_participant_id]
    old_giver = next(
        giver
        for giver, recipient in previous.items()
        if recipient == context.dropped_participant_id
    )
    direct_substitution = set(changed.items()) == {(old_giver, old_recipient)}
    if direct_substitution:
        indicators.append("direct_substitution_pattern")

    repair_size = len(changed)
    if 2 <= repair_size <= _SHORT_CHAIN_MAX:
        indicators.append("short_obvious_chain")

    forbidden = {(r.giver_id, r.recipient_id) for r in context.restrictions}
    remaining = set(context.remaining_participant_ids)
    forced_count = 0
    for giver, recipient in mapping.items():
        giver_options = [
            r for r in remaining if r != giver and (giver, r) not in forbidden
        ]
        recipient_options = [
            g for g in remaining if g != recipient and (g, recipient) not in forbidden
        ]
        if giver_options == [recipient] or recipient_options == [giver]:
            forced_count += 1
    if forced_count:
        indicators.append("forced_assignments_present")

    # --- observer-target inference analysis -------------------------------
    # For each observer p, the consistent set is the pool candidates where
    # p receives the same new recipient (everything else p can see is
    # already enforced by pool validity). For every OTHER participant q,
    # count the distinct recipients q could have across that set. A single
    # possible recipient means q's assignment is uniquely inferable.
    pool_dicts = [dict(c) for c in pool]
    remaining = list(context.remaining_participant_ids)
    min_alternatives = len(pool)
    worst_risk = PrivacyRisk.LOW
    inferable_pairs = 0
    for observer in remaining:
        observed_recipient = mapping[observer]
        consistent = [
            c for c in pool_dicts if c.get(observer) == observed_recipient
        ]
        min_alternatives = min(min_alternatives, len(consistent))
        for target in remaining:
            if target == observer:
                continue
            distinct = {c[target] for c in consistent} if consistent else set()
            count = len(distinct)
            if count <= 1:
                pair_risk = PrivacyRisk.HIGH
                inferable_pairs += 1
            elif count == 2:
                pair_risk = PrivacyRisk.MEDIUM
            else:
                pair_risk = PrivacyRisk.LOW
            if _RISK_ORDER[pair_risk] > _RISK_ORDER[worst_risk]:
                worst_risk = pair_risk

    if inferable_pairs:
        indicators.append("uniquely_inferable_assignment")

    risk = worst_risk
    if direct_substitution:
        risk = PrivacyRisk.HIGH
    else:
        if "short_obvious_chain" in indicators:
            risk = _bump(risk)
        if "forced_assignments_present" in indicators:
            risk = _bump(risk)

    if not search_exhausted:
        indicators.append("candidate_pool_truncated")

    confidence = "high" if search_exhausted else "limited"
    explanation = (
        f"{inferable_pairs} observer-target pair(s) with a uniquely "
        f"inferable recipient; min {min_alternatives} consistent "
        f"candidate(s) per observer; {repair_size} assignment(s) changed; "
        f"{forced_count} forced edge(s); "
        f"pool={'exhaustive' if search_exhausted else 'truncated'}"
    )
    return PrivacyAssessment(
        risk=risk,
        indicators=tuple(indicators),
        explanation=explanation,
        candidate_pool_size=len(pool),
        min_plausible_alternatives=min_alternatives,
        search_exhausted=search_exhausted,
        confidence=confidence,
    )


def _bump(risk: PrivacyRisk) -> PrivacyRisk:
    return {
        PrivacyRisk.LOW: PrivacyRisk.MEDIUM,
        PrivacyRisk.MEDIUM: PrivacyRisk.HIGH,
        PrivacyRisk.HIGH: PrivacyRisk.HIGH,
    }[risk]
