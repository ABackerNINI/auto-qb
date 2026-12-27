#!/usr/bin/env python3
"""把 .agents/skills 下的 skill 链接到 WorkBuddy 实际扫描的目录。

背景 (2026-09-18 排查结论)
--------------------------
内置 CLI 运行时 `cli/dist/codebuddy.js` 的 SkillLoader 扫描的技能根目录是:

    * 项目级: <workspace>/.codebuddy/skills        <- PathUtils.getProjectSkillsDir()
    * 用户级: <CODEBUDDY_CONFIG_DIR>/skills        <- PathUtils.getHomeSkillsDir()
    * 附加级: $CODEBUDDY_SESSION_SKILL_DIRS (path.delimiter 分隔, 仅当次会话有效)

也就是说 **不是** `.workbuddy-ai/skills` —— 那个目录该 CLI 不读, 故不再保留
兼容链接 (2026-09-18 移除), 只挂 `.codebuddy/skills` 这一处。

另外 `scanSkillsDirectory()` 会递归最深 5 层收集所有 `SKILL.md`, 所以把整棵
`.agents/skills` 直接挂上去会带进 193 个 autoclaw 设计预设 + 1 份重复副本,
共 213 条技能挤占系统提示上下文。因此本脚本只链接顶层 skill 目录, 并按
`<skill-dir:commands>/config/project.toml` 的 `[exclude]` 跳过体积型 / 重复的包。

排除项与挂载目标外置在 commands 引擎 skill 的 `config/project.toml` (计划 26-11-17-0010
S9 / 26-12-28-0236 1c): 配置缺失/节缺失时回落内置默认并打一行提示
(禁静默降级), 坏 TOML fail-fast, 显式空列表 = 合法配置。

用法
----
    python <skill-dir:commands>/scripts/sync_agent_skills.py            # 建立 / 补齐链接 + 清理失效链接 (幂等)
    python <skill-dir:commands>/scripts/sync_agent_skills.py --prune    # 兼容占位: 清理已是默认行为, 传与不传等价
    python <skill-dir:commands>/scripts/sync_agent_skills.py --dry-run  # 只打印将要做的事

说明
----
* Windows 下用目录联接 (junction) 而非软链: 不需要管理员权限, 且对
  `readdir(withFileTypes)` + `stat()` 表现为真实目录, 扫描器可正常递归。
* 链接是单向指针, 源目录 `.agents/skills` 仍是唯一事实源 (已入库),
  两边读写同一份文件, 不存在副本漂移。
* 链接里存的是绝对路径: clone 被复制/移动到别处后, 旧链接仍指向旧 clone (旧路径
  还在) 或变成悬空链接 (旧路径已删), 两边都读不到本 clone 的技能。每次运行都核对
  现有链接的实际指向, 指向别处/悬空就地摘掉重建; 源目录已删除的 skill 对应链接
  一并清理 —— 链接层始终与源目录同步, 两者都是默认行为 (--prune 仅留兼容)。
* 只动本脚本建的链接: 挂载目录里同名真实目录一律保留, 不把用户自己的目录当失效
  链接删掉。
* 路径形态不依赖解释器: MSYS2 版 Python 的 `str(Path)`/`os.readlink` 会给出正斜杠
  形态 (`//?/D:/...`), 归一与 mklink 参数都先统一成反斜杠; 重建走「先建新链接再换名
  替换」, 失败时旧链接留在原位, 不再出现 26 个联接被摘光且不能自愈的失败态。
"""

from __future__ import annotations

import argparse
import ntpath
import os
import stat
import subprocess
import sys
import uuid
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
SKILL_SOURCE = REPO_ROOT / ".agents" / "skills"

# 配置单点 (S9 / 26-12-28-0236 1c): 排除项与挂载目标外置在 commands skill 的 config/project.toml。
SYNC_CONFIG = Path(__file__).resolve().parents[1] / "config" / "project.toml"

