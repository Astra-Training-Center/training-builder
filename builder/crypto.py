"""Versioned interoperable AES-256-GCM / Argon2id envelopes.

Envelope JSON schema (base64 values):
  {"version":1,"kdf":{"name":"argon2id","salt":...,
   "memory_kib":65536,"iterations":3,"parallelism":1},
   "cipher":{"name":"aes-256-gcm","nonce":...,"ciphertext":...}}

Browser Argon2id output is 32 bytes; WebCrypto AES-GCM ciphertext includes
the 16-byte authentication tag and is exactly `ciphertext` below.
Resource envelopes use the same shape but omit `kdf`, and are encrypted with
the random raw key delivered only through a decrypted authorized manifest.
"""
from __future__ import annotations

import base64
import json
import os
from typing import Any

from argon2.low_level import Type, hash_secret_raw
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

VERSION = 1
ARGON_MEMORY_KIB = 64 * 1024
ARGON_ITERATIONS = 3
ARGON_PARALLELISM = 1


class CryptoError(ValueError):
    pass


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def unb64(value: str) -> bytes:
    try:
        return base64.b64decode(value, validate=True)
    except Exception as exc:
        raise CryptoError("Invalid base64 in encrypted envelope") from exc


def derive_password_key(password: str, salt: bytes, *, memory_kib: int = ARGON_MEMORY_KIB,
                        iterations: int = ARGON_ITERATIONS,
                        parallelism: int = ARGON_PARALLELISM) -> bytes:
    if not password:
        raise CryptoError("Passwords may not be empty")
    if not (16 <= len(salt) <= 64 and 8192 <= memory_kib <= 1048576
            and 1 <= iterations <= 10 and 1 <= parallelism <= 16):
        raise CryptoError("Unsupported or unsafe Argon2id parameters")
    return hash_secret_raw(password.encode("utf-8"), salt, iterations,
                           memory_kib, parallelism, 32, Type.ID)


def resource_envelope(data: bytes, key: bytes) -> dict[str, Any]:
    if len(key) != 32:
        raise CryptoError("Resource key must be 32 bytes")
    nonce = os.urandom(12)
    # No AAD: Web Crypto encrypt/decrypt interoperates with an empty additionalData.
    return {"version": VERSION, "cipher": {"name": "aes-256-gcm",
            "nonce": b64(nonce), "ciphertext": b64(AESGCM(key).encrypt(nonce, data, None))}}


def password_envelope(data: bytes, password: str) -> dict[str, Any]:
    salt = os.urandom(16)
    nonce = os.urandom(12)
    key = derive_password_key(password, salt)
    return {"version": VERSION, "kdf": {"name": "argon2id", "salt": b64(salt),
            "memory_kib": ARGON_MEMORY_KIB, "iterations": ARGON_ITERATIONS,
            "parallelism": ARGON_PARALLELISM}, "cipher": {"name": "aes-256-gcm",
            "nonce": b64(nonce), "ciphertext": b64(AESGCM(key).encrypt(nonce, data, None))}}


def decrypt_envelope(envelope: dict[str, Any], key: bytes, *, password_wrapped: bool) -> bytes:
    try:
        if envelope.get("version") != VERSION or envelope["cipher"]["name"] != "aes-256-gcm":
            raise CryptoError("Unsupported encrypted envelope version or cipher")
        cipher = envelope["cipher"]
        if password_wrapped:
            kdf = envelope["kdf"]
            if kdf["name"] != "argon2id":
                raise CryptoError("Unsupported key derivation function")
            key = derive_password_key(key.decode("utf-8"), unb64(kdf["salt"]),
                                     memory_kib=kdf["memory_kib"], iterations=kdf["iterations"],
                                     parallelism=kdf["parallelism"])
        return AESGCM(key).decrypt(unb64(cipher["nonce"]), unb64(cipher["ciphertext"]), None)
    except CryptoError:
        raise
    except Exception as exc:
        raise CryptoError("Incorrect password or damaged encrypted resource") from exc


def encode_envelope(envelope: dict[str, Any]) -> bytes:
    return (json.dumps(envelope, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
