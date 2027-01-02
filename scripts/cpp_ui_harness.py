#!/usr/bin/env python3
"""dev-only Playwright e2e harness: 真浏览器跑 C++ 后端(issue 26-12-30-1039)。

旧 `scripts/ui_harness.py` 起的是 Python 产品(真 `auto_qb.webui.create_app` + QbManager +
FakeClient); 本脚本是它的 **C++ 后端对等物**: 拉起步编译的 `auto-qb.exe` / `auto-qb` 原生
二进制, 挂一个进程内 FakeQb 供数, 灌入确定性合成夹具, 把生产前端 static 目录交给后端服务,
就绪后打印逐字契约行交给 Playwright `webServer.wait` 捕获, 长驻等子进程退出后收尾。

复用口径(不复制 Python 产品逻辑):
  * FakeQb / make_torrent / http_get / 重试清理 —— 直接复用
    `src-cpp/tools/webui_snapshot_fixtures.py`;
  * 取号只走 `tests/unit/_test_ports.py::free_port` 单点, 本脚本不另写 free_port 实现;
  * 配置形态对齐 fixtures 的 `config_text`(schema_version 8), 仅分组开启、本机免鉴权、一次性非空本地 token。

合成夹具的归组约定: 每对 (2k, 2k+1) 的 `name` / `content_path` / `root_path` /
`save_path` 全部相同 —— C++ `record_group_key` 由 save_path + 相对 content/root 路径 +
name 组成, 故 count 个种子恰好落成 ceil(count/2) 个组(探针实测 300 -> 300 种子 / 150 组)。

CLI:
  * `--torrents` 合成种子总数, 默认 300;
  * `--port` Web 端口, 默认 0 = OS 分配(禁止固定口 / E2E_PORT);
  * `--exe` 可选, 缺省按平台解析 `src-cpp/build/windows-msvc/auto-qb.exe`(Windows)或
    `src-cpp/build/linux-release/auto-qb`(POSIX), env `E2E_CPP_EXE` 覆盖。

退出语义: 就绪后阻塞等子进程退出; finally 里 terminate -> wait -> kill 自有子进程、
关闭 FakeQb、带重试清理临时目录。不做 shell taskkill(仅对自有 child 定点 terminate/kill)。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
# 取号单点(fixtures 模块同样插 tests/unit; 这里先插, 保证 import 顺序可预期)。
sys.path.insert(0, str(REPO_ROOT / "tests" / "unit"))
sys.path.insert(0, str(REPO_ROOT / "src-cpp" / "tools"))

import _test_ports as test_ports  # noqa: E402
import webui_snapshot_fixtures as fixtures  # noqa: E402

STATIC_DIR = REPO_ROOT / "src" / "auto_qb" / "webui" / "static"
READY_TIMEOUT = 60.0

# 子进程环境脱敏(denylist): 复制宿主全量环境后只剔除敏感键类, PATH/TEMP/SystemRoot 等
# OS 运行必需项原样保留 —— 原生二进制启动依赖这些标准变量, 用正向白名单容易因大小写/遗漏
# 把它们丢掉, 导致子进程初始化异常。proxy 类(含 userinfo 的 *_PROXY)整体剔除, 不进子进程。
_SENSITIVE_ENV_RE = re.compile(
    r"(token|password|passwd|passphrase|passkey|secret|credential|cookie|auth|bearer|jwt|"
    r"session|proxy|api[_-]?key|apikey|access[_-]?key|private[_-]?key)", re.IGNORECASE
)

# 日志尾脱敏: 键值对(token=.../password: "...")、Authorization/Bearer 凭据与 URL userinfo 三类。
_SENSITIVE_KV_RE = re.compile(
    r"(?i)(token|password|passwd|passphrase|passkey|secret|credential|cookie|auth|bearer|"
    r"api[_-]?key|apikey|access[_-]?key|private[_-]?key)(\s*[:=]\s*)\"?[^\s\"',}]+\"?"
)
_AUTH_HEADER_RE = re.compile(r"(?i)(authorization\s*:\s*)[^\n;]+")
_BEARER_RE = re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]+")
_URL_USERINFO_RE = re.compile(r"(?i)(https?://)[^@/\s]+:[^@/\s]+@")


def _sanitized_env() -> dict[str, str]:
    """构造子进程环境: 复制宿主环境, 命中敏感键名的变量一律剔除, 其余(含 OS 运行必需项)保留。"""
    env: dict[str, str] = {}
    for key, value in os.environ.items():
        if _SENSITIVE_ENV_RE.search(key):
            continue
        env[key] = value
    return env


def _redact_text(text: str) -> str:
    """脱敏日志片段: Authorization/Bearer 凭据、敏感键值与 URL userinfo 替换为 `[redacted]`(纯函数)。"""
    text = _URL_USERINFO_RE.sub(r"\1[redacted]@", text)
    text = _AUTH_HEADER_RE.sub(r"\1[redacted]", text)
    text = _BEARER_RE.sub("Bearer [redacted]", text)
    text = _SENSITIVE_KV_RE.sub(r"\1\2[redacted]", text)
    return text


# 轮转池(对齐旧 ui_harness 的观感分布: 列宽/状态/分类/标签不整齐, 更接近真机)。
_SIZES = [2 * 1024**3, 8 * 1024**3, 25 * 1024**3, 60 * 1024**3]
_STATES = ["stalledUP", "uploading", "downloading", "pausedUP", "pausedDL", "stalledDL", "checkingUP", "errored"]
_CATEGORIES = ["", "Movies", "TV", "Anime"]
_TAG_POOL = ["HHan", "seed-3D", "low-ratio", "hr-e2e"]


def expected_groups(count: int) -> int:
    """成对归组后的组数: ceil(count / 2)。"""
    return (count + 1) // 2


def build_synthetic_payload(count: int) -> dict:
    """构造确定性 maindata 夹具(rid=1 / full_update), 成对种子共享归组键四字段。

    返回形状对齐 FakeQb 消费的 sync/maindata:
    `{rid, full_update, torrents:{hash: row}, categories:{...}, tags:[...]}`。
    """
    torrents: dict[str, dict] = {}
    categories: dict[str, dict] = {}
    tags_seen: list[str] = []
    for i in range(count):
        pair = i // 2
        group_dir = f"/downloads/set{pair:03d}"
        name = (f"Some.Show.S01E{(pair % 24) + 1:02d}.1080p.WEB-DL.x265-GROUP{pair}")
        tag_list = [t for k, t in enumerate(_TAG_POOL) if (i >> k) & 1]
        category = _CATEGORIES[i % len(_CATEGORIES)]
        size = _SIZES[i % len(_SIZES)]
        hash_ = f"{i:040x}"
        torrents[hash_] = fixtures.make_torrent(
            hash_,
            name=name,
            state=_STATES[i % len(_STATES)],
            category=category,
            tags=",".join(tag_list),
            save_path=group_dir,
            root_path=group_dir,
            content_path=f"{group_dir}/content.mkv",
            size=size,
            total_size=size,
            dlspeed=1024 * (i % 900),
            upspeed=1024 * (i % 400),
        )
        if category and category not in categories:
            categories[category] = {"savePath": group_dir}
        for tag in tag_list:
            if tag not in tags_seen:
                tags_seen.append(tag)
    return {
        "rid": 1,
        "full_update": True,
        "torrents": torrents,
        "categories": categories,
        "tags": tags_seen,
    }


def _config_text(qb_port: int, web_port: int, data_dir: Path, token: str) -> str:
    """生成临时工作目录的 config.yml(纯函数, 便于单测)。

    分组开启 / 本机免鉴权 / 一次性本地 token / 通知关闭; qb 指向 FakeQb 端口, web 绑实端口。
    token 非空: 即使后端误绑非回环地址, 控制面也需凭据, 不随监听面裸奔。
    """
    return f"""config:
    schema_version: 8
    qbittorrent:
        host: 127.0.0.1
        port: {qb_port}
        username: ""
        password: ""
    data_dir: "{data_dir.as_posix()}"
    main_tick: 2S
    sync_interval: 2S
    state_save_interval: 30S
    interval: 60S
    log:
        level: INFO
    grouping:
        enabled: true
    web:
        enabled: true
        host: 127.0.0.1
        port: {web_port}
        token: "{token}"
        skip_local_verify: true
    notify:
        enabled: false
