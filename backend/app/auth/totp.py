from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import struct
import time
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken

from ..downloads.errors import BrokerError

TOTP_ISSUER = "Eco Plan Tool"
TOTP_DISPLAY_NAME = "Authenticator app"
TOTP_ALGORITHM = "SHA1"
TOTP_DIGITS = 6
TOTP_PERIOD_SECONDS = 30
_SIX_DIGIT_RE = re.compile(r"^\d{6}$")


def generate_totp_secret() -> str:
    """Generate a 160-bit Base32 secret (32 characters, no padding)."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def normalize_totp_code(code: str) -> str:
    return re.sub(r"\s+", "", code or "")


def is_six_digit_totp_code(code: str) -> bool:
    return bool(_SIX_DIGIT_RE.match(normalize_totp_code(code)))


def totp_account_label(account_name: str, issuer: str = TOTP_ISSUER) -> str:
    trimmed = account_name.strip()
    if not trimmed or trimmed == issuer or trimmed.startswith(f"{issuer} ("):
        return trimmed or issuer
    return f"{issuer} ({trimmed})"


def build_otpauth_uri(
    *,
    account_name: str,
    secret_key: str,
    issuer: str = TOTP_ISSUER,
    algorithm: str = TOTP_ALGORITHM,
    digits: int = TOTP_DIGITS,
    period_seconds: int = TOTP_PERIOD_SECONDS,
) -> str:
    """Build Duo-compatible otpauth://totp URI matching frontend buildTotpOtpauthUri."""
    clean_issuer = issuer.strip() or TOTP_ISSUER
    clean_account = account_name.strip() or "unknownuser"
    label = totp_account_label(clean_account, clean_issuer)
    query = "&".join(
        f"{quote(k, safe='')}={quote(v, safe='')}"
        for k, v in (
            ("secret", secret_key),
            ("issuer", clean_issuer),
            ("algorithm", algorithm.upper()),
            ("digits", str(digits)),
            ("period", str(period_seconds)),
        )
    )
    return f"otpauth://totp/{quote(label, safe='')}?{query}"


def _decode_base32_secret(secret_key: str) -> bytes:
    cleaned = re.sub(r"\s+", "", secret_key).upper()
    padding = "=" * ((8 - len(cleaned) % 8) % 8)
    return base64.b32decode(cleaned + padding, casefold=True)


def compute_totp(
    secret_key: str,
    *,
    time_step: int,
    digits: int = TOTP_DIGITS,
    algorithm: str = TOTP_ALGORITHM,
) -> str:
    digest_name = algorithm.lower()
    if digest_name not in {"sha1", "sha256", "sha512"}:
        raise ValueError(f"Unsupported TOTP algorithm: {algorithm}")
    key = _decode_base32_secret(secret_key)
    counter = struct.pack(">Q", time_step)
    mac = hmac.new(key, counter, getattr(hashlib, digest_name)).digest()
    offset = mac[-1] & 0x0F
    binary = (
        ((mac[offset] & 0x7F) << 24)
        | ((mac[offset + 1] & 0xFF) << 16)
        | ((mac[offset + 2] & 0xFF) << 8)
        | (mac[offset + 3] & 0xFF)
    )
    otp = binary % (10**digits)
    return str(otp).zfill(digits)


def verify_totp_code(
    secret_key: str,
    code: str,
    *,
    now: float | None = None,
    period_seconds: int = TOTP_PERIOD_SECONDS,
    digits: int = TOTP_DIGITS,
    algorithm: str = TOTP_ALGORITHM,
    window: int = 1,
) -> int | None:
    """Return the matched time_step if valid within +/- window steps, else None."""
    normalized = normalize_totp_code(code)
    if not is_six_digit_totp_code(normalized):
        return None
    timestamp = time.time() if now is None else float(now)
    current_step = int(timestamp // period_seconds)
    matched_step: int | None = None
    for delta in range(-window, window + 1):
        step = current_step + delta
        if step < 0:
            continue
        expected = compute_totp(
            secret_key,
            time_step=step,
            digits=digits,
            algorithm=algorithm,
        )
        if hmac.compare_digest(normalized, expected) and matched_step is None:
            matched_step = step
    return matched_step


def _fernet_from_key(encryption_key: str) -> Fernet:
    try:
        return Fernet(encryption_key.encode("utf-8"))
    except Exception as exc:
        raise BrokerError(
            503,
            "auth_not_configured",
            "MFA encryption key is invalid or not configured.",
        ) from exc


def encrypt_totp_secret(secret_key: str, encryption_key: str) -> str:
    fernet = _fernet_from_key(encryption_key)
    return fernet.encrypt(secret_key.encode("utf-8")).decode("ascii")


def decrypt_totp_secret(ciphertext: str, encryption_key: str) -> str:
    fernet = _fernet_from_key(encryption_key)
    try:
        return fernet.decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise BrokerError(
            500,
            "mfa_secret_unreadable",
            "The stored authenticator secret could not be decrypted.",
        ) from exc
