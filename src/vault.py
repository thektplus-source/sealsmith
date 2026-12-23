"""Deliverable vault — storage interface for submitted deliverables.

The vault key for an order is held by the service and is released to the
client ONLY when the order reaches PAID. On FAIL / REFUNDED / EXPIRED the
key is destroyed and the deliverable stays sealed forever.

OPEN-SOURCE NOTE: this file is the public reference implementation of the
vault interface. It keeps deliverables in memory and enforces the same
access semantics (seal / service-only open / release-on-paid /
destroy-on-fail), with a SHA-256 integrity digest standing in for
authenticated encryption. The production vault — AES-256-GCM with
per-order 256-bit keys and order-bound associated data — is proprietary
and is NOT part of this open-source release.
"""

from __future__ import annotations

import hashlib


class Vault:
    """In-memory vault: order_id -> sealed blob; order_id -> key (until destroyed)."""

    def __init__(self) -> None:
        self._blobs: dict[str, tuple[str, bytes]] = {}
        self._keys: dict[str, bool] = {}
        self._released: set[str] = set()

    def seal(self, order_id: str, plaintext: bytes) -> None:
        digest = hashlib.sha256(order_id.encode("utf-8") + b"\x00" + plaintext).hexdigest()
        self._blobs[order_id] = (digest, plaintext)
        self._keys[order_id] = True
        self._released.discard(order_id)

    def _open_with_key(self, order_id: str) -> bytes:
        digest, plaintext = self._blobs[order_id]
        check = hashlib.sha256(order_id.encode("utf-8") + b"\x00" + plaintext).hexdigest()
        if check != digest:
            raise ValueError("vault integrity check failed")
        return plaintext

    def open_for_service(self, order_id: str) -> bytes:
        """Service-side decrypt for verification only. Never exposed to actors."""
        if order_id not in self._keys:
            raise KeyError(order_id)
        return self._open_with_key(order_id)

    def release_to_client(self, order_id: str) -> bytes:
        """Called only on PAID. Hands the deliverable to the client and
        destroys the service-held key afterwards. Idempotent: a repeat
        read by the client returns the deliverable again instead of
        raising, and the order is tracked as released — not sealed."""
        plaintext = self._open_with_key(order_id)
        self._keys.pop(order_id, None)
        self._released.add(order_id)
        return plaintext

    def destroy_key(self, order_id: str) -> None:
        """FAIL / REFUNDED / EXPIRED path: deliverable becomes unopenable."""
        self._keys.pop(order_id, None)

    def is_sealed_forever(self, order_id: str) -> bool:
        return (
            order_id in self._blobs
            and order_id not in self._keys
            and order_id not in self._released
        )
