"""relocate_probe: 同机强探测 E1(假种一次性探测) —— 计划 26-11-04-0055 §04 P2

设计依据: 报告 26-11-03-2306 §11。用 qB 自己的搬运路径(setLocation)真写一次目标盘,
同时证明「qB 读得到本机 src」(证读: recheck 进 1.0)与「qB 写得到本机 dst」(证写:
本机 dst 出现文件且 size/SHA-1 一致、src 侧消失)。探测结论的缓存/消费在 relocate_mod
(P1 的 probe_get/probe_put)与执行链(P3 接线), 本模块只做探测与清理, 不做缓存决策 ——
调用方按 ProbeResult.env 决定是否写缓存(D7: FS 不可达(env=False)才缓存, 环境性失败
(env=True)不缓存, 下次重探)。

失败二分(报告 §11.3, 拍板 D7):
- env=False(FS 不可达, 可缓存): 证读超时(recheck 进不了 1.0)/ 证写超时或内容不符;
- env=True(环境性, 不缓存): 本机写探针失败(磁盘满/权限)/ add 被拒 / recheck 或
  setLocation 被 qB 拒绝 / 种子不可见 / API 异常(网络/凭据/连接中断)。

隔离与清理(报告 §11.4, 拍板 D8/R1/R2):
- 探针文件写入固定前缀临时子目录(`<src>/aqb-probe-<rand>/`, 不在 dst 根散落);
- add 参数: is_stopped=True(kb.pit show qb-api-std-optional-false-qb「添加选项」节: 停止位只能用
  is_stopped= 传, is_paused=False 会被库折成 None)、use_auto_torrent_management=False
  (optional 字段省略 = 回落 qB 会话默认, 恒显式下发)、category 空、tag=TAG_PROBE、
  无 tracker、autoTMM=false —— 避免被用户分类/自动管理规则搬走;
- 各阶段失败路径一律执行尽力清理(finally 语义), 绝不把探针种子留在用户 qB 里;
  清理失败不改变探测结论, 只进 evidence 并 logger.warning;
- 崩溃残留兜底: sweep_probe_residue 按 tag 扫描删除种子 + 按 pending 意图根集扫前缀临时
  目录(S5: 清理半途被杀的形态种子已删, 目录侧只能按根集在 FS 侧认领), 挂 relocate
  生命周期启动钩子。

qbapi 口径: 全部 qB 调用走 ctx.api(QbApi Facade 既有透传方法 torrents_add(文件方式)/
torrents_recheck/torrents_set_location/torrents_delete(delete_files=True)/torrents_info
(tag= 过滤)), 本文件不裸散 client 调用。S1 探测异步化(计划 26-11-10-2350, 风险表钉死处置)
新增的探测线程连接不在此口径豁免面之外: probe_thread_ctx 经 new_client 全新构造 qB client
(不共享主循环单例 Session)后仍包 QbApi 门面 —— 连接构造单点在 probe_thread_ctx, 调用面
纪律不变。
"""
import hashlib
import hmac
import os
import queue
import re
import secrets
import shutil
import threading
import time
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Callable, Iterable, Optional

from ...infra import clock
from ...infra import file_access
from .relocate_common import logger
from .relocate_units import TAG_PROBE  # 探测标签定义迁 units(S5-2): qbapi 豁免只走谓词, 本文件消费面不变

# ---------- 常量单点(计划 §04 P2-5: 每步独立短超时, 总预算收敛; 真机实测常态 ~1.3s) ----------

PROBE_DIR_PREFIX = "aqb-probe-"  # 临时子目录固定前缀(D8: 目录隔离不散落; 残留扫描按前缀认领)
# 目录认领第二因子(与 PROBE_DIR_PREFIX 相邻单点, 呼应 run_probe 的名字生成): 自产目录名恒为
# 前缀 + secrets.token_hex(6) = 12 位小写十六进制, 裸前缀单条件会把用户恰好叫 aqb-probe-old
# 之类的目录当残留静默 rmtree(不可恢复), 故目录认领除前缀外还须整体匹配十六进制 token。
# 长度窗口 6~12: 上界 12 容自产形状, 下界 6 兼容历史残留/测试夹具的 8 位形态; 认领谓词
# _is_probe_dir_name(紧随常量区)。
_PROBE_DIR_TOKEN_RE = re.compile(r"[0-9a-f]{6,12}")
PROBE_FILE_SIZE = 4096  # 探针内容 4KiB(单 piece)
PROBE_PIECE_LENGTH = 16384  # piece length 16KiB => 1 个 piece
PROBE_READ_TIMEOUT_S = 10.0  # 证读预算: 种子可见 + recheck 进 1.0
PROBE_WRITE_TIMEOUT_S = 10.0  # 证写预算: setLocation 后 dst 出现一致文件且 src 消失
PROBE_CLEANUP_TIMEOUT_S = 5.0  # 清理预算: deleteFiles + 轮询种子消失
PROBE_POLL_INTERVAL_S = 0.25  # 轮询间隔(报告 §11.2 实测口径)
# pending 条目超龄线(T3 启动清扫判据, 风险表 S1 行兜底面): 探测预算上界(证读 10 + 证读
# 轮询 10 + 证写 10 + 清理 5 = 35s, 另加 qB HTTP 超时 connect 3/read 10)x 裕度 ~3 => 120s。
# 超过它仍无 verdict 的 pending 条目按「线程死/verdict 丢失」清条目并记审计 —— 清扫接线
# 归 T3, 本常量与条目 ts 字段(relocate_mod.probe_pending_append)是其容器与常量位。
PROBE_PENDING_MAX_AGE_S = 120.0

# web 终态补发出站面上限(T4, 计划 26-11-10-2350 D8): relocate 持有的内存出站面按 drop-oldest
# 封顶, 防 webui 侧补发消费面缺失的病态堆积(正常面: 消费面每 resolve 至多投 1 条, webui 命令线
# 每轮排空, 常态在飞 0~几条)。64 对齐 WEB_RESULT_MAX 的护栏精神, 非调优值。
PROBE_RECEIPT_OUTBOX_MAX = 64

