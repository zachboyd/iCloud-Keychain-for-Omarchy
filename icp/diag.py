"""Diagnostic logging for the token flow. `login --debug` writes a redacted transcript to
~/.config/icp/debug-<ts>.log. Review before sharing publicly."""

import json
import logging
import os
import time
from pathlib import Path

from . import paths

# Exact lowercase keys (too short for safe substring matching) and substring hints
# whose values must never be written verbatim, regardless of length.
_EXACT_SECRET_KEYS = frozenset({
    "et", "sk", "spd", "m1", "m2", "prk", "prs", "code", "scnt", "c", "s",
})
_SECRET_HINTS = (
    "token", "pet", "secret", "password", "pwd", "passcode", "cookie", "auth",
    "key", "salt", "challenge", "email", "appleid", "username", "accountname",
    "phone", "dsid", "adsid", "dsprsid", "serial", "udid", "device", "session",
    "trust", "ticket", "voucher", "bottle", "entropy", "firstname", "lastname",
    "fullname", "securitycode", "passphrase",
)


def _is_secret_key(key: str) -> bool:
    low = key.lower()
    return low in _EXACT_SECRET_KEYS or any(h in low for h in _SECRET_HINTS)


def redact(value, key: str = ""):
    if isinstance(value, (bytes, bytearray)):
        return f"<bytes:{len(value)}>"
    if isinstance(value, dict):
        return {k: redact(v, str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v, key) for v in value]
    if isinstance(value, str):
        if _is_secret_key(key) or "@" in value:
            return f"<redacted:{len(value)}>"
        if len(value) > 80:
            return f"<str:{len(value)}>"
        return value
    if isinstance(value, int) and not isinstance(value, bool) and _is_secret_key(key):
        return "<redacted:int>"
    return value


def start() -> Path:
    """Attach a DEBUG file handler; return the log path."""
    path = paths.config_dir() / f"debug-{int(time.time())}.log"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.close(fd)
    os.chmod(path, 0o600)
    handler = logging.FileHandler(path)
    handler.setLevel(logging.DEBUG)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger = logging.getLogger("icp")
    logger.setLevel(logging.DEBUG)
    logger.addHandler(handler)
    return path


def dump(logger: logging.Logger, label: str, obj) -> None:
    logger.debug("%s (redacted):\n%s", label, json.dumps(redact(obj), indent=2, default=str))


def dump_token_dict(logger: logging.Logger, spd: dict) -> None:
    """Log the available app tokens by name + expiry - the most useful single artifact."""
    t = spd.get("t") or {}
    logger.debug("spd contains %d app token(s):", len(t))
    for name, entry in t.items():
        if isinstance(entry, dict):
            logger.debug("  token %r -> fields=%s expiry=%s",
                         name, list(entry.keys()), entry.get("expiry"))
        else:
            logger.debug("  token %r -> %s", name, type(entry).__name__)
    logger.debug("spd top-level keys: %s", list(spd.keys()))
    logger.debug("ids present: adsid=%s DsPrsId=%s GsIdmsToken=%s",
                 bool(spd.get("adsid")), bool(spd.get("DsPrsId")), bool(spd.get("GsIdmsToken")))
