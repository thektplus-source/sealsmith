"""Issuer signing for verdict receipts — ECDSA over NIST P-256 with
RFC 6979 deterministic nonces, implemented on the Python standard
library only (no third-party crypto dependency, matching the rest of
this repository).

Why signatures: a receipt is only evidence if a third party can check
*who issued it* and that it was not altered after issuance. A hash
chain alone proves internal consistency — anyone can rebuild a
self-consistent chain. A signature under a published issuer key cannot
be rebuilt by anyone who does not hold the private key.

Key custody: the private key NEVER ships in this repository. It lives
service-side (loaded from a path the operator configures); this tree
carries only the issuer public key (keys/issuer-public.json) and the
verification code, so anyone can verify a receipt offline without
asking the issuer anything.

Deterministic nonces (RFC 6979) remove the catastrophic nonce-reuse /
bad-RNG failure mode of textbook ECDSA: the same key signing the same
message always produces the same signature, and no randomness is
consumed at signing time. Signatures are emitted in low-S form.
"""

from __future__ import annotations

import hashlib
import hmac as _hmac
import json
import os
import secrets

# -- NIST P-256 (secp256r1) domain parameters ------------------------------
_P = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
_A = _P - 3
_B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
_GX = 0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296
_GY = 0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5
_N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
_G = (_GX, _GY)

ALG = "ECDSA-P256-SHA256"


# -- curve arithmetic (affine coordinates; signing/verification volume
#    here is a handful of operations per verdict, so clarity wins) ------
def _inv(x: int, m: int) -> int:
    return pow(x % m, -1, m)


def _point_add(p1, p2):
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1 = p1
    x2, y2 = p2
    if x1 == x2 and (y1 + y2) % _P == 0:
        return None
    if p1 == p2:
        slope = (3 * x1 * x1 + _A) * _inv(2 * y1, _P) % _P
    else:
        slope = (y2 - y1) * _inv(x2 - x1, _P) % _P
    x3 = (slope * slope - x1 - x2) % _P
    y3 = (slope * (x1 - x3) - y1) % _P
    return (x3, y3)


def _scalar_mult(k: int, point):
    result = None
    addend = point
    while k:
        if k & 1:
            result = _point_add(result, addend)
        addend = _point_add(addend, addend)
        k >>= 1
    return result


def _is_on_curve(point) -> bool:
    if point is None:
        return False
    x, y = point
    return (
        0 <= x < _P
        and 0 <= y < _P
        and (y * y - (x * x * x + _A * x + _B)) % _P == 0
    )


# -- key encoding ----------------------------------------------------------
def public_key_bytes(point) -> bytes:
    """Uncompressed point encoding: 0x04 || X(32) || Y(32)."""
    x, y = point
    return b"\x04" + x.to_bytes(32, "big") + y.to_bytes(32, "big")


def parse_public_key(data: bytes):
    if len(data) != 65 or data[0] != 0x04:
        raise ValueError("public key must be a 65-byte uncompressed P-256 point")
    point = (int.from_bytes(data[1:33], "big"), int.from_bytes(data[33:65], "big"))
    if not _is_on_curve(point):
        raise ValueError("public key point is not on P-256")
    return point


def key_id_for(point) -> str:
    """Short fingerprint identifying one issuer key: first 16 hex chars
    of the SHA-256 of the uncompressed public key encoding."""
    return hashlib.sha256(public_key_bytes(point)).hexdigest()[:16]


# -- RFC 6979 deterministic nonce ------------------------------------------
def _rfc6979_nonce(priv: int, msg_hash: bytes) -> int:
    bx = priv.to_bytes(32, "big")
    bh = (int.from_bytes(msg_hash, "big") % _N).to_bytes(32, "big")
    v = b"\x01" * 32
    k = b"\x00" * 32
    k = _hmac.new(k, v + b"\x00" + bx + bh, hashlib.sha256).digest()
    v = _hmac.new(k, v, hashlib.sha256).digest()
    k = _hmac.new(k, v + b"\x01" + bx + bh, hashlib.sha256).digest()
    v = _hmac.new(k, v, hashlib.sha256).digest()
    while True:
        v = _hmac.new(k, v, hashlib.sha256).digest()
        candidate = int.from_bytes(v, "big")
        if 1 <= candidate < _N:
            return candidate
        k = _hmac.new(k, v + b"\x00", hashlib.sha256).digest()
        v = _hmac.new(k, v, hashlib.sha256).digest()


