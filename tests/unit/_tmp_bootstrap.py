r"""测试临时目录自举 + 写重型测试互斥锁(计划 26-11-02-0657)。

进程启动极早期由 tests/unit/conftest.py 模块级调用一次(`bootstrap()`)。职责:

1. 探测实例根所在 base: 候选顺序 R: → H: → 系统 temp(单一配置点 TMP_ROOT_CANDIDATES,
   唯一一份, 引用者 import 不得复制字面量 —— 散落守卫见 tests/unit/test_tmp_bootstrap.py;
   映射盘共享(Z:\R)不可入候选, 撤回实证见元组尾注);
2. 外部 TMPDIR(值不含 BOOTSTRAP_MARK)不再拒收退出: 响亮警告([WARN] 打印原值/pid/已忽略 +
   已由自举接管)后清掉外部值, 照常探测接管(R→H→%TEMP%); 保留「不许静默」原则(旧 config
   写死 R:/ 自 2026-09-23 引入起在本机静默回落从未生效 40 天 —— 教训就是不许静默),
   但不再要求调用者记得 env -u TMPDIR(12 次复发的根因); 要换根改 TMP_ROOT_CANDIDATES 单一配置点;
3. 幂等: 已自举(值含标记, 如 xdist worker / 嵌套 pytest 继承 env)则复用, 不重探测;
4. 固定实例目录 + 自举时同步清空(计划 26-12-19-0719 D19-D24, R10 改线; 接管序列加内核级原子锁见下):
   每个 clone 一个固定目录 `<base>/<hash8>/`(只留 1 份), 接管序列由 `<base>/.<目录名>.lock` 串行化, 目录里放属主标记 `owner`(pid / create_time / repo /
   started, 与写重型锁的 owner 文件同形)。自举三种结局: 目录不存在 -> 建目录写标记(先在 `<目录名>.new-<pid>`
   下建好、再整目录改名就位, 所以它一出现就带着完整标记); 属主活着 -> 直接拒绝(rc=3, 打印属主, 提示排障参数);
   属主已死(标记缺失或内容读不懂也算; 标记文件本身读不动、或不是普通文件——链接 / 目录——不算, 按活着处理,
   不顺着链接读树外内容)-> 先把目录改名到 `<目录名>.old-<pid>`
   (被瞬时占用挡住时小退避重试, 合计约 2 秒), 再新建目录写标记, 然后进程内同步清空改名走的那份; 改名仍被拒
   (占用/权限)同样拒绝, 不降级成原地清空。
   - 接管锁(内核级原子锁, 彻底封死并发接管的残余窗口): 「读标记 -> 判定 -> 死目录改名到暂存 -> (复核) -> 就位」
     整段临界区由 `<base>/.<目录名>.lock` 串行化(前导点让排障参数形态校验直接拒绝它, 0 字节, 永不删除, 每目录名
     每 clone 一个)。Windows 用 `msvcrt.locking(LK_NBLCK)` 字节区间锁, POSIX 用 `fcntl.flock(LOCK_EX|LOCK_NB)`;
     锁随持有进程退出(含崩溃)由内核自动释放, 不留死锁。等锁总上限 LOCK_WAIT_LIMIT(5 秒, 轮询 LOCK_POLL_INTERVAL
     0.02 秒); 输家三种结局一律 rc=3 且绝不无锁推进: 等到锁后读到活属主 -> 「被占」打印属主; 等到上限仍拿不到
     锁 -> 「接管进行中」带锁文件路径与目录状态; 锁文件打不开 -> 「锁文件打不开」带路径(锁文件位置被换成链接、或
     打开到的不是打开前 lstat 的那一个, 同按打不开拒绝: POSIX 打开带 O_NOFOLLOW, 打开后 fstat 与打开前 lstat 核身份
     含 ctime, 删后原地重建 / inode 号复用也认得出; Windows 不比 ctime —— lstat 目录项缓存的 ctime 可能是旧值, 且
     O_RDWR|O_CREAT 打开已存在文件本身会刷新 fstat 的 ctime, 跨 open 比 ctime 对常驻 0 字节锁文件恒判不等
     (issue 26-12-22-2100 [Errno 10062]), 靠 ino / dev / reparse tag / 类型位 + 非链接核身份)。
     锁内不做清空(临界区要短,
     就位改名瞬时失败只小退避重试); 同号残骸的预清空在拿锁之前, 自己改名抢到的暂存与 pid 已死的残骸都在放锁
     之后同步清空;
   - 会话用的目录永远是新建的空目录: 上一轮残留(含覆盖率数据)随旧目录被改名带走, 不存在混入;
   - 改名成功还要核一遍暂存里的属主标记(纵深防御, 有锁之后正常走不到, 留给有人绕过互斥时兜底): 从读到「已死」
     到改名之间, 目录可能已被别人搬走、名字又被它的新目录占用, 那这一下搬走的就是活人的目录 —— 认出来立刻
     原样还回去, 再回头重读; 还回去也失败就按被占拒绝(rc=3), 不清暂存、不再重试(那份活目录留给以后的清扫按
     属主判活处理);
   - 同步清空只有 60 秒安全阀(CLEAR_TIME_LIMIT): 超了带着残留继续跑, 下一轮再清, 不设更小预算。接管成功后
     顺手清掉自己名下、pid 已死的 `.old-<pid>` 暂存与 `.new-<pid>` 残骸(改名途中 / 就位途中被杀留下的),
     只认精确形态, 不做前缀匹配; pid 还活着的一概不碰, 里面留着一个别的活进程的目录(标记读不动也算)也不碰;
   - 判活保守: _pid_alive 只把「pid 不存在」判死, 查不动(EPERM / 拒绝访问)一律判活; Windows 再核属主标记里记的
     进程创建时间, 对不上就是 pid 被复用, 判死; POSIX 不核。误判方向只能是多拒绝, 不能是多删。拒绝文案区分
     「确认活着」与「查不动(权限不足 / 标记读不动)按活处理」, 不设按龄兜底;
   - 排障参数 `--aq-tmp-dir=<自己的 hash8>.<后缀>`(D22): 把本轮实例目录指到 base 下的另一个目录, 只认
     「base 的直接一级子目录、点号分隔、以自己的 hash8 开头」一种形态, 形态不对拒绝启动(RC_BAD_TMP_DIR);
     后缀任一段不得以 old- / new- 开头(大小写无关: Windows 目录名不区分大小写)。pytest 经 PYTEST_ADDOPTS /
     ini addopts 认到的取值自举看不见, 由 tests/conftest.py::pytest_configure 与实际生效的目录名对账
     (debug_dir_mismatch), 不一致直接 UsageError, 不许静默落回默认目录。指定的目录走同一套接管规则, 被占
     同样拒绝。仅排障用; 套件内自起的嵌套 pytest 也靠它各用各的目录;
   - 清空遍历防链接调包: 两条平台分支。Windows 走路径遍历 + lstat 身份核对: 进目录前后各取一次 lstat 比对
     文件身份(文件号 / 卷 / reparse tag), 带链接或 reparse tag、或列目录途中身份变了的, 只摘链接本身, 不下钻;
     POSIX 走 fd 相对遍历: 目录一律 os.open(O_RDONLY | O_DIRECTORY | O_NOFOLLOW) 打开(符号链接原子拒入,
     读不了先清只读位再试一次), os.scandir(fd) 列子项, 子项的 stat / unlink / rmdir / chmod 全部带
     dir_fd=父目录 fd 或子目录 fd 相对执行, 不再按路径串重解析(父目录路径被换成链接也带不偏); stat 与 open 之间
     核身份(ino / dev / 类型位 / reparse tag 之外再比 ctime, 目录删后重建、inode 号被复用也认得出), 对不上不进不删;
   - 不写旧名兼容(D23): 不认 `<hash8>-<pid>-<rand6>` 与 `.deleting-*`, 不做兼容清理; 别的 hash8 开头的目录不碰。
   - 非致命告警的输出通道(2026-12-21 s4-verify 实测后补, 评审 r1 F1/F4 修, 评审 r2 F7 修): 自举期的 `[WARN]`
     行一律走 `_warn` 单点 —— stderr 是会把输出收走的捕获流(pytest 加载 conftest 期间默认 fd 级捕获
     EncodedFile / sys 级捕获 CaptureIO)时只暂存、不直接写 stderr(直接写会进捕获缓冲, 与 pytest 收尾回写 /
     pytest_configure 重放叠加成两遍), 由 `tests/conftest.py::pytest_configure` 调 `replay_warnings()` 在捕获
     挂起时重放一次; 不吞的流(`-s` / `--capture=no`、已透传的 tee-sys 的 TeeCaptureIO 带 `_other`、xdist
     worker 的 execnet 替换流)直出不暂存。自举期直接退出的拒绝出口(rc=3 / rc=4, 走不到 pytest_configure)
     在 raise SystemExit 前也重放一次, 暂存的告警不丢。可见性边界: 裸 pytest 与非静默任务(如 test.one)
     看得到; 静默任务(test.full / test.quick / test.commands, silent_success)成功输出只留结论行, `[WARN]` 会被
     引擎过滤。`[FATAL]` 出口不变(仍直写 stderr, 抛异常时 pytest 自己回写捕获内容)。
   为什么不再有后台删除 worker: 经 commands run 跑的 pytest 整棵进程树在宿主 Job 里, pytest 一退 worker 就被
   连带终止, 改名占坑做了、删除没做成(kb.pit show detached-child-killed-by-host-job)。
   更早实现的根因(留作备查): shutil.rmtree(d, ignore_errors=True) 在 Windows 上删只读文件失败被静默吞掉,
   残骸 mtime 仍老、pid 仍死, 每轮重试每轮失败, 永久残留(2026-12-19 只读实测, 见计划 §02);
5. 互斥锁(写重型): <系统temp>/auto-qb-locks/<仓库hash> mkdir 原子抢占, 失败 rc=3,
   僵尸(pid 死 / CreateTime 不符)自愈, sessionfinish + atexit 双释放;
6. coverage 落实例根, 不再脏仓库根: COVERAGE_FILE env(对 xdist worker/子进程有效)
   + conftest 的 pytest_configure 调 retarget_cov_data_file()(修主进程 pytest-cov
   早于 conftest 的 .coverage 绑定 —— env 对它无效, 实测见该函数 docstring)。

新增测试文件登记 (AGENTS.md: 新增测试同步头部 docstring 清单; 计划 26-12-04-0912 cmd 步):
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
- .commands/host/scripts/test_host_{executor,queue,cli,integration}.py (改动既有文件): daemon host 强杀运行中作业 cancel 契约 (计划 26-12-22-2222: Win/POSIX 两路径强杀进程树 + cancelled 终态/error/timed_out=False + _finish_locked 归一化回归 + queue 同步等终态/超时不死锁/并发幂等 + CLI 报错码/凭据脱敏 + 真管道槽释放 + 评审 r1 补无 aborter 能力/aborter 返回 False 无 _cancelling 残留/非 cancelled 收敛/wait_timeout 非法值/缺 Job 句柄/POSIX killpg 失败传播 + r2 补 Win cancel 优先级打桩/POSIX 已回收 pid 不发 killpg/cancelled 默认 error/两条异常出口 _cancelling 清理)
- tests/unit/test_visual_markers_config.py: 计划 26-12-16-0230 S1 + 26-12-23-1850 D20 配置层守阵 (web.visual_markers 校验/预置 6 项/显式清空/重复键与未知键矩阵/缺键默认回落/图标白名单同源四皮肤 67 个 SVG symbol 与非法 icon 聚合报错)
- tests/unit/test_visual_markers_editor.py: 计划 26-12-16-0230 S1 + 26-12-23-1850 D20 编辑器写路径契约 + 静态接线/node 电池 (定制面板配置结构与写盘契约、图标白名单选择器与槽位回落预览、偏好/接线守阵)
- tests/unit/test_visual_markers_render.py: 计划 26-12-16-0230 S2 + 26-12-23-1850 D20 渲染引擎守阵 node 电池 + 静态接线 (判定纯函数 matchRow/matchGroup/fill/tipText、compile icon 白名单与槽位回落、mixin vmkMapReload/memo/band 偏好、四皮肤 --vmk-* 令牌名集与层序规则、e2e visual-markers.spec.mjs 四皮肤行底色/叠加态/五主题现读)
- tests/unit/test_visual_markers_menu.py: 计划 26-12-16-0230 S3 + 26-12-23-1850 D20 行右键「标识」子菜单守阵 node 电池 + 静态接线 (子项含 tag/category 两类源与 vmk-cat id/空态/切换方向 tag add-remove + category set_category 先建后设与全员同分类清除不 POST/多选批量/单组 keys/在途重复点 no-op/D20 预置专属与槽位回落图标、注册表三支父项+mixin+四皮肤装载序、e2e visual-markers-quickmark.spec.mjs)
- tests/unit/test_gtm_cpp_integration_backend.py: 计划 26-12-20-2238 §03 + 阶段 E 评审 F4/F7–F12 与 r2 F16/F17/F19 后端契约 (配置 round-trip/校验空 caliber 兜底、指针与 tsv/dat 读取三族口径、规则变量门控、快照与曲线 DayRow 缺口告警、notify 新四键与 _hw 不污染、/collector 与 /import 代理、订阅器/状态路由 cpp provider、traffic_source 段入参 cpp 判定、month 严格窗口、_hw 按 (day, caliber) 分桶)
- tools/global-traffic-monitor-cpp/scripts/functional_selfcheck.py: 阶段 E 评审 F15 独立 collector_check 代理契约 (install|upgrade|uninstall 202/400/501 与 HTTPException(400))
- tests/unit/test_webui_static_r4_dialogs.py + test_webui_static_r4_config_hub.py (改动既有文件): 阶段 E 评审 F13/F14 与 r2 F20/F21 node 电池 (三族历史桶按方向回落/caliberHint fallback 消警/loadHistory 接线落账三族列、采集服务卡七类状态标记与按钮禁用矩阵/tmCppCollectorAction 与 tmGtmImport 成功失败回执/tmLoad provider 联动与 tmCaliberRow 字段项)
"""
from __future__ import annotations

