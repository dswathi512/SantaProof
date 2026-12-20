"""Development-only dummy participant seeding for SantaProof.

**NOT deployed.** This module is a local/operator CLI — ``scripts/`` is
not part of the Lambda wheel (see ``pyproject.toml`` build packages) and
no API route exposes it. Run it with AWS credentials against a
development account:

    python -m scripts.seed_dummies seed \
        --exchange-id ex-abc123 --count 8 --wishlists
    python -m scripts.seed_dummies cleanup --exchange-id ex-abc123

The development deployment uses region ``ap-southeast-2`` and table
prefix ``santaproof-dev`` — both are the CLI defaults, so the commands
above hit ``santaproof-dev-Users``, ``santaproof-dev-Participants``,
etc. Override with ``--region``/``--table-prefix`` for other stacks.

Safety model
------------
- Dummy records carry explicit markers: ``user_id``/``participant_id``/
  ``wishlist_id`` all start with ``dummy-``/``prt-dummy-``/``wl-dummy-``.
  Cleanup deletes ONLY records carrying those markers inside the target
  exchange — real participants and their data are never touched.
- Dummy users have ``email_verified=False`` and NO Cognito identity
  link, so they can never authenticate or call the API as themselves.
  They exist purely as roster data for draw/matching/recovery testing.
- Seeding is refused once the exchange leaves DRAFT/OPEN or has an
  active assignment generation — dummy IDs inside encrypted assignment
  payloads could not be cleanly removed.
- Limitation: dummy participants cannot self-serve JWT-scoped flows
  (wishlist edits, dropout, my-assignment). Exercise those through real
  accounts, or use ``mark-dropped-out`` below which writes the status
  directly (dev-only bypass of the actor-scoped dropout endpoint).
"""

from __future__ import annotations

import argparse
import sys
import uuid
from datetime import UTC, datetime
from typing import Any

from models import Participant, ParticipantStatus, User, Wishlist, WishlistItem
from repositories.dynamodb._serde import encode, query_all

DUMMY_USER_PREFIX = "dummy-"
DUMMY_PARTICIPANT_PREFIX = "prt-dummy-"
DUMMY_WISHLIST_PREFIX = "wl-dummy-"

FIRST_NAMES = [
    "Alex", "Bailey", "Casey", "Dakota", "Emerson", "Finley", "Gray",
    "Harper", "Indigo", "Jules", "Kendall", "Logan", "Micah", "Noor",
    "Oakley", "Parker", "Quinn", "Reese", "Sage", "Tatum", "Uri",
    "Val", "Winter", "Yuki",
]
LAST_NAMES = [
    "Anderson", "Brooks", "Carter", "Delgado", "Ellis", "Ford",
    "Garcia", "Hayes", "Ivanov", "Jensen", "Keller", "Lopez",
    "Morgan", "Novak", "Owens", "Patel", "Quinn", "Rivera", "Soto",
    "Turner", "Usher", "Vaughn", "Webb", "Yates", "Zhang",
]

WISHLIST_POOL: list[tuple[str, str, str]] = [
    ("Coffee maker", "A quiet one, please", "kitchen", "https://example.com/items/1", 89.99),
    ("Wool scarf", "Forest green", "clothing", "https://example.com/items/2", 45.0),
    ("Board game", "Something for evenings", "games", None, 39.99),
    ("Novel", "A festive mystery", "books", "https://example.com/items/4", 16.5),
    ("Tea sampler", "Assorted blends", "food", None, 24.0),
    ("Scented candle", "Cedar and clove", "home", "https://example.com/items/6", 18.75),
    ("Puzzle", "500 pieces, winter scene", "games", None, 29.99),
    ("Water bottle", "Insulated, 1L", "outdoors", "https://example.com/items/8", 32.0),
]


def _now() -> datetime:
    return datetime.now(UTC)


def dummy_display_name(seed: str) -> str:
    """Deterministic synthetic name from a hex seed."""
    idx = int(seed[:8], 16)
    return f"{FIRST_NAMES[idx % len(FIRST_NAMES)]} {LAST_NAMES[(idx >> 8) % len(LAST_NAMES)]}"


def _tables(resource: Any, prefix: str) -> dict[str, Any]:
    return {
        "users": resource.Table(f"{prefix}Users"),
        "exchanges": resource.Table(f"{prefix}Exchanges"),
        "participants": resource.Table(f"{prefix}Participants"),
        "restrictions": resource.Table(f"{prefix}Restrictions"),
        "wishlists": resource.Table(f"{prefix}Wishlists"),
        "gift_progress": resource.Table(f"{prefix}GiftProgress"),
    }


