"""共享的「可评内容」过滤判定、锚点、逐笔行数实算与批次基哈希 —— 提交闸门与 review.pack 单点同源。

从 check_review_trace.py 抽出(计划 26-11-08-1240 §03 3.3): 「哪些路径计入可评内容」的判定
(记账类/生成物排除)原先内联在闸门脚本里, 而基哈希(下述)需要**同一套排除面** —— "末轮评审后
补写记账类/生成物不影响哈希(不误红)"与"记账类/生成物不计行"必须由同一份实现保证, 两处各自
演化就会出现行数实算与哈希口径分叉。

2026-11-11 再收编锚点与逐笔行数实算(anchor_commit / numstat_batch / untracked_batch,
原在闸门脚本): pack 的评审规模原先走树差 shortstat + 全量 untracked, 与闸门逐笔实算两套
口径 —— 记账类/未跟踪二进制在 pack 侧虚增(实测同一工作树 pack 报 9 行、闸门实算 1 行;
60k 行未跟踪 blob 被 pack 报 60009 行推上分面档), 多笔提交/合并拓扑下树差 ≠ 逐笔和。收编后
pack 的评审规模/分档与 trailer `<N> 行`(闸门实算)恒同源。

## 可评路径判定(_counted)
- 记账类: 结构由 check_doc_templates / check_status_drift / gen_active_recent 三道守卫管,
  它们的内容不进评审面(否则每笔收尾都会被自己的记账逼出一轮评审); 前缀清单单点在
  lane.toml [review].bookkeeping_prefixes(2c 收进包配置, 代码零项目路径);
- legacy-review4/ 整目录是 R4 存量评审的 findings/manifest/路线小结 = 被评代码的产物(0441 落点
  3/D3), 与 review.lane -- verify 的「树净仅该目录内允许落盘」同源; reports/attachments/ 其余件
  仍是事实性文档, 照旧计行;
- 生成物: 2b/2c 删除生成物清单死管线后仅保留 `_index*.md` 通用兜底(与提交闸门同口径),
  不扩大成全豁免。

## 安全敏感面(sensitive_batch, 计划 26-12-13-1355 D11)
路径词 / 新增行关键词 / 未跟踪文件全文三路输入都只对「代码或配置」路径生效(is_code_or_config: 扩展名
清单 + 目录排除写死在本模块)。扫描单点 sensitive_batch: review.pack 预警面、提交闸门「不论行数必须评」面、
review.dispatch 派遣单共用同一个函数; 路径词表只在本模块定义一处(闸门原持同值抄本, 现改 import)。

## 修复后的去向(resolve_after_fix, 计划 26-12-13-1355 D6)
修复循环封顶两轮的判定单点: 纯函数、不读盘, 输入是别处取好的事实(已收轮数 / 累计修复行数 / 最新一轮是否
修了 blocker / 上限), 输出去向与原因。pack 的去向行(review_snapshot.selfcheck_line)与提交闸门的
`· 自查` 判据同引这一处口径: 首轮后可自查闭合或复评一轮, 复评后直接收批, 又修 blocker 才再核一轮。

## 基哈希(batch_base_hash)
对「anchor -> 工作树」的**过滤后 diff** 构造确定性规范文本再取 sha256 前 12 个 hex 字符:
  已跟踪部分 = `git diff <anchor> -- <可评变更路径>` 的原文输出(--no-renames, 与闸门行数实算
              的删+增口径一致; 可评变更路径来自同参数 name-only 再过 _counted, pathspec 逐个加
              :(literal) 前缀防文件名里的通配字符被 glob 误匹配; 路径多时按字符预算分块多次跑
              再拼接 —— Windows 命令行 32767 字符上限, 块划分由路径序列决定, 拼接序确定);
  未跟踪可评文件 = 按 path 排序, 每文件 `path\n<完整内容>`(原文字节, 不可读按空内容);
  整体拼接 = 已跟踪 hunks(按 git 输出序) + 未跟踪文件(排序后), 对字节串取 sha256。
git 配置面双层钉死, 输出不随机器配置漂移(评审二轮 major 补强): env 层把 system 与 global 配置
整体掐断(_isolated_git_env: GIT_CONFIG_NOSYSTEM=1 / GIT_CONFIG_GLOBAL=<空设备> / GIT_CONFIG_COUNT=0,
后者同时压掉调用方进程继承的 GIT_CONFIG_KEY_N/VALUE_N 注入面); repo 层(.git/config)没有总开关,
由各调用的 -c 逐键压过(_DIFF_PINS: quotepath / noprefix / mnemonicPrefix / algorithm /
indentHeuristic / interHunkContext / suppressBlankEmpty / orderFile / attributesFile /
bigFileThreshold, 未跟踪清单另钉 excludesFile), 输出整形再加 --no-color / --unified=3 /
--src-prefix=a/ / --dst-prefix=b/ / --no-renames / --no-ext-diff / --no-textconv /
--ignore-cr-at-eol(行尾 CR 噪音不算可评改动 —— env 隔离把 core.autocrlf 掐成默认后 CRLF
工作树对 LF blob 会被误报整文件改动, 与 .gitattributes「行尾统一 LF」口径相反)。
固有残留面: .git/info/attributes 与 .git/info/exclude 是 clone 本地文件, git 没有配置开关可掐
—— 同 clone 内恒一致, 跨 clone 一致性由同版本 git + 同内容保证; 树内 .gitattributes/.gitignore
本身是被评内容(树附着), 不属配置漂移面。硬性质: 同一树重复调用同值(repo 配置覆写在场时也一样,
有回归测试钉住); 只改一个可评行/文件必变值; 记账类/生成物变更不影响。
"""

from __future__ import annotations

import codecs
import fnmatch
import hashlib
import os
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable, Iterable
from pathlib import Path

# 记账类: 结构由 check_doc_templates / check_status_drift / gen_active_recent 三道守卫管,
# 它们的内容不进评审面(否则每笔收尾都会被自己的记账逼出一轮评审)。
# legacy-review4/ 整目录是 R4 存量评审的 findings/manifest/路线小结 = 被评代码的产物(0441 落点 3/D3),
# 与 review.lane -- verify 的「树净仅该目录内允许落盘」同源; reports/attachments/ 其余件仍是事实性文档, 照旧计行。
# real-baselines/ 真机复验切片与 baselines/ 同款记账(数字誊写 + 三态记账), 照旧计行只会给评审面加噪声
# (26-11-21-0639); 2c 起前缀副本单点在 lane.toml [review].bookkeeping_prefixes, 与提交闸门
# bookkeeping_prefixes 同口径, 代码不再持有项目路径字面量(计划 26-12-28-0236)。
# 修复循环增量快照缓存目录(review_snapshot.py): clone 本地机械缓存, 它自己的写入永不计入评审内容
# —— 否则每轮 pack 写一条快照就把「下一轮增量」污染成非零(计划 26-11-29-0135)。
SNAPSHOT_CACHE_PREFIX = ".review-cache/"