import atexit
import ctypes
import errno
import hashlib
import io
import os
import re
import shutil
import stat
import sys
import tempfile
import time
from pathlib import Path
from typing import NoReturn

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
OWNER_MARK = "owner"  # 属主标记文件名: 实例目录与写重型锁目录同形(四行 k=v; 格式单点 _owner_mark_text / _read_mark)
LOCK_MARK = "auto-qb-locks"
RC_TEST_LOCKED = 3  # 写重型锁 / 实例目录被占(含改名暂存被拒): 与写重型锁同一个出口
RC_BAD_TMP_DIR = 4  # 排障参数 --aq-tmp-dir 形态不对: 与 pytest 命令行用法错误同码, 区别于 rc=3 被占
AQ_TMP_DIR_OPTION = "--aq-tmp-dir"  # 排障参数名(D22): tests/conftest.py 注册, 自举从 argv 读
CLEAR_TIME_LIMIT = 60.0  # 同步清空的安全阀(秒): 超了带着残留继续跑, 下一轮再清; 不设更小预算
LOCK_WAIT_LIMIT = 5.0  # 接管锁等锁总上限(秒): 打开锁文件与抢锁的重试共用这一个时限
LOCK_POLL_INTERVAL = 0.02  # 等锁轮询间隔(秒)
PUBLISH_ATTEMPTS = 5  # 就位失败放锁退避后重新拿锁重试的次数(锁外清暂名; 锁内不做长等待)
PUBLISH_RETRY_DELAY = 0.05  # 秒: 每次重试前等这么久
CLAIM_RETRIES = 5  # 改名抢占被拒(瞬时占用)时的小退避重试次数
CLAIM_RETRY_DELAY = 0.4  # 秒: 每次重试前等这么久(合计约 2 秒: 杀软 / 索引器 / 上一轮 worker 收尾的瞬时占用)
CREATE_TIME_TOLERANCE = 1.0  # 秒: 属主标记的创建时间与现役进程相差超过它 = pid 被复用
_OWNER_FIELD_LIMIT = 100  # 属主标记单字段打印上限(字符): 标记来自磁盘, 不许把任意长内容搬上终端
_LOCK_SUFFIX = ".lock"  # 接管锁文件名 `.<目录名>.lock`: 前导点让排障参数校验拒绝它, .lock 尾让残骸正则对不上
_STAGING_SEP = ".old-"  # 暂存名 <目录名>.old-<pid>: 属主已死的旧目录改名到这里(谁改名谁清, 放锁之后清)
_PENDING_SEP = ".new-"  # 就位暂名 <目录名>.new-<pid>: 建好目录与属主标记后整目录改名成 <目录名>

_LOCK_HELD: Path | None = None
_INSTANCE_ROOT: Path | None = None
_BOOTSTRAPPED = False
_KERNEL32 = None  # ctypes 的 kernel32 句柄(懒建单例, 见 _kernel32)

_now = time.monotonic  # 安全阀用的单调钟(测试可替换)
_sleep = time.sleep  # 退避等待(测试可替换)

# 自举前的系统 temp 快照(模块导入即捕获, 早于任何 bootstrap() 调用): 供 tests/unit/conftest.py
# 的 --basetemp 越界告警取参照系。bootstrap() 会把 TMPDIR 改写成实例目录, 之后
# tempfile.gettempdir() 返回实例目录而不是系统 temp —— 快照必须在改写前冻结(计划 26-12-06-0854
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


# ===================== 判活(保守, D24): 只有「pid 不存在」判死 =====================

_PROBE_ALIVE = "alive"  # pid 在, 且未退出
_PROBE_GONE = "gone"  # pid 不存在或已退出: 唯一判死的依据
_PROBE_UNKNOWN = "unknown"  # 查不动(权限 / 拒绝访问 / 其它): 判活
_WIN_ERROR_INVALID_PARAMETER = 87  # OpenProcess 查无此 pid 时的 last error
_WIN_STILL_ACTIVE = 259  # GetExitCodeProcess 对未退出进程的返回值


def _kernel32():
    """kernel32 的 ctypes 句柄(懒建单例)。

    use_last_error=True: ctypes 为每次外调保存 last error 的私有副本, _last_error() 取到的才是这次调用的错误码
    (ctypes.windll.kernel32 那份不保存, GetLastError 会被中间的调用冲掉)。只在 Windows 分支调用。
    """
    global _KERNEL32
    if _KERNEL32 is None:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.argtypes = (ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong)
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.GetExitCodeProcess.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong))
        k32.GetExitCodeProcess.restype = ctypes.c_int
        k32.GetProcessTimes.argtypes = (ctypes.c_void_p, ) + (ctypes.POINTER(ctypes.c_ulonglong), ) * 4
        k32.GetProcessTimes.restype = ctypes.c_int
        k32.CloseHandle.argtypes = (ctypes.c_void_p, )
        k32.CloseHandle.restype = ctypes.c_int
        _KERNEL32 = k32
    return _KERNEL32


def _last_error() -> int:
    return ctypes.get_last_error()


def _probe_pid_nt(pid: int) -> str:
    """Windows: 问 pid 状态。OpenProcess 失败只把 87(查无此 pid)当成不存在, 拒绝访问等一律算查不动。"""
    k32 = _kernel32()
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return _PROBE_GONE if _last_error() == _WIN_ERROR_INVALID_PARAMETER else _PROBE_UNKNOWN
    try:
        code = ctypes.c_ulong()
        if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
            return _PROBE_UNKNOWN
        return _PROBE_ALIVE if code.value == _WIN_STILL_ACTIVE else _PROBE_GONE
    finally:
        k32.CloseHandle(h)


def _probe_pid_posix(pid: int) -> str:
    """POSIX: kill(pid, 0) 只发探针不送信号。ESRCH = 不存在; EPERM 等 = 活着但无权问, 判活。"""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return _PROBE_GONE
    except (OSError, OverflowError, ValueError):
        return _PROBE_UNKNOWN
    return _PROBE_ALIVE


def _probe_pid(pid: int) -> str:
    return _probe_pid_nt(pid) if os.name == "nt" else _probe_pid_posix(pid)


def _pid_state(pid: int) -> str:
    """pid 的探测结论(_PROBE_GONE / _PROBE_UNKNOWN / _PROBE_ALIVE); 非法 pid 不问系统, 直接算不存在。"""
    if pid <= 0 or pid > 0xFFFFFFFF:
        return _PROBE_GONE  # 不可能有这样的进程
    return _probe_pid(pid)


def _pid_alive(pid: int) -> bool:
    """判活(D24 保守): 只把「pid 不存在」判死, 查不动(EPERM / 拒绝访问 / 其它)一律判活。

    误判方向只能是多拒绝, 不能是多删。本函数同时供写重型锁的僵尸判定使用: 改保守后锁只会更不容易被误抢。
    """
    return _pid_state(pid) != _PROBE_GONE