# 探测失败的机器分流码(D26 / Q29, plan 26-12-13-1656 §3.7): 取代前端按 15 个文本关键词
# 猜 env/fs 的旧口径(issue 26-12-02-0658 收编)。env=环境性失败未缓存, fs=文件系统不可达
# 已缓存; 只打到 env=True 探测终态与 fs 失败的 blocked 明细 reason 上, 不改人类可读 reason。
# 与 web 命令线回执的 code 键同值透出(api_cmd_result 与 SSE 都摊开 rec, 前端读 rec.code)。
PROBE_CODE_ENV = "probe_env"
PROBE_CODE_FS = "probe_fs"

# 探测结论合法取值(与 relocate_mod._PROBE_STATUSES 对齐)
STATUS_PASSED = "passed"
STATUS_FAILED = "failed"

# runner 合成 verdict 的稳定判语(线程内逃逸异常/线程侧连接构造失败; env=True 不缓存,
# T3 重放遇 blocked 终止自动链防自环, 下次真实触发再试)
PROBE_RUNNER_CRASHED_REASON = "runner_crashed"

# ---------- 目录名认领(残留目录扫描的命名闸, 与 PROBE_DIR_PREFIX/_PROBE_DIR_TOKEN_RE 相邻单点) ----------


def _is_probe_dir_name(name: str) -> bool:
    """探测临时目录名认领单点(与 _is_probe_torrent 同风格的保守认领): 前缀 + 自产 token 形状

    run_probe 自产目录名恒为 PROBE_DIR_PREFIX + secrets.token_hex(6) = 12 位小写十六进制,
    两个因子全命中才认领是探测临时目录: 只看前缀会把用户目录恰好叫 aqb-probe-old 之类的
    形状当残留静默 rmtree(不可恢复)。形状闸是 _PROBE_DIR_TOKEN_RE(紧邻 PROBE_DIR_PREFIX):
    尾段须整体是 6~12 位小写十六进制, 形状不命中一律不碰(删除不可恢复, 保守默认宁可漏扫)。
    """
    if not name.startswith(PROBE_DIR_PREFIX):
        return False
    return _PROBE_DIR_TOKEN_RE.fullmatch(name[len(PROBE_DIR_PREFIX):]) is not None


@dataclass
class ProbeResult:
    """一次 E1 探测的结论(status/reason/env/evidence)

    status: "passed" | "failed"; reason: 稳定的 snake 判语(P3/P5 按 env + reason 出文案);
    env: True = 环境性失败(D7: 不写缓存); evidence: 进 state 的证据 dict(JSON 兼容)。
    """

    status: str
    reason: str
    env: bool
    evidence: dict = field(default_factory=dict)


# ---------- 指纹(拍板 D3: 失效指纹 = host+port+username+password/api_key 哈希; R1#42 加盐) ----------


def new_probe_salt() -> str:
    """新指纹盐(生成单点): secrets 随机 16 字节 hex —— 生成策略变化只改这里

    盐存 state(relocate.probe_salt, 与探测缓存 relocate.probes 同键族, 经 RelocateModule.
    probe_salt/probe_salt_ensure 读写), 不进 config: 跨轮次状态统一进 state_file(黄金法则 3)。
    换盐(盐丢失/被清后重新生成) => 全部旧指纹键失效 => E1 缓存自然整体重探(语义不变)。
    """
    return secrets.token_hex(16)


def probe_fingerprint(qb_config: Any, salt: str = "") -> str:
    """qB 连接身份指纹: HMAC-SHA256(key=盐, msg="host|port|username|secret") hex 截短 16 位

    secret 取 password(登录凭据, 首选)或 api_key(5.x Bearer 直连, 备选), 两者有谁用谁,
    都空则空串。任一字段变化 => 指纹变化 => 缓存失效重探(P3 消费)。
    盐(R1#42): 无盐单轮 SHA1 的指纹值落 state 且随回执 note 外流, 泄露场景下可对弱
    qB 口令离线爆破; HMAC-SHA256 加随机盐后, 只拿到指纹值(日志/note 面)不可离线
    爆破 —— 盐只在 state, 不进日志/回执。盐缺省空串(state 缺失或只读面未生成的
    退化形态): 确定性可复现, 与带盐指纹必不同键, 不产生假命中。
    """
    host = getattr(qb_config, "host", "") or ""
    port = getattr(qb_config, "port", "") or ""
    username = getattr(qb_config, "username", "") or ""
    secret = getattr(qb_config, "password", "") or getattr(qb_config, "api_key", "") or ""
    raw = f"{host}|{port}|{username}|{secret}"
    return hmac.new(salt.encode("utf-8"), raw.encode("utf-8"), hashlib.sha256).hexdigest()[:16]


# ---------- 造种(报告 §11.1-1: 单文件 4KiB / piece 16KiB / 手工 bencode / 无 tracker / 非私有) ----------


def _bencode(obj: Any) -> bytes:
    """最小 bencode 编码(只够本模块造种用; 解码侧已有 hr/bencode.py, 不引第三方)"""
    if isinstance(obj, bool):
        raise TypeError("bencode 不接受 bool")
    if isinstance(obj, int):
        return b"i%de" % obj
    if isinstance(obj, bytes):
        return b"%d:%s" % (len(obj), obj)
    if isinstance(obj, str):
        data = obj.encode("utf-8")
        return b"%d:%s" % (len(data), data)
    if isinstance(obj, (list, tuple)):
        return b"l" + b"".join(_bencode(v) for v in obj) + b"e"
    if isinstance(obj, dict):
        out = [b"d"]
        for key in sorted(obj):  # 规范要求按键字节序排序
            encoded_key = key.encode("utf-8") if isinstance(key, str) else key
            out.append(_bencode(encoded_key))
            out.append(_bencode(obj[key]))  # 回查用原 key(编码副本只是输出形态)
        out.append(b"e")
        return b"".join(out)
    raise TypeError(f"bencode 不支持的类型: {type(obj)!r}")