# 包配置单点(2c): lane.toml 与本模块同在包根下, 与 review_lane.LANE_CONFIG 同址;
# 允许的跨包依赖在 [review] 显式声明(计划 §07 R-5), 缺失/坏 TOML 引导性报错, 不静默降级。
LANE_CONFIG = Path(__file__).resolve().parent.parent / "lane.toml"


def _load_review_cfg(path: Path = LANE_CONFIG) -> dict:
    """读 lane.toml [review] 节; 缺文件/坏 TOML/缺节直接报引导性错(fail-closed)。"""
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise RuntimeError(f"[FAIL] lane 配置读取失败: {path} ({exc}) —— TOML 语法自检见 lane.toml 头注") from exc
    cfg = raw.get("review")
    if not isinstance(cfg, dict):
        raise RuntimeError(f"[FAIL] lane 配置缺 [review] 节: {path}")
    return cfg


REVIEW_CFG = _load_review_cfg()
BOOKKEEPING_PREFIXES = (SNAPSHOT_CACHE_PREFIX, ) + tuple(REVIEW_CFG.get("bookkeeping_prefixes") or ())


def gate_rules(root: Path, *, quiet: bool = False) -> tuple[list[str], list[str]]:
    """红线/警告清单与提交闸门同源; 配置路径读 lane.toml [review].gate_config(代码无项目路径)。

    读不到或解析失败给可见警告(quiet=True 时静默)并降级为空, 不静默当作全通过。
    """
    rel = str(REVIEW_CFG.get("gate_config") or "")
    if not rel:
        if not quiet:
            print("[warn] [review].gate_config 未配置, 红线预警不可用(提交闸门不受影响)")
        return [], []
    path = root / rel
    if not path.is_file():
        if not quiet:
            print(f"[warn] 读不到 {rel}, 红线预警不可用(提交闸门不受影响)")
        return [], []
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        if not quiet:
            print(f"[warn] {rel} 解析失败({exc}), 红线预警不可用(提交闸门不受影响)")
        return [], []
    return list(data.get("red_lines", [])), list(data.get("warn_lines", []))


# 安全敏感面(计划 26-12-13-1355 D11): 路径标记词 / 新增行关键词 / 未跟踪文件全文三路输入, 只对「代码或
# 配置」路径生效; 扫描单点 sensitive_batch, review.pack 预警面、提交闸门「不论行数必须评」面、review.dispatch
# 派遣单共用。路径词表只在这里定义(闸门原持同值抄本, 2026-12-13 起改 import); 大小写不敏感、子串语义。
# `state` 已去掉(用户拍板): 主线近 500 笔里只因它判敏感的约 3 个百分点; 代价是 core/state.py 这类真代码
# 不再判敏感。新增行关键词词表不动。
SENSITIVE_LINE_RE = re.compile(r"(?i)(password|passwd|secret|token|credential|api[_-]?key)")
SENSITIVE_PATH_MARKERS = ("credential", "auth", "token", "secret", "password")

# 「代码或配置」路径清单(扩展名写死, 小写比较): 按已跟踪文件的扩展名分布定(git ls-files, 2026-12-13:
# html / md / yaml / py / json / js / mjs / css / hpp / toml / yml / jsx / ts / sh / cmd), 今天为零的常见代码
# 与配置扩展名一并列入 —— 新增一类源码时不至于静默漏扫。md / txt / 图片不进敏感面。
# 目录排除: 文档与记账、docs/ 等前缀来自 lane.toml [review].non_code_prefixes, 加上通用缓存前缀
# .review-cache/, 整目录不算代码或配置, 不看扩展名。tests/ 不设特例: 夹具数据按扩展名算配置(实测 498 笔里只多命中 1 笔, 不值一条子树
# 特例; 方向也安全 —— 夹具里带凭据样内容时多一个评审者看一眼)。
# 命中率实测(主线最近 498 笔单亲提交, 按提交自己的改动近似): 旧规则 172 笔(35%) -> 新规则 88 笔(18%)。
CODE_EXTENSIONS = frozenset(
    "py pyi js mjs cjs jsx ts tsx vue css scss less html htm "
    "sh bash zsh ps1 psm1 bat cmd sql c h cpp cc cxx hpp hh "
    "rs go java kt swift m cs rb php lua r".split()
)
CONFIG_EXTENSIONS = frozenset(
    "toml yml yaml json ini cfg conf env xml properties plist npmrc pypirc netrc "
    "editorconfig gitignore gitattributes dockerignore".split()
)
# 密钥库/数据库类扩展名(2026-12-13 评审交回 major 补): 这是凭据的实体存放处, 多为二进制 ->
# numstat/untracked 实算恒 0 行。旧清单没有它们, 路径带 credential/token/auth 词也判不敏感,
# 单独成批时闸门走 0 行静默窗无 trailer 放行。进 is_code_or_config 后路径词这一路必抓到。
SECRET_STORE_EXTENSIONS = frozenset("pem key p12 pfx jks keystore kdbx db sqlite".split())
# 图片/媒体扩展名(路径词路由的排除面): auth-logo.png / token-demo.mp4 这类是素材不是凭据。
# 扩展名不在代码/配置(含密钥库)清单里, 但路径带标记词 —— 不能只因文件名就把它们判敏感。
# 2026-12-13 评审交回 minor 收窄: 只留真图片/音视频/字体素材; pdf/doc/xls/ppt/zip/gz 等文档归档
# 不是素材 —— passwords.xlsx / credentials.pdf / secrets.zip 这类带标记词的 0 行文件必须走路径词命中,
# 留在排除面里会走 0 行静默窗无 trailer 放行。NON_CODE_PREFIXES 排除不变。
MEDIA_EXTENSIONS = frozenset(
    "png jpg jpeg gif bmp svg ico webp tif tiff avif heic "
    "mp3 wav ogg flac aac m4a mp4 avi mov mkv webm wmv flv mpeg mpg "
    "ttf otf woff woff2 eot".split()
)
# 专用密钥库扩展名(2026-12-13 评审交回 minor): server.kdbx / vault.p12 这类几乎只用来放凭据,
# 路径没有标记词也直接命中(行号 0)。通用的 db/sqlite/key 刻意不纳入 —— data.db / cache.sqlite
# 太常见, 纳入会把 D11 收窄的命中率顶回去; 这几类仍靠路径带标记词命中(credentials.db 照抓)。
KEYSTORE_ONLY_EXTENSIONS = frozenset("pem p12 pfx jks keystore kdbx".split())
# 按文件名识别(小写, 可带 .<后缀>): Dockerfile / Makefile / CMakeLists.txt 与 .env 系
_FILENAME_MARKS = ("dockerfile", "makefile", "cmakelists.txt", ".env")
NON_CODE_PREFIXES = (SNAPSHOT_CACHE_PREFIX, ) + tuple(REVIEW_CFG.get("non_code_prefixes") or ())
SENSITIVE_SCAN_BYTE_LIMIT = 8 * 1024 * 1024  # 未跟踪文件全文扫描的单文件上限: 超出只扫前段, 不整块进内存
SCAN_CHUNK_BYTES = 64 * 1024  # 全文扫描的读块大小: 先按首块判编码, 再对解码文本切行(F-16)
_HUNK_HEAD_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")