def _proc_create_time(pid: int) -> float | None:
    """进程创建时间(epoch 秒); 取不到返回 None(降级方向由调用方定)。"""
    if os.name == "nt":
        k32 = _kernel32()
        h = k32.OpenProcess(0x1000, False, pid)
        if not h:
            return None
        try:
            ct, et, kt, ut = (ctypes.c_ulonglong() for _ in range(4))
            if not k32.GetProcessTimes(h, ctypes.byref(ct), ctypes.byref(et), ctypes.byref(kt), ctypes.byref(ut)):
                return None
            return (ct.value / 10_000_000) - 11644473600  # FILETIME -> epoch
        finally:
            k32.CloseHandle(h)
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
        # 探针独占创建(O_CREAT|O_EXCL): 名字已被预置时直接失败, 不跟链覆写树外文件; 名尾带随机数, 不与同 pid 残留的旧探针撞名
        probe = root / f".probe-{os.getpid()}-{os.urandom(4).hex()}"
        if os.path.lexists(probe):
            return False  # Windows 没有 O_NOFOLLOW: 名字已被预置(含链接)就不开, 按不可写
        fd = os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            os.write(fd, b"x")
        finally:
            os.close(fd)
        os.unlink(probe)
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
    replay_warnings()
    raise SystemExit(
        f"[FATAL] 临时根探测失败: 所有候选不可写 ({'; '.join(errors)})\n"
        f"候选顺序见 tests/unit/_tmp_bootstrap.py::TMP_ROOT_CANDIDATES(R→H→系统temp, 单一配置点)。"
    )


# ===================== 固定实例目录: 属主标记 / 接管 / 同步清空 / 排障参数(计划 26-12-19-0719 D19-D24) =====================

# 排障参数的合法形态: <自己的 hash8>.<后缀>[.<后缀>...]。不含路径分隔符、盘符、冒号与空白, 所以值只能是
# base 的直接一级子目录(落不到 base 之外); 点号紧跟 hash8, 所以不会与旧名 <hash8>-<pid>-<rand6> 混淆。
_DIR_NAME_RE = re.compile(r"^(?P<hash8>[0-9a-f]{8})(?:\.(?P<seg>[A-Za-z0-9][A-Za-z0-9_-]*))+$")
_RESERVED_SEGMENTS = ("old-", "new-")  # 后缀任一段不得以它们开头: 暂存名与就位暂名的保留前缀, 防止排障目录被当成残骸
# 比较时大小写无关(先折小写): Windows 目录名不区分大小写, <hash8>.OLD-1 与暂存名 <hash8>.old-1 是同一个目录。


def _requested_dir_name(argv: list[str]) -> str | None:
    """从 argv 读排障参数 --aq-tmp-dir 的值; 未给返回 None。

    认 `--aq-tmp-dir=X` 与 `--aq-tmp-dir X` 两种写法, 重复给出时末次为准(与 argparse 一致); 裸 `--` 之后不再扫
    (pytest 把那之后的 token 当普通参数)。为什么直接读 argv: bootstrap() 在 conftest 模块导入期就跑, 早于 pytest
    解析命令行; 选项由 tests/conftest.py 的 pytest_addoption 注册(否则 pytest 报未知参数)。
    """
    value = None
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--":
            break
        if arg == AQ_TMP_DIR_OPTION and i + 1 < len(argv):
            value = argv[i + 1]
            i += 2
            continue
        if arg.startswith(AQ_TMP_DIR_OPTION + "="):
            value = arg[len(AQ_TMP_DIR_OPTION) + 1:]
        i += 1
    return value


def _reject_bad_option(value: str, reason: str) -> NoReturn:
    print(
        f"[FATAL] 排障参数 {AQ_TMP_DIR_OPTION} 形态不对, 拒绝启动: {value!r}\n原因: {reason}\n"
        f"NEXT: 只认 <自己的 hash8>.<后缀>(base 的直接一级子目录, 点号分隔, 仅排障用), "
        f"例: {AQ_TMP_DIR_OPTION}=<{_repo_hash()}>.nested。",
        file=sys.stderr,
    )
    replay_warnings()
    raise SystemExit(RC_BAD_TMP_DIR) from None


def _validate_dir_name(value: str, hash8: str) -> str:
    """校验排障参数取值(D22): 合法返回原值, 不合法直接拒绝启动(RC_BAD_TMP_DIR, 打印原因)。"""
    m = _DIR_NAME_RE.fullmatch(value)
    if m is None:
        _reject_bad_option(value, "只认 <自己的 hash8>.<后缀>: 不含路径分隔符、盘符、冒号、空白, 不许空段")
    if m.group("hash8") != hash8:
        _reject_bad_option(value, f"必须以本 clone 的 hash8 {hash8} 开头(不得指向别的 clone 的目录)")
    reserved = [seg for seg in value.split(".")[1:] if seg.lower().startswith(_RESERVED_SEGMENTS)]
    if reserved:
        _reject_bad_option(value, f"后缀段不得以 old- / new- 开头, 大小写都算(暂存名与就位暂名的保留前缀): {reserved}")
    return value


def _owner_mark_text(create_time: float | None) -> str:
    """属主标记正文(四行 k=v): 实例目录与写重型锁的 owner 文件同形, 格式单点在这里。"""
    return (
        f"pid={os.getpid()}\ncreate_time={'' if create_time is None else create_time}\n"
        f"repo={_norm(_repo_root())}\nstarted={time.strftime('%Y-%m-%d %H:%M:%S')}\n"
    )


def _read_mark(d: Path) -> dict | None:
    """读属主标记 -> dict。三种读不到必须分开:

    - 文件不存在(或 `d` 根本不是目录): 返回空 dict, 按「标记缺失」处理(属主已死, D19);
    - 内容读不懂(非 UTF-8 等): 返回空 dict, 同上(拍板说的「读不懂」指的就是这种);
    - 文件在、但读不动(拒绝访问 / 共享冲突等 OSError), 或 owner 不是普通文件(指向树外的链接 / 目录 / 其它),
      或 `d` 本身是链接 / 重解析点, 或打开到的与判定时不是同一个条目(lstat / stat 之后被换):
      返回 None, 调用方按属主活着处理 —— 拿不准不多删(D24), 更不顺着链接去读树外的内容。

    不先 lstat 再按路径 read_text(那样两步之间 owner 被换成链接、或 d 本身是链接时仍会顺着路径读到树外):
    POSIX 走 dir_fd 相对 + O_NOFOLLOW 打开后 fstat 核对身份(含 ctime)再读 fd(_read_mark_at); Windows 走 lstat +
    open + fstat 身份核对(_read_mark_path; Windows 上 lstat 的 ctime 对刚写完的文件可能是目录项缓存的旧值, 不比
    ctime, 靠非链接 + 同一文件身份)。两条都不按路径 read_text。
    """
    st_d, err = _lstat_result(os.fspath(d))
    if st_d is None:
        if err is not None and err.errno in (errno.ENOENT, errno.ENOTDIR):
            return {}
        return None  # d 读不动: 按标记读不动处理
    if _is_link_like(st_d):
        return None  # d 本身是链接 / 重解析点: 不顺着读
    if not stat.S_ISDIR(st_d.st_mode):
        return {}  # d 不是目录: owner 必不在, 按标记缺失
    if _use_fd_relative():
        return _read_mark_at(d, st_d)
    return _read_mark_path(d, st_d)


def _reuse_check_enabled() -> bool:
    """是否核对进程创建时间: 只在 Windows 核(FILETIME 精确); POSIX 的 /proc 没有可靠的创建时间, 不核。"""
    return os.name == "nt"


def _to_float(value) -> float | None:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


_OWNER_DEAD = "dead"  # 属主已死: 可以接管
_OWNER_ALIVE = "alive"  # 确认活着
_OWNER_UNKNOWN = "unknown"  # 查不动(标记读不动 / 问不到 pid / 创建时间核对不了): 按活着处理


def _owner_alive(info: dict | None) -> bool:
    """属主标记的判活(D24): 结论为「活」或「查不动」都算活着(拒绝接管, 不删), 只有确认已死才返回 False。

    结论细分见 _owner_state; 拿不准一律按活处理, 误判方向只能是多拒绝, 不能是多删。
    """
    return _owner_state(info) != _OWNER_DEAD


def _owner_state(info: dict | None) -> str:
    """属主标记的判活结论: _OWNER_DEAD / _OWNER_ALIVE / _OWNER_UNKNOWN(判据与 D24 一致)。

    - 标记读不动(None): 查不动;
    - pid 缺失 / 非整数 / 非法: 没有可信的属主, 按属主已死处理(标记读不懂也算死);
    - pid 不存在: 死; 问不到(EPERM / 拒绝访问): 查不动;
    - Windows 再核进程创建时间: 对不上 = pid 被复用, 判死; 标记没记或现役创建时间查不到 = 核不了, 查不动;
    - POSIX 不核创建时间: pid 活着就是确认活着。
    """
    if info is None:
        return _OWNER_UNKNOWN
    try:
        pid = int(str(info.get("pid", "")).strip())
    except (TypeError, ValueError):
        return _OWNER_DEAD
    probe = _pid_state(pid)
    if probe == _PROBE_GONE:
        return _OWNER_DEAD
    if probe == _PROBE_UNKNOWN:
        return _OWNER_UNKNOWN
    if not _reuse_check_enabled():
        return _OWNER_ALIVE
    expect = _to_float(info.get("create_time"))
    actual = _proc_create_time(pid)
    if expect is None or actual is None:
        return _OWNER_UNKNOWN
    return _OWNER_ALIVE if abs(actual - expect) <= CREATE_TIME_TOLERANCE else _OWNER_DEAD


def _held_by_live_other(info: dict | None) -> bool:
    """暂存 / 残骸里是否留着一个别的活进程的目录: 读不动按是。

    pid 是本进程自己的不算: 按 pid 归属的名字下只会有已死前主的遗留(否则 pid 复用时自己的暂存名在 POSIX 上
    永远腾不出来 —— 那里不核创建时间, 同号的 pid 一律算活着)。
    """
    if info is None:
        return True
    try:
        own = int(str(info.get("pid", "")).strip()) == os.getpid()
    except (TypeError, ValueError):
        return False
    return not own and _owner_alive(info)


def _clip(value, limit: int = _OWNER_FIELD_LIMIT) -> str:
    text = str(value)
    return text if len(text) <= limit else f"{text[:limit]}...(共 {len(text)} 字符, 已截断)"


def _describe_owner(info: dict | None) -> str:
    """属主 / 持锁者的一行描述。

    标记内容来自磁盘(同用户任何进程都能改写): pid 收成整数, 启动时间与 repo 限长后经 repr 转义再打印 —— 控制
    字符(终端转义序列 / 回车)与伪造的提示行不许原样出现在被拒会话的输出里(那些输出正是排障时照着读的)。
    """
    if info is None:
        return "标记读不动(权限不足或被占用), 按属主活着处理"
    raw_pid = str(info.get("pid", "?")).strip()
    try:
        pid = str(int(raw_pid))
    except ValueError:
        pid = repr(_clip(raw_pid))
    return f"pid={pid} 启动={_clip(info.get('started', '?'))!r} repo={_clip(info.get('repo', '?'))!r}"


