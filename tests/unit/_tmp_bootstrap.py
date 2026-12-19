r"""测试临时目录自举 + 写重型测试互斥锁(计划 26-11-02-0657)。

进程启动极早期由 tests/unit/conftest.py 模块级调用一次(`bootstrap()`)。职责:

1. 探测实例唯一临时根: 候选顺序 R: → H: → 系统 temp(单一配置点 TMP_ROOT_CANDIDATES,
   唯一一份, 引用者 import 不得复制字面量 —— 散落守卫见 tests/unit/test_tmp_bootstrap.py;
   映射盘共享(Z:\R)不可入候选, 撤回实证见元组尾注);
2. 外部 TMPDIR(值不含 BOOTSTRAP_MARK)不再拒收退出: 响亮警告([WARN] 打印原值/pid/已忽略 +
   已由自举接管)后清掉外部值, 照常探测接管(R→H→%TEMP%); 保留「不许静默」原则(旧 config
   写死 R:/ 自 2026-09-23 引入起在本机静默回落从未生效 40 天 —— 教训就是不许静默),
   但不再要求调用者记得 env -u TMPDIR(12 次复发的根因); 要换根改 TMP_ROOT_CANDIDATES 单一配置点;
3. 幂等: 已自举(值含标记, 如 xdist worker / 嵌套 pytest 继承 env)则复用, 不重探测;
4. 残留清扫(异步, 计划 26-12-19-0719 D1-D5): 按目录名 hash8 分组, 组内按目录 mtime 倒序
   (并列按名字) —— 形制匹配的根全参与排名(活 pid 也占名额, 只是不入选); 配额 = 每 clone 保留
   最近 3 个实例根, 而当前运行根在清扫之后才创建、预先占 1 个名额 ⇒ 既存根只保留最近 2 个;
   删除候选 = ((既存根名次 > 2 且 根龄 >= RANK_EVICT_MIN_AGE_HOURS) 或 根龄 >= CLEAN_AGE_HOURS)
   且 内嵌 pid 已死(两个上限取严: 第 3 名满 1h 宽限即清, 超过 12h 连前 2 名也清);
   活 pid 永不入选, 形制不匹配的条目不碰; 占坑残骸
   <name>.deleting-<claimpid> 不占名次名额, 只在 claim pid 已死且龄达阈值时入选(D5)。
   自举只挑名单(reap_candidates) -> 逐个改名占坑(失败跳过) -> spawn 脱离进程的后台删除
   worker(reap_worker: 只读文件/目录先清只读属性再重试), 本进程不等删除完成(D3/D4: 不写日志、
   不打印、不记盘, 删不掉留原地等下轮)。
   旧实现的根因: shutil.rmtree(d, ignore_errors=True) 在 Windows 上删只读文件失败被静默吞掉,
   残骸 mtime 仍老、pid 仍死 ⇒ 每轮重试每轮失败 ⇒ 永久残留(2026-12-19 只读实测, 见计划 §02);
5. 互斥锁(写重型): <系统temp>/auto-qb-locks/<仓库hash> mkdir 原子抢占, 失败 rc=3,
   僵尸(pid 死 / CreateTime 不符)自愈, sessionfinish + atexit 双释放;
6. coverage 落实例根, 不再脏仓库根: COVERAGE_FILE env(对 xdist worker/子进程有效)
   + conftest 的 pytest_configure 调 retarget_cov_data_file()(修主进程 pytest-cov
   早于 conftest 的 .coverage 绑定 —— env 对它无效, 实测见该函数 docstring)。

新增测试文件登记 (AGENTS.md: 新增测试同步头部 docstring 清单; 计划 26-12-04-0912 cmd 步):
- tests/unit/test_git_backup.py: git.backup 纯函数 + 幂等/只读守阵 pytest (计划 26-12-14-2136 P1: clone-id 稳定按路径区分、指纹只读随内容变、fail-fast 三键推荐无图形符号、ls-remote 指纹解析只认本 clone、端到端重复 no-op 且工作区/index 字节不变)
- tests/unit/test_git_backup_recovery.py: git.backup 恢复演练 pytest (计划 26-12-14-2136 batch2b: 从备份库 backup ref 恢复 HEAD/分支/已跟踪/未跟踪到临时 clone 断言内容一致, 且源仓库工作区/index 字节不变)
- tests/unit/test_kb_pit_cmd.py: kb.pit 五命令 pytest (recur / tag-add / tag-rm / show / check --staged)
- tests/unit/test_state_delivery_fixture.py: B0 / S0-fixture 夹具守阵、载荷量具、改造前数字与做差预研
- tests/unit/test_web_group_short_key.py: S2 组短号边界、五处入口 400/404、URL 长度与反查索引发布守阵
- tests/unit/test_webui_s3_client_seam.py: S3 前端合并缝叠加语义、成员补丁反查重物化与真值快照 node 电池
- tests/unit/test_web_state_gzip.py: S5 /api/state 端点内 gzip 的触发条件、1 KB 边界、参数不回显与 SSE 隔离守阵
- tests/unit/test_webui_s6_view_cursor.py: B8 / S6-view-cursor 300 代窗口常量、分视图游标接线与 node 实跑电池
- tests/unit/test_relocate_alias_dependency.py: 组内身份/删链门依赖权威 alias_dependency_of 真值表 pytest (计划 26-12-12-2211: 布局 x dir/file/direct x 等值/前缀内/兄弟/无关 x 清单可得/不可得; 兄弟种子不依赖, 清单不可得保守依赖)
- tests/unit/test_relocate_judgement_faces.py: 四判定面消费同一权威裁决接线守阵 pytest (计划 26-12-12-2211: evaluate_add / chain_gate_hits / _chain_gate_deps / foreign_gate_pass, spy 钉权威调用)
- tests/unit/test_relocate_judgement_text.py: 添加预检文案单点与四皮肤同源静态扫描 pytest (计划 26-12-12-2211: 常量同源、兄弟种子不误报别名永不删除、prism/atlas/console/flux 无文案副本)
- tests/unit/test_relocate_judgement_gate.py: AST 静态禁令 + 四面行为守阵 + 今日场景用例 pytest (计划 26-12-12-2211: save_path 裸判据白名单列理由、jr-ebead437e180 同根兄弟添加不弹窗不串落点、同 save_path 多记录兄弟种子不连累真依赖)
- tests/unit/test_relocate_scope_membership.py: 作用域命中的成员判据 pytest (issue 26-12-05-0530:
  判据 = hash 成员或声明文件恰是 job 的 plan 文件; 同文件夹多辅种组批量迁移 src==dst 的复现 /
  scope_hit / _physical_anchor / 组键 / 添加预检 / 两层自链接兜底 / rebuild_exhausted 文案)
- tests/e2e/traffic-fx-frames.spec.mjs: 流量图三症状像素/指令级钉(轴刻度随 L0 同量滑移 /
  每轨尾线与辉光末段唯一, 静止拍辉光回 n-1 / rewin 数据一次落地且显示锚一格滑入有 >2px 中间帧 /
  hidden->visible 同 seq 回场收口 redraw 且零残留 rAF)
- tests/unit/test_webui_seedview_partial_group_fallback.py: 种子页 groups 缺席时删除框部分组回退 node 电池 (方案 D: occ_key 惰性索引 / 四不触发 / _findGroup 合成最小组与权威优先级 / _delExpandHashes 补集 / _deleteView 与辅种页逐字段一致 / 辅种页零回归)
"""
from __future__ import annotations

