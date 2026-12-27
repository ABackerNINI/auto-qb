"""进程内 git 引擎: 直接读真实 .git 对象库/引用/索引/工作树, 在进程内回答 git 命令。

设计边界(计划 26-12-22-0803 engine):
- 测试夹具在 tmp_path 里建的是**真 git 仓**(init/add/commit/mv/rm/push); 引擎不另造状态,
  而是把这些真仓库的 loose objects / refs / index / 工作树字节读出来, 按 argv 形状分派,
  产出与真 git 逐字/逐字节一致的 CompletedProcess —— 引文逐字校验、基哈希、diff 归因、
  rename 检出全部走真实字节 + SHA-1(b"blob <len>\\0"+data) 公式, 不录固定字符串;
- 只拦 argv[0] 为 git 的 subprocess.run; 其它(sys.executable 跑 gen_all.py / dev.fmt)照旧真跑;
- 写状态(init/add/commit/push/mv/rm/remote/...)不在引擎职责内 —— 夹具直接真 git; 引擎只处理
  脚本内部的只读/幂等命令, 覆盖 §02 全部高频形状。

本模块是纯 stdlib, 可被任何脚本模块 import; install() 把 shim 钉到模块命名空间。
"""

from __future__ import annotations

import difflib
import fnmatch
import hashlib
import os
import re
import struct
import subprocess
import time
import zlib
from pathlib import Path
from typing import Any


class FakeProc:
    """subprocess.CompletedProcess 同形替身(stdout/stderr 按 text 参数给 bytes 或 str)。"""
    def __init__(self, args: list[str], returncode: int, stdout: Any, stderr: Any) -> None:
        self.args = args
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


# --------------------------------------------------------------------------- 对象库读取