def _liveness_note(state: str) -> str:
    """拒绝文案里「凭什么判活」: 确认活着与查不动分开说。查不动只给提权重跑的出路, 不设按龄兜底(那是多删方向)。"""
    if state == _OWNER_UNKNOWN:
        return (
            "属主判活查不动(标记读不动 / 权限不足问不到该 pid / 创建时间核对不了): 按属主活着处理, 不删不占。\n"
            "NEXT: 非提权会话打不开属主 pid 时(如该 pid 已被系统服务复用), 提权重跑一次即可按创建时间核对; "
            "要并行跑, 用排障参数"
        )
    return "NEXT: 等属主结束再跑。要并行跑, 用排障参数"


def _reject_occupied(d: Path, info: dict | None) -> NoReturn:
    print(
        f"[FATAL] 测试实例目录被占: {d}\n属主 {_describe_owner(info)}\n"
        f"{_liveness_note(_owner_state(info))} {AQ_TMP_DIR_OPTION}=<{_repo_hash()}>.<后缀> "
        f"另指一个目录(仅排障用)。",
        file=sys.stderr,
    )
    replay_warnings()
    raise SystemExit(RC_TEST_LOCKED) from None


def _reject_claim_failed(d: Path, staging: Path, info: dict | None, last: OSError | None = None) -> NoReturn:
    print(
        f"[FATAL] 测试实例目录接管被拒(改名暂存失败): {d} -> {staging}\n"
        f"上一轮属主 {_describe_owner(info)}(已死, 但目录改名仍被拒)\n"
        f"NEXT: 上一轮泄漏的进程可能还占着里面的文件, 或权限不足(已小退避重试 {CLAIM_RETRIES} 次、合计约 "
        f"{CLAIM_RETRIES * CLAIM_RETRY_DELAY:g} 秒; 最后一次: {last})。结束占用进程后重试; 要马上跑, 用排障参数 "
        f"{AQ_TMP_DIR_OPTION}=<{_repo_hash()}>.<后缀> 另指一个目录(仅排障用)。",
        file=sys.stderr,
    )
    replay_warnings()
    raise SystemExit(RC_TEST_LOCKED) from None


def _reject_staging_in_use(staging: Path, info: dict | None) -> NoReturn:
    print(
        f"[FATAL] 测试实例目录接管被拒: 暂存名 {staging} 下留着一个属主还活着的目录(上一轮接管没还回去的), "
        f"本进程不清它、不拿它腾地方。\n属主 {_describe_owner(info)}\n"
        f"NEXT: 等该属主结束(之后的清扫按它里面真实属主的死活回收), 或用排障参数 "
        f"{AQ_TMP_DIR_OPTION}=<{_repo_hash()}>.<后缀> 另指一个目录(仅排障用)。",
        file=sys.stderr,
    )
    replay_warnings()
    raise SystemExit(RC_TEST_LOCKED) from None


def _reject_restore_failed(d: Path, staging: Path, info: dict | None) -> NoReturn:
    print(
        f"[FATAL] 测试实例目录接管中止: 改名搬走的目录属主还活着, 原样还回又失败: {staging} -> {d}\n"
        f"属主 {_describe_owner(info)}\n"
        f"NEXT: 没有删任何东西 —— 那份活目录原样留在 {staging}; 之后的清扫只按它里面真实属主的死活处理, "
        f"不会因为名字里的 pid 已死就当残骸删掉。{d} 此刻被别人占着, 稍后重试; 要马上跑, 用排障参数 "
        f"{AQ_TMP_DIR_OPTION}=<{_repo_hash()}>.<后缀> 另指一个目录(仅排障用)。",
        file=sys.stderr,
    )
    replay_warnings()
    raise SystemExit(RC_TEST_LOCKED) from None


def _reject_takeover_exhausted(d: Path, last: OSError | None, stuck: list[str] | None = None) -> NoReturn:
    stuck_note = f"\n没清掉的残骸: {', '.join(stuck)}" if stuck else ""
    print(
        f"[FATAL] 实例目录就位连续失败 {PUBLISH_ATTEMPTS} 次: {d}" + (f"(最后一次: {last})" if last else "") + stuck_note +
        f"\nNEXT: 多半是瞬时占用(杀软 / 索引器)或权限问题, 稍后重试; 反复出现就用排障参数 "
        f"{AQ_TMP_DIR_OPTION}=<{_repo_hash()}>.<后缀> 另指一个目录(仅排障用)。",
        file=sys.stderr,
    )
    replay_warnings()
    raise SystemExit(RC_TEST_LOCKED) from None


def _reject_lock_busy(path: Path, base: Path, name: str, last: OSError | None = None) -> NoReturn:
    d = base / name
    if os.path.lexists(d):
        state = f"目录在, 属主 {_describe_owner(_read_mark(d))}"
    else:
        state = "目录不存在"
    print(
        f"[FATAL] 测试实例目录接管进行中: 另一个会话正持着接管锁(等锁 {LOCK_WAIT_LIMIT:g} 秒仍未拿到), 不无锁推进: {d}\n"
        f"锁文件 {path}\n当时看得到的目录状态: {state}\n"
        f"最后一次: {last or '非阻塞抢锁返回被占(锁被另一个会话持有)'}\n"
        f"NEXT: 稍后重试; 要并行跑, 用排障参数 {AQ_TMP_DIR_OPTION}=<{_repo_hash()}>.<后缀> 另指一个目录(仅排障用)。",
        file=sys.stderr,
    )
    replay_warnings()
    raise SystemExit(RC_TEST_LOCKED) from None


def _reject_lock_unopenable(path: Path, err: OSError | None) -> NoReturn:
    print(
        f"[FATAL] 测试实例目录接管锁文件打不开: {path}" + (f"({err})" if err else "") + "\n"
        f"NEXT: 锁文件路径被占住(比如同名目录)或权限不足, 由人处置: 确认路径上没有目录或不可读的占位后重试。",
        file=sys.stderr,
    )
    replay_warnings()
    raise SystemExit(RC_TEST_LOCKED) from None


# ===================== 非致命告警的输出通道 =====================

_WARN_STASH: list[str] = []  # 自举期攒下的 [WARN] 行(stderr 被换掉时): tests/conftest.py::pytest_configure 调 replay_warnings() 重放


def _stderr_swallows() -> bool:
    """当前 sys.stderr 是不是「写了会被收走、看不见」的捕获流(评审 r1 F4 收窄判据, r2 F7 补边界)。

    - stderr 就是解释器启动时的那个对象(sys.__stderr__): 没被换过(-s / --capture=no / 捕获挂起), 直出不暂存;
    - 带 `_other` 转发属性的 tee 流(pytest --capture=tee-sys 的 TeeCaptureIO): 已实时转发到原流, 不暂存;
    - 普通 io.TextIOWrapper 本身(xdist worker 的 execnet 替换流, execnet init_popen_io 的 fdopen): 直通, 不暂存;
    - 其余非启动流(pytest 默认 fd 级捕获的 EncodedFile 子类、sys 级捕获的 CaptureIO 子类、测试替身流): 会吞, 暂存。
    注意 xdist controller 默认捕获下 stderr 也是 EncodedFile: 判真只暂存、不直接写(直接写会进捕获缓冲,
    收尾回写与 pytest_configure 重放叠加成两遍, r2 F7 实测), 统一由 replay_warnings() 重放一次。
    只看流对象本身的形状, 不按 pytest 内部模块路径判断。
    """
    stream = sys.stderr
    if stream is getattr(sys, "__stderr__", None):
        return False
    if hasattr(stream, "_other"):
        return False
    if type(stream) is io.TextIOWrapper:
        return False
    return True


def _warn(text: str) -> None:
    """非致命告警单点([WARN] 行): 会吞输出的捕获流只暂存(不直接写), 不吞的流直接写 stderr; 重放统一走 replay_warnings()。

    为什么要暂存: pytest 从 pytest_load_initial_conftests 起就开着全局捕获, 自举跑在加载 conftest 这一段里,
    那时写到 stderr 的内容会被捕获流收走; 默认 fd 级捕获(os.dup2 重定向 fd 2)下写 sys.__stderr__ 一样被吞,
    只能等捕获挂起(pytest_configure)时再写。为什么判真时不再同时直接写(评审 r2 F7): xdist controller 的
    默认捕获流是 EncodedFile, 直接写的内容会在 pytest 收尾被回写到原 stderr, 再叠加 pytest_configure 的
    重放, 同一条 [WARN] 打两遍; 只暂存、统一由 replay_warnings() 重放一次就没有第二份。
    「捕获开着」的判据见 _stderr_swallows: -s 直出、tee-sys / xdist worker 的透传流不暂存, 只有确实会吞的流
    才暂存。[FATAL] 出口不走这里(仍直接写 stderr), 行为不变。自举期直接退出的拒绝出口(rc=3 / rc=4,
    走不到 pytest_configure)在 raise SystemExit 前调 replay_warnings(), 暂存不丢。
    """
    if _stderr_swallows():
        _WARN_STASH.append(text)
        return
    print(text, file=sys.stderr)


def replay_warnings() -> None:
    """把自举期暂存的 [WARN] 行写到 stderr: 由 tests/conftest.py::pytest_configure 调(那一刻捕获已挂起);
    自举期直接退出的拒绝出口(rc=3 / rc=4)也在 raise SystemExit 前调一次, 走不到 pytest_configure 的会话
    暂存告警不丢(评审 r2 F7)。

    先取走暂存再写, 重复进入不会打两遍。尽力而为: 自己出错(流已关 / 写不动)不往外抛, 不拖垮会话配置。
    在捕获流仍开着时调用(拒绝出口)写进捕获缓冲, pytest 抛异常时自己会把它回写到原 stderr, 仍只出现一次。
    """
    pending = list(_WARN_STASH)
    _WARN_STASH.clear()
    for text in pending:
        try:
            print(text, file=sys.stderr)
            sys.stderr.flush()
        except Exception:  # noqa: BLE001 -- 重放是尽力而为, 任何异常都不许打断 pytest 配置
            return


def debug_dir_mismatch(pytest_value: str | None) -> str | None:
    """对账: pytest 认到的 --aq-tmp-dir 取值 与 自举实际生效的实例目录名。一致(或 pytest 没认到取值)返回 None,
    否则返回给 pytest.UsageError 的说明(tests/conftest.py::pytest_configure 调用)。

    为什么要对账: 自举发生在 conftest 导入期, 只读 argv; pytest 则把 PYTEST_ADDOPTS 与 ini addopts 并进自己的
    参数表、不写回 sys.argv —— 经这两个渠道给出的取值自举看不见, 不对账就是「pytest 认了、自举没听」, 本轮静默
    落回默认目录。按目录名比而不按完整路径: 继承自举值的子进程(xdist worker)复用外层目录, 名字对得上即一致。
    """
    if pytest_value is None:
        return None
    effective = None if _INSTANCE_ROOT is None else _INSTANCE_ROOT.name
    if effective == pytest_value:
        return None
    return (
        f"{AQ_TMP_DIR_OPTION} 取值与实际生效的实例目录不一致: pytest 认到 {pytest_value!r}, "
        f"自举实际生效的是 {effective!r}。\n"
        f"自举在 conftest 导入期运行, 只读命令行 argv; 经 PYTEST_ADDOPTS / ini addopts 给的取值它看不见"
        f"(继承了自举实例目录的子进程也会忽略该参数并打 [WARN])。拒绝启动, 不许静默用别的目录。\n"
        f"NEXT: 把 {AQ_TMP_DIR_OPTION}={pytest_value!r} 直接写在 pytest 命令行上; 子进程里去掉它。"
    )