# 单批评审建议上限(行): 依据是产出密度实验(发现数 ≈ 派发次数 × 5.6, 与批次大小无关; 切细发现多但每次
# 派发有成本) —— reports/26-11-06-0723-report-review-capacity-experiment.html。超限不拆批(计划
# 26-12-13-1355 D3), 只决定派几个评审者; pack 的分档提示与提交闸门的 `· 派发 <K>` 判据同引这一个值。
TIER_LINE_LIMIT = 400

# pathspec 一律加 :(literal) 前缀(评审二轮 nit): 裸字符串按 git glob 语义解释, 文件名里的
# [ ] * ? 会被当通配符误匹配别的路径 —— 分块下被误匹配路径的 diff 段会跨块重复吐出; literal
# 让匹配逐字精确, 跨 git 版本一致。前缀长度计入分块预算。
PATHSPEC_PREFIX = ":(literal)"

# 分块跑 git diff 的路径字符预算: Windows CreateProcess 整条命令行上限 32767 字符, 留一半余量
# 给 git 前缀参数与 :(literal) 前缀; pathspec 按 argv 逐个传(subprocess 不经 shell), 超预算才
# 分块, 少见路径数单块跑完。
PATHSPEC_CHAR_BUDGET = 16000

# diff 类调用的 repo 配置钉子(评审二轮 major): -c 逐键压过 .git/config(repo 层没有总开关);
# system/global 两层已由 _git_bytes 的 env 掐断。漏钉任何一颗, 同树哈希都会随 repo 配置漂移
# (回归测试: BatchBaseHashTest.test_hash_stable_under_config_overrides)。orderFile / attributesFile
# 钉到空设备而不是空值 —— 空值会被 git 拒收("failed to read orderfile")或回退默认查找路径,
# 空设备可读且无条目 = 保持默认行为; attributesFile 只掐 repo 配置注入的属性文件(树内
# .gitattributes 优先级更高且属被评内容, 不受影响)。bigFileThreshold 钉固定大值 2048m(上游默认
# 512m 的上限加倍): repo 配置调低会把超过阈值的文本文件 diff 压成 "Binary files ... differ" 一行。
# 固有残留面: .git/info/attributes 与 .git/info/exclude 是 clone 本地文件, git 没有配置开关可掐
# —— 口径: 同 clone 内恒一致; 跨 clone 一致性由同版本 git + 同内容(树内 .gitattributes/.gitignore
# 本身是被评内容, 树附着)保证。
_DIFF_PINS = (
    "-c",
    "core.quotepath=off",
    "-c",
    "diff.noprefix=false",
    "-c",
    "diff.mnemonicPrefix=false",
    "-c",
    "diff.algorithm=myers",
    "-c",
    "diff.indentHeuristic=true",
    "-c",
    "diff.interHunkContext=0",
    "-c",
    "diff.suppressBlankEmpty=false",
    "-c",
    "diff.orderFile=" + os.devnull,
    "-c",
    "core.attributesFile=" + os.devnull,
    "-c",
    "core.bigFileThreshold=2048m",
)

# 单次 git 子进程的墙上时钟上限(秒): 2026-12-13 评审交回 minor —— added_lines 的 diff 没有超时,
# 外部驱动/损坏仓库可把闸门与 pack 挂死。_git_bytes(哈希面与 added_lines 共用)统一钉这个上限;
# 超时按环境错误 rc=2 退出(fail-closed, 不静默当空 diff)。120s 远大于任何正常 diff, 只兜异常挂起。
GIT_CALL_TIMEOUT = 120


def _isolated_git_env() -> dict:
    """git 配置三层(system/global/repo)的前两层在这里整体掐断; repo 层由各调用的 -c 逐键钉
    (见 _DIFF_PINS)。GIT_CONFIG_COUNT=0 同时压掉调用方进程可能继承的 GIT_CONFIG_KEY_N/
    GIT_CONFIG_VALUE_N 注入面。本模块所有 git 子进程调用统一走这里。"""
    env = os.environ.copy()
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull  # Windows=nul, POSIX=/dev/null: 可读的空"文件"
    env["GIT_CONFIG_COUNT"] = "0"
    return env


def _git_bytes(root: Path, args: list[str]) -> bytes:
    """跑 git 取原始字节输出(哈希面要字节精确, 不经文本解码), env 按 _isolated_git_env 隔离;
    失败可见报错并按用法/环境错误退出 2; 超时(GIT_CALL_TIMEOUT)同样 rc=2, 不静默当空输出。"""
    try:
        proc = subprocess.run(
            ["git", *args], cwd=str(root), capture_output=True, env=_isolated_git_env(), timeout=GIT_CALL_TIMEOUT
        )
    except subprocess.TimeoutExpired:
        print(f"[FAIL] review_content: git {' '.join(args)} 超时({GIT_CALL_TIMEOUT}s)", file=sys.stderr)
        raise SystemExit(2) from None
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip()
        print(f"[FAIL] review_content: git {' '.join(args)} 失败: {detail}", file=sys.stderr)
        raise SystemExit(2)
    return proc.stdout


def _decode(path: bytes) -> str:
    # 仅用于与 ASCII 前缀/后缀做排除匹配: 记账类前缀与 _index 后缀都是纯 ASCII, UTF-8 解码对
    # ASCII 段恒精确, 非法字节按 replace 只可能落在文件名多字节段, 不会把记账类误判成可评。
    return path.decode("utf-8", "replace")


def _is_generated(path: str) -> bool:
    """2b/2c 删除生成物清单死管线后仅保留 `_index*.md` 通用兜底(与提交闸门同口径)。"""
    name = path.rsplit("/", 1)[-1]
    return name.startswith("_index") and name.endswith(".md")


def _counted(path: str) -> bool:
    if _is_generated(path):
        return False
    return not any(path.startswith(p) for p in BOOKKEEPING_PREFIXES)


def _reviewable_tracked_paths(root: Path, anchor: str) -> list[bytes]:
    """anchor -> 工作树的全部已跟踪变更路径(name-only --no-renames -z, 与闸门删+增口径一致),
    经 _counted 过滤后以原始字节返回(-z 保证含空格/非 ASCII 的路径逐字节还原)。
    --ignore-cr-at-eol: 行尾 CR 噪音不算改动 —— env 隔离把 core.autocrlf 掐成默认(不归一),
    CRLF 工作树对 LF blob 会被误报成整文件改动(与 .gitattributes「行尾统一 LF」口径相反),
    该旗标在检测侧把它压掉。钉子与整形旗标同 _tracked_diff 一套(name-only 下多数是 harmless
    no-op, 统一套防漏)。"""
    out = _git_bytes(
        root,
        [
            *_DIFF_PINS,
            "diff",
            "--name-only",
            "--no-renames",
            "--no-ext-diff",
            "--no-textconv",
            "--no-color",
            "--ignore-cr-at-eol",
            "-z",
            anchor,
        ],
    )
    return [p for p in out.split(b"\x00") if p and _counted(_decode(p))]


