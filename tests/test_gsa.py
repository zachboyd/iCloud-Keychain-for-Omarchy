"""Tests for GSA headers, 2FA headers, and Anisette client caching/validation."""

import unittest
from unittest.mock import MagicMock, patch

from icp import const
from icp.auth.anisette import Anisette, AnisetteError
from icp.auth.device import Device
from icp.auth.gsa import GSAClient, GSAError


class _FakeAnisette:
    def headers(self) -> dict:
        return {"X-Apple-I-MD": "md", "X-Apple-I-MD-M": "mdm"}


class GSATests(unittest.TestCase):
    def setUp(self):
        self.device = Device(device_id="DEV-1", serial="SER-1", local_user_uuid="UUID-1")
        self.client = GSAClient(self.device, _FakeAnisette())

    def test_twofa_headers_use_const_identity(self):
        h = self.client._twofa_headers("12345", "tok")
        self.assertEqual(h["Content-Type"], "text/xml")
        self.assertEqual(h["User-Agent"], const.GSA_USER_AGENT)
        self.assertEqual(h["X-Mme-Client-Info"], const.GSA_CLIENT_INFO)
        self.assertIn("X-Apple-Identity-Token", h)
        self.assertEqual(h["X-Apple-I-MD"], "md")

    def test_cpd_includes_client_info(self):
        cpd = self.client._cpd()
        self.assertEqual(cpd["X-Mme-Client-Info"], const.GSA_CLIENT_INFO)
        self.assertEqual(cpd["X-Apple-I-MD"], "md")

    def test_non_plist_reply_raises_gsa_error(self):
        resp = MagicMock(status_code=503, content=b"<html>unavailable</html>",
                         headers={"Content-Type": "text/html"})
        with patch("icp.auth.gsa.requests.post", return_value=resp), \
             patch("icp.auth.gsa.time.sleep") as mock_sleep:
            with self.assertRaises(GSAError):
                self.client._request({"o": "init"})
            mock_sleep.assert_called_once_with(3)


class AnisetteTests(unittest.TestCase):
    def test_non_dict_json_raises_anisette_error(self):
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = ["not", "a", "dict"]
        with patch("icp.auth.anisette.requests.get", return_value=resp):
            with self.assertRaises(AnisetteError):
                Anisette("http://127.0.0.1:6969").headers()

    def test_headers_cached_within_reuse_window(self):
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = {"X-Apple-I-MD": "a", "X-Apple-I-MD-M": "b"}
        ani = Anisette("http://127.0.0.1:6969")
        with patch("icp.auth.anisette.requests.get", return_value=resp) as mock_get:
            self.assertEqual(ani.headers()["X-Apple-I-MD"], "a")
            self.assertEqual(ani.headers()["X-Apple-I-MD"], "a")
            self.assertEqual(mock_get.call_count, 1)


if __name__ == "__main__":
    unittest.main()