class _ValveTripped(Exception):
    """安全阀到点: 解开清空递归, 带着残留继续(只在 _clear_tree 内部收口, 不外抛)。"""


def _clear_readonly(path: str | os.PathLike) -> None:
    """清只读属性(stat.S_IWRITE): Windows 上只读文件/目录令删除报 PermissionError。

    兼送属主 rwx(S_IRWXU): POSIX 下目录要 w+x 才能删里面的子项, 只补 S_IWRITE 不够
    (0o400 目录补成 0o600 仍删不动子文件)。Windows 只认只读位, 多送位无影响。
    失败不抛出(路径可能已被删), 由删除回调的重试自然收敛。
    """
    try:
        os.chmod(path, os.stat(path).st_mode | stat.S_IWRITE | stat.S_IRWXU)
    except OSError:
        pass


def _lstat_or_none(path: str) -> os.stat_result | None:
    try:
        return os.lstat(path)
    except OSError:
        return None


def _lstat_result(path: str) -> tuple[os.stat_result | None, OSError | None]:
    """lstat 并把「不存在 / 不是目录」与「读不动」分开: 返回 (st, None) 或 (None, 原始 OSError)。"""
    try:
        return os.lstat(path), None
    except OSError as exc:
        return None, exc


def _parse_mark(text: str) -> dict:
    """属主标记正文 -> dict(没有等号的杂文行滤掉; 同形文件见 _owner_mark_text)。"""
    return dict(kv.split("=", 1) for kv in text.splitlines() if "=" in kv)


def _read_mark_fd(fd: int, st: os.stat_result, *, with_ctime: bool) -> tuple[bytes | None, bool]:
    """从已打开的 fd 读属主标记正文, 先 fstat 核对身份与普通文件再读。

    返回 (raw_bytes, unreadable): unreadable=True 表示 fstat 失败 / 身份对不上 / 不是普通文件 / 读失败
    (调用方一律按读不动 None 处理); 否则 raw_bytes 是读到的字节(空文件为 b"")。不返回「已删走」这一状态:
    文件在打开后已被删走时 fstat 仍看得到旧条目(身份对得上), 照常读它打开到的那份内容。
    """
    try:
        fst = os.fstat(fd)
    except OSError:
        return None, True
    if _is_link_like(fst) or not stat.S_ISREG(fst.st_mode) or not _same_entry(fst, st, with_ctime=with_ctime):
        return None, True
    chunks: list[bytes] = []
    try:
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            chunks.append(chunk)
    except OSError:
        return None, True
    return b"".join(chunks), False


def _decode_mark(raw: bytes) -> dict:
    """字节 -> dict; 非 UTF-8(读得动但读不懂)按标记缺失(空 dict, 属主已死)处理。"""
    try:
        text = raw.decode("utf-8")
    except ValueError:
        return {}
    return _parse_mark(text)


def _read_mark_path(d: Path, st_d: os.stat_result) -> dict | None:
    """Windows 分支: 核 d 仍是判定时那个真目录 -> lstat 核普通文件 -> 打开 -> 再核 d 与 fstat 身份 -> 读 fd。
    不按路径 read_text; d 在打开途中被换成链接 / 重解析点也认得出。

    身份核对在 Windows 上不比 ctime: NTFS 的目录项缓存(lstat 走的 GetFileAttributesEx)在文件刚写完时
    ctime 可能还是旧值(实测 3–14/200 与 fstat 不一致, ctime 停在 birthtime), 比 ctime 会把刚写好的 owner
    误判成「被换掉」; 这里靠 lstat 查非链接 + 打开后 fstat 核 ino / dev / 类型位 / reparse tag 同一身份。
    """
    mark = d / OWNER_MARK
    cur_d, _ = _lstat_result(os.fspath(d))
    if cur_d is None or _is_link_like(cur_d) or not _same_entry(cur_d, st_d, with_ctime=False):
        return None
    st, err = _lstat_result(os.fspath(mark))
    if st is None:
        if err is not None and err.errno in (errno.ENOENT, errno.ENOTDIR):
            return {}
        return None  # 读不动(拒绝访问等)
    if _is_link_like(st) or not stat.S_ISREG(st.st_mode):
        return None  # owner 不是普通文件: 按读不动处理, 不顺着链接读树外
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(os.fspath(mark), flags)
    except FileNotFoundError:
        return {}
    except OSError:
        return None
    try:
        now_d, _ = _lstat_result(os.fspath(d))
        if now_d is None or _is_link_like(now_d) or not _same_entry(now_d, st_d, with_ctime=False):
            return None  # d 在打开途中被换成链接 / 别的目录: 不开读
        raw, unreadable = _read_mark_fd(fd, st, with_ctime=False)
    finally:
        _close_fd(fd)
    if unreadable:
        return None
    return _decode_mark(raw)


def _read_mark_at(d: Path, st_d: os.stat_result) -> dict | None:
    """POSIX 分支: d 用 O_RDONLY|O_DIRECTORY|O_NOFOLLOW 打开并核身份(链接 / 重解析点原子拒入, d 被换也认得出),
    owner 用 dir_fd 相对 O_RDONLY|O_NOFOLLOW|O_NONBLOCK 打开, fstat 核身份(含 ctime)后读 fd —— 全程不按路径串重解析。"""
    try:
        dfd = os.open(os.fspath(d), os.O_RDONLY | _POSIX_O_DIRECTORY | _POSIX_O_NOFOLLOW)
    except FileNotFoundError:
        return {}
    except OSError as exc:
        if exc.errno in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP):
            return None if exc.errno == errno.ELOOP else {}
        return None
    try:
        try:
            dst = os.fstat(dfd)
        except OSError:
            return None
        if _is_link_like(dst) or not _same_entry(dst, st_d, with_ctime=True):
            return None  # d 在 lstat 与 open 之间被换掉 / 被换成链接
        try:
            mst = os.stat(OWNER_MARK, dir_fd=dfd, follow_symlinks=False)
        except FileNotFoundError:
            return {}
        except OSError:
            return None
        if _is_link_like(mst) or not stat.S_ISREG(mst.st_mode):
            return None
        try:
            mfd = os.open(OWNER_MARK, os.O_RDONLY | _POSIX_O_NOFOLLOW | _POSIX_O_NONBLOCK, dir_fd=dfd)
        except FileNotFoundError:
            return {}
        except OSError:
            return None
        try:
            raw, unreadable = _read_mark_fd(mfd, mst, with_ctime=True)
        finally:
            _close_fd(mfd)
    finally:
        _close_fd(dfd)
    if unreadable:
        return None
    return _decode_mark(raw)


def _is_link_like(st: os.stat_result) -> bool:
    """符号链接 / junction / 其它重解析点: 只摘链接本身, 不下钻(chmod 也不许顺着链接改到树外)。"""
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_reparse_tag", 0))


def _entry_identity(st: os.stat_result) -> tuple:
    """lstat 结果里的文件身份(文件号 / 卷 / reparse tag / 类型位)。"""
    return (st.st_ino, st.st_dev, getattr(st, "st_reparse_tag", 0), stat.S_IFMT(st.st_mode))


def _ctime_trusted_across_open() -> bool:
    """lstat 与 fstat 的 ctime 能不能跨一次 open 比对: 只有 POSIX 能(单一接缝, 测试可强制)。

    Windows 上 lstat 走目录项缓存(GetFileAttributesEx), ctime 对刚写完 / 刚改过元数据的文件可能是旧值; 且
    O_RDWR|O_CREAT 打开已存在文件本身会把 fstat 的 ctime 刷新成当前时间 —— 跨 open 比 ctime 对常驻 0 字节锁文件
    恒判不等(每轮自举报 [Errno 10062] lock file changed while opening, issue 26-12-22-2100)。与 _read_mark_path 的
    Windows 分支同口径: Windows 不比 ctime, 靠 ino / dev / reparse tag / 类型位 + 非链接核身份; POSIX 仍比 ctime
    (删后原地重建 / inode 号复用也认得出)。
    """
    return os.name != "nt"


def _same_entry(a: os.stat_result, b: os.stat_result, *, with_ctime: bool) -> bool:
    """两次 stat 是不是同一个条目。with_ctime 再比 ctime: 目录被删后原地重建、inode 号被复用时 ino / dev / 类型位全
    对得上, 只有 ctime 不同。中间给条目自己清过权限位的不能比 ctime(chmod 会改它)。"""
    if _entry_identity(a) != _entry_identity(b):
        return False
    return not with_ctime or a.st_ctime_ns == b.st_ctime_ns


def _swapped_or_gone(path: str, before: os.stat_result) -> bool:
    """进门之后这个条目还在不在、还是不是进门前那一个(被换成链接也算换了)。"""
    now = _lstat_or_none(path)
    return now is None or _entry_identity(now) != _entry_identity(before)


def _retry_after_readonly(func, path, _exc) -> None:
    """删除失败的回调(形参沿用 shutil.rmtree 的 onexc): 先清失败项与其父目录的只读位, 再用原调用重试一次。

    为什么连父目录一起清: POSIX 下 unlink/rmdir 子项取决于父目录的 w+x, 只读子目录(chmod 0o400)正好没有 w+x,
    只清失败项自身的话在非 root POSIX 上重试仍 EACCES。
    - 只认 os.unlink / os.rmdir 两种失败(rmtree 传进来的 func 还有别的, 那不是只读问题, 不重试);
    - 链接条目(符号链接 / junction / 重解析点)不碰: chmod 会顺着链接改到树外文件的权限;
    - 失败项连 lstat 都做不成时先清父目录, 再核一次链接: 父目录没有 x(搜索位)的话非特权进程够不着里面的条目,
      不先清父目录, 清失败项自身那一步会被 EACCES 挡掉(静默), 重试时它的只读位还原样留着; root 不受目录权限位
      约束, Windows 目录的只读位也不挡访问, 这两侧走不到这个分支;
    - 重试仍失败就吞掉: 单个条目删不掉只跳过, 同树其余照删(D24)。
    """
    if func not in (os.unlink, os.rmdir):
        return
    parent = os.path.dirname(os.fspath(path))
    st = _lstat_or_none(path)
    if st is None and parent:
        _clear_readonly(parent)
        st = _lstat_or_none(path)
    if st is not None and _is_link_like(st):
        return
    _clear_readonly(path)
    if parent:
        _clear_readonly(parent)
    try:
        func(path)
    except OSError:
        pass