def _require_seedable_exchange(tables: dict[str, Any], exchange_id: str) -> dict[str, Any]:
    item = tables["exchanges"].get_item(Key={"exchange_id": exchange_id}).get("Item")
    if item is None:
        raise SystemExit(f"exchange not found: {exchange_id}")
    status = item.get("status")
    if status not in ("draft", "open") or item.get("active_generation"):
        raise SystemExit(
            f"refusing to seed {exchange_id!r}: status={status!r} "
            f"active_generation={item.get('active_generation')!r}. "
            "Dummy participants are only safe before the draw."
        )
    return item


def seed_dummies(
    resource: Any,
    *,
    exchange_id: str,
    count: int,
    table_prefix: str = "SantaProof-",
    with_wishlists: bool = False,
) -> list[dict[str, str]]:
    """Insert ``count`` marked dummy participants (+ optional wishlists)
    into ``exchange_id``. Returns the created IDs for reporting."""
    if count < 1:
        raise SystemExit("count must be >= 1")
    tables = _tables(resource, table_prefix)
    _require_seedable_exchange(tables, exchange_id)

    now = _now()
    created: list[dict[str, str]] = []
    for _ in range(count):
        seed = uuid.uuid4().hex[:12]
        user_id = f"{DUMMY_USER_PREFIX}{seed}"
        participant_id = f"{DUMMY_PARTICIPANT_PREFIX}{seed}"
        tables["users"].put_item(
            Item=encode(
                User(
                    user_id=user_id,
                    email=f"{user_id}@santaproof.test",
                    display_name=dummy_display_name(seed),
                    created_at=now,
                    email_verified=False,
                ).to_dict()
            )
        )
        tables["participants"].put_item(
            Item=encode(
                Participant(
                    participant_id=participant_id,
                    exchange_id=exchange_id,
                    user_id=user_id,
                    participation_status=ParticipantStatus.JOINED,
                    joined_at=now,
                ).to_dict()
            )
        )
        if with_wishlists:
            items = [
                WishlistItem(
                    item_id=f"wi-{i}",
                    title=title,
                    description=desc,
                    category=cat,
                    url=url,
                    estimated_price=price,
                )
                for i, (title, desc, cat, url, price) in enumerate(
                    WISHLIST_POOL[: 1 + int(seed[:2], 16) % 3], start=1
                )
            ]
            # Wishlist has no exchange_id field — the repo injects the
            # partition key at write time; mirror that here.
            wishlist_item = encode(
                Wishlist(
                    wishlist_id=f"{DUMMY_WISHLIST_PREFIX}{seed}",
                    participant_id=participant_id,
                    items=items,
                    updated_at=now,
                ).to_dict()
            )
            wishlist_item["exchange_id"] = exchange_id
            tables["wishlists"].put_item(Item=wishlist_item)
        created.append(
            {"user_id": user_id, "participant_id": participant_id}
        )
    return created


def mark_dropped_out(
    resource: Any,
    *,
    exchange_id: str,
    participant_id: str,
    table_prefix: str = "SantaProof-",
) -> None:
    """Dev-only bypass: set a participant's status to ``dropped_out``
    directly, for exercising recovery flows without a JWT actor.
    Only allowed for dummy participants."""
    if not participant_id.startswith(DUMMY_PARTICIPANT_PREFIX):
        raise SystemExit(
            "mark-dropped-out only applies to dummy participants "
            f"({DUMMY_PARTICIPANT_PREFIX}…)"
        )
    tables = _tables(resource, table_prefix)
    tables["participants"].update_item(
        Key={"exchange_id": exchange_id, "participant_id": participant_id},
        UpdateExpression="SET participation_status = :s",
        ConditionExpression="attribute_exists(participant_id)",
        ExpressionAttributeValues={":s": ParticipantStatus.DROPPED_OUT.value},
    )


