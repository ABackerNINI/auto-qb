"""RM02 主循环·调度·持久化 —— 八条真机用例(节拍/落盘/热重载/断连退避/兜底恢复)。

验证面对准冻结计划 plans/26-10-31-0927-plan-real-RM02.html §02 的七条代码映射:
interval 真节拍(qbmanager.run 双时间线)· 优雅退出落盘 · 非优雅终止丢失窗口(maybe_flush)·
热重载 L0/R 闸(apply_new_config)· queue_rebuilt 相位(has_named 幂等)·
连不上 qB 的节流与退避(RM01 拍板 D1 移交)· state 损坏恢复(store_recovery)。

基建: 节拍观测与断连注入走 `lib/proxy.py`(产品 <-> 副实例 之间的本机转发件);
进程起停复用 `lib/app.py` 的 AppProc/graceful 跑壳, 配置自带 main_tick/sync_interval/
state_save_interval 形参(指向代理端口或空端口时不能走 app.start 的 副实例 断言)。

跑法: `real.suite --slice RM02`(task id), 不要裸 pytest。真实种子全程非活跃(八条零种子)。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
import yaml

from lib import app, guard, instances, state as state_lib, torrent
from lib.net import local_host
from lib.proxy import TcpProxy
from lib.qb import QbError
from auto_qb.core.state_store import SHARDS

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

pytestmark = [
    pytest.mark.skipif(sys.platform != "win32", reason="本片断言含 Windows 特有语义(无控制台 SIGTERM/taskkill)"),
]

WORK = Path(__file__).resolve().parents[1] / ".work" / "rm02"
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 绕 HTTP_PROXY(127.0.0.1 不走代理)

# RM02-03 的确定性脏源: 1 枚 real-fake 假种子 + 1 条 interval 规则。规则每轮写 rule_traces,
# 给 maybe_flush 提供「脏片」; 不碰真实种子, announce 指本机死端口零外连。
DIRTY_TRACKER = "rm02fake"
DIRTY_RULESET = "rm02_rules"
DIRTY_TAG = "rm02-dirty"
DIRTY_HOST = local_host()

# ---------------------------------------------------------------- 基座


def case_dir(name: str) -> Path:
    d = WORK / name
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True, exist_ok=True)
    return d


def cleanup(case: Path) -> None:
    shutil.rmtree(case, ignore_errors=True)


CONFIG_TEMPLATE = """\
config:
    schema_version: 8
    qbittorrent:
        host: 127.0.0.1
        port: {qb_port}
        username: ""
        password: ""
    data_dir: "{data_dir}"
    main_tick: {main_tick}
    sync_interval: {sync_interval}
    state_save_interval: {state_save_interval}
    interval: {interval}
    log:
        level: INFO
    grouping:
        enabled: false
    web:
        enabled: {web_enabled}
        host: 127.0.0.1
        port: {web_port}
        skip_local_verify: true
    notify:
        enabled: false
