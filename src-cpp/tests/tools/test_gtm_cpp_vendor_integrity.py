"""Offline integrity guard for the vendored sources under tools/global-traffic-monitor-cpp/vendor
(no network, git only; the local commit gate runs it via `commands run test.cpp-vendor`, CI runs
this whole directory on both OS jobs).

守卫的是 vendor/README.md 的两张表（组件表、逐文件清单）与它们描述的事实：工作区文件字节、行尾属性、
目录内容、暂存区与 HEAD 里已入库的条目，以及 THIRD-PARTY-NOTICES.md 里对应的登记行。表是手写的，
这里让“表与事实脱节”当场变红；与上游本身的对账在 README「核对」一节的联网脚本里。
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
VENDOR_REL = "tools/global-traffic-monitor-cpp/vendor"
VENDOR_DIR = ROOT / VENDOR_REL
README = VENDOR_DIR / "README.md"
NOTICES = ROOT / "src-cpp" / "vendor" / "vcpkg-offline" / "THIRD-PARTY-NOTICES.md"
NOTICES_HEADING = "## 以源码入库的依赖"
COMPONENT_COLUMNS = ["组件", "目录", "版本", "上游提交", "许可", "文件数", "行数"]
FILE_COLUMNS = ["路径", "上游 blob", "sha256"]
TOTALS = re.compile(r"合计 (\d+) 个文件、([\d,]+) 行")
_HEX = re.compile(r"[0-9a-f]+")


def _git(*args: str, stdin: str | None = None, check: bool = True) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, input=stdin, capture_output=True, text=True, check=check
    ).stdout


def _rows(lines: list[str]) -> list[list[str]]:
    """Markdown table rows found among the lines: separator row dropped, header first."""
    rows = [[cell.strip() for cell in line.strip().strip("|").split("|")] for line in lines if line.startswith("|")]
    return [row for row in rows if not all(set(cell) <= set("-: ") for cell in row)]


def _block(lines: list[str], start: int) -> tuple[list[str], int]:
    """The lines after the heading at `start`, up to the next heading of any level; and that index."""
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("#")), len(lines))
    return lines[start + 1:end], end


def _heading(lines: list[str], prefix: str) -> int:
    return next(i for i, line in enumerate(lines) if line.startswith(prefix))


def _tables() -> dict[str, dict]:
    """Component directory -> {tag, commit, license, license_file, count, lines, heading_count,
    files: [(path, blob, sha256)]}, in README order. 表内自洽性(列名、进制、四个文件数)在这里就断言。"""
    lines = README.read_text(encoding="utf-8").splitlines()
    component_lines, index = _block(lines, _heading(lines, "## 组件与钉住的版本"))
    rows = _rows(component_lines)
    assert rows[0] == COMPONENT_COLUMNS, rows[0]
    tables: dict[str, dict] = {}
    for _title, directory, version, commit, license_cell, count, line_count in rows[1:]:
        tag = re.search(r"`(v[^`]+)`", version)
        tables[directory.strip("`").rstrip("/")] = {
            "tag": tag.group(1) if tag else None,
            "commit": commit.strip("`"),
            "license": license_cell.split("，")[0].strip(),
            "license_file": re.search(r"`([^`]+)`", license_cell).group(1),
            "count": int(count),
            "lines": int(line_count.replace(",", "")),
            "files": [],
        }
    assert len(tables) == len(rows) - 1, "组件表的目录列有重复"
    while index < len(lines):
        heading, (body, index) = lines[index], _block(lines, index)
        if not heading.startswith("### "):
            continue
        file_rows = _rows(body)
        assert file_rows[0] == FILE_COLUMNS, file_rows[0]
        title = re.fullmatch(r"(.+?)（(\d+) 个文件）", heading[4:].strip())
        assert title and title.group(1) in tables, f"文件清单的标题不是组件表里的组件：{heading}"
        entry = tables[title.group(1)]
        entry["heading_count"] = int(title.group(2))
        entry["files"] = [(path.strip("`"), blob.strip("`"), sha.strip("`")) for path, blob, sha in file_rows[1:]]
    for name, entry in tables.items():
        distinct = len({path for path, _, _ in entry["files"]})
        assert "heading_count" in entry, f"{name}: 组件表里有它，文件清单里没有"
        assert entry["count"] == entry["heading_count"] == len(entry["files"]) == distinct, f"{name}: 文件数、标题里的数、清单行数、去重后的路径数不一致"
        assert len(entry["commit"]) == 40 and _HEX.fullmatch(entry["commit"]), entry["commit"]
        for path, blob, sha in entry["files"]:
            assert len(blob) == 40 and _HEX.fullmatch(blob) and len(sha) == 64 and _HEX.fullmatch(sha), (name, path)
    return tables


def _listed_paths(name: str, entry: dict) -> str:
    return "".join(f"{VENDOR_REL}/{name}/{path}\n" for path, _, _ in entry["files"])


def test_file_tables_match_working_tree_bytes():
    """逐文件：文件在；不带过滤器的 git hash-object 等于清单登记的上游 blob；sha256 相符。"""
    for name, entry in _tables().items():
        missing = [path for path, _, _ in entry["files"] if not (VENDOR_DIR / name / path).is_file()]
        assert not missing, f"{name}: 清单里的文件缺失 {missing}"
        ids = _git("hash-object", "--no-filters", "--stdin-paths", stdin=_listed_paths(name, entry)).split()
        assert len(ids) == len(entry["files"]), name
        for (path, blob, sha), got in zip(entry["files"], ids):
            assert got == blob, f"{name}/{path}: 工作区字节的 blob 是 {got}，清单登记 {blob}"
            assert hashlib.sha256((VENDOR_DIR / name / path).read_bytes()).hexdigest() == sha, f"{name}/{path}: sha256 与清单不符"


def test_git_add_would_store_the_upstream_blobs():
    """按 .gitattributes 做转换再算一次（git add 会存下的 blob），仍须等于上游 blob：行尾规则一旦会改动字节即红。"""
    for name, entry in _tables().items():
        ids = _git("hash-object", "--stdin-paths", stdin=_listed_paths(name, entry)).split()
        assert len(ids) == len(entry["files"]), name
        changed = [path for (path, blob, _), got in zip(entry["files"], ids) if got != blob]
        assert not changed, f"{name}: 按当前行尾属性入库会改变字节 {changed}"


def test_component_directories_contain_exactly_the_listed_files():
    """四个组件目录的文件集合等于各自清单（多一个、少一个都红），目录里不许有符号链接；
    vendor/ 顶层只有 README.md 和四个组件目录。"""
    tables = _tables()
    for name, entry in tables.items():
        base = VENDOR_DIR / name
        on_disk: set[str] = set()
        links: set[str] = set()
        for parent, dirs, files in os.walk(base):  # 不跟随符号链接，链接本身落在 dirs 或 files 里
            for item in files:
                rel = Path(parent, item).relative_to(base).as_posix()
                (links if Path(parent, item).is_symlink() else on_disk).add(rel)
            links.update(Path(parent, d).relative_to(base).as_posix() for d in dirs if Path(parent, d).is_symlink())
        assert not links, f"{name}: 组件目录里有符号链接 {sorted(links)}"
        listed = {path for path, _, _ in entry["files"]}
        assert on_disk == listed, f"{name}: 多出 {sorted(on_disk - listed)}；缺少 {sorted(listed - on_disk)}"
    top_level = {path.name for path in VENDOR_DIR.iterdir()}
    assert top_level == {"README.md", *tables}, f"vendor/ 顶层多了 {sorted(top_level - {'README.md', *tables})}"


def test_staged_and_committed_entries_match_the_tables():
    """暂存区与 HEAD 里 vendor 下已入库的条目（首笔提交前为空）必须都是普通文件 100644、都在清单里
    （README.md 除外）、blob 等于清单：先 git add 再把工作区改回原样，或 HEAD 里已是漂移 blob，这里红。"""
    listed = {f"{VENDOR_REL}/{name}/{path}": blob for name, entry in _tables().items() for path, blob, _ in entry["files"]}
    allowed = set(listed) | {f"{VENDOR_REL}/README.md"}

    def entries(*args: str) -> dict[str, list[str]]:
        found: dict[str, list[str]] = {}
        for line in _git(*args).splitlines():
            meta, path = line.split("\t", 1)
            found[path] = meta.split()
        return found

    staged = entries("ls-files", "-s", "--", VENDOR_REL)  # 每项 [mode, blob, stage]
    has_head = bool(_git("rev-parse", "--verify", "HEAD", check=False))
    committed = entries("ls-tree", "-r", "HEAD", "--", VENDOR_REL) if has_head else {}  # 每项 [mode, type, blob]
    for where, tracked, blob_at in (("暂存区", staged, 1), ("HEAD", committed, 2)):
        for path, meta in tracked.items():
            assert meta[0] == "100644", f"{where}: {path} 的 mode 是 {meta[0]}，不是普通文件"
            assert path in allowed, f"{where}: {path} 是清单外的条目"
            assert meta[blob_at] == listed.get(path, meta[blob_at]), f"{where}: {path} 入库的 blob 与清单不符"


def test_readme_line_counts_match_the_files():
    """组件表「行数」= 该组件所有文件字节里的换行符个数；「合计」行的文件数与行数 = 各组件之和。"""
    tables = _tables()
    totals = TOTALS.search(README.read_text(encoding="utf-8"))
    assert totals, "组件表后找不到「合计 N 个文件、M 行」"
    file_total = line_total = 0
    for name, entry in tables.items():
        newlines = sum((VENDOR_DIR / name / path).read_bytes().count(b"\n") for path, _, _ in entry["files"])
        assert newlines == entry["lines"], f"{name}: 文件共 {newlines} 行，组件表写 {entry['lines']}"
        file_total += entry["count"]
        line_total += newlines
    declared = (int(totals.group(1)), int(totals.group(2).replace(",", "")))
    assert (file_total, line_total) == declared, f"合计行写 {declared}，各组件之和是 {(file_total, line_total)}"


def test_notices_section_agrees_with_readme():
    """THIRD-PARTY-NOTICES.md「以源码入库的依赖」逐行对上 README 组件表：组件名即目录名、括号前的版本与钉住的
    tag 或提交相同、许可类型相同、源码位置是本组件目录、许可文件同名且存在；两处各改各的才会红。"""
    tables = _tables()
    lines = NOTICES.read_text(encoding="utf-8").splitlines()
    section, _ = _block(lines, _heading(lines, NOTICES_HEADING))
    assert f"`{VENDOR_REL}/README.md`" in "\n".join(section)
    rows = _rows(section)
    assert rows[0] == ["组件", "版本", "许可", "源码位置"], rows[0]
    assert [row[0] for row in rows[1:]] == list(tables), "登记的组件与 README 组件表不一致"
    for name, version, license_type, location in rows[1:]:
        entry = tables[name]
        pins = re.findall(r"`([^`]+)`", version)
        assert pins, f"{name}: 版本列没有钉住的 tag 或提交"
        assert all(pin == entry["tag"] or (len(pin) >= 12 and entry["commit"].startswith(pin)) for pin in pins), (
            f"{name}: 登记钉住 {pins}，README 钉住 {entry['tag'] or entry['commit']}")
        bare = re.sub(r"`[^`]+`", "", version.split("（")[0]).strip()
        assert bare == (entry["tag"] or "master").lstrip("v"), f"{name}: 登记的版本写作 {bare!r}，与 README 的版本对不上"
        assert license_type == entry["license"], f"{name}: 登记的许可类型是 {license_type}，README 写 {entry['license']}"
        match = re.fullmatch(rf"`{re.escape(VENDOR_REL)}/{name}/`（许可全文 `([^`]+)`）", location)
        assert match and (VENDOR_DIR / name).is_dir(), f"{name}: 源码位置不是存在的组件目录：{location}"
        assert match.group(1) == entry["license_file"], f"{name}: 登记的许可文件与组件表不同"
        assert (VENDOR_DIR / name / match.group(1)).is_file(), f"{name}: 许可文件不存在"


def test_gitattributes_pin_line_endings():
    """行尾规则：四个组件目录下的清单文件 text 为 unset（进出都不转换）；vendor/README.md 与目录内其余文件为 LF；
    .cmd/.bat 为 CRLF；五类二进制扩展名不参与行尾转换（含入库的 exe，工具目录与根目录两处都写了 *.exe binary）；
    入库的 manifest.json 为 LF。"""
    def attributes(*paths: str) -> dict[str, dict[str, str]]:
        found: dict[str, dict[str, str]] = {}
        for line in _git("check-attr", "text", "eol", "--", *paths).splitlines():
            path, attr, value = line.rsplit(": ", 2)
            found.setdefault(path, {})[attr] = value
        return found

    tool_rel = "tools/global-traffic-monitor-cpp"
    vendored = [f"{VENDOR_REL}/{name}/{path}" for name, entry in _tables().items() for path, _, _ in entry["files"]]
    assert {attrs["text"] for attrs in attributes(*vendored).values()} == {"unset"}
    for path, expected in {
        f"{tool_rel}/launch.cmd": {"text": "set", "eol": "crlf"},
        f"{tool_rel}/x.bat": {"text": "set", "eol": "crlf"},
        f"{tool_rel}/CMakeLists.txt": {"text": "auto", "eol": "lf"},
        f"{tool_rel}/bin/win-x64/manifest.json": {"text": "auto", "eol": "lf"},
        f"{VENDOR_REL}/README.md": {"text": "set", "eol": "lf"},
    }.items():
        assert attributes(path)[path] == expected, path
    binaries = attributes(*(f"{tool_rel}/x{ext}" for ext in (".png", ".ico", ".pdf", ".mp4", ".exe")))
    assert {attrs["text"] for attrs in binaries.values()} == {"unset"} and len(binaries) == 5
    # 入库的 exe 本身, 以及工具目录之外由根 .gitattributes 兜底的 exe
    for path in (f"{tool_rel}/bin/win-x64/global-traffic-monitor-cpp.exe", "src-cpp/x.exe"):
        assert attributes(path)[path]["text"] == "unset", path
