#!/usr/bin/env python3
"""P5 提交闸门: 改动必须有工位档案与本次记账事件 (计划 26-12-01-2202 §04 / D15-D20)。

只读判据(不写 task YAML / 档案 / 切片, 不补事件):

  1. 本次改动没有任何关联的 task 机器 YAML, 也没有参与本次改动的**冻结存量 .md 档案**
     (基线里已存在) -> rc=1 指路 kb.new plan/issue/task (D15 无档案提交硬拦)。新建 .md 不算存量。
  2. 有 task 机器 YAML (自身被改或其 plan/issues 关联件被改), 但相对基线没有新增
     已知记账事件 (kb.step / kb.wrap / kb.state --hold|--clear-hold / kb.status)
     -> rc=1 指路补记账; 同时复用 task_state._check_one 的 --require-wrap 只读体检面。
     基线中不存在的新建 task YAML 档案本身就是本次机器产物, 即使零事件也不误拦。
  3. 存量兼容: 本次改动含基线里已存在的 tasks/*.md 档案 -> 不批量改、不判红, 只列清单;
     机器 YAML 仍按第 2 条判 (存量通路只豁免「无机器档案」那一红)。

「本次事件」= 当前机器 YAML 的事件 multiset 减**基线**中同名文件的事件 multiset; 新增文件整份
事件都算本次。基线缺省是 HEAD; 提交流水线(ship.commit)经 COMMIT_FLOW_GATE_BASE 把**提交前 HEAD**
钉进来 —— 合流复跑那一轮 HEAD 已含本批提交, 不钉基线本批事件就全不算新增(假红)。基线存在性是
三态(True 存在 / False 明确不存在 / None 读失败): 只有明确不存在才算新档并允许零事件建档; 事件
基线或存在性读失败都 **fail-closed** 判红。checksum / --require-wrap 体检照跑。诊断只给仓库相对
路径与错误类别, 不外显原始异常文本。

清单来源(issue 26-12-12-1310): 位置参数(调用方给), 或 --from-git 从 `git status --porcelain -uall`
现算(与提交流水线 changed_files 同源; 删除件不入检查面)。ship.commit 合流复跑那一轮提交后树已净,
status 看不到本批文件, 由 commit.py 经 COMMIT_FLOW_GATE_BATCH_FILE 指向的清单文件递本批清单, 与
status 合并去重。可判清单为空时按来源裁决: git 确认无改动 -> 放行并明示; 有改动但全是删除或悬空符号链接 ->
判红(这类批次同样要有记账事件); 调用方没给清单 -> 判红。清单文件设了却读不到、清单里有路径不在工作区、
或 git status 有行解析不出路径/对不上工作区 -> fail-closed(rc=2): 这些等于「本批文件被悄悄漏掉」,
复跑轮就会少判本批、甚至不判本批直接放行。

退出码: 0 通过 / 1 拒绝 / 2 清单读不到或参数误用(诊断与下一步打 stderr, 无 traceback、零写入)。
"""
from __future__ import annotations

import argparse
import functools
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path, PurePosixPath, PureWindowsPath

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

import task_state  # noqa: E402  (P4 --require-wrap 只读检查面, 不复制第二套判据)
import task_yaml  # noqa: E402  (机器区 schema / 事件字段单点)
from _common import find_root, rel_posix, resolve_mb_dir  # noqa: E402

# ship.commit 的合流复跑轮把**本批清单**经此文件递进 --from-git: 提交之后树已净, git status 看不到
# 本批文件。commit.py 写文件 + 设环境变量, 闸门子进程继承; 用完即删。与 COMMIT_FLOW_MSG_FILE 同款通道。
# 设了环境变量 = 调用方承诺清单在文件里: 读不到即 fail-closed, 不得当空表 —— 空清单在「git 确认
# 无改动」时是放行的, 读不到被当成空就等于复跑轮不判本批(issue 26-12-12-1310)。
BATCH_FILE_ENV = "COMMIT_FLOW_GATE_BATCH_FILE"
BATCH_FILE_MAX_BYTES = 1_000_000
BATCH_FILE_MAX_LINES = 100_000
# 对比基线的钉子: commit.py 把提交前 HEAD 放在这里, 首轮与合流复跑两轮用同一基线(与 check_html 的
# v.Nu 豁免同源通道)。只认 40 位提交哈希且对象在本仓读得到, 否则回落 HEAD。
GATE_BASE_ENV = "COMMIT_FLOW_GATE_BASE"
_COMMIT_SHA_RE = re.compile(r"[0-9a-f]{40}")