"""


def resolve_exe(explicit: str | None = None) -> Path:
    """定位 C++ 二进制: `--exe` > env `E2E_CPP_EXE` > 平台默认; 缺失响亮报错。"""
    raw = explicit or os.environ.get("E2E_CPP_EXE")
    if raw:
        candidate = Path(raw)
    else:
        rel = ("src-cpp/build/windows-msvc/auto-qb.exe" if os.name == "nt" else "src-cpp/build/linux-release/auto-qb")
        candidate = REPO_ROOT / rel
    if not candidate.is_file():
        raise RuntimeError(
            f"[harness] C++ 可执行文件不存在: {candidate}\n"
            "  NEXT: 先构建 C++ 后端(commands run cpp.build); 探针口径 "
            "src-cpp/build/<平台>/auto-qb[.exe], 或用 E2E_CPP_EXE 指定现成产物"
        )
    return candidate


def _wait_ready(
    base: str, count: int, expect_groups: int, proc: subprocess.Popen, timeout: float = READY_TIMEOUT
) -> bool:
    """轮询 /api/status(免 token)直到首帧同步完成且计数/归组/暂停态达标。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return False
        status, _, body = fixtures.http_get(base + "/api/status", timeout=3)
        if status == 200:
            try:
                data = json.loads(body)
            except (ValueError, UnicodeDecodeError):
                data = {}
            if (
                data.get("search_rev", 0) >= 1 and data.get("torrents") == count and
                data.get("groups") == expect_groups and data.get("paused") is False
            ):
                return True
        time.sleep(0.05)
    return False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="dev-only C++ backend e2e harness (issue 26-12-30-1039)")
    ap.add_argument("--torrents", type=int, default=300, help="合成种子总数")
    ap.add_argument("--port", type=int, default=0, help="Web 端口(默认 0 = OS 分配; 多 clone 下禁止固定口)")
    ap.add_argument("--exe", default=None, help="C++ 可执行文件路径(缺省按平台解析; env E2E_CPP_EXE 覆盖)")
    args = ap.parse_args(argv)

    if args.torrents <= 0:
        ap.error("--torrents 须为正整数")

    web_port = args.port if args.port > 0 else test_ports.free_port()
    try:
        exe = resolve_exe(args.exe)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if not STATIC_DIR.is_dir():
        print(f"[harness] 前端静态目录不存在: {STATIC_DIR}", file=sys.stderr)
        return 2

    payload = build_synthetic_payload(args.torrents)
    expect_groups = expected_groups(args.torrents)
    web_token = secrets.token_urlsafe(24)

    work = Path(tempfile.mkdtemp(prefix="aqb-cpp-e2e-"))
    data_dir = work / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    log_path = work / "product.log"
    cfg_path = work / "config.yml"

    proc: subprocess.Popen | None = None
    log_file = None
    try:
        with fixtures.FakeQb(payload) as qb:
            cfg_path.write_text(_config_text(qb.port, web_port, data_dir, web_token), encoding="utf-8")
            log_file = log_path.open("wb")
            env = _sanitized_env()
            env["PATH"] = str(exe.parent) + os.pathsep + env.get("PATH", "")
            env["AQB_WEB_STATIC_DIR"] = str(STATIC_DIR)
            # Enable the E2E-only traffic pump probe route in the C++ binary,
            # mirroring the Python ui_harness /__harness__/traffic_stream probe.
            env["AQB_E2E_PROBE"] = "1"
            proc = subprocess.Popen(
                [str(exe), str(cfg_path)],
                cwd=str(work),
                stdout=log_file,
                stderr=subprocess.STDOUT,
                env=env,
            )
            base = f"http://127.0.0.1:{web_port}"
            if not _wait_ready(base, args.torrents, expect_groups, proc):
                log_file.close()
                tail = _redact_text(log_path.read_text(encoding="utf-8", errors="replace")[-3000:])
                print(f"[harness] 后端 {READY_TIMEOUT:.0f}s 内未就绪:\n{tail}", file=sys.stderr)
                return 1
            # 捕获契约: 与 tests/e2e/harness.mjs 的 WAIT_STDOUT 逐字对应。
            print(f"[harness] {base}/", flush=True)
            proc.wait()
            return proc.returncode if proc.returncode else 0
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
        if log_file is not None:
            log_file.close()
        fixtures._remove_tree_with_retry(work)


if __name__ == "__main__":
    raise SystemExit(main())