def make_probe_content() -> bytes:
    """探针内容: 4KiB 随机字节(内容随机 => SHA-1 比对有区分度, 不可能撞上旧文件)"""
    return os.urandom(PROBE_FILE_SIZE)


def build_probe_torrent(content: bytes, name: str) -> bytes:
    """手工 bencode 的单文件 .torrent(约 102B): 无 announce(无 tracker)、无私有标志

    infohash = sha1(bencode(info)), 可由本函数输出反推 —— 单测用 hr.bencode.bdecode 回读钉结构。
    """
    info = {
        "length": len(content),
        "name": name,
        "piece length": PROBE_PIECE_LENGTH,
        "pieces": hashlib.sha1(content).digest(),
    }
    return _bencode({"info": info})


# ---------- 探测主函数 ----------


def _failed(evidence: dict, reason: str, env: bool, extra: dict | None = None) -> ProbeResult:
    """失败结论统一出口: 附加重写 evidence 后返回(保持各失败路径形状一致)"""
    if extra:
        evidence.update(extra)
    return ProbeResult(STATUS_FAILED, reason, env, evidence)


def _map_local(path: str) -> str:
    """qB 视角逻辑路径 -> 本机 syscall 路径(file_access.map_to_container 既有单点)

    与 relocate_proof._syscall / relocate_plan._syscall 同款: 未命中/无映射/查询失败
    原样返回 —— 宿主直跑(零映射)行为与不映射逐字节一致; 容器部署(path_map 非空)时,
    探测的本机读写侧必须经它换算, 否则本机 stat 不到 qB 视角路径, 证写超时(env=False)
    被永久缓存, 多成员组被永久硬拦。qB API 侧(save_path/location)保持逻辑路径不动。
    """
    try:
        fa = file_access.get_file_access()
        return fa.map_to_container(path) or path
    except Exception:  # noqa: BLE001 - 映射查询失败按原路径(本机直跑形态, 旧行为)
        return path


def _is_probe_torrent(tor: Any) -> bool:
    """探针种子认领单点(tag 命中只是「可能」, 前缀确认才认领; R1#37/#38/#41 三处同口径)

    种子名或保存路径尾段带固定前缀 PROBE_DIR_PREFIX 才认领是探测种子(sweep_probe_residue
    的 ours 双条件收敛于此, 本文件不再有第二套口径): 用户自己打了同名 tag 的种子两条
    全不中, 一律按非探针处理 —— 不认领、不 recheck/setLocation、不删文件。
    """
    if str(getattr(tor, "name", "") or "").startswith(PROBE_DIR_PREFIX):
        return True
    save_path = str(getattr(tor, "save_path", "") or "")
    return os.path.basename(save_path.rstrip("\\/")).startswith(PROBE_DIR_PREFIX)


def _await_probe_torrent(api: Any, deadline: float, evidence: dict) -> Any:
    """轮询按 tag 列种子直到探针种子可见(报告实测 add 后 ~0.26s 可见); 超时/异常返回 None

    按 tag 而非 hash 定位: add 响应形态跨版本分裂(Web API 2.14.0 前后), 而 tag 是我们
    自己下发的确定事实。tag 命中还须经前缀认领(_is_probe_torrent, R1#37): 用户自己打了
    同名 tag 的种子按不可见处理 —— 继续轮询等真探针出现, 绝不对它 recheck/setLocation。
    """
    while clock.SYSTEM_CLOCK.monotonic() < deadline:
        try:
            tors = api.torrents_info(tag=TAG_PROBE) or []
        except Exception as e:  # noqa: BLE001 - API 异常按环境性失败处理
            evidence["error"] = str(e)
            return None
        for tor in tors:
            if getattr(tor, "hash", None) and _is_probe_torrent(tor):
                return tor
        time.sleep(PROBE_POLL_INTERVAL_S)
    return None


def _read_progress_poll(api: Any, torrent_hash: str, deadline: float, evidence: dict) -> str:
    """轮询 recheck 进度; 返回 "ok" / "timeout"(FS 不可达方向) / "api_error"(环境性)"""
    while True:
        try:
            tors = api.torrents_info(torrent_hashes=[torrent_hash]) or []
        except Exception as e:  # noqa: BLE001 - API 异常(网络/连接中断)按环境性失败
            evidence["error"] = str(e)
            return "api_error"
        progress = getattr(tors[0], "progress", 0.0) if tors else 0.0
        if tors and float(progress or 0.0) >= 1.0:
            return "ok"
        if clock.SYSTEM_CLOCK.monotonic() >= deadline:
            return "timeout"
        time.sleep(PROBE_POLL_INTERVAL_S)


def _file_matches(path: str, expect_sha: str, expect_size: int) -> bool:
    """本机文件 size + SHA-1 双比对(任一不符/读不了都算不一致)"""
    try:
        if os.path.getsize(path) != expect_size:
            return False
        digest = hashlib.sha1()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest() == expect_sha
    except OSError:
        return False


def _write_proof_poll(dst_file: str, src_file: str, expect_sha: str, expect_size: int, deadline: float) -> str:
    """轮询证写: dst 出现一致文件且 src 消失; 返回 "ok"/"timeout"/"mismatch"

    dst 出现但内容尚不符可能是跨卷复制进行中(报告 §11.3: 跨卷时 qB 逐文件复制),
    不当场判 mismatch —— 统一收口在超时时刻再定性(dst 在场 = mismatch, 不在场 = timeout)。
    """
    while True:
        if os.path.isfile(dst_file) and _file_matches(dst_file, expect_sha, expect_size):
            if not os.path.exists(src_file):
                return "ok"
            # dst 已一致但源未消失: qB 只复制未搬走, 继续等( setLocation 语义应搬走)
        if clock.SYSTEM_CLOCK.monotonic() >= deadline:
            return "mismatch" if os.path.isfile(dst_file) else "timeout"
        time.sleep(PROBE_POLL_INTERVAL_S)


