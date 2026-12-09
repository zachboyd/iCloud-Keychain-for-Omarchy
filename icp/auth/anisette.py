"""Anisette client - fetches the "machine validation data" (X-Apple-I-MD / X-Apple-I-MD-M) that
GrandSlam auth requires from an external anisette server run locally."""

import os
import time

import requests

from ..const import DEFAULT_ANISETTE_URL, GSA_CLIENT_INFO, GSA_USER_AGENT
from ..errors import AppleError


class AnisetteError(AppleError):
    pass


class Anisette:
    # Header keys an anisette server may return; we forward exactly these.
    _KEYS = (
        "X-Apple-I-MD",
        "X-Apple-I-MD-M",
        "X-Apple-I-MD-RINFO",
        "X-Apple-I-MD-LU",
        "X-Apple-I-SRL-NO",
        "X-Mme-Device-Id",
        "X-Apple-I-Client-Time",
        "X-Apple-I-TimeZone",
        "X-Apple-Locale",
    )
    _REUSE_SECONDS = 20.0

    def __init__(self, url: str | None = None):
        self.url = (url or os.environ.get("ICP_ANISETTE_URL") or DEFAULT_ANISETTE_URL).rstrip("/")
        self._headers: dict | None = None
        self._headers_at = 0.0
        self._client_info: str = GSA_CLIENT_INFO
        self._user_agent: str = GSA_USER_AGENT

    @property
    def client_info(self) -> str:
        if self._headers is None:
            self.headers()
        return self._client_info

    @property
    def user_agent(self) -> str:
        if self._headers is None:
            self.headers()
        return self._user_agent

    def service_client_info(self, service_identity: str) -> str:
        """Keep the platform prefix from the anisette server, swapping only the service tag."""
        platform, marker, _ = self.client_info.partition(" <com.apple.")
        if not marker:
            return self.client_info
        return f"{platform} {service_identity}"

    def headers(self) -> dict:
        if self._headers is not None and time.monotonic() - self._headers_at < self._REUSE_SECONDS:
            return dict(self._headers)
        try:
            resp = requests.get(self.url, timeout=15)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as e:
            raise AnisetteError(
                f"Could not reach anisette server at {self.url}: {e}\n"
                "Start one, e.g.: podman run -d --name anisette -p 127.0.0.1:6969:6969 "
                "-v anisette-data:/data ghcr.io/fdkevin0/anisette-server-rs:latest --backend macos\n"
                "or set ICP_ANISETTE_URL to a running instance."
            ) from e

        out = {k: data[k] for k in self._KEYS if k in data}
        if "X-Apple-I-MD" not in out or "X-Apple-I-MD-M" not in out:
            raise AnisetteError(
                f"Anisette server at {self.url} did not return machine data "
                "(X-Apple-I-MD / X-Apple-I-MD-M). Is it a real anisette server?"
            )
        ci = data.get("X-MMe-Client-Info") or data.get("X-Mme-Client-Info")
        ua = data.get("User-Agent")
        if isinstance(ci, str) and ci:
            self._client_info = ci
        if isinstance(ua, str) and ua:
            self._user_agent = ua
        self._headers = dict(out)
        self._headers_at = time.monotonic()
        return out
