#!/usr/bin/env python3
"""相对链接存在性扫描 —— 改名 / 搬家后坏链不会让任何测试失败, 只能靠机检。

背景: 知识库目录化重构(W1–W7)一次新增/改写了 **400+ 处**相对链接。KB 里"改文件名后必须查全仓引用"
这条坑记了很久, 但一直只靠人工扫 —— 本脚本把它变成一条可自动跑的判据。

**随 memory-bank skill 走**(2026-10-06 从根 `scripts/` 迁入): 根探测改用 `_common.find_root()`,
不假定安装深度, 整目录拷走即可移植。

用法(从仓库根; `<skill-dir>` = 加载 memory-bank skill 时它实际所在的目录):
    python <skill-dir>/scripts/check_doc_links.py            # 扫 memory-bank/ · .github/ · .agents/skills/ · .agents/ui-skills/; 有坏链则退出码 1
    python <skill-dir>/scripts/check_doc_links.py --all      # 再扫 docs/ 与根 README
    python <skill-dir>/scripts/check_doc_links.py --quiet

判据:
- 只查**相对**链接(跳过 `http(s)://` / `mailto:` / 纯锚点 `#x`)。
- 目标存在即通过; 不存在则报"坏链"。
- ! **存在性按 Linux 口径判**(组件级 `listdir` 精确比对, 见 `link_exists`), **不用 `Path.exists()`**:
  Win32 会静默剥掉结尾的点/空格且大小写不敏感 ⇒ `kb/...` 被判成"存在"(实际塌成父目录 `kb/`)、
  `Cap.md` 能命中 `cap.md` —— 坏链在**本机恒绿**, 只在 Linux CI 红。2026-10-11 一条真坏链
  连过三道本机防线(kb.links 闸门 / test.quick 闸门 / 手工 test.full), 根因就是这个:
  详见 `kb.pit show patching-linux`「路径归一化」条。
- 允许"锚点"后缀(`path.md#sec`)—— 只校验 `path.md` 是否存在。
- **已知死亡的目标面**: 指向 `pitfalls/` 与 `testing/baselines/` 且目标已不存在的相对链接跳过 ——
  前者是 2026-12-04 坑档结构化删掉的 516 md, 后者是基线切片自动裁剪(2026-12-11 计划 26-12-11-1024
  D8, 顶层只留最新 N + attachments 全清)删掉的历史切片; 两者都是不可变 / 冻结正文, 历史引用不改写,
  按已知死亡跳过(同下面历史留档哲学)。现存目标照常校验, 面外坏链照常判红。
- **历史留档例外**: `memory-bank/plans/*.html` · `memory-bank/reports/*.html` 与 `memory-bank/issues/*.html` 不扫(它们冻结在成文那天,
  允许指向早已不存在的旧路径 —— 死链兜底 = grep 文件名 + `git log -- <旧路径>`); `memory-bank/tasks/` 的档案与附件 md 同不扫(历史件正文零改动, 2026-11-08 重构起);
  `memory-bank/testing/baselines/attachments/` 下的归档切片同样不扫 ——
  基线切片是"写完不改"的不可变快照(testing/baseline.md 口径段), R3 体积轮(计划 26-10-31-0534)逐字节
  原样外迁进深一层, 内部相对链接必然整体位移, 不许为过机检改写快照内容。
- **第三方移植语料冻结**(`FROZEN_SKILL_SUBTREES`, 2026-11-29 issue 26-11-28-2317 条 10 扩围引入):
  `.agents/skills/` 与 `.agents/ui-skills/` 下从上游原样移植的语料子树 ——
  `ui-skills/autoclaw-design-capability/审美相关skill/` · `skills/skill-creator/` ·
  `ui-skills/delivery-artifact/references/huashu-design/`。上游文件里的相对链接指向
  上游包自身结构(docs/ · apps/ · 同级 skill 等), 本仓从未存在对应文件; 与上面历史留档同一哲学,
  不改写第三方内容本身、死链不修, 整子树排除出扫描(扫了只会恒红)。上游内容更新时整目录替换,
  排除面前缀不变(2026-12-15 计划 26-12-15-1432: 键改为 `.agents` 之后的分量、带根名,
  `skills` / `ui-skills` 两个根各自成键)。
- 默认扫 `memory-bank/` · `.github/` · `.agents/skills/` · `.agents/ui-skills/`(后三者是规则 / 规程载体,
  同样有相对链接; skills 面是 2026-11-29 条 10 扩围加的 —— 此前 skill 文件坏链改名 / 删件后机检恒绿;
  ui-skills 面是 2026-12-15 计划 26-12-15-1432 D7 加的 —— 搬去 ui-skills 的语料仍受坏链机检);
  `--all` 再加 `docs/` 与根级 md。
"""

from __future__ import annotations

import argparse
import os
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from _common import find_root, load_project_config  # noqa: E402