class Repo:
    """只读 git 仓库视图: loose objects + refs + index + 工作树。每个调用点按需构造, 无跨调用状态。"""
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        gd = self.root / ".git"
        if gd.is_file():  # worktree 指针
            txt = gd.read_text(encoding="utf-8", errors="replace").strip()
            if txt.startswith("gitdir:"):
                gd = Path(txt.split(":", 1)[1].strip())
                if not gd.is_absolute():
                    gd = (self.root / gd).resolve()
        elif not gd.is_dir() and (self.root / "HEAD").is_file() and (self.root / "objects").is_dir():
            gd = self.root  # 裸仓(ls-remote 的远端)
        self.gitdir = gd
        self.isolated_env = False  # git_run 按 env 设置: 隔离 env 下不得套全局 autocrlf

    # ---- object ----

    def obj_path(self, sha: str) -> Path:
        return self.gitdir / "objects" / sha[:2] / sha[2:]

    def has_object(self, sha: str) -> bool:
        return self.obj_path(sha).is_file()

    def read_object(self, sha: str) -> tuple[str, bytes]:
        """(type, payload); 找不到抛 FileNotFoundError。"""
        raw = zlib.decompress(self.obj_path(sha).read_bytes())
        nul = raw.index(b"\0")
        typ, _size = raw[:nul].decode("ascii").split(" ", 1)
        return typ, raw[nul + 1:]

    # ---- refs ----

    def _ref_file(self, name: str) -> Path:
        # 逐级防目录穿越(名字来自测试受控输入, 仍做基本校验)
        if ".." in name.split("/"):
            return self.gitdir / "__never__"
        return self.gitdir / name

    def _packed_refs(self) -> dict[str, str]:
        out: dict[str, str] = {}
        p = self.gitdir / "packed-refs"
        if p.is_file():
            for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                if not line or line.startswith("#") or line.startswith("^"):
                    continue
                parts = line.split(" ", 1)
                if len(parts) == 2:
                    out[parts[1].strip()] = parts[0].strip()
        return out

    def resolve_ref(self, name: str, *, depth: int = 0) -> str | None:
        if depth > 8:
            return None
        p = self._ref_file(name)
        if p.is_file():
            txt = p.read_text(encoding="utf-8", errors="replace").strip()
            if txt.startswith("ref:"):
                return self.resolve_ref(txt.split(":", 1)[1].strip(), depth=depth + 1)
            return txt or None
        return self._packed_refs().get(name)

    def head(self) -> str | None:
        return self.resolve_ref("HEAD")

    def abbrev_ref(self) -> str:
        p = self.gitdir / "HEAD"
        if p.is_file():
            txt = p.read_text(encoding="utf-8", errors="replace").strip()
            if txt.startswith("ref:"):
                return txt.split(":", 1)[1].strip().removeprefix("refs/heads/")
        return "HEAD"

    # ---- commit / tree ----

    def commit(self, sha: str) -> dict[str, Any]:
        typ, payload = self.read_object(sha)
        if typ != "commit":
            raise ValueError(f"{sha} 不是 commit: {typ}")
        head, _, body = payload.partition(b"\n\n")
        info: dict[str, Any] = {"sha": sha, "body": body.decode("utf-8", "replace"), "parents": []}
        for line in head.split(b"\n"):
            key, _, val = line.partition(b" ")
            if key == b"tree":
                info["tree"] = val.decode("ascii")
            elif key == b"parent":
                info["parents"].append(val.decode("ascii"))
        return info

    def tree_entries(self, tree_sha: str) -> list[tuple[str, str, str]]:
        """[(mode, name, sha)], 按 git tree 排序。"""
        typ, payload = self.read_object(tree_sha)
        if typ != "tree":
            raise ValueError(f"{tree_sha} 不是 tree: {typ}")
        out: list[tuple[str, str, str]] = []
        i = 0
        while i < len(payload):
            sp = payload.index(b" ", i)
            nul = payload.index(b"\0", sp)
            mode = payload[i:sp].decode("ascii")
            name = payload[sp + 1:nul].decode("utf-8", "surrogateescape")
            sha = payload[nul + 1:nul + 21].hex()
            out.append((mode, name, sha))
            i = nul + 21
        return out

    def flat_tree(self, tree_sha: str, prefix: str = "") -> dict[str, tuple[str, str]]:
        """{path: (mode, sha)} 递归展开。"""
        out: dict[str, tuple[str, str]] = {}
        for mode, name, sha in self.tree_entries(tree_sha):
            path = f"{prefix}{name}"
            if mode.startswith("40000") or mode == "040000":
                out.update(self.flat_tree(sha, path + "/"))
            else:
                out[path] = (mode, sha)
        return out

    def head_tree(self) -> dict[str, tuple[str, str]]:
        sha = self.head()
        if not sha or not self.has_object(sha):
            return {}
        return self.flat_tree(self.commit(sha)["tree"])

    def rev_tree_sha(self, spec: str) -> str | None:
        """把 rev 解析成 tree 对象 sha: 直接给 tree sha / commit sha / HEAD / sha^ / ref。"""
        if not spec:
            return None
        # foo^n / foo^ 形式
        m = re.fullmatch(r"(.+)\^(\d*)", spec)
        if m:
            base_sha = self.rev(m.group(1))
            if not base_sha or not self.has_object(base_sha):
                return None
            n = int(m.group(2) or "1")
            cur = base_sha
            for _ in range(n):
                try:
                    parents = self.commit(cur)["parents"]
                except (ValueError, KeyError):
                    return None
                if not parents:
                    return None
                cur = parents[0]
            return self.commit(cur)["tree"]
        sha = self.rev(spec)
        if not sha or not self.has_object(sha):
            return None
        try:
            typ, _ = self.read_object(sha)
        except (OSError, ValueError):
            return None
        if typ == "tree":
            return sha
        if typ == "commit":
            return self.commit(sha)["tree"]
        return None

    def tree_at(self, rev: str) -> dict[str, tuple[str, str]]:
        tsha = self.rev_tree_sha(rev)
        if not tsha:
            return {}
        return self.flat_tree(tsha)

    # ---- index ----

    def index_entries(self, index_file: Path | None = None) -> dict[str, tuple[str, str]]:
        """{path: (mode, sha)} 从 DIRC index(v2/v3/v4 简化)读。"""
        p = index_file or (self.gitdir / "index")
        if not p.is_file():
            return {}
        data = p.read_bytes()
        if len(data) < 12 or data[:4] != b"DIRC":
            return {}
        count = int.from_bytes(data[8:12], "big")
        ver = int.from_bytes(data[4:8], "big")
        off = 12
        out: dict[str, tuple[str, str]] = {}
        # v4 路径压缩暂不处理(测试夹具均为 v2); 读到 count 项或扩展区为止
        for _ in range(count):
            if off + 62 > len(data):
                break
            start = off
            mode = int.from_bytes(data[off + 24:off + 28], "big")
            sha = data[off + 40:off + 60].hex()
            flags = int.from_bytes(data[off + 60:off + 62], "big")
            nlen = flags & 0x0FFF
            if nlen == 0x0FFF:
                end = data.index(b"\0", off + 62)
                path = data[off + 62:end].decode("utf-8", "surrogateescape")
                off = end + 1
            else:
                path = data[off + 62:off + 62 + nlen].decode("utf-8", "surrogateescape")
                off = off + 62 + nlen + 1  # 路径后还有 NUL 终止符
            # 整条(62 + 路径 + NUL)补到 8 字节边界; 漏掉 NUL 会让 nlen=10 的条目错位 8 字节
            off += (8 - ((off - start) % 8)) % 8
            out[path] = (f"{mode:06o}", sha)
        return out

    # ---- working tree ----

    def _autocrlf(self) -> bool:
        """git 的 core.autocrlf: 测试机全局为 input; 隔离 env 下只有仓库配置算数。"""
        try:
            scope = self.gitdir / "config"
            if scope.is_file(
            ) and re.search(r"autocrlf\s*=\s*(true|input)", scope.read_text(encoding="utf-8", errors="replace"), re.I):
                return True
        except OSError:
            pass
        if self.isolated_env:
            return False  # GIT_CONFIG_NOSYSTEM/GIT_CONFIG_GLOBAL 掐断全局层后默认 false
        # 全局/系统层常见 input/true; 测试机实测 core.autocrlf=input
        return True

    def clean(self, data: bytes) -> bytes:
        """模拟 git clean filter(autocrlf=input): CRLF -> LF。"""
        if b"\r\n" in data and self._autocrlf():
            return data.replace(b"\r\n", b"\n")
        return data

    def worktree_files(self, excludes: set[str] | None = None) -> dict[str, bytes]:
        """{相对路径(posix): 字节}; 排除 .git 与 excludesFile/.gitignore 的裸目录与 *.pyc 不特殊。

        字节经 git clean filter 归一(autocrlf=input 下 CRLF->LF), 与 blob / numstat 口径一致。
        """
        excludes = excludes or set()
        patterns = self._ignore_patterns() | excludes
        out: dict[str, bytes] = {}
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = [d for d in dirnames if d != ".git" and not self._ignored_dir(dirpath, d, patterns)]
            for fn in filenames:
                full = Path(dirpath) / fn
                rel = full.relative_to(self.root).as_posix()
                if self._ignored_file(rel, patterns):
                    continue
                try:
                    out[rel] = self.clean(full.read_bytes())
                except OSError:
                    out[rel] = b""
        return out

    def _ignore_patterns(self) -> set[str]:
        pats: set[str] = set()
        for name in (".gitignore", ".git/info/exclude"):
            p = self.gitdir.parent / name if name == ".gitignore" else self.gitdir / "info" / "exclude"
            if p.is_file():
                for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                    s = line.strip()
                    if s and not s.startswith("#"):
                        pats.add(s.strip().lstrip("/").rstrip("/"))
        return pats

    @staticmethod
    def _ignored_dir(dirpath: str, d: str, patterns: set[str]) -> bool:
        rel = (Path(dirpath) / d)
        return any(fnmatch.fnmatch(d, pat) or fnmatch.fnmatch(f"/{d}", f"/{pat}") for pat in patterns)

    @staticmethod
    def _ignored_file(rel: str, patterns: set[str]) -> bool:
        name = rel.rsplit("/", 1)[-1]
        return any(fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(rel, pat) for pat in patterns)

    # ---- rev walk ----

    def rev(self, spec: str) -> str | None:
        if not spec:
            return self.head()
        # <rev>~<n> / <rev>^<n>: 沿第一父母回溯
        m = re.fullmatch(r"(.+?)([~^])(\d*)", spec)
        if m:
            cur = self.rev(m.group(1))
            if not cur:
                return None
            n = int(m.group(3) or "1")
            for _ in range(n):
                try:
                    parents = self.commit(cur)["parents"]
                except (ValueError, KeyError):
                    return None
                if not parents:
                    return None
                cur = parents[0]
            return cur
        if spec in ("HEAD", ):
            return self.head()
        if re.fullmatch(r"[0-9a-fA-F]{40}", spec):
            return spec.lower()
        sha = self.resolve_ref(spec)
        if sha:
            return sha
        # refs/heads/<spec>
        return self.resolve_ref(f"refs/heads/{spec}")

    def ancestors(self, sha: str, first_parent: bool = False) -> list[str]:
        """自 sha 起按提交时间逆序(拓扑近似: 深度优先, 首父优先)的祖先列表(含自身)。"""
        out: list[str] = []
        seen: set[str] = set()
        stack = [sha]
        while stack:
            cur = stack.pop()
            if not cur or cur in seen or not self.has_object(cur):
                continue
            seen.add(cur)
            out.append(cur)
            info = self.commit(cur)
            parents = info["parents"][:1] if first_parent else info["parents"]
            for p in reversed(parents):
                stack.append(p)
        return out

    def rev_range(self, base: str, tip: str, first_parent: bool = False) -> list[str]:
        """git rev-list [first-parent] base..tip 的输出顺序(新->旧)。"""
        tip_sha = self.rev(tip) or ""
        base_sha = self.rev(base) or ""
        base_set = set(self.ancestors(base_sha, first_parent)) if base_sha else set()
        return [s for s in self.ancestors(tip_sha, first_parent) if s not in base_set]

    # ---- blob ----

    def blob_sha(self, data: bytes) -> str:
        return hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()

    def blob_content(self, sha: str) -> bytes:
        typ, payload = self.read_object(sha)
        return payload if typ == "blob" else b""

    def write_blob(self, data: bytes) -> str:
        """把工作树字节写成 loose blob(真 git add 会做; 快照树 diff 要按 sha 读回内容)。"""
        sha = self.blob_sha(data)
        p = self.obj_path(sha)
        if not p.exists():
            obj = b"blob " + str(len(data)).encode("ascii") + b"\0" + data
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(zlib.compress(obj))
        return sha

    def write_index(self, entries: dict[str, tuple[str, str]], index_file: Path | None = None) -> None:
        """写 DIRC v2 index(夹具 add/commit 用); stat 字段全 0, 内容/sha 与路径真实。"""
        p = index_file or (self.gitdir / "index")
        p.parent.mkdir(parents=True, exist_ok=True)
        buf = bytearray(b"DIRC" + struct.pack(">II", 2, len(entries)))
        for path in sorted(entries, key=os.fsencode):
            mode, sha = entries[path]
            mode_i = int(mode, 8)
            full = self.root / path
            size = full.stat().st_size if full.is_file() else 0  # 工作树实际字节数(CRLF 原样)
            raw = os.fsencode(path)
            buf.extend(b"\0" * 16)  # ctime/mtime: 全 0 让 git 每次都 stat, 不用伪造时间戳
            buf.extend(struct.pack(">IIIII", 0, 0, mode_i, 0, 0))  # dev/ino/mode/uid/gid
            buf.extend(struct.pack(">I", size))
            buf.extend(bytes.fromhex(sha))
            buf.extend(struct.pack(">H", min(len(raw), 0x0FFF)))
            buf.extend(raw + b"\0")
            buf.extend(b"\0" * ((8 - ((63 + len(raw)) % 8)) % 8))  # 62+path+NUL 补到 8 倍数
        buf.extend(hashlib.sha1(bytes(buf)).digest())
        p.write_bytes(bytes(buf))