def _remove_entry(path: str) -> None:
    """删一个非目录项或链接本身: 链接(符号链接 / junction / 重解析点)只删链接, 不进去、不清只读; 普通文件只读的清位重试。"""
    st = _lstat_or_none(path)
    if st is not None and _is_link_like(st):
        for op in (os.unlink, os.rmdir):  # Windows 的目录型链接(junction / 目录符号链接)个别形态要 rmdir 才删得掉
            try:
                op(path)
                return
            except OSError:
                continue
        return
    try:
        os.unlink(path)
    except OSError as exc:
        _retry_after_readonly(os.unlink, path, exc)


def _list_children(path: str, before: os.stat_result) -> tuple[list[str] | None, bool]:
    """列出一个真目录的子项, 返回 (子项清单, 进门后是否被调包或挪走)。

    读不了先清只读位再读一次; 还读不进去返回 (None, False), 调用方跳过它。调包要核两处: 第一次读失败时先核
    (已是链接就不清只读位 —— 会顺着链接改到树外), 读完再核(清单只属于进门前那个目录)。
    """
    try:
        with os.scandir(path) as it:
            children = [entry.path for entry in it]
    except OSError:
        if _swapped_or_gone(path, before):
            return None, True
        _clear_readonly(path)  # 读不了目录: 多半是只读位, 清掉再读一次
        try:
            with os.scandir(path) as it:
                children = [entry.path for entry in it]
        except OSError:
            return None, False  # 读不进去的子树(如提权会话建的受保护 ACL): 跳过它, 同树其余照删
    if _swapped_or_gone(path, before):
        return None, True
    if not (before.st_mode & stat.S_IXUSR):
        _clear_readonly(path)  # 有 r 无 x 的只读目录(0o400): 子项 lstat 会 EACCES, 先清只读位再递归
    return children, False


def _use_fd_relative() -> bool:
    """清空遍历是否走 fd 相对分支(单一接缝, 测试可强制): POSIX 走 fd 相对, Windows 走路径 + lstat 身份核对。"""
    return os.name != "nt"


# Windows 没有这三个常量; POSIX 分支(与假接缝单测)统一用这里的值, 真 POSIX 上取 os 自己的常量。
_POSIX_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0o200000)
_POSIX_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0o400000)
_POSIX_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0o4000)


def _clear_readonly_fd(fd: int) -> None:
    """按 fd 清只读位(不按路径重解析, 不会顺着链接改到树外)。失败不抛。"""
    try:
        os.fchmod(fd, os.fstat(fd).st_mode | stat.S_IWRITE | stat.S_IRWXU)
    except OSError:
        pass


def _chmod_at(pfd: int, name: str, mode: int, st: os.stat_result | None = None) -> None:
    """dir_fd 相对清只读位: 平台支持 follow_symlinks=False 时带它(不跟链); 不支持(如 Linux 的 dir_fd 与 follow
    不能同用)则紧挨着 chmod 之前再 stat 一次: 是链接、或身份(ino / dev / 类型位)与调用方判定时的 st 对不上就放弃
    (宁可留, 下轮再清)。

    残余 TOCTOU 窗口: 这最后一次 stat 到 chmod 之间被换成链接仍可能跟链 —— Linux 没有 fchmodat(AT_SYMLINK_NOFOLLOW)
    的绑定可用, 收不掉, 记在计划 §07 风险表; 调用方先试 O_NOFOLLOW open + fchmod, 这里只是打不开时的退路。"""
    if os.chmod in os.supports_follow_symlinks:
        try:
            os.chmod(name, mode, dir_fd=pfd, follow_symlinks=False)
            return
        except ValueError:
            pass  # 能力表说支持、实现说不可同用(或接缝模拟): 落到退路
        except OSError:
            return
    try:
        now_st = os.stat(name, dir_fd=pfd, follow_symlinks=False)
    except OSError:
        return
    if _is_link_like(now_st):
        return
    if st is not None and _entry_identity(now_st) != _entry_identity(st):
        return  # 眼前的条目已不是判定时的那一个: 放弃, 不在来路不明的条目上改权限
    try:
        os.chmod(name, mode, dir_fd=pfd)
    except OSError:
        pass


def _clear_readonly_at(pfd: int, name: str, st: os.stat_result, *, try_open: bool = True) -> None:
    """按 dir_fd 相对清一个条目的只读位: O_NOFOLLOW 打开后 fchmod(不顺着链接改到树外)。

    打不开(0o000 之类)才退回 _chmod_at(dir_fd 相对 chmod); try_open=False 用于已知打不开的目录, 不再重复 open。
    非目录条目打开加 O_NONBLOCK: FIFO 等不让 open 阻塞(安全阀靠遍历在条目间停手)。
    """
    if _is_link_like(st):
        return
    if try_open:
        flags = os.O_RDONLY | _POSIX_O_NOFOLLOW
        if stat.S_ISDIR(st.st_mode):
            flags |= _POSIX_O_DIRECTORY
        else:
            flags |= _POSIX_O_NONBLOCK
        try:
            fd = os.open(name, flags, dir_fd=pfd)
        except OSError:
            pass
        else:
            try:
                _clear_readonly_fd(fd)
            finally:
                _close_fd(fd)
            return
    _chmod_at(pfd, name, st.st_mode | stat.S_IWRITE | stat.S_IRWXU, st)


def _retry_after_readonly_at(func, pfd: int, name: str, _exc) -> None:
    """fd 相对版的删除失败重试: 先清失败项与父目录的只读位, 再用原调用(dir_fd 相对)重试一次。

    与路径版 _retry_after_readonly 同口径: 只认 os.unlink / os.rmdir; 链接条目不清只读; 重试仍失败吞掉。
    """
    if func not in (os.unlink, os.rmdir):
        return
    try:
        st = os.stat(name, dir_fd=pfd, follow_symlinks=False)
    except OSError:
        return
    if _is_link_like(st):
        return
    _clear_readonly_at(pfd, name, st)
    _clear_readonly_fd(pfd)
    try:
        func(name, dir_fd=pfd)
    except OSError:
        pass


def _remove_entry_at(pfd: int, name: str, st: os.stat_result) -> None:
    """fd 相对删一个非目录项或链接本身: 链接只 unlink 不清只读; 普通文件只读的清位重试。"""
    if _is_link_like(st):
        try:
            os.unlink(name, dir_fd=pfd)
        except OSError:
            pass
        return
    try:
        os.unlink(name, dir_fd=pfd)
    except OSError as exc:
        _retry_after_readonly_at(os.unlink, pfd, name, exc)


def _open_dir_at(pfd: int, name: str) -> int | None:
    """O_NOFOLLOW 打开一个真目录(相对父目录 fd): 符号链接/非目录原子拒入, 失败返回 None。"""
    try:
        return os.open(name, os.O_RDONLY | _POSIX_O_DIRECTORY | _POSIX_O_NOFOLLOW, dir_fd=pfd)
    except OSError:
        return None


def _clear_name_at(pfd: int, name: str, deadline: float) -> None:
    """fd 相对递归删父目录 fd 下的一个名字。只读条目清位重试; 删不掉只跳过。

    子项的 stat / unlink / rmdir / chmod 全部带 dir_fd 相对执行, 不再按路径串重解析: 父目录路径被换成链接
    也带不偏; 目录用 O_NOFOLLOW 打开, 符号链接原子拒入(ELOOP/ENOTDIR), 退回 stat 认出链接后只摘链接本身。
    """
    if _now() > deadline:
        raise _ValveTripped
    try:
        st = os.stat(name, dir_fd=pfd, follow_symlinks=False)
    except PermissionError:
        # 父目录缺 x(如 0o400 只读目录): 子项 stat 会 EACCES, 先清父目录只读位再试一次
        _clear_readonly_fd(pfd)
        try:
            st = os.stat(name, dir_fd=pfd, follow_symlinks=False)
        except OSError:
            return
    except OSError:
        return  # 已不在 / 读不到: 不碰
    if _is_link_like(st) or not stat.S_ISDIR(st.st_mode):
        _remove_entry_at(pfd, name, st)
        return
    dfd = _open_dir_at(pfd, name)
    chmodded = False
    if dfd is None:
        # 打不开: 先核是不是已被换成链接/挪走(链接只摘链接, 不清只读位), 否则清只读位后重试一次
        try:
            now_st = os.stat(name, dir_fd=pfd, follow_symlinks=False)
        except OSError:
            return
        if _is_link_like(now_st) or not stat.S_ISDIR(now_st.st_mode):
            _remove_entry_at(pfd, name, now_st)
            return
        _clear_readonly_at(pfd, name, now_st, try_open=False)
        _clear_readonly_fd(pfd)
        dfd = _open_dir_at(pfd, name)
        if dfd is None:
            return  # 读不进去的子树(如提权会话建的受保护 ACL): 跳过它, 同树其余照删
        chmodded = True  # 刚给这个目录清过权限位: 它的 ctime 必变, 下面的身份核对不比 ctime
    try:
        try:
            fst = os.fstat(dfd)
        except OSError:
            return
        if not _same_entry(fst, st, with_ctime=not chmodded):
            return  # stat 与 open 之间名字被换(含删后重建、inode 号复用): 不进、不删
        if not (fst.st_mode & stat.S_IXUSR):
            # 有 r 无 x 的只读目录(0o400): scandir 能列出名字, 但子项 stat 会 EACCES, 先清只读位再列
            _clear_readonly_fd(dfd)
            _clear_readonly_fd(pfd)
            try:
                fst = os.fstat(dfd)
            except OSError:
                return
        try:
            with os.scandir(dfd) as it:
                children = [entry.name for entry in it]
        except OSError:
            _clear_readonly_fd(dfd)
            _clear_readonly_fd(pfd)
            try:
                with os.scandir(dfd) as it:
                    children = [entry.name for entry in it]
            except OSError:
                return
        for child in children:
            if _now() > deadline:
                raise _ValveTripped
            _clear_name_at(dfd, child, deadline)
        # rmdir 之前再核一次名字仍指向这个目录(被换成链接只摘链接本身, 被换成别的目录就不碰)
        try:
            now_st = os.stat(name, dir_fd=pfd, follow_symlinks=False)
        except OSError:
            return
        if _entry_identity(now_st) != _entry_identity(fst):
            if _is_link_like(now_st):
                _remove_entry_at(pfd, name, now_st)
            return
        try:
            os.rmdir(name, dir_fd=pfd)
        except OSError as exc:
            _retry_after_readonly_at(os.rmdir, pfd, name, exc)
    finally:
        _close_fd(dfd)