def _cleanup(api: Any, torrent_hash: str, dirs: Iterable[str], evidence: dict) -> None:
    """尽力清理(finally 语义): deleteFiles 删种子 -> 轮询消失 -> rmtree 两侧临时目录

    失败不抛不改变探测结论: 进 evidence["cleanup"] 并 logger.warning(R2: 启动扫描/人工兜底)。
    hash 拿不到(add 受理但按 tag 不可见, probe_hash=None)时按 tag 补一次定位删除(尽力,
    失败只 warning —— 残留由启动扫描兜底), 免得探针种子留在用户 qB 里。
    """
    info: dict[str, Any] = {"torrent_deleted": False, "torrent_gone": None, "dirs_removed": [], "residue": []}
    deadline = clock.SYSTEM_CLOCK.monotonic() + PROBE_CLEANUP_TIMEOUT_S
    if not torrent_hash:
        # 种子不可见(add 受理但按 tag 列不出)拿不到 hash: 按 tag 补删(此刻仍不可见 = 真没有,
        # 轮询空列表零动作)。认领面与可见性轮询/启动扫描完全同口径(R1#38 取「跳过」案):
        # 非认领条目(用户自己打了同名 tag 的种子)零动作只告警 —— 摘记录也会让用户种子静默
        # 移出 qB 中断做种(与 sweep R1#41 同语义), 认领条目才 delete_files=True
        try:
            for tor in api.torrents_info(tag=TAG_PROBE) or []:
                h = getattr(tor, "hash", None)
                if not h:
                    continue
                if not _is_probe_torrent(tor):
                    logger.warning(
                        f"relocate | probe: 补删遇到非探针的 tag={TAG_PROBE} 种子"
                        f"({getattr(tor, 'name', '') or h}), 跳过不动(保留种子记录与目录)"
                    )
                    continue
                try:
                    api.torrents_delete(torrent_hashes=[h], delete_files=True)
                    info["torrent_deleted"] = True
                except Exception as e:  # noqa: BLE001 - 尽力删除, 失败只告警
                    info["tag_delete_error"] = str(e)
                    logger.warning(f"relocate | probe: 按 tag 补删探测种子失败 {h}({e})")
        except Exception as e:  # noqa: BLE001 - 定位失败只告警, 结论不受清理失败影响
            info["tag_locate_error"] = str(e)
            logger.warning(f"relocate | probe: 按 tag 定位探测种子失败({e}) —— 残留由启动扫描清理")
    if torrent_hash:
        try:
            api.torrents_delete(torrent_hashes=[torrent_hash], delete_files=True)
            info["torrent_deleted"] = True
        except Exception as e:  # noqa: BLE001 - 清理路径不抛: 结论不受清理失败影响
            info["delete_error"] = str(e)
            logger.warning(f"relocate | probe: 删除探测种子失败({e}) —— 残留由启动扫描按 tag 清理")
        while clock.SYSTEM_CLOCK.monotonic() < deadline:
            try:
                if not (api.torrents_info(torrent_hashes=[torrent_hash]) or []):
                    info["torrent_gone"] = True
                    break
            except Exception as e:  # noqa: BLE001 - 轮询失败只记录, 继续目录清理
                info["gone_error"] = str(e)
                break
            time.sleep(PROBE_POLL_INTERVAL_S)
        if info["torrent_gone"] is not True:
            info["torrent_gone"] = False
    for d in dirs:
        try:
            shutil.rmtree(d)
            info["dirs_removed"].append(d)
        except FileNotFoundError:
            info["dirs_removed"].append(d)  # 本就不存在(如被整目录搬走): 视为清理完成
        except Exception as e:  # noqa: BLE001 - 同上: 只告警不抛
            info["residue"].append(d)
            logger.warning(f"relocate | probe: 临时目录清理失败 {d}({e})")
    leftover = sorted(d for d in dirs if os.path.exists(d))
    if leftover:
        info["residue"] = sorted(set(info["residue"]) | set(leftover))
        logger.warning(f"relocate | probe: 清理后仍有残留 {leftover} —— 启动扫描/人工清理兜底")
    evidence["cleanup"] = info


