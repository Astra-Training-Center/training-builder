#!/usr/bin/env python3
"""Shared Markdown renderer, also shipped as rebuild_statement.py in Admin ZIPs."""
from __future__ import annotations

import argparse
import re
import zipfile
from pathlib import Path
from tempfile import NamedTemporaryFile

import yaml


def letter(index: int) -> str:
    result = ""
    while index:
        index, digit = divmod(index - 1, 26)
        result = chr(65 + digit) + result
    return result


def file_io_labels(cfg: dict) -> tuple[str, str]:
    return (f"{cfg['file_io']}.in", f"{cfg['file_io']}.out") if cfg["file_io"] else ("stdin", "stdout")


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
        lines.extend(["", f"## {p['letter']}. {p['config']['title']}", "", namespace_markdown_assets(md, f"problems/{p['letter']}/"), ""])
    return "\n".join(lines).rstrip() + "\n"


def markdown_lines(text: str):
    """Mark fenced code, including the fence lines themselves."""
    fence = ""
    for line in text.splitlines():
        if fence:
            yield line, True
            if re.fullmatch(r" {0,3}" + fence[0] + "{" + str(len(fence)) + r",}[ \t]*", line):
                fence = ""
        else:
            opener = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
            if opener:
                fence = opener.group(1)
            yield line, bool(fence)


def shift_headings(markdown: str, depth: int, title: str | None = None) -> str:
    output = []
    for line, code in markdown_lines(markdown):
        heading = None if code else re.match(r"^ {0,3}(#{1,6})[ \t]+(.+)$", line)
        if heading:
            level = len(heading[1])
            text = re.sub(r"[ \t]+#+[ \t]*$", "", heading[2]).strip()
            if title and not output and level == 1 and text.casefold() == title.casefold():
                continue
            line = "#" * min(6, level + depth) + " " + text
        output.append(line)
    return "\n".join(output).strip("\n")


def adjust_statement_headings(markdown: str, title: str) -> str:
    return shift_headings(markdown, 1, title)


def namespace_markdown_assets(markdown: str, prefix: str) -> str:
    pattern = re.compile(r"(!?\[[^\]]*\]\()(<[^>]+>|[^)\s]+)")

    def replace(match):
        raw = match[2]
        if re.match(r"(?:[a-z]+:|/|#)", raw.strip("<>"), re.I):
            return match[0]
        url = prefix + raw.strip("<>").removeprefix("./")
        return match[1] + (f"<{url}>" if raw.startswith("<") else url)

    return "\n".join(line if code else pattern.sub(replace, line)
                     for line, code in markdown_lines(markdown))


def build_solutions(title: str, entries: list[dict], editorials: dict[str, dict[str, str]]) -> str:
    parts = [f"# {title} 题解汇总"]
    for entry in entries:
        label = entry["letter"]
        parts.append(f"## {label}. {entry['config']['title']}")
        articles = editorials[entry["problem_id"]]
        if not articles:
            parts.append("暂无题解。")
        for path, text in sorted(articles.items()):
            text = text.strip()
            if not re.match(r"^#\s+", text):
                parts.append("### " + Path(path).stem)
            body = shift_headings(text, 2)
            parts.append(namespace_markdown_assets(body, f"problems/{label}/editorials/"))
    return "\n\n".join(parts).rstrip() + "\n"


def package_samples(root: Path, labels: list[str]) -> None:
    """Only distribute explicitly paired sample files, never the judging data."""
    pairs = []
    for label in labels:
        folder = root / "problems" / label / "sample"
        if folder.is_symlink() or not folder.is_dir():
            raise ValueError(f"{label}: gen_sample.sh must create a regular sample/ directory")
        files = {}
        for path in sorted(folder.iterdir()):
            if path.suffix not in {".in", ".ans"}:
                continue
            if path.is_symlink() or not path.is_file() or not re.fullmatch(r"[0-9]+\.(in|ans)", path.name):
                raise ValueError(f"{label}: invalid sample file {path.name}")
            files[path.name] = path
        if not files:
            raise ValueError(f"{label}: no sample pairs generated")
        for name, path in files.items():
            other = path.with_suffix(".ans" if path.suffix == ".in" else ".in")
            if other.name not in files:
                raise ValueError(f"{label}: missing sample/{other.name}")
            pairs.append((path, f"{label}/{name}"))
    with NamedTemporaryFile(dir=root, delete=False) as tmp:
        archive = Path(tmp.name)
    try:
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as output:
            for path, name in pairs:
                output.write(path, name)
        archive.replace(root / "sample.zip")
    finally:
        archive.unlink(missing_ok=True)


def rebuild(root: Path, samples: bool = False) -> None:
    config = yaml.safe_load((root / "contest.yml").read_text(encoding="utf-8"))
    intro = (root / "contest.md").read_text(encoding="utf-8")
    entries, editorials = [], {}
    for i, _ in enumerate(config["problems"], 1):
        label = letter(i)
        folder = root / "problems" / label
        meta = yaml.safe_load((folder / "problem.yml").read_text(encoding="utf-8"))
        entries.append({"letter": label, "problem_id": label, "config": meta,
                        "statement": (folder / "statement.md").read_bytes()})
        editorials[label] = {
            path.name: path.read_text(encoding="utf-8")
            for path in (folder / "editorials").glob("*") if path.is_file() and path.suffix == ".md"
        }
    statement = build_contest_markdown(config["title"], intro, entries)
    solutions = build_solutions(config["title"], entries, editorials)
    if samples:
        package_samples(root, [entry["letter"] for entry in entries])
    (root / "statement.md").write_text(statement, encoding="utf-8", newline="\n")
    (root / "sol.md").write_text(solutions, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--samples", action="store_true", help="Pack generated sample pairs into sample.zip")
    rebuild(Path(__file__).resolve().parent, samples=parser.parse_args().samples)
