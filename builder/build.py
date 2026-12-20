#!/usr/bin/env python3
"""Validate a problem bank and publish only encrypted resources."""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import re
import shutil
import stat
import sys
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from .crypto import b64, encode_envelope, password_envelope, resource_envelope

ID_RE = re.compile(r"^[1-9][0-9]*$")
TYPES = {"default", "interactive", "submit_answer", "communication"}
MAX_FILE_BYTES = 64 * 1024 * 1024
IGNORED_DIRS = {".git", ".hg", ".svn", "__pycache__", "node_modules", ".venv", "venv", "build", "dist", "target"}
IGNORED_NAMES = {".env", ".env.local", ".env.production", "secrets.json", "private-secrets.json", "credentials.json", "service-account.json", "id_rsa", "id_ed25519"}


class BuildError(Exception):
    pass


def fail(message: str) -> None:
    raise BuildError(message)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def dump_json(data: Any) -> bytes:
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


class ContestLoader(yaml.SafeLoader):
    """Reject ambiguous keys and aliases into public fields."""

    def construct_mapping(self, node, deep=False):
        keys = [self.construct_scalar(key) for key, _ in node.value]
        if len(keys) != len(set(keys)):
            raise yaml.YAMLError("duplicate key")
        return super().construct_mapping(node, deep)

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise yaml.YAMLError("alias")
        return super().compose_node(parent, index)


def load_yaml(path: Path) -> dict[str, Any]:
    try:
        loader = ContestLoader if path.name == "contest.yml" else yaml.SafeLoader
        value = yaml.load(path.read_text(encoding="utf-8"), Loader=loader)
    except (OSError, UnicodeError, yaml.YAMLError, ValueError) as exc:
        if path.name == "contest.yml":
            # PyYAML diagnostics can include the password line in public CI logs.
            fail(f"{path}: invalid UTF-8 YAML (use unique keys, no aliases and a quoted password)")
        fail(f"{path}: cannot read valid UTF-8 YAML: {exc}")
    if not isinstance(value, dict):
        fail(f"{path}: expected a YAML mapping")
    return value


def require_exact_keys(obj: dict, expected: set[str], path: Path) -> None:
    extra = set(obj) - expected
    missing = expected - set(obj)
    if extra or missing:
        fail(f"{path}: keys must be {sorted(expected)}; missing={sorted(missing)}, extra={sorted(extra)}")


def validate_problem(pid: str, root: Path) -> dict:
    if not ID_RE.fullmatch(pid):
        fail(f"Invalid problem directory name: {pid!r}; use an unpadded positive integer")
    folder = root / "problems" / pid
    for name in ("problem.yml", "statement.md", "gen.sh"):
        p = folder / name
        if not p.is_file() or p.is_symlink():
            fail(f"Problem {pid}: missing or unsafe required file {p.relative_to(root)}")
    cfg = load_yaml(folder / "problem.yml")
    if "type" not in cfg:
        cfg["type"] = "default"
    require_exact_keys(cfg, {"title", "type", "time_limit", "memory_limit", "tags", "file_io"}, folder / "problem.yml")
    if not isinstance(cfg["title"], str) or not cfg["title"].strip():
        fail(f"Problem {pid}: title must be a non-empty string")
    if not isinstance(cfg["type"], str) or cfg["type"] not in TYPES:
        fail(f"Problem {pid}: invalid type {cfg['type']!r}; expected one of {sorted(TYPES)}")
    for field in ("time_limit", "memory_limit"):
        if type(cfg[field]) is not int or cfg[field] <= 0:
            fail(f"Problem {pid}: {field} must be a positive integer")
    if not isinstance(cfg["tags"], list) or any(not isinstance(t, str) for t in cfg["tags"]):
        fail(f"Problem {pid}: tags must be a list of strings")
    if not isinstance(cfg["file_io"], str) or (cfg["file_io"] and ("/" in cfg["file_io"] or "\\" in cfg["file_io"])):
        fail(f"Problem {pid}: file_io must be empty or a plain basename")
    return cfg