def run_probe(ctx: Any, src: str, dst: str) -> ProbeResult:
    """E1 同机强探测: 造种 -> 落源 -> add -> 证读(recheck) -> 证写(setLocation) -> 清理

    ctx: AppContext 形态(消费 ctx.api; 无 api/客户端视为环境性失败)。src/dst 是待证明
    同 FS 的一对目录(通常为组 content_root 与迁移目标卷根)。每步独立短超时(常量单点),
    各阶段失败路径都执行尽力清理(finally), 绝不把探针种子留在用户 qB 里。
    """
    started = clock.SYSTEM_CLOCK.monotonic()
    evidence: dict = {"method": "e1"}
    api = getattr(ctx, "api", None)
    if api is None or getattr(api, "client", None) is None:
        return _failed(evidence, "api_unavailable", True)
    token = secrets.token_hex(6)
    name = f"{PROBE_DIR_PREFIX}{token}.bin"  # info.name = aqb-probe-<rand>.bin
    src_dir = os.path.join(src, PROBE_DIR_PREFIX + token)  # D8: 临时子目录隔离(qB 视角逻辑路径)
    dst_dir = os.path.join(dst, PROBE_DIR_PREFIX + token)
    # 本机读写侧统一经 map_to_container 换算(major 修: 容器 path_map 部署下 qB 视角路径
    # 本机 stat 不到, 直用会证写超时被永久缓存); qB API 侧 save_path/location 保持逻辑路径
    local_src_dir = _map_local(src_dir)
    local_dst_dir = _map_local(dst_dir)
    local_src_file = os.path.join(local_src_dir, name)
    local_dst_file = os.path.join(local_dst_dir, name)
    evidence.update(name=name, src_dir=src_dir, dst_dir=dst_dir, size=PROBE_FILE_SIZE)
    content = make_probe_content()
    expect_sha = hashlib.sha1(content).hexdigest()
    evidence["sha1"] = expect_sha
    torrent = build_probe_torrent(content, name)
    probe_hash = None
    try:
        # a. 落源(本机写; 磁盘满/权限失败 = 环境性)
        try:
            os.makedirs(local_src_dir)
            with open(local_src_file, "wb") as f:
                f.write(content)
        except OSError as e:
            return _failed(evidence, "local_write_failed", True, {"error": str(e)})
        # b. add(paused/stopped 兼容: 停止位只能用 is_stopped= 传, 见 qb-api 坑档)
        try:
            api.torrents_add(
                torrent_files=[torrent],
                save_path=src_dir,
                category=None,
                tags=TAG_PROBE,
                is_stopped=True,
                use_auto_torrent_management=False,
            )
        except Exception as e:  # noqa: BLE001 - add 被拒(磁盘满/队列满/4xx) = 环境性
            return _failed(evidence, "add_rejected", True, {"error": str(e)})
        # c. 证读: 显式 recheck, 轮询 progress==1.0(qB 校验通过 = 读到了本机这份内容)
        tor = _await_probe_torrent(api, clock.SYSTEM_CLOCK.monotonic() + PROBE_READ_TIMEOUT_S, evidence)
        if tor is None:
            # 可见超时与 API 异常都是环境性(qB 状态/连接问题, 与 FS 无关)
            reason = "torrent_invisible" if "error" not in evidence else "api_error"
            return _failed(evidence, reason, True)
        probe_hash = tor.hash
        evidence["hash"] = probe_hash
        try:
            api.torrents_recheck(torrent_hashes=[probe_hash])
        except Exception as e:  # noqa: BLE001 - recheck 被拒 = 环境性
            return _failed(evidence, "recheck_rejected", True, {"error": str(e)})
        read_verdict = _read_progress_poll(
            api, probe_hash,
            clock.SYSTEM_CLOCK.monotonic() + PROBE_READ_TIMEOUT_S, evidence
        )
        if read_verdict == "api_error":
            return _failed(evidence, "api_error", True)
        if read_verdict != "ok":
            return _failed(evidence, "read_proof_timeout", False)  # FS 不可达方向(可缓存)
        evidence["read_ok"] = True
        # d. 证写: setLocation 到 dst 侧临时子目录, 本机轮询 dst 出现一致文件 + src 消失
        try:
            api.torrents_set_location(torrent_hashes=[probe_hash], location=dst_dir)
        except Exception as e:  # noqa: BLE001 - setLocation 被拒 = 环境性
            return _failed(evidence, "set_location_rejected", True, {"error": str(e)})
        verdict = _write_proof_poll(
            local_dst_file, local_src_file, expect_sha, len(content),
            clock.SYSTEM_CLOCK.monotonic() + PROBE_WRITE_TIMEOUT_S
        )
        if verdict != "ok":
            extra = {}
            if os.path.isfile(local_dst_file):
                extra["dst_seen"] = True
            if os.path.exists(local_src_file):
                extra["src_present"] = True
            return _failed(evidence, "write_mismatch" if verdict == "mismatch" else "write_proof_timeout", False, extra)
        evidence["write_ok"] = True
        evidence["elapsed_s"] = round(clock.SYSTEM_CLOCK.monotonic() - started, 3)
        return ProbeResult(STATUS_PASSED, "ok", False, evidence)
    finally:
        # e. 清理(所有出口都走): deleteFiles -> 轮询种子消失 -> rmtree 两侧临时目录(本机侧)
        _cleanup(api, probe_hash, (local_src_dir, local_dst_dir), evidence)


# ---------- 异步探测 runner(S1 基础设施, 计划 26-11-10-2350 §03/§06 D1/D3/D4/D9; 并轨 26-11-15-2340 刀4) ----------
#
# 主线(拍板 D1): run_probe 本体零改动原样进 daemon 线程; 结论经线程安全结果队列回主循环
# (D9, on_task_line 消费 —— T3 接线); 全局单飞(D3); 优雅退出不 join(D4, daemon=True, 残留
# 交 sweep_probe_residue)。本节是纯基础设施: 接线前不改变任何既有调用行为(_ensure_probe
# 仍同步调 run_probe, T2 才改造)。
# 线程纪律(kb.pit show concurrency-f5b830e6e9「主循环线程是唯一修改队列/state_file 的线程」):
# 探测线程只做两件事 —— 跑 run_probe 黑盒 + 把 (指纹, verdict) 投递结果队列; 零 state 写、
# 零建账、零 setLocation、零共享 store 写(线程侧连接自带全新 TorrentStore)。


class ProbeSingleFlight:
    """全局单飞槽(拍板 D3): 任一时刻至多一个探测在飞

    槽语义: try_acquire 占槽成功 = 探测受理(线程随即启动); 释放只在主循环消费 verdict 时做
    (T3: 清条目 -> 释放槽 -> kick 下一条) —— 探测线程完成不释放槽。「在飞」窗口 = kick 起到
    verdict 被消费止, 同指纹合并/等位语义(T2)都落在这个窗口内。槽位变化只发生在主循环线程
    (try_start 与 verdict 消费都是主循环面), 锁不承载跨线程协调, 只防将来误用。
    """
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._in_flight: Optional[str] = None

    def try_acquire(self, fingerprint: str) -> bool:
        """空闲则占槽并记在飞指纹返回 True; 已被占(不论指纹)返回 False 不等待"""
        with self._lock:
            if self._in_flight is not None:
                return False
            self._in_flight = str(fingerprint or "")
            return True

    def release(self) -> None:
        """释放槽(主循环消费 verdict 时调用); 幂等, 本就空闲也无害"""
        with self._lock:
            self._in_flight = None

    def in_flight(self) -> Optional[str]:
        """在飞指纹(空闲返回 None); T2 同指纹合并按它识别「在飞」请求"""
        with self._lock:
            return self._in_flight

    def busy(self) -> bool:
        """槽是否被占(在飞或 verdict 待消费)"""
        with self._lock:
            return self._in_flight is not None