class BatchFileError(Exception):
    """清单文件设了却读不到或不合规 —— 调用方按 fail-closed 处理。"""


def _read_batch_file(root: Path, env: dict[str, str] | None = None) -> list[str]:
    """本批清单(每行一条仓库相对路径); 未设环境变量 = 调用方没递清单 => 空表。

    设了就必须整份读到: 只认 root/.git 内的普通文件; 越界 / 符号链接 / 超大 / 非 UTF-8 / 非相对
    路径一律抛 BatchFileError —— 缺一条路径就是少判一个本批文件, 不能带着残缺清单继续。
    """
    environ = os.environ if env is None else env
    raw = environ.get(BATCH_FILE_ENV, "").strip()
    if not raw:
        return []
    path = Path(raw)
    if not path.is_absolute():
        path = root / path
    try:
        is_regular = path.is_file() and not path.is_symlink()
        inside_git = path.resolve().parent == (root / ".git").resolve()
        # 先看大小再读: 超大文件不整份读进内存。
        if is_regular and inside_git and path.stat().st_size > BATCH_FILE_MAX_BYTES:
            raise BatchFileError("清单文件超过字节上限")
        raw_bytes = path.read_bytes() if is_regular and inside_git else None
    except OSError as exc:
        raise BatchFileError("清单文件不可读") from exc
    if not inside_git:
        raise BatchFileError("清单文件不在本仓 .git 目录内")
    if raw_bytes is None:
        raise BatchFileError("清单文件不存在或不是普通文件")
    if b"\x00" in raw_bytes:
        raise BatchFileError("清单文件含 NUL 字节")
    try:
        data = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise BatchFileError("清单文件不是 UTF-8") from exc
    lines = [line.strip() for line in data.splitlines() if line.strip()]
    if len(lines) > BATCH_FILE_MAX_LINES:
        raise BatchFileError("清单文件超过行数上限")
    for index, line in enumerate(lines, start=1):
        posix, win = PurePosixPath(line), PureWindowsPath(line)
        if (
            posix.is_absolute() or win.is_absolute() or win.drive or win.root or ".." in posix.parts or
            ".." in win.parts
        ):
            # 只报行号, 不回显内容: 清单路径是外部输入, 不往诊断里带。
            raise BatchFileError(f"清单第 {index} 行不是仓库相对路径")
    return lines


def _gate_base(root: Path, env: dict[str, str] | None = None) -> str:
    """对比基线: COMMIT_FLOW_GATE_BASE 钉的 40 位提交哈希(且本仓读得到)才用, 否则 HEAD。

    钉子不可用回落而不是报错: 回落只会让判定更严(本批事件相对提交后 HEAD 不算新增 => 判红), 放不过
    该红的; 并且闸门自测跑在 ship.commit 的测试闸门里时会继承到别的仓库的哈希, 那里必须当没钉过。
    """
    environ = os.environ if env is None else env
    sha = environ.get(GATE_BASE_ENV, "").strip()
    if not _COMMIT_SHA_RE.fullmatch(sha):
        return "HEAD"
    try:
        proc = _git("rev-parse", "--verify", "-q", f"{sha}^{{commit}}", cwd=root)
    except (OSError, subprocess.SubprocessError):
        return "HEAD"
    return sha if proc.returncode == 0 else "HEAD"