# 内置默认 (D3 分散自管): 配置缺失/节缺失时回落, 语义与出厂 sync.toml 一致;
# 逐条动机注释单点在 sync.toml, 这里不重复。
DEFAULT_EXCLUDED = ("autoclaw-design-capability", )
DEFAULT_LINK_TARGETS = (".codebuddy/skills", )

# 重建期的临时链接前缀: 点前缀名永远不会与 skill 同名 (list_source_skills 跳过点前缀),
# 因此残留也不会被 stale 清理误认成用户自建链接。
TEMP_LINK_PREFIX = ".sync-tmp-"


def _default_targets() -> list[Path]:
    return [REPO_ROOT / p for p in DEFAULT_LINK_TARGETS]


def load_sync_config() -> dict:
    """读 sync 配置; 文件缺失 -> `{}` (调用方回落内置默认并打提示, D13 禁静默降级)。

    坏 TOML -> 抛 `tomllib.TOMLDecodeError` fail-fast (坏配置不是「缺失」, 静默回落会让
    排除表/挂载面悄悄漂移)。tomllib 只在配置存在时才需要 (Python 3.11+; 老解释器 +
    无配置面的行为与配置化之前一致)。
    """
    if not SYNC_CONFIG.is_file():
        return {}
    try:
        import tomllib  # Python 3.11+
    except ModuleNotFoundError as exc:  # pragma: no cover - 环境面
        raise SystemExit(f"找到 {SYNC_CONFIG} 但当前 Python 缺 tomllib (<3.11): "
                         f"用 Python 3.11+ 跑, 或删除该文件回落内置默认") from exc
    with SYNC_CONFIG.open("rb") as fh:
        return tomllib.load(fh)


def _str_list(cfg: dict, section: str, key: str) -> list[str] | None:
    """取 `[section] key` 字符串数组; 节缺失/非表/值非数组/混型含非 str -> `None` (回落+提示)。

    WARN: 元素必须逐个 str 校验 (对齐 memory-bank `_common.py` 口径) —— 放过混型数组
    (如 `names = ["x", 2]`) 会让下游 `', '.join(...)` 抛 TypeError 裸栈, 而形态不对该走
    的是回落提示不是崩溃。显式空列表是合法配置 (返回 `[]`, 不回落不提示)。
    """
    node = cfg.get(section)
    if not isinstance(node, dict):
        return None
    values = node.get(key)
    if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
        return None
    return values


def resolve_sync_config() -> tuple[set[str], list[Path], list[str]]:
    """sync.toml -> (排除项, 挂载目标, 回落提示行)。

    回落语义 (D13 权衡, 报告留痕): 排除表不是「校验类守卫」, 缺了不会假绿; 但排除表
    失效会把 213 条体积型预设挤回系统提示上下文, 静默回落 = 用户看不见配置被误删/
    改名已经生效失败, 故回落必打一行提示 (R-7「宽容回落被误读为静默降级」同源);
    提示走 stderr, 不污染正常输出与闸门判定。
    """
    cfg = load_sync_config()
    if not cfg:
        return set(DEFAULT_EXCLUDED), _default_targets(), [f"提示: {SYNC_CONFIG} 缺失或为空, 回落内置默认"]

    hints: list[str] = []
    names = _str_list(cfg, "exclude", "names")
    if names is None:
        hints.append("提示: [exclude] names 缺失/形态不对, 回落内置默认排除项")
        excluded = set(DEFAULT_EXCLUDED)
    else:
        excluded = set(names)

    paths = _str_list(cfg, "link_targets", "paths")
    if paths is None:
        hints.append("提示: [link_targets] paths 缺失/形态不对, 回落内置默认挂载目标")
        targets = _default_targets()
    else:
        # 绝对路径原样采用, 判定必须平台/版本稳定: os.path.isabs 在 Windows 3.13 起
        # 不再把根锚定的 '/x' 视为绝对 (历史语义 True), 会走 REPO_ROOT / p 分支且 pathlib
        # 保留左操作数盘符 (-> C:/x) 静默改写配置意图。盘符/UNC 交 ntpath.isabs (语义
        # 稳定), 根锚定 '/x' 与 '\x' 交纯字符串判定 p[:1] (3.13+ ntpath 对反斜杠根锚定
        # 同样 False) —— Linux 与 Windows 行为一致。
        targets = [Path(p) if ntpath.isabs(p) or p[:1] in ("/", "\\") else REPO_ROOT / p for p in paths]
    return excluded, targets, hints


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    """跑一条 Windows 命令。cmd 输出是 GBK, 解码必须容错, 否则抛 UnicodeDecodeError。"""
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )


def is_junction(path: Path) -> bool:
    """判断 path 是否是目录联接 / 符号链接 (重解析点), 含目标已失效的悬空链接。

    不能用 path.exists() 当门: 复制 clone 后旧绝对路径可能已不存在, exists() 恒
    False, 悬空链接会被当成「没有链接」再去 mklink, 因原名已占用而失败, 无法自愈。
    这里读链接自身 (follow_symlinks=False) 的属性, 悬空也能识别; 后面 os.rmdir 按名
    摘掉链接即可, 不会跟进目标。
    """
    if path.is_symlink():
        return True
    try:
        st = os.stat(str(path), follow_symlinks=False)
    except OSError:
        return False
    # Python 对 Windows junction 的 is_symlink() 并不总是为 True, 兜底查文件属性
    reparse_point = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return bool(getattr(st, "st_file_attributes", 0) & reparse_point)


def _normalized_target(path: Path | str) -> str:
    """把链接目标归一成可比较的字符串: 去 `\\\\?\\` 前缀 / 尾分隔 / Windows 大小写差异。

    Windows 上 mklink 建的 junction 经 os.readlink 读回是 `\\\\?\\C:\\...` 形态, 与
    脚本算出的 `C:\\...` 直接字符串比较会恒不等 —— 正确链接也会被当作指向别处反复
    重建。UNC 形态 `\\\\?\\UNC\\host\\share` 还原成 `\\\\host\\share`。

    MSYS2 版 Python 即使 `sys.platform == "win32"`、`Path` 是 `WindowsPath`, `str()`
    与 `os.readlink()` 仍给正斜杠形态 (`//?/D:/...`) —— 先把 `/` 换成 `\\` 再判前缀,
    否则 `ntpath.normpath` 会产出 `\\\\?\\d:\\...`, 与 `d:\\...` 恒不等, 正确链接全被
    摘掉。反斜杠形态输入不受影响。
    """
    text = str(path).replace("/", "\\")
    unc_prefix = "\\\\?\\UNC\\"
    long_prefix = "\\\\?\\"
    if text.startswith(unc_prefix):
        text = "\\\\" + text[len(unc_prefix):]
    elif text.startswith(long_prefix):
        text = text[len(long_prefix):]
    # 固定用 ntpath: Windows 风格的目标在 Linux CI 上交给 os.path(posixpath) 归一
    # 不会剥尾部反斜杠/降大小写, 两侧会判成不同路径 —— 平台相关的 os.path 会让
    # 「同一目标」在 CI 上恒判失效并反复重建。ntpath.normcase/ntpath.normpath
    # 宿主无关, 跨平台结果一致。
    return ntpath.normcase(ntpath.normpath(text))


def junction_target(link: Path) -> Path | None:
    """读链接指向的原始目标; 非链接 / 读不到 -> None。

    Windows junction 的 os.readlink 返回 `\\\\?\\C:\\...`, 悬空链接同样可读 —— 这是
    判断「链接是否还指向当前 clone」唯一可靠来源 (exists / resolve 在悬空时不可用)。
    """
    if not is_junction(link):
        return None
    try:
        return Path(os.readlink(str(link)))
    except OSError:
        return None