import atexit
import hashlib
import os
import random
import re
import shutil
import stat
import string
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# ===== 单一配置点: 候选根(全局唯一, 引用者 import 不得复制字面量) =====
# (盘符根, 子路径); 系统 temp 用 None 表示 —— 探测时取 tempfile 默认(tempfile.tempdir
# 已清缓存重算前不可信, 故这里直接读环境变量, 与 gettempdir 同序但只取 TEMP/TMP/默认)。
TMP_ROOT_CANDIDATES = (
    ("R:\\", "Temp"),
    ("H:\\", "Temp"),
    (None, ""),  # 系统 temp 回落
    # ! 别把映射盘共享(Z:\R=宿主机内存盘, VMware HGFS)加进候选 —— 26-11-28 实测撤回: 映射盘被
    #   realpath 解析成 \\vmware-host\... UNC ⇒ 卷语义/搬迁闸门类用例成片假红(全量 187 failed),
    #   且 junction 在共享挂载上不可建(需本地 NTFS 卷)。内存盘共享只喂纯写面(见
    #   tests/real/seed.py::RAM_ROOT_CANDIDATES 与 rm04 的 _ram_root 探针), 实例根必须本地卷。
)

BOOTSTRAP_MARK = "auto-qb-tests"  # 自举值可识别标记(路径段)
CLEAN_AGE_HOURS = 12.0  # 残留清理年龄上限(计划 26-12-19-0719 D2: 与名次上限取严, 超过即清)
# 名次淘汰宽限: 第 3 名起也要龄 >= 1h 才清 (根名内嵌 pid 是启动该轮 pytest 的父进程,
# 嵌套子 pytest 继承自举值共用同一根; 父进程刚死时子进程可能还在写, 故不立即按名次清)
RANK_EVICT_MIN_AGE_HOURS = 1.0
LOCK_MARK = "auto-qb-locks"
RC_TEST_LOCKED = 3  # 写重型锁被占