def _clear_entry_fd(path: str, deadline: float) -> None:
    """POSIX 分支入口: 从路径取父目录 fd, 之后整棵子树都按 dir_fd 相对遍历(不再重解析路径串)。

    父目录打开也带 O_NOFOLLOW: 最终分量若被换成符号链接, open 原子拒入, 不跟着进入目标目录删同名条目。
    """
    parent, name = os.path.split(path)
    if not name:
        return
    try:
        pfd = os.open(parent or ".", os.O_RDONLY | _POSIX_O_DIRECTORY | _POSIX_O_NOFOLLOW)
    except OSError:
        return
    try:
        _clear_name_at(pfd, name, deadline)
    finally:
        _close_fd(pfd)


def _clear_entry(path: str, deadline: float) -> None:
    """递归删一个条目: 先看安全阀, 再按平台分支。只读条目清位重试; 删不掉只跳过。

    POSIX 走 fd 相对遍历(见 _clear_entry_fd); Windows 走路径遍历 + lstat 身份核对: 判定用的那次 lstat 的身份
    一路带到底, 列完再核一遍, 变了就只摘链接本身、不下钻(窗口收窄到两次 lstat 之间)。
    """
    if _use_fd_relative():
        if _now() > deadline:
            raise _ValveTripped
        _clear_entry_fd(os.fspath(path), deadline)
        return
    if _now() > deadline:
        raise _ValveTripped
    before = _lstat_or_none(path)
    if before is None:
        return  # 已不在 / 读不到: 不碰
    if _is_link_like(before) or not stat.S_ISDIR(before.st_mode):
        _remove_entry(path)
        return
    children, swapped = _list_children(path, before)
    if children is None:
        if swapped:
            _remove_entry(path)
        return
    for child in children:
        if _swapped_or_gone(path, before):
            _remove_entry(path)  # 清子项的途中父目录被调包成链接: 停止下钻, 只摘链接本身(不许顺着它删树外)
            return
        _clear_entry(child, deadline)
    if _swapped_or_gone(path, before):
        _remove_entry(path)  # 清子项的途中被调包成链接: 同样只摘链接本身
        return
    try:
        os.rmdir(path)
    except OSError as exc:
        _retry_after_readonly(os.rmdir, path, exc)


def _clear_tree(path: str | os.PathLike, deadline: float) -> bool:
    """进程内同步清空一棵树(D20/D24), 返回是否删净。不抛异常: 清残留不许打断自举。

    不用 shutil.rmtree: 它没有取消口, 安全阀只能靠自己的遍历在条目之间停手。
    """
    try:
        _clear_entry(os.fspath(path), deadline)
    except (_ValveTripped, OSError):
        pass
    return not os.path.lexists(path)


def _staging_name(name: str, pid: int) -> str:
    return f"{name}{_STAGING_SEP}{pid}"


def _pending_name(name: str, pid: int) -> str:
    return f"{name}{_PENDING_SEP}{pid}"


def _takeover_lock_name(name: str) -> str:
    """接管锁文件名 `.<目录名>.lock`: 前导点让排障参数形态校验直接拒绝它(值必须以 hash8 开头), .lock 尾让残骸
    回收正则(要求 .old-<数字> / .new-<数字> 尾)对不上; 永不参与回收, 永不删除, 每目录名每 clone 一个, 0 字节。"""
    return f".{name}{_LOCK_SUFFIX}"


def _sweep_leftovers(base: Path, name: str, deadline: float) -> list[str]:
    """清自己名下、pid 已死的残骸(D20), 返回没清净的残骸名。只认精确形态(ASCII 纯数字尾), 不做前缀匹配。

    - 暂存 `<目录名>.old-<pid>`: 改名者被杀在清空途中留下的, 里面只有死属主的旧文件;
    - 就位暂名 `<目录名>.new-<pid>`: 建好目录还没改名就被杀留下的。
    两种都只清 pid 已死的: pid 还活着, 说明那个进程正在接管途中, 它的暂存名下可能是它刚抢到还没处理的目录, 不碰。
    名字里的 pid 已死也还要看里面: 留着一个别的活进程的目录(上一轮接管没还回去的)同样不碰, 清扫按真实属主的
    死活走, 不按名字删。预算与暂存清空共用同一份截止时间(自举最长只拖 60 秒, 不另起预算)。
    """
    old_re = re.compile(rf"^{re.escape(name)}{re.escape(_STAGING_SEP)}([0-9]+)$")
    new_re = re.compile(rf"^{re.escape(name)}{re.escape(_PENDING_SEP)}([0-9]+)$")
    left: list[str] = []
    try:
        entries = list(base.iterdir())
    except OSError:
        return left
    for entry in entries:
        m = old_re.fullmatch(entry.name) or new_re.fullmatch(entry.name)
        if m is None or _pid_alive(int(m.group(1))):
            continue
        if _held_by_live_other(_read_mark(entry)):
            continue
        if not _clear_tree(entry, deadline):
            left.append(entry.name)
    return left


def _publish_dir(base: Path, name: str, deadline: float) -> Path:
    """让实例目录就位: 先在就位暂名 `<目录名>.new-<pid>` 下建好目录与属主标记, 再整目录改名成 `<目录名>`。

    为什么要多这一步改名: 实例目录一出现就带着完整的属主标记。若先 mkdir 再补写标记, 「目录在、标记还没写」的
    窗口里并发接管者会把标记缺失当成属主已死, 把活人的新目录改名带走。失败时不清任何东西(锁内不清空): 留下的
    就位暂名由调用方在放锁之后清掉。就位暂名按本进程 pid 归属: 同号前主的遗留由调用方在拿锁之前 / 重试间隙清掉
    (POSIX 不核创建时间, 看了标记会把同号的死 pid 判成活的自己)。
    """
    pending = base / _pending_name(name, os.getpid())
    pending.mkdir()
    (pending / OWNER_MARK).write_text(_owner_mark_text(_proc_create_time(os.getpid())), encoding="utf-8")
    os.rename(pending, base / name)
    return base / name


def _claim_dead_dir(d: Path, staging: Path, deadline: float, info: dict | None) -> bool:
    """属主已死: 把目录改名到暂存名。返回暂存名下是否留着一个该由本进程清的死目录。

    在接管锁内调用(同号暂存的预清空已在拿锁之前做完, 这里不清任何东西: 临界区要短)。
    - 改名被瞬时占用挡住(杀软 / 索引器 / 上一轮 worker 收尾)先小退避重试, 仍不行才按被占拒绝(连上一轮属主一起
      打印), 不降级成原地清空;
    - 改名成功还要核一遍(纵深防御, 有锁之后正常走不到): 从读到「属主已死」到改名之间, 目录可能已被别人搬走、
      名字又被它的新目录占用 —— 那这一下搬走的就是活人的目录, 认出来立刻原样还回去; 还回去也失败就按被占拒绝,
      不清暂存、不再重试。
    """
    last: OSError | None = None
    for attempt in range(CLAIM_RETRIES + 1):
        try:
            os.rename(d, staging)
        except FileNotFoundError:
            return False  # 目录已被并发接管者改名抢走: 回头重读
        except OSError as exc:
            last = exc
            if attempt < CLAIM_RETRIES:
                _sleep(CLAIM_RETRY_DELAY)
            continue
        break
    else:
        _reject_claim_failed(d, staging, info, last)
    moved = _read_mark(staging)
    if not _owner_alive(moved):
        return True
    try:
        os.rename(staging, d)  # 搬走的是活目录: 原样还回去, 再回头重读(多半读到对方的活标记)
    except OSError:
        _reject_restore_failed(d, staging, moved)
    return False


def _lock_backend() -> str:
    """接管锁原语: Windows 用 msvcrt 字节区间锁, 其余用 fcntl.flock(单一接缝, 测试可强制走 POSIX 分支)。"""
    return "msvcrt" if os.name == "nt" else "flock"


def _open_lock_file(path: Path, deadline: float) -> tuple[int | None, OSError | None]:
    """打开(不存在就建)锁文件, 返回 (fd, None); 到 deadline 仍打不开返回 (None, 最后一次的 OSError)。

    O_RDWR|O_CREAT 不截断: 锁文件永远 0 字节; Windows 加 O_BINARY 与字节区间锁一致。
    锁文件位置被换成链接(指到树外)不许跟: POSIX 打开带 O_NOFOLLOW(原子拒入); Windows 没有这个位, 打开前先 lstat,
    是链接 / 重解析点就按打不开拒绝。打开后再核一遍: 打开到的 fd 与打开前 lstat 到的是同一个文件(这次新建的与
    打开后的 lstat 比), 对不上(打开途中被换)就关掉 fd 按打不开拒绝, 绝不在来路不明的文件上锁。身份核对走
    _same_entry(..., with_ctime=_ctime_trusted_across_open()): POSIX 连 ctime 一起比(删后原地重建 / inode 号复用
    也认得出); Windows 不比 ctime(lstat 目录项缓存可能是旧值, 且 O_RDWR|O_CREAT 打开已存在文件会刷新 fstat 的
    ctime, 跨 open 比 ctime 会把常驻锁文件恒判成 changed, 见 _ctime_trusted_across_open)。
    """
    flags = os.O_RDWR | os.O_CREAT | (getattr(os, "O_BINARY", 0) if os.name == "nt" else 0)
    if os.name != "nt":
        flags |= getattr(os, "O_NOFOLLOW", 0)
    last: OSError | None = None
    while True:
        before = _lstat_or_none(path)
        if before is not None and _is_link_like(before):
            return None, OSError(errno.ELOOP, "lock file is a link", os.fspath(path))
        try:
            fd = os.open(path, flags, 0o644)
        except OSError as exc:
            last = exc
            if _now() >= deadline:
                return None, last
            _sleep(LOCK_POLL_INTERVAL)
            continue
        try:
            fst = os.fstat(fd)
        except OSError as exc:
            _close_fd(fd)
            return None, exc
        after = before if before is not None else _lstat_or_none(path)
        if after is None or _is_link_like(after
                                         ) or not _same_entry(after, fst, with_ctime=_ctime_trusted_across_open()):
            _close_fd(fd)
            return None, OSError(errno.ELOOP, "lock file changed while opening", os.fspath(path))
        return fd, None


def _try_lock_fd(fd: int, backend: str) -> bool:
    """非阻塞抢锁: 抢到返回 True, 被占返回 False(其他 OSError 上抛, 由调用方收成「锁文件打不开」)。

    被占只认平台原语在争用时真正会报的那一种: Windows msvcrt 的 EACCES(13, 个别环境 11); POSIX 的
    BlockingIOError(EWOULDBLOCK/EAGAIN)。真权限错误(EPERM/EACCES 等)不许误判成被占 —— 那会白等满
    LOCK_WAIT_LIMIT 后报「接管进行中」, 把「锁文件打不开」的真实原因埋掉。
    """
    if backend == "msvcrt":
        import msvcrt
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            if exc.errno in (13, 11):  # EACCES(Windows 上锁被占就是 errno 13)
                return False
            raise
        return True
    import fcntl
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:  # EWOULDBLOCK/EAGAIN: 锁被占
        return False
    return True