# --------------------------------------------------------------------------- diff 生成


def _raw_lines(data: bytes) -> list[str]:
    """按行切分并保留原始行尾(git diff 输出要逐字带 CR)。"""
    return data.decode("utf-8", "replace").splitlines(keepends=True)


def _norm_lines(data: bytes, ignore_cr: bool = False) -> list[str]:
    """按行切分; --ignore-cr-at-eol 只在比较时压掉行尾 CR, 输出仍走 _raw_lines。"""
    lines = _raw_lines(data)
    if ignore_cr:
        return [ln[:-2] + "\n" if ln.endswith("\r\n") else ln for ln in lines]
    return lines


def _hunk_header(a1: int, a2: int, b1: int, b2: int, context: str = "") -> str:
    def seg(s: int, e: int) -> str:
        if e - s == 0:
            return f"{s},0"  # 新文件 -0,0 / 末尾删除 -3,0
        return str(s + 1) if e - s == 1 else f"{s + 1},{e - s}"

    tail = f" {context}" if context else ""
    return f"@@ -{seg(a1, a2)} +{seg(b1, b2)} @@{tail}\n"


def _unified_diff(
    old: bytes,
    new: bytes,
    path: str,
    old_sha: str,
    new_sha: str,
    mode: str,
    n: int = 3,
    added_only: bool = False,
    ignore_cr: bool = False,
    body_only: bool = False
) -> bytes:
    """git unified diff 单文件(含 diff --git / index / --- / +++ 头); 输出逐字对齐 git。"""
    ol_raw, nl_raw = _raw_lines(old), _raw_lines(new)
    ol, nl = _norm_lines(old, ignore_cr), _norm_lines(new, ignore_cr)
    sm = difflib.SequenceMatcher(None, ol, nl, autojunk=False)
    groups = list(sm.get_grouped_opcodes(n))
    if not groups and old == new:
        return b""
    out: list[str] = []
    if not added_only and not body_only:
        out.append(f"diff --git a/{path} b/{path}\n")
        if old_sha == "0" * 40:
            out.append(f"new file mode {mode}\n")
            out.append(f"index 0000000..{new_sha[:7]}\n")
        elif new_sha == "0" * 40:
            out.append(f"deleted file mode {mode}\n")
            out.append(f"index {old_sha[:7]}..0000000\n")
        else:
            out.append(f"index {old_sha[:7]}..{new_sha[:7]} {mode}\n")
        if _is_binary(old) or _is_binary(new):
            old_label = "/dev/null" if old_sha == "0" * 40 else f"a/{path}"
            new_label = "/dev/null" if new_sha == "0" * 40 else f"b/{path}"
            out.append(f"Binary files {old_label} and {new_label} differ\n")
            return "".join(out).encode("utf-8", "surrogateescape")
        out.append(f"--- {'/dev/null' if old_sha == '0' * 40 else 'a/' + path}\n")
        out.append(f"+++ {'/dev/null' if new_sha == '0' * 40 else 'b/' + path}\n")
    for group in groups:
        a1, a2 = group[0][1], group[-1][2]
        b1, b2 = group[0][3], group[-1][4]
        context = ol_raw[a1 - 1].rstrip("\r\n") if a1 > 0 else ""
        out.append(_hunk_header(a1, a2, b1, b2, context))
        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                out.extend(" " + ln for ln in nl_raw[j1:j2])
            else:
                if i1 < i2:
                    out.extend("-" + ln for ln in ol_raw[i1:i2])
                if j1 < j2:
                    out.extend("+" + ln for ln in nl_raw[j1:j2])
    return "".join(out).encode("utf-8", "surrogateescape")


def _numstat(old: bytes, new: bytes, ignore_cr: bool = False) -> tuple[int, int]:
    ol, nl = _norm_lines(old, ignore_cr), _norm_lines(new, ignore_cr)
    sm = difflib.SequenceMatcher(None, ol, nl, autojunk=False)
    add = dele = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        dele += i2 - i1
        add += j2 - j1
    return add, dele


def _is_binary(data: bytes) -> bool:
    return b"\0" in data[:8192]


# git diffcore-delta.c / diffcore-rename.c 的改名相似度: 按 LF 或 64 字节切块哈希,
# score = int(src_copied * 60000 / max_size), 百分比截断, 低于 50% 不判改名。
_GIT_HASHBASE = 107927
_GIT_MAX_SCORE = 60000
_GIT_MIN_RENAME_SCORE = 30000


def _spanhash(data: bytes, is_text: bool, ignore_cr: bool = False) -> dict[int, int]:
    counts: dict[int, int] = {}
    n, a1, a2 = 0, 0, 0
    i, sz = 0, len(data)
    while i < sz:
        c = data[i]
        i += 1
        if is_text and c == 13 and i < sz and data[i] == 10:
            continue
        if ignore_cr and c == 13:
            continue
        old_1 = a1
        a1 = ((a1 << 7) ^ (a2 >> 25)) & 0xFFFFFFFF
        a2 = ((a2 << 7) ^ (old_1 >> 25)) & 0xFFFFFFFF
        a1 = (a1 + c) & 0xFFFFFFFF
        n += 1
        if n < 64 and c != 10:
            continue
        h = (a1 + a2 * 0x61) % _GIT_HASHBASE
        counts[h] = counts.get(h, 0) + n
        n = a1 = a2 = 0
    if n > 0:
        h = (a1 + a2 * 0x61) % _GIT_HASHBASE
        counts[h] = counts.get(h, 0) + n
    return counts