_LOCK_HELD: Path | None = None
_INSTANCE_ROOT: Path | None = None
_BOOTSTRAPPED = False
_WORKER_PROCS: list = []  # 后台删除 worker 的 Popen 引用(防 GC 时的 ResourceWarning; 不 wait)

# 自举前的系统 temp 快照(模块导入即捕获, 早于任何 bootstrap() 调用): 供 tests/unit/conftest.py
# 的 --basetemp 越界告警取参照系。bootstrap() 会把 TMPDIR 改写成实例根, 之后
# tempfile.gettempdir() 返回实例根而不是系统 temp —— 快照必须在改写前冻结(计划 26-12-06-0854
# §04 S1: 自举上提到 tests/conftest.py 后, tests/unit/conftest.py 的本地快照会晚于自举)。
SYSTEM_TEMP_SNAPSHOT = tuple(
    v for v in (tempfile.gettempdir(), os.environ.get("TMPDIR"), os.environ.get("TEMP"), os.environ.get("TMP")) if v
)


def _norm(p: str | os.PathLike) -> str:
    """路径归一化(大小写/8.3 短名/\\?\\ 前缀), 与 sidefx._norm_path 同思路。"""
    s = os.path.realpath(os.path.abspath(str(p)))
    if s.startswith("\\\\?\\"):
        s = s[4:]
    return os.path.normcase(s)


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent.parent


def _repo_hash() -> str:
    return hashlib.sha1(_norm(_repo_root()).encode()).hexdigest()[:8]


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        h = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            if kernel32.GetExitCodeProcess(h, ctypes.byref(code)):
                return code.value == 259  # STILL_ACTIVE
            return False
        finally:
            kernel32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _proc_create_time(pid: int) -> float | None:
    """进程创建时间(epoch 秒); 取不到返回 None(僵尸判定降级由调用方处理)。"""
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        h = kernel32.OpenProcess(0x1000, False, pid)
        if not h:
            return None
        try:
            ct, et, kt, ut = (ctypes.c_ulonglong() for _ in range(4))
            if not kernel32.GetProcessTimes(h, ctypes.byref(ct), ctypes.byref(et), ctypes.byref(kt), ctypes.byref(ut)):
                return None
            return (ct.value / 10_000_000) - 11644473600  # FILETIME → epoch
        finally:
            kernel32.CloseHandle(h)
    try:
        return os.stat(f"/proc/{pid}").st_ctime
    except OSError:
        return None