# markdown 链接: [文本](目标)
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
# 行内代码: 文档里讲"链接怎么写"时会写出 `](target)` 这类字面量, 不当链接看
CODE_RE = re.compile(r"`[^`\n]*`")
# 跳过: 绝对 URL / 邮件 / 纯锚点
SKIP_RE = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|#)")

DEFAULT_SCAN_DIRS = ("memory-bank", ".github", ".agents/skills", ".agents/ui-skills")
DEFAULT_EXTRA_DIRS = ("docs", )


def _load_link_dirs() -> tuple[tuple[str, ...], tuple[str, ...], list[str]]:
    """读 `<skill>/config/project.toml` 的 `[links] scan_dirs / extra_dirs`; 缺失/形态不对 -> 回落默认 + 提示行。"""
    cfg = load_project_config()
    section = cfg.get("links")
    if not isinstance(section, dict):
        return DEFAULT_SCAN_DIRS, DEFAULT_EXTRA_DIRS, ["提示: [links] 缺失/形态不对, 回落内置默认扫描目录"]
    hints: list[str] = []
    out: list[tuple[str, ...]] = []
    for key, default in (("scan_dirs", DEFAULT_SCAN_DIRS), ("extra_dirs", DEFAULT_EXTRA_DIRS)):
        val = section.get(key)
        if isinstance(val, list) and all(isinstance(x, str) for x in val):
            out.append(tuple(val))
        else:
            hints.append(f"提示: [links] {key} 缺失/形态不对, 回落内置默认")
            out.append(default)
    return out[0], out[1], hints


SCAN_DIRS, EXTRA_DIRS, CONFIG_HINTS = _load_link_dirs()
for _hint in CONFIG_HINTS:
    print(_hint, file=sys.stderr)

# 第三方移植语料子树(前缀相对 `.agents/`, 含根名 skills / ui-skills; 冻结清单单点在此): 上游原样移植的语料,
# 其相对链接指向上游包自身结构(docs/ · apps/ · 同级 skill 等), 本仓从未存在对应文件 ——
# 不改写第三方内容本身, 死链不修, 整子树排除出扫描(与 `plans/`/`reports/` 的「历史留档例外」
# 同一哲学)。上游内容更新时整目录替换, 这份前缀清单不变。
# 实测口径(issue 26-11-28-2317 条 10, 2026-11-29): 三子树合计 36 处上游死链。
# 2026-12-15 计划 26-12-15-1432 D14: autoclaw 与 delivery-artifact 迁入 `.agents/ui-skills/`,
# 冻结键随之改带根名(相对 `.agents` 的分量), 不再相对 `skills` 根。
FROZEN_SKILL_SUBTREES: tuple[tuple[str, ...], ...] = (
    ("ui-skills", "autoclaw-design-capability", "审美相关skill"),  # AutoClaw 设计语料: 上游包内互链 29 处
    ("skills", "skill-creator"),  # 上游 skill-creator 包: SKILL.md 引包内 FORMS.md / REFERENCE.md 等 6 处
    ("ui-skills", "delivery-artifact", "references", "huashu-design"),  # 内置设计系统语料: 案例引 ../demos/*.mp4 1 处
)


def _skill_subtree(path: pathlib.Path) -> tuple[str, ...]:
    """`.agents/` 之后的分量(含根名 skills / ui-skills; 不在其下返回空) —— 冻结前缀以此为锚, 与安装深度无关。"""
    parts = path.parts
    if ".agents" not in parts:
        return ()
    i = parts.index(".agents")
    return parts[i + 1:]


def is_frozen(path: pathlib.Path) -> bool:
    """历史留档: 冻结在成文那天, 允许指向旧路径, 不扫 (`plans/` `reports/` 的 HTML 制品 + issue 报告
    + `tasks/` 档案与附件 —— 历史件正文零改动, 死链不修, 扫了只会恒红)。

    另含 `testing/baselines/attachments/` 的归档切片 (R3 体积轮外迁, 逐字节快照不许改写,
    内部相对链接外迁后必然整体位移) —— 同属"冻结在成文那天"的历史留档。

    另含 `.agents/skills/` 与 `.agents/ui-skills/` 下的第三方移植语料子树 (`FROZEN_SKILL_SUBTREES`):
    上游相对链接指向上游包内文件, 本仓从未存在; 不改写第三方内容, 整子树冻结出扫描。
    """
    parts = path.parts
    if path.suffix == ".html" and ("plans" in parts or "reports" in parts or "issues" in parts):
        return True
    if path.suffix == ".md" and "tasks" in parts:
        return True
    if path.parent.name == "attachments" and path.parent.parent.name == "baselines":
        return True
    head = _skill_subtree(path)
    return any(head[:len(prefix)] == prefix for prefix in FROZEN_SKILL_SUBTREES)


def _entries(directory: pathlib.Path, cache: dict[str, frozenset[str]]) -> frozenset[str]:
    """目录里的条目名(**保留原始大小写**); 取不到(不存在 / 无权限)记空集。"""
    key = str(directory)
    if key not in cache:
        try:
            cache[key] = frozenset(os.listdir(directory))
        except OSError:
            cache[key] = frozenset()
    return cache[key]


