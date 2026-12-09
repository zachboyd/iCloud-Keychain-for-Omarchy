"""Encrypted session store: persistent auth artifacts encrypted with a libsodium secret box,
the master key held in the GNOME login keyring (Secret Service). Fails closed if the keyring
is unavailable or locked unless ICP_ALLOW_INSECURE_KEY_FILE=1 is explicitly set."""

import base64
import binascii
import json
import logging
import os

import nacl.exceptions
import nacl.secret
import nacl.utils

from .. import paths
from ..errors import AppleError

logger = logging.getLogger(__name__)

_ATTRS = {"application": "icp", "type": "master-key"}
_LABEL = "ApplePasswords-Linux master key"
_KEY_SIZE = nacl.secret.SecretBox.KEY_SIZE


class SessionError(AppleError):
    """The stored session exists but cannot be read with the current master key."""


def _decode_key(stored: bytes | str | None) -> bytes | None:
    if stored is None:
        return None
    raw = stored.encode() if isinstance(stored, str) else bytes(stored)
    if len(raw) == _KEY_SIZE:
        return raw
    try:
        key = base64.b64decode(raw.strip(), validate=True)
    except (binascii.Error, ValueError):
        return None
    return key if len(key) == _KEY_SIZE else None


def _key_from_secret_service() -> tuple[bytes | None, str | None]:
    try:
        import secretstorage
    except Exception as e:
        return None, f"secretstorage import failed: {e}"
    try:
        conn = secretstorage.dbus_init()
        coll = secretstorage.get_default_collection(conn)
        if coll.is_locked() and coll.unlock():
            return None, "keyring unlock was dismissed"
        unusable = 0
        for item in coll.search_items(_ATTRS):
            key = _decode_key(item.get_secret())
            if key is not None:
                return key, None
            unusable += 1
        if unusable:
            logger.warning("keyring holds %d unusable master-key item(s); replacing them", unusable)
        key = nacl.utils.random(_KEY_SIZE)
        coll.create_item(_LABEL, _ATTRS, base64.b64encode(key), replace=True)
        return key, None
    except Exception as e:  # dbus not running, no keyring, etc.
        return None, str(e)


def _allow_insecure_key_file() -> bool:
    return os.environ.get("ICP_ALLOW_INSECURE_KEY_FILE", "").strip() == "1"


def _key_from_file() -> bytes:
    f = paths.fallback_key_file()
    if f.exists():
        key = _decode_key(f.read_bytes())
        if key is not None:
            return key
        logger.warning("master key file %s is unusable; writing a fresh key", f)
    key = nacl.utils.random(_KEY_SIZE)
    paths.write_private(f, base64.b64encode(key))
    logger.warning("Stored master key at %s (0600) - less safe than the keyring", f)
    return key


def _master_key() -> bytes:
    key, reason = _key_from_secret_service()
    if key is not None:
        return key
    if _allow_insecure_key_file():
        logger.warning("Secret Service unavailable (%s); using key file fallback "
                       "(ICP_ALLOW_INSECURE_KEY_FILE=1)", reason)
        return _key_from_file()
    raise SessionError(
        f"Secret Service keyring unavailable ({reason}). Unlock your login keyring and retry; "
        "refusing to silently store an unencrypted master key on disk "
        "(set ICP_ALLOW_INSECURE_KEY_FILE=1 to opt in to a 0600 key file)."
    )


def save(data: dict) -> None:
    box = nacl.secret.SecretBox(_master_key())
    paths.write_private(paths.session_file(), box.encrypt(json.dumps(data).encode()))


def load() -> dict | None:
    f = paths.session_file()
    if not f.exists():
        return None
    box = nacl.secret.SecretBox(_master_key())
    try:
        return json.loads(box.decrypt(f.read_bytes()).decode())
    except nacl.exceptions.CryptoError as e:
        raise SessionError(
            f"cannot decrypt {f} - the master key no longer matches it (the keyring entry was "
            "lost or replaced). Run `icp logout`, then `icp login` to sign in again.") from e


def clear() -> None:
    f = paths.session_file()
    if f.exists():
        f.unlink()