def _system_temp() -> str:
    """系统 temp 根(不依赖 tempfile.tempdir 缓存): TMP/TEMP/USERPROFILE 同序回落。"""
    for var in ("TMP", "TEMP"):
        v = os.environ.get(var)
        if v and not _is_bootstrap_path(v):
            return v
    return tempfile.gettempdir()  # 最终兜底(此刻缓存尚未被本模块改写即系统值)


def _is_bootstrap_path(value: str) -> bool:
    return BOOTSTRAP_MARK in _norm(value).replace("\\", "/")


def _writable(root: Path) -> bool:
    try:
        root.mkdir(parents=True, exist_ok=True)
        probe = root / f".probe-{os.getpid()}"
        probe.write_text("x", encoding="ascii")
        probe.unlink()
        return True
    except OSError:
        return False


def _pick_root() -> Path:
    """按 TMP_ROOT_CANDIDATES 顺序探测, 首个可写者胜; 系统 temp 保底必可达。"""
    errors: list[str] = []
    for drive, sub in TMP_ROOT_CANDIDATES:
        if drive is None:
            base = Path(_system_temp()) / BOOTSTRAP_MARK
        else:
            base = Path(drive) / sub / BOOTSTRAP_MARK
        if drive is not None and not Path(drive).exists():
            continue  # 正常分支: 盘不存在走下一级(非失败)
        if _writable(base):
            return base
        errors.append(f"{base} 不可写")
    raise SystemExit(
        f"[FATAL] 临时根探测失败: 所有候选不可写 ({'; '.join(errors)})\n"
        f"候选顺序见 tests/unit/_tmp_bootstrap.py::TMP_ROOT_CANDIDATES(R→H→系统temp, 单一配置点)。"
    )


def _rand6() -> str:
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=6))


# ===================== 残留清扫: 选名单 / 占坑改名 / 后台强制删除(计划 26-12-19-0719) =====================

_ROOT_NAME_RE = re.compile(r"^([0-9a-f]{8})-(\d+)-[a-z0-9]{6}$")
# 占坑名: <实例根名>.deleting-<claimpid>; 反复占坑失败时后缀会叠加, 取最后一节为 claim pid(D5)
_REAP_NAME_RE = re.compile(r"^([0-9a-f]{8})-(\d+)-[a-z0-9]{6}(?:\.deleting-(\d+))+$")
CLAIM_MARK = ".deleting-"
KEEP_EXISTING_ROOTS = 2  # 既存根保留名额: 配额 3 根含当前运行根(当前根清扫后才创建 ⇒ 预占 1)


