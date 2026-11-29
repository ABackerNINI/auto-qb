"""traffic_sample_mod 拆分件: 采样/块/刷新域 mixin(R5 move-only, 计划 26-11-02-2342 §07)。"""
import logging
from collections.abc import Iterable, Mapping
from typing import Any, Callable, Optional

from ...torrents import TorrentStore
from ..traffic_grid import effective_sample_interval
from ..traffic_store import TrafficV4Store, V4Sample, V4NullRun, V4ZeroRun, v4_block_slots

from .traffic_sample_common import (
    BlockBuffer,
    GLOBAL_SERIES_KEY,
    OpenRun,
    TrafficSamplePoint,
    _GLOBAL_FIELDS,
    _TORRENT_FIELDS,
    _TORRENT_KEY_PREFIX,
    _valid_counter,
)

logger = logging.getLogger("auto_qb.core.modules.traffic_sample_mod")


def _delta_rate(delta: int, elapsed_ms: int) -> int:
    """差分速率(qB calcRate 同式, sessionimpl.cpp:6580-6588): delta*1000/实测毫秒, round
    取整; 非正差分(计数器回落/持平)按 0 —— 回落是重置不是速率(读侧重置判据另立
    None/断链, 该向增量由 sample_series/_delta 判)。elapsed_ms <= 0(同刻病理)不造分母。"""
    if delta <= 0 or elapsed_ms <= 0:
        return 0
    return int(round(delta * 1000 / elapsed_ms))