def _rename_score(old: bytes, new: bytes, ignore_cr: bool = False) -> int:
    """返回 0-100 的整数相似度; 低于 50% 返回 0(不判改名)。"""
    if old == new:
        return 100
    max_size = max(len(old), len(new))
    base_size = min(len(old), len(new))
    if not max_size:
        return 0
    if max_size * (_GIT_MAX_SCORE - _GIT_MIN_RENAME_SCORE) < (max_size - base_size) * _GIT_MAX_SCORE:
        return 0
    is_text = not _is_binary(old) and not _is_binary(new)
    s = _spanhash(old, is_text, ignore_cr)
    d = _spanhash(new, is_text, ignore_cr)
    src_copied = sum(min(cnt, d.get(h, 0)) for h, cnt in s.items())
    score = int(src_copied * _GIT_MAX_SCORE / max_size)
    return score * 100 // _GIT_MAX_SCORE if score >= _GIT_MIN_RENAME_SCORE else 0


# --------------------------------------------------------------------------- 命令分派


def _strip_global(args: list[str]) -> tuple[list[str], dict[str, str]]:
    """剥掉 git -c key=value 全局选项(可多个), 返回 (余下 argv, {key: value})。"""
    out = list(args)
    cfg: dict[str, str] = {}
    while len(out) >= 3 and out[0] == "-c":
        k, _, v = out[1].partition("=")
        cfg[k] = v
        out = out[2:]
    return out, cfg


def _codec(kwargs: dict[str, Any]) -> tuple[bool, str, str]:
    text = bool(kwargs.get("text"))
    enc = kwargs.get("encoding") or "utf-8"
    err = kwargs.get("errors") or "replace"
    return text, enc, err


def _wrap(args: list[str], rc: int, out_b: bytes, err_b: bytes, kwargs: dict[str, Any]) -> FakeProc:
    text, enc, errs = _codec(kwargs)
    if text:
        return FakeProc(args, rc, out_b.decode(enc, errs), err_b.decode(enc, errs))
    return FakeProc(args, rc, out_b, err_b)


# --------------------------------------------------------------------------- 夹具写命令


def _config_path(gitdir: Path) -> Path:
    return gitdir / "config"


def _config_set(gitdir: Path, key: str, value: str) -> None:
    """最小 git config 写入: 支持 section.key 与 section.sub.key(够夹具用)。"""
    p = _config_path(gitdir)
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines() if p.exists() else []
    parts = key.split(".")
    section = parts[0]
    leaf = parts[-1]
    want = f'[{section} "{parts[1]}"]' if len(parts) >= 3 else f"[{section}]"
    start = next((i for i, ln in enumerate(lines) if ln.strip() == want), None)
    if start is None:
        start = len(lines)
        lines.extend([want])
    end = next((i for i in range(start + 1, len(lines)) if lines[i].strip().startswith("[")), len(lines))
    hit = next(
        (i for i in range(start + 1, end) if lines[i].strip().split("=", 1)[0].strip().lower() == leaf.lower()), None
    )
    newline = f"\t{leaf} = {value}"
    if hit is None:
        lines.insert(end, newline)
    else:
        lines[hit] = newline
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _config_unset(gitdir: Path, key: str) -> None:
    p = _config_path(gitdir)
    if not p.exists():
        return
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    parts = key.split(".")
    leaf = parts[-1].lower()
    section = f'[{parts[0]} "{parts[1]}"]' if len(parts) >= 3 else f"[{parts[0]}]"
    out: list[str] = []
    inside = False
    for ln in lines:
        if ln.strip().startswith("["):
            inside = ln.strip() == section
        if inside and ln.strip().split("=", 1)[0].strip().lower() == leaf:
            continue
        out.append(ln)
    p.write_text("\n".join(out) + "\n", encoding="utf-8")


def _write_commit(repo: Repo, tree_sha: str, message: str, *, allow_empty: bool = False) -> str:
    parent = repo.head()
    payload = f"tree {tree_sha}\n"
    if parent:
        payload += f"parent {parent}\n"
    stamp = f"{int(time.time())} +0000"
    payload += f"author t <t@example.test> {stamp}\ncommitter t <t@example.test> {stamp}\n\n"
    payload += message.rstrip("\n") + "\n"
    raw = payload.encode("utf-8")
    obj = b"commit " + str(len(raw)).encode("ascii") + b"\0" + raw
    sha = hashlib.sha1(obj).hexdigest()
    p = repo.obj_path(sha)
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        p.write_bytes(zlib.compress(obj))
    branch = repo.abbrev_ref()
    ref = repo._ref_file(f"refs/heads/{branch}")
    ref.parent.mkdir(parents=True, exist_ok=True)
    ref.write_text(sha + "\n", encoding="ascii")
    return sha


def _push_ref(repo: Repo, spec: str) -> None:
    """把本地 ref 推到远端裸仓: 复制 loose objects + 写远端 ref(夹具零网络)。"""
    src, _, dst = spec.partition(":")
    if not dst:
        return
    sha = repo.rev(src) or ""
    if not sha:
        return
    url = repo._remote_url("origin")
    if not url:
        return
    remote = Path(url)
    if not remote.is_absolute():
        remote = repo.root / remote
    remote = remote.resolve()
    rgd = remote if (remote / "HEAD").is_file() and (remote / "objects").is_dir() else remote / ".git"
    if not rgd.is_dir():
        return
    src_objects = repo.gitdir / "objects"
    if src_objects.is_dir():
        for obj in src_objects.rglob("*"):
            if not obj.is_file():
                continue
            dst_obj = rgd / "objects" / obj.relative_to(src_objects)
            dst_obj.parent.mkdir(parents=True, exist_ok=True)
            if not dst_obj.exists():
                dst_obj.write_bytes(obj.read_bytes())
    ref = rgd / dst
    ref.parent.mkdir(parents=True, exist_ok=True)
    ref.write_text(sha + "\n", encoding="ascii")


