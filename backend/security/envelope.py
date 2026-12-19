"""KMS envelope encryption for assignment and proposal payloads.

Design (approved Phase 6A/6B):

- One KMS data key per assignment *generation*, one per recovery
  *proposal* — separate scopes, separate KMS encryption contexts, so
  key material can never cross-decrypt.
- Each record is independently encrypted with AES-256-GCM using a
  unique random 96-bit nonce and AAD binding the record identity
  (exchange + generation + giver, or exchange + proposal).
- KMS encryption contexts contain only non-sensitive metadata
  (``exchange_id``, ``generation`` / ``proposal_id``) — never
  participant IDs or mapping data.
- Persisted metadata schema (per encrypted item)::

      {
        "v": 1,                          # format version
        "alg": "AES-256-GCM",
        "scope": "assignment" | "proposal",
        "exchange_id": "...",
        "generation": 2,                # assignments only
        "proposal_id": "r0001",         # proposals only
        "nonce": "<base64>",            # 12-byte random nonce
        "ciphertext": "<base64>",       # AES-GCM ciphertext+tag
        "dek": "<base64>",              # KMS-encrypted data key
        "kms_key_id": "<key id/arn>"
      }

Plaintext DEKs are cached in memory (bounded) for the lifetime of the
cipher instance — standard envelope practice inside a Lambda
execution environment. They are never written to DynamoDB or logs.
"""

from __future__ import annotations

import base64
import json
import os
from typing import Any

from botocore.exceptions import ClientError
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ALG = "AES-256-GCM"
VERSION = 1
_NONCE_LEN = 12  # 96-bit GCM nonce
_DEK_LEN = 32  # AES-256
_MAX_DEK_CACHE = 256

_SCOPE_ASSIGNMENT = "assignment"
_SCOPE_PROPOSAL = "proposal"


class EncryptionError(Exception):
    """KMS or cryptographic failure while sealing data."""


class DecryptionError(Exception):
    """KMS, metadata or authentication failure while opening data.

    Always fails closed — callers must not return partial or
    plaintext-fallback data.
"""