def _is_literal_name(name: str) -> bool:
    """该组件名能否在 Windows 上"按字面"存在 —— 结尾的点 / 空格会被 Win32 静默剥掉。"""
    return name.rstrip(". ") == name


def link_exists(base: pathlib.Path, rel: str, cache: dict[str, frozenset[str]]) -> bool:
    """相对目标是否存在 —— **组件级精确比对**, 即 Linux / CI 的口径。

    ! 别退回 `(base / rel).exists()`: 实测 Windows 上 `(kb / "...").exists()` 为 `True`
    (Win32 把结尾的点剥掉, 路径塌成 `kb/`), 而 `os.listdir(kb)` 里根本没有 `...` ——
    同一行判据在两套文件系统语义下答案相反, 坏链于是**本机恒绿、只在 Linux CI 红**。
    同族还有大小写不敏感(本机 `cap-counting.MD` 也判存在)。
    另外**探针自己也别用 `resolve()` / `abspath()`** —— 它们同样走 Win32 归一, 会把 `...` 吃掉
    (2026-10-11 写核对脚本时先被骗过一次, 报假绿)。
    """
    cur = base
    for comp in rel.replace("\\", "/").split("/"):
        if comp in ("", "."):
            continue
        if comp == "..":
            cur = cur.parent
            continue
        if not _is_literal_name(comp):
            return False  # Windows 存不出这种名字 ⇒ 该链接在 CI(Linux)上必坏
        if comp not in _entries(cur, cache):
            return False
        cur = cur / comp
    return True


def scan_file(path: pathlib.Path, root: pathlib.Path) -> list[tuple[str, int, str]]:
    """返回 [(文件, 行号, 目标)] 的坏链清单。"""
    broken: list[tuple[str, int, str]] = []
    cache: dict[str, frozenset[str]] = {}
    text = path.read_bytes().decode("utf-8", errors="replace")
    for lineno, line in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        for target in LINK_RE.findall(CODE_RE.sub("", line)):
            if SKIP_RE.match(target):
                continue
            rel = target.split("#", 1)[0]
            if not rel:
                continue
            if not link_exists(path.parent, rel, cache):
                # 2026-12-04 坑档结构化: pitfalls 下 516 md 全删, 冻结档案里的历史链接
                # 按「已知死亡」跳过; 活体引用已改写成 kb.pit show <id>, 不再走链接面。
                if rel.startswith("pitfalls/") or "/pitfalls/" in rel:
                    continue
                # 2026-12-11 基线切片自动裁剪(计划 26-12-11-1024 D8): 历史活体文档里指向
                # testing/baselines/ 旧切片的相对链接, 裁剪后目标已不存在 —— 按「已知死亡」
                # 跳过, 不改写冻结的历史正文(同 pitfalls / 历史留档哲学)。现存切片照常校验。
                if rel.startswith("baselines/") or "/baselines/" in rel:
                    continue
                broken.append((str(path.relative_to(root)), lineno, target))
    return broken


def collect_files(root: pathlib.Path, all_dirs: bool = False) -> list[pathlib.Path]:
    """要扫的文件清单(供 CLI 与 pytest 守卫共用, 保证两条路径同一实现)。"""
    dirs = list(SCAN_DIRS) + (list(EXTRA_DIRS) if all_dirs else [])
    files: list[pathlib.Path] = []
    for d in dirs:
        base = root / d
        if base.is_dir():
            files.extend(p for p in sorted(base.rglob("*.md")) if not is_frozen(p))
    if all_dirs:
        files.extend(p for p in sorted(root.glob("*.md")))
        # docs/ 已由 EXTRA_DIRS 在上面收过一次 (条 6, issue 26-11-29-2032); 此处再 rglob 会成对输出坏链。
    return files


def scan_all(root: pathlib.Path, all_dirs: bool = False) -> list[tuple[str, int, str]]:
    """全量坏链清单: [(相对路径, 行号, 目标)]。守卫直接调它, **不起子进程**。"""
    broken: list[tuple[str, int, str]] = []
    for path in collect_files(root, all_dirs):
        broken.extend(scan_file(path, root))
    return broken


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", help="仓库根 (默认向上找 .git)")
    ap.add_argument("--all", action="store_true", help="连 docs/ 与根级 md 一起扫")
    ap.add_argument("--quiet", action="store_true", help="只打印坏链")
    args = ap.parse_args()

    root = pathlib.Path(args.root).resolve() if args.root else find_root()
    files = collect_files(root, args.all)
    broken = scan_all(root, args.all)

    if not args.quiet:
        print(f"相对链接扫描: {len(files)} 个文件, {len(broken)} 处坏链")
    for rel, lineno, target in broken:
        print(f"  [坏链] {rel}:{lineno}  → {target}")
    return 1 if broken else 0


if __name__ == "__main__":
    raise SystemExit(main())