def _unlock_fd(fd: int, backend: str) -> None:
    if backend == "msvcrt":
        import msvcrt
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        return
    import fcntl
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass


def _acquire_takeover_lock(base: Path, name: str) -> tuple[int, str, Path]:
    """抢 `<base>/.<目录名>.lock`(内核级原子锁): 拿到返回 (fd, backend, 锁文件路径); 等到上限仍拿不到按被占拒绝。

    锁靠持有进程打开的 fd 维持, 进程退出(含崩溃)由内核自动释放, 不留死锁、没有过期回收。输家等到上限仍拿不到
    就 rc=3「接管进行中」, 绝不无锁推进。打开锁文件的重试与抢锁的重试共用 LOCK_WAIT_LIMIT 一个时限。
    """
    path = base / _takeover_lock_name(name)
    backend = _lock_backend()
    deadline = _now() + LOCK_WAIT_LIMIT
    fd, open_err = _open_lock_file(path, deadline)
    if fd is None:
        _reject_lock_unopenable(path, open_err)
    while True:
        try:
            got = _try_lock_fd(fd, backend)
        except OSError as exc:
            _close_fd(fd)
            _reject_lock_unopenable(path, exc)
        if got:
            return fd, backend, path
        if _now() >= deadline:
            _close_fd(fd)
            _reject_lock_busy(path, base, name)
        _sleep(LOCK_POLL_INTERVAL)


def _close_fd(fd: int) -> None:
    try:
        os.close(fd)
    except OSError:
        pass


def _release_takeover_lock(fd: int, backend: str) -> None:
    """放锁: 显式解锁再关 fd(进程崩溃时内核也会自动释放)。锁文件永不删除。"""
    _unlock_fd(fd, backend)
    _close_fd(fd)


def _take_over_dir(base: Path, name: str) -> Path:
    """固定实例目录的接管(D19-D21 + 内核级原子锁): 返回就位的实例目录。被占 / 接管进行中 / 改名被拒 / 锁打不开 ->
    SystemExit(RC_TEST_LOCKED)。

    临界区(锁内, 不做清空): 读标记 -> 判定 -> 属主已死则改名到暂存 -> (复核) -> 就位。就位改名瞬时失败就放锁、
    在锁外清掉自己的就位暂名、短退避后重新拿锁再来(PUBLISH_ATTEMPTS 次), 仍失败 rc=3。放锁之后才同步清空自己
    改名抢到的暂存与回收 pid 已死的残骸。锁保证并发接管者串行: 赢家就位后放锁, 输家拿到锁重读到的是赢家的活
    标记 -> rc=3; 等不到锁 -> rc=3「接管进行中」。claimed 每轮进 _claim_dead_dir 前清零: 被拒时 finally 不许
    沿用上一轮的 claimed 清错东西。
    """
    d = base / name
    deadline = _now() + CLEAR_TIME_LIMIT
    staging = base / _staging_name(name, os.getpid())
    pending = base / _pending_name(name, os.getpid())
    claimed = False  # 暂存名下留着本进程改名抢到的死目录(谁改名谁清, 放锁之后清)
    stale_may_clear = False  # 暂存名是否归本进程清理(同号残骸预清空之后为真; 活属主/复核拒绝后为假, 不许清)
    pre_left: list[str] = []  # 同号残骸预清空没清掉的(名字): 留待放锁后的统一出口再清 / 上报
    left: list[str] = []
    last: OSError | None = None
    root: Path | None = None
    exhausted = False

    def finish_stale() -> None:
        """放锁后的统一出口: 暂存名下刚抢到的死目录再清一次; 同号残骸(staging / pending)与预清空没清掉的残骸
        (pre_left)再清一次, 清不掉的记入 left; 先上报再走任何 SystemExit 出口。staging 只在「暂存名归本进程
        清理」(预清空过了 / 刚抢到的死目录)时才碰: 活属主或复核拒绝之后, 那份活目录留在 staging 里是留给以后
        清扫按真实属主处理的, 不许在这里清掉。
        """
        nonlocal claimed
        was_claimed = claimed
        claimed = False
        if was_claimed:
            try:
                if not _clear_tree(staging, deadline) and staging.name not in left:
                    left.append(staging.name)
            except Exception:  # noqa: BLE001 -- 清残留纯属尽力而为, 任何异常都不许中断自举(残骸留给下一轮)
                if staging.name not in left:
                    left.append(staging.name)
        targets: list[Path] = [staging] if (was_claimed or stale_may_clear) else []
        targets.append(pending)
        for name in pre_left:
            stale = base / name
            if stale not in targets:
                targets.append(stale)
        for stale in targets:
            try:
                if os.path.lexists(stale) and not _clear_tree(stale, deadline) and stale.name not in left:
                    left.append(stale.name)
            except Exception:  # noqa: BLE001 -- 同上
                if stale.name not in left:
                    left.append(stale.name)

    def warn_left() -> None:
        if left:
            why = "安全阀到点" if _now() > deadline else "有条目删不掉"
            _warn(f"[WARN] 上一轮实例目录没清净({why}), 带着残留继续, 下一轮自举再清: {', '.join(left)}")

    try:
        for attempt in range(PUBLISH_ATTEMPTS):
            claimed = False  # 上一轮抢到的暂存已在下面腾掉 / 清完; 这一轮任何拒绝都不许清错东西
            stale_may_clear = False
            pre_left = []
            # 同号残骸的预清空在拿锁之前(锁外): 名字只属于本进程 pid(自己的 .old-<me> / .new-<me>), 清它不依赖锁。
            if os.path.lexists(staging):
                held = _read_mark(staging)
                if _held_by_live_other(held):
                    _reject_staging_in_use(staging, held)
                stale_may_clear = True
                if not _clear_tree(staging, deadline):
                    pre_left.append(staging.name)  # 没清掉: 放锁后的统一出口再清一次并记入 left 上报
            if os.path.lexists(pending) and not _clear_tree(pending, deadline):
                pre_left.append(pending.name)
            fd, backend, _lock_path = _acquire_takeover_lock(base, name)
            try:
                if os.path.lexists(d):
                    info = _read_mark(d)
                    if _owner_alive(info):
                        _reject_occupied(d, info)
                    stale_may_clear = False  # 进了 _claim_dead_dir 之后暂存名由 claimed 说了算(可能是刚搬来的活目录)
                    claimed = _claim_dead_dir(d, staging, deadline, info)
                root = _publish_dir(base, name, deadline)
            except OSError as exc:
                last = exc
                root = None
            finally:
                _release_takeover_lock(fd, backend)
            if root is not None:
                break
            if os.path.lexists(pending):
                _clear_tree(pending, deadline)  # 锁外清掉自己这一轮没就位的暂名(下一次重试前必须腾干净)
            if attempt + 1 < PUBLISH_ATTEMPTS:
                _sleep(PUBLISH_RETRY_DELAY)
        else:
            exhausted = True
    except SystemExit:
        finish_stale()
        warn_left()
        replay_warnings()
        raise
    finish_stale()
    try:
        left += _sweep_leftovers(base, name, deadline)
    except Exception:  # noqa: BLE001 -- 同上
        pass
    warn_left()
    if exhausted or root is None:
        _reject_takeover_exhausted(d, last, left)
    return root


def _acquire_instance_root(argv: list[str] | None = None) -> Path:
    global _INSTANCE_ROOT
    if _INSTANCE_ROOT is not None:
        return _INSTANCE_ROOT
    requested = _requested_dir_name(list(sys.argv[1:] if argv is None else argv))
    if requested is not None:
        # 形态校验先于一切落盘动作: 不合法直接拒绝启动, 连 base 都不探测。
        requested = _validate_dir_name(requested, _repo_hash())
    env = os.environ.get("TMPDIR")
    if env:
        if _is_bootstrap_path(env):
            _INSTANCE_ROOT = Path(env)  # 幂等口: 继承自举值(xdist worker / 嵌套 pytest), 不重新接管
            if requested is not None:
                _warn(f"[WARN] 排障参数 {AQ_TMP_DIR_OPTION}={requested} 已忽略: 本进程继承了自举实例目录 "
                      f"{env!r}, 复用它、不重新接管。")
            return _INSTANCE_ROOT
        # 拍板 2026-12-03 D2: 响亮警告 + 清掉外部值继续自举, 不再 rc=4 退出。
        # 保留「不许静默」(旧 R:/ 配置静默失效 40 天的教训) —— 只是把退出改为 stderr 警告;
        # 不再让调用者每次都得记得 env -u TMPDIR(12 次复发的根因)。
        _warn(
            f"[WARN] 外部 TMPDIR 已忽略: {env!r}(进程 {os.getpid()})。\n"
            f"外部值被忽略, 已改由本模块自举接管(R→H→系统temp), 无须调用者清环境变量。\n"
            f"要换根, 改 tests/unit/_tmp_bootstrap.py::TMP_ROOT_CANDIDATES 单一配置点。",
        )
        os.environ.pop("TMPDIR", None)
        tempfile.tempdir = None  # 清 gettempdir 缓存, 防外部值残留影响后续探测
    base = _pick_root()
    root = _take_over_dir(base, requested if requested is not None else _repo_hash())
    os.environ["TMPDIR"] = str(root)
    tempfile.tempdir = None  # 清 gettempdir 缓存, 强制按新 TMPDIR 重算
    _INSTANCE_ROOT = root
    # 响亮断言: 禁止静默降级(旧 R:/ 配置失效 40 天无人察觉的根因)
    actual = _norm(tempfile.gettempdir())
    expect = _norm(root)
    if actual != expect:
        replay_warnings()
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


def _lock_zombie(d: Path, info: dict | None) -> bool:
    if info is None:
        return False  # 属主标记读不动: 按持有者活着处理, 不抢(拿不准不多删)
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
            info = _read_mark(d)
            if not _lock_zombie(d, info):
                print(
                    f"[FATAL] 写重型测试锁被占: {d}\n持锁者 {_describe_owner(info)}\n"
                    f"等其结束或排查后手动删锁目录(若确认持锁者已死)。",
                    file=sys.stderr,
                )
                replay_warnings()
                raise SystemExit(RC_TEST_LOCKED) from None
            shutil.rmtree(d, ignore_errors=True)  # 僵尸自愈
    else:
        replay_warnings()
        raise SystemExit(f"[FATAL] 锁目录反复抢占失败: {d}")
    (d / OWNER_MARK).write_text(
        _owner_mark_text(_proc_create_time(os.getpid()) or time.time()),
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
    root = _acquire_instance_root(argv)
    acquire_test_lock(list(sys.argv[1:] if argv is None else argv))
    _BOOTSTRAPPED = True
    return root