KNOWN_EVENT_COMMANDS = frozenset(task_state.KNOWN_EVENT_COMMANDS)
_STATUS_RE = re.compile(r"(?m)^\*\*Status:\*\*\s*(.+)$")
_SUBTASK_ROW_RE = re.compile(r"(?m)^\|\s*\d+\s*\|[^|]*\|\s*([^|]*)\|")
_SUBTASK_SECTION_RE = re.compile(r"(?ms)^## 子任务状态表\s*\n(.*?)(?=^## |\Z)")
INVENTORY_SAMPLE = 5
MISSING_SAMPLE = 5


def _utf8_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def _rel(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _task_slot(root: Path, mb: Path, rel: str, head_has_file) -> str:
    """返回 changed 相对路径在机器区里的角色: task-yaml / legacy-md / 空。"""
    try:
        parts = PurePosixPath(rel).parts
    except (TypeError, ValueError):
        return ""
    if len(parts) != 3 or parts[0] != mb.name or parts[1] != "tasks":
        return ""
    name = parts[2]
    if name.startswith("_"):
        return ""
    if name.endswith(".yaml"):
        return "task-yaml"
    if name.endswith(".md") and head_has_file(root, rel) is True:
        return "legacy-md"  # 新建 .md / 存在性读失败都不是可放行的冻结存量
    return ""


def _event_keys(data: dict) -> list[tuple[str, ...]]:
    return [
        tuple(str(event.get(key, "") or "") for key in task_yaml.EVENT_FIELDS)
        for event in (data.get("events") or []) if isinstance(event, dict)
    ]


def _git(*args: str, cwd: Path, timeout: int = 20) -> subprocess.CompletedProcess:
    """闸门内 git 调用的单点: 输出一律按 UTF-8 解码。

    git 输出是 UTF-8(core.quotepath=off 之后路径原样输出), 不能用裸 text=True 让 locale 去猜 ——
    非 UTF-8 模式的宿主上中文路径会被解坏, 路径对不上盘就被静默跳过(少判一个本批文件)。
    """
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def _git_head_has_file(root: Path, rel: str, base: str = "HEAD") -> bool | None:
    """基线(base, 缺省 HEAD)里是否已有该路径: True 存在 / False 明确不存在 / None 读失败(fail-closed)。"""
    try:
        head = _git("rev-parse", "--verify", "-q", f"{base}^{{commit}}", cwd=root)
        if head.returncode != 0:
            return None
        proc = _git("ls-tree", "-r", "--name-only", "-z", base, "--", rel, cwd=root)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    # 基线可读且 ls-tree 成功: 输出为空即明确「无此路径」; 不能用 cat-file 的
    # 128 —— 它在缺路径和对象库异常之间不作区分。
    return any(line.strip() == rel for line in proc.stdout.split("\0") if line.strip())


def _git_head_events(root: Path, rel: str, base: str = "HEAD") -> list[tuple[str, ...]] | None:
    """基线(base, 缺省 HEAD)中同名文件的事件; 仅明确新增 -> 空表; 任何读取异常 -> None。"""
    exists = _git_head_has_file(root, rel, base)
    if exists is None:
        return None
    if exists is False:
        return []
    try:
        proc = _git("show", f"{base}:{rel}", cwd=root)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None  # 已确认路径存在却读不出内容: 不能当新档, 交调用方 fail-closed
    try:
        loaded = yaml.safe_load(proc.stdout)
    except yaml.YAMLError:
        return None
    if not isinstance(loaded, dict):
        return None
    return _event_keys(loaded)


def _error_category(exc: Exception) -> str:
    """把异常文本压成类别, 避免 stderr/CI 日志泄露绝对路径或对象库细节。"""
    text = str(exc).lower()
    if "checksum mismatch" in text:
        return "checksum 不匹配(疑似手改)"
    if "cannot read" in text:
        return "文件不可读/YAML 无法解析"
    if "unknown field" in text:
        return "字段不合法"
    if "missing field" in text:
        return "字段缺失"
    if "must be" in text:
        return "字段值不合法"
    return "机器区结构校验失败"


def _new_known_events(current: list[tuple[str, ...]], baseline: list[tuple[str, ...]] | None) -> list[tuple[str, ...]]:
    if baseline is None:
        # HEAD 事件基线不可读: 不能证明事件属于本次, 返回空表让调用方判红(fail-closed)。
        return []
    delta = Counter(current) - Counter(baseline)
    return [key for key in delta.elements() if key[1] in KNOWN_EVENT_COMMANDS]


def _associate(
    root: Path,
    mb: Path,
    changed: list[str],
    head_has_file,
) -> tuple[list[Path], list[Path]]:
    """(机器 YAML, 存量 md) —— 按路径槽位 + task YAML 的 plan/issues 反向认领; .md 必须在 HEAD 已存在。"""
    machine: list[Path] = []
    legacy: list[Path] = []
    seen: set[Path] = set()
    for rel in changed:
        role = _task_slot(root, mb, rel, head_has_file)
        if not role:
            continue
        path = (root / rel).resolve()
        bucket = machine if role == "task-yaml" else legacy
        if path not in seen:
            seen.add(path)
            bucket.append(path)

    changed_set = {PurePosixPath(rel) for rel in changed}
    tasks = mb / "tasks"
    if tasks.is_dir():
        for path in sorted(tasks.glob("*.yaml")):
            if path.name.startswith("_"):
                continue
            data = task_yaml.read_lenient(path)
            refs = [data.get("plan", ""), *(data.get("issues") or [])]
            linked = any(ref and PurePosixPath(str(ref).replace("\\", "/")) in changed_set for ref in refs)
            if linked and path not in seen:
                seen.add(path)
                machine.append(path)
    return machine, legacy


def _check_machine(
    path: Path,
    root: Path,
    mb: Path,
    head_reader,
    head_has_file,
    base: str = "HEAD",
) -> tuple[list[str], bool]:
    """返回 (问题行, 本次是否有已知事件)。两个 reader 可注入, 便于确定性单测。"""
    label = "HEAD" if base == "HEAD" else f"基线 {base[:8]}"
    problems: list[str] = []
    rel = rel_posix(path, root)
    try:
        data = task_yaml.read(path)
    except ValueError as exc:
        return [f"{rel}: 机器区不可读/被手改({_error_category(exc)}); "
                "请跑 commands run kb.state -- --check 查看详情"], False
    exists = head_has_file(root, rel)
    if exists is None:
        return [f"{rel}: {label} 档案存在性不可读, 无法判定新档/存量 —— fail-closed; "
                f"请确认 {label} 可读后重试, 不要用本闸门放行"], False
    is_new = not exists
    head = head_reader(root, rel)
    if head is None:
        problems.append(f"{rel}: {label} 事件基线不可读, 无法证明事件属于本次提交 —— fail-closed; "
                        f"请确认 {label} 可读后重试, 不要用本闸门放行")
    new_events = _new_known_events(_event_keys(data), head)
    # HEAD 明确无此路径 = 新建档案, 档案本身就是本次机器产物(零事件也不误拦);
    # 但存在性或事件读失败(None)绝不算新档, 上面的 fail-closed 问题行已判红。
    has_event = bool(new_events) or (is_new and head is not None)
    if is_new and head is not None and not new_events:
        sys.stdout.write(f"[note] {rel}: 新建 task 档案即本次机器产物, 首步再补 kb.step 事件\n")
    try:
        problems.extend(task_state._check_one(path, root, mb, require_wrap=True))
    except Exception as exc:  # noqa: BLE001 —— 体检失败给诊断, 不给 traceback
        problems.append(f"{rel}: 只读体检异常({_error_category(exc)}); "
                        "请跑 commands run kb.state -- --check 查看详情")
    return problems, has_event


def _legacy_rows(mb: Path) -> tuple[list[Path], list[Path]]:
    """(全部存量 .md 档案, 子任务全 Done 仍 In Progress 的档案)。"""
    tasks = mb / "tasks"
    if not tasks.is_dir():
        return [], []
    all_md = sorted(p for p in tasks.glob("*.md") if not p.name.startswith("_"))
    drift: list[Path] = []
    for path in all_md:
        text = path.read_text(encoding="utf-8", errors="replace")
        status = _STATUS_RE.search(text)
        if not status or status.group(1).strip().split()[:2] != ["In", "Progress"]:
            continue
        section = _SUBTASK_SECTION_RE.search(text)
        if not section:
            continue
        cells = _SUBTASK_ROW_RE.findall(section.group(1))
        if cells and all(cell.strip().lower().startswith("done") for cell in cells):
            drift.append(path)
    return all_md, drift


def _inventory_lines(mb: Path, root: Path, changed_legacy: list[Path] | None, all_rows: bool) -> list[str]:
    all_md, drift = _legacy_rows(mb)
    if changed_legacy:
        rels = [rel_posix(path, root) for path in changed_legacy]
        head = "、".join(rels[:INVENTORY_SAMPLE])
        if len(rels) > INVENTORY_SAMPLE:
            head += f" 等 {len(rels)} 份"
        return [
            f"存量清单(档案路径 / 条数): 本次参与 {len(rels)} 份 —— {head}",
            "存量仅出清单不批量改 —— 下列存量现状只读现算, 不改任何档案/切片",
            f"  存量 .md 档案总数: {len(all_md)}; 子任务全 Done 仍 In Progress: {len(drift)}",
        ]
    lines = [
        f"存量清单: .md 档案 {len(all_md)} 份(冻结只读, 未迁移); "
        f"子任务全 Done 仍 In Progress {len(drift)} 份 —— 只读现算, 不批量改",
    ]
    rows = drift if all_rows else drift[:INVENTORY_SAMPLE]
    lines.extend(f"  - {rel_posix(path, root)}" for path in rows)
    if not all_rows and len(drift) > INVENTORY_SAMPLE:
        lines.append(f"  ... 其余 {len(drift) - INVENTORY_SAMPLE} 份: commands run kb.legacy -- --all 展开")
    return lines


def check(
    root: Path,
    mb: Path,
    changed: list[str],
    *,
    head_reader=None,
    head_has_file=None,
    base: str = "HEAD",
) -> int:
    if head_reader is None:
        head_reader = functools.partial(_git_head_events, base=base)  # 运行期解析, 便于测试注入而不改调用面
    if head_has_file is None:
        head_has_file = functools.partial(_git_head_has_file, base=base)  # 同上: 存量/新档判定的单点
    machine, legacy = _associate(root, mb, changed, head_has_file)
    if not machine and not legacy:
        sys.stderr.write(
            f"[STOP] 提交闸门: 本次改动 {len(changed)} 个文件, 未关联任何 task 机器档案或存量档案\n"
            "  下一步: 先 `commands run kb.new plan|issue|task ...` 建同 topic 的 task YAML, 再提交\n"
            "  已有存量 .md 档案可按 `commands run kb.legacy` 查现状(存量仅出清单不批量改)\n"
        )
        return 1

    problems: list[str] = []
    event_count = 0
    for path in machine:
        found, has_event = _check_machine(path, root, mb, head_reader, head_has_file, base)
        problems.extend(found)
        event_count += int(has_event)
        if not has_event:
            topic = task_yaml.read_lenient(path).get("topic", "<topic>")
            problems.append(
                f"{rel_posix(path, root)}: 本次改动了机器区/关联工位件, 但没有新增已知记账事件\n"
                f"  下一步: `commands run kb.step -- {topic} <step> done --evidence '...'` 或 "
                f"`commands run kb.wrap --topic {topic} --did '一句话'`\n"
                "  也可 `commands run kb.state -- --check --require-wrap` 直接看漏记账点"
            )

    if problems:
        sys.stderr.write(f"[STOP] 提交闸门判红 ({len(problems)} 条):\n")
        for problem in problems:
            sys.stderr.write(f"  {problem}\n")
        return 1

    base_note = "" if base == "HEAD" else f", 基线 {base[:8]}(提交前 HEAD)"
    print(f"提交闸门 OK: 机器档案 {len(machine)} 份(本次新增事件 {event_count} 份)/"
          f"存量档案 {len(legacy)} 份, 只读零写入{base_note}")
    for line in _inventory_lines(mb, root, legacy, all_rows=False):
        print(line)
    return 0


def _empty_verdict(deleted: list[str], dangling: list[str]) -> int:
    """--from-git 可判清单为空时的裁决 —— 按「空是怎么来的」分, 不一刀切放行也不一刀切判红。

    放行只留给 git status 一行都没报的真·无改动; 删除件与悬空符号链接不入检查面, 但它们是改动,
    整批只有它们时同样要有记账事件(与纯删除批次同一口径)。
    """
    if deleted or dangling:
        kinds = [f"{len(bucket)} 个{label}" for bucket, label in ((deleted, "删除件"), (dangling, "悬空符号链接")) if bucket]
        sys.stderr.write(
            f"[STOP] 提交闸门: 本批只有 {' 与 '.join(kinds)}, 没有任何记账事件(它们不入检查面)\n"
            "  下一步: 这类批次同样要有工位档案 —— 同一条提交里带上 kb.step / kb.wrap 事件"
            "(commands run kb.step / kb.wrap), 再提交\n"
        )
        return 1
    print("提交闸门 OK: 本次改动 0 个文件(git 无改动), 无可判对象 —— 放行")
    return 0


def main(argv: list[str] | None = None) -> int:
    _utf8_stdout()
    raw = list(sys.argv[1:] if argv is None else argv)
    # 冒烟探针先于子命令解析: subparsers required 会因为裸 --safety 直接报错。
    # 仅限探针本身的精确 argv —— 位置参数里出现同名文件绝不能短路真闸门。
    if raw == ["--safety"]:
        print("read-only-default")
        return 0
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="mode", required=True)
    p_check = sub.add_parser("check", help="只读判闸门; 位置参数 = 本次改动文件")
    p_check.add_argument("files", nargs="*")
    # 全库改名这类大批量提交: `<changed:*>` 展开后超过 cmd.exe 8191 上限, 聚合闸门
    # (shard=false) 又不能分片 —— 改为让脚本自己从 git 取同一份清单 (changed_files),
    # 与 gate 引擎 `_pipeline.changed_files` 逐字同源, 判据不变, 只换清单来源。
    p_check.add_argument(
        "--from-git",
        action="store_true",
        help="本次改动清单改从 `git status --porcelain -uall` 现算 (与 gate 引擎同源), 并入 "
        "COMMIT_FLOW_GATE_BATCH_FILE 指向的本批清单(提交流水线合流复跑用); "
        "供全库改名这类超长清单的聚合闸门使用, 零位置参数场景专用"
    )
    p_check.add_argument("--root")
    p_check.add_argument("--mb-dir")
    p_inv = sub.add_parser("inventory", help="只读存量清单(条数 + 抽样路径)")
    p_inv.add_argument("--all", action="store_true", help="展开全部抽样路径(默认只列前 5 条)")
    p_inv.add_argument("--root")
    p_inv.add_argument("--mb-dir")
    args = parser.parse_args(raw)

    root = Path(args.root).resolve() if args.root else find_root()
    mb = resolve_mb_dir(root, args.mb_dir)
    if args.mode == "inventory":
        for line in _inventory_lines(mb, root, None, all_rows=args.all):
            print(line)
        return 0
    files = list(args.files)
    base = _gate_base(root)
    if args.from_git:
        if files:
            sys.stderr.write("--from-git 与位置参数互斥: 二选一。\n")
            return 2
        # 先读清单文件再跑 status: 调用方承诺了清单却读不到时, 不拿一份残缺/空清单往下判。
        try:
            batch = _read_batch_file(root)
        except BatchFileError as exc:
            sys.stderr.write(f"--from-git: 本批清单文件读不到({exc}) —— fail-closed, 不按空清单继续。\n")
            return 2
        # 与 gate 引擎 changed_files() 同源: porcelain -uall, rename 取新路径,
        # staged 与 unstaged 合并 (提交前两者都在本批内)。
        proc = _git("-c", "core.quotepath=off", "status", "--porcelain", "-uall", cwd=root, timeout=60)
        if proc.returncode != 0:
            sys.stderr.write("--from-git: git status 读取失败 (rc 非 0)。\n")
            return 2
        seen: set[str] = set()
        deleted: list[str] = []
        dangling: list[str] = []
        rows = 0  # status 输出的非空行数
        unparsed = 0  # 其中解析不出路径的行数
        for line in proc.stdout.splitlines():
            if not line.strip():
                continue
            rows += 1
            path = line[3:].strip() if len(line) >= 4 else ""
            if " -> " in path:
                path = path.split(" -> ")[-1].strip()
            if not path:
                unparsed += 1
                continue
            if path in seen:
                continue
            # 与 ctx["changed"] = present 同口径: 已删除的工作树件不入检查面 ——
            # 否则 _associate 认成 task-yaml 后 read 读不到, 误判「机器区被手改」。
            if (root / path).exists():
                seen.add(path)
                files.append(path)
            elif "D" in line[:2]:
                seen.add(path)
                deleted.append(path)
            elif os.path.lexists(root / path):
                # 悬空符号链接: 盘上有链接、目标不存在。不入检查面, 但它是改动, 不能算进「无改动」。
                seen.add(path)
                dangling.append(path)
            else:
                # 不是删除件却不在盘上: 路径多半被解坏了(或 status 与树对不上)。
                unparsed += 1
        if unparsed:
            # status 有行解析不出路径、或对不上工作区: 清单已不可信, 不是「无改动」。
            sys.stderr.write(
                f"--from-git: git status 有 {unparsed}/{rows} 行解析不出路径或对不上工作区 —— "
                "fail-closed, 不按空清单放行。\n"
            )
            return 2
        # 合流复跑轮的本批清单: 提交之后树已净, status 看不到它。去重保序, 同样过滤已删除件。
        for path in batch:
            if path not in seen and (root / path).exists():
                seen.add(path)
                files.append(path)
        missing = [path for path in batch if not (root / path).exists()]
        if missing:
            # 承诺了清单却有路径不在工作区(合流时被远端改名/删除?): 清单与树对不上。少一条就是少判一个
            # 本批文件, 全少就是「不判本批直接放行」—— 两种都不能当空清单继续。
            sample = "、".join(missing[:MISSING_SAMPLE]
                             ) + (f" 等 {len(missing)} 条" if len(missing) > MISSING_SAMPLE else "")
            sys.stderr.write(
                f"--from-git: 本批清单 {len(missing)}/{len(batch)} 条不在工作区({sample}), "
                "清单与工作区对不上 —— fail-closed, 不按残缺清单继续。\n"
            )
            return 2
        if not files:
            return _empty_verdict(deleted, dangling)
        # 一次性取基线全路径集合, 注入查表闭包 —— 否则 _git_head_has_file 对每个
        # 改动文件调一次 git ls-tree, 1793 件就 1793 次进程, 60s 闸门必超时。
        try:
            tree = _git("-c", "core.quotepath=off", "ls-tree", "-r", "--name-only", "-z", base, cwd=root, timeout=60)
            if tree.returncode == 0:
                head_paths = {p for p in tree.stdout.split("\0") if p}
                head_has_file = lambda r, rel: rel in head_paths
            else:
                head_has_file = None  # 读失败不注入, check 内部逐文件走 fail-closed 原判据
        except (OSError, subprocess.SubprocessError):
            head_has_file = None
        return check(root, mb, files, head_has_file=head_has_file,
                     base=base) if head_has_file else check(root, mb, files, base=base)
    if not files:
        sys.stderr.write("[STOP] 提交闸门: 未给改动清单(位置参数为空) —— 传入本次改动文件, 或改用 --from-git\n")
        return 1
    return check(root, mb, files, base=base)


if __name__ == "__main__":
    raise SystemExit(main())
