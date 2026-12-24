"""Encryption and keyed hashing of PII (LLD README section 5)."""

import base64
import binascii
import hashlib
import hmac
import os
import re
import unicodedata
from typing import ClassVar

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pydantic import SecretStr

from app.core.errors import AppError, ConfigError

_VERSION = b"\x01"
_NONCE_BYTES = 12
_TAG_BYTES = 16


class CryptoError(AppError):
    code: ClassVar[str] = "CRYPTO_ERROR"


def _derive(master: bytes, info: bytes) -> bytes:
    return HKDF(algorithm=SHA256(), length=32, salt=None, info=info).derive(master)


class Crypto:
    def __init__(self, master_key: SecretStr) -> None:
        try:
            master = base64.b64decode(master_key.get_secret_value(), validate=True)
        except (binascii.Error, ValueError):
            raise ConfigError("PII_ENCRYPTION_KEY must be base64 of 32 bytes") from None
        if len(master) != 32:
            raise ConfigError("PII_ENCRYPTION_KEY must be base64 of 32 bytes")
        self._aead = AESGCM(_derive(master, b"pii-enc-v1"))
        self._hash_key = _derive(master, b"lookup-hash-v1")

    def seal(self, plaintext: str) -> bytes:
        """``0x01 | nonce(12) | AES-256-GCM ciphertext and tag``."""
        nonce = os.urandom(_NONCE_BYTES)
        return _VERSION + nonce + self._aead.encrypt(nonce, plaintext.encode(), None)

    def open(self, blob: bytes) -> str:
        if len(blob) < 1 + _NONCE_BYTES + _TAG_BYTES or blob[:1] != _VERSION:
            raise CryptoError("unreadable ciphertext")
        nonce, body = blob[1 : 1 + _NONCE_BYTES], blob[1 + _NONCE_BYTES :]
        try:
            return self._aead.decrypt(nonce, body, None).decode()
        except (InvalidTag, UnicodeDecodeError):
            raise CryptoError("unreadable ciphertext") from None

    def lookup_hash(self, value: str) -> bytes:
        """HMAC-SHA256 of the value as given. For phone numbers use :meth:`phone_hash`."""
        return hmac.new(self._hash_key, value.encode(), hashlib.sha256).digest()

    def phone_hash(self, phone: str) -> bytes:
        return self.lookup_hash(normalise_phone(phone))


def normalise_phone(phone: str) -> str:
    """An Indian mobile number as ``91`` followed by its 10 digits.

    Raises ValueError when the input is not such a number. The message never holds the input.
    """
    digits = "".join(str(unicodedata.digit(c)) for c in phone if c.isdecimal())
    if not re.fullmatch(r"[\d\s()+.\-]*", phone):
        raise ValueError("not a phone number")
    if len(digits) == 14 and digits.startswith("0091"):
        digits = digits[4:]
    elif len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) != 10:
        raise ValueError("not a 10-digit mobile number")
    return "91" + digits