def git_run(cmd: list[str], kwargs: dict[str, Any]) -> FakeProc | None:
    """回答一条 git 命令; 不认识的返回 None 让调用方走真 git。"""
    args = list(cmd[1:])  # 去掉 argv[0]="git"
    cwd = kwargs.get("cwd") or os.getcwd()
    root = Path(cwd)
    repo = Repo(root)
    env = kwargs.get("env") or os.environ
    repo.isolated_env = str(env.get("GIT_CONFIG_NOSYSTEM", "")) == "1"
    a, gcfg = _strip_global(args)
    if not a:
        return None
    cmd0 = a[0]

    # ---- init(夹具写状态): 建最小可读写 .git, 对象库/refs 后续由 add/commit 填 ----
    if cmd0 == "init":
        target = root
        for x in a[1:]:
            if not x.startswith("-"):
                target = Path(x)
                break
        if not target.is_absolute():
            target = root / target
        target = target.resolve()
        bare = "--bare" in a
        gd = target if bare else target / ".git"
        for sub in ("objects", "refs/heads", "refs/remotes/origin", "refs/tags", "info"):
            (gd / sub).mkdir(parents=True, exist_ok=True)
        if not (gd / "HEAD").exists():
            (gd / "HEAD").write_text("ref: refs/heads/master\n", encoding="ascii")
        if not (gd / "config").exists():
            (gd / "config").write_text(
                "[core]\n\trepositoryformatversion = 0\n\tfilemode = true\n\tbare = " + ("true" if bare else "false") +
                "\n",
                encoding="utf-8"
            )
        return _wrap(cmd, 0, b"", b"", kwargs)

    if not repo.gitdir.is_dir():
        return None

    # ---- config / remote(夹具写状态) ----
    if cmd0 == "config":
        rest = [x for x in a[1:] if not x.startswith("-")]
        if "--unset" in a and rest:
            _config_unset(repo.gitdir, rest[0])
        elif len(rest) >= 2:
            _config_set(repo.gitdir, rest[0], rest[1])
        return _wrap(cmd, 0, b"", b"", kwargs)

    if cmd0 == "remote" and len(a) >= 4 and a[1] in ("add", "set-url"):
        _config_set(repo.gitdir, f"remote.{a[2]}.url", a[3])
        return _wrap(cmd, 0, b"", b"", kwargs)

    # ---- add(非临时 index): 写真实 index 与 loose blob ----
    if cmd0 == "add" and not env.get("GIT_INDEX_FILE"):
        rest = a[1:]
        if "--" in rest:
            specs = rest[rest.index("--") + 1:]
        else:
            specs = [x for x in rest if not x.startswith("-")]
        wt = repo.worktree_files()
        idx = repo.index_entries()
        if specs:
            targets: set[str] = set()
            for q in specs:
                q = q.lstrip("./").rstrip("/")
                for p in set(wt) | set(idx):
                    if p == q or p.startswith(q + "/"):
                        targets.add(p)
        else:
            targets = set(wt) | set(idx)
        for p in targets:
            if p in wt:
                mode = idx.get(p, ("100644", ""))[0]
                idx[p] = (mode, repo.write_blob(wt[p]))
            else:
                idx.pop(p, None)
        repo.write_index(idx)
        return _wrap(cmd, 0, b"", b"", kwargs)

    # ---- commit(夹具写状态): index -> tree -> commit -> 更新分支 ref ----
    if cmd0 == "commit":
        rest = a[1:]
        msg = ""
        if "-m" in rest:
            i = rest.index("-m")
            msg = rest[i + 1] if i + 1 < len(rest) else ""
        elif "--message" in rest:
            i = rest.index("--message")
            msg = rest[i + 1] if i + 1 < len(rest) else ""
        idx = repo.index_entries()
        if "-a" in rest:
            wt = repo.worktree_files()
            for p in list(idx):
                if p in wt:
                    idx[p] = (idx[p][0], repo.write_blob(wt[p]))
                else:
                    idx.pop(p, None)
        tree_sha = _build_tree(repo, idx)
        _write_commit(repo, tree_sha, msg, allow_empty="--allow-empty" in rest)
        return _wrap(cmd, 0, b"", b"", kwargs)

    # ---- push(夹具写状态): 本地裸远端, 复制对象并写 ref ----
    if cmd0 == "push":
        for spec in a[1:]:
            if ":" in spec and not spec.startswith("-"):
                _push_ref(repo, spec)
        return _wrap(cmd, 0, b"", b"", kwargs)

    # ---- rev-parse ----
    if cmd0 == "rev-parse":
        flags = [x for x in a[1:] if x not in ("--verify", )]
        if "--show-toplevel" in flags:
            return _wrap(cmd, 0, (str(repo.root) + "\n").encode(), b"", kwargs)
        if "--abbrev-ref" in flags:
            return _wrap(cmd, 0, (repo.abbrev_ref() + "\n").encode(), b"", kwargs)
        if "--is-inside-work-tree" in flags:
            return _wrap(cmd, 0, b"true\n", b"", kwargs)
        refs = [x for x in flags if not x.startswith("-")]
        if refs:
            sha = repo.rev(refs[-1])
            if sha and repo.has_object(sha):
                return _wrap(cmd, 0, (sha + "\n").encode(), b"", kwargs)
            err = f"fatal: ambiguous argument '{refs[-1]}': unknown revision or path not in the working tree.\n".encode(
            )
            return _wrap(cmd, 128, b"", err, kwargs)
        return _wrap(cmd, 0, b"", b"", kwargs)

    # ---- rev-list ----
    if cmd0 == "rev-list":
        rest = a[1:]
        count = "--count" in rest
        first_parent = "--first-parent" in rest
        parents = "--parents" in rest
        one = "-1" in rest
        revs = [x for x in rest if not x.startswith("-") and x != "1"]
        if parents and revs:
            sha = repo.rev(revs[-1]) or ""
            if not sha or not repo.has_object(sha):
                return _wrap(cmd, 128, b"", b"fatal: bad revision\n", kwargs)
            info = repo.commit(sha)
            line = " ".join([sha, *info["parents"]]) + "\n"
            return _wrap(cmd, 0, line.encode(), b"", kwargs)
        if ".." in " ".join(revs):
            spec = next((x for x in revs if ".." in x), "")
            base, _, tip = spec.partition("..")
            shas = repo.rev_range(base, tip, first_parent)
        elif revs:
            shas = repo.ancestors(repo.rev(revs[-1]) or "", first_parent)
        else:
            shas = []
        if one:
            shas = shas[:1]
        if count:
            return _wrap(cmd, 0, (f"{len(shas)}\n").encode(), b"", kwargs)
        return _wrap(cmd, 0, ("\n".join(shas) + ("\n" if shas else "")).encode(), b"", kwargs)

    # ---- log ----
    if cmd0 == "log":
        rest = a[1:]
        first_parent = "--first-parent" in rest
        fmt = ""
        for x in rest:
            if x.startswith("--format="):
                fmt = x.split("=", 1)[1]
        one = "-1" in rest
        revs = [x for x in rest if not x.startswith("-") and not x.startswith("--format=") and x != "1"]
        sha = repo.rev(revs[-1]) if revs else repo.head()
        if not sha or not repo.has_object(sha):
            return _wrap(cmd, 128, b"", b"fatal: bad revision\n", kwargs)
        shas = repo.ancestors(sha, first_parent)
        if one:
            shas = shas[:1]
        parts: list[bytes] = []
        for s in shas:
            info = repo.commit(s)
            if fmt == "%H%x1f%B%x1e":
                parts.append((s + "\x1f" + info["body"] + "\x1e").encode("utf-8") + b"\n")
            elif fmt == "%B":
                parts.append(info["body"].encode("utf-8") + b"\n")
            elif fmt == "%H":
                parts.append((s + "\n").encode())
            else:
                parts.append((s + "\n").encode())
        return _wrap(cmd, 0, b"".join(parts), b"", kwargs)

    # ---- hash-object ----
    if cmd0 == "hash-object":
        rest = a[1:]
        paths = [x for x in rest if x != "--"]
        if not paths:
            return _wrap(cmd, 0, b"", b"", kwargs)
        rel = paths[-1].lstrip("./")
        full = repo.root / rel
        if not full.is_file():
            return _wrap(cmd, 1, b"", b"fatal: cannot open\n", kwargs)
        return _wrap(cmd, 0, (repo.blob_sha(repo.clean(full.read_bytes())) + "\n").encode(), b"", kwargs)

    # ---- ls-files --others ----
    if cmd0 == "ls-files":
        rest = a[1:]
        if "--others" not in rest:
            return None
        z = "-z" in rest
        excl = ""
        for x in rest:
            if x.startswith("--exclude-from="):
                excl = x.split("=", 1)[1]
        extra: set[str] = set()
        if excl and Path(excl).is_file():
            extra = {
                ln.strip()
                for ln in Path(excl).read_text(encoding="utf-8", errors="replace").splitlines()
                if ln.strip() and not ln.startswith("#")
            }
        idx = repo.index_entries()
        wt = repo.worktree_files(extra)
        untracked = sorted(p for p in wt if p not in idx)
        sep = b"\0" if z else b"\n"
        return _wrap(cmd, 0, sep.join(os.fsencode(p) for p in untracked) + (sep if untracked else b""), b"", kwargs)

    # ---- ls-remote ----
    if cmd0 == "ls-remote":
        rest = a[1:]
        remote = rest[0] if rest else "origin"
        patterns = [x for x in rest[1:] if not x.startswith("-")]
        url = repo._remote_url(remote)
        if not url:
            return _wrap(cmd, 128, b"", f"fatal: '{remote}' does not appear to be a git repository\n".encode(), kwargs)
        url_path = Path(url)
        if not url_path.is_absolute():
            url_path = repo.root / url_path
        rrepo = Repo(url_path)
        if not rrepo.gitdir.is_dir():
            return _wrap(cmd, 128, b"", b"fatal: 'origin' does not appear to be a git repository\n", kwargs)
        refs = rrepo.all_refs()
        out: list[bytes] = []
        for pat in patterns:
            for name, sha in refs.items():
                if pat in name or fnmatch.fnmatch(name, pat):
                    out.append(f"{sha}\t{name}\n".encode())
        return _wrap(cmd, 0, b"".join(out), b"", kwargs)

    # ---- remote get-url ----
    if cmd0 == "remote" and len(a) >= 3 and a[1] == "get-url":
        url = repo._remote_url(a[2])
        if url:
            return _wrap(cmd, 0, (url + "\n").encode(), b"", kwargs)
        return _wrap(cmd, 128, b"", f"fatal: No such remote '{a[2]}'\n".encode(), kwargs)

    # ---- merge-base --is-ancestor ----
    if cmd0 == "merge-base" and "--is-ancestor" in a:
        revs = [x for x in a[1:] if not x.startswith("-")]
        if len(revs) >= 2:
            anc, desc = repo.rev(revs[0]) or "", repo.rev(revs[1]) or ""
            ok = anc in set(repo.ancestors(desc)) if anc else False
            return _wrap(cmd, 0 if ok else 1, b"", b"", kwargs)
        return _wrap(cmd, 1, b"", b"", kwargs)

    # ---- ls-tree ----
    if cmd0 == "ls-tree":
        rest = a[1:]
        names_only = "--name-only" in rest
        rec = "-r" in rest
        revs = [x for x in rest if not x.startswith("-")]
        if not revs:
            return None
        tree = repo.tree_at(revs[-1]) if repo.has_object(repo.rev(revs[-1]) or "") else {}
        lines: list[bytes] = []
        for path in sorted(tree):
            lines.append(
                os.fsencode(path) + b"\n" if names_only else f"{tree[path][0]} blob {tree[path][1]}\t".encode("ascii") +
                os.fsencode(path) + b"\n"
            )
        return _wrap(cmd, 0, b"".join(lines), b"", kwargs)

    # ---- status --porcelain ----
    if cmd0 == "status" and "--porcelain" in a:
        z = "-z" in a
        rename_detect = "--no-renames" not in a
        idx = repo.index_entries()
        head = repo.head_tree()
        wt = repo.worktree_files()
        rows: list[tuple[str, str]] = []
        paths = sorted(set(idx) | set(head) | set(wt))
        for p in paths:
            has_head, has_idx, has_wt = p in head, p in idx, p in wt
            x = " "
            y = " "
            if not has_head and has_idx:
                x = "A"
            elif has_head and not has_idx:
                x = "D"
            elif has_head and has_idx and head[p][1] != idx[p][1]:
                x = "M"
            if not has_idx and has_wt:
                y = "?"
                if not has_head:
                    x = "?"  # git status --porcelain 的未跟踪两项都是 ?(含空文件)
            elif has_idx and not has_wt:
                y = "D"
            elif has_idx and has_wt and repo.blob_sha(wt[p]) != idx[p][1]:
                y = "M"
            if x != " " or y != " ":
                rows.append((x + y, p))
        # 真 git status 默认开 rename 检测: 把 X 列 D(head->index 删)与 A(head->index 增)
        # 按 blob 内容相似度配对成 R, 产出两条记录(见 _status_emit); 消费端靠 i+=2 跳过旧路径。
        rename_map: dict[str, tuple[str, str]] = {}
        if rename_detect:
            deleted = [p for xy, p in rows if xy[0] == "D"]
            added = [p for xy, p in rows if xy[0] == "A"]
            for old_path in deleted:
                ob = repo.blob_content(head[old_path][1])
                best_path, best_score = "", 0
                for new_path in added:
                    if new_path in rename_map:
                        continue
                    nb = repo.blob_content(idx[new_path][1])
                    score = _rename_score(ob, nb)
                    if score > best_score:
                        best_path, best_score = new_path, score
                if best_path and best_score:
                    rename_map[best_path] = (old_path, "R")
        emit = [(xy, p, rename_map.get(p)) for xy, p in rows if p not in {old for old, _ in rename_map.values()}]
        emit = [(("R" + xy[1]) if pair else xy, p, pair) for xy, p, pair in emit]
        emit.sort(key=lambda row: os.fsencode(row[1]))
        if z:
            chunks: list[bytes] = []
            for xy, p, pair in emit:
                chunks.append(f"{xy} ".encode("ascii") + os.fsencode(p) + b"\0")
                if pair:
                    chunks.append(os.fsencode(pair[0]) + b"\0")  # -z 第二记录只放旧路径, 无 XY
            out = b"".join(chunks)
        else:
            lines: list[bytes] = []
            for xy, p, pair in emit:
                if pair:
                    lines.append((f"{xy} {pair[0]} -> {p}\n").encode("utf-8", "surrogateescape"))
                else:
                    lines.append(f"{xy} ".encode("ascii") + os.fsencode(p) + b"\n")
            out = b"".join(lines)
        return _wrap(cmd, 0, out, b"", kwargs)

    # ---- diff ----
    if cmd0 == "diff":
        return _diff_cmd(repo, a, cmd, kwargs)

    # ---- archive ----
    if cmd0 == "archive":
        return None  # lane 的 archive 走真 git(少量, 且 tar 格式复杂)

    # ---- snapshot 临时 index 写命令(read-tree/add/write-tree) ----
    if cmd0 in ("read-tree", "write-tree") or (cmd0 == "add"):
        env = kwargs.get("env") or os.environ
        idx_file = env.get("GIT_INDEX_FILE")
        if not idx_file:
            return None
        if cmd0 == "read-tree":
            _INDEX_OVERLAY[idx_file] = dict(repo.head_tree())
            return _wrap(cmd, 0, b"", b"", kwargs)
        if cmd0 == "add":
            cur = _INDEX_OVERLAY.setdefault(idx_file, dict(repo.head_tree()))
            # snapshot 传 -c core.excludesFile=<tempfile>(内容 ".review-cache/"), 读它当排除模式
            extra: set[str] = set()
            excl = gcfg.get("core.excludesFile", "")
            if excl and Path(excl).is_file():
                extra = {
                    ln.strip()
                    for ln in Path(excl).read_text(encoding="utf-8", errors="replace").splitlines()
                    if ln.strip() and not ln.startswith("#")
                }
            wt = repo.worktree_files(extra)
            # 机件目录恒排除(与 worktree_tree 的 excludesFile 语义一致)
            wt = {p: v for p, v in wt.items() if not p.startswith(".review-cache/")}
            for p, data in wt.items():
                cur[p] = ("100644", repo.write_blob(data))
            for p in list(cur):
                if p not in wt:
                    del cur[p]
            return _wrap(cmd, 0, b"", b"", kwargs)
        if cmd0 == "write-tree":
            entries = _INDEX_OVERLAY.get(idx_file, {})
            tree_sha = _build_tree(repo, entries)
            return _wrap(cmd, 0, (tree_sha + "\n").encode(), b"", kwargs)

    return None


