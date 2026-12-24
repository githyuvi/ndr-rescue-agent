import base64

import pytest
from pydantic import SecretStr

from app.core.crypto import Crypto, CryptoError, normalise_phone
from app.core.errors import ConfigError


def key(byte: bytes) -> SecretStr:
    return SecretStr(base64.b64encode(byte * 32).decode())


@pytest.fixture
def crypto() -> Crypto:
    return Crypto(key(b"a"))


@pytest.mark.parametrize("text", ["", "12 MG Road, Pune", "नमस्ते வணக்கம்"])
def test_round_trip(crypto, text):
    blob = crypto.seal(text)
    assert blob[:1] == b"\x01"
    assert crypto.open(blob) == text


def test_nonce_differs(crypto):
    assert crypto.seal("same") != crypto.seal("same")


@pytest.mark.parametrize("position", [0, 1, 13, -1])
def test_tampering_is_detected(crypto, position):
    blob = bytearray(crypto.seal("secret value"))
    blob[position] ^= 0x01
    with pytest.raises(CryptoError):
        crypto.open(bytes(blob))


def test_short_blob_and_wrong_key(crypto):
    with pytest.raises(CryptoError):
        crypto.open(b"\x01abc")
    with pytest.raises(CryptoError):
        Crypto(key(b"b")).open(crypto.seal("x"))


@pytest.mark.parametrize("bad", ["not base64!", base64.b64encode(b"short").decode()])
def test_bad_master_key(bad):
    with pytest.raises(ConfigError) as error:
        Crypto(SecretStr(bad))
    assert bad not in str(error.value)


def test_lookup_hash_is_keyed_and_stable(crypto):
    assert crypto.lookup_hash("v") == Crypto(key(b"a")).lookup_hash("v")
    assert crypto.lookup_hash("v") != Crypto(key(b"b")).lookup_hash("v")
    assert len(crypto.lookup_hash("v")) == 32


@pytest.mark.parametrize(
    "phone",
    ["+91 98765 43210", "09876543210", "9876543210", "919876543210", "0091-98765-43210", "९८७६५४३२१०"],
)
def test_phone_forms_give_one_hash(crypto, phone):
    assert normalise_phone(phone) == "919876543210"
    assert crypto.phone_hash(phone) == crypto.lookup_hash("919876543210")


@pytest.mark.parametrize("bad", ["12345", "abc9876543210", "98765432101234"])
def test_bad_phone_is_refused_without_echo(bad):
    with pytest.raises(ValueError) as error:
        normalise_phone(bad)
    assert bad not in str(error.value)