def junction_matches(link: Path, target: Path) -> bool:
    """链接是否正指向 target (归一后比较; 悬空链接按读回的原始目标判定)。"""
    actual = junction_target(link)
    return actual is not None and _normalized_target(actual) == _normalized_target(target)


def _windows_arg(path: Path | str) -> str:
    """路径转 cmd 能吃的反斜杠形态, 供 `cmd /c mklink /J` 使用。

    MSYS2 版 Python 的 `str(Path)` 输出 `D:/x/y`, 直接交给 cmd 会被 `/x` 当成命令行
    开关 (`无效开关 - "Users"`), 全部重建失败。只换斜杠、不加引号: mklink 守阵按
    6 元命令形态放行, 多包一层引号反而被判越界。
    """
    return str(path).replace("/", "\\")


def create_junction(link: Path, target: Path) -> bool:
    """创建目录联接, 成功返回 True。"""
    if sys.platform != "win32":
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(target, target_is_directory=True)
        return True
    link.parent.mkdir(parents=True, exist_ok=True)
    result = _run(["cmd", "/c", "mklink", "/J", _windows_arg(link), _windows_arg(target)])
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        if detail:
            print(f"   mklink 失败: {detail}", file=sys.stderr)
        return False
    return True


def remove_junction(link: Path) -> bool:
    """删除目录联接本身, 不动目标目录内容。

    只对重解析点执行: Windows junction 用 os.rmdir(等价 RemoveDirectory), 摘掉
    链接而不递归进入目标目录 (用 cmd 的 rmdir 会被路径里的 / 误判成命令行开关);
    POSIX 符号链接用 unlink —— rmdir 对符号链接抛 ENOTDIR, 摘不掉悬空占位。
    """
    if not is_junction(link):
        return False
    try:
        if link.is_symlink():
            # POSIX 分支建的是符号链接: rmdir(2) 对符号链接抛 ENOTDIR, 必须 unlink。
            link.unlink()
        else:
            # Windows junction 走 rmdir 摘掉链接本身, 不递归进目标目录。
            os.rmdir(str(link))
    except OSError:
        return False
    return True


def _temp_link_name(name: str, tag: str) -> str:
    """重建期的同目录临时名 (点前缀 + 随机后缀, 不与 skill / 用户目录撞名)。"""
    return f"{TEMP_LINK_PREFIX}{name}-{tag}-{uuid.uuid4().hex[:8]}"


def _replace_junction(link: Path, target: Path) -> tuple[bool, str]:
    """先建新链接再换名替换; 任一步失败都保留/恢复旧链接, 返回 (成功?, 结果短语)。

    旧实现先摘旧链接再 mklink, mklink 一失败旧链接就没了 —— MSYS Python 下 26 个
    联接被摘光且不能自愈。换名只动目录项、不跟进链接目标, 悬空链接同样能挪; 备份
    留到新链接上位后才摘, 避免中间态没有链接可用。
    """
    tmp = link.with_name(_temp_link_name(link.name, "new"))
    backup = link.with_name(_temp_link_name(link.name, "old"))
    created = False
    moved = False
    try:
        if not create_junction(tmp, target):
            return False, "重建失败, 旧链接保留"
        created = True
        os.rename(str(link), str(backup))  # 旧链接按名挪开; 悬空也能挪
        moved = True
        os.rename(str(tmp), str(link))
        created = False
    except OSError as exc:
        if moved:
            try:
                os.rename(str(backup), str(link))  # 尽量把旧链接换回原位
                moved = False
            except OSError:
                return False, f"重建失败, 旧链接留在 {backup.name} ({exc})"
        return False, "重建失败, 旧链接保留"
    finally:
        if created:  # 新链接尚未上位: 只清临时名, 绝不碰旧链接
            remove_junction(tmp)
    if moved and not remove_junction(backup):
        return True, "已重建 (旧链接备份清理失败)"
    return True, "已重建"


