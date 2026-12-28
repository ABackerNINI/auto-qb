"""机械基线切片生成 (S3a; 计划 26-12-06-0854 §04 S3) —— commit.py 的内部协作者, 非用户命令。

读全量闸门写出的报告, 按配置里的 baseline 模板渲染一条切片并一次性落到配置里的基线目录。
只记录数字 / 耗时 / 覆盖率, 不写「本改动面」。

三条硬约束 + S5 补充:
- 每个**真跑** full 的批次都落切片; 命令层复用轮不落 (`auto_attach` 的 skip 分支)。
  复用信号由 test.full 命令自己写进报告 `reused` 字段, commit.py 读出后作 `full_gate_reused`
  传入 —— 调度层不判缓存, 也避免别的闸门复用挤掉本该落的切片。
- **S5(D12)**: `drop_baseline_slice=True`(选择化轮)显式跳过落盘, 并打一行 skip 状态;
  采集轮 / 全量轮为 False 照常落盘。选择化轮不当基线, 也不触发裁剪。
- **无逃生口**: 报告缺失 / 坏 JSON / 关键字段无效一律 `SliceError`, 绝不静默跳过。
  仅上面的 skip 分支不读报告 —— 选择化轮本就没有权威覆盖率报告。
- 切片**不可变**: 目标已存在即拒写, 不覆盖。

`stamp` 是测试注入点: 不传时分钟戳取报告 `ts` 的墙上时间; 传 ISO datetime 串时同时替换可见
「基线时间」行; 传其它串时只替换文件名分钟戳 (须为 `YY-MM-DD-HHMM` 形态), 可见时间仍取报告 `ts`。

`prune_slices` (计划 26-12-11-1024 S1): 新切片写盘后机械裁剪 —— baselines 顶层按定宽时间前缀
只留最新 `keep_recent` 条, `attachments/` 全清; 本次新切片强制进保留集 (排序只作用于其余条目,
防 backdated 报告时间把新切片当成「旧」而删掉)。删除失败按 SliceError 停手, 不静默跳过。
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

# 2b 去项目化: 路径 / 覆盖率口径全部来自外置配置, 本模块不内置项目路径。
# 由 commit.py 把生效配置注入这里; 缺省空配置 = 相关路径关闭(由调用方先判 full_gate_task)。
CFG: dict = {}
STAMP_RE = re.compile(r"^\d{2}-\d{2}-\d{2}-\d{4}$")
HEAD_RE = re.compile(r"^[0-9a-fA-F]{8,}$")
# 顶层切片名前缀: YY-MM-DD-HHMM- (定宽 = 时间序, 见计划 26-12-11-1024 S1)
SLICE_NAME_RE = re.compile(r"^\d{2}-\d{2}-\d{2}-\d{4}-.+\.md$")
_CONFINED_SEGMENT = re.compile(r"^[A-Za-z0-9_.-]+$")


class SliceError(RuntimeError):
    """报告无效 / 模板不一致 / 目标已存在 —— 原因恒为一行, 不静默绕过。"""


def _cfg(cfg: dict | None) -> dict:
    return CFG if cfg is None else cfg


def _rel_dir(cfg: dict) -> str:
    return str(cfg.get("baseline_dir") or "")


def _confined_dir(root: Path, rel: str) -> Path:
    """外置 baseline_dir 必须位于仓库根内的合法相对路径; 绝对路径 / .. 穿越 / 非法字符一律 SliceError。"""
    if not rel or ":" in rel or rel.startswith(("/", "\\")):
        raise SliceError(f"基线目录越界(须为仓库根内的相对路径): {rel!r}")
    parts = rel.replace("\\", "/").strip().split("/")
    if any(p in ("", ".", "..") or not _CONFINED_SEGMENT.fullmatch(p) for p in parts):
        raise SliceError(f"基线目录越界或含非法字符: {rel!r}")
    try:
        base = root.resolve()
        path = base.joinpath(*parts).resolve()
        path.relative_to(base)
    except (OSError, ValueError):
        raise SliceError(f"基线目录越界(解析后不在仓库根内): {rel!r}") from None
    if path == base:
        raise SliceError(f"基线目录不能是仓库根本身: {rel!r}")
    return path


def _report_rel(cfg: dict) -> str:
    return str(cfg.get("report_rel") or "")


def _template_rel(cfg: dict) -> str:
    return str(cfg.get("baseline_template") or "")


def _full_gate_task(cfg: dict) -> str:
    return str(cfg.get("full_gate_task") or "full")


def _coverage_label(cfg: dict) -> str:
    return str(cfg.get("coverage_label") or "statements")


def _non_negative(report: dict, key: str) -> int | float:
    """可选数值字段: 缺失默认 0; bool / 非 int|float / 负数一律一行原因 SliceError。

    不能让 `int()` / 比较在 render 处抛裸 ValueError(那会绕过 commit.py 的 SliceError 出口)。
    """
    value = report.get(key, 0)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise SliceError(f"报告字段 {key} 必须为非负数(bool / 非数值 / 负数无效): {value!r}")
    return value


def _validate(report: dict, cfg: dict | None = None) -> tuple[datetime, str, int | float, int | float, int | float]:
    """校验报告并返回 (报告时间, 原始 head, skipped, duration_s, missed); 失败都是一行 SliceError。

    F-07: coverage_required=false 时覆盖率字段(coverage_percent / statements / missed)可缺省或为 0,
    只守 passed > 0; true(缺省, 保本仓旧行为)时三者仍须 > 0。
    """
    cfg = _cfg(cfg)
    if not isinstance(report, dict):
        raise SliceError("闸门报告必须是 JSON 对象")
    if report.get("rc") != 0:
        raise SliceError(f"报告字段 rc 必须为 0: {report.get('rc')!r}")
    if report.get("failed") != 0:
        raise SliceError(f"报告字段 failed 必须为 0: {report.get('failed')!r}")
    required = ("coverage_percent", "passed", "statements") if cfg.get("coverage_required", True) else ("passed",)
    for key in required:
        value = report.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            raise SliceError(f"报告字段 {key} 缺失或 <= 0: {value!r}")
    skipped = _non_negative(report, "skipped")
    duration = _non_negative(report, "duration_s")
    missed = _non_negative(report, "missed")
    ts = report.get("ts")
    if not isinstance(ts, str):
        raise SliceError(f"报告字段 ts 缺失或非字符串: {ts!r}")
    try:
        when = datetime.fromisoformat(ts)
    except ValueError:
        raise SliceError(f"报告字段 ts 无法解析: {ts!r}") from None
    head = report.get("head")
    if not isinstance(head, str) or not HEAD_RE.fullmatch(head):
        raise SliceError(f"报告字段 head 缺失或不是至少 8 位十六进制: {head!r}")
    return when, head, skipped, duration, missed


def _minute_stamp(when: datetime, stamp: str | None) -> tuple[str, datetime]:
    """(文件名分钟戳, 可见基线时间对应的时间); `stamp` 语义见模块 docstring。"""
    if stamp is None:
        return when.strftime("%y-%m-%d-%H%M"), when
    if not isinstance(stamp, str):
        raise SliceError(f"stamp 必须是字符串或 None: {stamp!r}")
    try:
        parsed = datetime.fromisoformat(stamp)
    except ValueError:
        if not STAMP_RE.fullmatch(stamp):
            raise SliceError(f"stamp 不是分钟戳或 ISO datetime: {stamp!r}") from None
        return stamp, when
    return parsed.strftime("%y-%m-%d-%H%M"), parsed


def render(report: dict, *, root: Path, stamp: str | None = None, cfg: dict | None = None) -> tuple[str, str]:
    """返回 (仓库根相对路径, 正文); 报告无效或模板不一致即抛 SliceError。"""
    cfg = _cfg(cfg)
    when, head, skipped, duration, missed = _validate(report, cfg)
    minute, visible = _minute_stamp(when, stamp)
    rel_dir = _rel_dir(cfg)
    template_rel = _template_rel(cfg)
    if not rel_dir or not template_rel:
        raise SliceError("基线目录或模板未配置(baseline_dir / baseline_template)")
    _confined_dir(root, rel_dir)  # F19: 越界即拒, 绝不渲染/落盘到仓库外
    rel = f"{rel_dir}/{minute}-auto-{head[:8].lower()}.md"

    template = root / template_rel
    try:
        text = template.read_text(encoding="utf-8")
    except OSError:
        raise SliceError(f"读基线模板失败: {template_rel}") from None

    reason = str(report.get("reason") or "").strip()
    passed = report["passed"]
    label = _coverage_label(cfg)
    label_value = report.get(label)
    if label_value is None:
        label_value = report.get("statements", 0)
    numbers = [
        f'- command: `commands run {_full_gate_task(cfg)}` (提交闸门同款; reason={reason})',
        f"- 汇总: `{passed} passed, {skipped} skipped in {duration}s`" + (" (failed=0)" if "failed" in report else ""),
        f"- coverage: `{report.get('coverage_percent', 0)}%` "
        f"({label} `{label_value}`, missed `{missed}`)",
        f"- HEAD: `{head}`",
    ]
    if report.get("branch"):
        numbers.append(f"- branch: `{report['branch']}`")

    values = {
        "TOTAL": f"{passed} passed + {skipped} skipped",
        "TITLE": reason,
        "SUMMARY": f"提交链自动生成 · {reason}",
        "TIME": visible.strftime("%Y-%m-%d %H:%M"),
        "NUMBERS": "\n".join(numbers),
    }
    content = text
    for key, value in values.items():
        content = content.replace(f"@@{key}@@", str(value))
    if "@@" in content:
        raise SliceError("渲染后仍有 @@ 占位符 (模板与渲染字段不同步)")
    if "本改动面" in content:
        raise SliceError("渲染后仍含「本改动面」(模板未随 S3a 改造)")
    return rel, content


def write(report: dict, *, root: Path, cfg: dict | None = None) -> str:
    """渲染并一次落盘, 返回相对路径; 目标已存在即拒写 (不覆盖)。"""
    rel, content = render(report, root=root, cfg=cfg)
    target = root / rel
    if target.exists():
        raise SliceError(f"切片已存在, 拒绝覆盖: {rel}")
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
    except FileExistsError:
        raise SliceError(f"切片已存在, 拒绝覆盖: {rel}") from None
    return rel


def auto_attach(*, root: Path, full_gate_hit: bool, full_gate_reused: bool = False,
                drop_baseline_slice: bool = False, cfg: dict | None = None) -> tuple[str | None, str]:
    """真跑 full → 落切片; 未命中闸门 / 命令层复用 / 选择化轮 → 跳过且不读报告。

    `full_gate_reused` 来自 full 闸门自己写的报告 `reused` 字段(commit.py 只读不判):
    复用轮保留上一轮真跑的数字, 再落一条同内容切片毫无意义。默认 False = 旧报告口径(真跑)。
    `drop_baseline_slice`(S5/D12)由 commit.py 从闸门报告读出: 选择化轮不当基线, 不落切片,
    返回空 path 让调用方连同 prune 一起跳过。默认 False = 旧报告口径(全量轮, 照常落盘)。
    """
    cfg = _cfg(cfg)
    full_task = _full_gate_task(cfg)
    report_rel = _report_rel(cfg)
    if not full_gate_hit:
        return None, f"[slice] 本批未触发 {full_task} 闸门, 不落切片"
    if full_gate_reused:
        return None, "[slice] 本轮命令层复用, 未真跑 full, 不落切片"
    if drop_baseline_slice:
        return None, "[slice] 选择化轮(不当基线), 不落切片"
    if not report_rel:
        raise SliceError("闸门报告路径未配置(report_rel)")
    try:
        raw = (root / report_rel).read_text(encoding="utf-8")
    except OSError:
        raise SliceError(f"闸门报告缺失或不可读: {report_rel}") from None
    try:
        report = json.loads(raw)
    except ValueError:
        raise SliceError(f"闸门报告不是合法 JSON: {report_rel}") from None
    rel = write(report, root=root, cfg=cfg)
    return rel, f"[slice] 已自动生成 {rel}"


def prune_slices(
    root: Path, keep_recent: int, *, new_slice: str | None = None, cfg: dict | None = None
) -> tuple[list[str], str]:
    """新切片写盘后机械裁剪: 顶层只留最新 keep_recent 条, attachments/ 全清。

    `root` 为仓库根; 顶层枚举 `baselines/` 下匹配 `YY-MM-DD-HHMM-*.md` 的文件, 按定宽文件名
    前缀(即时间序)排序取最新 `keep_recent` 条, 其余物理删除; `attachments/` 下全部文件无条件
    删除(归档口径已退役)。`new_slice` 是本次新切片的仓库根相对路径, 强制纳入保留集 ——
    排序只作用于其余条目, 防 backdated 报告时间把新切片误判成「旧」而删掉(计划 R2)。

    返回 (被删文件的仓库根相对路径列表 (POSIX 分隔符, 供 commit.py 直接 append 进 to_stage),
    一行日志)。keep_recent 必须是 int >= 1: 0 会连新切片一起删, 破坏「最新永不丢」, 一律
    SliceError; 删除抛 OSError(占锁/权限)同样按 SliceError 停手, 不静默跳过。重跑时已删路径
    不在枚举里, 不会二次删除(幂等)。
    """
    if isinstance(keep_recent, bool) or not isinstance(keep_recent, int) or keep_recent < 1:
        raise SliceError(
            f"keep_recent 必须是 >=1 的整数(bool / 非整数 / 0 / 负数无效): {keep_recent!r}"
        )

    cfg = _cfg(cfg)
    rel_dir = _rel_dir(cfg)
    if not rel_dir:
        raise SliceError("基线目录未配置(baseline_dir)")
    base = _confined_dir(root, rel_dir)  # F19: 裁剪同样 confined, 越界即 SliceError
    resolved_root = root.resolve()
    attach = base / "attachments"

    top = sorted(
        (p for p in base.iterdir() if p.is_file() and SLICE_NAME_RE.match(p.name)),
        key=lambda p: p.name,  # 定宽前缀 = 时间序
    ) if base.is_dir() else []

    # 保留集: 最新 keep_recent 条 + 本次新切片强制纳入(R2, 排序只作用于其余条目)
    keep = set(top[-keep_recent:])
    if new_slice:
        forced_name = Path(new_slice).name
        for p in top:
            if p.name == forced_name:
                keep.add(p)
                break

    victims_top = [p for p in top if p not in keep]
    victims_attach = sorted(
        (p for p in attach.rglob("*") if p.is_file()), key=lambda p: p.as_posix()
    ) if attach.is_dir() else []

    # F-08: 裁剪前先打印将删清单(此时文件仍在盘上) —— 删完才报数, 人来不及拦住误删。
    victims = victims_top + victims_attach
    if victims:
        print("[prune] 将删清单: " + ", ".join(p.relative_to(resolved_root).as_posix() for p in victims))

    deleted: list[str] = []
    for path in victims:
        try:
            path.unlink()
        except OSError as exc:
            raise SliceError(
                f"删除旧切片失败: {path.relative_to(resolved_root).as_posix()} ({exc})"
            ) from None
        deleted.append(path.relative_to(resolved_root).as_posix())

    line = (
        f"[prune] 删除 {len(deleted)} 条旧切片(顶层 {len(victims_top)} / "
        f"归档 {len(victims_attach)}), 保留最新 {len(keep)} 条"
    )
    return deleted, line
