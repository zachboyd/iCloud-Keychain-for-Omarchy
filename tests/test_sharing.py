"""Tests for shared-password group decryption and vault integration."""

import hashlib
import hmac as _hmac
import os
import struct
import unittest
from unittest import mock

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.keywrap import aes_key_wrap

from icp.errors import AppleError
from icp.octagon import client as octagon
from icp.proto.codec import Writer
from icp.sharing import groups, pcs
from icp.transport import cloudkit
from icp.vault.host import Credential, CredentialStore


def _der(tag: int, body: bytes) -> bytes:
    n = len(body)
    if n < 0x80:
        ln = bytes([n])
    elif n < 0x100:
        ln = bytes([0x81, n])
    else:
        ln = bytes([0x82, n >> 8, n & 0xFF])
    return bytes([tag]) + ln + body


def _wrap(pub_x: bytes, key: bytes) -> bytes:
    """Test-side inverse of pcs.rfc6637_unwrap."""
    eph = ec.generate_private_key(ec.SECP256R1())
    secret = eph.exchange(ec.ECDH(), pcs._public_from_x(pub_x))
    kek = hashlib.sha256(b"\x00\x00\x00\x01" + secret + pcs._P256_OID + bytes([18, 3, 1, 8, 7])
                         + b"Anonymous Sender    " + b"fingerprint".ljust(20, b"\x00")).digest()[:16]
    msg = bytearray(40)
    msg[0] = 1
    msg[1:1 + len(key)] = key
    msg[1 + len(key):3 + len(key)] = (sum(key) & 0xFFFF).to_bytes(2, "big")
    pad = 40 - (len(key) + 3)
    msg[3 + len(key):] = bytes([pad]) * pad
    blob = aes_key_wrap(kek, bytes(msg))
    return (256).to_bytes(2, "big") + pcs.compact_x(eph) + bytes([len(blob)]) + blob


def _encrypt(key: pcs.PCSKey, plain: bytes, aad: bytes) -> bytes:
    kid = key.key_id()
    header = b"\x03" + kid[0:2] + b"\x02" + kid[2:4]
    iv = os.urandom(12)
    enc = Cipher(algorithms.AES(key._derive(b"encryption key key m")), modes.GCM(iv)).encryptor()
    enc.authenticate_additional_data(header + aad)
    ct = enc.update(plain) + enc.finalize()
    return header + iv + enc.tag[:12] + ct


