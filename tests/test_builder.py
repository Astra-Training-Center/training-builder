import json
import os
import base64
import subprocess
import sys
import tempfile
import unittest
import zipfile
from argparse import Namespace
from unittest.mock import patch

import yaml
from pathlib import Path

from builder.build import BuildError, build, build_contest_markdown, letter, scan_bank, read_private_state, write_private_state
from builder.contest import build_solutions, adjust_statement_headings, package_samples
from builder.crypto import CryptoError, decrypt_envelope, password_envelope, resource_envelope
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

DEMO_PASSWORD = "fixture-only # password: 123"


def make_bank(bank: Path):
    """Public CI must run without any private repository or real credentials."""
    for pid, title, kind, tags, io in [
        (1, "Sequence", "default", ["序列", "前缀和"], ""),
        (2, "Paths in a Tree", "interactive", ["树", "深度优先搜索"], "tree"),
    ]:
        folder = bank / "problems" / str(pid)
        folder.mkdir(parents=True)
        cfg = dict(title=title, type=kind, time_limit=1000, memory_limit=65536, tags=tags, file_io=io)
        (folder / "problem.yml").write_text(yaml.safe_dump(cfg), encoding="utf-8")
        (folder / "statement.md").write_text(f"# {title}\n\nExample", encoding="utf-8")
        (folder / "gen.sh").write_text("exit 1\n", encoding="utf-8")
        (folder / "gen_sample.sh").write_text("exit 1\n", encoding="utf-8")
        (folder / "solution.cpp").write_text("// private", encoding="utf-8")
    folder = bank / "contests" / "1"
    folder.mkdir(parents=True)
    (folder / "contest.md").write_text("Rules", encoding="utf-8")
    (folder / "contest.yml").write_text(yaml.safe_dump(dict(
        title="Training", problems=[1, 2], contest_password=DEMO_PASSWORD)), encoding="utf-8")


class BuilderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bank = self.root / "bank"
        make_bank(self.bank)
        self.config = self.bank / "contests/1/contest.yml"

    def test_contest_password_schema_and_log_redaction(self):
        base = "title: Demo\nproblems: [1]\n"
        for suffix in ("", "contest_password: 0123", "contest_password: ' '",
                       "contest_password: [secret-value", "contest_password: secret-value\ncontest_password: duplicate",
                       "contest_password: *secret-value"):
            with self.subTest(suffix=suffix):
                self.config.write_text(base + suffix, encoding="utf-8")
                with self.assertRaisesRegex(BuildError, "contest.yml|contest_password") as err:
                    scan_bank(self.bank)
                self.assertNotIn("secret-value", str(err.exception))
        self.config.write_text(base + 'contest_password: "0123"', encoding="utf-8")
        self.assertEqual(scan_bank(self.bank)[1]["1"]["contest_password"], "0123")

    def test_sample_schema_and_types(self):
        problems, contests = scan_bank(self.bank)
        self.assertEqual(set(problems), {"1", "2"})
        self.assertEqual(problems["1"]["type"], "default")
        self.assertEqual(problems["2"]["type"], "interactive")
        self.assertEqual(contests["1"]["problems"], [1, 2])

    def test_requires_sample_generator(self):
        (self.bank / "problems/1/gen_sample.sh").unlink()
        with self.assertRaisesRegex(BuildError, "gen_sample.sh"):
            scan_bank(self.bank)

    def test_statement_cannot_expose_generation_tools(self):
        folder = self.bank / "problems/1"
        for name in ("generator.cpp", "validator.cpp", "gen_common.sh"):
            with self.subTest(name=name):
                (folder / name).write_text("private", encoding="utf-8")
                (folder / "statement.md").write_text(f"[link]({name})", encoding="utf-8")
                with patch.dict(os.environ, BUILD_STATE_KEY=base64.b64encode(os.urandom(32)).decode(), ADMIN_PASSWORD="admin"):
                    with self.assertRaisesRegex(BuildError, "private tools"):
                        build(Namespace(bank=self.bank, site=self.root / "site", state=self.root / "state.enc",
                                        secrets=None, public_tags=False, encrypted_archive=None, refresh_contest=[]))

    def test_samples_require_complete_pairs(self):
        folder = self.bank / "problems/1/sample"
        folder.mkdir()
        with self.assertRaisesRegex(ValueError, "no sample pairs"):
            package_samples(self.bank, ["1"])
        (folder / "01.in").write_bytes(b"1 2")
        with self.assertRaisesRegex(ValueError, "01.ans"):
            package_samples(self.bank, ["1"])
        self.assertFalse((self.bank / "sample.zip").exists())

    def test_legacy_type_defaults_to_default(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "contests").mkdir()
            folder = root / "problems" / "4"
            folder.mkdir(parents=True)
            (folder / "problem.yml").write_text("title: Legacy\ntime_limit: 1\nmemory_limit: 1\ntags: []\nfile_io: ''\n", encoding="utf-8")
            (folder / "statement.md").write_text("# Legacy", encoding="utf-8")
            (folder / "gen.sh").write_text("#!/bin/sh\n", encoding="utf-8")
            (folder / "gen_sample.sh").write_text("#!/bin/sh\n", encoding="utf-8")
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
            (folder / "gen_sample.sh").write_text("#!/bin/sh\n", encoding="utf-8")
            with self.assertRaisesRegex(BuildError, "invalid type"):
                scan_bank(root)

    def test_contest_table_order_and_markdown_exclusions(self):
        problems, contests = scan_bank(self.bank)
        cfgs = [{"letter": letter(i), "config": problems[str(pid)],
                 "statement": (self.bank / "problems" / str(pid) / "statement.md").read_bytes()}
                for i, pid in enumerate(contests["1"]["problems"], 1)]
        text = build_contest_markdown(contests["1"]["title"], "## Rules\nSafe", cfgs)
        self.assertLess(text.index("| A |"), text.index("| B |"))
        self.assertIn("stdin", text)
        self.assertIn("tree.in", text)
        self.assertIn("## B. Paths in a Tree", text)
        self.assertNotIn("内部备注", text)

    def test_markdown_fences_and_heading_depth(self):
        fence = "~~~~text\n## code\n~~~\n# still code\n~~~~"
        source = "# Title\n\n## C#\n### Sample\n###### Detail\n" + fence
        self.assertEqual(adjust_statement_headings(source, "Title"),
                         "### C#\n#### Sample\n###### Detail\n" + fence)

    def test_solutions_follow_contest_and_filename_order(self):
        entries = [{"letter": letter(i), "problem_id": pid, "config": {"title": pid}}
                   for i, pid in enumerate(["2", "1"], 1)]
        docs = {"1": {}, "2": {"02.md": "## 第二种", "01.md": "# 第一种\n## 分析\n![图](a.png)"}}
        result = build_solutions("比赛", entries, docs)
        self.assertEqual(result, "# 比赛 题解汇总\n\n## A. 2\n\n### 第一种\n#### 分析\n"
                         "![图](problems/A/editorials/a.png)\n\n### 02\n\n#### 第二种\n\n"
                         "## B. 1\n\n暂无题解。\n")

    def test_rebuild_in_admin_package(self):
        for name in ("sample", "data"):
            generated = self.bank / "problems/1" / name
            generated.mkdir()
            (generated / "ignored.in").write_bytes(b"generated")
        folder = self.bank / "problems/1/editorials"
        folder.mkdir()
        (folder / "solution.md").write_text("# 方法一\n## 思路\nprivate solution", encoding="utf-8")
        site = self.root / "site"
        args = Namespace(bank=self.bank, site=site, state=self.root / "state.enc", secrets=None, legacy_export=True,
                         public_tags=True, encrypted_archive=None, refresh_contest=[], html_site=None)
        with patch.dict(os.environ, BUILD_STATE_KEY=base64.b64encode(os.urandom(32)).decode(), ADMIN_PASSWORD="admin"):
            build(args)
        data = site / "data"

        def manifest(url, password):
            return json.loads(decrypt_envelope(json.loads((data / url).read_bytes()),
                                               password.encode(), password_wrapped=True))

        def unpack(ref):
            return decrypt_envelope(json.loads((data / ref["url"]).read_bytes()),
                                    base64.b64decode(ref["key"]), password_wrapped=False)

        index = json.loads((data / "index.json").read_bytes())
        admin = manifest(json.loads((data / "admin.json").read_bytes())["manifest"], "admin")
        student = manifest(index["contests"][0]["manifest"], DEMO_PASSWORD)
        c = admin["contests"]["1"]
        package = self.root / "package"

        def extract(dest, refs):
            for name, ref in refs.items():
                path = dest / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(unpack(ref))

        extract(package, c["files_resources"])
        for item in c["problems"]:
            extract(package / "problems" / item["letter"],
                    admin["problems"][str(item["problem_id"])]["file_resources"])
        solutions = (package / "sol.md").read_bytes()
        self.assertNotIn("gen_sample.sh", json.dumps(student))
        self.assertTrue((package / "problems/A/gen_sample.sh").is_file())
        self.assertFalse((package / "problems/A/sample").exists())
        self.assertFalse((package / "problems/A/data").exists())
        self.assertIn("bash gen_sample.sh", (package / "build.sh").read_text())
        self.assertIn(b"private solution", solutions)
        self.assertNotIn("sol.md", json.dumps(student))
        self.assertNotIn(c["files_resources"]["sol.md"]["key"], json.dumps(student))
        statement = unpack(student["statement"])
        self.assertNotIn(b"private solution", statement)
        self.assertEqual((package / "statement.md").read_bytes(), statement)
        (package / "statement.md").unlink()
        (package / "sol.md").unlink()
        subprocess.run([sys.executable, str(package / "rebuild_statement.py")], cwd=self.root, check=True)
        self.assertEqual((package / "statement.md").read_bytes(), statement)
        self.assertEqual((package / "sol.md").read_bytes(), solutions)
        self.assertFalse((package / "sample.zip").exists())
        for label in ("A", "B"):
            sample = package / "problems" / label / "sample"
            sample.mkdir()
            (sample / "01.in").write_bytes(label.encode())
            (sample / "01.ans").write_bytes(b"answer")
            (sample / "private.cpp").write_bytes(b"private")
        subprocess.run([sys.executable, str(package / "rebuild_statement.py"), "--samples"], check=True)
        with zipfile.ZipFile(package / "sample.zip") as z:
            self.assertEqual(set(z.namelist()), {"A/01.in", "A/01.ans", "B/01.in", "B/01.ans"})
            self.assertEqual(z.read("B/01.in"), b"B")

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
        admin_password, contest_password = "fixture-admin", DEMO_PASSWORD
        bank, site = self.bank, self.root / "site"
        secrets_file = self.root / "secrets.json"
        secrets_file.write_text(json.dumps({"admin_password": admin_password}), encoding="utf-8")
        archive = bank / ".training-state"
        archive.mkdir()
        (archive / "unexpected.txt").write_text("private", encoding="utf-8")
        args = Namespace(bank=bank, site=site, state=archive / "state.enc", secrets=secrets_file, legacy_export=True,
                         public_tags=False, encrypted_archive=None, refresh_contest=[], html_site=None)
        key = base64.b64encode(os.urandom(32)).decode("ascii")
        with patch.dict(os.environ, BUILD_STATE_KEY=key, ADMIN_PASSWORD=""):
            build(args)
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
            args.site = self.root / "clean-runner"
            args.issue_snapshot = self.root / "issues.json"
            snapshot = {"fetched_at": "2026-12-20T00:00:00Z", "issues": [
                {"title": "Astra · 加密评价 v1", "body": "astra-review-v1:encrypted-fixture",
                 "number": 42, "state": "open", "created_at": "2026-12-20",
                 "user": {"id": 1, "login": "reviewer", "type": "User"}}
            ]}
            args.issue_snapshot.write_text(json.dumps(snapshot), encoding="utf-8")
            build(args)
            data = args.site / "data"
            self.assertFalse((data / "state.enc").exists())
            self.assertFalse((data / "unexpected.txt").exists())
            self.assertTrue((data / contest_manifest["problems"][0]["resources"]["statement"]["url"]).is_file())
            index_after = json.loads((data / "index.json").read_text(encoding="utf-8"))
            self.assertEqual(index_after["contests"][0]["manifest"], contest_url)
            contest_env_after = json.loads((data / contest_url).read_text(encoding="utf-8"))
            self.assertEqual(json.loads(decrypt_envelope(contest_env_after, contest_password.encode(), password_wrapped=True)), contest_manifest)
            admin_pointer = json.loads((data / "admin.json").read_text(encoding="utf-8"))
            self.assertEqual(json.loads((data / "admin-v2.json").read_bytes()), admin_pointer)
            self.assertEqual(json.loads((data / "admin-v3.json").read_bytes()), admin_pointer)
            admin_env = json.loads((data / admin_pointer["manifest"]).read_text(encoding="utf-8"))
            admin_manifest = json.loads(decrypt_envelope(admin_env, admin_password.encode(), password_wrapped=True))
            self.assertEqual(admin_manifest["issue_snapshot"], snapshot)
            self.assertFalse(any(b"encrypted-fixture" in path.read_bytes() for path in data.rglob("*") if path.is_file()))
            methods_key = admin_manifest["methods_key"]
            self.assertEqual(len(base64.b64decode(methods_key)), 32)
            self.assertNotIn(methods_key, json.dumps(contest_manifest))
            self.assertNotIn(methods_key, json.dumps(index_after))
            first = json.loads((site / "data/admin.json").read_bytes())
            first_env = json.loads((site / "data" / first["manifest"]).read_bytes())
            first_admin = json.loads(decrypt_envelope(first_env, admin_password.encode(), password_wrapped=True))
            self.assertEqual(first_admin["methods_key"], methods_key)
            self.assertIn("solution.cpp", admin_manifest["problems"]["1"]["files"])
            self.assertEqual(set(admin_manifest["tag_list"]), {"序列", "前缀和", "树", "深度优先搜索"})
            with self.assertRaises(CryptoError):
                decrypt_envelope(admin_env, contest_password.encode(), password_wrapped=True)

            admin_contest = admin_manifest["contests"]["1"]
            self.assertNotIn("contest_password", admin_contest["config"])
            config_ref = admin_contest["files_resources"]["contest.yml"]
            exported = decrypt_envelope(json.loads((data / config_ref["url"]).read_bytes()),
                                        base64.b64decode(config_ref["key"]), password_wrapped=False)
            self.assertEqual(yaml.safe_load(exported), {"title": "Training", "problems": [1, 2]})
            self.assertNotIn(contest_password, json.dumps(contest_manifest))
            for path in data.rglob("*"):
                if path.is_file():
                    self.assertNotIn(contest_password.encode(), path.read_bytes())

            cfg = yaml.safe_load(self.config.read_bytes())
            cfg["contest_password"] = "new-test-password"
            self.config.write_text(yaml.safe_dump(cfg), encoding="utf-8")
            build(args)
            new_url = json.loads((data / "index.json").read_bytes())["contests"][0]["manifest"]
            self.assertNotEqual(new_url, contest_url)
            self.assertFalse((data / contest_url).exists())
            env = json.loads((data / new_url).read_bytes())
            with self.assertRaises(CryptoError):
                decrypt_envelope(env, contest_password.encode(), password_wrapped=True)
            self.assertEqual(json.loads(decrypt_envelope(env, b"new-test-password", password_wrapped=True)),
                             contest_manifest)
            args.refresh_contest = ["1"]
            build(args)
            self.assertNotEqual(json.loads((data / "index.json").read_bytes())["contests"][0]["manifest"], new_url)
            args.legacy_export = False
            (data / "scores.json").write_text("{}")
            build(args)
            self.assertFalse((data / "index.json").exists())
            self.assertFalse((data / "scores.json").exists())
            self.assertFalse(list((data / "manifests/contests").glob("*.enc")))
            self.assertTrue((data / "admin-v2.json").is_file())

    def test_contest_config_cannot_be_a_reading_attachment(self):
        self.config.with_name("contest.md").write_text("[config](./contest.yml)", encoding="utf-8")
        with patch.dict(os.environ, BUILD_STATE_KEY=base64.b64encode(os.urandom(32)).decode(), ADMIN_PASSWORD="admin"):
            with self.assertRaisesRegex(BuildError, "cannot link private"):
                build(Namespace(bank=self.bank, site=self.root / "site", state=self.root / "state.enc",
                                secrets=None, public_tags=False, encrypted_archive=None, refresh_contest=[]))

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