def _pathspec_chunks(paths: list[bytes]) -> list[list[bytes]]:
    """按字符预算把路径序列切成定长的块: 块边界只由路径本身决定, 拼接序因此确定。
    预算按加 :(literal) 前缀后的 argv 实长算。"""
    chunks: list[list[bytes]] = []
    cur: list[bytes] = []
    cur_len = 0
    for p in paths:
        w = len(PATHSPEC_PREFIX) + len(p) + 1
        if cur and cur_len + w > PATHSPEC_CHAR_BUDGET:
            chunks.append(cur)
            cur, cur_len = [], 0
        cur.append(p)
        cur_len += w
    if cur:
        chunks.append(cur)
    return chunks


def _tracked_diff(root: Path, anchor: str, paths: list[bytes]) -> bytes:
    """`git diff <anchor> -- <可评变更路径>` 的原文输出。--no-renames: 与闸门行数口径一致,
    且去掉 rename 相似度阈值这一机器/版本变量; --unified=3 / --src-prefix=a/ / --dst-prefix=b/
    / --no-color 压掉 context/前缀/颜色配置, --no-ext-diff / --no-textconv 防外部驱动改写输出;
    --ignore-cr-at-eol 压行尾 CR 噪音(见 _reviewable_tracked_paths); 其余配置面由 _DIFF_PINS
    与 env 层钉死(见模块头)。pathspec 加 :(literal) 前缀(见 PATHSPEC_PREFIX)。"""
    if not paths:
        return b""
    flags = [
        "diff",
        "--no-renames",
        "--no-ext-diff",
        "--no-textconv",
        "--no-color",
        "--unified=3",
        "--src-prefix=a/",
        "--dst-prefix=b/",
        "--ignore-cr-at-eol",
        anchor,
        "--",
    ]
    parts = []
    for chunk in _pathspec_chunks(paths):
        # argv 传参: 路径字节按 surrogateescape 还原成 str(UTF-8 路径恒无损), 不经 shell 不怕空格
        argv = [*_DIFF_PINS, *flags] + [PATHSPEC_PREFIX + p.decode("utf-8", "surrogateescape") for p in chunk]
        parts.append(_git_bytes(root, argv))
    return b"".join(parts)


def _untracked_reviewable(root: Path) -> list[bytes]:
    """未跟踪可评文件, 按 path 排序(UTF-8 字节序, 与码点序一致, 跨机器稳定)。
    excludesFile 钉空值: repo/global 配置的额外忽略清单不得改写未跟踪集合(空值 = 未设, 实测可收)。"""
    out = _git_bytes(
        root,
        ["-c", "core.quotepath=off", "-c", "core.excludesFile=", "ls-files", "--others", "--exclude-standard", "-z"],
    )
    return sorted(p for p in out.split(b"\x00") if p and _counted(_decode(p)))


def batch_base_hash(root: Path, anchor: str) -> str:
    """「anchor -> 工作树」过滤后 diff 的基哈希: 规范文本(见模块头)取 sha256 前 12 hex。

    「可评路径」判定用本模块 _counted —— 与提交闸门行数实算同一份实现,
    记账类/生成物变更不影响哈希(计划 26-11-08-1240 D6/R4)。
    """
    parts: list[bytes] = [_tracked_diff(root, anchor, _reviewable_tracked_paths(root, anchor))]
    for path in _untracked_reviewable(root):
        try:
            content = (root / os.fsdecode(path)).read_bytes()
        except OSError:
            content = b""  # 读不到按空内容: 与闸门"坏文件不卡闸门"同口径
        parts.append(path + b"\n" + content)
    return hashlib.sha256(b"".join(parts)).hexdigest()[:12]


# ---------------------------------------------------------------------------
# 批次实算(逐笔口径)与锚点 —— 自 check_review_trace.py 收编(2026-11-11): pack 的评审规模
# 与 trailer `<N> 行`(闸门实算)原先两套口径(见模块头), 收编后共用本节实现。
#
# 实算面与哈希面的 git 环境刻意不同: 哈希要跨机器确定性(env 隔离 + -c 钉子, 见上), 实算沿用
# 闸门历史行为(环境原样, 仅逐调用 quotepath=off 保路径解析) —— numstat 只计增删行, 对
# algorithm/context 等内容配置不敏感; 不要在这里补隔离改变既有实算口径。
# 唯一例外: 未跟踪清单钉 `core.excludesFile=` —— 与哈希面 _untracked_reviewable 对齐(repo/global
# 额外忽略清单不得改写未跟踪集合, 多算不漏算), 是刻意的口径偏离, 不属 numstat 的「沿用历史」范围。

REVIEW_LINE_RE = re.compile(r"^Review:\s*(.+)$", re.M)
SKIP_LINE_RE = re.compile(r"^Review-Skip:\s*(.+)$", re.M)