class PrimitiveTests(unittest.TestCase):
    def test_kdf_is_sp800_108_counter_hmac(self):
        block = lambda i: _hmac.new(b"k" * 16, struct.pack(">I", i) + b"label\x00ctx"
                                    + struct.pack(">I", 40 * 8), hashlib.sha256).digest()
        self.assertEqual(pcs.kdf_ctr_hmac(b"k" * 16, b"label", b"ctx", 40), (block(1) + block(2))[:40])

    def test_rfc6637_round_trip(self):
        priv = ec.generate_private_key(ec.SECP256R1())
        key = os.urandom(16)
        self.assertEqual(pcs.rfc6637_unwrap(priv, _wrap(pcs.compact_x(priv), key)), key)
        wrapped = bytearray(_wrap(pcs.compact_x(priv), key))
        wrapped[-1] ^= 1
        with self.assertRaises(pcs.PCSError):
            pcs.rfc6637_unwrap(priv, bytes(wrapped))

    def test_compact_private_key_forms(self):
        priv = ec.generate_private_key(ec.SECP256R1())
        d = priv.private_numbers().private_value.to_bytes(32, "big")
        for raw in (pcs.compact_x(priv) + d, d):
            self.assertEqual(pcs.compact_x(pcs.private_from_compact(raw)), pcs.compact_x(priv))

    def test_pcs_key_decrypt_round_trip_and_aad(self):
        key = pcs.PCSKey(os.urandom(16))
        ct = _encrypt(key, b"secret", b"group-x-item-1-payload")
        self.assertEqual(key.decrypt(ct, b"group-x-item-1-payload"), b"secret")
        with self.assertRaises(pcs.PCSError):
            key.decrypt(ct, b"group-x-item-2-payload")
        with self.assertRaises(pcs.PCSError):
            pcs.PCSKey(os.urandom(16)).decrypt(ct, b"")

    def test_v2_private_key_der(self):
        priv = ec.generate_private_key(ec.SECP256R1())
        compact = pcs.compact_x(priv) + priv.private_numbers().private_value.to_bytes(32, "big")
        pb = Writer().message(1, Writer().bytes(1, compact)).finish()
        octet = b"\x04" + bytes([len(pb)]) + pb
        der = b"\x65" + bytes([len(octet)]) + octet  # [APPLICATION 5]
        self.assertEqual(pcs.compact_x(pcs.private_key_from_der(der)), pcs.compact_x(priv))

    def test_v1_private_key_der_and_malformed_errors(self):
        priv = ec.generate_private_key(ec.SECP256R1())
        compact = pcs.compact_x(priv) + priv.private_numbers().private_value.to_bytes(32, "big")
        der = _der(0x30, _der(0x04, compact))
        self.assertEqual(pcs.compact_x(pcs.private_key_from_der(der)), pcs.compact_x(priv))

        with self.assertRaises(pcs.PCSError):
            pcs.ciphertext_key_id(b"\x03\x00")
        with self.assertRaises(pcs.PCSError):
            pcs.PCSKey(b"k" * 16).decrypt(b"\x03" + b"\x00" * 5, b"")
        with self.assertRaises(pcs.PCSError):
            pcs.rfc6637_unwrap(priv, b"\x00\x00")
        with self.assertRaises(pcs.PCSError):
            pcs.ShareProtection.parse(_der(0x30, b""))

    def test_share_protection_parse_and_open(self):
        service_priv = ec.generate_private_key(ec.SECP256R1())
        ident_priv = ec.generate_private_key(ec.SECP256R1())
        raw_master = os.urandom(16)
        symm_raw = os.urandom(16)

        # Build metadata: [0] SET OF OCTET (symm), [2] SET OF SEQUENCE{keyid, OCTET [APP 2]{ver, SET{PCSPrivateKey}}}
        ident_compact = pcs.compact_x(ident_priv) + ident_priv.private_numbers().private_value.to_bytes(32, "big")
        ident_der = _der(0x30, _der(0x04, ident_compact))
        ident_keyset = _der(0x62, _der(0x30, _der(0x02, b"\x01") + _der(0x31, ident_der)))
        ident_entry = _der(0x30, _der(0x04, b"id1") + _der(0x04, ident_keyset))
        meta_plain = _der(0x30, _der(0xA0, _der(0x31, _der(0x04, symm_raw)))
                          + _der(0xA2, _der(0x31, ident_entry)))

        master = pcs.PCSKey(raw_master)  # sig_version == 5 uses raw master directly
        meta_ct = _encrypt(master, meta_plain, b"")

        wrapped = _wrap(pcs.compact_x(service_priv), raw_master)
        keyref = _der(0x30, _der(0x02, b"\x01") + _der(0x04, pcs.compact_x(service_priv)))
        share_key = _der(0x30, keyref + _der(0x04, wrapped) + _der(0x02, b"\x01"))
        keyset = _der(0x30, _der(0x31, share_key))
        sig_data = b"sig-payload"
        sig_seq = _der(0x30, _der(0x02, b"\x05") + _der(0x04, sig_data))
        mac = master.hmac(keyset + meta_ct + sig_data)
        kid = master.key_id()[:4]

        sp_der = _der(0x61, _der(0x30,
                                 keyset
                                 + _der(0xA0, _der(0x04, meta_ct))
                                 + _der(0xA1, sig_seq)
                                 + _der(0x04, mac)
                                 + _der(0xA2, _der(0x04, kid))))
        prot = pcs.ShareProtection.parse(sp_der)
        self.assertEqual(prot.public_keys(), [pcs.compact_x(service_priv)])
        keys, idents = prot.open([service_priv])
        self.assertEqual([k.raw for k in keys], [raw_master, symm_raw])
        self.assertEqual([pcs.compact_x(i) for i in idents], [pcs.compact_x(ident_priv)])

    def test_keychain_key_index_indexes_valid_v1_keys(self):
        import base64
        priv = ec.generate_private_key(ec.SECP256R1())
        compact = pcs.compact_x(priv) + priv.private_numbers().private_value.to_bytes(32, "big")
        der = _der(0x30, _der(0x04, compact))
        acct_b64 = base64.b64encode(pcs.compact_x(priv)).decode()
        idx = pcs.keychain_key_index([
            {"agrp": "com.apple.ProtectedCloudStorage", "acct": acct_b64, "v_Data": der},
            {"agrp": "com.apple.ProtectedCloudStorage", "acct": "!!!invalid!!!", "v_Data": der},
            {"agrp": "com.apple.cfnetwork", "acct": acct_b64, "v_Data": der},
        ])
        self.assertEqual(idx, {pcs.compact_x(priv): der})

    def test_ck_app_init_raises_cloudkit_error_on_missing_user_id(self):
        resp = mock.MagicMock(ok=True, status_code=200)
        resp.json.return_value = {"error": "not provisioned"}
        ani = mock.MagicMock()
        ani.headers.return_value = {"X-Apple-I-MD": "m", "X-Apple-I-MD-M": "mm"}
        with mock.patch("icp.transport.cloudkit.requests.post", return_value=resp):
            with self.assertRaises(cloudkit.CloudKitError):
                cloudkit.ck_app_init(cloudkit.KCSHARING_CONTAINER, cloudkit.KCSHARING_BUNDLE,
                                     "123", "tok", ani)