# -- sign / verify -----------------------------------------------------------
def sign(private_key: int, message: bytes) -> bytes:
    """Sign `message` (hashed with SHA-256). Returns r||s, 64 bytes,
    with s normalised to the lower half of the group order."""
    if not 1 <= private_key < _N:
        raise ValueError("private key out of range")
    digest = hashlib.sha256(message).digest()
    z = int.from_bytes(digest, "big")
    nonce = _rfc6979_nonce(private_key, digest)
    point = _scalar_mult(nonce, _G)
    r = point[0] % _N
    s = (_inv(nonce, _N) * (z + r * private_key)) % _N
    if s > _N // 2:
        s = _N - s
    return r.to_bytes(32, "big") + s.to_bytes(32, "big")


def verify(public_point, message: bytes, signature: bytes) -> bool:
    """True iff `signature` (r||s, 64 bytes) is a valid ECDSA P-256
    signature of `message` under `public_point`. Never raises on a
    malformed signature — it simply does not verify."""
    if len(signature) != 64 or not _is_on_curve(public_point):
        return False
    r = int.from_bytes(signature[:32], "big")
    s = int.from_bytes(signature[32:], "big")
    if not (1 <= r < _N and 1 <= s < _N):
        return False
    z = int.from_bytes(hashlib.sha256(message).digest(), "big")
    w = _inv(s, _N)
    point = _point_add(
        _scalar_mult((z * w) % _N, _G),
        _scalar_mult((r * w) % _N, public_point),
    )
    if point is None:
        return False
    return point[0] % _N == r


# -- keypair custody ---------------------------------------------------------
class Keypair:
    """An issuer signing key. The private half is loaded from — or
    created at — a service-side path and must never enter this
    repository (the file is written with 0600 permissions)."""

    def __init__(self, private_key: int) -> None:
        if not 1 <= private_key < _N:
            raise ValueError("private key out of range")
        self._private = private_key
        self.public_point = _scalar_mult(private_key, _G)
        self.key_id = key_id_for(self.public_point)

    # signing interface used by the receipt issuer
    def sign(self, message: bytes) -> bytes:
        return sign(self._private, message)

    def public_dict(self) -> dict:
        return {
            "alg": ALG,
            "key_id": self.key_id,
            "public_key": public_key_bytes(self.public_point).hex(),
            "curve": "P-256",
        }

    @classmethod
    def generate(cls) -> "Keypair":
        return cls(secrets.randbelow(_N - 1) + 1)

    @classmethod
    def load(cls, path: str) -> "Keypair":
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if data.get("alg") != ALG:
            raise ValueError(f"{path}: not a {ALG} key file")
        return cls(int(data["private_key"], 16))

    @classmethod
    def create_at(cls, path: str) -> "Keypair":
        """Generate a fresh keypair and write the private key file with
        owner-only permissions. Refuses to overwrite an existing file —
        silently replacing an issuer key would orphan every receipt the
        old key ever signed."""
        if os.path.exists(path):
            raise FileExistsError(f"{path}: key file already exists; refusing to overwrite")
        keypair = cls.generate()
        directory = os.path.dirname(os.path.abspath(path))
        os.makedirs(directory, exist_ok=True)
        payload = {
            "alg": ALG,
            "key_id": keypair.key_id,
            "private_key": format(keypair._private, "064x"),
            "public_key": public_key_bytes(keypair.public_point).hex(),
        }
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2)
                fh.write("\n")
        except BaseException:
            try:
                os.unlink(path)
            except OSError:
                pass
            raise
        return keypair

    @classmethod
    def load_or_create(cls, path: str) -> "Keypair":
        if os.path.exists(path):
            return cls.load(path)
        return cls.create_at(path)


def load_public_key(path: str):
    """Load an issuer public key file (keys/issuer-public.json shape)
    and return (point, key_id)."""
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if data.get("alg") != ALG:
        raise ValueError(f"{path}: not a {ALG} public key file")
    point = parse_public_key(bytes.fromhex(data["public_key"]))
    if key_id_for(point) != data.get("key_id"):
        raise ValueError(f"{path}: key_id does not match the public key")
    return point, data["key_id"]