def list_source_skills(excluded: set[str]) -> list[str]:
    """顶层 skill 目录名 (点前缀名一律跳过 —— .config/ 等配置面不会被当成 skill)。"""
    if not SKILL_SOURCE.is_dir():
        return []
    return sorted(
        entry.name for entry in SKILL_SOURCE.iterdir()
        if entry.is_dir() and not entry.name.startswith(".") and entry.name not in excluded
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="同步 .agents/skills 到 WorkBuddy 技能扫描目录")
    parser.add_argument("--prune", action="store_true", help="兼容占位: 失效链接默认已清理, 传与不传等价")
    parser.add_argument("--dry-run", action="store_true", help="只打印将要执行的操作")
    args = parser.parse_args()

    excluded, link_targets, hints = resolve_sync_config()
    for line in hints:
        print(line, file=sys.stderr)

    skills = list_source_skills(excluded)
    if not skills:
        print(f"源目录无可用 skill: {SKILL_SOURCE}", file=sys.stderr)
        return 1

    print(f"源目录: {SKILL_SOURCE}")
    excluded_note = f" (已排除 {', '.join(sorted(excluded))})" if excluded else ""
    print(f"待链接: {len(skills)} 个{excluded_note}")
    print()

    exit_code = 0
    for root in link_targets:
        print(f"== {root}")
        if root.exists() and not root.is_dir():
            print("   跳过: 同名非目录已存在", file=sys.stderr)
            exit_code = 1
            continue
        root.mkdir(parents=True, exist_ok=True)

        # 点前缀名不是 skill (list_source_skills 已跳过), 也不参与 stale 判定 ——
        # 重建临时名即便残留, 下一轮也不会被当成用户链接反复打印/误清理。
        existing = {entry.name
                    for entry in root.iterdir() if not entry.name.startswith(".")} if root.exists() else set()

        for name in skills:
            link = root / name
            target = SKILL_SOURCE / name
            if link.is_dir() and not is_junction(link):
                print(f"   = {name} (真实目录, 保留)")
                continue
            if is_junction(link):
                if junction_matches(link, target):
                    print(f"   = {name} (链接已存在)")
                else:
                    actual = junction_target(link)
                    shown = actual if actual is not None else "<目标不可读>"
                    if args.dry_run:
                        print(f"   ~ {name} (指向别处 {shown}, 待重建 -> {target})")
                    else:
                        ok, detail = _replace_junction(link, target)
                        print(f"   {'~' if ok else '!'} {name} (指向别处 {shown}, {detail} -> {target})")
                        if not ok:
                            exit_code = 1
                continue
            if args.dry_run:
                print(f"   + {name} -> {target}")
                continue
            ok = create_junction(link, target)
            print(f"   {'+' if ok else '!'} {name} -> {target}")
            if not ok:
                exit_code = 1

        # 源目录已无对应 skill 的链接: 默认摘掉, 链接层与源目录同步 (无需 --prune)。
        # 只摘本脚本建的链接 —— 判据是它正指向 <SKILL_SOURCE>/<name>, 即使源目录
        # 现已删除 (junction 目标仍可读)。同名真实目录、用户自建指向别处的 junction
        # 都不是本脚本产物, 一律保留。
        stale = sorted(existing - set(skills))
        for name in stale:
            link = root / name
            if not is_junction(link):
                print(f"   = {name} (真实目录, 保留)")
                continue
            if not junction_matches(link, SKILL_SOURCE / name):
                actual = junction_target(link)
                print(f"   = {name} (用户链接 {actual}, 保留)")
                continue
            if args.dry_run:
                print(f"   - {name} (源目录已无, 待清理)")
                continue
            ok = remove_junction(link)
            detail = "已清理" if ok else "清理失败"
            print(f"   {'-' if ok else '!'} {name} (源目录已无, {detail})")
            if not ok:
                exit_code = 1
        print()

    print("完成。重启会话后新技能才会出现在技能列表中。")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