def _git_text(root: Path, *args: str, quiet: bool = False) -> str:
    """跑 git 取文本输出(UTF-8 收端, 与闸门原 _git 同款); 失败按用法/环境错误退出 2。

    quiet=True 不打 [FAIL] 行: 供「失败是预期内、调用方自带容忍分支」的路径(remerge 按 0 计)用,
    避免 [FAIL] 前缀 + 最终 rc=0 的组合误导读管线输出的 agent(评审二轮 nit)。
    """
    proc = subprocess.run(
        ["git", *args], cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if proc.returncode != 0:
        if not quiet:
            print(f"[FAIL] review_content: git {' '.join(args)} 失败: {proc.stderr.strip()}", file=sys.stderr)
        raise SystemExit(2)
    return proc.stdout


def anchor_commit(root: Path) -> str:
    """主线(first-parent 路径)上最近一条带 `Review:` / `Review-Skip:` 的提交; 一条都没有时退回
    HEAD(冷启动只算工作树)。消费方: 提交闸门定批次范围; review.pack 对 --base 做锚点核对。

    ! HEAD 探测容忍失败: unborn HEAD(新仓库首笔提交前)下 `rev-parse HEAD` 失败按空串处理 ——
    旧闸门 _git 不查 rc 的历史语义, 保住闸门 main() 的「仓库还没有任何提交」跳过分支(收编搬移
    时曾被 _git_text 的 fail-fast 变成 rc=2 崩溃, 评审一轮 major 回归, 2026-11-11)。
    ! 不设扫描窗口: 曾经用 `-200` 提速, 结果"上一条 trailer 在第 201 笔"时静默退回 HEAD ——
    整段累计批被丢弃且无任何提示, 正好与"漏评提交滚进下一批"的连坐机制相反(2026-11-06 评审实测)。
    几千笔提交的 message 全量解析也就几百 KB, 不值得为它换一个静默失效点。
    ! 必须 --first-parent: 侧分支 tip 自带 trailer 时(跨 clone 分支流的常态), 平铺 log 按提交时间
    会取到它 —— 而侧分支常从旧基线切出, 配合树差口径会把主线在分支切出之后的全部已评
    工作整支算进「本批」(2026-11-08 实证: config-infra 分支 tip 80df0b9a 遮蔽主线锚点 70bba719,
    实算虚增 ~9600 行, 提交被死锁; 详见 issue 26-11-08-0903)。侧分支的提交已随它自己的 trailer
    评审过, 不该由主线锚点承担。
    """
    proc = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    head = proc.stdout.strip() if proc.returncode == 0 else ""
    if not head:
        return ""
    for rec in _git_text(root, "log", "--first-parent", "--format=%H%x1f%B%x1e").split("\x1e"):
        if "\x1f" not in rec:
            continue
        sha, _, body = rec.partition("\x1f")
        if REVIEW_LINE_RE.search(body) or SKIP_LINE_RE.search(body):
            return sha.strip()
    return head


def _count_numstat(root: Path,
                   git_args: list[str],
                   total: int,
                   files: list[str],
                   quiet: bool = False) -> tuple[int, list[str]]:
    """跑一条 numstat 类 git 命令并把结果累计进 (total, files)。

    quiet 透传 _git_text: remerge 容忍路径按 0 计不打 [FAIL](见 _commit_numstat)。

    `--no-renames`: numstat 默认把改名写成 `a/{b => c}/d` 合成串, 既不是真实路径、也不匹配任何
    前缀 —— 移进记账目录的改名会被当普通改动计入, 生成物的 `{_index.md => _index-1.md}` 也绕开
    排除。改成删+增: 行数偏大(同一内容计两次), 但宁可多算不漏算。
    `core.quotepath=off`: 默认 ON 时非 ASCII 路径被八进制转义加引号, `root / path` 不存在 →
    整批漏计(与 _pipeline.changed_files 同款坑)。
    """
    for line in _git_text(root, "-c", "core.quotepath=off", *git_args, quiet=quiet).splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        add, delete, path = parts[0], parts[1], parts[2].strip()
        if not _counted(path):
            continue
        files.append(path)
        if add == "-" or delete == "-":  # 二进制
            continue
        total += int(add) + int(delete)
    return total, files


def numstat_batch(root: Path, base: str) -> tuple[int, list[str]]:
    """`base` 之后的主线提交逐笔 + 侧分支无 trailer 提交 + 工作树 的改动行数(增+删)与路径清单。

    为什么逐笔不整段树差: base..HEAD 之间含合并提交时(跨 clone 分支流合流的常态), 树差
    `git diff base` 量的是「两棵树的差」而不是「新增了哪些提交」—— 被合并分支的已评内容
    会整支算进本批(2026-11-08 实证, 详见 issue 26-11-08-0903)。逐笔口径:
      普通提交 = `git diff <sha>^ <sha>`(自身改动);
      合并提交 = `git show --remerge-diff`(自动合并结果 vs 实际合并结果 = 纯冲突解决面 ——
                 分支侧内容已随分支自己的 trailer 评过, 第一父母树差/combined diff 都会把它们
                 重复计入; 实证 0469bf0c: 第一父母差 53 文件, remerge 只剩 2 个生成物);
                 remerge 失败(旧 git / 特殊提交)按 0 计。
      侧分支提交 = base..HEAD 全集里不在 first-parent 路径上的那部分: 带 Review/Review-Skip
                 trailer 的(已评)排除; **无 trailer 的按自身 diff 计入** —— 连坐承诺(漏评滚进
                 下一批)对侧分支同样成立: 裸 git commit / 漏写 trailer 的提交落在侧分支再被
                 干净合并, 若只算主线+remerge 会整类漏计(评审二轮 major, 假绿通路)。
    工作树部分 = `git diff HEAD`(已暂存未提交 + 未暂存)。
    """
    total, files = 0, []
    mainline = _git_text(root, "rev-list", "--first-parent", f"{base}..HEAD").split()
    seen = set(mainline)
    side = [s for s in _git_text(root, "rev-list", f"{base}..HEAD").split() if s not in seen]
    for sha in mainline:
        total, files = _commit_numstat(root, sha, total, files)
    for sha in side:
        body = _git_text(root, "log", "-1", "--format=%B", sha)
        if REVIEW_LINE_RE.search(body) or SKIP_LINE_RE.search(body):
            continue  # 侧分支自带 trailer = 已评, 不计入
        total, files = _commit_numstat(root, sha, total, files)
    return _count_numstat(root, ["diff", "--numstat", "--no-renames", "HEAD"], total, files)


def _commit_numstat(root: Path, sha: str, total: int, files: list[str]) -> tuple[int, list[str]]:
    """单笔提交的改动行数: 普通提交 = 与父母的差; 合并提交 = remerge(冲突解决面, 失败按 0 计)。"""
    parents = _git_text(root, "rev-list", "--parents", "-1", sha).split()
    if len(parents) > 2:  # 合并提交(sha + ≥2 父母)
        args = ["show", "--remerge-diff", "--numstat", "--format=", "--no-renames", sha]
    else:
        args = ["diff", "--numstat", "--no-renames", f"{sha}^", sha]
    try:
        return _count_numstat(root, args, total, files, quiet=len(parents) > 2)
    except SystemExit:
        if len(parents) > 2:
            return total, files  # remerge 失败的合并提交按 0 计(见 numstat_batch docstring)
        raise


def untracked_batch(root: Path) -> tuple[int, list[str], dict[str, int]]:
    """未跟踪可评文件的行数实算: (总行数, 路径清单, 每文件行数)。

    前两个返回值是提交闸门的历史口径; 第三个供 review.pack 的文件清单展示(每文件
    `[未跟踪 +N 行]`), 同一趟 ls-files 顺带产出, 不让 pack 再走一遍。
    二进制(前 8192 字节含 0x00)按 0 行计: 随机 0x0A 会被数成上千行(pack 旧统计的虚增来源,
    2026-11-11 实测 60k 行 blob 被报 60009 行推上分面档) —— 但路径仍进清单供敏感面判定。
    excludesFile 钉空值: repo/global 配置的额外忽略清单不得改写未跟踪集合。
    """
    proc = _git_text(
        root, "-c", "core.quotepath=off", "-c", "core.excludesFile=", "ls-files", "--others", "--exclude-standard"
    )
    total, files, by_file = 0, [], {}
    for rel in (p.strip() for p in proc.splitlines()):
        if not rel or not _counted(rel):
            continue
        files.append(rel)
        try:
            raw = (root / rel).read_bytes()
        except OSError:
            by_file[rel] = 0
            continue  # 读不到按 0 行计: 不让一个坏文件把整道闸门卡死
        if b"\x00" in raw[:8192]:
            by_file[rel] = 0
            continue  # 二进制: 按 0 计(但仍进 files 供敏感面判定)
        n = len(raw.decode("utf-8", "replace").splitlines())
        by_file[rel] = n
        total += n
    return total, files, by_file


# ---------------------------------------------------------------------------
# 安全敏感面扫描(计划 26-12-13-1355 D11): 路径词 / 新增行关键词 / 未跟踪全文三路只对代码或配置路径生效;
# review.pack(预警面)、提交闸门(不论行数必须评)、review.dispatch(派遣单)共用同一个函数, 不各持口径。


def is_code_or_config(path: str) -> bool:
    """路径是不是「代码或配置」—— 敏感面三路输入的共同作用域。只看扩展名与文件名, 不读内容。

    扩展名清单包含代码 / 配置 / 密钥库数据库(SECRET_STORE_EXTENSIONS)三类: 后一类在评审交回 major
    前缺失, 导致 credentials.db / token.dat 这类实算 0 行的凭据库判不敏感。注意 dat / bin / bak /
    csv / log 这类既不在代码配置清单也不在密钥库清单里的扩展名, 靠下面的 _sensitive_path_word_scope
    在路径词这一路兜住(不进新增行/全文两路, 避免对二进制做文本扫描)。
    """
    if path.startswith(NON_CODE_PREFIXES):
        return False
    name = path.rsplit("/", 1)[-1].lower()
    if name in _FILENAME_MARKS or any(name.startswith(mark + ".") for mark in _FILENAME_MARKS):
        return True
    _stem, dot, ext = name.rpartition(".")
    return bool(dot) and (ext in CODE_EXTENSIONS or ext in CONFIG_EXTENSIONS or ext in SECRET_STORE_EXTENSIONS)


def _sensitive_path_word_scope(path: str) -> bool:
    """路径词这一路的作用域(2026-12-13 评审交回 major): 代码/配置路径, 或路径带标记词且不是图片媒体。

    路径词路由原先整体挂在 is_code_or_config 后面 —— 扩展名不在清单的文件(二进制凭据库 credentials.db
    之外的 token.dat / auth.bin, 文本形态 secrets.yaml.bak / passwords.csv / auth.log)连路径词都不判,
    0 行批因此走静默窗无 trailer 放行。这里把路径词的作用域单独放宽: 标记词在路径里出现且文件不是
    图片/媒体素材(MEDIA_EXTENSIONS)就算命中, 与行关键词/全文两路分开 —— 后两路继续只扫 is_code_or_config
    的文本, 不对任意二进制做文本解码。NON_CODE_PREFIXES(lane.toml [review].non_code_prefixes + .review-cache/)照旧排除,
    否则文档/记账里带 token 的路径会把 D11 收窄的命中率又顶回去。
    """
    if path.startswith(NON_CODE_PREFIXES):
        return False
    if is_code_or_config(path):
        return True
    name = path.rsplit("/", 1)[-1].lower()
    _stem, dot, ext = name.rpartition(".")
    if dot and ext in MEDIA_EXTENSIONS:
        return False
    low = path.lower()
    return any(mark in low for mark in SENSITIVE_PATH_MARKERS)


def added_lines(root: Path, base: str) -> dict[str, list[tuple[int, str]]]:
    """`git diff -U0 <base>` 按文件归因的新增行: {新路径: [(新文件行号, 行内容), ...]}。

    敏感面对已跟踪文件只看新增行。只认 hunk 内以 '+' 起头的行: `+++ b/` 头只在 hunk 外认, 内容以 '++'
    开头不会被误当元数据; 新路径取 +++ 头(不从 diff --git 行 rsplit), 含空格路径在头末尾的 TAB 必须剥掉。
    rename 检测保持 git 默认(开): 改名只把真正改动的行算新增 —— --no-renames 会把整份文件算成新增,
    搬个文件就误报敏感面。

    2026-12-13 评审交回 minor: 这里原先只钉 core.quotepath=off, 用户全局 diff.noprefix /
    diff.dstPrefix / diff.mnemonicPrefix / color.diff=always 任一存在都会让 `+++ b/` 头认不出,
    新增行关键词三路同时静默失效。现与 _tracked_diff 同一套钉子(_DIFF_PINS) + --no-color /
    --no-ext-diff / --no-textconv / --src-prefix=a/ / --dst-prefix=b/, 并统一走带超时的 _git_bytes
    (防止外部驱动/损坏仓库挂死闸门与 pack)。
    """
    added: dict[str, list[tuple[int, str]]] = {}
    current: str | None = None
    in_hunk = False
    new_no = 0
    flags = [
        "diff",
        "-U0",
        "--no-ext-diff",
        "--no-textconv",
        "--no-color",
        "--src-prefix=a/",
        "--dst-prefix=b/",
        "--ignore-cr-at-eol",
        base,
    ]
    text = _git_bytes(root, [*_DIFF_PINS, *flags]).decode("utf-8", "replace")
    for line in text.splitlines():
        if line.startswith("diff --git "):
            current, in_hunk = None, False
        elif line.startswith("@@"):
            head = _HUNK_HEAD_RE.match(line)
            in_hunk = True
            new_no = int(head.group(1)) if head else 0
        elif not in_hunk and line.startswith("+++ b/"):
            current = line[len("+++ b/"):].rstrip("\t")
        elif not in_hunk and line.startswith("+++ "):
            current = None
        elif in_hunk and line.startswith("+") and current:
            added.setdefault(current, []).append((new_no, line[1:]))
            new_no += 1
        elif in_hunk and line.startswith(" ") and current:
            new_no += 1  # 上下文行: -U0 下不出现, 留着让行号在任何上下文宽度下都对
    return added


def _nul_encoding_of(raw: bytes) -> str | None:
    """按 NUL 分布判无 BOM 的 UTF-16 编码; 证据不足返回 None。

    要求一侧 >=2 个 NUL 且另一侧 0 个, 避免把偶发含 NUL 的 UTF-8 文本误判成 UTF-16。
    raw 的偶/奇下标须与文件绝对字节位置同奇偶(调用方保证, 跨块时补 carry)。
    """
    if len(raw) < 4 or b"\x00" not in raw:
        return None
    zeros_odd = sum(1 for i in range(1, len(raw), 2) if raw[i] == 0)
    zeros_even = sum(1 for i in range(0, len(raw), 2) if raw[i] == 0)
    if zeros_odd >= 2 and zeros_even == 0:
        return "utf-16-le"
    if zeros_even >= 2 and zeros_odd == 0:
        return "utf-16-be"
    return None


def _encoding_of(raw: bytes) -> str:
    """按 BOM 或 NUL 分布判编码, 先于切行(F-16, 计划 26-12-28-0236 §04 波次 3)。

    PowerShell 5.1 `Out-File` 默认写 UTF-16LE(带 FF FE BOM), UTF-16BE 带 FE FF, UTF-8 可带 EF BB BF;
    无 BOM 的 UTF-16 按头 64 字节 NUL 分布判 LE(奇数位为 0)/BE(偶数位为 0)。
    首 64 字节证据不足时暂判 utf-8, 后续块由 _untracked_sensitive_lines 复核(F1 波次 3 r1)。
    """
    if raw.startswith(b"\xff\xfe"):
        return "utf-16-le"
    if raw.startswith(b"\xfe\xff"):
        return "utf-16-be"
    if raw.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    return _nul_encoding_of(raw[:64]) or "utf-8"


def _decode_scan_bytes(raw: bytes) -> str:
    """敏感面全文扫描的解码(2026-12-13 评审交回 minor, F-16 收归 _encoding_of)。"""
    return raw.decode(_encoding_of(raw), "replace")


def _untracked_sensitive_lines(path: Path, rel: str) -> tuple[list[int], str | None]:
    """未跟踪代码/配置文件的全文扫描 -> (命中行号, 提示行或 None)。

    先按首块 BOM/NUL 判编码(_encoding_of), 再对增量解码后的文本切行 —— 不再按单字节 0x0A 切行:
    UTF-16LE 代码单元低位恰为 0x0A 时旧实现会把一行劈成两行, 第 2 行起的敏感词行号漂到第 3 行(F-16)。
    单文件超过 SENSITIVE_SCAN_BYTE_LIMIT 只扫前段; 不可读按空结果 —— 两件事都不静默, 交调用方决定
    打不打(闸门「通过即静默」不打, 派遣单照打), 单个坏文件不卡整道扫描。
    """
    flat = "".join(ch if ch.isprintable() else " " for ch in rel)  # 路径进提示行前单行化, 堵输出行注入
    limit_mib = SENSITIVE_SCAN_BYTE_LIMIT // (1024 * 1024)
    try:
        with open(path, "rb") as fh:
            head = fh.read(SCAN_CHUNK_BYTES)
            head_len = len(head)
            encoding = _encoding_of(head)
            if encoding == "utf-8" and not head.startswith(b"\xef\xbb\xbf"):
                # F1(波次 3 r1): 无 BOM 的 UTF-16 文件开头若全是中文, 首 64 字节可能无 NUL 证据而暂判 utf-8;
                # 先复核首块余下字节, 再逐块复核 NUL 分布, 一旦切到 UTF-16 就回文件头重新增量解码,
                # 避免后段敏感词全漏扫; 未切编码则回退文件指针到首块末尾, 保证后续扫描不丢块。
                hint = _nul_encoding_of(head[64:])
                if not hint:
                    offset = head_len
                    carry = head[-1:] if offset % 2 else b""
                    while offset < SENSITIVE_SCAN_BYTE_LIMIT:
                        chunk = fh.read(SCAN_CHUNK_BYTES)
                        if not chunk:
                            break
                        sample = carry + chunk  # 保证 sample 下标奇偶与文件绝对字节位置一致
                        hint = _nul_encoding_of(sample)
                        if hint:
                            break
                        offset += len(chunk)
                        carry = sample[-1:] if offset % 2 else b""
                if hint:
                    encoding = hint
                    fh.seek(0)
                    head = fh.read(SCAN_CHUNK_BYTES)
                else:
                    fh.seek(head_len)
            decoder = codecs.getincrementaldecoder(encoding)("replace")
            hits: list[int] = []
            consumed = 0
            lineno = 0
            pending = ""
            data = head
            truncated = False
            while data:
                room = SENSITIVE_SCAN_BYTE_LIMIT - consumed
                if len(data) > room:
                    data = data[:room]
                    truncated = True
                consumed += len(data)
                buf = pending + decoder.decode(data)
                pieces = buf.split("\n")
                pending = pieces.pop()
                for line in pieces:
                    lineno += 1
                    if SENSITIVE_LINE_RE.search(line):
                        hits.append(lineno)
                # F14: 处理完被截断的那块(已保留该块内的命中行)立即停读, 8 MiB 上限也约束读取耗时
                if truncated:
                    break
                data = fh.read(SCAN_CHUNK_BYTES)
            # F20: 截断早返回前同样检查 pending 尾行(含 final=True 冲出的残字), 不漏截断边界前最后半行
            tail = decoder.decode(b"", final=True)
            if tail:
                pending += tail
            if pending and SENSITIVE_LINE_RE.search(pending):
                hits.append(lineno + 1)
            if truncated:
                return hits, f"[note] 敏感面扫描截断: {flat}(> {limit_mib} MiB, 只扫前段)"
        return hits, None
    except OSError as exc:
        return [], f"[warn] 敏感面扫描跳过(文件不可读): {flat}: {exc}"


def sensitive_batch(
    root: Path,
    tracked: Iterable[str],
    untracked: Iterable[str],
    base: str,
    note: Callable[[str], None] | None = None,
    red_lines: Iterable[str] = (),
) -> list[tuple[str, int]]:
    """安全敏感面扫描(单点) -> 按 (路径, 行号) 排序的命中项; 行号 0 = 路径级命中(整文件)。

    只在调用方给的路径集里找。三路输入各有作用域, 都在本函数里, 不会在调用方分叉:
      - 红线路径短路(F-16): 命中 red_lines(fnmatch glob, 与闸门/派遣单同口径)的路径直接判敏感 (rel, 0),
        不再对它们跑 added_lines 或未跟踪全文扫描 —— 红线文件出现即停, 逐行扫没有意义且拖慢大文件。
      - 路径词(大小写不敏感)：_sensitive_path_word_scope —— 代码/配置(含密钥库)路径, 或路径带标记词
        且非图片媒体; 独立于另两路, 否则二进制凭据库/文本形态凭据的 0 行批走静默窗(评审交回 major)。
        另外专用密钥库扩展名(KEYSTORE_ONLY_EXTENSIONS: pem/p12/pfx/jks/keystore/kdbx)无标记词也直接
        命中(server.kdbx / vault.p12); 通用 db/sqlite/key 不直接命中, 仍靠标记词(评审交回 minor)。
      - 已跟踪文件只看 `base -> 工作树` diff 的新增行(added_lines), 只扫 is_code_or_config 的文本。
      - 未跟踪文件看全文, 只扫 is_code_or_config 的文本; 先判 BOM/NUL 编码再切行(F-16)。
    路径集由调用方按各自口径给(pack 给全量路径含排除面, 闸门给计行路径, 派遣单给可评清单)。
    note 收截断 / 不可读的提示行(None = 静默); 默认 red_lines=() 时行为与旧调用面一致。
    """
    tracked, untracked = list(tracked), list(untracked)
    rules = tuple(red_lines)
    all_rels = set((*tracked, *untracked))
    red_hits = {rel for rel in all_rels if any(fnmatch.fnmatchcase(rel, rule) for rule in rules)}
    scan_rels = all_rels - red_hits
    in_scope = {rel for rel in scan_rels if is_code_or_config(rel)}
    hits: set[tuple[str, int]] = {(rel, 0) for rel in red_hits}
    for rel in scan_rels:
        low = rel.lower()
        _stem, dot, ext = low.rpartition(".")
        # 专用密钥库扩展名: 无标记词也直接命中; 排除目录照旧不进(D11 收窄), 通用 db/sqlite/key 不在这里
        keystore_only = bool(dot) and ext in KEYSTORE_ONLY_EXTENSIONS and not rel.startswith(NON_CODE_PREFIXES)
        if keystore_only or (_sensitive_path_word_scope(rel) and any(mark in low for mark in SENSITIVE_PATH_MARKERS)):
            hits.add((rel, 0))
    if any(rel in in_scope for rel in tracked):  # 没有已跟踪的代码/配置路径(纯文档/纯未跟踪批)就不必跑 diff
        hits.update(
            (rel, lineno) for rel, lines in added_lines(root, base).items() if rel in in_scope
            for lineno, text in lines if SENSITIVE_LINE_RE.search(text)
        )
    for rel in untracked:
        if rel not in in_scope:
            continue
        found, notice = _untracked_sensitive_lines(root / rel, rel)
        hits.update((rel, lineno) for lineno in found)
        if notice and note:
            note(notice)
    return sorted(hits)


def dispatch_faces(total_lines: int, sensitive: bool) -> tuple[str, ...]:
    """按固定表定派哪几个评审面(计划 26-12-13-1355 D3): 超 400 行不拆批、不切段, 每个评审者都读整批。

    不超 400 行且不敏感 -> 1 个(正确性); 超 400 行或敏感 -> 2 个(敏感加安全, 只超行数加测试缺口);
    两者都中 -> 3 个。面名可直接作 `review.dispatch --faces` 的值。
    """
    over = total_lines > TIER_LINE_LIMIT
    if not over and not sensitive:
        return ("正确性", )
    if over and sensitive:
        return ("正确性", "安全", "测试缺口")
    return ("正确性", "安全") if sensitive else ("正确性", "测试缺口")


# ---------------------------------------------------------------------------
# 修复后的去向(计划 26-12-13-1355 D6): 修复循环封顶两轮 —— 非 blocker 的发现最多复评一轮, blocker 修复
# 不受封顶限制。判定是纯函数: 不读盘, 输入是别处取好的事实(pack 把快照记录与台账事实整理后传入),
# pack 去向行与提交闸门的 `· 自查` 判据同引这一处口径, 不各写一套。

# 去向取值。rereview 在两个位置出现(首轮后须复评 / 复评后再核一轮), 都走 review.dispatch --kind rereview;
# selfcheck 与 close 都不再派评审, 区别只在 trailer 带不带 `· 自查`。
DEST_SELFCHECK = "selfcheck"  # 可自查闭合: 填发现×修复对照表收批, trailer 记 `· 自查 <累计修复> 行`
DEST_REREVIEW = "rereview"  # 复评一轮 / 再核一轮
DEST_CLOSE = "close"  # 复评后收批: 发现修完填对照表直接收批, trailer 不带自查字段

# 台账轮次事实的状态(review_handoff.ledger_facts 的返回)。常量定义在这里而不是 review_handoff: pack 的
# 去向行落在 review_snapshot, 它不能 import review_handoff(模块级成环, 见 review_handoff 模块头),
# 两边必须共用同一份字面量。
FACTS_COLLECTED = "collected"  # 已收: 轮数与 blocker 修复数可用
FACTS_OPEN = "open"  # 未收: 有非 void 轮没收(或一条都没有), 轮数恒 0, 不得据此判去向
FACTS_NONE = "none"  # 没有台账: 首批首轮之前
FACTS_UNREADABLE = "unreadable"  # 台账在但读不出 / 结构损坏


def resolve_after_fix(
    rounds: int,
    fixed_lines: int | None,
    blocker_fixed: bool,
    limit: int,
    *,
    blocked: str | None = None,
    total_lines: int | None = None,
    sensitive: bool = False,
    max_dispatch: int | None = None,
) -> tuple[str, str]:
    """修复后的去向判定 -> (去向, 原因)。四种情形, 以已收轮数分两段:

    - 已收 1 轮(首轮之后): 累计修复 ≤ limit 行、没修 blocker、快照层面没有否决 -> DEST_SELFCHECK
      (可自查闭合, trailer 带 `· 自查 <累计修复> 行`); 否则 DEST_REREVIEW(复评一轮), 原因把命中的
      扳机逐条列出。
    - 已收 ≥ 2 轮(复评之后): 没再修 blocker -> DEST_CLOSE(复评后的发现修完直接收批, trailer 不带
      自查字段); 又修了 blocker -> DEST_REREVIEW(再核一轮)。这一段不看行数: 封顶只约束非 blocker
      的发现, blocker 修复不受限。

    尺寸规则(26-12-25-0949 方案 D)先于上面两段: 给了 total_lines(现算批行数)时, 批 > TIER_LINE_LIMIT
    且已有非 void 轮最多派发面数(max_dispatch)< dispatch_faces(现算行数, 敏感) 的需求面数 ->
    DEST_REREVIEW, 不受「复评封顶一轮」约束(先例: blocker 修复不受封顶)。开轮时 ≤400 行合法派 1 面
    的批, 提交前涨过 400 就是「对最终批派发不足」—— 出路是流程补派(复评轮按现算固定表派面), 不是
    闸门放行或手改 trailer; 需求面数与开轮固定表同源(dispatch_faces 单点), 敏感面翻新同样抬需求。
    total_lines 与 max_dispatch 必须成对给: 只给一个是接线错误, 直接 ValueError, 不猜覆盖;
    都不给 = 旧调用面(单测直调), 规则不参与。

    fixed_lines = 自首轮评审快照累计的修复行数; None = 不可判定(按不能自查处理, 不猜)。
    blocked = 快照层面与行数无关的否决原因(触红线: 行数合规也不能自查); 给了就当不能自查, 只在首轮后
    起作用(复评后不走自查, 行数与否决都不再看)。
    入参不合法直接抛 ValueError, 不落成任何一个去向: rounds < 1 说明最新一轮还没收(事实函数此时给的
    轮数是 0), 没有已收的轮就谈不上「修复后的去向」—— 调用方漏判未收态时会在这里被拦下(fail-closed)。
    """
    if rounds < 1:
        raise ValueError(f"去向判定要求已收轮数 ≥ 1, 收到 {rounds}")
    if limit < 0 or (fixed_lines is not None and fixed_lines < 0):
        raise ValueError(f"行数不能为负: fixed_lines={fixed_lines!r}, limit={limit!r}")
    if (total_lines is None) != (max_dispatch is None):
        raise ValueError("total_lines 与 max_dispatch 必须成对给(规模与覆盖缺一不可)")
    if total_lines is not None:
        if total_lines < 0 or max_dispatch < 1:
            raise ValueError(f"行数/覆盖不合法: total_lines={total_lines!r}, max_dispatch={max_dispatch!r}")
        need = len(dispatch_faces(total_lines, sensitive))
        if total_lines > TIER_LINE_LIMIT and max_dispatch < need:
            return DEST_REREVIEW, (
                f"批现算 {total_lines} 行 > 上限 {TIER_LINE_LIMIT}, 已有轮最多派 {max_dispatch} 面 "
                f"< 固定表需求 {need} 面 —— 尺寸驱动补派(不受复评封顶约束)"
            )
    if rounds > 1:
        if blocker_fixed:
            return DEST_REREVIEW, "复评后又修了 blocker"
        return DEST_CLOSE, "复评后未再修 blocker"
    reasons = []
    if blocked:
        reasons.append(blocked)
    if fixed_lines is None:
        reasons.append("累计修复行数不可判定")
    elif fixed_lines > limit:
        reasons.append(f"累计修复 {fixed_lines} 行 > 上限 {limit} 行")
    if blocker_fixed:
        reasons.append("最新一轮修了 blocker")
    if reasons:
        return DEST_REREVIEW, "; ".join(reasons)
    return DEST_SELFCHECK, f"累计修复 {fixed_lines} 行 ≤ 上限 {limit} 行且未修 blocker"