def _b64e(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _b64d(value: Any) -> bytes:
    if not isinstance(value, str):
        raise DecryptionError("encryption metadata is malformed")
    try:
        return base64.b64decode(value, validate=True)
    except Exception as exc:
        raise DecryptionError("encryption metadata is malformed") from exc


def _dumps(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()


def _loads(raw: bytes) -> dict[str, Any]:
    try:
        value = json.loads(raw)
    except Exception as exc:
        raise DecryptionError("decrypted payload is not valid JSON") from exc
    if not isinstance(value, dict):
        raise DecryptionError("decrypted payload is not an object")
    return value


def _aad(*parts: object) -> bytes:
    return ":".join(str(p) for p in parts).encode("utf-8")


class EnvelopeCipher:
    """KMS-backed envelope cipher for assignment generations and
    recovery proposals.

    ``kms_client`` is a boto3 KMS client; ``key_id`` is the KMS key
    (id, ARN or alias) used for all data keys.
    """

    def __init__(self, kms_client: Any, *, key_id: str) -> None:
        if not key_id:
            raise ValueError("key_id is required")
        self._kms = kms_client
        self._key_id = key_id
        # (exchange_id, generation) -> (plaintext_dek, encrypted_dek, key_id)
        self._gen_keys: dict[tuple[str, int], tuple[bytes, bytes, str]] = {}
        # encrypted_dek blob -> plaintext DEK (bounded cache)
        self._dek_cache: dict[bytes, bytes] = {}
        self._max_gen_keys = 512

    # -- KMS data-key management -------------------------------------------

    def _generate_dek(
        self, context: dict[str, str]
    ) -> tuple[bytes, bytes, str]:
        try:
            response = self._kms.generate_data_key(
                KeyId=self._key_id,
                KeySpec="AES_256",
                EncryptionContext=context,
            )
        except ClientError as exc:
            raise EncryptionError("KMS GenerateDataKey failed") from exc
        plaintext = response.get("Plaintext")
        blob = response.get("CiphertextBlob")
        if not plaintext or not blob:
            raise EncryptionError("KMS returned incomplete data key")
        return plaintext, blob, str(response.get("KeyId", self._key_id))

    def _decrypt_dek(self, blob: bytes, context: dict[str, str]) -> bytes:
        cached = self._dek_cache.get(blob)
        if cached is not None:
            return cached
        try:
            response = self._kms.decrypt(
                CiphertextBlob=blob, EncryptionContext=context
            )
        except ClientError as exc:
            raise DecryptionError("KMS Decrypt failed") from exc
        dek = response.get("Plaintext")
        if not dek or len(dek) != _DEK_LEN:
            raise DecryptionError("KMS returned invalid data key")
        if len(self._dek_cache) >= _MAX_DEK_CACHE:
            self._dek_cache.clear()
        self._dek_cache[blob] = dek
        return dek

    def _assignment_dek(
        self, exchange_id: str, generation: int
    ) -> tuple[bytes, bytes, str]:
        """One DEK per (exchange, generation), generated once and cached
        for the cipher instance's lifetime."""
        cache_key = (exchange_id, generation)
        cached = self._gen_keys.get(cache_key)
        if cached is not None:
            return cached
        context = {
            "exchange_id": exchange_id,
            "generation": str(generation),
        }
        key = self._generate_dek(context)
        if len(self._gen_keys) >= self._max_gen_keys:
            self._gen_keys.clear()
        self._gen_keys[cache_key] = key
        return key

    # -- record encryption ----------------------------------------------------

    def _seal(
        self,
        *,
        scope: str,
        exchange_id: str,
        payload: dict[str, Any],
        aad: bytes,
        dek: bytes,
        dek_blob: bytes,
        key_id: str,
        extra: dict[str, Any],
    ) -> dict[str, Any]:
        nonce = os.urandom(_NONCE_LEN)
        try:
            ciphertext = AESGCM(dek).encrypt(nonce, _dumps(payload), aad)
        except Exception as exc:
            raise EncryptionError("record encryption failed") from exc
        meta: dict[str, Any] = {
            "v": VERSION,
            "alg": ALG,
            "scope": scope,
            "exchange_id": exchange_id,
            "nonce": _b64e(nonce),
            "ciphertext": _b64e(ciphertext),
            "dek": _b64e(dek_blob),
            "kms_key_id": key_id,
        }
        meta.update(extra)
        return meta

    def encrypt_assignment(
        self,
        *,
        exchange_id: str,
        generation: int,
        giver_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Encrypt one assignment record under the generation DEK."""
        dek, dek_blob, key_id = self._assignment_dek(exchange_id, generation)
        return self._seal(
            scope=_SCOPE_ASSIGNMENT,
            exchange_id=exchange_id,
            payload=payload,
            aad=_aad("assignment", exchange_id, generation, giver_id),
            dek=dek,
            dek_blob=dek_blob,
            key_id=key_id,
            extra={"generation": generation},
        )

    def decrypt_assignment(
        self,
        *,
        exchange_id: str,
        generation: int,
        giver_id: str,
        meta: dict[str, Any],
    ) -> dict[str, Any]:
        """Decrypt one assignment record. Fails closed on any metadata,
        identity, KMS or authentication mismatch."""
        self._check_meta(
            meta,
            scope=_SCOPE_ASSIGNMENT,
            exchange_id=exchange_id,
            extra_check={"generation": generation},
        )
        context = {
            "exchange_id": exchange_id,
            "generation": str(generation),
        }
        dek = self._decrypt_dek(_b64d(meta.get("dek")), context)
        return self._open(
            meta,
            aad=_aad("assignment", exchange_id, generation, giver_id),
            dek=dek,
        )

    def encrypt_proposal(
        self,
        *,
        exchange_id: str,
        proposal_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Encrypt a proposal's sensitive plan payload under a
        proposal-scoped DEK (never an assignment generation key)."""
        context = {"exchange_id": exchange_id, "proposal_id": proposal_id}
        dek, dek_blob, key_id = self._generate_dek(context)
        return self._seal(
            scope=_SCOPE_PROPOSAL,
            exchange_id=exchange_id,
            payload=payload,
            aad=_aad("proposal", exchange_id, proposal_id),
            dek=dek,
            dek_blob=dek_blob,
            key_id=key_id,
            extra={"proposal_id": proposal_id},
        )

    def decrypt_proposal(
        self,
        *,
        exchange_id: str,
        proposal_id: str,
        meta: dict[str, Any],
    ) -> dict[str, Any]:
        self._check_meta(
            meta,
            scope=_SCOPE_PROPOSAL,
            exchange_id=exchange_id,
            extra_check={"proposal_id": proposal_id},
        )
        context = {"exchange_id": exchange_id, "proposal_id": proposal_id}
        dek = self._decrypt_dek(_b64d(meta.get("dek")), context)
        return self._open(
            meta,
            aad=_aad("proposal", exchange_id, proposal_id),
            dek=dek,
        )

    # -- internals -------------------------------------------------------------

    @staticmethod
    def _check_meta(
        meta: Any,
        *,
        scope: str,
        exchange_id: str,
        extra_check: dict[str, Any] | None = None,
    ) -> None:
        if not isinstance(meta, dict):
            raise DecryptionError("encryption metadata is missing")
        if meta.get("v") != VERSION or meta.get("alg") != ALG:
            raise DecryptionError("unsupported encryption format version")
        if meta.get("scope") != scope:
            raise DecryptionError("encryption scope mismatch")
        if meta.get("exchange_id") != exchange_id:
            raise DecryptionError("encryption identity mismatch")
        for key, expected in (extra_check or {}).items():
            if meta.get(key) != expected:
                raise DecryptionError("encryption identity mismatch")
        for required in ("nonce", "ciphertext", "dek", "kms_key_id"):
            if required not in meta:
                raise DecryptionError("encryption metadata is incomplete")

    @staticmethod
    def _open(meta: dict[str, Any], *, aad: bytes, dek: bytes) -> dict[str, Any]:
        nonce = _b64d(meta.get("nonce"))
        ciphertext = _b64d(meta.get("ciphertext"))
        if len(nonce) != _NONCE_LEN:
            raise DecryptionError("encryption metadata is malformed")
        try:
            plaintext = AESGCM(dek).decrypt(nonce, ciphertext, aad)
        except (InvalidTag, ValueError) as exc:
            raise DecryptionError(
                "record authentication failed (tampered or wrong identity)"
            ) from exc
        return _loads(plaintext)
