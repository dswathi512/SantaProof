"""Optional email delivery for in-app notifications.

Email is a SECONDARY channel: in-app notifications are always the
primary record. ``SesEmailSender`` is only constructed when
``SANTAPROOF_EMAIL_FROM`` is configured (a verified SES identity);
without it, ``from_env`` returns ``None`` and callers skip email
entirely — in-app delivery is unaffected.

Delivery is best-effort by contract: ``send`` may raise, and callers
must treat email failures as non-fatal. A failed email never rolls
back an activated draw or blocks in-app notifications.
"""

from __future__ import annotations

import os
from typing import Any, Protocol

FROM_ENV_VAR = "SANTAPROOF_EMAIL_FROM"


class EmailSender(Protocol):
    """Minimal send contract — one message per call."""

    def send(self, *, to: str, subject: str, body: str) -> None: ...


class SesEmailSender:
    """Amazon SES v2 sender. The boto3 client is created lazily so
    importing this module never requires AWS credentials."""

    def __init__(
        self,
        *,
        from_address: str,
        region_name: str | None = None,
        client: Any | None = None,
    ) -> None:
        self._from = from_address
        self._region = region_name
        self._client = client

    @classmethod
    def from_env(cls) -> SesEmailSender | None:
        """Build a sender only when ``SANTAPROOF_EMAIL_FROM`` is set.

        Returns ``None`` when email is not configured — the app then
        delivers in-app notifications only.
        """
        sender = os.environ.get(FROM_ENV_VAR, "").strip()
        if not sender:
            return None
        return cls(
            from_address=sender,
            region_name=os.environ.get("AWS_REGION") or None,
        )

    def _ses(self) -> Any:
        if self._client is None:
            import boto3  # lazy: only needed when email is enabled

            kwargs = {"service_name": "sesv2"}
            if self._region:
                kwargs["region_name"] = self._region
            self._client = boto3.client(**kwargs)
        return self._client

    def send(self, *, to: str, subject: str, body: str) -> None:
        self._ses().send_email(
            FromEmailAddress=self._from,
            Destination={"ToAddresses": [to]},
            Content={
                "Simple": {
                    "Subject": {"Data": subject, "Charset": "UTF-8"},
                    "Body": {
                        "Text": {"Data": body, "Charset": "UTF-8"}
                    },
                }
            },
        )
