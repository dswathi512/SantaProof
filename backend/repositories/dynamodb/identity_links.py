"""DynamoDB IdentityLinkRepository.

Table ``IdentityLinks``: single HASH key ``link_key`` holding two
directional records per link:

- ``SUB#{cognito_sub}``  -> the internal ``user_id``
- ``USER#{user_id}``    -> the Cognito ``sub``

Both records are written in ONE ``TransactWriteItems`` call with
``attribute_not_exists`` conditions, so subject and user uniqueness
are enforced atomically — no partial links, no silent relinking.

``provision`` extends the same transaction to the ``Users`` table
(User item + both link items = 3 actions), making user+link creation
atomic: an orphaned user or dangling link is impossible.

Reads use ``ConsistentRead`` — identity correctness is not something
to serve eventually-consistently. No Scan anywhere.
"""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError

from models import IdentityLink, User

from ..errors import ConsistencyError, DuplicateError, NotFoundError
from ..interfaces import IdentityLinkRepository
from ._serde import conditional_check_failed, encode

_SUB_PREFIX = "SUB#"
_USER_PREFIX = "USER#"


def _subject_key(subject: str) -> str:
    return f"{_SUB_PREFIX}{subject}"


def _user_key(user_id: str) -> str:
    return f"{_USER_PREFIX}{user_id}"


class DynamoIdentityLinkRepository(IdentityLinkRepository):
    def __init__(self, link_table: Any, user_table: Any) -> None:
        self._links = link_table
        self._users = user_table
        self._client = link_table.meta.client

    # -- reads ---------------------------------------------------------------

    def get_by_subject(self, subject: str) -> IdentityLink:
        item = self._get(_subject_key(subject))
        if item is None:
            raise NotFoundError(f"no identity link for subject {subject!r}")
        return self._link_from_item(item)

    def get_for_user(self, user_id: str) -> IdentityLink:
        item = self._get(_user_key(user_id))
        if item is None:
            raise NotFoundError(f"no identity link for user {user_id!r}")
        return self._link_from_item(item)

    def _get(self, link_key: str) -> dict[str, Any] | None:
        response = self._links.get_item(
            Key={"link_key": link_key}, ConsistentRead=True
        )
        return response.get("Item")

    # -- writes ---------------------------------------------------------------

    def add(self, link: IdentityLink) -> None:
        if not isinstance(link, IdentityLink):
            raise TypeError(
                f"link must be an IdentityLink instance, got {type(link).__name__}"
            )
        try:
            self._client.transact_write_items(
                TransactItems=[
                    self._put_link(link, _subject_key(link.subject)),
                    self._put_link(link, _user_key(link.user_id)),
                ]
            )
        except ClientError as exc:
            self._raise_link_error(exc, link)

    def provision(self, user: User, link: IdentityLink) -> None:
        if not isinstance(user, User):
            raise TypeError(
                f"user must be a User instance, got {type(user).__name__}"
            )
        if not isinstance(link, IdentityLink):
            raise TypeError(
                f"link must be an IdentityLink instance, got {type(link).__name__}"
            )
        if link.user_id != user.user_id:
            raise ValueError("link.user_id must match user.user_id")
        user_item = encode(user.to_dict())
        try:
            self._client.transact_write_items(
                TransactItems=[
                    {
                        "Put": {
                            "TableName": self._users.name,
                            "Item": user_item,
                            "ConditionExpression": (
                                "attribute_not_exists(user_id)"
                            ),
                        }
                    },
                    self._put_link(link, _subject_key(link.subject)),
                    self._put_link(link, _user_key(link.user_id)),
                ]
            )
        except ClientError as exc:
            self._raise_provision_error(exc, user, link)

    # -- transaction construction ----------------------------------------------

    def _put_link(
        self, link: IdentityLink, link_key: str
    ) -> dict[str, Any]:
        item = encode(
            {
                "link_key": link_key,
                "link_kind": "subject" if link_key.startswith(_SUB_PREFIX) else "user",
                "subject": link.subject,
                "user_id": link.user_id,
            }
        )
        return {
            "Put": {
                "TableName": self._links.name,
                "Item": item,
                "ConditionExpression": "attribute_not_exists(link_key)",
            }
        }

    # -- error mapping -----------------------------------------------------------

    def _raise_link_error(self, exc: ClientError, link: IdentityLink) -> None:
        if not conditional_check_failed(exc):
            raise exc
        # Diagnose which directional record already exists.
        if self._get(_subject_key(link.subject)) is not None:
            raise DuplicateError(
                f"identity link already exists: {link.subject!r}"
            ) from exc
        if self._get(_user_key(link.user_id)) is not None:
            raise ConsistencyError(
                f"user {link.user_id!r} is already linked to a different "
                "Cognito subject"
            ) from exc
        raise ConsistencyError(
            f"cannot create identity link for subject {link.subject!r}"
        ) from exc

    def _raise_provision_error(
        self, exc: ClientError, user: User, link: IdentityLink
    ) -> None:
        if not conditional_check_failed(exc):
            raise exc
        # Idempotent retry: user + both link directions already exist
        # consistently -> the provisioning already succeeded.
        sub_link = self._get(_subject_key(link.subject))
        user_link = self._get(_user_key(link.user_id))
        user_exists = self._user_exists(user.user_id)
        if (
            sub_link is not None
            and user_link is not None
            and user_exists
            and self._link_from_item(sub_link) == link
            and self._link_from_item(user_link) == link
        ):
            return
        if sub_link is not None:
            raise ConsistencyError(
                f"cannot provision identity for subject {link.subject!r}: "
                "subject is already linked"
            ) from exc
        if user_link is not None or user_exists:
            raise ConsistencyError(
                f"cannot provision user {user.user_id!r}: conflicting "
                "existing state"
            ) from exc
        raise ConsistencyError(
            f"cannot provision identity for subject {link.subject!r}"
        ) from exc

    def _user_exists(self, user_id: str) -> bool:
        response = self._users.get_item(
            Key={"user_id": user_id},
            ProjectionExpression="user_id",
            ConsistentRead=True,
        )
        return "Item" in response

    # -- helpers ------------------------------------------------------------------

    @staticmethod
    def _link_from_item(item: dict[str, Any]) -> IdentityLink:
        return IdentityLink(
            subject=item["subject"], user_id=item["user_id"]
        )
