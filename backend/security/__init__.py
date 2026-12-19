"""Envelope encryption for SantaProof sensitive payloads.

KMS-managed data keys (per assignment generation, per recovery
proposal) wrap AES-256-GCM record encryption. Plaintext DEKs exist
only in memory for the lifetime of this object — never persisted,
never logged. All cryptographic operations use the ``cryptography``
library and AWS KMS via boto3; no custom algorithms.
"""

from .envelope import (
    ALG,
    VERSION,
    DecryptionError,
    EncryptionError,
    EnvelopeCipher,
)

__all__ = [
    "ALG",
    "VERSION",
    "DecryptionError",
    "EncryptionError",
    "EnvelopeCipher",
]