def probe_thread_ctx(ctx: Any) -> Any:
    """构造探测线程专用 ctx(S1 风险表钉死处置: 独立 qB client, 不共享主循环单例 Session)

    run_probe 经 ctx 实际触达的面只有 ctx.api(实测 relocate_probe.run_probe 全体: torrents_add/
    torrents_info/torrents_recheck/torrents_set_location/torrents_delete + client 非空检查),
    线程侧按最小面重建: new_client 全新构造 qbittorrentapi Client(自带独立 requests Session)
    + 全新 TorrentStore(零共享可变面, 探测线程零 store 写)+ QbApi 门面(维持「qB 调用全走
    Facade」纪律)。QbApi 不注入 ctx —— D16 删种拦截的派生查询经 ctx.relocate 现取, 线程侧
    不读共享 relocate 派生面(拦截判定空根集放行; 探针种子本就在 D16 豁免面内, 语义一致)。

    qbittorrent 连接配置缺失 => client=None => run_probe 按 api_unavailable 环境性失败收口
    (与主循环同语义)。延迟导入: qbapi 经 modules 包聚合点回依本文件族, 包初始化环只能在
    调用期解(kick 在运行期调用, 不在 import 期)。
    """
    from ..qbapi import QbApi  # 延迟导入: qbapi -> modules.__init__ -> relocate_mod -> 本文件 的包环
    from ..qbclient import new_client
    from ...torrents import TorrentStore
    qb_conf = getattr(getattr(ctx, "config", None), "qbittorrent", None)
    client = new_client(qb_conf) if qb_conf is not None else None
    return SimpleNamespace(api=QbApi(client, TorrentStore(), None))