def reap_candidates(base: Path, now: float | None = None) -> list[Path]:
    """挑待清名单(纯选名单, 不同步删): 判据见模块头职责 4 / 计划 D1/D2/D5。

    - 分组: 目录名 hash8(实例根名首 8 位, 占坑名同样认);
    - 名次: 组内形制匹配的实例根按目录 mtime 倒序(并列按名字) —— 活 pid 的根也占名次(不入选而已),
      这样「同组保留总数 = 3」才成立(否则活根不占位会把保留数抬到 4);
    - 删除候选 =（(名次 > KEEP_EXISTING_ROOTS 且 龄 >= RANK_EVICT_MIN_AGE_HOURS) 或
      龄 >= CLEAN_AGE_HOURS）**且** 内嵌 pid 已死 —— 两个上限取严(第 3 名满 1h 宽限即清,
      过 12h 连前 2 名也清); 活 pid 永不入选; 形制不匹配不碰;
    - 占坑残骸(<name>.deleting-<claimpid>): 不占名次名额(已在删的残骸不是可用根), 只在
      claim pid 死 且 龄 >= CLEAN_AGE_HOURS 时入选(worker 落盘删除会刷新目录 mtime,
      12h 从最后一次删除起算, 不是下轮即清)。
    竞态: is_dir 与 stat 之间被并发清扫者/worker 删掉 ⇒ FileNotFoundError 跳过该条;
    其它 OSError(权限等)仍上抛, 不掩盖真实故障。
    """
    now = time.time() if now is None else now
    try:
        entries = list(base.iterdir())
    except OSError:
        return []
    ranked: dict[str, list[tuple[float, Path, float, int]]] = {}
    picked: list[Path] = []
    for d in entries:
        m_root = _ROOT_NAME_RE.match(d.name)
        m_stub = _REAP_NAME_RE.match(d.name)
        if m_root is None and m_stub is None:
            continue  # 形制不匹配: 不碰
        try:
            if not d.is_dir():
                continue
            mtime = d.stat().st_mtime
        except FileNotFoundError:
            # 并发清扫者已在 is_dir 与 stat 之间删掉该条目; 跳过这一条。
            # 只收口竞态: 权限等其它 OSError 仍上抛, 不掩盖真实故障。
            continue
        age_h = (now - mtime) / 3600.0
        if m_stub is not None:
            if age_h >= CLEAN_AGE_HOURS and not _pid_alive(int(m_stub.group(3))):
                picked.append(d)
            continue
        ranked.setdefault(m_root.group(1), []).append((mtime, d, age_h, int(m_root.group(2))))
    for group in ranked.values():
        group.sort(key=lambda item: (-item[0], item[1].name))  # mtime 倒序, 并列按名字
        for idx, (_mtime, d, age_h, pid) in enumerate(group):
            evict_rank = idx + 1 > KEEP_EXISTING_ROOTS and age_h >= RANK_EVICT_MIN_AGE_HOURS
            if (evict_rank or age_h >= CLEAN_AGE_HOURS) and not _pid_alive(pid):
                picked.append(d)
    return sorted(picked, key=lambda p: p.name)


def _claim_target(d: Path, claim_pid: int) -> Path:
    """占坑名: <旧名>.deleting-<claimpid>(改名本身即原子抢占; 仍匹配识别形制, 故残骸可回收)。"""
    return d.with_name(f"{d.name}{CLAIM_MARK}{claim_pid}")


def claim_and_spawn(candidates: list[Path], claim_pid: int | None = None) -> list[Path]:
    """逐个改名占坑(失败即跳过) -> 一次性 spawn 后台删除 worker(D3)。返回已占坑路径。"""
    pid = os.getpid() if claim_pid is None else claim_pid
    claimed: list[Path] = []
    for d in candidates:
        target = _claim_target(d, pid)
        try:
            os.rename(d, target)
        except OSError:
            continue  # 撞名/被并发抢占/已消失: 跳过, 不动别人的现场
        claimed.append(target)
    if claimed:
        try:
            _spawn_worker(claimed)
        except Exception:  # noqa: BLE001 — D4: spawn 失败不打印不记盘; 占坑残骸留待 D5 回收
            pass
    return claimed


def reap_stale(base: Path, claim_pid: int | None = None) -> list[Path]:
    """自举期残留清扫编排入口: 选名单 -> 改名占坑 -> spawn worker; 不等删除完成(D3)。"""
    return claim_and_spawn(reap_candidates(base), claim_pid)


_UNIT_DIR = Path(__file__).resolve().parent  # tests/unit: worker 用它 sys.path.insert 导本模块

# worker 引导: 同模块 reap_worker 为唯一实现(不另起脚本文件, 不依赖 CWD/已安装包)。
_WORKER_CODE = (
    "import sys; "
    "sys.path.insert(0, sys.argv[1]); "
    "import _tmp_bootstrap as b; "
    "sys.exit(b.reap_worker(sys.argv[2:]))"
)


def _worker_command(paths: list[str]) -> list[str]:
    """worker 命令行(纯函数, 可直接单测): python -c 引导同模块脏删除入口。"""
    return [sys.executable, "-c", _WORKER_CODE, str(_UNIT_DIR), *paths]


