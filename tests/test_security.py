"""Security regression tests: TLS verification, escrow host validation, diag redaction, logout."""

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from icp import diag
from icp.auth import gsa, webauth
from icp.escrow.srp import EscrowGateError, EscrowRecovery


class TlsVerificationTests(unittest.TestCase):
    def test_gsa_ca_bundle_exists_and_is_pem(self):
        p = Path(gsa.GSA_CA_BUNDLE)
        self.assertTrue(p.is_file())
        self.assertIn("BEGIN CERTIFICATE", p.read_text())

    def test_webauth_verifies_tls(self):
        sess = webauth.WebAuthSession("auth-test")
        self.assertIs(sess.http.verify, True)

    def test_no_verify_false_in_auth_modules(self):
        auth_dir = Path(gsa.__file__).parent
        for py in auth_dir.glob("*.py"):
            text = py.read_text()
            self.assertNotIn("verify=False", text, f"found verify=False in {py.name}")
            self.assertNotIn("verify = False", text, f"found verify = False in {py.name}")


class EscrowHostValidationTests(unittest.TestCase):
    def test_accepts_apple_https_hosts(self):
        for host in (
            "https://p99-escrowproxy.icloud.com",
            "https://escrowproxy.icloud.com.cn",
            "https://escrow.apple.com",
        ):
            EscrowRecovery._validate_host(host)

    def test_rejects_non_apple_or_http_hosts(self):
        for host in (
            "http://p99-escrowproxy.icloud.com",
            "https://icloud.com.evil.com",
            "https://evil-icloud.com",
            "https://attacker.example",
        ):
            with self.assertRaises(EscrowGateError, msg=host):
                EscrowRecovery._validate_host(host)


class DiagRedactionTests(unittest.TestCase):
    def test_redacts_short_secrets_and_pii(self):
        sample = {
            "password": "short",
            "code": "123456",
            "passcode": "0420",
            "appleId": "user@example.com",
            "note": "contact user@example.com",
            "serial": "C02XYZ",
            "DsPrsId": "1234567",
            "ok": "benign",
        }
        redacted = diag.redact(sample)
        for k in ("password", "code", "passcode", "appleId", "note", "serial", "DsPrsId"):
            self.assertTrue(redacted[k].startswith("<redacted:"), f"{k} was not redacted: {redacted[k]}")
        self.assertEqual(redacted["ok"], "benign")


class LogoutCleanupTests(unittest.TestCase):
    def test_logout_removes_session_vault_and_aliases(self):
        from icp import paths
        from icp.auth import session
        from icp.cli import app
        from icp.hme import store as hme
        from icp.hme.client import HmeAlias
        from icp.vault import store as vault
        from icp.vault.host import Credential, CredentialStore

        with tempfile.TemporaryDirectory() as tmp:
            old_xdg = os.environ.get("XDG_CONFIG_HOME")
            old_dbus = os.environ.pop("DBUS_SESSION_BUS_ADDRESS", None)
            old_allow = os.environ.get("ICP_ALLOW_INSECURE_KEY_FILE")
            os.environ["XDG_CONFIG_HOME"] = tmp
            os.environ["ICP_ALLOW_INSECURE_KEY_FILE"] = "1"
            try:
                session.save({"username": "a@example.com"})
                vault.save_vault(CredentialStore([Credential("ex.com", "a", "pw")]))
                hme.save_aliases([HmeAlias("1", "x@icloud.com", "ex", "", "a@b.c", True, "ex.com", 0.0)])
                self.assertTrue(paths.session_file().exists())
                self.assertTrue(paths.vault_file().exists())
                self.assertTrue(paths.aliases_file().exists())

                rc = app.cmd_logout(SimpleNamespace(wipe_device=False))
                self.assertEqual(rc, 0)
                self.assertFalse(paths.session_file().exists())
                self.assertFalse(paths.vault_file().exists())
                self.assertFalse(paths.aliases_file().exists())
            finally:
                if old_xdg is None:
                    os.environ.pop("XDG_CONFIG_HOME", None)
                else:
                    os.environ["XDG_CONFIG_HOME"] = old_xdg
                if old_dbus is not None:
                    os.environ["DBUS_SESSION_BUS_ADDRESS"] = old_dbus
                if old_allow is None:
                    os.environ.pop("ICP_ALLOW_INSECURE_KEY_FILE", None)
                else:
                    os.environ["ICP_ALLOW_INSECURE_KEY_FILE"] = old_allow


if __name__ == "__main__":
    unittest.main()