class ProbeRunner:
    """探测 runner(D1/D3/D9): run_probe 黑盒的线程化封装 + 全异常合成 verdict + 单飞槽互斥

    两个执行形态:
    - try_start(生产路径): 单飞槽空闲则占槽并起 daemon 线程(立即返回, 不等待); 槽被占返回
      False, 调用方按等位/同指纹合并语义处理(T2)。线程体 = 线程侧独立连接构造(probe_thread_ctx)
      + run_probe 本体 + 全异常捕获合成 failed verdict(env=True 不缓存) + 投递结果队列。
      受理即兑现: 不存在「kick 成功但 verdict 永不到」(线程侧连接构造失败/线程启动失败
      同样合成 verdict), 残余只有进程退出 —— pending 条目带 ts, 重启清扫按
      PROBE_PENDING_MAX_AGE_S 兜底(T3 接线)。
    - run_inline(注入路径): 与线程体同款执行面但同步内联执行, verdict 直接返回、不投递队列、
      不碰槽 —— 既有同步语义(跑完即得结论)经它保留(T2 的注入 seam, 对齐
      test_relocate_exec_probe_gate._stub_run_probe 的既有替身形态)。

    协作面全部可注入: queue(结果队列)/slot(单飞槽)/thread_ctx_factory(线程侧 ctx 构造)/
    probe_fn(run_probe 调用点)。缺省用模块级单例 PROBE_VERDICT_QUEUE/PROBE_SLOT 与本模块
    run_probe(调用期解析); 测试注入空队列与独立槽互不污染, probe_fn 传 lambda 转发可配合
    既有「monkeypatch 模块内 run_probe 名」的替身形态。
    """
    def __init__(
        self,
        *,
        queue: Optional[queue.Queue] = None,
        slot: Optional[ProbeSingleFlight] = None,
        thread_ctx_factory: Optional[Callable[[Any], Any]] = None,
        probe_fn: Optional[Callable[[Any, str, str], ProbeResult]] = None,
    ) -> None:
        self._queue = queue if queue is not None else PROBE_VERDICT_QUEUE
        self._slot = slot if slot is not None else PROBE_SLOT
        self._thread_ctx_factory = thread_ctx_factory or probe_thread_ctx
        self._probe_fn = probe_fn or run_probe

    def try_start(self, ctx: Any, fingerprint: str, src: str, dst: str) -> bool:
        """单飞槽空闲则占槽起 daemon 线程返回 True; 槽被占返回 False(调用方等位/合并)

        主循环线程调用(黄金法则#5: 线程的启动与 state/pending 的读写都只在主循环面)。
        线程零 state 写: run_probe 只消费线程侧独立 ctx.api(probe_thread_ctx 自建)。
        受理即兑现(与类 docstring 同一不变量): 占槽后 Thread 构造/.start() 失败(OS 线程
        资源耗尽等)时槽已占但无线程无 verdict —— 当场释放槽并按线程体同款合成 runner_crashed
        verdict 投递队列, 仍返回 True(受理成立, 结论经队列兑现, 槽位不永久占用直到重启)。
        """
        if not self._slot.try_acquire(fingerprint):
            return False
        try:
            threading.Thread(
                target=self._thread_body,
                args=(ctx, fingerprint, src, dst),
                name="relocate-probe",
                daemon=True,  # D4: 优雅退出不 join, 探测中途残留交 sweep_probe_residue 启动清扫
            ).start()
        except Exception as e:  # noqa: BLE001 - 线程起不来(RuntimeError can't start new thread 等)也必须兑现 verdict
            # 不收 BaseException: 本 try 跑在主循环线程面, KeyboardInterrupt/SystemExit 落在 .start() 上须原样传播
            # (捕获面收窄与线程体 _execute 的 BaseException 不同: 那边是 daemon 线程, 没人接逃逸异常)
            logger.warning(
                f"relocate | probe runner: 探测线程启动失败({e!r}) —— 释放单飞槽并合成 failed verdict"
                f"(reason={PROBE_RUNNER_CRASHED_REASON}, env=True 不缓存)"
            )
            self._slot.release()
            try:
                self._queue.put(
                    (
                        str(fingerprint or ""),
                        ProbeResult(
                            STATUS_FAILED, PROBE_RUNNER_CRASHED_REASON, True, {
                                "method": "e1",
                                "error": str(e)
                            }
                        )
                    )
                )
            except Exception as put_err:  # noqa: BLE001 - 投递失败(MemoryError 等现实失败面)只能留痕
                # 不收 BaseException: 本 put 同跑在主循环线程面, KeyboardInterrupt/SystemExit 落在 put 上须原样传播
                # (捕获面收窄与线程体投递的 BaseException 不同: 那边是 daemon 线程, 没人接逃逸异常)
                logger.error(
                    f"relocate | probe runner: verdict 投递失败({put_err!r}) —— 指纹 {fingerprint} "
                    "的结论丢失, pending 条目交重启超龄清扫(槽已当场释放)"
                )
        return True

    def run_inline(self, ctx: Any, fingerprint: str, src: str, dst: str) -> ProbeResult:
        """与线程体同款执行面, 同步内联执行: 返回 verdict, 不投递队列不碰槽

        fingerprint 参数只为与 try_start 同形(注入面替换时调用点零改动); 内联同步形态没有
        异步世界的「第二通道」, 结论经返回值交付, 调用方走既有同步语义(T2)。
        """
        return self._execute(ctx, src, dst)

    def verdict_queue(self) -> queue.Queue:
        """结果队列只读访问(T3 消费面): on_task_line 每拍 get_nowait 至多一条(D9 节流)

        生产缺省 = PROBE_VERDICT_QUEUE 模块单例; 测试经独立 runner 注入隔离。消费面只读
        不换队列 —— 队列的写入方只有探测线程体(try_start 受理即兑现路径含线程启动失败的
        合成 verdict), 单一写面不因本访问器破口。
        """
        return self._queue

    def slot(self) -> ProbeSingleFlight:
        """单飞槽只读访问(T3 消费面): 消费按 in_flight() 判槽归属后 release()

        槽的释放只在主循环消费 verdict 时做(类 docstring 不变量), 消费面按 verdict 指纹
        与 in_flight() 的归属判据决定释放与 kick 下一条(desync 防御面), 不盲放。
        """
        return self._slot

    def _execute(self, ctx: Any, src: str, dst: str) -> ProbeResult:
        """线程侧连接构造 + run_probe 黑盒调用; 任何逃逸异常合成 failed verdict(env=True)

        捕获面到 BaseException: 线程内 SystemExit 等非常规逃逸同样不得吞 verdict ——
        「线程死 -> verdict 永不到 -> pending 挂死」是本 runner 存在的第一动因(风险表 S1 行)。
        合成 verdict env=True(环境性失败不缓存, 与 FS 可达性无关), evidence 带原异常文本;
        槽的释放与条目清理在主循环消费该 verdict 时照常走(T3), 自动链由防自环规则终止。
        """
        try:
            return self._probe_fn(self._thread_ctx_factory(ctx), src, dst)
        except BaseException as e:  # noqa: BLE001 - 线程体任何逃逸都必须落到 verdict, 不许吞
            logger.warning(
                f"relocate | probe runner: 探测线程内异常({e!r}) —— 合成 failed verdict"
                f"(reason={PROBE_RUNNER_CRASHED_REASON}, env=True 不缓存)"
            )
            return ProbeResult(STATUS_FAILED, PROBE_RUNNER_CRASHED_REASON, True, {"method": "e1", "error": str(e)})

    def _thread_body(self, ctx: Any, fingerprint: str, src: str, dst: str) -> None:
        """daemon 线程体: _execute + 投递; 投递自身失败只留痕(丢 verdict 的槽位/pending 残留
        交重启超龄清扫 —— 投递失败是进程级故障, 线程内无自救面)"""
        verdict = self._execute(ctx, src, dst)
        try:
            self._queue.put((str(fingerprint or ""), verdict))
        except BaseException as e:  # noqa: BLE001 - 进程收尾窗的队列故障: 只能留痕
            logger.error(
                f"relocate | probe runner: verdict 投递失败({e!r}) —— 指纹 {fingerprint} "
                "的结论丢失, 槽位与 pending 条目交重启超龄清扫"
            )


# 模块级单例(生产路径缺省协作面): 槽「全局单飞」(D3), 队列是探测线程 -> 主循环的唯一
# 跨线程通道(D9)。测试一律注入独立实例, 不消费这两个单例。
PROBE_SLOT = ProbeSingleFlight()
PROBE_VERDICT_QUEUE = queue.Queue()

# ---------- 启动残留扫描(R2: 崩溃在 add 之后 delete 之前会留探测种子+文件; S5 补目录侧兜底) ----------


def _probe_pending_roots(ctx: Any) -> list:
    """残留目录扫描根集(只读 pending 意图的 src/dst; S5 断点4 补洞的数据面)

    清理半途被杀的残留(_cleanup 种子已删、目录未删)没有种子记录可认领 —— tag 驱动的
    种子扫描看不见目录; 残留探测的 src/dst 根集唯一有账的地方是 pending 意图(D7 持久化,
    T2 先落账再 kick, start/apply 挂点里 sweep 先于 recover 跑, 扫描时账面完整)。本函数
    只读不写, 账面生命周期(超龄清扫/重 kick/消费清条目)仍归 T3 消费链 —— 与 pending
    账面清扫是两层, 不混淆不重复建。访问面全部防御式(getattr/try): 根集读不到 = 空集,
    绝不让残留扫描挡启动。
    """
    roots: list = []
    try:
        mod = getattr(ctx, "relocate", None)
        list_pending = getattr(mod, "probe_pending_list", None)
        entries = list_pending() if callable(list_pending) else ()
    except Exception as e:  # noqa: BLE001 - 根集读不到按空处理, 目录侧兜底本轮跳过
        logger.warning(f"relocate | probe: 残留目录扫描根集读取失败({e}) —— 目录侧兜底本轮跳过")
        return []
    for entry in entries or ():
        if not isinstance(entry, dict):
            continue
        for key in ("src", "dst"):
            root = str(entry.get(key) or "").strip()
            if root and root not in roots:
                roots.append(root)
    return roots