def _spawn_kwargs() -> dict:
    """脱离参数(纯函数): Windows DETACHED_PROCESS + 新进程组; POSIX start_new_session。"""
    if os.name == "nt":
        return {"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def _spawn_worker(paths: list[Path]) -> None:
    """拉起脱离进程的后台删除 worker。守阵拿它作接缝(monkeypatch 后不真起进程)。"""
    # 先回收已退出的旧 worker(避免僵尸/常驻句柄); poll 只看状态, 不阻塞等待
    _WORKER_PROCS[:] = [p for p in _WORKER_PROCS if p.poll() is None]
    proc = subprocess.Popen(
        _worker_command([str(p) for p in paths]),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        **_spawn_kwargs(),
    )
    _WORKER_PROCS.append(proc)  # 持引用防 Popen.__del__ 的 ResourceWarning; 不 wait(不等删除完成)


def _clear_readonly(path: str | os.PathLike) -> None:
    """清只读属性(stat.S_IWRITE): Windows 上只读文件/目录令 shutil.rmtree 报 PermissionError。

    兼送属主 rwx(S_IRWXU): POSIX 下目录要 w+x 才能删里面的子项, 只补 S_IWRITE 不够
    (0o400 目录补成 0o600 仍删不动子文件)。Windows 只认只读位, 多送位无影响。
    失败不抛出(路径可能已被删), 由 rmtree 失败回调的重试自然收敛。
    """
    try:
        os.chmod(path, os.stat(path).st_mode | stat.S_IWRITE | stat.S_IRWXU)
    except OSError:
        pass


def _retry_after_readonly(func, path, _exc) -> None:
    """rmtree 失败回调(onexc): 先把失败项与其父目录的只读属性一并清掉, 再重试一次原调用。

    为什么连父目录一起清: POSIX 下 unlink/rmdir 子项取决于父目录的 w+x —— 只读子目录
    (chmod 0o400)正好没有 w+x, 只清失败项自身的话在非 root POSIX 上重试仍 EACCES。
    """
    _clear_readonly(path)
    parent = os.path.dirname(os.fspath(path))
    if parent:
        _clear_readonly(parent)
    func(path)


def _force_rmtree(path: Path) -> bool:
    """强制删目录树(只读文件/目录先清只读属性再试); 返回是否删净。失败不打印不记盘(D4)。"""
    if not path.exists():
        return True
    try:
        shutil.rmtree(path, onexc=_retry_after_readonly)  # requires-python >=3.12
    except OSError:
        return False
    return not path.exists()


def reap_worker(paths: list[str] | tuple[str, ...] | None = None) -> int:
    """后台删除 worker 入口(同模块: 可被 `python -c` 引导, 也可被守阵直接调用)。

    逐个删净给定占坑目录; 删不掉(占用/权限/被强杀)留原地 → 占坑残骸由 D5 在 claim pid 死
    且龄 >= CLEAN_AGE_HOURS 后回收。恒返回 0: 退出码不承载业务结果(D4: 不打印不记盘)。
    """
    for raw in paths or ():
        try:
            _force_rmtree(Path(raw))
        except Exception:  # noqa: BLE001 — worker 不得把异常泄漏成非零退出/堆栈
            continue
    return 0


def _acquire_instance_root() -> Path:
    global _INSTANCE_ROOT
    if _INSTANCE_ROOT is not None:
        return _INSTANCE_ROOT
    env = os.environ.get("TMPDIR")
    if env:
        if _is_bootstrap_path(env):
            _INSTANCE_ROOT = Path(env)  # 幂等口: 继承自举值(xdist worker / 嵌套 pytest)
            return _INSTANCE_ROOT
        # 拍板 2026-12-03 D2: 响亮警告 + 清掉外部值继续自举, 不再 rc=4 退出。
        # 保留「不许静默」(旧 R:/ 配置静默失效 40 天的教训) —— 只是把退出改为 stderr 警告;
        # 不再让调用者每次都得记得 env -u TMPDIR(12 次复发的根因)。
        print(
            f"[WARN] 外部 TMPDIR 已忽略: {env!r}(进程 {os.getpid()})。\n"
            f"外部值被忽略, 已改由本模块自举接管(R→H→系统temp), 无须调用者清环境变量。\n"
            f"要换根, 改 tests/unit/_tmp_bootstrap.py::TMP_ROOT_CANDIDATES 单一配置点。",
            file=sys.stderr,
        )
        os.environ.pop("TMPDIR", None)
        tempfile.tempdir = None  # 清 gettempdir 缓存, 防外部值残留影响后续探测
    base = _pick_root()
    try:
        reap_stale(base)  # 只占坑 + spawn 后台 worker, 不等删除完成(D3)
    except Exception:  # noqa: BLE001 — D4: 清扫纯属尽力而为, 任何异常(名册/pid 探测/spawn)都不许中断自举
        pass
    for _ in range(8):  # mkdir 原子抢占, 撞名重摇
        root = base / f"{_repo_hash()}-{os.getpid()}-{_rand6()}"
        try:
            root.mkdir()
            break
        except FileExistsError:
            continue
    else:
        raise SystemExit(f"[FATAL] 实例根创建连续撞名 8 次: {base}")
    os.environ["TMPDIR"] = str(root)
    tempfile.tempdir = None  # 清 gettempdir 缓存, 强制按新 TMPDIR 重算
    _INSTANCE_ROOT = root
    # 响亮断言: 禁止静默降级(旧 R:/ 配置失效 40 天无人察觉的根因)
    actual = _norm(tempfile.gettempdir())
    expect = _norm(root)
    if actual != expect:
        raise SystemExit(
            f"[FATAL] TMPDIR 自举后 gettempdir()={actual} 未落在实例根 {expect} 下 —— "
            f"有插件先于本模块固化了 tempfile 缓存, 拒绝带病继续。"
        )
    os.environ.setdefault("COVERAGE_FILE", str(root / "cov"))
    return root


# ===================== 写重型互斥锁 =====================


def _lock_dir() -> Path:
    return Path(_system_temp()) / LOCK_MARK / _repo_hash()


def _is_write_heavy(argv: list[str]) -> bool:
    """宁重勿轻: 收集根含 tests 目录且无 -k 过滤 → 写重型取锁; 显式参数优先。

    AQ_TEST_LOCK=off|force 逃生口; 误判只许偏重(多等一次锁)不许偏轻(放回并发)。
    """
    mode = os.environ.get("AQ_TEST_LOCK", "").lower()
    if mode == "off":
        return False
    if mode == "force":
        return True
    args = " ".join(argv)
    has_tests_root = any(
        a in ("tests", "tests/", ".commands",
              ".agents/skills/commands") or a.startswith("tests\\") or a.startswith("tests/")
        for a in argv if not a.startswith("-")
    )
    has_filter = "-k" in args or re.search(r"tests[\\/]\S+\.py", args)
    return has_tests_root and not has_filter


def _read_lock(d: Path) -> dict:
    try:
        parts = (d / "owner").read_text(encoding="utf-8").splitlines()
        return dict(kv.split("=", 1) for kv in parts if "=" in kv)
    except OSError:
        return {}


def _lock_zombie(d: Path, info: dict) -> bool:
    try:
        pid = int(info.get("pid", "-1"))
    except ValueError:
        return True
    if not _pid_alive(pid):
        return True
    ctime = _proc_create_time(pid)
    if ctime is None:  # CreateTime 取不到 → 降级: 锁龄 > 6h 判僵尸
        try:
            return (time.time() - d.stat().st_mtime) > 6 * 3600
        except OSError:
            return True
    expect = float(info.get("create_time", "0") or 0)
    return abs(ctime - expect) > 1.0  # PID 复用: 同人不同皮


def acquire_test_lock(argv: list[str]) -> None:
    """写重型: 抢占失败 rc=3 打印持锁者; 排查型放行。僵尸锁自愈回收。"""
    global _LOCK_HELD
    if not _is_write_heavy(argv):
        return
    d = _lock_dir()
    d.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(3):
        try:
            d.mkdir()
            break
        except FileExistsError:
            info = _read_lock(d)
            if not _lock_zombie(d, info):
                who = (f"pid={info.get('pid', '?')} 启动={info.get('started', '?')} "
                       f"repo={info.get('repo', '?')}")
                print(
                    f"[FATAL] 写重型测试锁被占: {d}\n持锁者 {who}\n"
                    f"等其结束或排查后手动删锁目录(若确认持锁者已死)。",
                    file=sys.stderr,
                )
                raise SystemExit(RC_TEST_LOCKED) from None
            shutil.rmtree(d, ignore_errors=True)  # 僵尸自愈
    else:
        raise SystemExit(f"[FATAL] 锁目录反复抢占失败: {d}")
    ctime = _proc_create_time(os.getpid()) or time.time()
    (d / "owner").write_text(
        f"pid={os.getpid()}\ncreate_time={ctime}\nrepo={_norm(_repo_root())}\n"
        f"started={time.strftime('%Y-%m-%d %H:%M:%S')}\n",
        encoding="utf-8",
    )
    _LOCK_HELD = d
    atexit.register(_release_test_lock)


def _release_test_lock() -> None:
    global _LOCK_HELD
    if _LOCK_HELD is None:
        return
    d, _LOCK_HELD = _LOCK_HELD, None
    shutil.rmtree(d, ignore_errors=True)


def pytest_session_finish_hook() -> None:
    """conftest 的 pytest_sessionfinish 转调这里(与 atexit 双挂)。"""
    _release_test_lock()


def retarget_cov_data_file(config) -> None:
    """把 coverage 数据文件重定向到实例根(计划 26-11-02-0657 「coverage 落实例根」)。

    为什么不只靠 COVERAGE_FILE env(2026-11-02 实测): pytest-cov 在
    pytest_load_initial_conftests(tryfirst=True) 里就构造并 start() 了 Coverage ——
    早于任何 conftest 导入, 此刻 env 尚未由 bootstrap 设置, data_file 绑死为
    CWD 的 .coverage(=仓库根); 且 start() 后 CoverageData 已把含后缀的完整文件名
    缓存进 _filename, 事后改 config.data_file / _basename 均无效(实测 A/B/C/D 探针)。
    唯一有效面是改写主 cov 的 _data._filename(保留原后缀); combining_cov 到 finish
    才懒绑定, 改它的 config.data_file 有效。xdist worker 的 cov 在 sessionstart 才
    start(), 晚于 worker 自己的 conftest 导入 —— env 对 worker 天然有效, 无需修。
    依赖 pytest-cov==7.1.0 + coverage 7.x 私有面(uv.lock 钉版; 升级时随回归用例暴露)。
    """
    if _INSTANCE_ROOT is None:
        return
    plugin = config.pluginmanager.get_plugin("_cov")
    ctl = getattr(plugin, "cov_controller", None)
    cov = getattr(ctl, "cov", None)
    if cov is None:
        return
    target = str(_INSTANCE_ROOT / "cov")
    data = getattr(cov, "_data", None)
    filename = getattr(data, "_filename", None)
    if filename:
        base = getattr(data, "_basename", "") or ""
        suffix = filename[len(base):] if base and filename.startswith(base) else ""
        data._filename = target + suffix
    else:
        cov.config.data_file = target
    combining = getattr(ctl, "combining_cov", None)
    if combining is not None:
        combining.config.data_file = target


def bootstrap(argv: list[str] | None = None) -> Path:
    """入口: conftest 模块级调用。返回实例根。

    进程内幂等(计划 26-12-06-0854 §04 S1): tests/conftest.py 与 tests/unit/conftest.py 都会在
    模块级调用一次; 第二次若重跑 acquire_test_lock 会撞自己持有的写重型锁 -> rc=3。用模块级
    哨兵保证自举 + 抢锁只做一次, 不建第二个实例根。
    """
    global _BOOTSTRAPPED
    if _BOOTSTRAPPED:
        return _INSTANCE_ROOT
    root = _acquire_instance_root()
    acquire_test_lock(list(sys.argv[1:] if argv is None else argv))
    _BOOTSTRAPPED = True
    return root
