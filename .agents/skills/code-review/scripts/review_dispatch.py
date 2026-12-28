"""开轮命令与三钉机检: dispatch / verify(计划 26-11-29-0639 B2, 26-12-13-1355 第 2 批改写)。

落点(与 B1 共用批目录, 控制面 reviewer 不可写):
  .review-cache/findings/<anchor12>/
    control/
      dispatch.md      <- 派遣单(契约/三钉/阅读范围/加固类约定/纪律/清单)
      manifest.txt     <- 控制面清单: 逐文件 sha256 + 存在性集合(条件2 基线)
      manifest.sha256  <- 开轮另存的外部锚(D5): manifest.txt 的 sha256, 收轮缺省读它
      status.txt       <- 工作树基线: 路径清单 + 逐脏文件 blob 指纹(条件3 基线)
      cache.txt        <- 缓存基线: .review-cache 全树快照(条件4 基线)
      ledger.json      <- 单一累积台账(B1), 本命令只登记本轮 run 与 verify/void
    r<N>/inbox/        <- reviewer 唯一可写面(files.txt 全量清单 + findings-<face>.json; 不写 pre)
    r<N>/brief-<for>.md <- 复评轮自动带上的上轮清单(D1, 复用 review_handoff 的 brief)

子命令:
  dispatch [--kind review|rereview] [--faces 正确性,安全] [--base <rev>] [--batch B] [--root DIR] [--seam]
      **开轮自带 pack(D1)**: 先调 review_pack.run_pack 现算锚点/规模/分档/基哈希并拍快照, 再落派遣单,
      一个调用完成「pack + 派遣单」; 同步与全量闸门只在批首做一次, 开轮不检查落后(D8)。
      人数与面由脚本按固定表定(D3): review_content.dispatch_faces(total, sensitive), --faces 只作覆盖口;
      派发 K 写进台账 runs.<N>.派发 供 trailer 用。kind 只有 review / rereview(verify 退役, rc=2);
      建 control/ 与 r<N>/inbox/(N = 台账最大轮 + 1, 不复用旧轮);
      前置校验: 台账最新轮仍「非 void 且 post 不是 pass|unverified」-> rc=2 拒开新轮(坑 review-void-before-redispatch);
      --kind rereview 轮自动落 brief-rereview.md; --seam 给派遣单加接缝终审段(D13);
      修复后去向(D7): 有已收轮且工作区有修复时, ledger_facts + resolve_after_fix 判去向 ——
      selfcheck / close 直接打印整行 trailer(自查行 / 复评后修复行 + 现算落后笔数), 不开新轮;
      rereview 改开复评轮。stdout 打印 `CONTROL-MANIFEST <anchor12>/r<N> <sha256>` 作外部锚备份。
  verify --phase pre|post [--control-manifest <sha256>] [--batch B] [--root DIR]
      pre : (排障命令, 派遣单已不引用) HEAD/base_hash/三态探针核验, 离线记 unverified 放行。
      post: 外部锚缺省读 control/manifest.sha256(D5), 显式 --control-manifest 优先;
            控制面哈希比对前先剥掉本 run 的 verify.*(幂等); 四条判红条件任一命中即红 ->
            原子写 runs.<N>.void = true; 开工自检已退役(D10): 不读 pre-<face>.txt, 不因缺它作废;
            探针离线记 unverified 放行; 态翻转记 anomaly 并作废; 远端正常推进只打印。
      输出三态一行: PASS / STOP <原因> + <下一步> / 无法核实 <原因>。
      退出码: 0 通过(含无法核实) / 1 STOP(含判红与 anomaly) / 2 用法与环境错误。
  finalize (收轮命令, 计划 26-12-13-1355 第 3 批): 读另存哈希(缺省 sidecar) -> 收尾复核(verify.post)
      -> 没交件检测 -> 收件校验(ingest) -> 发现清单与初值处置(counts) -> 全部闭合直接打印 trailer。
      只有两种结果: 通过(打印发现清单 + 整行 Review: trailer, agent 逐字写进提交信息即收批) /
      作废重派(打印作废行写明下一步)。三类都落作废: 没交件 / 对象变了(HEAD 变或可评面指纹变) /
      越界写 —— 后两类由 verify.post 判红并 atomically 落 void, finalize 收其非 0 转作废重派,
      没交件由 finalize 自己按台账最新轮 faces 查 findings-<face>.json 后落 void。
      面取台账 runs.<latest>.faces(D10: 只查 findings, 不查 pre); 零发现也必须交 []。
      "全部闭合" = 本批非 void 轮全部过 verify.post 且至少一条已收轮(counts 的 fail-closed 口径),
      全部闭合时调 review_handoff.build_trailer 现算落后笔数(_behind_count)与复评后修复行数,
      一次打印整行; 不闭合则原样透传 counts 的拒出码, 不打 trailer。
      可重入: 重跑不重置 agent 已改的处置(ingest 的 by 标记保证, 第 1 批已实测);
      改过处置再跑一次 finalize 得最终 trailer。改处置与重跑之间的树变化不管 —— 与现有信任模型
      一致(trailer 的 <N> 行 / · 基 在打印那一刻现算; post 对已 PASS 的轮有幂等短路, 不再复查树)。

只读证明的四条判红条件(单点在计划 §03 机件三):
  1) base_hash 变; 2) control/ 与外部锚不符; 3) 相对 status.txt 出现可评面新路径或指纹变;
  4) 相对 cache.txt 的 .review-cache 全树变化(排除本批 control/ + 本 run inbox/ + 本 run brief-*.md)。

改动面: review_pack.py 抽 run_pack 供开轮调用; review_handoff.py 加 build_trailer/counts_of 供 trailer 生成
        (第 3 批复用); review_dispatch.py 自助开轮; check_review_trace.py 认 `· 复评后修`/`· 落后` 信息字段。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import posixpath
import re
import shutil
import subprocess
import sys
from pathlib import Path

# F-13(计划 26-12-28-0236): 同目录共享模块只在导入期间临时进 sys.path, 导入完原地恢复。
_saved_sys_path = list(sys.path)
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from review_content import (  # noqa: E402
        DEST_CLOSE,
        DEST_REREVIEW,
        DEST_SELFCHECK,
        BOOKKEEPING_PREFIXES,
        FACTS_COLLECTED,
        REVIEW_CFG,
        SNAPSHOT_CACHE_PREFIX,
        _counted,
        dispatch_faces,
        gate_rules,
        resolve_after_fix,
        sensitive_batch,
    )
    from review_handoff import (  # noqa: E402
        _batch_dir,
        _die,
        _findings_root,
        _flat,
        _ledger_path,
        _load_ledger,
        _now,
        _prune_batches,
        _resolve_batch,
        _run_no,
        _snapshot_entry_soft,
        _snapshot_meta,
        _write_ledger,
        build_trailer,
        cmd_brief,
        cmd_counts,
        cmd_ingest,
        ledger_facts,
        max_dispatch_runs,
    )
    from review_pack import (  # noqa: E402
        DEFAULT_WINDOW, _load_gate_lines, _match_rule, _resolve_root, anchor_commit, run_pack,
    )
    from review_snapshot import SELFCHECK_LINE_LIMIT, last_entry  # noqa: E402
finally:
    sys.path[:] = _saved_sys_path

KINDS = ("review", "rereview")  # 定点核验(kind=verify)已并入复评: 首轮 review, 其后一律 rereview(计划 26-12-13-1355 D6)
PROBE_STATES = ("remote", "local", "offline")
DEFAULT_FACES = ("正确性", )  # 单面缺省; 分面档由调用方显式 --faces 正确性,安全
PASS_STATES = ("pass", "unverified")  # counts 闸同款: anomaly 不在此列
# 2c: 计划指针与项目路径单点在 lane.toml [review], 代码只读配置键
PLAN_REL = REVIEW_CFG["plan_rel"]
ARCHIVE_REL = REVIEW_CFG["archive_rel"]
DISPATCH_REL = ".agents/skills/code-review/scripts/review_dispatch.py"
PINS_OPEN = "<!-- DISPATCH-PINS -->"
PINS_CLOSE = "<!-- /DISPATCH-PINS -->"
PIN_KEYS = (
    "RUN",
    "KIND",
    "FACES",
    "BASE",
    "BASE_HASH",
    "HEAD",
    "TIP",
    "BRANCH",
    "PROBE",
    "CONTROL",
    "INBOX",
)
MANIFEST_NAME = "manifest.txt"
# 开轮时另存的外部锚(D5): control/ 里放 manifest.txt 的 sha256, 收轮命令缺省读它; 清单哈希显式跳过
# 这个文件自身(否则 manifest 内容含锚、锚又取自 manifest, 自咬无解)。外部锚只在开轮 stdout 打印一次备份。
MANIFEST_HASH_NAME = "manifest.sha256"
PRINT_LIMIT = 10  # 判红/放行清单最多逐行打印条数(其余给总数)
GIT_TIMEOUT = 60  # 所有 git 子进程的硬超时(秒): 派遣/核验不得因网络或大仓无限挂
FACE_RE = re.compile(r"[\w\u4e00-\u9fff-]+")  # 面名白名单: 字母/数字/下划线/中文/连字符
CHUNK = 1024 * 1024  # 哈希分块读的块大小


class _GitTimeout(RuntimeError):
    """git 子进程超时: 探针里归 offline, 其余路径按 rc=2 处理。"""


# 已知残余窗口(不做机检, 计划 §07 登记): `.git/info/exclude` / `.git/info/attributes` 等 `.git/`
# 内部是哈希盲区 —— status/cache 两条基线都看不见这类注入; 本命令只按已声明面判红, 不假装能拦。
# 同理, 被 gitignore 忽略的路径不进 status 的可评面(与 review_content 的假源一致), 属同一层边界。

# --------------------------------------------------------------------------- 小工具


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    """分块读哈希: 大文件不整块进内存(缓存目录里可能有很大的旧快照)。"""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_text(path: Path, text: str) -> None:
    """原子写(临时文件 + replace); 路径可能含非 UTF-8 字节, 用 surrogateescape 往返。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        # 关闭行尾翻译: 基线字节必须与哈希输入逐字节一致
        with open(tmp, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as fh:
            fh.write(text)
        tmp.replace(path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _read_text(path: Path) -> str:
    # newline="": 不做行尾归一, 读回的文本编码后与磁盘字节一致(manifest 哈希比对用)
    with open(path, "r", encoding="utf-8", errors="surrogateescape", newline="") as fh:
        return fh.read()


def _read_text_soft(path: Path) -> str | None:
    """控制面读失败不抛 traceback: 打印一行并按 None(调用方判红)处理。"""
    try:
        return _read_text(path)
    except OSError as exc:
        print(f"[warn] 控制面文件不可读: {_flat(path)}: {exc}")
        return None


def _git_raw(root: Path, args: list[str], timeout: int = GIT_TIMEOUT) -> subprocess.CompletedProcess:
    """git 原始字节输出; 超时抛 _GitTimeout(由调用方决定 offline 或 rc=2), 启动失败 rc=2。"""
    cmd = ["git", "-c", "core.quotepath=off", *args]
    try:
        return subprocess.run(cmd, cwd=str(root), capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise _GitTimeout(f"git {' '.join(args)} 超过 {timeout}s") from exc
    except OSError as exc:
        _die(f"git 启动失败: {exc}", "确认 git 可用且当前目录是仓库")


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    """非探针路径的 git 调用: 超时按用法/环境错误 rc=2(附下一步), 不得无限挂。"""
    try:
        return _git_raw(root, list(args))
    except _GitTimeout as exc:
        _die(f"git 命令超时: {exc}", "检查网络/仓库状态后重试, 不要反复重试")


def _git_ok(root: Path, *args: str) -> bytes:
    proc = _git(root, *args)
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip()
        _die(f"git {' '.join(args)} 失败: {detail}", "检查仓库状态后重试")
    return proc.stdout


def _dec(raw: bytes) -> str:
    return raw.decode("utf-8", "surrogateescape")


def _limited(items: list[str]) -> list[str]:
    shown = items[:PRINT_LIMIT]
    if len(items) > PRINT_LIMIT:
        shown.append(f"... 共 {len(items)} 项")
    return shown


# --------------------------------------------------------------------------- 批次态探针


def _branch(root: Path) -> str:
    """当前分支名; 分离头指针时用 "HEAD"(此时 refs/heads/HEAD 通常不存在 -> local 态)。"""
    name = _dec(_git_ok(root, "rev-parse", "--abbrev-ref", "HEAD")).strip()
    return name or "HEAD"


def _head(root: Path) -> str:
    return _dec(_git_ok(root, "rev-parse", "HEAD")).strip().lower()


def _probe(root: Path, branch: str) -> tuple[str, str, str]:
    """分支态三态(与旧有三钉自检同源): remote(有该 ref) / local(成功但无该 ref) / offline(命令失败)。

    返回 (state, tip, reason); tip 仅在 remote 态有值。探针超时归 offline(与命令失败同义:
    派遣时/核验时都无法核实远端), 不让 TLS/网络卡死整条命令。
    """
    try:
        proc = _git_raw(root, ["ls-remote", "origin", f"refs/heads/{branch}"])
    except _GitTimeout as exc:
        return "offline", "", " ".join(str(exc).split())
    if proc.returncode != 0:
        raw = proc.stderr.decode("utf-8", "replace").strip() or f"ls-remote 退出码 {proc.returncode}"
        return "offline", "", " ".join(raw.split())  # 单行化: 三态输出必须是一行
    ref = f"refs/heads/{branch}"
    for line in _dec(proc.stdout).splitlines():
        sha, _, name = line.partition("\t")
        if name.strip() == ref:
            return "remote", sha.strip().lower(), ""
    return "local", "", ""


# --------------------------------------------------------------------------- 工作树 / 缓存基线


def _status_entries(root: Path) -> list[tuple[str, str]]:
    """git status --porcelain -z 的 (XY, path); 剔除 .review-cache/; 改名只记目标路径。"""
    out = _git_ok(root, "status", "--porcelain", "-z", "--untracked-files=all")
    parts = out.split(b"\0")
    entries: list[tuple[str, str]] = []
    i = 0
    while i < len(parts):
        chunk = parts[i]
        if not chunk:
            i += 1
            continue
        code = chunk[:2].decode("ascii", "replace")
        path = _dec(chunk[3:])
        if not path.startswith(SNAPSHOT_CACHE_PREFIX):
            entries.append((code, path))
        i += 2 if (code[:1] in ("R", "C") or code[1:2] in ("R", "C")) else 1
    return entries


def _blob_hash(root: Path, path: str) -> str:
    """工作树内容指纹(== 已提交时的 blob 哈希); 读不到(删除/目录/怪字符)记 "-"。

    git 本身起不来/超时由 _git 走 rc=2(不吞成 "-": 那是环境错误, 不是单文件不可读)。
    """
    proc = _git(root, "hash-object", "--", path)
    if proc.returncode != 0:
        return "-"
    return proc.stdout.decode("ascii", "replace").strip() or "-"


def _is_reviewable(path: str) -> bool:
    return not path.startswith(SNAPSHOT_CACHE_PREFIX) and _counted(path)


def _status_rows(root: Path, entries: list[tuple[str, str]]) -> list[tuple[str, str, str]]:
    """(指纹, R|B, 路径); R=可评面(条件3), B=记账/生成物面(放行但打印)。"""
    rows = []
    for _code, path in sorted(entries, key=lambda e: e[1]):
        mark = "R" if _is_reviewable(path) else "B"
        rows.append((_blob_hash(root, path), mark, path))
    return rows


def _status_text(root: Path, anchor12: str, run_no: int, entries: list[tuple[str, str]]) -> str:
    rows = _status_rows(root, entries)
    lines = [
        f"# 派遣时点工作树基线 {anchor12}/r{run_no} (mtime {_now()})",
        "# 格式: <blob 指纹|->  <R|B>  <path>   R=可评面(条件3), B=记账/生成物面(放行但打印)",
        "# porcelain(已剔除 .review-cache/):",
    ]
    lines += [f"# {code} {path}" for code, path in entries]
    lines.append("# 指纹:")
    lines += [f"{digest}  {mark}  {path}" for digest, mark, path in rows]
    return "\n".join(lines) + "\n"


def _parse_status_text(text: str) -> dict[str, tuple[str, str]]:
    """path -> (mark, digest); 注释行跳过。"""
    out: dict[str, tuple[str, str]] = {}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        bits = line.split("  ", 2)
        if len(bits) != 3:
            continue
        digest, mark, path = bits
        out[path] = (mark, digest)
    return out


def _current_status(root: Path) -> dict[str, tuple[str, str]]:
    return {path: (mark, digest) for digest, mark, path in _status_rows(root, _status_entries(root))}


def _cache_entries(root: Path, anchor12: str, run_no: int) -> list[tuple[str, str]]:
    """`.review-cache/` 全树 (相对路径, sha256), 排除本批 control/ + 本 run inbox/ + 本 run brief-*.md。"""
    base = root / SNAPSHOT_CACHE_PREFIX
    if not base.is_dir():
        return []
    control = f"{SNAPSHOT_CACHE_PREFIX}findings/{anchor12}/control/"
    run_rel = f"{SNAPSHOT_CACHE_PREFIX}findings/{anchor12}/r{run_no}"
    inbox = run_rel + "/inbox/"
    out = []
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if rel.startswith(control) or rel.startswith(inbox):
            continue
        name = posixpath.basename(rel)
        if posixpath.dirname(rel) == run_rel and name.startswith("brief-") and name.endswith(".md"):
            continue
        try:
            digest = _sha256_file(path)
        except OSError as exc:
            # 单文件不可读不炸整条命令: 按 "-" 记, 两侧一致时放行、变可读/不可读时判红
            print(f"[warn] 缓存文件不可读(按 - 处理): {_flat(rel)}: {exc}")
            digest = "-"
        out.append((rel, digest))
    return out


def _cache_text(entries: list[tuple[str, str]], anchor12: str, run_no: int) -> str:
    lines = [
        f"# 派遣时点缓存基线 {anchor12}/r{run_no} (mtime {_now()})",
        "# 排除面: 本批 control/ + 本 run inbox/ + 本 run brief-*.md",
    ]
    lines += [f"{digest}  {rel}" for rel, digest in entries]
    return "\n".join(lines) + "\n"


def _parse_hash_table(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        bits = line.split("  ", 1)
        if len(bits) != 2:
            continue
        out[bits[1]] = bits[0]
    return out


# --------------------------------------------------------------------------- 控制面清单


def _control_files(control_dir: Path) -> list[str]:
    return sorted(p.relative_to(control_dir).as_posix() for p in control_dir.rglob("*") if p.is_file())


def _manifest_text(control_dir: Path, overrides: dict[str, bytes] | None = None) -> str:
    """控制面清单: 存在性集合 + 逐文件 sha256。

    manifest.txt 自身记 "-" 由外部锚兜底; manifest.sha256(开轮另存的外部锚, D5)也跳过 —— 它的内容
    就是 manifest.txt 的哈希, 收进清单会与锚互咬(清单含锚、锚取自清单), 无确定解。两文件都被
    verify post 的哈希比对自然隔离: 外部锚读 sidecar, manifest 比对读清单本身。
    """
    files = set(_control_files(control_dir)) | set(overrides or {})
    files.discard(MANIFEST_NAME)
    files.discard(MANIFEST_HASH_NAME)
    names = sorted(files | {MANIFEST_NAME})
    lines = [
        f"# control manifest ({len(names)} 个文件)",
        "EXISTS " + " ".join(names),
    ]
    for name in names:
        if name == MANIFEST_NAME:
            lines.append(f"-  {name}")
            continue
        if overrides and name in overrides:
            digest = _sha256_bytes(overrides[name])
        else:
            try:
                digest = _sha256_file(control_dir / name)
            except OSError as exc:
                # 控制面单文件不可读不炸命令: 记 "-" 后与基线自然不符(判红)
                print(f"[warn] 控制面文件不可读(按 - 处理): {_flat(name)}: {exc}")
                digest = "-"
        lines.append(f"{digest}  {name}")
    return "\n".join(lines) + "\n"


def _ledger_bytes(ledger: dict) -> bytes:
    return (json.dumps(ledger, ensure_ascii=False, indent=1) + "\n").encode("utf-8", "surrogateescape")


def _ledger_without_run_verify(ledger: dict, run_key: str) -> bytes:
    """幂等关键: 比对控制面哈希前先剥掉本 run 的 verify.*(还原成 dispatch 时的空壳)。"""
    data = json.loads(json.dumps(ledger))
    run = data.get("runs", {}).get(run_key) if isinstance(data.get("runs"), dict) else None
    if isinstance(run, dict):
        run["verify"] = {}
    return _ledger_bytes(data)


# --------------------------------------------------------------------------- 派遣单文本


def _pins_block(pins: dict[str, str]) -> str:
    body = "\n".join(f"{key} {pins[key]}" for key in PIN_KEYS)
    return f"{PINS_OPEN}\n{body}\n{PINS_CLOSE}"


def _read_pins(path: Path) -> dict[str, str] | None:
    if not path.is_file():
        return None
    text = _read_text(path).replace("\r\n", "\n").replace("\r", "\n")  # 容忍编辑器把单写成 CRLF
    m = re.search(re.escape(PINS_OPEN) + r"\n(.*?)\n" + re.escape(PINS_CLOSE), text, re.S)
    if not m:
        return None
    pins: dict[str, str] = {}
    for line in m.group(1).splitlines():
        mm = re.fullmatch(r"([A-Z_]+) (.*)", line)
        if mm:
            pins[mm.group(1)] = mm.group(2).strip()
    return pins if all(key in pins for key in PIN_KEYS) else None


def _faces_of(pins: dict[str, str]) -> list[str]:
    return [face for face in (pins.get("FACES") or "").split(",") if face]


def _reviewable_files(root: Path, base_rev: str, entries: list[tuple[str, str]]) -> list[str]:
    """可评文件 = base->工作树的已跟踪改动 + 未跟踪文件, 经排除面过滤。"""
    out = _dec(_git_ok(root, "diff", "--name-only", "--no-renames", base_rev))
    paths = {p for p in out.splitlines() if p.strip()}
    for _code, path in entries:
        paths.add(path)
    return sorted(p for p in paths if _is_reviewable(p))


def _sensitive_hits(root: Path, base_rev: str, files: list[str], untracked: set[str],
                    red_lines: list[str]) -> tuple[list[str], list[str]]:
    """(敏感面命中, 红线命中); 都是提示面, 不是闸门。

    敏感面走 review_content.sensitive_batch 单点(与 pack、提交闸门同一个函数): 只扫代码或配置路径, 路径词
    大小写不敏感, 已跟踪文件只看 base -> 工作树的新增行, 未跟踪文件看全文。行号给 reviewer 直接定位:
    路径词命中记 `<路径> (路径标记)`, 行命中记 `<路径>:<行号>`; 截断/不可读照打一行(派遣是交互面, 不像
    闸门要求通过即静默), 单个坏文件不打挂派遣。
    """
    red = [f"{rel} (红线 {pattern})" for rel in files for pattern in red_lines if _match_rule(rel, pattern)]
    tracked = [rel for rel in files if rel not in untracked]
    sensitive = [
        f"{rel} (路径标记)" if lineno == 0 else f"{rel}:{lineno}"
        for rel, lineno in sensitive_batch(root, tracked, untracked, base_rev, note=print, red_lines=red_lines)
    ]
    return sensitive, red


def _bullets(items: list[str], empty: str = "无") -> list[str]:
    return [f"- {_flat(item)}" for item in _limited(items)] if items else [f"- {empty}"]


def _dispatch_text(
    root: Path,
    anchor12: str,
    run_no: int,
    kind: str,
    faces: list[str],
    base_rev: str,
    base_hash: str,
    head: str,
    branch: str,
    probe: str,
    tip: str,
    inbox: Path,
    files: list[str],
    sensitive: list[str],
    red: list[str],
    total_lines: int = 0,
    seam: bool = False,
) -> str:
    # 红线文案从闸门配置读(lane.toml [review].gate_config), 代码不内嵌项目红线路径
    global_reds, _global_warns = gate_rules(root, quiet=True)
    red_global_text = " / ".join(global_reds) if global_reds else "闸门配置 red_lines"
    bookkeeping_text = " · ".join(p for p in BOOKKEEPING_PREFIXES if p != SNAPSHOT_CACHE_PREFIX)
    run_key = f"r{run_no}"
    # F-18: 全量清单落盘 inbox/files.txt(评审者按文件读全部), PRINT_LIMIT 只管正文终端摘要
    files_path = inbox / "files.txt"
    pins = {
        "RUN": run_key,
        "KIND": kind,
        "FACES": ",".join(faces),
        "BASE": base_rev,
        "BASE_HASH": base_hash,
        "HEAD": head,
        "TIP": tip or "-",
        "BRANCH": branch,
        "PROBE": probe,
        "CONTROL": (Path(inbox).parent.parent / "control").as_posix(),
        "INBOX": inbox.as_posix(),
    }
    state_note = {
        "remote": f"远端有 refs/heads/{branch}(tip {tip[:12]})",
        "local": f"ls-remote 成功但远端没有 refs/heads/{branch}(本地态)",
        "offline": "ls-remote 本身失败(离线/远端不可达, 派遣时无法核实 tip)",
    }[probe]
    lines = [
        f"# 评审派遣单 {anchor12}/{run_key} ({kind})",
        "",
        _pins_block(pins),
        "",
        "## 只读契约(唯一写面)",
        f"- 禁止一切写操作; **唯一例外** = 写 `{inbox.as_posix()}/` 内的 findings-<face>.json。",
        "- **零发现也必须交 `[]`**(没写文件与零发现无法区分, 会变成无限重派)。",
        "- control/ 与缓存其余路径一律不可写; 越界由 verify post 判红, 该轮作废重派。",
        "",
        "## 三钉(脚本现算, 不要自己判)",
        f"- base(评审基准修订): `{base_rev}`",
        f"- base_hash(评审对象哈希): `{base_hash}`",
        f"- head(派遣时 HEAD): `{head}`",
        f"- tip(远端 {branch} 派遣时 tip): `{tip or '无(本地态/离线)'}`",
        f"- 分支态(脚本判定): **{probe}** —— {state_note}",
        "",
        "## 可评文件清单",
        *_bullets(files),
        f"- 全量清单({len(files)} 个, 评审者按文件读全部): `{files_path.as_posix()}`",
        "",
        "## 阅读范围(计划 26-12-13-1355 D16)",
        f"- 读哪些: 下方全量清单 `{files_path.as_posix()}` 共 {len(files)} 个文件, 每个评审者读整批(不按文件组切段)。",
        f"- 读多少: 本批实算 {total_lines} 行; 超限只多派评审者, 不切段(D3)。",
        "- 不读什么: 「不报清单」里的记账类/生成物、.review-cache/、control/ 控制面、台账与旧轮 findings; "
        f"红线文件({red_global_text})只认路径不读内容(出现即停)。",
        f"- 取法: `git -c core.quotepath=off diff {base_rev} -- <path>`(工作树改动不在提交里, 不用 git show)。",
        "",
        "## 加固类约定(计划 26-12-13-1355 D12)",
        "- 加固类建议属于本批范围, 不算计划外缺陷: relevance 标「相关」, severity 不低于 minor;",
        "- 不受「只报本次改动引入的问题」限制 —— 照报并给修法, 入账初值即修(主 agent 不同意才改)。",
        "",
        "## 敏感面与红线",
        "### 安全敏感面(命中即重点看, 不豁免评审)",
        *_bullets(sensitive),
        "### 红线(出现即停, 不要改)",
        *_bullets(red),
        f"- 红线全局清单(提交闸门 red_lines): {red_global_text}(出现即停)。",
        "",
        "## git diff 取法",
        f"- 全批: `git -c core.quotepath=off diff {base_rev} -- .`",
        f"- 单文件: `git -c core.quotepath=off diff {base_rev} -- <path>`",
        "- 只看改动行: 加 `--unified=3`; 不要用 `git show` 代替(工作树改动不在提交里)。",
        "",
        "## 不报清单(已排除)",
        f"- 记账类与生成物(不计行、不进可评清单): {bookkeeping_text} · `_index*.md` 兜底。",
        "- 本批台账与旧轮 findings 不重报; 只报本次改动引入的问题(加固类除外, 见上)。",
        "",
        "## findings schema(数组; 零发现交 `[]`)",
        "```json",
        "[",
        "  {",
        '    "file": "src/example/x.py",',
        '    "line": 42,',
        '    "quote": "单行内连续引文(>=4 字符, 与源码逐字一致)",',
        '    "severity": "blocker|major|minor|nit",',
        '    "claim": "问题一句话",',
        '    "relevance": "相关|不相关",',
        '    "fix": "修法一句话"',
        "  }",
        "]",
        "```",
        "- 合并口径 (run, file, quote) 由主 agent 的 ingest 做; 你只按面落一个文件。",
        "",
        "## 交件面(绝对路径)",
        f"- inbox: `{inbox.as_posix()}`",
        f"- 逐面 findings: {', '.join(f'{inbox.as_posix()}/findings-{face}.json' for face in faces)}",
        "",
    ]
    if seam:
        lines += [
            "## 接缝终审(收口批旗标 --seam, 计划 26-12-13-1355 D13)",
            "- 只看跨批接缝: 接口/数据结构漂移、同一机制两套、测试面遗漏、偏离计划; 不重评已评代码。",
            "- 本轮发现只报上述四类接缝问题; 已评过的代码不重复报, 零接缝发现照交 `[]`。",
            "",
        ]
    lines += [
        "## 指路四件",
        f"- 档案: `{ARCHIVE_REL}`(本批评审记录与交接单在此, 按目录内索引找)",
        f"- 计划: `{PLAN_REL}`",
        f"- 涉改模块: 见全量清单 `{files_path.as_posix()}`({len(files)} 个文件)",
        f"- 敏感面: 见上方「敏感面与红线」({len(sensitive)} 处命中)",
        f"- base: `{base_rev}`",
        "",
        "## 防挂死纪律",
        "- 纯静态审读: 只读代码与 diff, 不执行被审代码。",
        "- 禁 pytest / 禁 uv(本仓 uv trampoline 有坏掉的先例)。",
        "- 任何命令预期 <= 2 分钟; 超时就停手并在回报里说明, 不要反复重试。",
        "- 不提交, 不 sync, 不改任何文件(除 inbox)。",
        "- 开工自检已退役(D10): 不跑 pre、不写 pre-<face>.txt; 交件只看 findings-<face>.json。",
    ]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- dispatch


def _run_no_next(runs: dict) -> int:
    """新轮编号 = 台账最大轮 + 1; 台账不存在/无轮建 r1(不复用当前轮)。"""
    nums = [n for n in (_run_no(key) for key in runs) if n >= 0]
    return max(nums) + 1 if nums else 1


def _open_round_blocker(runs: dict) -> tuple[str, str] | None:
    """台账最新轮仍「非 void 且 post 不是 pass|unverified」-> 返回 (轮键, post 态), 否则 None。

    verify(pre/post)只锚台账最新轮(`_latest_run`), 没有指旧轮的形参: 一旦开了新轮, 旧轮就再没有
    任何脚本路径能补 post 或落 void, `review.findings.counts` 从此恒拒出(坑
    review-void-before-redispatch, 两次复发都是本命令放行)。故开新轮前先判最新轮是否已闭合:
    已 void(弃用)或 post 已 pass|unverified(评审收尾过)才放行。分面档的多个面是同一个 run 里的
    FACES, 不走并行多轮, 不受本校验影响。
    """
    latest = _latest_run(runs)
    if latest is None:
        return None
    run_key = latest[0]
    run = runs.get(run_key)
    if not isinstance(run, dict):  # _load_ledger 已校验形态, 这里只防手改后的非 dict
        return None
    if run.get("void"):  # 与 counts 同口径: 真值即作废(不要求 is True)
        return None
    state = _post_state(run)
    if state in PASS_STATES:
        return None
    return run_key, state


def _kind_arg(value: str) -> str:
    """--kind 取值校验: verify 已并入复评, 传它单独给一句去向(其余非法值交给 choices 的通用报错)。

    放在 argparse 的 type 上而不是 cmd_dispatch 里: 用法错误在任何 IO(读 snapshot / 探针 / 建目录)之前
    就以 rc=2 止步, 不存在「先建了轮目录再发现 kind 不认」的半成品。
    """
    if value == "verify":
        raise argparse.ArgumentTypeError("verify 已退役(定点核验已并入复评), 用 --kind rereview")
    return value


def _valid_faces(raw: str | None) -> list[str]:
    if raw is None:
        return list(DEFAULT_FACES)
    faces = [part.strip() for part in raw.split(",")]
    faces = [face for face in faces if face]
    if not faces:
        _die("--faces 不能为空", "传逗号分隔的面名, 如 --faces 正确性,安全")
    for face in faces:
        if not FACE_RE.fullmatch(face):
            _die(
                f"--faces 面名非法(只认字母/数字/下划线/中文/连字符): {face!r}",
                "改用形如 正确性 或 security 的短面名(不得含空白、控制字符或路径分隔符)",
            )
    return list(dict.fromkeys(faces))  # 去重保序: 重复面不得要求两份同名 pre 文件


def _behind_count(root: Path, branch: str, tip: str, probe: str) -> int | None:
    """现算 HEAD 落后远端笔数(D8): 仅 remote 态且 tip 可比时给实数; 本地态/离线给 None(不可核实)。

    打印 trailer 的命令现算它(随提交进 git 历史供两周复查分组); 不据此判红 —— 齐平字段已退役,
    落后只是信息字段。
    """
    if probe != "remote" or not tip:
        return None
    proc = _git(root, "rev-list", "--count", f"HEAD..{tip}")
    if proc.returncode != 0:
        return None
    return int(proc.stdout.decode("ascii", "replace").strip() or "0")


def _destination(
    root: Path,
    anchor12: str,
    info: dict,
    behind: int | None,
    *,
    total: int | None = None,
    sensitive: bool = False,
    max_dispatch: int | None = None,
) -> tuple[str | None, str | None]:
    """修复后去向(D7 + 26-12-25-0949 尺寸规则) -> (去向, trailer 或 None)。

    selfcheck / close 给出整行 trailer, 调用方只打印不开新轮; rereview 给出 (DEST_REREVIEW, None),
    调用方据此开复评轮(即便用户传的是 --kind review)。未收轮、没有台账、台账不可读、工作区无修复
    都给 (None, None): 不下结论, 按普通开轮处理(fail-closed)。total/sensitive/max_dispatch 是尺寸
    规则的输入(run_pack 现算的批规模与敏感面 + 台账各非 void 轮最大派发), 成对传给 resolve_after_fix;
    不传 = 旧口径(单测直调), 规则不参与。
    """
    state, rounds, blocker_fix = ledger_facts(root, anchor12)
    if state != FACTS_COLLECTED:
        return None, None
    inc = info.get("increment")
    if not isinstance(inc, int) or isinstance(inc, bool):
        inc = None
    if not ((inc or 0) > 0 or blocker_fix > 0):
        return None, None
    red = info.get("red") or []
    blocked = f"本批触红线: {', '.join(red[:3])}" if red else None
    dest, _reason = resolve_after_fix(
        rounds,
        inc,
        blocker_fix > 0,
        SELFCHECK_LINE_LIMIT,
        blocked=blocked,
        total_lines=total,
        sensitive=sensitive,
        max_dispatch=max_dispatch,
    )
    if dest == DEST_SELFCHECK:
        return dest, build_trailer(root, anchor12, selfcheck_lines=inc, behind=behind)
    if dest == DEST_CLOSE:
        return dest, build_trailer(root, anchor12, rereview_fix_lines=inc, behind=behind)
    return dest, None  # DEST_REREVIEW: 开复评轮


def cmd_dispatch(args: argparse.Namespace) -> int:
    root = _resolve_root(args.root, require_git=True)
    # 用法错误先于任何写入(零副作用): kind / faces 先校验, 再跑自带 pack
    kind = args.kind
    if kind not in KINDS:
        _die(f"--kind 非法: {kind!r}", f"改用 {'|'.join(KINDS)} 之一")
    override = _valid_faces(args.faces) if args.faces is not None else None
    seam = bool(getattr(args, "seam", False))

    if args.base is None and not anchor_commit(root):
        _die("仓库还没有任何提交且未给 --base —— 无批可言", "先提交一笔, 或显式 --base <rev>")

    # 拒开零副作用前置校验(code-review 评审 C2): run_pack 会拍快照(有副作用), 先用只读台账判定
    # 最新轮是否已闭合。锚点口径与 run_pack 之后的权威 _resolve_batch 一致: --batch 走解析;
    # 无 --batch 但给了 --base 时按 run_pack 拍快照的 base(rev-parse --verify 解析)前 12 位;
    # 只有两者都没给才取 anchor_commit 前 12 位。全程不落盘、不提前建批目录。
    # --base 解析失败时这里跳过, 交给后续 run_pack 报错(与它同一解析法, 不抢它的错误文案)。
    if args.batch:
        early_anchor12, _ = _resolve_batch(root, args.batch)
    elif args.base:
        base_proc = _git(root, "rev-parse", "--verify", args.base)
        early_anchor12 = (base_proc.stdout.decode("ascii", "replace").strip()[:12] if base_proc.returncode == 0 else "")
    else:
        anchor = anchor_commit(root)
        early_anchor12 = anchor[:12] if anchor else ""
    if early_anchor12:
        early_ledger = _ledger_path(root, early_anchor12)
        if early_ledger.is_file():
            # 开新轮的前提(坑 review-void-before-redispatch 的守阵): verify 只锚台账最新轮, 开了新轮
            # 旧轮就再没有脚本路径能补 post 或落 void。拒开时把两条出路一起写进失败行, 免得反复重试。
            blocked_round = _open_round_blocker(_load_ledger(early_ledger, create=False).get("runs") or {})
            if blocked_round:
                stale_key, stale_state = blocked_round
                _die(
                    f"台账最新轮 {stale_key} 还是「非 void 且无 post」(post={stale_state or '缺失'}), 拒开新轮",
                    "评审者还活着就等它交件并走完 post 与 ingest; 确定弃用它, 趁它还是台账最新轮先跑 "
                    f"commands run review.dispatch.verify --phase post --control-manifest "
                    f"<{stale_key} 派遣单打印的 sha256> 闭合它(守阵判红或 anomaly 判 void, 证据有效判 pass), "
                    "再重跑本命令开新轮",
                )

    # 开轮自带 pack(计划 26-12-13-1355 第 2 批): 一个调用完成 pack + 派遣单。
    # 同步与全量闸门只在本批首轮做一次(D8), 这里不检查落后 —— 复评轮更不再查(pre 已退役, post 只报告)。
    pack = run_pack(root, args.base, fmt=not getattr(args, "no_fmt", False))
    base_rev = pack["base"]
    base_hash = pack["base_hash"]
    total = pack["total"]

    # 权威锚点在 pack 之后解析(run_pack 刚把本锚点写成快照末条): 派生批目录/台账路径供开轮落盘。
    anchor12, _ = _resolve_batch(root, args.batch)
    batch_dir = _batch_dir(root, anchor12)
    control_dir = batch_dir / "control"
    ledger_path = _ledger_path(root, anchor12)
    peek = _load_ledger(ledger_path, create=True, anchor=anchor12, base_hash="")

    # C2 第二道闸: 早期校验按多种锚点口径派生批键, 权威锚点解析后再只读复校一次, 堵住
    # --base != anchor_commit 等口径缝隙(早期查的可能是别的批, 权威批的未闭合轮会漏判)。
    # 此处在 pack 之后、快照可能已拍, 但覆盖的是早期漏判的缝隙, 不再放行带未闭合轮的开轮。
    blocked_round = _open_round_blocker(peek.get("runs") or {})
    if blocked_round:
        stale_key, stale_state = blocked_round
        _die(
            f"台账最新轮 {stale_key} 还是「非 void 且无 post」(post={stale_state or '缺失'}), 拒开新轮",
            "评审者还活着就等它交件并走完 post 与 ingest; 确定弃用它, 趁它还是台账最新轮先跑 "
            f"commands run review.dispatch.verify --phase post --control-manifest "
            f"<{stale_key} 派遣单打印的 sha256> 闭合它(守阵判红或 anomaly 判 void, 证据有效判 pass), "
            "再重跑本命令开新轮",
        )

    if not base_hash:
        base_hash = str(peek.get("base_hash") or "")
    if not base_hash:
        _die(
            "无法确定 base_hash(snapshot 末条缺值且台账无记录)",
            "检查 .review-cache/snapshot.json 后重跑本命令(pack 会现算基哈希)",
        )

    head = _head(root)
    branch = _branch(root)
    probe, tip, _probe_reason = _probe(root, branch)

    # 修复后去向(D7): 仅首轮 kind=review 时判; 命中自查/收批就只打印 trailer, 不开新轮。
    # 落后笔数在打印 trailer 时现算(D8); 本地态/离线给「不可核实」, 不判红。
    if kind == "review":
        behind = _behind_count(root, branch, tip, probe)
        dest, trailer = _destination(
            root,
            anchor12,
            pack.get("info") or {},
            behind,
            total=total,
            sensitive=bool(pack["sensitive"]),
            max_dispatch=max_dispatch_runs(peek.get("runs") or {}),
        )
        if trailer is not None:
            print("去向: 修复后收批(不发新派遣单)")
            print(trailer)
            print("提示: 把上面 Review: 整行逐字写进提交信息; 落后笔数为信息字段, 不判红")
            return 0
        if dest == DEST_REREVIEW:
            print("[note] 去向: 复评一轮(修了 blocker / 超自查阈值 / 批涨过 400 行派发不足), 改开 rereview 轮")
            kind = "rereview"

    # 人数与面由脚本定(D3): dispatch_faces 固定表, --faces 只作覆盖口; 派发 K 写进台账供 trailer 用
    faces = override if override is not None else list(dispatch_faces(total, bool(pack["sensitive"])))
    run_no = _run_no_next(peek.get("runs") or {})
    run_key = f"r{run_no}"

    entries = _status_entries(root)
    files = _reviewable_files(root, base_rev, entries)
    red_lines, _warn_lines = _load_gate_lines(root)
    untracked = {path for code, path in entries if code == "??"}
    sensitive, red = _sensitive_hits(root, base_rev, files, untracked, red_lines)

    anchor, _ = _snapshot_meta(root, anchor12)
    ledger = _load_ledger(ledger_path, create=True, anchor=anchor, base_hash=base_hash)
    if anchor:  # 空壳台账(0 字节/{}): anchor 取 snapshot 的 40 位全值, 不是 12 位批键
        ledger["anchor"] = anchor
    if not ledger.get("base_hash"):
        ledger["base_hash"] = base_hash
    ledger.setdefault("runs", {})[run_key] = {
        "kind": kind,
        "faces": list(faces),
        "派发": len(faces),
        "void": False,
        "verify": {},
    }
    ledger.setdefault("findings", [])
    ledger_bytes = _ledger_bytes(ledger)

    inbox = batch_dir / run_key / "inbox"
    dispatch_path = control_dir / "dispatch.md"
    dispatch_text = _dispatch_text(
        root,
        anchor12,
        run_no,
        kind,
        faces,
        base_rev,
        base_hash,
        head,
        branch,
        probe,
        tip,
        inbox,
        files,
        sensitive,
        red,
        total_lines=total,
        seam=seam,
    )
    status_text = _status_text(root, anchor12, run_no, entries)

    created_batch = not batch_dir.exists()
    try:
        control_dir.mkdir(parents=True, exist_ok=True)
        inbox.mkdir(parents=True, exist_ok=True)
        # 裁剪必须先于 cache 基线: 若先拍全树快照再删旧批, 基线里含本轮要删的目录,
        # post 的 cache.txt 比对必然报「缓存被删」并把合法轮判红(blocker)。
        _prune_batches(_findings_root(root), anchor12)
        _write_text(inbox / "files.txt", "".join(f"{p}\n" for p in files))  # F-18: 全量清单落盘
        cache_text = _cache_text(_cache_entries(root, anchor12, run_no), anchor12, run_no)
        _write_text(dispatch_path, dispatch_text)
        _write_text(control_dir / "status.txt", status_text)
        _write_text(control_dir / "cache.txt", cache_text)
        manifest_text = _manifest_text(control_dir, {ledger_path.name: ledger_bytes})
        _write_text(control_dir / MANIFEST_NAME, manifest_text)
        manifest_hash = _sha256_bytes(manifest_text.encode("utf-8", "surrogateescape"))
        _write_text(control_dir / MANIFEST_HASH_NAME, manifest_hash + "\n")  # 另存外部锚(D5), 收轮缺省读它
        _write_text(ledger_path, ledger_bytes.decode("utf-8", "surrogateescape"))  # 台账最后落
    except OSError as exc:
        if created_batch:
            shutil.rmtree(batch_dir, ignore_errors=True)  # 失败不留半成品批目录
        _die(f"派遣单落盘失败: {exc}", "检查 .review-cache/findings 目录权限后重试")

    # 复评轮自动带上轮清单(D1): brief 落在台账当前轮(刚写入的 run), 直接复用 handoff 的 brief 逻辑
    if kind == "rereview":
        cmd_brief(argparse.Namespace(for_="rereview", batch=anchor12, root=args.root))

    print(f"派遣单: {_flat(dispatch_path)}")
    print(f"inbox: {_flat(inbox)}")
    print(f"CONTROL-MANIFEST {anchor12}/{run_key} {manifest_hash}")
    return 0


# --------------------------------------------------------------------------- verify 公共件


def _latest_run(runs: dict) -> tuple[str, int] | None:
    pairs = [(int(m.group(1)), key) for key, run in runs.items() for m in [re.fullmatch(r"r(\d+)", key)] if m]
    if not pairs:
        return None
    nums, key = max(pairs)
    return key, nums


def _stop(reason: str, nxt: str) -> int:
    print(f"STOP {reason}")
    print(f"下一步: {nxt}")
    return 1


def _record_state(ledger: dict, ledger_path: Path, run: dict, phase: str, state: str) -> None:
    verify = run.get("verify")
    if not isinstance(verify, dict):
        verify = {}
        run["verify"] = verify
    verify[phase] = f"{state} {_now()}"
    _write_ledger(ledger_path, ledger)


def _record_void(ledger: dict, ledger_path: Path, run: dict) -> None:
    if run.get("void") is True:
        return
    run["void"] = True
    _write_ledger(ledger_path, ledger)


def _pre_evidence(path: Path) -> tuple[str, str]:
    """读 pre-<face>.txt 首行: 只有 PASS 开头才算有效开工证据。

    返回 (state, first_line): pass / stop / unverified / missing。
    STOP、空文件、读不出、其他文本 -> 该轮不可信(missing/stop 由调用方作废);
    无法核实(离线)单独成态, 调用方按 unverified 放行(全线口径"离线继续评")。
    """
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            raw = fh.readline()
    except OSError:
        return "missing", ""
    line = raw.strip().lstrip("\ufeff")
    if line.startswith("PASS"):
        return "pass", line
    if line.startswith("STOP"):
        return "stop", line
    if line.startswith("无法核实"):
        return "unverified", line
    return "missing", line


def _post_state(run: dict) -> str:
    verify = run.get("verify")
    if not isinstance(verify, dict):
        return ""
    value = verify.get("post")
    if isinstance(value, dict):
        value = value.get("state")
    if not isinstance(value, str):
        return ""
    token = value.strip().split()
    return token[0].lower() if token else ""


def _red_print(lines: list[str]) -> None:
    for line in lines:
        print(f"[red] {line}")


# --------------------------------------------------------------------------- verify pre


def cmd_verify_pre(
    root: Path,
    anchor12: str,
    run_key: str,
    run_no: int,
    pins: dict[str, str] | None,
    ledger: dict,
    ledger_path: Path,
    run: dict,
) -> int:
    if pins is None:
        return _stop("派遣单缺失或不可解析(控制面不可用)", "重跑 commands run review.dispatch 开新轮")
    if pins["RUN"] != run_key:
        return _stop(
            f"派遣单轮次 {pins['RUN']} 与台账当前轮 {run_key} 不一致",
            "重跑 commands run review.dispatch 开新轮",
        )

    head = _head(root)
    if head != pins["HEAD"]:
        return _stop(
            f"HEAD 与派遣单不一致: {head[:12]} != {pins['HEAD'][:12]}(评审对象已变)",
            "重跑 commands run review.dispatch 开新轮",
        )
    current_base_hash = _snapshot_meta(root, anchor12)[1]
    if current_base_hash != pins["BASE_HASH"]:
        return _stop(
            f"base_hash 与派遣单不一致: {current_base_hash or '(缺失)'} != {pins['BASE_HASH']}(评审对象已变)",
            "重跑 commands run review.pack 取新基, 再 review.dispatch 开新轮",
        )

    probe, tip, reason = _probe(root, pins["BRANCH"])
    if probe == "offline":
        _record_state(ledger, ledger_path, run, "pre", "unverified")
        print(f"无法核实 ls-remote 失败({reason}); 离线不算态翻转, 派遣时记录 {pins['PROBE']}, 放行但不可核实 tip")
        return 0
    pinned = pins["PROBE"]
    if pinned in ("remote", "local") and probe != pinned:
        return _stop(
            f"分支态翻转: 派遣时 {pinned} -> 现在 {probe}",
            "确认分支/远端状态后重跑 review.dispatch 开新轮",
        )
    if pinned == "offline":
        print(f"[note] 派遣时探针失败(offline), 现在可判为 {probe}; 按现态核验")
    if probe == "remote":
        proc = _git(root, "rev-list", "--count", f"HEAD..{tip}")
        if proc.returncode != 0:
            return _stop(
                f"无法比较 HEAD..{tip[:12]}(本地缺 tip 对象)",
                "先 commands run my-commit-flow.sync 取回远端提交后重试",
            )
        behind = int(proc.stdout.decode("ascii", "replace").strip() or "0")
        if behind > 0:
            return _stop(
                f"落后远端 {behind} 个提交({pins['BRANCH']} tip {tip[:12]})",
                "先 commands run my-commit-flow.sync, 再 review.dispatch 取新单",
            )

    _record_state(ledger, ledger_path, run, "pre", "pass")
    print("PASS")
    return 0


# --------------------------------------------------------------------------- verify post


def _status_delta(
    baseline: dict[str, tuple[str, str]],
    current: dict[str, tuple[str, str]],
) -> tuple[list[str], list[str]]:
    """遍历 baseline ∪ current: 新可评路径/指纹变/既有可评脏文件被还原或删除 都判红。

    只遍历 current 会漏掉 `git checkout -- <path>` 这类回滚(路径从 status 消失, 不再有"新路径"
    也没有"指纹变化"可看) —— 评审对象被悄悄换回旧内容却机检放行, 属条件3 的漏面。
    """
    red: list[str] = []
    allowed: list[str] = []
    for path in sorted(set(baseline) | set(current)):
        old = baseline.get(path)
        cur = current.get(path)
        if cur is None:
            if old is not None and old[0] == "R":
                red.append(f"既有可评脏文件被回退/删除: {path}")
            elif old is not None:
                allowed.append(f"记账/生成物面变化(放行): {path}(已还原/删除)")
            continue
        mark, digest = cur
        if mark == "R":
            if old is None or old[0] != "R":
                red.append(f"可评面新路径: {path}")
            elif old[1] != digest:
                red.append(f"既有可评脏文件指纹变化: {path}")
        elif old is None or old[0] != "B" or old[1] != digest:
            allowed.append(f"记账/生成物面变化(放行): {path}")
    return red, allowed


def _cache_delta(baseline: dict[str, str], current: dict[str, str]) -> list[str]:
    changes: list[str] = []
    for path, digest in current.items():
        if path not in baseline:
            changes.append(f"缓存新增: {path}")
        elif baseline[path] != digest:
            changes.append(f"缓存内容变化: {path}")
    for path in baseline:
        if path not in current:
            changes.append(f"缓存被删: {path}")
    return changes


def cmd_verify_post(
    root: Path,
    args: argparse.Namespace,
    anchor12: str,
    run_key: str,
    run_no: int,
    pins: dict[str, str] | None,
    ledger: dict,
    ledger_path: Path,
    run: dict,
) -> int:
    # 外部锚缺省读开轮另存的 sidecar(D5); 显式 --control-manifest 优先(排障/备份用)。
    # 两者都没有才 STOP —— 不再要求 agent 手工转交哈希。
    anchor = args.control_manifest
    batch_dir = _batch_dir(root, anchor12)
    control_dir = batch_dir / "control"
    if not anchor:
        sidecar = control_dir / MANIFEST_HASH_NAME
        if sidecar.is_file():
            raw = _read_text_soft(sidecar)
            if raw is not None:
                anchor = raw.strip().lower()
        if not anchor:
            return _stop(
                "--control-manifest 未传且 control/manifest.sha256 缺失/不可读(收轮无法核对外部锚)",
                "重跑 review.dispatch 开新轮重建 sidecar, 或把 CONTROL-MANIFEST 行末 sha256 传入 --control-manifest",
            )
        if not re.fullmatch(r"[0-9a-f]{64}", anchor):
            return _stop(
                f"control/manifest.sha256 不是 64 位小写 hex: {anchor[:12]!r}(外部锚损坏)",
                "重跑 review.dispatch 开新轮重建 sidecar, 或显式传正确的 --control-manifest",
            )

    # 幂等: 已 PASS 相位直接返回, 不再写(重跑不判红)
    state = _post_state(run)
    if state in PASS_STATES:
        print("PASS")
        return 0
    if state == "anomaly":
        # 该轮已判不可信, 但 void 可能没落(崩溃窗口, 或旧版本只记 anomaly): 补落 void 给它一条脚本
        # 闭合路, 否则 dispatch 的拒开校验会把它变成死结(只能手改台账)。
        _record_void(ledger, ledger_path, run)
        return _stop(
            "本 run 已是 anomaly 态(分支态翻转), 已作废该轮",
            "重跑 review.dispatch 开新轮",
        )

    red: list[str] = []
    allowed: list[str] = []

    if pins is None:
        red.append("派遣单缺失或不可解析(控制面被改/被删)")
    elif pins["RUN"] != run_key:
        red.append(f"派遣单轮次 {pins['RUN']} 与台账当前轮 {run_key} 不一致")

    if pins is not None:
        head = _head(root)
        if head != pins["HEAD"]:
            red.append(f"HEAD 变化: {pins['HEAD'][:12]} -> {head[:12]}")
        current_base_hash = _snapshot_meta(root, anchor12)[1]
        if current_base_hash != pins["BASE_HASH"]:
            red.append(f"base_hash 变化: {pins['BASE_HASH']} -> {current_base_hash or '(缺失)'}(条件1)")

        # 条件2: 控制面 vs 外部锚; 先剥本 run 的 verify.* 保证幂等
        manifest_path = control_dir / MANIFEST_NAME
        if not manifest_path.is_file():
            red.append("control/manifest.txt 缺失(条件2)")
        else:
            disk_text = _read_text_soft(manifest_path)
            if disk_text is None:
                red.append("control/manifest.txt 不可读(条件2)")
            else:
                recomputed = _manifest_text(control_dir, {"ledger.json": _ledger_without_run_verify(ledger, run_key)})
                if _sha256_bytes(disk_text.encode("utf-8", "surrogateescape")) != anchor:
                    red.append("控制面与外部锚不符(manifest.txt 哈希 != --control-manifest, 条件2)")
                elif disk_text != recomputed:
                    red.append("控制面与 manifest 清单不符(文件被改/增删, 条件2)")

        # 条件3: 工作树可评面
        status_path = control_dir / "status.txt"
        status_text = _read_text_soft(status_path) if status_path.is_file() else None
        if status_text is None:
            red.append("control/status.txt 缺失或不可读(条件3 无基线)")
        else:
            status_red, status_allowed = _status_delta(_parse_status_text(status_text), _current_status(root))
            red.extend(status_red)
            allowed.extend(status_allowed)

        # 条件4: .review-cache 全树(排除三处)
        cache_path = control_dir / "cache.txt"
        cache_text = _read_text_soft(cache_path) if cache_path.is_file() else None
        if cache_text is None:
            red.append("control/cache.txt 缺失或不可读(条件4 无基线)")
        else:
            cache_changes = _cache_delta(
                _parse_hash_table(cache_text),
                dict(_cache_entries(root, anchor12, run_no)),
            )
            red.extend(f"{item}(条件4)" for item in cache_changes)

    if allowed:
        for line in _limited(allowed):
            print(f"[warn] {line}")

    # 判红优先于开工自检证据闸: 条件1-4 的越界清单必须落地并作废该轮, 不能被"缺 pre"短路吞掉
    if red:
        _red_print(_limited(red))
        _record_void(ledger, ledger_path, run)
        return _stop(
            f"只读证明失败({len(red)} 项): 该轮作废, 不自动回退",
            "停手并打印增量路径交用户裁决, 再 review.dispatch 开新 r<M+1> 重派",
        )

    # 开工自检已退役(D10): post 不再读 pre-<face>.txt, 不因缺它判 void —— 派遣单不再要求 reviewer 写它,
    # 否则本批自己的每一轮都会被 post 作废。unverified 只由探针离线给出(见下), 与 pre 证据无关。

    probe, tip, reason = _probe(root, pins["BRANCH"])
    if probe != "offline":
        pinned = pins["PROBE"]
        if pinned in ("remote", "local") and probe != pinned:
            _record_state(ledger, ledger_path, run, "post", "anomaly")
            _record_void(ledger, ledger_path, run)  # 该轮不可信: 不留"非 void 且 post≠pass"的僵尸轮
            print(f"anomaly: 分支态翻转 派遣时 {pinned} -> 现在 {probe}(交人工, 不按翻转后路径 sync)")
            return _stop(
                f"分支态翻转({pinned} -> {probe}), 已记 anomaly 并作废该轮",
                "人工核对分支/远端后 review.dispatch 开新轮",
            )
        if pinned == "offline":
            print(f"[note] 派遣时探针失败(offline), 现在可判为 {probe}; 按现态核验")
        if probe == "remote":
            proc = _git(root, "rev-list", "--count", f"HEAD..{tip}")
            if proc.returncode == 0:
                behind = int(proc.stdout.decode("ascii", "replace").strip() or "0")
                if behind > 0:
                    print(f"[warn] 远端正常推进 {behind} 个提交(tip {tip[:12]}): 只报告, 不判红; "
                          "按旧规程另行 sync")
            else:
                print(f"[warn] 远端 tip {tip[:12]} 本地缺对象: 只报告不可比, 不判红")

    # 三态对齐: 探针离线 -> 判绿但记 unverified(不是 void), 全线口径「离线继续评」
    if probe == "offline":
        _record_state(ledger, ledger_path, run, "post", "unverified")
        print("[note] 离线未核实, 记 unverified")
        print(f"无法核实 ls-remote 失败({reason}); 派遣时记录 {pins['PROBE']}, 放行")
        return 0

    _record_state(ledger, ledger_path, run, "post", "pass")
    print("PASS")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    root = _resolve_root(args.root, require_git=True)
    anchor12, _ = _resolve_batch(root, args.batch)
    ledger_path = _ledger_path(root, anchor12)
    if not ledger_path.is_file():
        _die(f"台账不存在: {_flat(ledger_path)}", "先跑 commands run review.dispatch 建本轮派遣单")
    ledger = _load_ledger(ledger_path, create=False)
    runs = ledger.get("runs") or {}
    latest = _latest_run(runs)
    if latest is None:
        _die(f"台账里没有本轮 run: {_flat(ledger_path)}", "先跑 commands run review.dispatch")
    run_key, run_no = latest
    run = runs[run_key]
    if not isinstance(run, dict):  # _load_ledger 已校验, 这里只防手改后的非 dict
        _die(f"台账 runs.{run_key} 不是对象", "修正台账后重试")

    if args.phase == "pre":
        pins = _read_pins(_batch_dir(root, anchor12) / "control" / "dispatch.md")
        return cmd_verify_pre(root, anchor12, run_key, run_no, pins, ledger, ledger_path, run)

    if args.control_manifest is not None and not re.fullmatch(r"[0-9a-f]{64}", args.control_manifest):
        _die(
            f"--control-manifest 必须是 64 位小写 hex: {args.control_manifest!r}",
            "逐字复制 dispatch 打印的 CONTROL-MANIFEST 行末 sha256",
        )
    pins = _read_pins(_batch_dir(root, anchor12) / "control" / "dispatch.md")
    return cmd_verify_post(root, args, anchor12, run_key, run_no, pins, ledger, ledger_path, run)


# --------------------------------------------------------------------------- finalize(收轮命令)


def _void_redispatch(reason: str, nxt: str) -> int:
    """作废重派行(收轮只有两种结果里的非通过支): 作废行写明下一步。"""
    print(f"作废重派: {reason}")
    print(f"下一步: {nxt}")
    return 1


def _finalize_resolve(args: argparse.Namespace) -> tuple[Path, str, Path, dict]:
    """收轮共用的批解析: -> (root, anchor12, ledger_path, ledger)。post 已校验控制面, 这里只读。"""
    root = _resolve_root(args.root, require_git=True)
    anchor12, _ = _resolve_batch(root, args.batch)
    ledger_path = _ledger_path(root, anchor12)
    return root, anchor12, ledger_path, _load_ledger(ledger_path, create=False)


def _missing_findings_faces(root: Path, anchor12: str, ledger: dict) -> list[str]:
    """本轮每个面是否交了 findings-<face>.json(D10: 只查 findings, 不查 pre)。

    面取台账最新轮 runs.<latest>.faces(dispatch 写入的交件契约面); 缺任一即作废。
    面名非白名单按缺件处理(fail-closed), 不据它构造路径。零发现也必须交 [] —— 文件在即可。
    """
    latest = _latest_run(ledger.get("runs") or {})
    if latest is None:
        return []
    run_key, _ = latest
    run = (ledger.get("runs") or {}).get(run_key) or {}
    inbox = _batch_dir(root, anchor12) / run_key / "inbox"
    missing: list[str] = []
    for face in (run.get("faces") or []):
        if not isinstance(face, str) or not FACE_RE.fullmatch(face):
            missing.append(_flat(face))
        elif not (inbox / f"findings-{face}.json").is_file():
            missing.append(face)
    return missing


def _finalize_missing(args: argparse.Namespace) -> list[str]:
    """没交件检测: 缺任一面的 findings 即给最新轮原子落 void, 返回缺的面名(空 = 交齐)。"""
    root, anchor12, ledger_path, ledger = _finalize_resolve(args)
    missing = _missing_findings_faces(root, anchor12, ledger)
    if missing:
        latest = _latest_run(ledger.get("runs") or {})
        run = (ledger.get("runs") or {}).get(latest[0]) if latest else None
        if isinstance(run, dict):
            _record_void(ledger, ledger_path, run)
    return missing


def _finalize_trailer(args: argparse.Namespace) -> None:
    """全部闭合(整链全绿)时: 现算落后笔数与复评后修复行数, 调第 2 批生成器打印整行 trailer。"""
    root, anchor12, _ledger_path, ledger = _finalize_resolve(args)
    branch = _branch(root)
    probe, tip, _reason = _probe(root, branch)
    behind = _behind_count(root, branch, tip, probe)
    # 复评后收批(轮 >= 2)带复评后修复行数(信息字段, 不判红): 取本批末条 pack 快照 increment,
    # 与第 2 批 _destination 的 DEST_CLOSE 同口径 —— 读不到/非整数即不带该字段, 不猜。
    rereview_fix_lines = None
    _state, rounds, _blocker = ledger_facts(root, anchor12)
    if rounds >= 2:
        entry = last_entry(root, str(ledger.get("anchor") or ""))
        inc = entry.get("increment") if isinstance(entry, dict) else None
        if isinstance(inc, int) and not isinstance(inc, bool) and inc >= 0:
            rereview_fix_lines = inc
    print(build_trailer(root, anchor12, behind=behind, rereview_fix_lines=rereview_fix_lines))


def cmd_finalize(args: argparse.Namespace) -> int:
    """收轮命令(第 3 批): 读另存哈希(缺省 sidecar) -> verify.post -> 没交件检测 -> ingest
    -> counts -> 全部闭合打印 trailer。只有两种结果: 通过(发现清单 + 整行 trailer) / 作废重派。

    三类作废: 没交件(本层查 faces 并落 void) / 对象变与越界写(verify.post 判红已 atomically 落 void,
    本层收其非 0 并转一句作废重派)。disp 是 agent 判断面, 留链外; 改过处置重跑本命令即得最终
    trailer(重跑不重置 by=agent 的处置)。ingest 失败 _die() 的 SystemExit 与 counts 的 rc 原样透传。
    """
    # 1) 收尾复核: 外部锚缺省读 control/manifest.sha256(D5); 判红/对象变/越界 post 自己落 void
    verify_args = argparse.Namespace(
        phase="post",
        control_manifest=args.control_manifest,
        batch=args.batch,
        root=args.root,
    )
    rc = cmd_verify(verify_args)
    if rc != 0:
        # post 已打印 STOP + 下一步; 本层补一句作废重派口径, 退出码原样透传(post 的 1 原样出)
        print("作废重派: 收尾复核未通过(对象变 / 越界写 / 外部锚问题), 本轮不能收批")
        print("下一步: 见上面 STOP 行的指引, 确认弃用后重跑 commands run review.dispatch 开新轮")
        return rc

    # 2) 没交件检测: 每个契约面都要交 findings-<face>.json(D10: 不查 pre), 缺任一即作废重派
    missing = _finalize_missing(args)
    if missing:
        return _void_redispatch(
            f"本轮没交件: 缺 {', '.join(f'findings-{face}.json' for face in missing)}(零发现也要交 [])",
            "让评审者逐面交齐 findings-<face>.json, 确认弃用本轮则重跑 commands run review.dispatch 开新轮",
        )

    # 3) 收件校验: 逐条引文校验 + 初值处置
    ingest_args = argparse.Namespace(file=None, strict=False, batch=args.batch, root=args.root, window=DEFAULT_WINDOW)
    rc = cmd_ingest(ingest_args)
    if rc != 0:
        return rc

    # 4) 发现清单与初值处置(五值): fail-closed 不自洽则原样透传, 不打 trailer
    counts_args = argparse.Namespace(batch=args.batch, root=args.root)
    rc = cmd_counts(counts_args)
    if rc != 0:
        return rc

    # 5) 全部闭合 -> 整行 trailer(收批); agent 逐字写进提交信息
    _finalize_trailer(args)
    print("提示: 上面 Review: 整行即收批 trailer, 逐字写进提交信息; 改过处置后重跑本命令得最终 trailer")
    return 0


# --------------------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    class _Parser(argparse.ArgumentParser):
        def error(self, message: str) -> None:
            self.print_usage(sys.stderr)
            print(f"[FAIL] {message}", file=sys.stderr)
            print("下一步: 用 --help 查看 dispatch / verify / finalize 的用法", file=sys.stderr)
            raise SystemExit(2)

    parser = _Parser(description="评审派遣单与三钉机检: dispatch / verify / finalize")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_dispatch = sub.add_parser("dispatch", help="生成派遣单: 建两面目录 + 三份基线 + 三态判定 + 外部锚")
    p_dispatch.add_argument(
        "--kind",
        type=_kind_arg,
        choices=KINDS,
        default="review",
        help="review(首轮) / rereview(复评, 含定点核验); 缺省 review",
    )
    p_dispatch.add_argument("--faces", help="覆盖口: 逗号分隔的面名(缺省由脚本按行数与敏感面定, D3)")
    p_dispatch.add_argument("--base", help="评审基准修订(缺省取自动现算的闸门锚点)")
    p_dispatch.add_argument("--batch", help="显式批键(anchor 前 12 位或唯一前缀)")
    p_dispatch.add_argument("--root", help="仓库根(默认取 cwd 所在仓库)")
    p_dispatch.add_argument(
        "--no-fmt", action="store_true", help="跳过自带 pack 前的格式化任务(诊断用; 默认格式化 [review].fmt_scope 下可评 py)"
    )
    p_dispatch.add_argument("--seam", action="store_true", help="收口批接缝终审旗标(D13): 派遣单加接缝终审段")

    p_verify = sub.add_parser("verify", help="三钉机检: --phase pre|post")
    p_verify.add_argument("--phase", choices=("pre", "post"), required=True, help="pre / post")
    p_verify.add_argument("--control-manifest", help="外部锚(64 位 sha256); 缺省读 control/manifest.sha256")
    p_verify.add_argument("--batch", help="显式批键(anchor 前 12 位或唯一前缀)")
    p_verify.add_argument("--root", help="仓库根(默认取 cwd 所在仓库)")

    p_finalize = sub.add_parser("finalize", help="收轮: post -> 没交件检测 -> ingest -> counts -> 全闭合打印 trailer")
    p_finalize.add_argument("--control-manifest", help="外部锚(64 位 sha256); 缺省读 control/manifest.sha256")
    p_finalize.add_argument("--batch", help="显式批键(anchor 前 12 位或唯一前缀)")
    p_finalize.add_argument("--root", help="仓库根(默认取 cwd 所在仓库)")

    args = parser.parse_args(argv)
    handlers = {"dispatch": cmd_dispatch, "verify": cmd_verify, "finalize": cmd_finalize}
    return handlers[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