def _sweep_residue_dirs(ctx: Any) -> int:
    """按 pending 根集扫自产形状临时目录并整目录删除(目录侧兜底, S5 断点4 补洞)

    种子已删(清理半途退出)的残留没有种子可认领, 只能按根集在 FS 侧认领: 根的**直接子
    目录**名字须是自产形状(前缀 PROBE_DIR_PREFIX + 十六进制 token, 认领单点
    _is_probe_dir_name —— run_probe 只在根下建前缀子目录, setLocation 按整目录搬到对侧
    根, 深度恒为 1 —— 不递归, 不扩大认领面), 命名认领与 _is_probe_torrent/种子路径清理
    同一套纪律(本文件不设第二套口径); 非前缀目录、前缀同名文件与前缀同名但非 token
    形状的目录(用户恰好叫 aqb-probe-old 之类)一律不碰 —— 删除不可恢复, 形状不命中
    宁可漏扫。根集是 qB 逻辑路径, 经 _map_local 换算本机侧(与 run_probe 本机读写同
    纪律)。幂等: 清过的根二次扫描为空。返回清理的目录数(只进日志留痕, 不并入返回值
    —— 既有返回语义是种子条数)。
    """
    removed = 0
    for root in _probe_pending_roots(ctx):
        local_root = _map_local(root)
        try:
            children = os.listdir(local_root)
        except OSError:
            continue  # 根不存在/不可达(未落盘/映射缺失): 该根无目录残留可扫
        for child in children:
            if not _is_probe_dir_name(child):
                continue  # 非自产形状(非前缀/前缀同名但非 token 形状): 一律不碰
            path = os.path.join(local_root, child)
            if not os.path.isdir(path):
                continue  # 形状撞名文件不是探测目录, 不碰
            try:
                shutil.rmtree(path)
                removed += 1
                logger.warning(f"relocate | probe: 启动扫描清理残留探测目录 {path}")
            except Exception as e:  # noqa: BLE001 - 目录清理失败只告警
                logger.warning(f"relocate | probe: 残留探测目录清理失败 {path}({e})")
    return removed


def sweep_probe_residue(ctx: Any) -> int:
    """按 tag=TAG_PROBE 列种子, 前缀认领的探测残留 deleteFiles 删除并清理已知前缀的临时目录

    幂等(重复调用二次为 0), 异常一律吞掉只 logger.warning —— 扫描失败绝不能挡启动。
    准入双条件(保守默认, _is_probe_torrent 单点, 与可见性轮询/清理补删同口径): tag 命中
    只说明"可能"是探测种子, 种子名或保存路径带 aqb-probe 固定前缀才认领并删文件; 未被
    认领的条目(R1#41: 用户自己打了同名 tag 的种子)零动作只 warning —— 摘记录也会让用户
    种子静默移出 qB 中断做种, 种子与目录一概不碰; 目录侧同样只清自己命名规律的路径,
    且经 _map_local 换算本机侧(容器部署下 save_path 是 qB 逻辑路径, 直 rmtree 必空转)。
    种子已删的半途残留(清理中途退出, 断点4)没有种子可认领, 由 _sweep_residue_dirs 按
    pending 根集在 FS 侧补扫(返回值语义不变, 仍是种子条数)。
    """
    api = getattr(ctx, "api", None)
    if api is None or getattr(api, "client", None) is None:
        return 0
    try:
        tors = api.torrents_info(tag=TAG_PROBE) or []
    except Exception as e:  # noqa: BLE001 - 扫描失败只告警, 不挡启动
        logger.warning(f"relocate | probe: 启动残留扫描列种子失败({e})")
        return 0
    cleaned = 0
    for tor in tors:
        t_hash = getattr(tor, "hash", None)
        save_path = getattr(tor, "save_path", "") or ""
        if not _is_probe_torrent(tor):
            # tag 命中但前缀不认领: 用户自己的种子, 零动手(R1#41), 只告警留痕
            logger.warning(
                f"relocate | probe: 启动扫描遇到非探针的 tag={TAG_PROBE} 种子"
                f"({getattr(tor, 'name', '') or t_hash or '无hash'}), 跳过不动(保留种子记录与目录)"
            )
            continue
        try:
            if t_hash:
                api.torrents_delete(torrent_hashes=[t_hash], delete_files=True)
        except Exception as e:  # noqa: BLE001 - 单条失败不影响其余条目
            logger.warning(f"relocate | probe: 残留探测种子删除失败 {t_hash}({e})")
            continue
        cleaned += 1
        base = os.path.basename(str(save_path).rstrip("\\/"))
        if base.startswith(PROBE_DIR_PREFIX):  # 只清自己命名规律的目录(保守默认)
            target = _map_local(str(save_path))  # 逻辑路径 -> 本机 syscall 路径(容器部署下必换算)
            try:
                shutil.rmtree(target)
            except Exception as e:  # noqa: BLE001 - 目录清理失败只告警
                logger.warning(f"relocate | probe: 残留目录清理失败 {target}({e})")
    _sweep_residue_dirs(ctx)  # 目录侧兜底: 种子已删的清理半途残留按 pending 根集 FS 侧认领
    if cleaned:
        logger.warning(f"relocate | probe: 启动扫描清理上次崩溃残留探测种子 {cleaned} 个")
    return cleaned