_INDEX_OVERLAY: dict[str, dict[str, tuple[str, str]]] = {}


def _build_tree(repo: Repo, entries: dict[str, tuple[str, str]]) -> str:
    """按 git 规则从 {path:(mode,sha)} 递归构造 tree 对象, 返回根 tree sha(写入对象库)。"""
    root: dict[str, Any] = {}
    for path, (mode, sha) in entries.items():
        parts = path.split("/")
        node = root
        for seg in parts[:-1]:
            node = node.setdefault(seg, {})
        node[parts[-1]] = (mode, sha)

    def write_node(node: dict[str, Any]) -> str:
        buf = bytearray()
        items = sorted(node.items(), key=lambda kv: os.fsencode(kv[0]) + (b"/" if isinstance(kv[1], dict) else b""))
        for name, val in items:
            if isinstance(val, dict):
                sub = write_node(val)
                buf.extend(b"40000 " + os.fsencode(name) + b"\0" + bytes.fromhex(sub))
            else:
                mode, sha = val
                buf.extend(mode.encode("ascii") + b" " + os.fsencode(name) + b"\0" + bytes.fromhex(sha))
        payload = bytes(buf)
        obj = b"tree " + str(len(payload)).encode("ascii") + b"\0" + payload
        sha1 = hashlib.sha1(obj).hexdigest()
        p = repo.obj_path(sha1)
        p.parent.mkdir(parents=True, exist_ok=True)
        if not p.exists():
            p.write_bytes(zlib.compress(obj))
        return sha1

    return write_node(root)


