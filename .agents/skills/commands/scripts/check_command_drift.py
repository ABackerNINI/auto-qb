"""反漂移闸门: 文档里**手抄**了已收录的命令 -> 判红。

为什么必须有它: 命令一旦在包里有了单点定义, 文档里再抄一份就是副本 ——
而"哪一份才是生效的那份"并不写在命令旁边(§01 现场证据: 5 种写法里 4 种不满足项目约定,
其中 POSIX 前缀那一条看起来最正常, 实测 rc=1)。不做这一步, 整套东西只是第 9 处副本。

匹配按"命令骨架"而非逐字: 忽略引号风格 / 空格 / 路径差异 / 环境前缀, 只看关键 token 序列 ——
否则改个空格就绕过。

用法(2026-11-01 起, 计划 memory-bank/plans/26-11-01-0434 方案 A; 2026-12-28 归位 commands skill)
----
    python <skill-dir:commands>/scripts/check_command_drift.py                  # 全量扫(无参兼容 commands.drift / 手工)
    python <skill-dir:commands>/scripts/check_command_drift.py --files <路径...> # 只扫传入文件(仍逐个过 SCAN_GLOBS/EXEMPT)
    python <skill-dir:commands>/scripts/check_command_drift.py --full <路径...>  # --full 优先: 忽略位置参数, 强制全量
                                                                                # (注册表/骨架提取逻辑变了 -> 旧副本可能在新判据下漂移)
扫描面与豁免读 `<skill-dir:commands>/config/project.toml` 的 `[drift]`; 节缺失/形态不对 -> 回落内置默认并打提示行。
改动清单单点在提交预检(<changed:> 展开), 本脚本**不自查 git** —— 复跑阶段树已净, 自查就错了。
"""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
ENGINE = Path(__file__).resolve().parent
_SAVED_PATH = list(sys.path)
if str(ENGINE) not in _SAVED_PATH:
    sys.path.insert(0, str(ENGINE))
try:
    import _config as C  # noqa: E402
finally:
    sys.path[:] = _SAVED_PATH  # F-13: 临时插入, 导入结束即恢复

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "project.toml"

# 内置默认 (配置缺失/形态不对 -> 回落并打一行提示, 禁静默降级; 本仓实例与出厂配置逐字一致)
DEFAULT_SCAN_GLOBS = (
    "AGENTS.md",
    "README.md",
    "CLAUDE.md",
    "TODO.md",
    "memory-bank/**/*.md",
    ".github/**/*.md",
    ".agents/skills/**/*.md",
    ".commands/*/README.md",
)

DEFAULT_EXEMPT = (
    ".github/workflows/",  # 另一条独立执行路径(CI), 不归本项目会话管
    "memory-bank/plans/",  # 历史快照: 计划定稿那一刻的样子, 不回改
    "memory-bank/reports/",  # 同上
    "memory-bank/issues/",  # 同上
    "memory-bank/tasks/",  # 档案纪要: 记的是"当时做了什么", 不是"现在该跑什么"
    "docs/plans/",
    "resources/",
    ".commands/",  # 命令的单点定义就在这里(但 README.md 不是定义处, 见 scan())
    "scripts/",  # 机检脚本自身
    ".workbuddy-ai/",
    "kb.pit show tmpdir",  # 该条记的是 TMPDIR 陷阱本身: 哪几种写法不生效就是判据
    "kb.pit show patching-windows-linux-ci-linux-ci-4",  # WSL 是另一条执行路径
    "kb.pit show venv-trampoline-clone-copy",  # 症状行与修复命令就是判别/处置本体
    "memory-bank/pitfalls/testing/attachments/",  # 坑档附件 = 历史复现记录快照
    "kb.pit show mypy-config-cwd",  # 命令形态就是判据
    "kb.pit show sandbox-venv-in-workspace-venv-pyvenv-cfg",  # 修复命令是处置本体
    "kb.pit show uv-trampoline-broken",  # 修复命令是处置本体
)


def _load_drift_config(path: Path = CONFIG_PATH) -> tuple[tuple[str, ...], tuple[str, ...], list[str]]:
    """读 `[drift] scan_globs / exempt`; 缺失/形态不对 -> 内置默认 + 提示行(禁静默降级)。"""
    if not path.is_file():
        return DEFAULT_SCAN_GLOBS, DEFAULT_EXEMPT, [f"提示: {path} 缺失, 回落内置默认扫描面与豁免"]
    with path.open("rb") as fh:
        cfg = tomllib.load(fh)
    section = cfg.get("drift")
    if not isinstance(section, dict):
        return DEFAULT_SCAN_GLOBS, DEFAULT_EXEMPT, [f"提示: [drift] 缺失/形态不对, 回落内置默认扫描面与豁免"]
    hints: list[str] = []
    out: list[tuple[str, ...]] = []
    for key, default in (("scan_globs", DEFAULT_SCAN_GLOBS), ("exempt", DEFAULT_EXEMPT)):
        val = section.get(key)
        if isinstance(val, list) and all(isinstance(x, str) for x in val):
            out.append(tuple(val))
        else:
            hints.append(f"提示: [drift] {key} 缺失/形态不对, 回落内置默认")
            out.append(default)
    return out[0], out[1], hints


SCAN_GLOBS, EXEMPT, CONFIG_HINTS = _load_drift_config()
for _hint in CONFIG_HINTS:
    print(_hint, file=sys.stderr)