class SharingItemTests(unittest.TestCase):
    def test_internet_password_maps_to_keychain_item(self):
        ip = (Writer().string(1, "com.apple.cfnetwork")
              .bytes(2, None).string(4, "alice").string(6, "example.com")
              .bytes(9, b"pw").string(12, "Example").finish())
        ip = ip + b"\x11" + struct.pack("<d", 700000000.0)  # Field 2, fixed64.
        item = groups.sharing_item_to_keychain(Writer().bytes(3, ip).finish())
        self.assertEqual((item["agrp"], item["acct"], item["srvr"], item["v_Data"], item["labl"]),
                         ("com.apple.cfnetwork", "alice", "example.com", b"pw", "Example"))
        self.assertEqual(item["mdat"], 700000000.0)

    def test_private_key_items_are_skipped(self):
        self.assertIsNone(groups.sharing_item_to_keychain(Writer().bytes(2, b"\x0a\x00").finish()))

    def test_decrypt_to_vault_merges_shared_groups_and_survives_errors(self):
        personal = [{"agrp": "com.apple.cfnetwork", "srvr": "a.example", "acct": "u1", "v_Data": b"p1"}]
        shared_items = [{"agrp": "com.apple.cfnetwork", "srvr": "b.example", "acct": "u2", "v_Data": b"p2"}]
        saved = []

        fake_keys = mock.MagicMock()
        with mock.patch.object(octagon, "load_peer_keys", return_value=fake_keys), \
             mock.patch.object(octagon.pipeline, "decrypt_all", return_value=personal), \
             mock.patch.object(octagon.vault, "save_vault", side_effect=saved.append):
            n = octagon.decrypt_to_vault(
                {}, {"peer_id": "p", "keys": {}},
                shared=lambda _: [{"id": "g1", "name": "Family", "items": shared_items}])
            self.assertEqual(n, 2)
            creds = saved[-1].all()
            self.assertEqual([c.domain for c in creds], ["a.example", "b.example"])
            self.assertEqual([c.group for c in creds], ["", "Family"])

            # Shared-group failure must not break personal sync.
            def boom(_):
                raise AppleError("network hiccup")
            n2 = octagon.decrypt_to_vault({}, {"peer_id": "p", "keys": {}}, shared=boom)
            self.assertEqual(n2, 1)
            self.assertEqual([c.domain for c in saved[-1].all()], ["a.example"])


if __name__ == "__main__":
    unittest.main()