def scan_bank(root: Path) -> tuple[dict, dict]:
    problems: dict[str, dict] = {}
    contests: dict[str, dict] = {}
    for base, kind in ((root / "problems", "problem"), (root / "contests", "contest")):
        if not base.is_dir():
            fail(f"Bank directory not found: {base}")
        for folder in sorted(base.iterdir(), key=lambda p: int(p.name) if p.name.isdecimal() else 0):
            if not folder.is_dir():
                continue
            if folder.is_symlink():
                fail(f"Refusing symlink {kind} directory: {folder}")
            if not ID_RE.fullmatch(folder.name):
                fail(f"Invalid {kind} directory name {folder.name!r}; use an unpadded positive integer")
            if kind == "problem":
                problems[folder.name] = validate_problem(folder.name, root)
            else:
                yml = folder / "contest.yml"
                if not yml.is_file() or yml.is_symlink():
                    fail(f"Contest {folder.name}: missing contest.yml")
                cfg = load_yaml(yml)
                if set(cfg) != {"title", "problems", "contest_password"}:
                    fail(f"{yml}: expected exactly title, problems and contest_password")
                if not isinstance(cfg["title"], str) or not cfg["title"].strip():
                    fail(f"Contest {folder.name}: title must be a non-empty string")
                if not isinstance(cfg["contest_password"], str) or not cfg["contest_password"].strip():
                    fail(f"Contest {folder.name}: contest_password must be a non-empty string")
                if "\n" in cfg["contest_password"] or "\r" in cfg["contest_password"]:
                    fail(f"Contest {folder.name}: contest_password must fit on one line")
                if cfg["contest_password"] == cfg["title"]:
                    fail(f"Contest {folder.name}: contest_password cannot be the public title")
                if not isinstance(cfg["problems"], list) or any(type(x) is not int or x <= 0 for x in cfg["problems"]):
                    fail(f"Contest {folder.name}: problems must be an ordered list of positive integers")
                missing = [str(n) for n in cfg["problems"] if str(n) not in problems]
                if missing:
                    fail(f"Contest {folder.name}: references missing problem(s): {', '.join(missing)}")
                for name in ("contest.md",):
                    if not (folder / name).is_file():
                        fail(f"Contest {folder.name}: missing {name}")
                contests[folder.name] = cfg
    return problems, contests


def letter(index: int) -> str:
    result = ""
    while index:
        index, digit = divmod(index - 1, 26)
        result = chr(65 + digit) + result
    return result


def file_io_labels(cfg: dict) -> tuple[str, str]:
    return (f"{cfg['file_io']}.in", f"{cfg['file_io']}.out") if cfg["file_io"] else ("stdin", "stdout")


def resolve_statement_assets(statement: str) -> set[str]:
    """Only explicitly linked relative Markdown resources are student-facing."""
    refs = set()
    for match in re.finditer(r"!?\[[^\]]*\]\((<[^>]+>|[^)\s]+)(?:\s+[^)]*)?\)", statement):
        ref = match.group(1).strip().strip("<>")
        if re.match(r"^(?:[a-z]+:|//|#)", ref, re.I):
            continue
        ref = ref.split("#", 1)[0].split("?", 1)[0]
        p = PurePosixPath(ref.replace("\\", "/"))
        if p.is_absolute() or ".." in p.parts or not p.parts:
            fail(f"Unsafe relative statement attachment path: {ref!r}")
        refs.add(p.as_posix())
    return refs


def read_regular_file(root: Path, path: Path) -> bytes:
    try:
        mode = path.lstat().st_mode
    except OSError as exc:
        fail(f"Cannot inspect {path}: {exc}")
    if not stat.S_ISREG(mode):
        fail(f"Refusing non-regular file or symlink: {path}")
    if path.stat().st_size > MAX_FILE_BYTES:
        fail(f"File exceeds {MAX_FILE_BYTES // (1024 * 1024)} MiB; handle manually: {path}")
    try:
        return path.read_bytes()
    except OSError as exc:
        fail(f"Cannot read {path}: {exc}")