# 已经写成"调 task"的写法 —— 这才是文档里该出现的形态
SANCTIONED = re.compile(r"commands\s+run\s+[\w.\-]+|run\.py\s+run\s+[\w.\-]+")

ENV_PREFIX = re.compile(r'^\s*(?:set\s+"?[A-Za-z_]\w*=[^"]*"?|[A-Za-z_]\w*=\S+)\s*$')
TOKEN_RE = re.compile(r'"[^"]*"|\S+')


def skeleton(cmd: str) -> list[str]:
    """命令 -> 归一化 token 序列(去环境前缀 / 引号 / 路径只留文件名)。"""
    parts = [p.strip() for p in cmd.split("&&")]
    kept = [p for p in parts if p and not ENV_PREFIX.match(p)]
    text = " ".join(kept) if kept else cmd
    out: list[str] = []
    for raw in TOKEN_RE.findall(text):
        tok = raw.strip('"').strip("'")
        if not tok or tok in ("&&", ):
            continue
        if "/" in tok or "\\" in tok:
            tok = re.split(r"[\\/]", tok)[-1]  # 路径差异不算差异
        # `.exe` 归一: 脚本类 task 的命令由引擎用 `sys.executable` 拼出, Windows 上首 token 是
        # `python.exe`, 而文档里手抄的是 `python` —— 不归一的话, **脚本类命令的手抄永远判不出来**
        # (它恰恰是最容易抄的一类: 看起来就是"照着包里的脚本名写一遍")。
        if tok.lower().endswith(".exe"):
            tok = tok[:-4]
        out.append(tok)
    return out


def line_tokens(line: str) -> list[str]:
    text = line.replace("`", " ")
    text = re.sub(r"^\s*[\-\*\|>»]+\s*", " ", text)
    return skeleton(text)


def find_skeletons() -> list[tuple[str, str, list[str]]]:
    """[(task id, 原始命令, 骨架)] —— 太短的骨架(单 token)匹配面过宽, 不收。"""
    tree = C.load_tree()
    out = []
    for task in tree.tasks.values():
        for cmd in C.task_commands(task, tree.root, strict=False):
            sk = skeleton(cmd)
            if len(sk) >= 2:
                out.append((task.id, cmd, sk))
    return out


def scan(only: set[str] | None = None) -> list[tuple[str, int, str, str]]:
    """[(文件, 行号, 命中的原文, 该改成哪个 task)]

    `only` = 只扫这些仓库根相对路径(POSIX); None = 全量。候选集仍由 SCAN_GLOBS 的 `ROOT.glob`
    现算(语义与全量**同源**, 不另写第二套匹配), `only` 只是把**读取与逐行比对**收窄到传入文件
    —— 传入但不在 SCAN_GLOBS 内的路径天然落空, EXEMPT 豁免照常生效。
    """
    skels = find_skeletons()
    if not skels:
        return []
    hits: list[tuple[str, int, str, str]] = []
    files: list[Path] = []
    for pat in SCAN_GLOBS:
        files += [p for p in ROOT.glob(pat) if p.is_file()]
    for path in sorted(set(files)):
        rel = path.relative_to(ROOT).as_posix()
        if only is not None and rel not in only:
            continue
        # 包内 README 不享受 `.commands/` 的豁免: 豁免保护的是"定义", 不是"包内散文"
        if path.name != "README.md" and any(rel.startswith(e) for e in EXEMPT):
            continue
        # 生成物索引(_index.md)的行文镜像源件标题: 漂移治理在源件, 索引重复计账只会噪声化
        if path.name == "_index.md":
            continue
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for no, line in enumerate(lines, 1):
            if SANCTIONED.search(line):
                continue
            toks = line_tokens(line)
            if not toks:
                continue
            for tid, cmd, sk in skels:
                if _contains(toks, sk):
                    hits.append((rel, no, line.strip()[:110], tid))
                    break
    return hits


def _contains(line: list[str], sk: list[str]) -> bool:
    n = len(sk)
    return any(line[i:i + n] == sk for i in range(len(line) - n + 1))


def main(argv: list[str] | None = None) -> int:
    with C.local_sys_path(ENGINE):  # F-13: 运行期临时插入, 结束即恢复
        return _main(argv)


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="检查文档里有没有手抄已收录的命令")
    parser.add_argument("--list", action="store_true", help="只列出正在盯的命令骨架")
    parser.add_argument("--files", nargs="*", metavar="PATH", help="只扫这些文件(仓库根相对, POSIX) —— 缺省全量; 空参兜底成全量(保守)")
    parser.add_argument("--full", action="store_true", help="无视 --files 强制全量(注册表/骨架提取逻辑变化时, 旧副本可能在新判据下漂移)")
    parser.add_argument("paths", nargs="*", metavar="PATH", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if args.list:
        for tid, cmd, sk in find_skeletons():
            print(f"{tid.ljust(28)}{' '.join(sk)}")
        return 0

    if args.full:
        only = None  # --full 优先: 位置参数(闸门展开附带的文件清单)整份忽略
    else:
        raw = args.files or args.paths
        only = {p.replace("\\", "/").strip() for p in raw if p.strip()} or None if raw else None
    hits = scan(only)
    if not hits:
        print("命令漂移检查: 无手抄(0 处)")
        return 0
    print(f"命令漂移检查: {len(hits)} 处手抄 —— 命令只应在包里定义一份, 文档里写 task id")
    for rel, no, text, tid in hits:
        print(f"  [DRIFT] {rel}:{no}  -> commands run {tid}")
        print(f"          {text}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
