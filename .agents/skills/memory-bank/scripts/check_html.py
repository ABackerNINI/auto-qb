#!/usr/bin/env python3
"""HTML 结构守卫: 拦「闭合标签缺 `>` 」这类静默吞正文的坏标签 + v.Nu 规范级巡检。

━━ 背景 (2026-11-01 两起实测事故) ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
手编生成物 HTML 时把闭合标签写成 `</code)` / `</code下` (少 `>`):
    issues/26-11-01-0334-bug-torrent-transfer-duplicate-409.html:113 (s2-s7/footer 全嵌进未闭合
    code, 掉进 200px 左栏) · reports/26-10-14-1110-...html:320 (同型)。
HTML5 容错设计下这是**静默**的: 分词器把 `</code): 目标 …。</p` 连同下一个 `>` 整段吃进一个
非法尾标签, `<code>` 永不闭合, 其后全部内容嵌进它 (浏览器实测 DOM 复核) —— 页面能打开、
无任何报错, 只有排版错乱。规范级证据 (W3C v.Nu 实测): `Stray end tag "code)"` /
`Unclosed element "code"` / `Element "section" not allowed as child of element "code"`。
机检依据 (stdlib html.parser 实测): 坏尾标签以残缺名 `code):` 到达 handle_endtag —— 永不
匹配栈上的 `code`, 与浏览器同款行为, 故进程内解析即可复现病灶, 无需起子进程。

━━ 两层常驻判据 (零依赖, 全库 645 件 <2s) ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
L1 正则 (行级, file:line): 尾标签名后紧跟非空白/`/`/`>` 的字符 —— 直接命中
    `</code)` 与 `</code下` 两种笔误形态。
L2 解析 (stdlib html.parser): start/end 标签名必须匹配 `^[a-zA-Z][a-zA-Z0-9-]*$` ——
    拦任意分隔符形态的残缺标签 (含开标签 `<code)…>`), 与 L1 互为独立第二网。
更广的规范级伤害 (嵌套违规 / 未转义 `<` / 属性烂在标签里) 归 `--vnu` 巡检, 不在此重复造。

━━ v.Nu 巡检 (--vnu, 规范级, 需 java) ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
W3C 官方校验器 v.Nu (vnu.jar, ~32MB, 不进仓库): 落点 `<root>/.tools/vnu.jar` (gitignored),
钉版 `VNU_VERSION` + `VNU_SHA256` (F-23): 校验失败即停, 不跟随 `latest`, 升级走显式改钉。
两种跑法:
    --vnu <files...>   只查给定文件 —— 提交闸门用 `<changed:**/*.html>` 增量 (2026-11-01 起
                       全仓改动 HTML, 不限 memory-bank), 配 `--strict` 有 error 即 rc=1
                       (改谁谁达标, 存量文件不进检查面)。
    --vnu --all        全库巡检 (实测 645 件 ~9s) —— 默认**只报告不拦** (存量 320 条 error
                       属债务, 清理走专门会话), `--strict` 才 rc=1。

WARN: Vue 模板分片不送 v.Nu (2026-11-02): `src/<app>/webui/static/shared/tpl/*.html` 是 Vue
模板片段 (由 boot.js 按 tpl-manifest 聚合成页面), 里面的 `v-if` / `@click` / `:class` 是指令
不是 HTML 属性 —— v.Nu 按 HTML 文档语义校验, 必然逐条报 `Attribute "…" not allowed`。
实测首次提交改分片时 22 条 error 全属此类 (同批 showcase.html 零 error)。故 run_vnu 先按
路径判据摘掉这些分片并在输出里写明 (摘掉要可见, 不静默), 全被摘掉时不下载 jar、不依赖 JDK。
L1+L2 对分片照常跑 —— 结构判据 (闭合标签/标签名) 对模板片段同样成立。

用法 (从仓库根; `<skill-dir>` = memory-bank skill 实际所在目录):
    python <skill-dir>/scripts/check_html.py --check          全库 L1+L2 守卫, 有命中 rc=1
    python <skill-dir>/scripts/check_html.py --check <files...>  只扫给定文件 (闸门 <changed:> 增量形态)
    python <skill-dir>/scripts/check_html.py <files...>       同上 (--check 可省)
    python <skill-dir>/scripts/check_html.py --vnu --strict <files...>   增量规范级 (闸门)
    python <skill-dir>/scripts/check_html.py --vnu --all      全库巡检报告 (kb.html-audit)
    python <skill-dir>/scripts/check_html.py --safety         冒烟探针 (无参是否真动作)
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import find_root, rel_posix, resolve_mb_dir  # noqa: E402

# --------------------------------------------------------------------------- 判据

# L1: 尾标签名后紧跟非法字符 (非标签名字符且非空白 / `/` / `>`)。两个 lookahead 缺一不可:
# 只留后者的会让引擎把 `</title>` 回溯成 `</titl`+`e` 穿过否定前瞻而全库误报 (2026-11-01 首跑实测)。
END_TAG_BAD_RE = re.compile(r"</([A-Za-z][A-Za-z0-9-]*)(?![A-Za-z0-9-])(?![\s/>])")

# L2: 合法标签名 (start 与 end 同判)。残缺名 (如 `code):` / `code下`) 一律判红。
TAG_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9-]*$")

# script/style 内容遮蔽: 分词器在 script data 态不把 `</g,` 当标签 (JS 字面量 `replace(/</g, …)`
# 的存量实况: plans/26-09-25-2043:502, html.parser 同判不报)。L1 在遮蔽后的文本上跑, 位置不变
# (等长替换保行号); L2 走 html.parser 自身的 CDATA 态, 天然无此误报。
CDATA_BLOCK_RE = re.compile(r"(<(script|style)\b[^>]*>).*?(</\2\s*>)", re.DOTALL | re.IGNORECASE)


def mask_cdata(text: str) -> str:
    """把 <script>/<style> 内容替换成等长空白 (保行号); 标签对本身保留。"""
    def _blank(m: re.Match) -> str:
        body = m.group(0)[len(m.group(1)):-len(m.group(3))]
        return m.group(1) + re.sub(r"[^\n]", " ", body) + m.group(3)

    return CDATA_BLOCK_RE.sub(_blank, text)


# v.Nu 钉版单点 (F-23): 实际版本由 SHA-256 钉死, jar 本体不进仓库, 落 gitignored 的 .tools/。
# 上游只维护 `latest` 滚动发布(按版本构造 URL 会 404), 故下载只走官方唯一地址;
# 下载件/本地 jar 哈希不符即停, 绝不静默跟随升级, 升级须显式改钉版本标识与 SHA-256 并重放 jar。
VNU_VERSION = "26.10.12"
VNU_SHA256 = "19f89e204cb881e2d88c5d0cd451df6c1ee8334e7fe626f6694b64a129f6a813"
VNU_URL = "https://github.com/validator/validator/releases/download/latest/vnu.jar"
VNU_DOWNLOAD_TIMEOUT = 30  # 秒; 防止网络挂起拖死提交闸门(F4 波次 3 r1)
VNU_DOWNLOAD_MAX_BYTES = 64 * 1024 * 1024  # 字节; vnu.jar 约 32 MiB, 超限即停防写满 .tools/
TOOLS_DIRNAME = ".tools"


class _TagValidator(HTMLParser):
    """L2: 校验全部 start/end 标签名; 记录 (行, 列, 残缺名)。"""
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.bad: list[tuple[int, str]] = []

    def _check(self, tag: str) -> None:
        if not TAG_NAME_RE.match(tag):
            line, col = self.getpos()
            self.bad.append((line, tag))

    def handle_starttag(self, tag: str, attrs: dict) -> None:
        self._check(tag)

    def handle_startendtag(self, tag: str, attrs: dict) -> None:
        self._check(tag)

    def handle_endtag(self, tag: str) -> None:
        self._check(tag)


def check_text(text: str) -> list[str]:
    """单文件两层判据 → 问题列表 (行内描述, 无路径前缀)。"""
    problems: list[str] = []
    for m in END_TAG_BAD_RE.finditer(mask_cdata(text)):
        line = text.count("\n", 0, m.start()) + 1
        snippet = text[m.start():m.start() + 40].replace("\n", "\\n")
        problems.append(f"行 {line}: 闭合标签缺 '>': {snippet!r}")
    parser = _TagValidator()
    parser.feed(text)
    parser.close()
    for line, tag in parser.bad[:20]:
        problems.append(f"行 {line}: 残缺标签名 {tag!r} (解析器收到, 永不匹配真实元素)")
    return problems


def collect_files(mb: Path, paths: list[Path] | None) -> list[Path]:
    """检查面: 显式文件参数优先 (闸门 `<changed:>` 增量形态); 否则全库 *.html。

    显式清单里非 `.html` / 不存在的一律在脚本内摘掉 (`<changed:>` 会把任何改动都带进来),
    与 timekit 的 `resolve_paths` 同口径 —— 过滤在脚本里做, 不自查 git。
    """
    if paths:
        return sorted(p for p in paths if p.is_file() and p.suffix == ".html")
    return sorted(mb.rglob("*.html"))


# x-template 碎片: 全文件只由 <script type="text/x-template"> 块(夹注释/空白)组成,
# 被前端 fetch 后内联进宿主文档, 自己不是独立 HTML 文档 —— v.Nu 的 document 级规则
# (doctype / title)对它无意义 (2026-11-02 ship.commit 实测: xtpl.html 被误报 2 条)。
# 这类文件仍过 L1+L2 常驻判据 (标签配平面), 此处只豁免 --vnu 的文档级检查。
_XTPL_FRAG_RE = re.compile(
    r"^(?:\s|<!--.*?-->|<script\b[^>]*\btype=[\"']text/x-template[\"'][^>]*>.*?</script>)+$",
    re.S,
)


def is_xtemplate_fragment(path: Path) -> bool:
    try:
        text = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        return False
    return bool(_XTPL_FRAG_RE.fullmatch(text.strip()))


def run_l1l2(files: list[Path], root: Path) -> int:
    """L1+L2 逐文件检查; 命中打印 file:问题 并 rc=1。"""
    bad_total = 0
    for path in files:
        try:
            text = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError as exc:
            print(f"{rel_posix(path, root)}: 非 UTF-8, 跳过结构判据 ({exc})")
            continue
        for problem in check_text(text):
            print(f"{rel_posix(path, root)}:{problem}")
            bad_total += 1
    if bad_total:
        print(f"[红] check_html: {bad_total} 处坏标签 / {len(files)} 个文件 —— 修复形态见模块 docstring")
        return 1
    print(f"[ok] check_html: {len(files)} 个 HTML, L1+L2 零命中")
    return 0


# --------------------------------------------------------------------------- v.Nu 巡检


def sha256_file(path: Path) -> str:
    """流式算文件 SHA-256 (32MB jar 不整块进内存)。"""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_vnu_jar(jar: Path) -> bool:
    """核对 jar 的 SHA-256; 不符打红行并返回 False (不删、不重下载、不静默放过)。"""
    actual = sha256_file(jar)
    if actual == VNU_SHA256:
        return True
    print(
        f"[红] check_html --vnu: {jar} SHA-256 校验失败 —— "
        f"期望 {VNU_SHA256} (钉版 {VNU_VERSION}), 实得 {actual}; 校验失败即停, 不执行 java。"
        "升级须显式改钉 VNU_VERSION / VNU_SHA256 并重新放置 jar。"
    )
    return False


def _download_vnu_jar(tmp: Path) -> bool:
    """带超时与体积上限流式下载 vnu.jar 到 tmp; 失败打红行并返回 False(F4 波次 3 r1)。"""
    try:
        with urllib.request.urlopen(VNU_URL, timeout=VNU_DOWNLOAD_TIMEOUT) as resp:
            with tmp.open("wb") as out:
                total = 0
                while True:
                    chunk = resp.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > VNU_DOWNLOAD_MAX_BYTES:
                        print(
                            f"[红] check_html --vnu: vnu.jar 下载超限 ({total} > {VNU_DOWNLOAD_MAX_BYTES} 字节), "
                            "已中止并丢弃临时文件"
                        )
                        return False
                    out.write(chunk)
    except (OSError, urllib.error.URLError) as exc:
        print(f"[红] check_html --vnu: vnu.jar 下载失败 ({exc}); 请按钉版 {VNU_VERSION} 手工放置或检查网络")
        return False
    return True


def ensure_vnu_jar(root: Path) -> Path | None:
    """vnu.jar 落点 `<root>/.tools/vnu.jar`; 缺失时按官方地址下载并先验钉版 SHA-256。

    失败关闭: 本地 jar 哈希不符 / 下载超时·超限·异常 / 下载件哈希不符一律返回 None (由 run_vnu rc=1),
    绝不执行未校验的 jar, 也绝不静默跟随上游滚动升级。
    """
    jar = root / TOOLS_DIRNAME / "vnu.jar"
    if jar.is_file():
        return jar if verify_vnu_jar(jar) else None
    jar.parent.mkdir(parents=True, exist_ok=True)
    print(f"[..] check_html: vnu.jar 缺失, 下载到 {rel_posix(jar, root)} 并核对钉版 {VNU_VERSION} SHA-256 …")
    fd, tmp_name = tempfile.mkstemp(prefix="vnu-", suffix=".jar", dir=str(jar.parent))
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        if not _download_vnu_jar(tmp):
            return None
        if not verify_vnu_jar(tmp):
            return None
        os.replace(tmp, jar)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    print(f"[ok] check_html: vnu.jar 就绪 ({jar.stat().st_size} 字节, SHA-256 {VNU_SHA256})")
    return jar


# Vue 模板分片的家 (单点 = tpl-manifest 的目录约定): 这些 .html 是模板**片段**, 由 boot.js
# 按清单聚合成页面再注入。v-if / @click / :prop 是 Vue 指令而非 HTML 属性, v.Nu 必报
# `Attribute "…" not allowed` —— 那是范畴错误, 不是缺陷 (2026-11-02 首次提交改分片实测
# 22 条, 同批 showcase.html 零 error)。判据只认路径: 兜底成"内容含 v- 就跳过"会把真正
# 写坏属性名的页面一起放过, 得不偿失。
VUE_TPL_SEGMENTS = ("shared", "tpl")


def is_vue_template_fragment(path: Path, root: Path) -> bool:
    """该文件是否为 `shared/tpl/` 下的 Vue 模板分片 (v.Nu 不适用)。"""
    try:
        parts = path.resolve().relative_to(root.resolve()).parts
    except (ValueError, OSError):
        return False
    n = len(VUE_TPL_SEGMENTS)
    return any(tuple(parts[i:i + n]) == VUE_TPL_SEGMENTS for i in range(len(parts) - n + 1))


# WebUI 皮肤壳: `static/<皮肤>/index.html` 里的 `<div id="app">` 是 Vue 根模板(内联),
# `v-if` / `v-else` / `@click` / `:prop` / `v-cloak` 同样是模板语法而非 HTML 属性 ——
# 与 tpl 分片同属范畴错误 (R4 拆分 shared 静态件时首次改到壳文件, v.Nu 报 44 条全为此类,
# 同批 fx/showcase.html 零 error)。判据只认路径, 不放行"内容含 v- 就跳过"。
WEBUI_SKIN_SHELLS = ("atlas", "console", "flux", "prism")


def is_webui_skin_shell(path: Path, root: Path) -> bool:
    """该文件是否为 WebUI 皮肤壳 `webui/static/<皮肤>/index.html`。"""
    try:
        parts = path.resolve().relative_to(root.resolve()).parts
    except (ValueError, OSError):
        return False
    return (
        len(parts) >= 4 and parts[-1] == "index.html" and parts[-3] == "static" and parts[-4] == "webui" and
        parts[-2] in WEBUI_SKIN_SHELLS
    )


# 逐字镜像测试夹具: `tests/unit/fixtures/` 下是刻意残缺的站点页面 (解析器回归输入),
# doctype / title / 标签嵌套等 document 级规则对夹具无意义, 改内容即破坏用例语义 ——
# 与 tpl 分片/皮肤壳同属范畴错误 (2026-11-26 tests 整树迁 unit 后 rename 使这批存量
# 夹具首次进 `<changed:**/*.html>` 增量面而暴露)。判据只认路径, L1+L2 常驻判据照常跑。
FIXTURE_ROOT = ("tests", "unit", "fixtures")


def is_test_fixture(path: Path, root: Path) -> bool:
    """该文件是否为 `tests/unit/fixtures/` 下的逐字镜像夹具 (v.Nu document 级不适用)。"""
    try:
        parts = path.resolve().relative_to(root.resolve()).parts
    except (ValueError, OSError):
        return False
    return tuple(parts[:3]) == FIXTURE_ROOT


# 只有这些 meta 行被改动时, 正文逐字未动 —— v.Nu 的 document 级 error 与本次改动无关。
# 时间戳改名会同时改 doc-added/doc-updated (补分) 与 doc-refs (改名后的路径), 均在此列。
# doc-see 是相关引用声明 (S1 协议), 只改它同样不动正文, 一并豁免。
_META_ONLY_LINE_RE = re.compile(
    r'^\s*<meta\s+name="(?:doc-added|doc-updated|doc-refs|doc-see)"\s+content="[^"]*"\s*>\s*$'
)
# 正文中嵌入的 KB 路径也会随改名平移 (<a href>, 认领链文字等)。把日期戳与时刻
# 归一后比较, 相同即属纯路径平移, 不算正文实质改动 —— v.Nu 的 error 与它无关。
# 新旧两侧都要抹平: 旧名 `YY-MM-DD-<slug>` / 新名 `YY-MM-DD-HHMM-<slug>`。
# 单个正则交替匹配, 且按「长在前」优先, 否则短的先吃掉前半段留下 HHMM 残片。
_STAMP_IN_PATH_RE = re.compile(r"\d{2}-\d{2}-\d{2}-\d{4}-|\d{2}-\d{2}-\d{2}-")
_ISO_TIME_RE = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}")


def _normalize_path_only(line: str) -> str:
    line = _STAMP_IN_PATH_RE.sub("", line)
    return _ISO_TIME_RE.sub(lambda m: m.group(0)[:10], line)


def _meta_only_changes(files: list[Path], root: Path) -> set[Path]:
    """本次改动里「只有 meta 行变化、正文逐字未动」的文件集合。

    2026-12-03 全库时间戳改名适配: 490 件改名把大量存量 HTML 首次带进
    `<changed:**/*.html>` 增量面。实测这些 HTML 的 diff 只改 doc-refs/content 路径
    (或 doc-added/doc-updated 补分), 正文一字未动, v.Nu 报的 error 在 HEAD 原路径上
    逐字相同 —— 闸门注释写的「未触动的存量 error 不进闸门」正是此意。
    判据: 一次 `git diff --unified=0 HEAD -- <files>` 拿全部 +/- 行, 每个文件所有
    改动行都匹配 `_META_ONLY_LINE_RE` 才豁免; 正文有任何增删都照常进 v.Nu。
    失败关闭: git 读不到 / 文件名解析不出 => 不豁免, 留在检查面。
    """
    if not files:
        return set()
    rels: dict[str, Path] = {}
    for path in files:
        try:
            rels[path.resolve().relative_to(root.resolve()).as_posix()] = path
        except ValueError:
            continue
    if not rels:
        return set()
    # 合流复跑两轮共用同一基线: commit.py 把提交前 HEAD 钉在 COMMIT_FLOW_GATE_BASE,
    # 否则第二轮 HEAD 已含本批提交, diff 为空 => 豁免集合空 => 存量 error 全量复红。
    # 只认 40 位 hex 提交哈希: 非法值(尤其 `-` 开头)不得进 git argv 当选项, 一律回落 HEAD。
    base = os.environ.get("COMMIT_FLOW_GATE_BASE", "").strip()
    if not re.fullmatch(r"[0-9a-f]{40}", base):
        base = "HEAD"
    try:
        proc = subprocess.run(
            ["git", "-c", "core.quotepath=off", "diff", "--unified=0", base, "--", *sorted(rels)],
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError):
        return set()
    if proc.returncode != 0:
        return set()
    added: dict[str, list[str]] = {}
    removed: dict[str, list[str]] = {}
    current: str | None = None
    for line in proc.stdout.splitlines():
        if line.startswith("+++ b/"):
            current = line[6:].strip()
            if current not in rels:
                current = None
            continue
        if current is None:
            continue
        if line.startswith("+") and not line.startswith("+++"):
            added.setdefault(current, []).append(line[1:])
        elif line.startswith("-") and not line.startswith("---"):
            removed.setdefault(current, []).append(line[1:])
    safe: set[str] = set()
    for rel in set(added) | set(removed):
        new_lines = added.get(rel, [])
        old_lines = removed.get(rel, [])
        if not new_lines or not old_lines or len(new_lines) != len(old_lines):
            continue  # 纯增删行(非配对替换) => 正文实质变化, 不豁免
        ok = True
        for old, new in zip(old_lines, new_lines):
            if _META_ONLY_LINE_RE.match(old) and _META_ONLY_LINE_RE.match(new):
                continue
            # 正文行: 只有日期戳/时刻归一后逐字相同才算纯平移
            if _normalize_path_only(old) != _normalize_path_only(new):
                ok = False
                break
        if ok:
            safe.add(rel)
    return {rels[rel] for rel in safe}


def _gate_base() -> str:
    """提交闸门钉的提交前 HEAD(COMMIT_FLOW_GATE_BASE); 非法值(尤其 `-` 开头)回落 HEAD。

    与 _meta_only_changes 同一口径: 只认 40 位 hex 提交哈希, 防非法值进 git argv 当选项。
    """
    base = os.environ.get("COMMIT_FLOW_GATE_BASE", "").strip()
    return base if re.fullmatch(r"[0-9a-f]{40}", base) else "HEAD"


def parse_r100_renamed_paths(name_status_text: str) -> set[str]:
    """解析 `git diff -M --name-status` 文本, 返回其中 R100 纯重命名的【新路径】集合(posix)。

    纯函数: 只做字符串解析, 不碰 git / 文件系统, 便于单测。name-status 每行形如
    `R100<TAB>old/path<TAB>new/path`(重命名/复制类状态带两列路径, 新路径在末列); 只认状态码
    首字母 R 且相似度恰好 100 —— R100 表示 git 判定新旧 blob 逐字相同(内容零变化、仅路径平移),
    这类 HTML 在 HEAD 旧路径上的 v.Nu error 与新路径逐字相同, 增量闸门「改谁谁达标, 未触动的
    存量 error 不进闸门」不涵盖纯搬家; R0xx(带修改的重命名)与 A/M/D 等单路径状态内容确有变化,
    一律不入选、照常全查。空输入返回空集。
    """
    excluded: set[str] = set()
    for raw_line in name_status_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        fields = line.split("\t") if "\t" in line else line.split()
        status = fields[0].strip() if fields else ""
        if len(status) == 4 and status[0] == "R" and status[1:] == "100":
            new_path = fields[-1].strip()
            if new_path:
                excluded.add(new_path)
    return excluded


def _r100_renamed_new_paths(files: list[Path], root: Path, base: str) -> set[Path]:
    """从本次待验文件里挑出 R100 纯重命名的新路径(内容零变化), 供 v.Nu 增量面排除。

    为什么要隔离临时索引: 提交闸门在 ship.commit 暂存【之前】跑(commit.py 步骤 1 注释
    「闸门在暂存前」); 提交前按流程 `git restore --staged .` 清空索引后, 新路径在工作区是
    未跟踪文件, 普通 `git diff -M --name-status <base>` 只列得出旧路径的 D、看不到未跟踪的
    新侧, 无法配对 R100。这里把 GIT_INDEX_FILE 重定向到临时索引: read-tree base 后 add -A
    把工作区变更装进【临时索引】(不写真实 .git/index), 再 `diff --cached -M --name-status base`
    取真实 R100 对。失败关闭: 任何 git 异常/超时/非零退出都返回空集(不豁免, 留在检查面),
    与 _meta_only_changes 同口径。
    """
    if not files:
        return set()
    root_resolved = root.resolve()
    rels: dict[str, Path] = {}
    for path in files:
        try:
            rel = path.resolve().relative_to(root_resolved).as_posix()
        except ValueError:
            continue
        rels[rel] = path
    if not rels:
        return set()
    fd, tmp_index = tempfile.mkstemp(prefix="gitidx-r100-")
    os.close(fd)
    try:
        os.unlink(tmp_index)  # 让 git read-tree 自建索引文件
    except OSError:
        pass
    env = dict(os.environ)
    env["GIT_INDEX_FILE"] = tmp_index
    try:
        for argv in (
            ["git", "read-tree", base],
            ["git", "add", "-A"],
        ):
            proc = subprocess.run(
                argv,
                cwd=str(root),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
            )
            if proc.returncode != 0:
                return set()
        proc = subprocess.run(
            ["git", "-c", "core.quotepath=off", "diff", "--cached", "-M", "--name-status", base],
            cwd=str(root),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        if proc.returncode != 0:
            return set()
        renamed_rels = parse_r100_renamed_paths(proc.stdout)
    except (OSError, subprocess.SubprocessError):
        return set()
    finally:
        try:
            os.unlink(tmp_index)
        except OSError:
            pass
    return {rels[rel] for rel in renamed_rels if rel in rels}


def run_vnu(files: list[Path], root: Path, strict: bool, java: str, *, skip_meta_only: bool = False) -> int:
    """跑 v.Nu; 输出归一为 `仓库相对路径:行: error: 文案`; --strict 有 error 即 rc=1。"""
    if not files:
        print("[ok] check_html --vnu: 本次无 HTML 改动, 跳过")
        return 0
    meta_only = _meta_only_changes(files, root) if skip_meta_only else set()
    if meta_only:
        files = [p for p in files if p not in meta_only]
        print(
            f"[--] check_html --vnu: 跳过 {len(meta_only)} 个「仅 meta 行改动」HTML "
            "(diff 只有 doc-refs/doc-see/doc-added/doc-updated, 正文逐字未动; 存量 error 不重新判): " +
            ", ".join(rel_posix(p, root) for p in sorted(meta_only, key=lambda p: rel_posix(p, root))[:8]) +
            (" ..." if len(meta_only) > 8 else "")
        )
        if not files:
            print("[ok] check_html --vnu: 本次改动全是 meta 行, 正文零变化, 无需 v.Nu")
            return 0
    fragments = [p for p in files if is_xtemplate_fragment(p)]
    if fragments:
        files = [p for p in files if p not in fragments]
        print(
            f"[ok] check_html --vnu: 跳过 {len(fragments)} 个 x-template 碎片 (非独立文档, 仍过 L1+L2): " +
            ", ".join(rel_posix(p, root) for p in fragments)
        )
        if not files:
            return 0
    skipped = [
        p
        for p in files if is_vue_template_fragment(p, root) or is_webui_skin_shell(p, root) or is_test_fixture(p, root)
    ]
    if skipped:
        files = [p for p in files if p not in skipped]
        print(
            "[--] check_html --vnu: 跳过 Vue 承载面 / 逐字镜像夹具 (tpl 分片 / 皮肤壳内联根模板 / "
            "tests/unit/fixtures 残缺页面; v.Nu document 级不适用): " + ", ".join(rel_posix(p, root) for p in skipped)
        )
        if not files:
            print("[ok] check_html --vnu: 本次改动全是 Vue 承载面, 无需 v.Nu")
            return 0
    # R100 纯重命名(内容逐字未变)的新路径不进 v.Nu: 存量 error 在旧路径逐字相同, 增量闸门
    # 「改谁谁达标」不涵盖纯搬家。仅增量开关(--skip-meta-only, 即提交闸门)启用; 默认关闭,
    # 全库 --all 与手工 --vnu 不静默豁免。判定见 _r100_renamed_new_paths / parse_r100_renamed_paths。
    if skip_meta_only:
        renamed = _r100_renamed_new_paths(files, root, _gate_base())
        if renamed:
            files = [p for p in files if p not in renamed]
            print(
                f"[--] check_html --vnu: 跳过 {len(renamed)} 个 R100 纯重命名 HTML "
                "(git 判定内容逐字未变, 存量 error 不重新判): " +
                ", ".join(rel_posix(p, root) for p in sorted(renamed, key=lambda p: rel_posix(p, root))[:8]) +
                (" ..." if len(renamed) > 8 else "")
            )
            if not files:
                print("[ok] check_html --vnu: 本次改动全是 R100 纯重命名, 无需 v.Nu")
                return 0
    jar = ensure_vnu_jar(root)
    if jar is None:
        return 1
    cmd = [java, "-jar", str(jar), "--asciiquotes", "--errors-only", "--exit-zero-always", *[str(p) for p in files]]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    except FileNotFoundError:
        print(f"[红] check_html --vnu: java 不可用 ({java!r} 未找到) —— 装 JDK 后重跑, 或只依赖 L1+L2 常驻判据")
        return 1
    errors = [ln for ln in (proc.stdout + proc.stderr).splitlines() if ": error:" in ln]
    for ln in errors:
        print(ln.replace("file:/", "").replace(f"file:{root.as_posix()}/", ""))
    if not errors:
        print(f"[ok] check_html --vnu: {len(files)} 个文件, 零 error")
        return 0
    print(
        f"[{'红' if strict else '债'}] check_html --vnu: {len(errors)} 条 error / {len(files)} 个文件" +
        ("" if strict else " —— 巡检报告, 不拦; 清理走专门会话")
    )
    return 1 if strict else 0


# --------------------------------------------------------------------------- CLI


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    root = find_root()
    mb = resolve_mb_dir(root)

    if "--safety" in args:
        print("read-only: 纯校验不写文件 (--vnu 首跑按钉版校验/下载 vnu.jar 到 gitignored 的 .tools/, SHA-256 不符即停)")
        return 0

    # 提交闸门冒烟探针 (<each:|--with-safety>) 会逐脚本跑 --help: 必须友好退出 rc=0,
    # 陌生参数 rc=2 会让整个提交闸门红 (2026-11-01 首次 ship.commit 实测)。
    if "--help" in args or "-h" in args:
        print(__doc__.splitlines()[0].strip("\""))
        print(
            "用法: check_html.py --check | <files...> | "
            "--vnu [--all|--strict] [--skip-meta-only] <files...> | --safety"
        )
        return 0

    vnu = "--vnu" in args
    strict = "--strict" in args
    check_all = "--check" in args or "--all" in args
    # 全库改名批专用: 跳过「只改 doc-refs/doc-see/doc-added/doc-updated meta 行」的 HTML。
    # 默认关闭 —— 脚本自身/单测行为不变, 只有提交闸门显式开启时才走 git diff 判据
    # (git 子进程在测试期会被 sidefx 台账判越界, 故不能默认跑)。
    skip_meta_only = "--skip-meta-only" in args
    paths = [p if p.is_absolute() else root / p for p in (Path(a) for a in args if not a.startswith("--"))]

    if vnu:
        files = sorted(mb.rglob("*.html")) if "--all" in args else paths
        return run_vnu(files, root, strict, "java", skip_meta_only=skip_meta_only)
    if check_all or paths:
        # `--check` 与显式 paths 共存 (2026-11-09 计划 §04 S2): 带 paths 只扫这些 (闸门增量形态),
        # 无参仍全量 —— 与 timekit 的 `--files` 同一「paths or None」收窄口径。
        return run_l1l2(collect_files(mb, paths or None), root)
    print("用法: check_html.py --check | <files...> | --vnu [--all|--strict] <files...> | --safety")
    return 2


if __name__ == "__main__":
    sys.exit(main())