def _diff_cmd(repo: Repo, a: list[str], cmd: list[str], kwargs: dict[str, Any]) -> FakeProc | None:
    rest = a[1:]
    z = "-z" in rest
    name_only = "--name-only" in rest
    name_status = "--name-status" in rest
    numstat = "--numstat" in rest
    rename_detect = "--no-renames" not in rest  # git 2.9+ 默认开 rename 检测
    ignore_cr = "--ignore-cr-at-eol" in rest
    u0 = "-U0" in rest
    unified = next((x for x in rest if x.startswith("--unified=")), None)
    n = int(unified.split("=", 1)[1]) if unified else (0 if u0 else 3)

    # 找 rev 与 pathspec(-- 之后是 pathspec; 之前非 flag 是 rev)
    revs: list[str] = []
    paths: list[str] = []
    seen_sep = False
    for x in rest:
        if x == "--":
            seen_sep = True
            continue
        if x.startswith("-"):
            continue
        (revs if not seen_sep else paths).append(x)

    paths = [p.removeprefix(":(literal)") for p in paths]

    def selected(p: str) -> bool:
        # paths 均来自 :(literal) pathspec, 逐字精确匹配, 不得按后缀把 sub/app.py 也算进 app.py
        return not paths or any(p == q for q in paths)

    # 两树比较: git diff <tree1> <tree2>(快照增量) —— 两个 rev 都是 tree/commit 对象
    if len(revs) >= 2:
        t1 = repo.rev_tree_sha(revs[0])
        t2 = repo.rev_tree_sha(revs[1])
        if t1 is None or t2 is None:
            return _wrap(cmd, 128, b"", b"fatal: bad revision\n", kwargs)
        old_tree = repo.flat_tree(t1)
        new_tree = repo.flat_tree(t2)
        return _emit_diff(
            repo,
            old_tree,
            new_tree,
            selected,
            name_only,
            name_status,
            numstat,
            n,
            z,
            cmd,
            kwargs,
            old_bytes={
                p: repo.blob_content(s)
                for p, (_, s) in old_tree.items()
            },
            new_bytes={
                p: repo.blob_content(s)
                for p, (_, s) in new_tree.items()
            },
            rename_detect=rename_detect,
            ignore_cr=ignore_cr
        )

    # 单 rev 或无 rev: 与工作树比较
    spec = revs[0] if revs else "HEAD"
    if spec.endswith("^") or re.fullmatch(r"[0-9a-f]{7,40}\^", spec):
        base_tree = repo.tree_at(spec)
    else:
        base_tree = repo.tree_at(spec) if repo.rev_tree_sha(spec) else {}
    idx = repo.index_entries()
    wt = {p: v for p, v in repo.worktree_files().items() if not p.startswith(".review-cache/")}
    # git diff <commit>: 仅「已跟踪集合」(commit 树 ∪ index)参与, 不含未跟踪文件。
    # 新侧内容取工作树字节(git diff <commit> 比的是 commit 与 working tree)。
    tracked = set(base_tree) | set(idx)
    content_map = {p: wt[p] for p in tracked if p in wt}
    new_tree = {p: ("100644", repo.blob_sha(v)) for p, v in content_map.items()}
    return _emit_diff(
        repo,
        base_tree,
        new_tree,
        selected,
        name_only,
        name_status,
        numstat,
        n,
        z,
        cmd,
        kwargs,
        new_bytes=content_map,
        rename_detect=rename_detect,
        ignore_cr=ignore_cr
    )