class _SampleBlocksMixin:
    # ---------- C1 生效与热重载联动(§3.5) ----------

    def _apply_interval(self, conf: Any) -> float:
        """采样间隔现读与联动(C1, §3.5): 返回本轮生效间隔 = multiplier * main_tick(秒)

        配置键 sample_interval_multiplier 是 main_tick 的整数倍数(plan 26-11-10-0252 D3/D5),
        生效值经 traffic_grid.effective_sample_interval 单点直乘 —— 无取整、无失配告警(倍数
        语义下失配数学上不可能, D10 删旧 D5 的 ceil + 告警); 块头 interval_s 允许小数秒。
        multiplier 或 main_tick 任一热改 -> 生效值变化 -> 关闭全部现块(旧块落盘, 新块带新
        interval —— 新旧数据分块各有 interval, A3 根因闭合)+ 记新 effective; main_tick 每轮
        现读。调用方(采样体)据此把下一次到期点推为 now + 返回值 —— issue 26-10-16-0954 起
        节拍由时钟线自持, 不再经「回写 task.interval」表达(采样已不在队列里)。"""
        multiplier = int(conf.sample_interval_multiplier)
        main_tick = float(getattr(self._ctx.config, "main_tick", 0.0) or 0.0)
        effective = effective_sample_interval(multiplier, main_tick)
        effective = max(1.0, effective)  # 块头 interval_s 同下限(配置校验已保证, main_tick<=0 兜底)
        if self._effective_interval is None:
            self._effective_interval = effective  # 进程首轮: 只立基线不开关块
        elif effective != self._effective_interval:
            logger.info(f"流量采样 | 采样率变化 -> {effective:g}s: 关闭全部现块, 新数据分块带新 interval")
            self._effective_interval = effective
            self._close_blocks_for_interval_change()
        return effective

    def _close_blocks_for_interval_change(self) -> None:
        """采样率变化关块(§3.5): 开放块内游程先封口(记录入旧块), 旧块全量落盘并复位 ——
        之后的记录以新 interval 开新块。无开放块的开放游程不封(将成为新块首记录)。"""
        for key in list(self._open_runs):
            buf = self._buffers.get(key)
            if buf is not None and buf.start_epoch is not None:
                self._seal_run(key)
        for key in list(self._buffers):
            if self._buffers[key].start_epoch is not None:
                self._flush_series(key, close_block=True)

    # ---------- 两系列采样 ----------

    def _sample_global(self, server_state: Any, ts: float) -> None:
        """全局系列(恒采): server_state 直采; 缺失/空值走 n 游程不写 0(§03.5);
        零样本(速率 0,0 **且 totals 与上一观测持平**)推进/开启 z 游程(v3 §3.2: 全局
        恒开, 无数据门)。

        空闲判据双条件的依据(26-11-21 报障根因, qB 字段口径混杂): dl_info_speed =
        libtorrent payload 通道 5s EMA(qB sessionimpl.cpp:6656-6669 取 per-torrent
        速率之和), alltime_dl/up = recvBytes+IP overhead 的持久单调累计(qB
        sessionimpl.cpp:6571-6572/6615+6625-6626: totalDownload = recvBytes + ipOverhead)。
        peers 协议流量(piece 请求/HAVE/keepalive/DHT)每 tick 推动 totals 而 payload
        EMA 读 0 —— 单看速率字段会把「有字节的 tick」误判空闲, z 游程开启快照冻结
        吞掉其逐 tick 差分(读侧图面 0 / 事件流实差分真值 => 30s 对账与换窗 GET 落袋
        整窗翻 0, 用户观测「前一刻上上下下, 下一刻全 0」)。totals 与上一观测持平才
        算空闲: 空闲语义对齐速率基(全部流量), 与 qB 流量图 DOWN/UP 默认曲线「每
        tick 恒出 calcRate 全部流量差分样本」同构(qB speedwidget.cpp:134-139 推字段
        + preferences.cpp:2147-2151 默认只启用 UP/DOWN)。totals 变化的零速率字段
        tick 按非零样本处理, dl_rate/up_rate 存差分速率(_delta_rate, calcRate 同式
        —— 用户拍板「参考1」); payload EMA 原值不再上图口径消费(agg dl_max 面它
        本来就只是瞬时直采存证)。

        单种系列不动(torrent.cpp:10909: all_time_download += last_payload_downloaded
        —— payload-only, 协议流量不推动, 空闲 totals 真冻结, z 游程语义自洽)。"""
        getter = server_state.get if isinstance(server_state, Mapping) else (lambda name: None)
        readings = self._read_fields(_GLOBAL_FIELDS, getter)
        if readings is None:
            logger.debug("流量采样 | server_state 关键字段缺失/空值, 本轮全局按 n 游程槽处理")
            self._touch_null_run(GLOBAL_SERIES_KEY, ts)
            return
        dl_rate, up_rate, dl_total, up_total, _dl_session, _up_session = readings
        # 限速历史观测(plan 26-10-12-0535 D2): 主循环采样点顺带对比, 有变化才追加 ——
        # 零新增请求, 天然覆盖一切变化源(曲线模块/WebUI 手改/备用切换/qB 原生界面);
        # 失败内部降级(WARNING 节流不上抛), 不影响本轮流量采样。qB 在线才到这, 字段
        # 未知时记录器内部不猜不记(与 null 游程同理念)
        self._limits_rec.observe(server_state, ts, self._persistence_on)
        if dl_rate == 0 and up_rate == 0:
            if self._global_idle_at_totals(GLOBAL_SERIES_KEY, dl_total, up_total):
                self._advance_run(GLOBAL_SERIES_KEY, ts, "z", dl_total, up_total)
                return
            # 零速率字段但 totals 变化(协议流量/低速到达/离线窗口字节): 按非零样本处理
            # —— 走 sample_series 单点(封口/基线/记录/事件捕获全套既有纪律), 速率字段
            # 换差分速率(对上一观测; 计数器回落负差分按 0 落列, 重置判据在 _delta)。
            pre = self._ev_prev_obs.get(GLOBAL_SERIES_KEY)
            elapsed_ms = int(round((ts - pre[0]) * 1000)) if pre is not None else 0
            dl_rate = _delta_rate(dl_total - pre[1], elapsed_ms) if pre is not None else 0
            up_rate = _delta_rate(up_total - pre[2], elapsed_ms) if pre is not None else 0
            self.sample_series(GLOBAL_SERIES_KEY, ts, dl_rate, up_rate, dl_total, up_total, _dl_session, _up_session)
            return
        self.sample_series(GLOBAL_SERIES_KEY, ts, *readings)

    def _global_idle_at_totals(self, key: str, dl_total: int, up_total: int) -> bool:
        """空闲双条件的 totals 半边(单点): 与上一观测(r/z)的 totals 持平才空闲。
        链首(进程首个观测)无基准视为持平(走 z, 读侧链首 0 线同判)。上一观测游标 =
        _ev_prev_obs(事件差分链同源: r/z 推进 n 不推进, 派发点在采样 handler 收尾
        推进 —— 本判据在采样体内读到的恒为上一个 r/z 观测(跨 n 缝不推进: 断连期即
        断连前最后观测, 重连 tick 的差分/速率按含断连窗的实测 elapsed 计), 主循环
        线程独占无序差)。"""
        pre = self._ev_prev_obs.get(key)
        return pre is None or (dl_total == pre[1] and up_total == pre[2])

    def _sample_torrents(self, store: TorrentStore, ts: float) -> None:
        """单种系列(活跃过滤): dlspeed>0 or upspeed>0 才产 r; 零速/缺字段进 z/n 游程(§3.2)

        零样本: 已开游程直接推进(无需重读 totals); 无游程经数据门(目录判定 + 进程内缓存)才读字段开游程(totals 缺失不开新游程), 无数据(从未传输)整体
        跳过。null 仅活跃且缺字段时记 n 游程槽(先封开放游程, R2)。只读遍历 by_hash:
        handler 在主循环线程执行, 单线程不变式下迭代期无并发写(黄金法则 5)。
        """
        for record in store.by_hash.values():
            key = _TORRENT_KEY_PREFIX + record.hash
            if record.dlspeed > 0 or record.upspeed > 0:
                readings = self._read_fields(_TORRENT_FIELDS, lambda name, rec=record: getattr(rec, name, None))
                if readings is None:
                    logger.debug(f"流量采样 | 种子 {record.hash} 关键字段缺失/空值, 本轮按 n 游程槽处理")
                    self._touch_null_run(key, ts)
                    continue
                self.sample_series(key, ts, *readings)
                continue
            # 零样本: 已开游程直接推进; 否则数据门为门(目录判定)
            if key in self._open_runs:
                self._advance_run(key, ts, "z")
                continue
            if not self._torrent_has_data(record.hash):
                continue  # 从未传输的种子: 空态, 整体跳过(§3.2)
            readings = self._read_fields(_TORRENT_FIELDS, lambda name, rec=record: getattr(rec, name, None))
            if readings is None:
                continue  # 开新游程需要 totals 快照; 缺失不开(空闲不出 null 槽)
            dl_rate, up_rate, dl_total, up_total, _dl_session, _up_session = readings
            if dl_rate == 0 and up_rate == 0:
                self._advance_run(key, ts, "z", dl_total, up_total)
            else:  # 防御: 活跃过滤与字段读数口径漂移时按非零样本处理, 绝不把活跃读数吞进游程
                self.sample_series(key, ts, *readings)

    def _torrent_has_data(self, infohash: str) -> bool:
        """单种数据门(§3.2): 「种子目录存在且含 >=1 个 .dat」+ 进程内缓存

        缓存: 本进程确认有数据(含已有缓冲 —— 有记录即动过)后恒 True(目录只增), 确认无数据
        后恒 False(数据只由本进程写出), 稳态零目录 IO; dry_run 不做目录判定(零落盘口径)。
        """
        key = _TORRENT_KEY_PREFIX + infohash
        if key in self._has_data or key in self._buffers:
            self._has_data.add(key)
            return True
        if key in self._no_data or not self._persistence_on or not self._ctx.config.data_dir:
            self._no_data.add(key)
            return False
        has = self._get_v4_store().series_has_data(key)
        if has:
            self._has_data.add(key)
        else:
            self._no_data.add(key)
        return has

    @staticmethod
    def _read_fields(fields: Iterable[str], getter: Callable[[str], Any]) -> Optional[tuple]:
        """按 fields 顺序经 getter 读六字段; 任一字段缺失/空值 => None(调用方走 null 点),
        绝不用 0 充数(§03.5)。getter 以字段名取值(dict.get / getattr 皆可)"""
        values = tuple(getter(name) for name in fields)
        if not all(_valid_counter(v) for v in values):
            return None
        return values

    # ---------- 产出缝(v4: buffer 记录) ----------

    def sample_series(
        self, key: str, ts: float, dl_rate: Optional[int], up_rate: Optional[int], dl_total: Optional[int],
        up_total: Optional[int], dl_session: Optional[int], up_session: Optional[int]
    ) -> TrafficSamplePoint:
        """单系列单轮非零采样点产出(plan §03.3「每系列每轮产出采样点」的单一出口)

        触发 (1): 非零样本到达先封开放游程(任意型)再出 r 记录 —— 同轮两记录, 文件序 =
        时间序; 封口把本样本读数作为 z 游程末端锚点交下去(形态 D, plan 26-10-16-1509 §04:
        「处理 z 行时已知末端值」 = 调用方手里这个值)。差分基线推进 + 增量计算(§03.4): 基线为空(重启后首样)只立基线不出增量;
        cur < last 判计数器重置(该点增量记 null + INFO 记录), 绝不产负增量。
        r 记录进 BlockBuffer(v3 §3.1), 随批量 flush 落盘; latest 镜像照常推进。

        事件源捕获(plan 26-11-18-0037 阶段 2): 本 tick 的 r 观测在此单点捕获, closed =
        封口前的开放游程快照(z 游程被本样本收口 -> 接缝摊配项面; n 游程被收口 -> 断连
        标记面; 无游程 None)—— 摊配判定在派发点复用读侧 _seam_spread_delta 原语, 口径
        详见 traffic_sample_events.py 模块 docstring。
        """
        self._round_keys.add(key)
        closed = self._open_runs.get(key)
        closed_snap = (closed.kind, closed.start, closed.last_seen, closed.samples) if closed is not None else None
        self._seal_run(key, dl_total, up_total)
        base = self._baselines.get(key)
        if base is None:
            dl_inc = None  # 基线为空: 首个采样只立基线不出增量(首窗 null, §03.4)
            up_inc = None
        else:
            dl_inc = self._delta(key, "下载", dl_total, base["dl_total"])
            up_inc = self._delta(key, "上传", up_total, base["up_total"])
        self._baselines[key] = {"dl_total": dl_total, "up_total": up_total}
        point = TrafficSamplePoint(
            ts=ts,
            dl_rate=dl_rate,
            up_rate=up_rate,
            dl_total=dl_total,
            up_total=up_total,
            dl_session=dl_session,
            up_session=up_session,
            dl_inc=dl_inc,
            up_inc=up_inc,
        )
        self.latest[key] = point
        self._append_record(
            key,
            V4Sample(dl_rate=int(dl_rate), up_rate=int(up_rate), dl_total=int(dl_total), up_total=int(up_total)),
            ts,
            ts,
        )
        # S4-4(plan 26-11-26-2333 §02 S4-4, S5 收编修复): 事件观测 t 取写侧槽位 ts =
        # _append_record 推进后的 projected_ts(dt 链游标, 该记录的槽位身份)—— 与 GET 装配
        # 槽位同源同值, 消「事件点 t=实测 ts vs GET 槽位 ts」两源基准差(S2-4: 漂移下同 t
        # 不命中 -> 每 30s 对账整段 dropped)。零漂移下游标 == 实测(既有电池逐位不变);
        # 事件点 t 与 GET 槽位 t 的对齐面从零漂移链扩展到漂移链; 值面吸附拍(写 dt 行)有界差
        # 由对账吸收(事件覆盖 = min(对跨, si) 与读侧 min(对跨, 声称 dt) 分母不同, 口径见
        # traffic_sample_events「已知有界偏差」)。z/n 观测(开放游程)无独立槽位身份
        # (游程槽 = 封口形态的均摊, 末槽 = last_seen 实测), t 保持实测 —— 有界偏差口径
        # 见 traffic_sample_events「已知有界偏差」。
        self._ev_capture_obs(key, "r", self._buffers[key].projected_ts, dl_total, up_total, closed_snap)
        return point

    def _touch_null_run(self, key: str, ts: float) -> None:
        """null 点(断连 / 关键字段缺失)v3 处理(§3.2): 先封开放游程(z 覆盖不得横跨断连期,
        R2)再推进/开启 n 游程; latest 镜像置全 None 点(§05.2 全局 null 语义), 基线不动。"""
        point = TrafficSamplePoint(
            ts=ts,
            dl_rate=None,
            up_rate=None,
            dl_total=None,
            up_total=None,
            dl_session=None,
            up_session=None,
            dl_inc=None,
            up_inc=None,
        )
        self.latest[key] = point
        self._round_keys.add(key)
        self._advance_run(key, ts, "n")

    def _seal_run(self, key: str, end_dl: Optional[int] = None, end_up: Optional[int] = None) -> None:
        """封口开放游程(v3 §3.2, 各触发共同出口): 封口 = 成为 buffer 记录(不单独落盘;
        跨 flush 滞留内存, 随下次封口或 stop() 落盘)。dt 基准在 _append_record 按块头/
        非块头解析(链上锚点定约, §09.2)。无开放游程零操作。

        形态 D(plan 26-10-16-1509 §04): z 记录的末端锚点(end_dl/end_up)按「调用方手上
        的实测样本 > 游程内最后一条零样本读数 > 开启快照」解析(见 _resolve_run_end), 随
        记录落盘进 z 行末端列并供 agg 摊配; 封口触发共五条路径, 不传参的路径(stop() /
        改间隔关块等)走游程跟踪值兜底。n 游程无观测不携带。"""
        run = self._open_runs.pop(key, None)
        if run is None:
            return
        if run.kind == "n":
            rec = V4NullRun(run_len=run.samples)
        else:
            dl_end, up_end = self._resolve_run_end(run, end_dl, end_up)
            rec = V4ZeroRun(
                run_len=run.samples,
                dl_total=run.dl_total,
                up_total=run.up_total,
                dl_total_end=dl_end,
                up_total_end=up_end,
            )
        self._append_record(key, rec, run.start, run.last_seen)

    @staticmethod
    def _resolve_run_end(run: OpenRun, end_dl: Optional[int], end_up: Optional[int]) -> tuple:
        """z 游程封口末端锚点解析(形态 D 单点): 显式传入(触发封口的实测样本) > 游程内
        最后一条零样本读数 > 开启快照(显式退化)。末端值低于开启快照时按开启快照钳制 ——
        游程内计数器重置的落差不是增长(随后的重置关块逻辑会另立基线), 且保证 z 行末端列
        delta 非负(与冻结列的免费校验同源); 单槽游程(跨度退化)由摊配函数恒取开启快照。"""
        dl0, up0 = run.dl_total, run.up_total
        if end_dl is None or end_up is None:
            end_dl, end_up = run.last_dl_total, run.last_up_total
        if end_dl is None or end_up is None:
            end_dl, end_up = dl0, up0
        return (max(int(end_dl), dl0), max(int(end_up), up0))

    def _seal_all_runs(self) -> None:
        """封全部开放游程(stop() 钩子 / S2b 聚合封口接缝): 逐系列封口成 buffer 记录。"""
        for key in list(self._open_runs):
            self._seal_run(key)

    # ---------- 批量落盘(§3.3) ----------

    def _get_v4_store(self) -> TrafficV4Store:
        """写侧存储惰性构造(路径纯计算不触盘; data_dir 就绪由调用方保证)"""
        if self._v4store is None:
            self._v4store = TrafficV4Store(self._ctx.config.data_dir)
        return self._v4store

    def _close_block_and_reopen(
        self,
        key: str,
        rec: V4Sample | V4ZeroRun | V4NullRun,
        start_ts: float,
        end_ts: float,
        reset_log: Optional[str] = None
    ) -> None:
        """关块重开骨架单点(issue 26-10-11-0207 R10): 三个触发原因(00:00 硬切 / n-only
        前缀拆块 / 计数器重置)同构 —— _flush_series(close_block=True) 落盘旧块后本记录
        递归走 _append_record(成为新块首); reset_log 非空时先记一条审计(计数器重置专用)。
        调用方紧跟 return(分派在 _append_record 的新块首路径)。"""
        if reset_log:
            logger.info(reset_log)
        self._flush_series(key, close_block=True)
        self._append_record(key, rec, start_ts, end_ts)

    def _flush_series(self, key: str, close_block: bool = False) -> None:
        """单系列批量落盘(§3.3): 单次 open("a") 写待写记录(块头在该块首次 flush 随批写入,
        跨 flush 的同块只写一次头; v4 B 行携带块基线, r/z 行 delta 序列化每批需基线 ——
        block_base = (dl_base, up_base) 随批传)。dry_run / data_dir 为空(防御)静默跳过写,
        内存状态照常推进。OSError 不上抛(观测数据丢失无一致性后果, §01.1), 连续失败只
        告警一次; 失败丢弃本块并复位块状态(dt 链卫生: 避免半块游标错位, 下次成功写起新块)。
        关块(v4 §01 关块状态机): close_block(00:00 硬切 / 改间隔 / 计数器重置 / n 前缀
        拆块)或关块谓词 flush ∧ has_r_row —— 纯空闲块(z/n)跨 flush 开放不关。关块只复位
        块状态, 开放 z/n 游程不动(留内存, 封口后按块首立基线开新块 —— 空闲段盘上恰
        1 条长 z 行, 空闲期主文件零写入)。"""
        buf = self._buffers.get(key)
        if buf is None:
            return
        if buf.records:
            # acc 账本变化标记(S2, plan 26-11-21-1546): 本 flush 累计器有推进(记录入账)
            # —— 落盘失败也标记(观测保留在累计器, acc 行不得缺席); dry_run 标记无害
            # (acc 写侧有 persistence 闸)。直接调 _flush_series 的路径(Q3 保险闸/跨天
            # 硬切/改间隔/重置关块)不经 _flush_acc_rows, 标记保留到下一次 flush 时点。
            self._acc_dirty.add(key)
            if self._persistence_on and self._ctx.config.data_dir:
                header = None
                if buf.start_epoch is not None and not buf.header_written:
                    header = (buf.start_epoch, buf.interval_s)
                try:
                    self._get_v4_store().append_records(
                        key, buf.date_str, header, tuple(buf.records), (buf.dl_base, buf.up_base)
                    )
                    if header is not None:
                        buf.header_written = True
                    if key.startswith(_TORRENT_KEY_PREFIX):
                        self._has_data.add(key)  # 天文件已落盘: 数据门缓存翻真
                        self._no_data.discard(key)
                    self._persist_warned = False
                except OSError as e:
                    if self._persist_warned:
                        logger.debug(f"流量采样 | {key} 批量落盘失败(持续): {e}")
                    else:
                        logger.warning(f"流量采样 | {key} 批量落盘失败(本批数据丢失, 后续失败不再重复告警): {e}")
                        self._persist_warned = True
                    self._reset_block(buf)
            buf.records = []
            buf.slots = 0
        if close_block or buf.has_r_row:
            # 关块(谓词见 docstring): 块状态整体复位, 之后的记录按块首立基线开新块
            self._reset_block(buf)

    @staticmethod
    def _reset_block(buf: "BlockBuffer") -> None:
        """块状态整体复位 8 字段单点(issue 26-10-11-0207 R10): 落盘失败放弃与关块两处
        逐字同 —— 复位后记录按块首立基线开新块。slots/records 由调用方各自清(两者在
        失败路径不清)。"""
        buf.start_epoch = None
        buf.date_str = None
        buf.header_written = False
        buf.dl_base = None
        buf.up_base = None
        buf.has_r_row = False
        buf.last_dl_total = None
        buf.last_up_total = None

    def _maybe_flush_all(self, conf: Any, now: float) -> None:
        """flush 驱动(§3.3): handler 内计时, now - last_flush >= flush_interval -> 全系列
        批量 flush + 聚合封口 + 种子淘汰(§4.2/§4.5 时点)。进程首轮只记时不提前 flush
        (批量优先; 崩溃窗口 <= flush_interval 不变)。暂停期间 handler 不跑、缓冲滞留,
        恢复后首轮补 flush —— 语义正确。S3 追加(plan 26-11-21-1546 D13): flush 时点末尾
        过一遍 raw 保留窗清理的每日闸(跨日才 spawn daemon; 只加检查, flush 硬序不动 ——
        raw 追加 -> agg 封口 -> acc 随批 -> 压实检查全部在 _flush_all_series 内原样)。"""
        if self._last_flush is None:
            self._last_flush = now  # 进程首轮: 只记时点不提前 flush(批量优先)
            return
        if now - self._last_flush < conf.flush_interval:
            return
        self._last_flush = now
        self._flush_all_series()
        self._maybe_evict(conf, now)
        self._maybe_spawn_raw_prune(now)  # D13 每日闸: 跨日才 spawn 清理 daemon(每天至多一次)