def collect_tree(root: Path, folder: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for current, dirnames, filenames in os.walk(folder, topdown=True, followlinks=False):
        cur = Path(current)
        for d in list(dirnames):
            dp = cur / d
            if dp.is_symlink():
                fail(f"Refusing symlink directory in problem resource tree: {dp}")
            if d in IGNORED_DIRS:
                dirnames.remove(d)
        for name in sorted(filenames):
            path = cur / name
            rel = path.relative_to(folder).as_posix()
            if name.lower() in IGNORED_NAMES or name.lower().endswith((".exe", ".o", ".obj", ".ans", ".pem", ".p12", ".pfx")):
                continue
            data = read_regular_file(root, path)
            files[rel] = data
    return files


def build_contest_markdown(title: str, contest_md: str, entries: list[dict]) -> str:
    lines = [f"# {title}", "", namespace_markdown_assets(contest_md.strip(), "contest-assets/"), "", "## 题目信息", "",
             "| 题号 | 题目名称 | 时间限制 | 空间限制 | 输入文件 | 输出文件 |",
             "|---|---|---:|---:|---|---|"]
    for p in entries:
        inp, out = file_io_labels(p["config"])
        vals = [p["letter"], p["config"]["title"], f"{p['config']['time_limit']} ms",
                f"{p['config']['memory_limit']} KB", inp, out]
        lines.append("| " + " | ".join(str(v).replace("|", "\\|").replace("\n", " ") for v in vals) + " |")
    for p in entries:
        md = adjust_statement_headings(p["statement"].decode("utf-8").strip(), p["config"]["title"])
        lines.extend(["", f"## {p['letter']}. {p['config']['title']}", "", namespace_images(md, f"problems/{p['letter']}/"), ""])
    return "\n".join(lines).rstrip() + "\n"


def adjust_statement_headings(markdown: str, title: str) -> str:
    """Remove a redundant leading H1 and lower other headings one level."""
    output, in_fence, removed_title = [], False, False
    for line in markdown.splitlines():
        fence = re.match(r"^\s{0,3}(```+|~~~+)", line)
        if fence:
            in_fence = not in_fence
            output.append(line)
            continue
        match = re.match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", line)
        if match and not in_fence:
            level, heading = len(match.group(1)), match.group(2).strip()
            if not removed_title and level == 1 and heading.casefold() == title.casefold():
                removed_title = True
                continue
            output.append("#" * min(level + 1, 6) + " " + heading)
        else:
            output.append(line)
    return "\n".join(output)


def namespace_images(markdown: str, prefix: str) -> str:
    def replace(match):
        alt, url = match.group(1), match.group(2).strip()
        if re.match(r"^(?:[a-z]+:|//|#)", url, re.I):
            return match.group(0)
        bare = url.strip("<>")
        suffix = ""
        for sep in ("?", "#"):
            if sep in bare:
                bare, tail = bare.split(sep, 1)
                suffix += sep + tail
        return f"![{alt}]({prefix}{bare}{suffix})"
    return re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", replace, markdown)


def namespace_markdown_assets(markdown: str, prefix: str) -> str:
    """Namespace relative images and linked reading attachments."""
    result = namespace_images(markdown, prefix)
    pattern = re.compile(r"(?<!!)\[([^\]]*)\]\((<[^>]+>|[^)]+)\)")
    def replace(match):
        label, raw = match.group(1), match.group(2).strip()
        if re.match(r"^(?:[a-z]+:|//|#)", raw, re.I):
            return match.group(0)
        return f"[{label}]({prefix}{raw.strip('<>')})"
    return pattern.sub(replace, result)


def read_password(name: str, env_name: str, secret_file: Path | None) -> str:
    value = os.environ.get(env_name)
    if value and value.strip():
        return value
    if secret_file and secret_file.is_file():
        try:
            secrets = json.loads(secret_file.read_text(encoding="utf-8"))
            value = secrets.get(name)
        except Exception as exc:
            fail(f"Unable to read local secret file {secret_file}: {exc}")
    if not isinstance(value, str) or not value.strip():
        fail(f"Missing secret {name}: set environment variable {env_name} or local ignored secrets.json")
    return value


def write_private_state(path: Path, state: dict, key: bytes) -> None:
    """Store cache fingerprints and raw resource keys only inside AES-GCM ciphertext."""
    nonce = os.urandom(12)
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    payload = AESGCM(key).encrypt(nonce, dump_json(state), b"training-builder-state:v1")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(dump_json({"version": 1, "nonce": b64(nonce), "ciphertext": b64(payload)}))
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(path)


def read_private_state(path: Path, key: bytes) -> dict:
    if not path.exists():
        return {"version": 1, "resources": {}, "manifests": {}}
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        plain = AESGCM(key).decrypt(base64.b64decode(record["nonce"], validate=True),
                                   base64.b64decode(record["ciphertext"], validate=True), b"training-builder-state:v1")
        state = json.loads(plain)
        if state.get("version") != 1:
            fail("Encrypted state has unsupported version")
        return state
    except BuildError:
        raise
    except Exception as exc:
        fail(f"Cannot decrypt private build state {path}; verify BUILD_STATE_KEY and backups: {exc}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bank", type=Path, default=Path("problem-bank"))
    parser.add_argument("--site", type=Path, default=Path("site"))
    parser.add_argument("--state", type=Path, default=Path(".training-cache/state.enc"))
    parser.add_argument("--encrypted-archive", type=Path,
                        help="Private directory for immutable encrypted resource blobs (no plaintext or keys)")
    parser.add_argument("--refresh-contest", action="append", default=[], metavar="ID",
                        help="Explicitly refresh a contest's pinned reading-resource snapshot (repeatable)")
    parser.add_argument("--html-site", type=Path,
                        help="Optional Pages publish repository directory; populated only after a successful encrypted build")
    parser.add_argument("--secrets", type=Path, default=Path("secrets.json"))
    parser.add_argument("--public-tags", action="store_true", help="Publish tags to Guest metadata (not recommended by default)")
    args = parser.parse_args()
    try:
        build(args)
        return 0
    except BuildError as exc:
        print(f"Build error: {exc}", file=sys.stderr)
        return 2


def put(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def seal_resource(data: bytes, identity: str, state: dict, data_dir: Path,
                  archive_dir: Path | None = None) -> dict:
    digest = sha(data)
    # Key the reusable blob registry by both logical resource and content digest.
    # Old versions remain addressable in encrypted state for locked contest manifests.
    version_id = f"{identity}@{digest}"
    prior = state["resources"].get(version_id)
    if prior and prior.get("sha256") == digest:
        key = base64.b64decode(prior["key"], validate=True)
        relative = prior["url"]
        encrypted_path = data_dir / relative
        archived_path = archive_dir / relative if archive_dir else None
        if len(key) == 32 and not encrypted_path.is_file() and archived_path and archived_path.is_file():
            put(encrypted_path, archived_path.read_bytes())
        if len(key) == 32 and encrypted_path.is_file():
            return {"url": relative, "key": prior["key"], "sha256": digest,
                    "encrypted_sha256": sha(encrypted_path.read_bytes())}
    key = os.urandom(32)
    envelope_bytes = encode_envelope(resource_envelope(data, key))
    blob = sha(envelope_bytes)
    relative = f"resources/{blob[:2]}/{blob}.enc"
    put(data_dir / relative, envelope_bytes)
    if archive_dir:
        put(archive_dir / relative, envelope_bytes)
    state["resources"][version_id] = {"sha256": digest, "key": b64(key), "url": relative}
    return {"url": relative, "key": b64(key), "sha256": digest, "encrypted_sha256": blob}


def restore_snapshot(value: Any, data_dir: Path, archive_dir: Path) -> None:
    """Only recover blobs referenced by the locked contest, never the whole archive."""
    if isinstance(value, list):
        for item in value:
            restore_snapshot(item, data_dir, archive_dir)
    elif isinstance(value, dict):
        if "encrypted_sha256" in value and "url" in value and "key" in value:
            digest = value["encrypted_sha256"]
            rel = value["url"]
            if not re.fullmatch(r"[0-9a-f]{64}", digest) or rel != f"resources/{digest[:2]}/{digest}.enc":
                fail("Invalid snapshot resource path")
            target = data_dir / rel
            if not target.exists():
                src = archive_dir / rel
                if not src.is_file() or src.is_symlink():
                    fail(f"Missing snapshot resource: {rel}")
                blob = src.read_bytes()
                if sha(blob) != digest:
                    fail(f"Damaged snapshot resource: {rel}")
                put(target, blob)
        else:
            for item in value.values():
                restore_snapshot(item, data_dir, archive_dir)


def make_admin_archive(files: dict[str, bytes], problem_id: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for name, data in sorted(files.items()):
            p = PurePosixPath(name)
            if p.is_absolute() or ".." in p.parts or "\\" in name:
                fail(f"Unsafe path in administrator archive: {name!r}")
            # A wall-clock ZIP timestamp would change every scheduled build.
            info = zipfile.ZipInfo(f"{problem_id}/{p.as_posix()}")
            info.create_system = 3
            zf.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
    return buf.getvalue()


def contest_build_scripts(problem_letters: list[str]) -> tuple[bytes, bytes]:
    py = r'''#!/usr/bin/env python3
"""Regenerate contest statement.md from the local contest files."""
import sys
from pathlib import Path
try:
    import yaml
except ImportError:
    raise SystemExit("Missing PyYAML. Install it with: python -m pip install PyYAML")
root = Path(__file__).resolve().parent
cfg = yaml.safe_load((root / "contest.yml").read_text(encoding="utf-8"))
letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
def label(i):
    s = ""
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s
rows = []
for i, number in enumerate(cfg["problems"], 1):
    letter = label(i)
    p = root / "problems" / letter
    meta = yaml.safe_load((p / "problem.yml").read_text(encoding="utf-8"))
    io = meta.get("file_io", "")
    rows.append((letter, meta["title"], meta["time_limit"], meta["memory_limit"], io + ".in" if io else "stdin", io + ".out" if io else "stdout", p / "statement.md"))
parts = ["# " + cfg["title"], "", (root / "contest.md").read_text(encoding="utf-8").strip(), "", "## 题目信息", "", "| 题号 | 题目名称 | 时间限制 | 空间限制 | 输入文件 | 输出文件 |", "|---|---|---:|---:|---|---|"]
for row in rows:
    parts.append("| " + " | ".join(str(v).replace("|", "\\|") for v in row[:6]) + " |")
for letter, title, _, _, _, _, path in rows:
    md = path.read_text(encoding="utf-8").strip()
    out = []
    fenced = False
    removed = False
    for line in md.splitlines():
        if line.lstrip().startswith("```") or line.lstrip().startswith("~~~"):
            fenced = not fenced
            out.append(line)
            continue
        m = __import__("re").match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", line)
        if m and not fenced:
            level, heading = len(m.group(1)), m.group(2).strip()
            if level == 1 and heading.casefold() == title.casefold() and not removed:
                removed = True
                continue
            out.append("#" * min(level + 1, 6) + " " + heading)
        else:
            out.append(line)
    md = "\n".join(out)
    import re
    md = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", lambda m: "![" + m.group(1) + "](problems/" + letter + "/" + m.group(2) + ")" if not re.match(r"^(?:[a-z]+:|//|#)", m.group(2), re.I) else m.group(0), md)
    parts += ["", f"## {letter}. {title}", "", md]
(root / "statement.md").write_text("\n".join(parts).rstrip() + "\n", encoding="utf-8")
'''.encode("utf-8")
    sh_lines = ["#!/usr/bin/env bash", "set -euo pipefail", 'ROOT="$(cd "$(dirname "$0")" && pwd)"']
    for letter in problem_letters:
        sh_lines += [f'echo "Building {letter}..."', f'(cd "$ROOT/problems/{letter}" && bash gen.sh) || {{ echo "gen.sh failed for problem {letter}" >&2; exit 1; }}']
    sh_lines += ['python3 "$ROOT/rebuild_statement.py"', 'echo "Build finished."']
    return ("\n".join(sh_lines) + "\n").encode(), py


def build(args: argparse.Namespace) -> None:
    root = args.bank.resolve()
    site = args.site.resolve()
    data_dir = site / "data"
    if not root.is_dir():
        fail(f"Problem bank not found: {root}")
    if data_dir.is_symlink():
        fail(f"Refusing to write generated data through a symlink: {data_dir}")
    problems, contests = scan_bank(root)
    if not problems:
        fail("No problem directories found")
    state_key_raw = os.environ.get("BUILD_STATE_KEY", "")
    try:
        state_key = base64.b64decode(state_key_raw, validate=True)
    except Exception:
        fail("BUILD_STATE_KEY must be base64 encoding of 32 random bytes (generate with Python secrets.token_bytes)")
    if len(state_key) != 32:
        fail("BUILD_STATE_KEY must be base64 encoding of exactly 32 random bytes")
    state = read_private_state(args.state, state_key)
    # The bank stores immutable encrypted blobs only. Raw resource keys are held
    # exclusively inside state.enc (encrypted with BUILD_STATE_KEY).
    archive_dir = args.encrypted_archive or (root / ".training-state")
    if archive_dir.is_symlink():
        fail(f"Refusing encrypted archive symlink: {archive_dir}")
    original_state = sha(dump_json(state))
    admin_password = read_password("admin_password", "ADMIN_PASSWORD", args.secrets)
    contest_passwords = {cid: cfg.pop("contest_password") for cid, cfg in contests.items()}
    passwords = contest_passwords.values()
    if admin_password in passwords or len(set(passwords)) != len(passwords):
        fail("Use a different password for Admin and each contest")

    data_dir.mkdir(parents=True, exist_ok=True)
    public_problems = []
    admin_problem_meta: dict[str, Any] = {}
    statement_assets: dict[str, dict[str, bytes]] = {}
    problem_resource_refs: dict[str, dict[str, Any]] = {}
    problem_archives: dict[str, bytes] = {}

    for pid, cfg in problems.items():
        folder = root / "problems" / pid
        tree = collect_tree(root, folder)
        statement = tree.get("statement.md")
        if statement is None:
            fail(f"Problem {pid}: statement.md could not be packaged")
        try:
            statement_text = statement.decode("utf-8")
        except UnicodeDecodeError:
            fail(f"Problem {pid}: statement.md must be UTF-8")
        refs = resolve_statement_assets(statement_text)
        assets: dict[str, bytes] = {}
        for ref in refs:
            if ref not in tree:
                fail(f"Problem {pid}: statement references missing attachment {ref}")
            assets[ref] = tree[ref]
        statement_assets[pid] = assets
        refs_out = {}
        resource = seal_resource(statement, f"problem:{pid}:statement", state, data_dir, archive_dir)
        refs_out["statement"] = resource
        refs_out["attachments"] = {}
        for ref, blob in sorted(assets.items()):
            refs_out["attachments"][ref] = seal_resource(blob, f"problem:{pid}:attachment:{ref}", state, data_dir, archive_dir)
        problem_resource_refs[pid] = refs_out
        package_tree = dict(tree)
        common_dir = root / "common"
        if common_dir.is_dir():
            for common in common_dir.glob("**/*"):
                if common.is_symlink():
                    fail(f"Refusing common dependency symlink: {common}")
                if common.is_file():
                    package_tree[f"common/{common.relative_to(common_dir).as_posix()}"] = read_regular_file(root, common)
        archive = make_admin_archive(package_tree, pid)
        problem_archives[pid] = archive
        admin_blob = seal_resource(archive, f"problem:{pid}:admin-zip", state, data_dir, archive_dir)
        file_resources = {}
        for rel, blob in sorted(tree.items()):
            file_resources[rel] = seal_resource(blob, f"problem:{pid}:file:{rel}", state, data_dir, archive_dir)
        admin_problem_meta[pid] = {"config": cfg, "files": sorted(tree), "file_resources": file_resources,
                                   "resources": refs_out, "admin_archive": admin_blob}
        public_problems.append({"id": int(pid), "title": cfg["title"], "type": cfg["type"],
            "time_limit": cfg["time_limit"], "memory_limit": cfg["memory_limit"],
            **({"tags": cfg["tags"]} if args.public_tags else {})})

    public_contests = []
    contest_admin_meta = {}
    refresh_ids = set(args.refresh_contest)
    unknown_refresh = refresh_ids - set(contests)
    if unknown_refresh:
        fail(f"--refresh-contest references unknown contest id(s): {', '.join(sorted(unknown_refresh))}")
    contest_locks = state.setdefault("contest_locks", {})
    for cid, cfg in contests.items():
        folder = root / "contests" / cid
        contest_md = read_regular_file(root, folder / "contest.md")
        try:
            contest_md_text = contest_md.decode("utf-8")
        except UnicodeDecodeError:
            fail(f"Contest {cid}: contest.md must be UTF-8")
        contest_tree = collect_tree(root, folder)
        # Only an export-safe config may enter attachment maps or Admin ZIPs.
        contest_tree["contest.yml"] = yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False).encode("utf-8")
        contest_attachment_refs = resolve_statement_assets(contest_md_text)
        contest_attachments = {}
        for ref in contest_attachment_refs:
            if ref.casefold() in {"contest.yml", "readme.md"}:
                fail(f"Contest {cid}: contest.md cannot link private configuration or notes")
            if ref not in contest_tree:
                fail(f"Contest {cid}: contest.md references missing attachment {ref}")
            contest_attachments[ref] = seal_resource(contest_tree[ref], f"contest:{cid}:attachment:{ref}", state, data_dir, archive_dir)
        try:
            entries = [{"letter": letter(i), "problem_id": str(num), "config": problems[str(num)],
                        "statement": (root / "problems" / str(num) / "statement.md").read_bytes()}
                       for i, num in enumerate(cfg["problems"], 1)]
        except OSError as exc:
            fail(f"Contest {cid}: cannot read problem statement: {exc}")
        full_statement = build_contest_markdown(cfg["title"], contest_md_text, entries).encode("utf-8")
        contest_statement = seal_resource(full_statement, f"contest:{cid}:statement", state, data_dir, archive_dir)
        contest_description = seal_resource(contest_md, f"contest:{cid}:contest-md", state, data_dir, archive_dir)
        entries_meta = []
        for entry in entries:
            pid = entry["problem_id"]
            entries_meta.append({"letter": entry["letter"], "problem_id": int(pid), "title": entry["config"]["title"],
                "time_limit": entry["config"]["time_limit"], "memory_limit": entry["config"]["memory_limit"],
                "file_io": entry["config"]["file_io"], "resources": problem_resource_refs[pid]})
        candidate_manifest = {"contest_id": int(cid), "title": cfg["title"], "contest_md": contest_description,
            "contest_attachments": contest_attachments, "statement": contest_statement, "problems": entries_meta}
        # Published contest reading resources are pinned in encrypted builder state.
        # Refresh requires an explicit --refresh-contest ID so source edits cannot
        # silently rewrite the historical contest snapshot.
        manifest_content = candidate_manifest
        if cid in contest_locks and cid not in refresh_ids:
            manifest_content = contest_locks[cid]["manifest"]
            restore_snapshot(manifest_content, data_dir, archive_dir)
        else:
            contest_locks[cid] = {"manifest": candidate_manifest,
                                  "pinned_at_source_hash": sha(dump_json(candidate_manifest))}
        pw = contest_passwords[cid]
        manifest_digest = sha(dump_json(manifest_content))
        old_manifest = state.get("manifests", {}).get(f"contest:{cid}", {})
        pw_fingerprint = hashlib.sha256(b"contest-password-fingerprint:v1\0" + pw.encode("utf-8")).hexdigest()
        old_manifest_path = data_dir / old_manifest.get("url", "")
        if (not old_manifest_path.is_file() and old_manifest.get("url")
                and (archive_dir / old_manifest["url"]).is_file()):
            put(old_manifest_path, (archive_dir / old_manifest["url"]).read_bytes())
        if old_manifest.get("content_sha256") == manifest_digest and old_manifest.get("password_fingerprint") == pw_fingerprint and old_manifest_path.is_file():
            manifest_resource = old_manifest["url"]
        else:
            env = password_envelope(dump_json(manifest_content), pw)
            raw = encode_envelope(env)
            blob = sha(raw)
            manifest_resource = f"manifests/contests/{cid}-{blob[:16]}.enc"
            put(data_dir / manifest_resource, raw)
            put(archive_dir / manifest_resource, raw)
            state.setdefault("manifests", {})[f"contest:{cid}"] = {"content_sha256": manifest_digest,
                "password_fingerprint": pw_fingerprint, "url": manifest_resource}
        public_contests.append({"id": int(cid), "title": manifest_content["title"],
                                "problem_count": len(manifest_content["problems"]),
                                "problems": [{"letter": p["letter"], "id": p["problem_id"],
                                              "title": p["title"]} for p in manifest_content["problems"]],
                                "manifest": manifest_resource})
        cfiles = contest_tree
        cfiles["statement.md"] = full_statement
        letters = [x["letter"] for x in entries]
        build_sh, rebuild_py = contest_build_scripts(letters)
        cfiles["build.sh"] = build_sh
        cfiles["rebuild_statement.py"] = rebuild_py
        root_files = {name: blob for name, blob in cfiles.items() if not name.startswith("problems/")}
        for common in (root / "common").glob("**/*") if (root / "common").is_dir() else []:
            if common.is_symlink():
                fail(f"Refusing common dependency symlink: {common}")
            if common.is_file():
                root_files[f"common/{common.relative_to(root / 'common').as_posix()}"] = read_regular_file(root, common)
        contest_file_resources = {rel: seal_resource(blob, f"contest:{cid}:file:{rel}", state, data_dir, archive_dir)
                                  for rel, blob in sorted(root_files.items())}
        for rel, ref in contest_attachments.items():
            contest_file_resources[f"contest-assets/{rel}"] = ref
        contest_problem_resources = []
        for entry in entries:
            pid, lab = entry["problem_id"], entry["letter"]
            contest_problem_resources.append({"letter": lab, "problem_id": int(pid)})
        cfiles_meta = {"files": sorted(root_files), "files_resources": contest_file_resources,
            "problems": contest_problem_resources, "resources": {
            "contest_readme": seal_resource(cfiles["README.md"], f"contest:{cid}:readme", state, data_dir, archive_dir) if "README.md" in cfiles else None,
            "statement": contest_statement,
            "contest_md": contest_description,
            "contest_attachments": contest_attachments,
            "admin_statement": seal_resource(full_statement, f"contest:{cid}:admin-statement", state, data_dir, archive_dir)}}
        contest_admin_meta[cid] = {"title": cfg["title"], "config": cfg, **cfiles_meta}

    index = {"version": 1, "site_title": "Training Archive", "problems": public_problems,
             "contests": public_contests, "public_tags": bool(args.public_tags)}
    put(data_dir / "index.json", dump_json(index))
    admin_manifest = {"version": 1, "problems": admin_problem_meta, "contests": contest_admin_meta,
                      "tag_list": sorted({tag for p in problems.values() for tag in p["tags"]})}
    admin_digest = sha(dump_json(admin_manifest))
    old = state.get("manifests", {}).get("admin", {})
    pw_hash = hashlib.sha256(b"admin-password-fingerprint:v1\0" + admin_password.encode("utf-8")).hexdigest()
    old_admin_path = data_dir / old.get("url", "")
    if not old_admin_path.is_file() and old.get("url") and (archive_dir / old["url"]).is_file():
        put(old_admin_path, (archive_dir / old["url"]).read_bytes())
    if old.get("content_sha256") == admin_digest and old.get("password_fingerprint") == pw_hash and old_admin_path.is_file():
        admin_url = old["url"]
    else:
        raw = encode_envelope(password_envelope(dump_json(admin_manifest), admin_password))
        blob = sha(raw)
        admin_url = f"manifests/admin-{blob[:16]}.enc"
        put(data_dir / admin_url, raw)
        put(archive_dir / admin_url, raw)
        state.setdefault("manifests", {})["admin"] = {"content_sha256": admin_digest,
            "password_fingerprint": pw_hash, "url": admin_url}
    put(data_dir / "admin.json", dump_json({"manifest": admin_url}))
    # Retire superseded password envelopes from repeated local builds, too.
    active = {admin_url, *(c["manifest"] for c in public_contests)}
    for path in (data_dir / "manifests").rglob("*.enc"):
        rel = path.relative_to(data_dir).as_posix()
        if rel not in active and re.fullmatch(r"manifests/(?:admin|contests/[1-9][0-9]*)-[0-9a-f]{16}\.enc", rel):
            path.unlink()
    if not args.state.exists() or sha(dump_json(state)) != original_state:
        write_private_state(args.state, state, state_key)
    if args.html_site:
        html_site = args.html_site.resolve()
        if html_site.is_symlink():
            fail(f"Refusing to publish through symlink site directory: {html_site}")
        if html_site.exists() and html_site != site:
            shutil.rmtree(html_site)
        html_site.mkdir(parents=True, exist_ok=True)
        # Explicitly publish only Vite's built frontend and encrypted data output.
        source_frontend = site.parent / "dist" if site.name == "public" else None
        if not source_frontend or not source_frontend.is_dir():
            fail("--html-site requires Vite output at <site>/../dist; build the frontend before publishing")
        for source in source_frontend.iterdir():
            target = html_site / source.name
            if source.is_dir():
                shutil.copytree(source, target)
            elif source.is_file() and not source.is_symlink():
                shutil.copy2(source, target)
        if (html_site / "data").exists():
            shutil.rmtree(html_site / "data")
        shutil.copytree(data_dir, html_site / "data")
    print(f"Built encrypted site data: {len(problems)} problem(s), {len(contests)} contest(s)")
    print("No gen.sh scripts were executed.")


if __name__ == "__main__":
    raise SystemExit(main())