def _emit_diff(
    repo: Repo,
    old_tree: dict[str, tuple[str, str]],
    new_tree: dict[str, tuple[str, str]],
    selected,
    name_only,
    name_status,
    numstat,
    n,
    z,
    cmd,
    kwargs,
    old_bytes: dict[str, bytes] | None = None,
    new_bytes: dict[str, bytes] | None = None,
    rename_detect: bool = False,
    ignore_cr: bool = False
) -> FakeProc:
    """给定两棵 {path:(mode,sha)} 树, 产出 name-only/name-status/numstat/unified diff。"""
    ZERO = "0" * 40
    old_bytes = old_bytes or {}
    new_bytes = new_bytes or {}
    all_paths = sorted(p for p in set(old_tree) | set(new_tree) if selected(p))

    def blob_bytes(tree: dict[str, tuple[str, str]], path: str, cache: dict[str, bytes]) -> bytes:
        if path in cache:
            return cache[path]
        sha = tree.get(path, ("", ZERO))[1]
        return repo.blob_content(sha) if sha != ZERO and repo.has_object(sha) else b""

    def same_content(p: str) -> bool:
        if old_tree.get(p, ("", ZERO))[1] == new_tree.get(p, ("", ZERO))[1]:
            return True
        if not ignore_cr:
            return False
        ob = blob_bytes(old_tree, p, old_bytes)
        nb = blob_bytes(new_tree, p, new_bytes)
        if _is_binary(ob) or _is_binary(nb):
            return False
        return _norm_lines(ob, True) == _norm_lines(nb, True)

    rename_map: dict[str, tuple[str, str]] = {}
    renamed_old: set[str] = set()
    if rename_detect:
        deleted = [p for p in all_paths if p in old_tree and p not in new_tree]
        added = [p for p in all_paths if p in new_tree and p not in old_tree]

        for old_path in deleted:
            ob = blob_bytes(old_tree, old_path, old_bytes)
            best_path, best_score = "", 0
            for new_path in added:
                if new_path in rename_map:
                    continue
                nb = blob_bytes(new_tree, new_path, new_bytes)
                score = _rename_score(ob, nb, ignore_cr)
                if score > best_score:
                    best_path, best_score = new_path, score
            if best_path and best_score:
                rename_map[best_path] = (old_path, f"R{best_score:03d}")
                renamed_old.add(old_path)
    if name_only:
        changed = sorted(p for p in all_paths if not same_content(p))
        sep = b"\0" if z else b"\n"
        return _wrap(
            cmd, 0,
            sep.join(p.encode("utf-8", "surrogateescape") for p in changed) + (sep if changed else b""), b"", kwargs
        )
    parts: list[bytes] = []
    for p in all_paths:
        old_sha = old_tree.get(p, ("", ZERO))[1]
        new_sha = new_tree.get(p, ("", ZERO))[1]
        if p in renamed_old:
            continue
        ob = blob_bytes(old_tree, p, old_bytes)
        nb = blob_bytes(new_tree, p, new_bytes)
        mode = old_tree.get(p, ("100644", ""))[0] or new_tree.get(p, ("100644", ""))[0] or "100644"
        if p in rename_map and not name_only and not name_status and not numstat:
            old_path, code = rename_map[p]
            ob = blob_bytes(old_tree, old_path, old_bytes)  # 旧侧内容挂旧路径, 不是新路径
            parts.append(f"diff --git a/{old_path} b/{p}\n".encode("utf-8", "surrogateescape"))
            parts.append(f"similarity index {int(code[1:])}%\n".encode("ascii"))
            parts.append(f"rename from {old_path}\nrename to {p}\n".encode("utf-8", "surrogateescape"))
            if ob == nb:
                continue
            parts.append(f"index {old_sha[:7]}..{new_sha[:7]} {mode}\n".encode("ascii"))
            parts.append(f"--- a/{old_path}\n+++ b/{p}\n".encode("utf-8", "surrogateescape"))
            parts.append(_unified_diff(ob, nb, p, old_sha, new_sha, mode, n=n, ignore_cr=ignore_cr, body_only=True))
            continue
        if same_content(p):
            continue
        if name_status:
            if p in rename_map:
                old_path, code = rename_map[p]
                parts.append(f"{code}\t{old_path}\t{p}\n".encode("utf-8", "surrogateescape"))
            elif old_sha == ZERO:
                parts.append(f"A\t{p}\n".encode("utf-8", "surrogateescape"))
            elif new_sha == ZERO:
                parts.append(f"D\t{p}\n".encode("utf-8", "surrogateescape"))
            else:
                parts.append(f"M\t{p}\n".encode("utf-8", "surrogateescape"))
        elif numstat:
            if _is_binary(ob) or _is_binary(nb):
                parts.append(f"-\t-\t{p}\n".encode("utf-8", "surrogateescape"))
            else:
                add, dele = _numstat(ob, nb, ignore_cr)
                parts.append(f"{add}\t{dele}\t{p}\n".encode("utf-8", "surrogateescape"))
        else:
            parts.append(_unified_diff(ob, nb, p, old_sha, new_sha, mode, n=n, ignore_cr=ignore_cr))
    return _wrap(cmd, 0, b"".join(parts), b"", kwargs)


# --------------------------------------------------------------------------- 反射辅助


def _all_refs(self: Repo) -> dict[str, str]:
    """Repo.all_refs: 远程裸仓的 refs(含 heads/tags)。"""
    out = dict(self._packed_refs())
    refs_dir = self.gitdir / "refs"
    if refs_dir.is_dir():
        for p in refs_dir.rglob("*"):
            if p.is_file():
                name = p.relative_to(self.gitdir).as_posix()
                txt = p.read_text(encoding="utf-8", errors="replace").strip()
                if re.fullmatch(r"[0-9a-f]{40}", txt):
                    out[name] = txt
    head = self.head()
    if head and "HEAD" not in out:
        out["HEAD"] = head
    return out


Repo.all_refs = _all_refs  # type: ignore[attr-defined]
Repo._remote_url = lambda self, name: (  # type: ignore[attr-defined]
    (self.gitdir / "config").read_text(encoding="utf-8", errors="replace").split(f'[remote "{name}"]', 1)[1]
    .split("]", 1)[0].split("url =", 1)[1].strip().splitlines()[0]
    if f'[remote "{name}"]' in (self.gitdir / "config").read_text(encoding="utf-8", errors="replace")
    and "url =" in (self.gitdir / "config").read_text(encoding="utf-8", errors="replace").split(f'[remote "{name}"]', 1)[1].split("]", 1)[0]
    else ""
)

# --------------------------------------------------------------------------- 安装接缝


def _is_git(args: Any) -> bool:
    if not args:
        return False
    first = str(args[0]).replace("\\", "/").rsplit("/", 1)[-1].lower()
    return first == "git" or first == "git.exe"


class _Shim:
    """subprocess.run 替身: argv[0]=git 走引擎, 其余(sys.executable 等)走真 subprocess.run。

    必须替换 subprocess 模块对象上的 run 属性(而非某被测模块的命名空间): 被测脚本 import 的
    review_content / review_snapshot 等助手模块各自持有同一个 subprocess 模块对象, 只钉顶层
    模块拦不到助手里的 git 调用。全局替换 + try/finally 复原, 与 pytest 单进程串行执行兼容。
    """
    def __init__(self, saved_run: Any) -> None:
        self._saved = saved_run

    def __call__(self, args: list[str], **kwargs: Any) -> Any:
        if _is_git(args):
            proc = git_run(list(args), kwargs)
            if proc is not None:
                return proc
        return self._saved(args, **kwargs)


_saved_stack: list[Any] = []


def install() -> None:
    """把 subprocess.run 换成假引擎(只拦 git)。调用方 finally 里 uninstall()。可嵌套。"""
    _saved_stack.append(subprocess.run)
    subprocess.run = _Shim(subprocess.run)


def uninstall() -> None:
    if _saved_stack:
        subprocess.run = _saved_stack.pop()