"""


def write_cfg(
    case: Path,
    qb_port: int | None = None,
    web_enabled: bool = False,
    main_tick: str = "2S",
    sync_interval: str = "1.5S",
    state_save_interval: str = "120S",
    interval: str = "60S",
) -> Path:
    """生成临时配置(schema_version: 8)。qb_port 可指向代理端口/空端口 —— 那两种形态
    过不了 app.start 的 副实例 断言, 所以本片用下面的 start() 代替, 安全面自己复核。"""
    if qb_port is None:
        qb_port = app.QB_PORT
    data_dir = (case / "data").as_posix()
    cfg = case / "config.yml"
    cfg.write_text(
        CONFIG_TEMPLATE.format(
            qb_port=qb_port,
            data_dir=data_dir,
            main_tick=main_tick,
            sync_interval=sync_interval,
            state_save_interval=state_save_interval,
            interval=interval,
            web_enabled="true" if web_enabled else "false",
            web_port=app.free_port(),
        ),
        encoding="utf-8",
    )
    text = cfg.read_text(encoding="utf-8")
    if f"port: {instances.PRIMARY}" in text:
        raise AssertionError(f"配置指向了 {instances.PRIMARY}(真实种子), 拒跑: {cfg}")
    if "schema_version: 8" not in text:
        raise AssertionError(f"配置缺 schema_version: 8(会触发迁移改写), 拒跑: {cfg}")
    return cfg


def start(
    cfg: Path,
    case: Path,
    *,
    dry_run: bool = False,
    graceful_after: float | None = None,
    extra_args: list[str] | None = None
) -> app.AppProc:
    """起产品进程(复用 lib/app.py 的跑壳与 AppProc, 只绕过 副实例 断言 —— 配置已自查)"""
    if graceful_after is not None:
        cmd = [str(app.PY), str(app._graceful_runner(case)), str(cfg), str(graceful_after)]
    else:
        cmd = [str(app.PY), "-m", "auto_qb", str(cfg)]
    if dry_run:
        cmd.append("--dry-run")
    if extra_args:
        cmd.extend(extra_args)
    popen = subprocess.Popen(
        cmd,
        cwd=str(app.ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env={
            **os.environ, "PYTHONIOENCODING": "utf-8"
        },
    )
    return app.AppProc(popen, case, cfg)


_TS_RE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3}) \[(\w+)\]", re.M)


def log_records(case: Path) -> list[tuple[float, str, str]]:
    """日志按记录切分(多行 ERROR 的 traceback 只算首行): [(ts, level, line)]"""
    text = app.read_log(case)
    out = []
    for m in _TS_RE.finditer(text):
        end = text.find("\n", m.start())
        line = text[m.start():end if end != -1 else None]
        t = time.mktime(time.strptime(m.group(1)[:19], "%Y-%m-%d %H:%M:%S")) + int(m.group(1)[20:]) / 1000.0
        out.append((t, m.group(2).upper(), line))
    return out


def records_in(case: Path, t0: float, t1: float) -> list[tuple[float, str, str]]:
    return [r for r in log_records(case) if t0 <= r[0] <= t1]


def web_req(port: int, method: str, path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        method=method,
        data=json.dumps(body).encode("utf-8") if body is not None else None,
    )
    if body is not None:
        req.add_header("Content-Type", "application/json")
    with _OPENER.open(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def sync_gaps(proxy: TcpProxy, window: float, skip: int = 1, since: float | None = None) -> list[float]:
    """采集 window 秒的 sync/maindata 请求间隔(默认跳过切换过渡的第 1 个间隔)。

    since: 只统计该时刻之后的请求(热重载前后对比用, 免得把变更前的历史间隔算进新窗口)。"""
    start = since if since is not None else time.time()
    end = start + window
    ts: list[float] = []
    while time.time() < end:
        ts = [t for t in proxy.sync_times() if t >= start]
        time.sleep(0.3)
    return [b - a for a, b in zip(ts, ts[1:])][skip:]


# ---------------------------------------------------------------- RM02-03 脏源基座


def _qbfake():
    return instances.make(instances.SECONDARY)


def _tags_of(t: dict) -> set[str]:
    return {x.strip() for x in (t.get("tags") or "").split(",") if x.strip()}


def _wait_until(fn, timeout: float, desc: str) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if fn():
            return
        time.sleep(0.5)
    raise AssertionError(f"等待超时({timeout}s): {desc}")


def _inject_dirty_rules(cfg: Path) -> None:
    """把配置补成「假种子绑定 interval 规则」—— 规则每轮写 rule_traces, 脏源确定。"""
    tree = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    conf = tree["config"]
    conf["trackers"] = {
        DIRTY_TRACKER: {
            "domains": [DIRTY_HOST],
            "rules": [f"@{DIRTY_RULESET}"],
        }
    }
    conf[DIRTY_RULESET] = {
        "dirty": {
            "trigger": "interval",
            "actions": [{
                "add_tags": [DIRTY_TAG]
            }],
        }
    }
    cfg.write_text(yaml.safe_dump(tree, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _seed_dirty(qb, case: Path) -> str:
    """加一枚暂停的 real-fake 假种子(零数据/zero traffic), 返回 infohash。"""
    savepath = case / "seed"
    savepath.mkdir(parents=True, exist_ok=True)
    raw, ih = torrent.build_stream(
        "rm02dirty.bin", 256 * 1024, "random", "rm02dirty", f"http://{DIRTY_HOST}:1/announce"
    )
    for attempt in range(4):
        try:
            qb.add_torrent(raw, str(savepath), paused=True, tags=guard.REAL_FAKE_TAG, infohash_hint=ih)
            return ih
        except QbError as e:
            if "409" not in str(e):
                raise
            stale = qb.torrent(ih)
            if stale is None:
                time.sleep(1.5)
                continue
            qb.delete(stale["hash"], delete_files=True)
            _wait_until(lambda: qb.torrent(ih) is None, 15, f"409 旧副本删除未生效: {ih[:8]}")
    raise AssertionError(f"add 持续 409: {ih[:8]}")


def _cleanup_fakes(qb) -> None:
    for t in qb.torrents():
        if guard.REAL_FAKE_TAG not in _tags_of(t):
            continue
        qb.delete(t["hash"], delete_files=True)
        try:
            qb.remove_tags(t["hash"], guard.REAL_FAKE_TAG)
        except QbError:  # 种子已删时该调用无害失败
            pass
    _wait_until(
        lambda: not [t for t in qb.torrents() if guard.REAL_FAKE_TAG in _tags_of(t)],
        15,
        "real-fake 清理后仍有残留",
    )


# ---------------------------------------------------------------- RM02-01


def test_rm02_01_interval_cadence():
    """[RM02-01] interval 真节拍: 同步线请求周期与 sync_interval 一致, 无死段无空转

    前置: 副实例(SECONDARY)在线空库; 本地 TCP 代理(39000-39999 探空端口, 转发到副实例);
          配置 schema_version: 8、qB 地址指代理、main_tick=2S/sync_interval=1.5S、非 dry-run。
    副作用: 无(对 qB 零写, 只读快照请求; 用例目录随收尾删除)。
    回滚: 停进程 + 关代理 + 删用例目录。
    失败判据: 同步线请求间隔中位数偏离 1.5s 超出 +-20%; 或出现 >4.5s 的无请求死段;
              或请求频率达到主循环节流空转回归特征(25s 内数百次 = 空转, 2026-09-14 同型)。
    """
    case = case_dir("rm02_01")
    px = TcpProxy(app.QB_PORT, port=app.free_port())
    px.start()
    p = None
    try:
        cfg = write_cfg(case, qb_port=px.port)
        p = start(cfg, case)
        assert p.wait_log("启动 qB 管理器", 40), f"进程没起来:\n{p.log()[-800:]}"
        assert px.wait_requests(6, 30), f"30s 内没有请求经代理到达副实例:\n{p.log()[-600:]}"

        gaps = sync_gaps(px, window=26.0)
        sync = px.sync_times()
        assert len(gaps) >= 6, f"26s 内同步线请求过少({len(sync)} 次), 间隔序列无法判读: {px.requests()[:8]}"
        med = statistics.median(gaps)
        assert 1.2 <= med <= 1.8, f"同步线节拍中位数 {med:.2f}s 偏离 1.5s 超出 +-20%: gaps={gaps}"
        assert max(gaps) <= 4.5, f"出现 >4.5s 的无请求死段(3 个 sync_interval): gaps={gaps}"
        total = len(px.requests())
        assert total < 300, f"25s+ 内总请求数 {total} —— 主循环节流空转回归特征(数百次/秒级)"
    finally:
        if p is not None:
            p.stop()
        px.stop()
        cleanup(case)


# ---------------------------------------------------------------- RM02-02


def test_rm02_02_graceful_exit_saves_state():
    """[RM02-02] 优雅退出落盘: manifest + 5 片退出即写 + 锁 meta 清干净; 红验: dry-run 不写

    前置: 直连 副实例(不经代理); 非 dry-run; 进程内按 graceful_after=12s 自投 SIGTERM
          (存活期采样窗口 10s, 必须早于自投时刻, 否则退出落盘归因不成立);
          启动前 state.json / 分片目录都不存在(fresh 目录)。
    副作用: 用例目录写 <state_file>.d/manifest.json + 5 片 + state.lock(随目录清理); 副实例 零写。
    回滚: 进程已自行退出; 删用例目录。
    失败判据: 日志无优雅退出锚(非托管模式 SIGTERM 经 KeyboardInterrupt 走 run() 的
              except KeyboardInterrupt ->「停止」一行; 托管模式才是「收到停止信号, 退出主循环」)
              / 退出码非 0 / manifest 或分片没落盘 / 分片名不齐、不可解析或指纹与 manifest 不符
              / 退出后 generation 未超过存活期(启动物化写 gen=1, 退出 flush_all 必须严格推进,
              否则退出落盘断言会被启动物化掩盖) / manifest mtime 未超过存活期 / 5 片 .bak 缺失
              或内容不等于启动物化的 v1 片(首退 flush_all 的 keep_backup 语义) / state.lock.meta.json 残留;
              红验: 同法 dry-run 跑一遍必须**不写** legacy 单文件也不建分片目录
              (否则「非 dry-run 才落盘」断言恒绿)。
    """
    case = case_dir("rm02_02")
    try:
        cfg = write_cfg(case)  # 直连 副实例, web 关
        state_json = state_lib.state_file(case)
        meta = case / "data" / "state.lock.meta.json"
        assert not state_json.exists(), "fresh 目录里不该有 legacy state.json, 用例前提不成立"
        assert not state_lib.manifest_path(case).exists(), "fresh 目录里不该有 manifest, 用例前提不成立"
        assert not state_lib.shard_dir(case).exists(), "fresh 目录里不该有分片目录, 用例前提不成立"

        t_start = time.time()
        p = start(cfg, case, graceful_after=12.0)
        # 存活期持续采样启动物化写出的 generation / mtime / v1 片内容: 退出 flush_all 必须让
        # generation 严格推进且 manifest 重写, 否则「退出即写」的断言会被启动物化单独满足。
        # 不首次见到 manifest 就 break —— 采到窗口结束, 防止启动期后续写盘让采样变陈旧。
        gen_alive = 0
        mtime_alive = 0.0
        v1_shards: dict[str, dict] = {}
        alive_deadline = time.time() + 10.0
        while time.time() < alive_deadline:
            assert p.alive(), f"进程在 12s 自投 SIGTERM 之前就退出了:\n{p.log()[-800:]}"
            if state_lib.manifest_path(case).is_file():
                gen_alive = max(gen_alive, state_lib.manifest_generation(case))
                mtime_alive = max(mtime_alive, state_lib.manifest_mtime(case))
                for name, path in state_lib.referenced_shard_map(case).items():
                    try:
                        data = json.loads(path.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
                        continue
                    if isinstance(data, dict):
                        v1_shards[name] = data
            time.sleep(0.2)
        assert p.alive(), "存活期采样窗口结束时进程已退出, 退出落盘归因不成立"
        assert gen_alive >= 1, \
            f"存活期启动物化没有写出 manifest(generation={gen_alive}):\n{p.log()[-800:]}"
        assert set(v1_shards) == set(SHARDS), \
            f"存活期启动物化没有写齐 5 片: {sorted(v1_shards)}"
        rc = p.wait(90)
        assert rc == 0, f"优雅退出退出码应为 0, 实际 {rc}; 日志尾部:\n{p.log()[-900:]}"
        stop_lines = [ln for _t, _lv, ln in log_records(case) if ln.rstrip().endswith("停止")]
        assert stop_lines, "日志没有优雅退出行(「停止」), 收尾路径可能没跑"

        manifest = state_lib.read_manifest(case)
        assert manifest, f"优雅退出后没有 manifest(非 dry-run 退出必须 save):\n{p.log()[-600:]}"
        assert manifest["generation"] > gen_alive, \
            (f"退出 flush_all 没有推进 generation(存活期 {gen_alive} -> 退出后 {manifest.get('generation')})"
             f" —— 退出落盘路径失效(上面的 manifest 只是启动物化写的)")
        assert manifest["generation"] >= 2, f"manifest generation 越界: {manifest}"
        shards = state_lib.referenced_shards(case)
        assert len(shards) == 5 and all(p.is_file() for p in shards), \
            f"优雅退出后 manifest 未引用齐 5 片: {[p.name for p in shards]}"
        problems = state_lib.verify_shards(case)
        assert not problems, f"退出落盘的分片不完整/与 manifest 不一致: {problems}"
        assert not state_json.exists(), "分片模式下 legacy state.json 不该再出现(应只留 .pre-shard 留档)"
        assert state_lib.manifest_mtime(case) > mtime_alive, \
            "manifest 没在退出时重写(mtime 未超过存活期最后一次观测)"
        state = state_lib.read_state(case, strict=True)
        assert isinstance(state, dict) and "schema_version" in state, \
            f"严格双读回来的落盘状态不是带版本章的 dict: {str(state)[:120]}"
        # 分片后启动物化已先写出 5 片 v1, 首次优雅退出 flush_all 会把 v1 各片复制成 .bak
        # (keep_backup 语义) —— 逐片断言 .bak 存在且内容等于存活期采到的 v1 片。
        for name in SHARDS:
            bak = state_lib.shard_backup(case, name)
            assert bak.is_file(), f"首次优雅退出后缺分片备份: {bak.name}"
            assert json.loads(bak.read_text(encoding="utf-8")) == v1_shards[name], \
                f"{name}.bak 不等于启动物化的 v1 片内容(keep_backup 语义失效)"
        assert not meta.exists(), "优雅退出后 state.lock.meta.json 残留(release 没走完)"
        del p

        # ---- 红验: dry-run 不落盘是设计口径 —— 对照必须真不写, 否则上面的断言恒绿
        case2 = case_dir("rm02_02_dry")
        cfg2 = write_cfg(case2)
        d = start(cfg2, case2, dry_run=True, graceful_after=5.0)
        try:
            rc2 = d.wait(90)
            assert rc2 == 0, f"dry-run 退出码 {rc2}; 日志:\n{d.log()[-600:]}"
            assert not state_lib.state_file(case2).exists(), \
                "红验失败: dry-run 也写了 legacy state.json —— 「非 dry-run 才落盘」断言从此恒绿"
            assert not state_lib.manifest_path(case2).exists(), \
                "红验失败: dry-run 也写了 manifest —— 「非 dry-run 才落盘」断言从此恒绿"
            assert not state_lib.shard_dir(case2).exists(), "红验失败: dry-run 也建了分片目录"
        finally:
            cleanup(case2)
    finally:
        cleanup(case)


# ---------------------------------------------------------------- RM02-03


def test_rm02_03_flush_window():
    """[RM02-03] D10 刷盘语义: 脏时按间隔推进 generation; 非脏 no-op 不重写 manifest

    前置: 配置 state_save_interval=30S(校验下限); 非 dry-run; 正向/红验腿直连 副实例;
          干净腿经本地 TCP 代理连 副实例(同步线请求作主循环活动锚, 证明跨过了 30s 到期点)。
          正向腿造 1 枚 real-fake 假种子 + interval 规则作确定性脏源; 干净腿零种子零规则;
          红验腿同样脏但 state_save_interval=0S。
    副作用: 用例目录 manifest + 分片多次改写; 正向腿进程被 taskkill /F /T 强杀。
    回滚: 删用例目录 + real-fake 种子(连数据)。
    失败判据: 75s 内 manifest generation 推进 <2(30s/60s 两次); kill 时距最后一次 manifest
              改写 > interval(30s)+裕量(10s); 任一观测窗口内进程自行退出(死亡不得冒充推进);
              干净腿破间隔后 manifest 内容/generation/mtime 任一变了(D10 no-op 失效), 或窗口内
              同步线请求停滞(主循环没在跑); 落盘分片严格校验(片名/可解析/指纹)不过;
              红验腿 interval=0 仍推进 generation(0=关语义丢失)。
    注: 分片后「启动即物化」会写一次 manifest, 因此 0=关/非脏断言不能再看 state.json 是否
        出现, 要看启动物化之后 generation / manifest 是否再推进。
    """
    case = case_dir("rm02_03")
    qb = _qbfake()
    try:
        # ---- 正向: 脏源持续存在 -> 每 30s 提交一次脏片, generation 至少推进两次
        ih = _seed_dirty(qb, case)
        cfg = write_cfg(case, state_save_interval="30S")
        _inject_dirty_rules(cfg)
        p = start(cfg, case)
        try:
            assert p.wait_log("启动 qB 管理器", 40), f"进程没起来:\n{p.log()[-800:]}"
            assert p.wait_log("加载规则 1 条(启用 1 条)", 40), f"规则没加载上:\n{p.log()[-800:]}"
            _wait_until(lambda: DIRTY_TAG in _tags_of(qb.torrent(ih) or {}), 25, "脏源规则未命中(前提不成立)")
            _wait_until(lambda: state_lib.manifest_generation(case) >= 1, 20, "启动物化没有写出 manifest")

            advances: list[int] = []
            last_gen = state_lib.manifest_generation(case)
            deadline = time.time() + 75.0
            while time.time() < deadline:
                assert p.alive(), "正向腿进程在 75s 观测窗口内提前退出(死亡不得冒充周期推进)"
                gen = state_lib.manifest_generation(case)
                if gen > last_gen:
                    advances.append(gen)
                    last_gen = gen
                time.sleep(1.0)
            assert len(advances) >= 2, \
                f"75s 运行期 generation 只推进 {len(advances)} 次(预期 >=2): {advances}"
            assert p.alive(), "正向腿进程在 kill 之前已自行退出, 丢失窗口断言不成立"
            state = state_lib.read_state(case, strict=True)
            assert state is not None, "正向腿落盘分片严格校验不通过(片坏/指纹不符)"
            assert f"{DIRTY_RULESET}.dirty:{ih}" in (state.get("rule_traces") or {}), \
                "落盘分片里没有脏源的 rule_traces(generation 推进可能来自别的写点)"

            kill_ts = time.time()
            p.kill()
            assert not p.alive(), "taskkill 后进程还活着"
            loss = kill_ts - state_lib.manifest_mtime(case)
            assert loss <= 40.0, \
                f"丢失窗口 {loss:.0f}s 超过 state_save_interval(30s)+裕量(10s)"
        finally:
            if p.alive():
                p.kill()
        del p
        _cleanup_fakes(qb)

        # ---- 非脏 no-op: 干净实例破间隔后不得重写 manifest(D10)
        case2 = case_dir("rm02_03_clean")
        px = TcpProxy(app.QB_PORT, port=app.free_port())
        px.start()
        cfg2 = write_cfg(case2, qb_port=px.port, state_save_interval="30S")
        p2 = start(cfg2, case2)
        try:
            assert p2.wait_log("启动 qB 管理器", 40), f"干净腿进程没起来:\n{p2.log()[-800:]}"
            _wait_until(lambda: state_lib.manifest_generation(case2) >= 1, 20, "干净腿启动物化没有写出 manifest")
            # 主循环活动锚: 同步线经代理持续有请求, 证明主循环在真跑(不是启动阻塞/卡死), 40s
            # 窗口从启动后起算必然跨过 30s 的 next_flush_at 到期点, D10 no-op 结论才不空转。
            assert px.wait_requests(6, 30), f"干净腿同步线没有请求(主循环没在跑):\n{p2.log()[-600:]}"
            gen0 = state_lib.manifest_generation(case2)
            blob0 = state_lib.manifest_path(case2).read_bytes()
            mtime0 = state_lib.manifest_mtime(case2)
            n_req0 = len(px.requests())
            deadline = time.time() + 40.0
            while time.time() < deadline:
                assert p2.alive(), "干净腿进程在 40s 破间隔窗口内提前退出, D10 no-op 结论不成立"
                assert state_lib.manifest_generation(case2) == gen0, \
                    f"非脏 + 破间隔却推进了 generation({gen0} -> {state_lib.manifest_generation(case2)}): D10 no-op 失效"
                assert state_lib.manifest_path(case2).read_bytes() == blob0, \
                    "非脏 + 破间隔却重写了 manifest: D10 no-op 失效"
                assert state_lib.manifest_mtime(case2) == mtime0, \
                    "非脏 + 破间隔却重写了 manifest(内容相同但 mtime 变了): D10 no-op 失效"
                time.sleep(1.0)
            n_req1 = len(px.requests())
            assert n_req1 - n_req0 >= 5, \
                (f"干净腿 40s 窗口内同步线只新增 {n_req1 - n_req0} 次请求 —— 主循环没持续跑, "
                 f"D10 no-op 结论不成立")
        finally:
            if p2.alive():
                p2.kill()
            px.stop()
            cleanup(case2)

        # ---- 红验: interval=0(关闭)时脏源仍在写, 但不得推进 generation
        case3 = case_dir("rm02_03_off")
        ih3 = _seed_dirty(qb, case3)
        cfg3 = write_cfg(case3, state_save_interval="0S")
        _inject_dirty_rules(cfg3)
        p3 = start(cfg3, case3)
        try:
            assert p3.wait_log("启动 qB 管理器", 40), f"红验进程没起来:\n{p3.log()[-800:]}"
            assert p3.wait_log("加载规则 1 条(启用 1 条)", 40), f"红验规则没加载上:\n{p3.log()[-800:]}"
            _wait_until(lambda: DIRTY_TAG in _tags_of(qb.torrent(ih3) or {}), 25, "红验脏源规则未命中(前提不成立)")
            _wait_until(lambda: state_lib.manifest_generation(case3) >= 1, 20, "红验启动物化没有写出 manifest")
            gen0 = state_lib.manifest_generation(case3)
            deadline = time.time() + 45.0
            while time.time() < deadline:
                assert p3.alive(), "红验腿进程在 45s 窗口内提前退出, 0=关结论不成立"
                assert state_lib.manifest_generation(case3) == gen0, (
                    f"红验失败: state_save_interval=0 仍推进 generation({gen0} -> "
                    f"{state_lib.manifest_generation(case3)}) —— 0=关语义丢失, 主断言作废"
                )
                time.sleep(1.0)
            state3 = state_lib.read_state(case3, strict=True)
            assert state3 is not None, "红验腿落盘分片严格校验不通过(片坏/指纹不符)"
            assert not (state3.get("rule_traces") or {}), \
                "红验失败: interval=0 却把脏源 trace 刷进了分片 —— 0=关语义丢失"
        finally:
            if p3.alive():
                p3.kill()
            cleanup(case3)
    finally:
        _cleanup_fakes(qb)
        cleanup(case)


# ---------------------------------------------------------------- RM02-04


def test_rm02_04_hot_reload_l0_and_rgate():
    """[RM02-04] 热重载: L0 键(main_tick/sync_interval)即时生效 + R 闸(data_dir)拒绝

    前置: 代理基座(产品 <-> 代理 <-> 副实例) + WEB 启用(非 dry-run); 基线节拍 1.5s。
    副作用: 运行期经 PUT /api/config 改写用例目录的临时配置文件。
    回滚: 停进程 + 关代理 + 删用例目录。
    失败判据: 提交 main_tick/sync_interval 变更后代理观测同步线节拍未变(2.5s 期望);
              提交 data_dir 变更未被拒(响应缺 restart_required 或磁盘被写穿); 进程意外退出。
    """
    case = case_dir("rm02_04")
    px = TcpProxy(app.QB_PORT, port=app.free_port())
    px.start()
    p = None
    try:
        cfg = write_cfg(case, qb_port=px.port, web_enabled=True)
        web_port = int(re.search(r"port: (\d+)", cfg.read_text(encoding="utf-8").split("web:")[1]).group(1))
        p = start(cfg, case)
        assert p.wait_web(40), f"WEB 没起来:\n{p.log()[-800:]}"
        assert px.wait_requests(6, 30), f"代理上没有同步线请求:\n{p.log()[-600:]}"

        base = sync_gaps(px, window=12.0)
        assert base and 1.2 <= statistics.median(base) <= 1.8, \
            f"基线同步线节拍不是 1.5s: {base}"

        # ---- L0: 节拍键变更即时生效(主循环每轮现读)
        tree = web_req(web_port, "GET", "/api/config")["tree"]
        assert tree["config"]["main_tick"] and tree["config"]["sync_interval"], f"树里没有节拍键: {tree['config'].keys()}"
        tree["config"]["main_tick"] = "4S"
        tree["config"]["sync_interval"] = "2.5S"
        resp = web_req(web_port, "PUT", "/api/config", {"tree": tree})
        assert resp.get("applied") is True, f"PUT 未应用: {resp}"
        assert not resp.get("restart_required"), f"节拍键不该触发重启闸: {resp}"
        assert "main_tick" in resp.get("changes", []) and "sync_interval" in resp.get("changes", []), \
            f"变更清单没含节拍键: {resp}"

        post = sync_gaps(px, window=17.0, skip=2, since=time.time())  # 跳过切换过渡的两个间隔
        assert len(post) >= 3 and 2.0 <= statistics.median(post) <= 3.0, \
            f"热重载后同步线节拍未变为 2.5s(期望区间 2.0-3.0): {post}"

        # ---- R 闸: data_dir 变更必须被拒且磁盘不被写穿
        tree2 = web_req(web_port, "GET", "/api/config")["tree"]
        old_dd = tree2["config"]["data_dir"]
        assert old_dd == (case / "data").as_posix(), f"GET 树里的 data_dir 与预期不符: {old_dd}"
        tree2["config"]["data_dir"] = (case / "data2").as_posix()
        resp2 = web_req(web_port, "PUT", "/api/config", {"tree": tree2})
        assert "data_dir" in (resp2.get("restart_required") or []), \
            f"R 闸丢失: data_dir 变更未被报 restart_required: {resp2}"
        text = cfg.read_text(encoding="utf-8")
        assert f"data_dir: \"{old_dd}\"" in text, "磁盘配置的 data_dir 被改写了(R 级字段必须回退旧值)"
        assert "data2" not in text, "data2 写穿到了磁盘"
        assert p.alive(), "R 闸拒绝动作把进程带走了"
        n0 = len(px.requests())
        assert px.wait_requests(n0 + 2, 15), "R 闸提交后同步线停摆 —— 内核可能被打断"
    finally:
        if p is not None:
            p.stop()
        px.stop()
        cleanup(case)


# ---------------------------------------------------------------- RM02-05


def test_rm02_05_queue_rebuilt_idempotent():
    """[RM02-05] queue_rebuilt 相位: 连续两次 L2 重建, 全局任务不重不丢; 负向对照: 无认领段不无中生有

    前置: 直连 副实例 + WEB 启用; 经 PUT /api/config 改 interval(rules 模块认领段)触发
          L2 重建, 连续两次。
    副作用: 运行期改写用例目录的临时配置文件(interval 60S->61S->62S)。
    回滚: 停进程 + 删用例目录。
    失败判据: 第二次重建后「创建全局任务 N 个」的 N 翻倍(has_named 幂等被打穿); 或
              重建后全局任务消失(该日志不再出现); 或 L2 重建路径根本没走
              (「应用结构级配置变更」缺行, 测试空转)。
              对照腿(无认领段最小配置): 除 traffic_snapshot_refresh 外出现任何其它全局任务
              / 单行 N>1 —— 重建逻辑无中生有。
    注(档位 L3, 26-11-01 漂移轮 D2): 计划原拟对照 = 「创建全局任务 0 行」; 实测最小配置下
    启动期恒有 1 行「创建全局任务 1 个: ['internal:traffic_snapshot_refresh']」—— 流量快照
    任务注册**无配置门槛**(模块注释明示"没配曲线也能看历史图", 结构性设计), 字面 0 行造法
    不成立(必然假红)。对照腿按等价口径落地: 无认领段(delete_tags/global_speed_limit_curve
    均缺省)的最小配置下, 重建路径除该无门槛快照任务外必须 0 行 0 异种任务; 重建凭空造出
    维护/曲线任务(无中生有)或过滤打穿(N>1)时对照红。
    """
    case = case_dir("rm02_05")
    p = None
    try:
        cfg = write_cfg(case, web_enabled=True)
        web_port = int(re.search(r"port: (\d+)", cfg.read_text(encoding="utf-8").split("web:")[1]).group(1))
        p = start(cfg, case)
        assert p.wait_web(40), f"WEB 没起来:\n{p.log()[-800:]}"

        def task_lines() -> list[str]:
            return [ln for _t, _lv, ln in log_records(case) if "创建全局任务" in ln]

        assert p.wait_log("创建全局任务", 40), f"启动期没有全局任务注册日志:\n{p.log()[-800:]}"
        assert len(task_lines()) == 1, f"启动期「创建全局任务」应为 1 行, 实际 {len(task_lines())}: {task_lines()}"

        for new_interval, expect in (("61S", 2), ("62S", 3)):
            tree = web_req(web_port, "GET", "/api/config")["tree"]
            tree["config"]["interval"] = new_interval
            resp = web_req(web_port, "PUT", "/api/config", {"tree": tree})
            assert resp.get("applied") is True, f"PUT 未应用: {resp}"
            deadline = time.time() + 30
            while time.time() < deadline and len(task_lines()) < expect:
                time.sleep(0.3)

        lines = task_lines()
        assert len(lines) == 3, f"「创建全局任务」应为 3 行(启动+两次重建), 实际 {len(lines)}: {lines}"
        ns = [int(m.group(1)) for ln in lines for m in [re.search(r"创建全局任务 (\d+) ", ln)] if m]
        assert len(ns) == 3 and ns == [ns[0]] * 3, f"重建后全局任务数翻倍/漂移(has_named 被打穿?): {ns} / {lines}"
        assert ns[0] >= 1, "全局任务数为 0 —— 重建后任务消失"

        rebuilds = [ln for _t, _lv, ln in log_records(case) if "应用结构级配置变更" in ln]
        assert len(rebuilds) == 2, f"L2 重建日志应为 2 行(证明重建路径真走了), 实际 {len(rebuilds)}"
        assert p.alive(), "连续重建把进程打挂了"
    finally:
        if p is not None:
            p.stop()
        cleanup(case)

    # ---- 负向对照(L3 红验): 无认领段的最小配置, 重建路径不得无中生有
    # 模板本就无 delete_tags/global_speed_limit_curve 段 —— 对照与主腿同构, 差异在断言对象:
    # 主腿验「该建的不重不丢」, 对照验「不该建的绝不出现」。traffic_snapshot_refresh 是唯一
    # 无配置门槛的全局任务(代码事实, 见 docstring 注), 出现任何其它任务名或 N>1 即红。
    case2 = case_dir("rm02_05_ctrl")
    p2 = None
    try:
        cfg2 = write_cfg(case2, web_enabled=True)
        web_port2 = int(re.search(r"port: (\d+)", cfg2.read_text(encoding="utf-8").split("web:")[1]).group(1))
        p2 = start(cfg2, case2)
        assert p2.wait_web(40), f"对照进程没起来:\n{p2.log()[-800:]}"

        for new_interval in ("61S", "62S"):
            tree = web_req(web_port2, "GET", "/api/config")["tree"]
            tree["config"]["interval"] = new_interval
            resp = web_req(web_port2, "PUT", "/api/config", {"tree": tree})
            assert resp.get("applied") is True, f"对照 PUT 未应用: {resp}"
        deadline = time.time() + 30
        while time.time() < deadline and \
                len([ln for _t, _lv, ln in log_records(case2) if "应用结构级配置变更" in ln]) < 2:
            time.sleep(0.3)
        rebuilds2 = [ln for _t, _lv, ln in log_records(case2) if "应用结构级配置变更" in ln]
        assert len(rebuilds2) == 2, f"对照腿 L2 重建路径没走全(对照空转, 断言不成立): {rebuilds2}"

        lines2 = [ln for _t, _lv, ln in log_records(case2) if "创建全局任务" in ln]
        assert lines2, "对照连无门槛快照任务都没注册(重建把任务丢了?)"
        foreign = [ln for ln in lines2 if "traffic_snapshot_refresh" not in ln]
        assert not foreign, \
            f"对照红: 无认领段配置下凭空造出非快照全局任务(无中生有): {[ln[:140] for ln in foreign]}"
        ns2 = [int(m.group(1)) for ln in lines2 for m in [re.search(r"创建全局任务 (\d+) ", ln)] if m]
        assert ns2 == [1] * len(lines2), \
            f"对照红: 无认领段配置下单行任务数 >1(过滤/has_named 被打穿): {ns2} / {[ln[:120] for ln in lines2]}"
        assert p2.alive(), "对照腿连续重建把进程打挂了"
    finally:
        if p2 is not None:
            p2.stop()
        cleanup(case2)


# ---------------------------------------------------------------- RM02-06


def test_rm02_06_first_connect_fail():
    """[RM02-06] 连不上 qB·首连失败: 非托管 fail-fast 退出码 1 / 托管重试节流不刷屏

    前置: 配置指向无监听的空端口(39000-39999 探空, 不是任何 qB 实例); 不起真实 qB 连接。
          托管小节经 --tray 起常驻进程(本用例只验重试节流不验优雅退出, 收尾 taskkill /F /T;
          SIGTERM 优雅退出已由 issue 26-10-31-1030 修复并单独验证, 不在本用例验证面)。
    副作用: 无(非托管进程自然退出; 托管进程被强杀)。
    回滚: 删用例目录。
    失败判据: 非托管退出码 != 1 或 stderr 带堆栈或缺「无法连接 qBittorrent」; 托管模式
              10s 内就死(应常驻重试)或重试 WARNING/连接失败 ERROR 各超过 1 行(逐拍刷屏)。
    """
    case = case_dir("rm02_06")
    try:
        dead = app.free_port()
        assert app.port_free(dead), f"探空端口 {dead} 意外有人监听, 换口重跑"
        cfg = write_cfg(case, qb_port=dead)

        # ---- 非托管: fail-fast, 干净退出码 1
        r = app.run_cli([str(cfg)], timeout=90)
        assert r.returncode == 1, f"期望退出码 1, 实际 {r.returncode}; stderr={r.stderr!r}"
        assert "无法连接 qBittorrent" in r.stderr, f"stderr 缺「无法连接 qBittorrent」: {r.stderr!r}"
        assert "Traceback" not in r.stderr, f"QbConnectError 通道被打穿, 打出了堆栈: {r.stderr!r}"
        del r, cfg

        # ---- 托管(--tray 传 stop_event): 常驻重试, WARNING 只说一次, ERROR 只记一次
        # 注: 本机 loopback 连接失败单次要 ~2s(实测), 首个 connect() 周期(detect_scheme
        # http/https + login 三连)约 20-40s 才落第一条 ERROR —— 等待窗给足, 慢不是挂死。
        case2 = case_dir("rm02_06_tray")
        dead2 = app.free_port()
        assert app.port_free(dead2), f"探空端口 {dead2} 意外有人监听"
        cfg2 = write_cfg(case2, qb_port=dead2)
        p = start(cfg2, case2, extra_args=["--tray"])
        try:
            time.sleep(10.0)
            assert p.alive(), f"托管模式 10s 内就退出了(应按 main_tick 重试常驻):\n{p.log()[-900:]}"
            assert p.wait_log("连接 qBittorrent 失败", 60), \
                f"60s 内没有连接失败记录(重试循环没跑?):\n{p.log()[-900:]}"
            time.sleep(10.0)  # 再给一个观察窗: 若逐拍刷屏, 这 10s(main_tick=2s)足够多出几行
            warns = [ln for _t, lv, ln in log_records(case2) if lv == "WARNING" and "连接 qBittorrent 失败" in ln]
            errs = [ln for _t, lv, ln in log_records(case2) if lv == "ERROR" and "连接 qBittorrent 失败" in ln]
            assert len(warns) == 1, f"重试 WARNING 应只打一次(A-07), 实际 {len(warns)} 行: {warns[:3]}"
            assert len(errs) == 1, f"连接失败 ERROR 应只记一次(转换节流), 实际 {len(errs)} 行: {errs[:3]}"
        finally:
            p.kill()
            cleanup(case2)
    finally:
        cleanup(case)


# ---------------------------------------------------------------- RM02-07


def test_rm02_07_disconnect_throttle_and_backoff():
    """[RM02-07] 运行期断连: 失败日志节流 + 重连退避(不逐拍) + 恢复自动接上(红验/L3)

    前置: 代理基座; 非 dry-run 连上后运行 >=60s; 掐断代理(不碰 qB 进程)观测 >=70s
          (覆盖退避 2->4->8->16->30s 上限), 恢复代理后等待重连。
    副作用: 无(对 qB 零写; 掐断的是本机代理)。
    回滚: 恢复代理 + 停进程 + 删用例目录。
    失败判据: 断开期间 ERROR/WARNING 记录数 > 转换次数(逐拍刷屏 = A-07 回归); 重连尝试
              逐拍打满(尝试簇 > 8 或簇横跨 >3s = 连续流式重连); 恢复代理后 60s 内未自动回连
              (无「已重新连接」INFO 收尾, 同步线不恢复)。红验即注入本身: 断开后必须看到
              连接失败 ERROR(注入生效)。
    注(计量口径, 26-11-01 环境2 首跑校准): proxy probe 计的是 **TCP 连接 accept 数**, 一次
    connect() 周期在 cut 代理下实测开 ~10-22 条连接(qbittorrent-api _request_manager 至少
    重试 1 次 + session 级 urllib3 Retry, 库内行为), 且周期 = 两轮迭代(轮间 ~1.7s)—— probe
    数 != 重连尝试数。按 >2.5s 间隙把 probe 聚成「尝试」(迭代对内 ~1.7s 合并; 尝试间隙 =
    退避节拍 + 周期耗时, 实测 >=3.2s), 对尝试数/簇跨度/簇间距断言。首跑曾按 probe 总数 <=8
    断言, 被库内重试放大(~16 条/次)打出假红, 产品退避节奏实测正确(尝试起点
    0.7/4.2/9.1/18.5/35.4/65.9s = 2/4/8/16/30 + 周期耗时)。
    """
    case = case_dir("rm02_07")
    px = TcpProxy(app.QB_PORT, port=app.free_port())
    px.start()
    p = None
    try:
        cfg = write_cfg(case, qb_port=px.port)
        p = start(cfg, case)
        assert p.wait_log("启动 qB 管理器", 40), f"进程没起来:\n{p.log()[-800:]}"
        assert px.wait_requests(6, 30), f"连接没建立(代理无请求):\n{p.log()[-600:]}"

        # 连上后运行 >=60s(冻结计划口径), 期间同步线应持续有请求
        time.sleep(55.0)
        assert len(px.sync_times()) >= 20, "60s 内同步线请求过少, 基线不成立"

        # ---- 掐断
        cut_ts = time.time()
        px.cut()
        time.sleep(75.0)  # 覆盖退避 2->4->8->16->30 上限
        restore_ts = time.time()

        win = records_in(case, cut_ts, restore_ts)
        conn_errs = [r for r in win if r[1] == "ERROR" and "连接 qBittorrent 失败" in r[2]]
        assert conn_errs, "断开期间没有任何连接失败 ERROR —— 注入不生效(节流断言恒绿), 记 BLOCKED 不硬撑"
        bad_lv = [r for r in win if r[1] in ("ERROR", "WARNING")]
        assert len(bad_lv) <= 3, \
            f"断开期间 ERROR/WARNING 记录 {len(bad_lv)} 条(应 <= 转换次数)—— 逐拍刷屏(A-07 回归): {[r[2][:110] for r in bad_lv[:8]]}"
        probes = [t for t in px.probes() if cut_ts <= t <= restore_ts]
        # probe = TCP 连接 accept 数, 一次 connect() 周期开 ~10-22 条(库内重试, 见 docstring 注):
        # 周期结构 = qbittorrent-api _request_manager 的 2 轮迭代(max_retries=1, 轮间 session
        # 重建 + 0.6s sleep, 实测隔 ~1.7s) —— 按 >2.5s 间隙聚成「尝试」: 迭代对内间隙 ~1.7s 被合并,
        # 尝试间隙 = 退避节拍(>= 2s)+ 周期耗时, 实测 >=3.2s, 阈值取中。
        attempts: list[list[float]] = []
        for ts in probes:
            if not attempts or ts - attempts[-1][-1] > 2.5:
                attempts.append([ts])
            else:
                attempts[-1].append(ts)
        starts = [c[0] for c in attempts]
        assert starts, f"断开 {restore_ts-cut_ts:.0f}s 内没有任何重连尝试(probe 0 条): {px.events()[:8]}"
        assert len(starts) <= 8, \
            (f"断开 {restore_ts-cut_ts:.0f}s 内重连尝试 {len(starts)} 次(期望 <=8, 退避 2+4+8+16+30 约 6 次) "
             f"—— 逐拍重连(退避失守): {[f'{x-cut_ts:.1f}' for x in starts]}")
        assert all(c[-1] - c[0] <= 5.0 for c in attempts), \
            (f"有尝试簇横跨 >5s —— 库内两轮迭代不该拖这么长(连续流式重连形态?): "
             f"{[f'{c[-1]-c[0]:.1f}' for c in attempts if c[-1] - c[0] > 5.0]}")
        gaps = [b - a for a, b in zip(starts, starts[1:])]
        assert all(g <= 32.0 for g in gaps), f"重试间隔超过 30s 上限(+裕量): {gaps}"

        # ---- 恢复: 60s 内应自动回连(INFO 收尾), 同步线恢复
        px.restore()
        ok = p.wait_log("已重新连接 qBittorrent", 60)
        assert ok, (
            f"恢复代理后 60s 内未自动回连(无「已重新连接 qBittorrent」INFO 收尾); "
            f"断开窗口日志: {[r[2][:110] for r in bad_lv[:6]]}; 此后日志尾部:\n{p.log()[-1200:]}"
        )
        n0 = len(px.requests())
        assert px.wait_requests(n0 + 2, 15), "回连 INFO 有了但同步线请求没恢复"
    finally:
        if p is not None:
            p.stop()
        px.stop()
        cleanup(case)


# ---------------------------------------------------------------- RM02-08


def test_rm02_08_state_corruption_recovery():
    """[RM02-08] 分片损坏恢复: 单片 .bak 回退 + 自愈写回 + 分片孤儿 tmp 清理

    前置: 先正常起停**两次**生成 manifest + 5 片 + 各片 .bak; 停机态给 misc 片 .bak
          注入哨兵键(制造与当前版本的内容差异), 把当前 misc 片写坏(乱字节); 另给 rules
          片 .bak 注入隔离哨兵(验证不误回退好片); 再留一个分片目录内的 <shard>.vN.json.<随机>.tmp。
    副作用: 用例目录坏片被自愈成新版本片; 孤儿 tmp 被删; 带伤退出再写一轮新片。
    回滚: 删用例目录。
    失败判据: 启动崩溃或退出码非 0; 未从该片 .bak 恢复; 恢复后没写回新片(存活期盘上就须可见
              新 generation + 恢复片, 不能靠退出 flush_all 掩盖); 好片 rules 内容被回退/改写
              (产品自愈提交会整片重写 5 片, 隔离只判内容不被 .bak 哨兵污染); 日志缺
              「分片 X 不可用」WARNING / 「分片 X 已用备份恢复」INFO /
              「分片恢复出的状态已写回」INFO; 孤儿 tmp 残留; 第二腿(合法 JSON 但指纹不符)
              没走同片恢复/自愈写回。
    """
    case = case_dir("rm02_08")
    try:
        cfg = write_cfg(case)  # 直连 副实例

        # 两次正常起停: 首启建分片, 优雅退出 flush_all 生成 .bak(keep_backup 语义)
        for i in (1, 2):
            pi = start(cfg, case, graceful_after=6.0)
            rci = pi.wait(90)
            assert rci == 0, f"第 {i} 次起停退出码 {rci}:\n{pi.log()[-600:]}"
            del pi
        manifest = state_lib.read_manifest(case)
        assert manifest and manifest.get("generation", 0) >= 2, "两次优雅退出后没有合法的 manifest, 前提不成立"
        assert not state_lib.state_file(case).exists(), "分片模式下不该出现 legacy state.json, 前提不成立"

        # 固定选 misc 片: 注入一个未知顶层键后它仍归 misc, 不会在下次拆片时漂到别片。
        # 先把该片 .bak 改得与当前版本不同(加哨兵键): 恢复内容指纹才会变化, save() 才会
        # 物化出新版本片; 内容相同的空片会被「无脏片 no-op」跳过, 盘上坏片不会换版本。
        shard_name = "misc"
        other_name = "rules"
        sentinel_key = "rm02_recovery_sentinel"
        sentinel_val = "from-bak"
        shard_path = state_lib.referenced_shard(case, shard_name)
        shard_bak = state_lib.shard_backup(case, shard_name)
        assert shard_path and shard_path.is_file() and _is_json(shard_path), "misc 当前片缺失/不可读, 前提不成立"
        assert shard_bak.is_file() and _is_json(shard_bak), "misc .bak 缺失/不可读, 前提不成立"
        good = json.loads(shard_bak.read_text(encoding="utf-8"))
        assert isinstance(good, dict), "分片 .bak 不是 JSON 对象"
        good[sentinel_key] = sentinel_val
        shard_bak.write_text(json.dumps(good, ensure_ascii=False, indent=2), encoding="utf-8")
        gen_before = state_lib.manifest_generation(case)

        # 坏片隔离对照: rules 当前片是好的, 但把它的 .bak 也改出差异; 若实现全量回退 .bak,
        # rules 片内容会变成哨兵内容。正确实现只从坏掉的 misc.bak 取恢复内容, rules 内容保持
        # 原样(产品 healed save 会整片重写 5 片, 所以隔离判据是内容不被回退, 不是片版本不变)。
        other_path = state_lib.referenced_shard(case, other_name)
        other_bak = state_lib.shard_backup(case, other_name)
        assert other_path and other_path.is_file() and _is_json(other_path), "rules 当前片缺失/不可读, 前提不成立"
        assert other_bak.is_file() and _is_json(other_bak), "rules .bak 缺失/不可读, 前提不成立"
        other_before = json.loads(other_path.read_text(encoding="utf-8"))
        other_bak_data = json.loads(other_bak.read_text(encoding="utf-8"))
        other_bak_data["exec_history"] = {"__rm02_isolated__": {"date": "2000-01-01"}}
        other_bak.write_text(json.dumps(other_bak_data, ensure_ascii=False, indent=2), encoding="utf-8")

        # 停机态注入: 引用中的分片写坏 + 分片目录孤儿 tmp
        garbage = b"\xff\xfe NOT-JSON {{{ nope"
        shard_path.write_bytes(garbage)
        orphan = state_lib.shard_dir(case) / f"{shard_name}.v999.json.orphan-test.tmp"
        orphan.write_bytes(b"{}")
        assert not _is_json(shard_path), "损坏注入没生效"
        assert orphan.exists(), "孤儿 tmp 注入没生效"

        # 带伤启动: 必须用该片 .bak 恢复 + 自愈写回 + 清孤儿 tmp
        p2 = start(cfg, case, graceful_after=18.0)
        try:
            # 自愈写回必须在进程存活期间就落盘可观测: 等到优雅退出再看的话, 退出 flush_all
            # 会把 5 片全量重写一遍, generation 推进/新版本片都能被退出路径单独满足, 无法
            # 归因到启动自愈。这里轮询到「新 generation + misc 片已是 .bak 内容」且进程还活着。
            heal_deadline = time.time() + 16.0
            while True:
                assert p2.alive(), f"带伤进程在启动自愈落盘前就退出了:\n{p2.log()[-1000:]}"
                hp = state_lib.referenced_shard(case, shard_name)
                if (
                    state_lib.manifest_generation(case) > gen_before and hp is not None and hp != shard_path and
                    _is_json(hp) and json.loads(hp.read_text(encoding="utf-8")) == good
                ):
                    break
                assert time.time() < heal_deadline, (
                    f"16s 内启动自愈没有把恢复片写回磁盘(generation={state_lib.manifest_generation(case)}):"
                    f"\n{p2.log()[-1000:]}"
                )
                time.sleep(0.3)
            assert p2.alive(), "启动自愈写回时进程已退出, 无法归因到启动自愈(会被退出 flush_all 掩盖)"
            healed_path = state_lib.referenced_shard(case, shard_name)
            assert healed_path and healed_path != shard_path, "manifest 仍指向被写坏的旧片(自愈没换版本)"
            assert json.loads(healed_path.read_text(encoding="utf-8")) == good, \
                "存活期自愈写回的新片内容不等于该片 .bak(恢复源不对)"
            assert json.loads(state_lib.shard_backup(case, shard_name).read_text(encoding="utf-8")) == good, \
                "自愈写回覆盖了该片 .bak(挂起恢复期应保持 .bak 不动)"
            other_now = state_lib.referenced_shard(case, other_name)
            assert other_now and _is_json(other_now), f"好片 {other_name} 在存活期自愈后不可读"
            other_now_data = json.loads(other_now.read_text(encoding="utf-8"))
            assert "__rm02_isolated__" not in json.dumps(other_now_data, ensure_ascii=False), \
                f"坏片隔离失效: 好片 {other_name} 在存活期自愈时被一并回退成 .bak 哨兵内容"
            assert other_now_data == other_before, \
                f"坏片隔离失效: 好片 {other_name} 在存活期自愈时内容被改写(应保持原内容)"
            assert json.loads(other_bak.read_text(encoding="utf-8")) == other_bak_data, \
                f"好片 {other_name}.bak 在存活期自愈时被覆盖(挂起恢复期应保持 .bak 不动)"

            rc2 = p2.wait(90)
            assert rc2 == 0, f"带伤启动退出码 {rc2}(应不崩):\n{p2.log()[-1200:]}"
            log = p2.log()
            assert f"分片 {shard_name} 不可用" in log, f"日志缺「分片 {shard_name} 不可用」WARNING"
            assert f"分片 {shard_name} 已用备份恢复" in log, "日志缺分片备份恢复 INFO(.bak 回退没走)"
            assert "分片恢复出的状态已写回" in log, "日志缺自愈写回 INFO(恢复只进内存没落盘)"
            # 旧版本分片也会被一并判为孤儿, 所以清理数 >=1 而不是恰好 1; 注入的那个 tmp 必须消失。
            cleanup_counts = []
            for line in log.splitlines():
                m = re.search(r"清理 (\d+) 个孤儿分片/tmp 文件", line)
                if m:
                    cleanup_counts.append(int(m.group(1)))
            assert cleanup_counts and cleanup_counts[-1] >= 1, \
                f"孤儿分片/tmp 没被清理(或清理日志缺失): {cleanup_counts[-3:]}"
            assert not orphan.exists(), "孤儿分片 tmp 残留"

            # 退出 flush_all 之后复核: 内容仍保持自愈结果, 好片仍未被回退, legacy 不复活
            healed_manifest = state_lib.read_manifest(case)
            assert healed_manifest.get("generation", 0) > gen_before, \
                f"自愈后 generation 没推进({gen_before} -> {healed_manifest.get('generation')})"
            healed_path = state_lib.referenced_shard(case, shard_name)
            assert healed_path and _is_json(healed_path), "退出后 misc 片不是合法 JSON"
            assert json.loads(healed_path.read_text(encoding="utf-8")) == good, \
                "退出后新版本片内容不等于该片 .bak(恢复源不对)"
            other_path = state_lib.referenced_shard(case, other_name)
            assert other_path and _is_json(other_path), "对照分片在恢复后不可读"
            assert json.loads(other_path.read_text(encoding="utf-8")) == other_before, \
                f"坏片隔离失效: {other_name} 片被一并回退/改写(应只恢复 {shard_name})"
            healed = state_lib.read_state(case, strict=True)
            assert healed is not None, "自愈后落盘分片严格校验不通过(片坏/指纹不符)"
            assert isinstance(healed, dict) and "schema_version" in healed, \
                f"双读回来的自愈状态不对: {str(healed)[:120]}"
            assert healed.get(sentinel_key) == sentinel_val, "自愈状态里没有 .bak 哨兵键(恢复源不对)"
            assert not state_lib.state_file(case).exists(), "自愈不该把 legacy state.json 写回来"
        finally:
            if p2.alive():
                p2.kill()

        # ---- 第二腿: 合法 JSON 但指纹与 manifest 不符(篡改当前 misc 片内容)也必须走同片
        # .bak 恢复 + 自愈写回。只注入乱字节会漏掉分片完整性校验的另一半分支。
        gen_before_fp = state_lib.manifest_generation(case)
        tampered_path = state_lib.referenced_shard(case, shard_name)
        assert tampered_path and tampered_path.is_file() and _is_json(tampered_path), \
            "指纹不符腿前提不成立: 当前 misc 片不可读"
        # 指纹不符腿的坏片隔离对照: 给 rules.bak 另注入哨兵, 若该分支全量回退 .bak,
        # rules 片内容会被污染; 正确实现只读坏掉的 misc.bak, 且挂起恢复期不覆盖 .bak。
        other_bak_fp = json.loads(other_bak.read_text(encoding="utf-8"))
        other_bak_fp["exec_history"] = {"__rm02_fp_isolated__": {"date": "2000-01-01"}}
        other_bak.write_text(json.dumps(other_bak_fp, ensure_ascii=False, indent=2), encoding="utf-8")
        other_before_fp = json.loads(other_path.read_text(encoding="utf-8"))
        tampered = json.loads(tampered_path.read_text(encoding="utf-8"))
        assert tampered == good, "指纹不符腿前提不成立: 当前 misc 片内容不等于已恢复的 .bak 内容"
        tampered["rm02_fp_tamper"] = 1
        tampered_path.write_text(json.dumps(tampered, ensure_ascii=False, indent=2), encoding="utf-8")
        p3 = start(cfg, case, graceful_after=18.0)
        try:
            fp_deadline = time.time() + 16.0
            while True:
                assert p3.alive(), f"指纹不符腿进程在自愈落盘前退出:\n{p3.log()[-1000:]}"
                hp = state_lib.referenced_shard(case, shard_name)
                if (
                    state_lib.manifest_generation(case) > gen_before_fp and hp is not None and hp != tampered_path and
                    _is_json(hp) and json.loads(hp.read_text(encoding="utf-8")) == good
                ):
                    break
                assert time.time() < fp_deadline, (
                    f"16s 内指纹不符腿没有把恢复片写回磁盘"
                    f"(generation={state_lib.manifest_generation(case)}):\n{p3.log()[-1000:]}"
                )
                time.sleep(0.3)
            assert p3.alive(), "指纹不符腿自愈写回时进程已退出, 无法归因到启动自愈"
            # 指纹不符分支的坏片隔离与 .bak 保护: 与内容损坏分支分开证明, 一条分支的全量
            # .bak 回退回归不能靠另一条腿绿来掩盖。
            other_now2 = state_lib.referenced_shard(case, other_name)
            assert other_now2 and _is_json(other_now2), "指纹不符腿好片 rules 在存活期不可读"
            other_now2_data = json.loads(other_now2.read_text(encoding="utf-8"))
            assert "__rm02_fp_isolated__" not in json.dumps(other_now2_data, ensure_ascii=False), \
                "坏片隔离失效: 指纹不符腿把好片 rules 回退成 .bak 哨兵内容"
            assert other_now2_data == other_before_fp, \
                "坏片隔离失效: 指纹不符腿改写了好片 rules 内容"
            assert json.loads(other_bak.read_text(encoding="utf-8")) == other_bak_fp, \
                "指纹不符腿覆盖了 rules.bak(挂起恢复期应保持 .bak 不动)"
            rc3 = p3.wait(90)
            assert rc3 == 0, f"指纹不符腿退出码 {rc3}:\n{p3.log()[-1200:]}"
            log3 = p3.log()
            assert f"分片 {shard_name} 不可用(指纹不符)" in log3, \
                "日志缺「分片 misc 不可用(指纹不符)」—— 指纹校验分支没走"
            assert f"分片 {shard_name} 已用备份恢复" in log3, "指纹不符腿日志缺备份恢复 INFO"
            assert "分片恢复出的状态已写回" in log3, "指纹不符腿日志缺自愈写回 INFO"
            healed_path = state_lib.referenced_shard(case, shard_name)
            assert healed_path and _is_json(healed_path), "指纹不符腿退出后 misc 片不可读"
            assert json.loads(healed_path.read_text(encoding="utf-8")) == good, \
                "指纹不符腿恢复源不对(新片内容不等于 .bak)"
            healed3 = state_lib.read_state(case, strict=True)
            assert healed3 is not None, "指纹不符腿落盘分片严格校验不通过"
            assert healed3.get(sentinel_key) == sentinel_val, "指纹不符腿自愈状态里没有 .bak 哨兵键"
            assert "rm02_fp_tamper" not in healed3, "篡改键还在落盘状态里(自愈没生效)"
            other_after3 = state_lib.referenced_shard(case, other_name)
            assert other_after3 and _is_json(other_after3), "指纹不符腿退出后好片 rules 不可读"
            assert json.loads(other_after3.read_text(encoding="utf-8")) == other_before_fp, \
                "坏片隔离失效: 指纹不符腿退出后好片 rules 内容不对"
            assert not state_lib.state_file(case).exists(), "指纹不符腿自愈不该把 legacy state.json 写回来"
        finally:
            if p3.alive():
                p3.kill()
    finally:
        cleanup(case)


def _is_json(path: Path) -> bool:
    try:
        json.loads(path.read_text(encoding="utf-8"))
        return True
    except Exception:  # noqa: BLE001 —— 探针, 坏件本来就该 False
        return False
