import json
import os
import base64
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path

from builder.build import BuildError, build, build_contest_markdown, letter, scan_bank, read_private_state, write_private_state
from builder.crypto import CryptoError, decrypt_envelope, password_envelope, resource_envelope
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ROOT = Path(__file__).resolve().parents[1]


class BuilderTests(unittest.TestCase):
    def test_sample_schema_and_types(self):
        problems, contests = scan_bank(ROOT / "problem-bank")
        self.assertEqual(set(problems), {"1", "2"})
        self.assertEqual(problems["1"]["type"], "default")
        self.assertEqual(problems["2"]["type"], "interactive")
        self.assertEqual(contests["1"]["problems"], [1, 2])

    def test_legacy_type_defaults_to_default(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "contests").mkdir()
            folder = root / "problems" / "4"
            folder.mkdir(parents=True)
            (folder / "problem.yml").write_text("title: Legacy\ntime_limit: 1\nmemory_limit: 1\ntags: []\nfile_io: ''\n", encoding="utf-8")
            (folder / "statement.md").write_text("# Legacy", encoding="utf-8")
            (folder / "gen.sh").write_text("#!/bin/sh\n", encoding="utf-8")
            cfg = scan_bank(root)[0]["4"]
            self.assertEqual(cfg["type"], "default")

    def test_rejects_unknown_type(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "contests").mkdir()
            folder = root / "problems" / "4"
            folder.mkdir(parents=True)
            (folder / "problem.yml").write_text("title: Bad\ntype: nope\ntime_limit: 1\nmemory_limit: 1\ntags: []\nfile_io: ''\n", encoding="utf-8")
            (folder / "statement.md").write_text("# Bad", encoding="utf-8")
            (folder / "gen.sh").write_text("#!/bin/sh\n", encoding="utf-8")
            with self.assertRaisesRegex(BuildError, "invalid type"):
                scan_bank(root)

    def test_contest_table_order_and_markdown_exclusions(self):
        problems, contests = scan_bank(ROOT / "problem-bank")
        cfgs = [{"letter": letter(i), "config": problems[str(pid)],
                 "statement": (ROOT / "problem-bank" / "problems" / str(pid) / "statement.md").read_bytes()}
                for i, pid in enumerate(contests["1"]["problems"], 1)]
        text = build_contest_markdown(contests["1"]["title"], "## Rules\nSafe", cfgs)
        self.assertLess(text.index("| A |"), text.index("| B |"))
        self.assertIn("stdin", text)
        self.assertIn("tree.in", text)
        self.assertIn("## B. Paths in a Tree", text)
        self.assertNotIn("内部备注", text)

    def test_letters_beyond_26(self):
        self.assertEqual([letter(n) for n in (1, 26, 27, 28, 52, 53)], ["A", "Z", "AA", "AB", "AZ", "BA"])

    def test_markdown_attachment_link_namespacing(self):
        from builder.build import namespace_markdown_assets
        rendered = namespace_markdown_assets("![tree](img/tree.png) [rules](rules.pdf) [external](https://example.org/x)", "contest-assets/")
        self.assertIn("![tree](contest-assets/img/tree.png)", rendered)
        self.assertIn("[rules](contest-assets/rules.pdf)", rendered)
        self.assertIn("[external](https://example.org/x)", rendered)

    def test_password_envelope_interop_and_tamper(self):
        password = "long random-like passphrase"
        envelope = password_envelope(b'{"scope":"contest"}', password)
        self.assertEqual(decrypt_envelope(envelope, password.encode(), password_wrapped=True), b'{"scope":"contest"}')
        with self.assertRaises(CryptoError):
            decrypt_envelope(envelope, b"wrong password", password_wrapped=True)
        envelope["cipher"]["ciphertext"] = envelope["cipher"]["ciphertext"][:-4] + "AAAA"
        with self.assertRaises(CryptoError):
            decrypt_envelope(envelope, password.encode(), password_wrapped=True)

    def test_resource_envelope_uses_webcrypto_empty_aad(self):
        key = os.urandom(32)
        content = b"read-only statement"
        envelope = resource_envelope(content, key)
        nonce = __import__("base64").b64decode(envelope["cipher"]["nonce"])
        ciphertext = __import__("base64").b64decode(envelope["cipher"]["ciphertext"])
        self.assertEqual(AESGCM(key).decrypt(nonce, ciphertext, None), content)

    def test_end_to_end_build_is_encrypted_and_password_scoped(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            bank = root / "bank"
            import shutil
            shutil.copytree(ROOT / "problem-bank", bank, ignore=shutil.ignore_patterns(".training-state", ".git"))
            site = root / "site"
            secrets_file = root / "secrets.json"
            admin_password, contest_password = "demo-admin-strong-password", "demo-contest-strong-password"
            secrets_file.write_text(json.dumps({"admin_password": admin_password,
                "contests": {"1": contest_password}}), encoding="utf-8")
            key = base64.b64encode(os.urandom(32)).decode("ascii")
            state = root / "state.enc"
            old = {name: os.environ.get(name) for name in ("BUILD_STATE_KEY",)}
            os.environ["BUILD_STATE_KEY"] = key
            try:
                args = Namespace(bank=bank, site=site, state=state, secrets=secrets_file,
                                 public_tags=False, encrypted_archive=root / "encrypted", refresh_contest=[],
                                 html_site=None)
                build(args)
            finally:
                for name, value in old.items():
                    if value is None: os.environ.pop(name, None)
                    else: os.environ[name] = value
            data = site / "data"
            index = json.loads((data / "index.json").read_text(encoding="utf-8"))
            self.assertFalse(any("tags" in item for item in index["problems"]))
            self.assertFalse(any(p.name == "statement.md" for p in data.rglob("*")))
            self.assertTrue((data / "admin.json").is_file())
            contest_env = json.loads((data / index["contests"][0]["manifest"]).read_text(encoding="utf-8"))
            contest_manifest = json.loads(decrypt_envelope(contest_env, contest_password.encode(), password_wrapped=True))
            self.assertEqual(contest_manifest["problems"][0]["letter"], "A")
            self.assertIn("attachments", contest_manifest["problems"][1]["resources"])
            # A source edit does not silently replace an already-published
            # contest reading snapshot unless --refresh-contest is explicit.
            contest_url = index["contests"][0]["manifest"]
            statement_path = bank / "problems" / "1" / "statement.md"
            original_statement = statement_path.read_text(encoding="utf-8")
            statement_path.write_text(original_statement + "\n\nchanged later\n", encoding="utf-8")
            old = os.environ.get("BUILD_STATE_KEY")
            os.environ["BUILD_STATE_KEY"] = key
            try:
                build(args)
            finally:
                if old is None: os.environ.pop("BUILD_STATE_KEY", None)
                else: os.environ["BUILD_STATE_KEY"] = old
            index_after = json.loads((data / "index.json").read_text(encoding="utf-8"))
            self.assertEqual(index_after["contests"][0]["manifest"], contest_url)
            contest_env_after = json.loads((data / contest_url).read_text(encoding="utf-8"))
            self.assertEqual(json.loads(decrypt_envelope(contest_env_after, contest_password.encode(), password_wrapped=True)), contest_manifest)
            admin_pointer = json.loads((data / "admin.json").read_text(encoding="utf-8"))
            admin_env = json.loads((data / admin_pointer["manifest"]).read_text(encoding="utf-8"))
            admin_manifest = json.loads(decrypt_envelope(admin_env, admin_password.encode(), password_wrapped=True))
            self.assertIn("solution.cpp", admin_manifest["problems"]["1"]["files"])
            self.assertEqual(set(admin_manifest["tag_list"]), {"序列", "前缀和", "树", "深度优先搜索"})
            with self.assertRaises(CryptoError):
                decrypt_envelope(admin_env, contest_password.encode(), password_wrapped=True)

    def test_private_state_is_authenticated_and_preserves_snapshots(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "state.enc"
            key = os.urandom(32)
            state = {"version": 1, "resources": {"x": {"key": "not-public"}},
                     "manifests": {}, "contest_locks": {"1": {"manifest": {"statement": "v1"}}}}
            write_private_state(path, state, key)
            ciphertext = path.read_text(encoding="utf-8")
            self.assertNotIn("not-public", ciphertext)
            self.assertEqual(read_private_state(path, key)["contest_locks"]["1"]["manifest"]["statement"], "v1")
            with self.assertRaises(BuildError):
                read_private_state(path, os.urandom(32))


if __name__ == "__main__":
    unittest.main()