def cleanup_dummies(
    resource: Any,
    *,
    exchange_id: str,
    table_prefix: str = "SantaProof-",
) -> dict[str, int]:
    """Delete every dummy-marked record belonging to ``exchange_id``.

    Removes dummy participants, their wishlists, gift-progress rows,
    restrictions where either side is a dummy participant of this
    exchange, and the dummy user records themselves. Returns counts.
    """
    tables = _tables(resource, table_prefix)
    participants = query_all(
        tables["participants"],
        KeyConditionExpression="exchange_id = :e",
        ExpressionAttributeValues={":e": exchange_id},
        ConsistentRead=True,
    )
    dummy_parts = [
        p for p in participants
        if p.get("participant_id", "").startswith(DUMMY_PARTICIPANT_PREFIX)
    ]
    dummy_pids = {p["participant_id"] for p in dummy_parts}
    dummy_uids = {
        p["user_id"] for p in dummy_parts
        if p.get("user_id", "").startswith(DUMMY_USER_PREFIX)
    }

    counts = {"participants": 0, "wishlists": 0, "restrictions": 0,
              "gift_progress": 0, "users": 0}

    for p in dummy_parts:
        pid = p["participant_id"]
        tables["wishlists"].delete_item(
            Key={"exchange_id": exchange_id, "participant_id": pid}
        )
        tables["participants"].delete_item(
            Key={"exchange_id": exchange_id, "participant_id": pid}
        )
        counts["participants"] += 1
        counts["wishlists"] += 1  # delete_item is idempotent; count attempt

    # Restrictions touching any dummy participant of this exchange.
    restrictions = query_all(
        tables["restrictions"],
        KeyConditionExpression="exchange_id = :e",
        ExpressionAttributeValues={":e": exchange_id},
        ConsistentRead=True,
    )
    for r in restrictions:
        giver, recipient = r.get("giver_id", ""), r.get("recipient_id", "")
        if giver in dummy_pids or recipient in dummy_pids:
            tables["restrictions"].delete_item(
                Key={"exchange_id": exchange_id,
                     "pair_key": r["pair_key"]}
            )
            counts["restrictions"] += 1

    # Gift progress rows are keyed by giver participant_id.
    gifts = query_all(
        tables["gift_progress"],
        KeyConditionExpression="exchange_id = :e",
        ExpressionAttributeValues={":e": exchange_id},
        ConsistentRead=True,
    )
    for g in gifts:
        if g.get("giver_id") in dummy_pids:
            tables["gift_progress"].delete_item(
                Key={"exchange_id": exchange_id, "giver_id": g["giver_id"]}
            )
            counts["gift_progress"] += 1

    # Dummy users — only IDs we just removed AND that carry the marker.
    for uid in dummy_uids:
        tables["users"].delete_item(Key={"user_id": uid})
        counts["users"] += 1

    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="seed_dummies",
        description="Dev-only dummy participant seeding (never deployed).",
    )
    parser.add_argument("--region", default="ap-southeast-2")
    parser.add_argument("--table-prefix", default="santaproof-dev")
    sub = parser.add_subparsers(dest="command", required=True)

    p_seed = sub.add_parser("seed", help="add dummy participants")
    p_seed.add_argument("--exchange-id", required=True)
    p_seed.add_argument("--count", type=int, required=True)
    p_seed.add_argument("--wishlists", action="store_true")

    p_clean = sub.add_parser("cleanup", help="remove dummy participants")
    p_clean.add_argument("--exchange-id", required=True)

    p_drop = sub.add_parser(
        "mark-dropped-out", help="dev-only dropout bypass for a dummy"
    )
    p_drop.add_argument("--exchange-id", required=True)
    p_drop.add_argument("--participant-id", required=True)

    args = parser.parse_args(argv)

    import boto3  # local dependency only — not shipped to Lambda

    resource = boto3.resource("dynamodb", region_name=args.region)

    if args.command == "seed":
        created = seed_dummies(
            resource,
            exchange_id=args.exchange_id,
            count=args.count,
            table_prefix=args.table_prefix,
            with_wishlists=args.wishlists,
        )
        for c in created:
            print(f"  {c['participant_id']}  ({c['user_id']})")
        print(f"seeded {len(created)} dummy participants")
    elif args.command == "cleanup":
        counts = cleanup_dummies(
            resource,
            exchange_id=args.exchange_id,
            table_prefix=args.table_prefix,
        )
        print("cleanup counts:", counts)
    else:
        mark_dropped_out(
            resource,
            exchange_id=args.exchange_id,
            participant_id=args.participant_id,
            table_prefix=args.table_prefix,
        )
        print(f"marked {args.participant_id} dropped_out")
    return 0


if __name__ == "__main__":
    sys.exit(main())
