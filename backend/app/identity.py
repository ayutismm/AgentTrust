"""Ed25519 identity keys, RFC 8785 canonicalization, strict JSON parsing, and local key custody."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any

import rfc8785
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from app.config import load_contracts
from app.errors import AppError

SIGNATURE_PREFIX = load_contracts()["signature_prefix"].encode("utf-8")


def reject_floats(value: Any, path: str = "root") -> None:
    """Forbid floating-point numbers in canonical signed artifacts and evidence."""
    if isinstance(value, float):
        raise AppError(
            code="FLOAT_FORBIDDEN",
            message=f"Floating-point values are not permitted in signed payloads (at {path}).",
            status_code=400,
        )
    if isinstance(value, dict):
        for k, v in value.items():
            reject_floats(v, f"{path}.{k}")
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            reject_floats(item, f"{path}[{idx}]")


def parse_strict_json(raw_bytes: bytes) -> Any:
    """Parse JSON while rejecting duplicate object keys and floating-point values."""

    def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        obj: dict[str, Any] = {}
        for key, val in pairs:
            if key in obj:
                raise AppError(
                    code="DUPLICATE_JSON_KEY",
                    message=f"Duplicate JSON key '{key}' is rejected.",
                    status_code=400,
                )
            obj[key] = val
        return obj

    def _no_floats(num_str: str) -> Any:
        raise AppError(
            code="FLOAT_FORBIDDEN",
            message=f"Floating-point literal '{num_str}' is forbidden in signed envelopes.",
            status_code=400,
        )

    def _no_constants(const_str: str) -> Any:
        raise AppError(
            code="MALFORMED_ENVELOPE",
            message=f"Non-standard JSON constant '{const_str}' is forbidden.",
            status_code=400,
        )

    try:
        text = raw_bytes.decode("utf-8")
        return json.loads(
            text,
            object_pairs_hook=_no_duplicate_keys,
            parse_float=_no_floats,
            parse_constant=_no_constants,
        )
    except AppError:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AppError(
            code="MALFORMED_ENVELOPE",
            message=f"Invalid JSON encoding: {exc}",
            status_code=400,
        ) from exc


def canonical_json_bytes(obj: Any) -> bytes:
    """Serialize strictly using RFC 8785 (JCS) UTF-8 canonical bytes with floats forbidden."""
    reject_floats(obj)
    return rfc8785.dumps(obj)


def canonical_json_str(obj: Any) -> str:
    return canonical_json_bytes(obj).decode("utf-8")


def sha256_digest(data: Any) -> str:
    """Return lowercase SHA-256 hex digest of bytes or canonical RFC 8785 JSON object."""
    if isinstance(data, bytes):
        raw = data
    else:
        raw = canonical_json_bytes(data)
    return hashlib.sha256(raw).hexdigest()


def signing_bytes_for_envelope(envelope_without_signature: dict[str, Any]) -> bytes:
    """Build domain-separated UTF-8 signing bytes for an envelope (excluding signature)."""
    clean = {k: v for k, v in envelope_without_signature.items() if k != "signature"}
    return SIGNATURE_PREFIX + canonical_json_bytes(clean)


def generate_ed25519_keypair() -> tuple[Ed25519PrivateKey, str, str]:
    """Generate a fresh Ed25519 key pair; return (private_key, public_key_b64, full_fingerprint)."""
    priv = Ed25519PrivateKey.generate()
    pub_raw = priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    pub_b64 = base64.b64encode(pub_raw).decode("ascii")
    fp = compute_key_fingerprint(pub_b64)
    return priv, pub_b64, fp


def compute_key_fingerprint(public_key_b64: str) -> str:
    """Compute SHA-256 hex fingerprint over the raw 32-byte Ed25519 public key."""
    pub_raw = decode_public_key_bytes(public_key_b64)
    return hashlib.sha256(pub_raw).hexdigest()


def short_fingerprint(full_hex: str) -> str:
    if len(full_hex) <= 16:
        return f"sha256:{full_hex}"
    return f"sha256:{full_hex[:8]}...{full_hex[-8:]}"


def decode_public_key_bytes(public_key_b64: str) -> bytes:
    try:
        raw = base64.b64decode(public_key_b64.encode("ascii"), validate=True)
    except Exception as exc:
        raise AppError(
            code="MALFORMED_ENVELOPE",
            message="Public key is not valid base64.",
            status_code=400,
        ) from exc
    if len(raw) != 32:
        raise AppError(
            code="MALFORMED_ENVELOPE",
            message="Ed25519 public key must be exactly 32 raw bytes.",
            status_code=400,
        )
    return raw


def sign_bytes(private_key: Ed25519PrivateKey, data: bytes) -> str:
    sig = private_key.sign(data)
    return base64.b64encode(sig).decode("ascii")


def verify_signature(public_key_b64: str, data: bytes, signature_b64: str) -> bool:
    """Verify a base64-encoded Ed25519 signature; returns False on any malformed input or mismatch."""
    try:
        pub_raw = base64.b64decode(public_key_b64.encode("ascii"), validate=True)
        sig_raw = base64.b64decode(signature_b64.encode("ascii"), validate=True)
        if len(pub_raw) != 32 or len(sig_raw) != 64:
            return False
        pub = Ed25519PublicKey.from_public_bytes(pub_raw)
        pub.verify(sig_raw, data)
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


class KeyStore:
    """Restricted local filesystem store for agent private keys (outside DB and repo)."""

    def __init__(self, key_dir: Path) -> None:
        self.key_dir = Path(key_dir).resolve()

    def _ensure_dir(self) -> None:
        self.key_dir.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            try:
                os.chmod(self.key_dir, stat.S_IRWXU)
            except OSError:
                pass

    def _path_for(self, agent_id: str) -> Path:
        # Strict safe filename validation prevents path traversal.
        if not agent_id or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for ch in agent_id):
            raise ValueError("Invalid agent ID for keystore path.")
        return self.key_dir / f"{agent_id}.ed25519.pem"

    def save_private_key(self, agent_id: str, private_key: Ed25519PrivateKey) -> None:
        self._ensure_dir()
        path = self._path_for(agent_id)
        pem = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(pem)
        if os.name != "nt":
            try:
                os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)
            except OSError:
                pass
        tmp.replace(path)

    def has_private_key(self, agent_id: str) -> bool:
        try:
            return self._path_for(agent_id).is_file()
        except ValueError:
            return False

    def load_private_key(self, agent_id: str) -> Ed25519PrivateKey | None:
        path = self._path_for(agent_id)
        if not path.is_file():
            return None
        pem = path.read_bytes()
        key = serialization.load_pem_private_key(pem, password=None)
        if not isinstance(key, Ed25519PrivateKey):
            return None
        return key

    def delete_private_key(self, agent_id: str) -> bool:
        """Delete only when cleaning up a newly created orphan key after a failed registration."""
        path = self._path_for(agent_id)
        if path.is_file():
            path.unlink()
            return True
        return False

    def public_key_b64_from_disk(self, agent_id: str) -> str | None:
        priv = self.load_private_key(agent_id)
        if priv is None:
            return None
        pub_raw = priv.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        return base64.b64encode(pub_raw).decode("ascii")
