"""宿主转发 S5 安装与运维单测: host_install(安装/升级/卸载/状态) + host_cli install/uninstall/status。

测试纪律: 全部使用临时目录; schtasks / UAC 提权 / daemon 互斥体探测 / 启动停止 / ACL 加固 均打桩,
绝不实际改动本机计划任务或真实 %LOCALAPPDATA%\\commands-host。提权分支用「假 _run_elevated 把载荷
交回 hi.main 在子进程等价环境里跑一遍」的方式覆盖, 因此 payload 编解码与提权侧 apply 都真实执行。

## 测试计划
- test_default_install_dir_and_effective_data_dir      安装根/数据目录: 环境覆盖与 Windows/POSIX 默认
- test_source_manifest_excludes_tests_and_is_stable    源清单仅收正式 .py(排除 test_*/__pycache__), digest 稳定且随内容变化
- test_task_xml_logon_highest_restart_and_signature    任务 XML: 登录自启/最高权限/崩溃重启/防多实例/隐藏; 签名随参数变化且 XML 转义
- test_interpreter_warning_flags_unstable_paths        解释器在 .venv/uv 目录时给出不稳定告警(F8, 兼容旧任务)
- test_resolve_python_returns_bare_command             解释器解耦: 裸命令名 Windows pythonw.exe / POSIX python3, 不依赖 sys.executable
- test_task_definition_command_has_no_clone_path       _task_definition command 为裸命令名, 不含 clone 路径/绝对路径
- test_payload_roundtrip_and_rejects_garbage           提权载荷 base64+JSON 往返; 非法/超长/未知 schema/action 全拒(F1/F2)
- test_apply_install_validates_payload_paths           提权侧 apply 校验安装根/暂存目录/文件名, 越界一律 bad_payload
- test_apply_install_hardens_acl_before_register       提权侧顺序: 部署 -> 加固 ACL -> 注册任务; ACL 失败即停手不注册
- test_install_fresh_deploys_via_apply_marker_and_task 首次安装: 运行时落地、写版本标识、注册任务并启动、清理暂存
- test_install_repeat_is_idempotent_no_rewrite_no_uac  重复安装幂等: 不重写版本标识/不重注册/零提权
- test_install_idempotent_starts_stopped_daemon        无变更但 daemon 已停: 仍尝试 schtasks /Run 拉起(F5)
- test_install_upgrade_replaces_runtime_keeps_task     源内容变化升级: 替换运行时、保留 installed_at、任务签名不变不重注册
- test_install_version_upgrade_from_older_marker       已装版本较低: 版本校验后替换运行时并记录 previous_version
- test_install_task_signature_change_reregisters       python/数据目录变化导致任务签名变化: 重注册并更新标记
- test_install_refuses_downgrade_and_force_overrides   降级默认拒绝且不动运行时; --force 允许覆盖
- test_install_corrupt_or_unversioned_runtime_refused  无标记运行时/损坏 JSON/schema 过高都拒绝且保留现有文件
- test_install_daemon_running_guard_stops_or_blocks    旧进程守卫: 有任务时先停止再升级; 停不掉则拒绝且不覆盖运行时
- test_install_blocks_foreign_daemon_without_task      无任务承载的旧进程: 新装直接拒绝且不创建运行时
- test_install_uac_declined_keeps_nothing_for_retry    UAC 取消: 不改动运行时, 重试可继续
- test_install_elevated_uses_bare_python_command       提权子进程 args[0] 为裸命令名, 不含 clone 路径
- test_install_elevated_timeout_reports_and_not_registered  提权等待超时(124): 明确报错且不写 task_signature(F3)
- test_install_task_query_failure_stops_install        计划任务查询失败: 报 task_query_failed 而不是当未注册(F6)
- test_install_task_absent_after_register_raises       注册后复核仍缺失: 抛 task_register_failed 且标记签名留空(F3)
- test_install_marker_write_failure_keeps_runtime      版本标识写失败: runtime_replace 已完成但报 marker_write_failed
- test_install_non_windows_skips_task                  非 Windows: 复制运行时+标记, 跳过计划任务/启动并标明
- test_install_lock_timeout_maps_error                 安装文件锁被占用: 映射 lock_timeout 错误
- test_uninstall_removes_task_runtime_preserves_data   卸载: 删任务+运行时+标记, 默认保留数据; 重复卸载幂等
- test_uninstall_keeps_lock_file                       卸载不清除安装锁文件(与 install 对称, F4)
- test_uninstall_purge_data_only_known_subdirs         --purge-data 只删 sessions/jobs/logs, 保留其它文件; 根外无法确认拒绝清理
- test_uninstall_daemon_guard_stops_or_blocks          卸载旧进程守卫: 有任务先停止再删; 停不掉/无任务在跑均拒绝且保留运行时
- test_uninstall_task_query_failure_stops_uninstall    计划任务查询失败: 报错而不是跳过删任务留孤儿(F6)
- test_uninstall_non_windows_skips_task                非 Windows 卸载: 跳过计划任务, 仍移除运行时
- test_inspect_install_states                          inspect: 缺失/当前/过期/损坏/任务 present/unknown 与解释器字段
- test_deploy_runtime_verify_failure_keeps_old         部署校验失败: 抛 copy_verify_failed 且旧运行时原样保留(F11)
- test_deploy_runtime_rename_failure_rolls_back        rename 失败: 还原 backup, 旧运行时原样(F11)
- test_deploy_runtime_backup_removal_tolerated         backup 删除失败: 部署成功, 残留 .runtime.old.*(F11)
- test_deploy_hardens_stage_before_first_byte          stage 目录先加固再生效: 加固时目录已建但还空着, runtime 尚未 rename(F15/F16)
- test_deploy_acl_failure_leaves_runtime_and_backup_untouched  加固失败: 旧 runtime 原样、stage 清理干净、无 backup 残留(F16)
- test_write_file_exclusive_refuses_existing_target    独占写: 目标已存在(硬链接占位)直接失败且原内容不变(F15)
- test_write_error_file_never_overwrites               错误文件占位时提权写入不覆盖, 正常路径写 JSON(F15)
- test_install_acl_failure_keeps_old_runtime_and_skips_task   升级加固失败: 旧运行时/标记不变且不注册任务(F16)
- test_uninstall_without_root_deletes_orphan_task      安装根缺失: 仍删除孤儿计划任务(F18)
- test_uninstall_without_root_marks_unknown_instead_of_absent  安装根缺失+查询失败: 报 unknown 并提示, 不合成 absent(F18)
- test_uninstall_without_root_delete_failure_raises    安装根缺失: 任务删不掉时报 task_delete_failed(F18)
- test_uninstall_without_root_purge_refused_outside_data_dir   安装根缺失: --purge-data 根外数据目录明确拒绝(F18)
- test_uninstall_without_root_non_windows              安装根缺失+非 Windows: 任务面 skipped(F18)
- test_harden_runtime_acl_really_applies_protected_admin_only_acl  真跑 ctypes 加固并读回: owner/保护性 DACL/递归/无 BU 写权限(F23)
- test_harden_runtime_acl_sets_administrators_owner_when_elevated  提权档: 产品 SDDL 下 owner=Administrators(F23, 未提权跳过)
- test_remove_tree_under_rejects_symlink_and_escape    删除守卫: 递归删除拒绝符号链接/越界路径(F12)
- test_low_level_task_state_and_schtasks               底层: _task_state 三态映射/启动停止/删除与提权回退
- test_register_task_xml_protected_temp_file           注册: XML 落先加固后写入的临时文件并在用后删除(F2)
- test_register_task_xml_error_codes                   注册失败码: UAC 取消/超时/失败分别映射(F3)
- test_wait_child_terminates_on_timeout                提权等待超时: TerminateProcess 并返回 124(F3)
- test_cli_install_uninstall_status_output            CLI install/uninstall/status 输出与失败口径(含离线 pipe=offline)
- test_cli_install_start_failure_warn                  启动失败才报 WARN, 无尝试不谎报(F5/F13)
- test_cli_status_hints_missing_task_interpreter       status: 任务解释器不存在时给重装指引(F8)
- test_cli_parser_install_uninstall_status             CLI 子命令解析 install/uninstall/status 参数
- test_service_status_reports_runtime_version         HostService status 响应带 runtime_version
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import host_cli as cli  # noqa: E402
import host_install as hi  # noqa: E402
import host_protocol as proto  # noqa: E402
import host_service as hs  # noqa: E402
import host_state  # noqa: E402
from host_protocol import HostControlRequest  # noqa: E402

SCRIPTS_DIR = Path(__file__).resolve().parent


def _run_cli_uninstall(root, data_dir):
    """跑一次 cli.cmd_uninstall, 数据目录用临时目录覆盖, 返回 (rc, 输出)。"""
    out = io.StringIO()
    with mock.patch.dict(os.environ, {"COMMANDS_HOST_DATA_DIR": str(data_dir)}, clear=False), \
            contextlib.redirect_stdout(out):
        rc = cli.cmd_uninstall(str(root), purge_data=False)
    return rc, out.getvalue()


# ---------------------------------------------------------------- Windows ACL 读回(F23)
# 测试侧独立实现对 GetNamedSecurityInfoW/GetAce 的调用, 不复用产品代码, 避免自证。

_ACL_SIZE_INFORMATION_FIELDS = ("AceCount", "AclBytesInUse", "AclBytesFree")


def _acl_api():
    import ctypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    return advapi32, kernel32, ctypes


def _current_user_sid() -> str:
    advapi32, kernel32, ctypes = _acl_api()
    advapi32.OpenProcessToken.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
    advapi32.GetTokenInformation.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32),
    ]
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    token = ctypes.c_void_p()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        raise OSError(ctypes.get_last_error(), "OpenProcessToken 失败")
    try:
        buf = ctypes.create_string_buffer(64)
        need = ctypes.c_uint32(0)
        if not advapi32.GetTokenInformation(token, 1, buf, 64, ctypes.byref(need)):
            raise OSError(ctypes.get_last_error(), "GetTokenInformation 失败")
        return _sid_to_string(ctypes.c_void_p.from_buffer(buf).value)
    finally:
        kernel32.CloseHandle(token)


def _sid_to_string(pointer) -> str:
    advapi32, _kernel32, ctypes = _acl_api()
    advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
    out = ctypes.c_wchar_p()
    if not advapi32.ConvertSidToStringSidW(pointer, ctypes.byref(out)):
        raise OSError("ConvertSidToStringSidW 失败")
    return out.value


def _read_acl(path) -> tuple[str, list[tuple[int, int, int, str]]]:
    """读回 (owner SID, [(aceType, aceFlags, accessMask, sid)])。"""
    advapi32, kernel32, ctypes = _acl_api()

    class ACL_SIZE_INFORMATION(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint32) for name in _ACL_SIZE_INFORMATION_FIELDS]

    class ACE_HEADER(ctypes.Structure):
        _fields_ = [("AceType", ctypes.c_ubyte), ("AceFlags", ctypes.c_ubyte), ("AceSize", ctypes.c_uint16)]

    class ACCESS_ALLOWED_ACE(ctypes.Structure):
        _fields_ = [("Header", ACE_HEADER), ("Mask", ctypes.c_uint32), ("SidStart", ctypes.c_uint32)]

    advapi32.GetNamedSecurityInfoW.argtypes = [
        ctypes.c_wchar_p, ctypes.c_int, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.GetNamedSecurityInfoW.restype = ctypes.c_uint32
    security_descriptor = ctypes.c_void_p()
    owner = ctypes.c_void_p()
    dacl = ctypes.c_void_p()
    rc = advapi32.GetNamedSecurityInfoW(
        str(path), 1, 0x1 | 0x4, ctypes.byref(owner), None, ctypes.byref(dacl), None,
        ctypes.byref(security_descriptor),
    )
    if rc != 0:
        raise OSError(rc, f"GetNamedSecurityInfoW 失败: {path}")
    try:
        info = ACL_SIZE_INFORMATION()
        advapi32.GetAclInformation.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int]
        if not advapi32.GetAclInformation(dacl, ctypes.byref(info), ctypes.sizeof(info), 2):
            raise OSError("GetAclInformation 失败")
        advapi32.GetAce.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
        aces = []
        for index in range(info.AceCount):
            ace_pointer = ctypes.c_void_p()
            if not advapi32.GetAce(dacl, index, ctypes.byref(ace_pointer)):
                raise OSError("GetAce 失败")
            ace = ctypes.cast(ace_pointer, ctypes.POINTER(ACCESS_ALLOWED_ACE)).contents
            sid = _sid_to_string(ctypes.c_void_p(ctypes.addressof(ace) + 8))
            aces.append((ace.Header.AceType, ace.Header.AceFlags, ace.Mask, sid))
        return _sid_to_string(owner), aces
    finally:
        kernel32.LocalFree(security_descriptor)


def _make_source(base: Path) -> Path:
    src = base / "source"
    src.mkdir()
    (src / "host_daemon.py").write_text("print('daemon')\n", encoding="utf-8")
    (src / "host_service.py").write_text("print('service')\n", encoding="utf-8")
    (src / "host_protocol.py").write_text("print('protocol')\n", encoding="utf-8")
    (src / "host_cli.py").write_text("print('cli')\n", encoding="utf-8")
    (src / "test_should_not_copy.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
    cache = src / "__pycache__"
    cache.mkdir()
    (cache / "ignored.py").write_text("print('ignored')\n", encoding="utf-8")
    return src


class _FailingLock:
    """模拟另一个安装进程已持有安装目录锁。"""

    def __init__(self, *args, **kwargs):
        pass

    def locked(self):
        raise host_state.StateError("lock_timeout", "另一个安装进程持有锁")


class InstallFlowBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.src = _make_source(self.base)
        self.root = self.base / "install"
        self.data = self.base / "data"
        self.env = {"COMMANDS_HOST_DATA_DIR": str(self.data)}

        # 打桩状态机
        self.running = False
        self.task_state = "absent"
        self.elevated = True
        self.elevated_rc = None
        self.start_result = True
        self.stop_releases = True
        self.acl_ok = True
        self.register_effect = True
        self.register_error = None
        self.acl_calls = 0
        self.start_calls = 0
        self.stop_calls = 0
        self.delete_calls = 0
        self.elevated_calls = 0
        self.xmls: list[str] = []
        self.order: list[str] = []

        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(mock.patch.object(hi, "IS_WINDOWS", True))
        self.stack.enter_context(mock.patch.object(hi, "STOP_WAIT_SECONDS", 0.05))
        self.stack.enter_context(mock.patch.object(hi, "STOP_POLL_SECONDS", 0.01))
        self.stack.enter_context(mock.patch.object(hi, "_daemon_running", side_effect=lambda: self.running))
        self.stack.enter_context(mock.patch.object(hi, "_task_state", side_effect=lambda: self.task_state))
        self.stack.enter_context(mock.patch.object(hi, "_is_elevated", side_effect=lambda: self.elevated))
        self.stack.enter_context(mock.patch.object(hi, "_harden_runtime_acl", side_effect=self._fake_acl))
        self.stack.enter_context(mock.patch.object(hi, "_register_task_xml", side_effect=self._fake_register_xml))
        self.stack.enter_context(mock.patch.object(hi, "_delete_task", side_effect=self._fake_delete))
        self.stack.enter_context(mock.patch.object(hi, "_start_task", side_effect=self._fake_start))
        self.stack.enter_context(mock.patch.object(hi, "_stop_task", side_effect=self._fake_stop))
        self.stack.enter_context(mock.patch.object(hi, "_run_elevated", side_effect=self._fake_run_elevated))

    # ---------------------------------------------------------- 打桩实现

    def _fake_acl(self, path):
        self.acl_calls += 1
        self.order.append("acl")
        if not self.acl_ok:
            raise hi.InstallError("acl_failed", "假 ACL 加固失败")
        return None

    def _fake_register_xml(self, xml_text):
        self.order.append("register")
        self.xmls.append(xml_text)
        if self.register_error is not None:
            raise self.register_error
        if self.register_effect:
            self.task_state = "present"
        return None

    def _fake_delete(self):
        self.delete_calls += 1
        self.task_state = "absent"
        return None

    def _fake_start(self):
        self.start_calls += 1
        if self.start_result:
            self.running = True
        return self.start_result

    def _fake_stop(self):
        self.stop_calls += 1
        if self.stop_releases:
            self.running = False
        return self.stop_releases

    def _fake_run_elevated(self, args, **kwargs):
        """假提权: 把载荷交回 hi.main 在同等桩环境里执行一遍(等价于提权子进程)。"""
        self.elevated_calls += 1
        if self.elevated_rc is not None:
            return self.elevated_rc
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = hi.main([hi.ELEVATED_APPLY_FLAG, args[-1]])
        return rc, err.getvalue()

    # ---------------------------------------------------------- 便捷动作

    def install(self, **kwargs):
        return hi.install(str(self.root), source_dir=str(self.src), environ=self.env, **kwargs)

    def uninstall(self, **kwargs):
        return hi.uninstall(str(self.root), environ=self.env, **kwargs)

    def inspect(self, **kwargs):
        real = hi.build_source_manifest
        with mock.patch.object(hi, "build_source_manifest", side_effect=lambda *a, **k: real(str(self.src))):
            return hi.inspect_install(str(self.root), environ=self.env, **kwargs)

    def marker(self):
        return hi.read_version_marker(self.root)

    def bump_source(self, name="host_daemon.py", text="print('daemon v2')\n"):
        (self.src / name).write_text(text, encoding="utf-8")

    def place_data(self):
        for name, filename in (("sessions", "sessions.txt"), ("jobs", "jobs.txt"), ("logs", "logs.txt")):
            sub = self.data / name
            sub.mkdir(parents=True, exist_ok=True)
            (sub / filename).write_text("keep\n", encoding="utf-8")
        (self.data / "other.txt").write_text("keep\n", encoding="utf-8")


class DefaultsAndManifestTest(unittest.TestCase):
    def test_default_install_dir_and_effective_data_dir(self):
        win_env = {"LOCALAPPDATA": r"C:\Users\demo\AppData\Local"}
        with mock.patch.object(hi, "IS_WINDOWS", True):
            self.assertEqual(
                hi.default_install_dir(win_env), Path(r"C:\Users\demo\AppData\Local\commands-host")
            )
            self.assertEqual(
                hi.default_install_dir({"LOCALAPPDATA": "", "COMMANDS_HOST_INSTALL_DIR": r"D:\host"}),
                Path(r"D:\host"),
            )
        with tempfile.TemporaryDirectory() as tmp:
            xdg = Path(tmp) / "xdg"
            with mock.patch.object(hi, "IS_WINDOWS", False):
                self.assertEqual(
                    hi.default_install_dir({"XDG_DATA_HOME": str(xdg)}), xdg / "commands-host"
                )
            root = Path(tmp) / "inst"
            self.assertEqual(hi.effective_data_dir(root, {}), root)
            self.assertEqual(
                hi.effective_data_dir(root, {"COMMANDS_HOST_DATA_DIR": str(Path(tmp) / "data")}),
                Path(tmp) / "data",
            )
            self.assertEqual(hi.runtime_dir(root), root / "runtime")
            self.assertEqual(hi.version_path(root), root / "version.json")

    def test_source_manifest_excludes_tests_and_is_stable(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = _make_source(Path(tmp))
            manifest = hi.build_source_manifest(src)
            self.assertNotIn("test_should_not_copy.py", manifest["files"])
            self.assertNotIn("ignored.py", manifest["files"])
            self.assertEqual(
                sorted(manifest["files"]), ["host_cli.py", "host_daemon.py", "host_protocol.py", "host_service.py"]
            )
            self.assertEqual(manifest["runtime_version"], hi.RUNTIME_VERSION)
            self.assertEqual(manifest["protocol_version"], proto.PROTOCOL_VERSION)
            again = hi.build_source_manifest(src)
            self.assertEqual(manifest["digest"], again["digest"])
            (src / "host_cli.py").write_text("print('changed')\n", encoding="utf-8")
            changed = hi.build_source_manifest(src)
            self.assertNotEqual(manifest["digest"], changed["digest"])

            (src / "host_protocol.py").unlink()
            with self.assertRaises(hi.InstallError) as ctx:
                hi.build_source_manifest(src)
            self.assertEqual(ctx.exception.code, "source_incomplete")

    def test_task_xml_logon_highest_restart_and_signature(self):
        spec = {
            "name": hi.TASK_NAME,
            "user": "DOM\\user",
            "command": r"C:\Python\pythonw.exe",
            "arguments": 'C:\\rt\\host_daemon.py --data-dir "C:\\a&b"',
            "script": r"C:\rt\host_daemon.py",
            "data_dir": r"C:\data",
            "working_dir": r"C:\rt",
            "signature": "sig",
        }
        xml_text = hi.build_task_xml(spec)
        self.assertIn("<LogonTrigger>", xml_text)
        self.assertIn("<RunLevel>HighestAvailable</RunLevel>", xml_text)
        self.assertIn("<LogonType>InteractiveToken</LogonType>", xml_text)
        self.assertIn("<RestartOnFailure>", xml_text)
        self.assertIn("<MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>", xml_text)
        self.assertIn("<Hidden>true</Hidden>", xml_text)
        self.assertIn("<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>", xml_text)
        self.assertIn("C:\\a&amp;b", xml_text)
        self.assertIn(f"<WorkingDirectory>{hi.runtime_dir(Path('C:\\\\rt'))}</WorkingDirectory>".replace(
            str(hi.runtime_dir(Path("C:\\rt"))), "C:\\rt"), xml_text)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(hi, "_resolve_python", return_value=r"C:\Python\pythonw.exe"):
                spec_a = hi._task_definition(root, root / "data")
                spec_b = hi._task_definition(root, root / "other-data")
            self.assertNotEqual(spec_a["signature"], spec_b["signature"])
            self.assertEqual(spec_a["working_dir"], str(hi.runtime_dir(root)))
            self.assertTrue(spec_a["arguments"].startswith(hi.subprocess.list2cmdline([spec_a["script"]])))

    def test_interpreter_warning_flags_unstable_paths(self):
        self.assertTrue(hi.interpreter_warning(r"C:\repo\.venv\Scripts\pythonw.exe"))
        self.assertTrue(hi.interpreter_warning("/home/u/.venv/bin/python3"))
        self.assertTrue(hi.interpreter_warning(r"C:\Users\u\AppData\Roaming\uv\python\cpython-3.13\python.exe"))
        self.assertEqual(hi.interpreter_warning(r"C:\Program Files\Python313\pythonw.exe"), "")
        self.assertEqual(hi.interpreter_warning(""), "")

    def test_resolve_python_returns_bare_command(self):
        with mock.patch.object(hi, "IS_WINDOWS", True):
            self.assertEqual(hi._resolve_python(), "pythonw.exe")
        with mock.patch.object(hi, "IS_WINDOWS", False):
            self.assertEqual(hi._resolve_python(), "python3")
        for _windows in (True, False):
            with mock.patch.object(hi, "IS_WINDOWS", _windows):
                command = hi._resolve_python()
            self.assertNotIn(os.sep, command)
            self.assertNotIn("/", command)
            self.assertNotIn(":", command)
            self.assertNotIn(str(SCRIPTS_DIR), command)

    def test_task_definition_command_has_no_clone_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(hi, "IS_WINDOWS", True):
                spec = hi._task_definition(root, root / "data")
            self.assertEqual(spec["command"], "pythonw.exe")
            self.assertNotIn(str(SCRIPTS_DIR), str(spec["command"]))
            self.assertNotIn(os.sep, str(spec["command"]))
            self.assertNotIn("/", str(spec["command"]))
            self.assertEqual(spec["working_dir"], str(hi.runtime_dir(root)))
            self.assertIn("<Command>pythonw.exe</Command>", hi.build_task_xml(spec))


class InstallFlowTest(InstallFlowBase):
    def test_install_fresh_deploys_via_apply_marker_and_task(self):
        result = self.install()
        runtime = hi.runtime_dir(self.root)
        self.assertTrue(result["runtime_changed"])
        self.assertTrue(result["task_registered"])
        self.assertFalse(result["task_skipped"])
        self.assertEqual(result["daemon_start_attempted"], True)
        self.assertEqual(result["daemon_started"], True)
        self.assertEqual(result["daemon_running"], True)
        self.assertEqual(self.start_calls, 1)
        self.assertEqual(
            sorted(p.name for p in runtime.glob("*.py")),
            ["host_cli.py", "host_daemon.py", "host_protocol.py", "host_service.py"],
        )
        self.assertEqual((runtime / "host_daemon.py").read_text(encoding="utf-8"), "print('daemon')\n")
        marker = self.marker()
        self.assertEqual(marker["runtime_version"], hi.RUNTIME_VERSION)
        self.assertEqual(marker["data_dir"], str(self.data))
        self.assertTrue(marker["task_signature"])
        self.assertEqual(len(self.xmls), 1)
        self.assertIn("<RunLevel>HighestAvailable</RunLevel>", self.xmls[0])
        # 提权侧顺序: 部署完成后才加固 ACL, 加固后才注册
        self.assertEqual(self.order, ["acl", "register"])
        self.assertEqual(self.acl_calls, 1)
        # 暂存目录与错误文件都已清理
        leftovers = [p.name for p in self.root.iterdir() if p.name.startswith(hi.STAGE_PREFIX)]
        self.assertEqual(leftovers, [])
        self.assertEqual(list(self.root.glob(".install-error.*")), [])

    def test_install_repeat_is_idempotent_no_rewrite_no_uac(self):
        first = self.install()
        marker_before = self.marker()
        stamp_before = marker_before["updated_at"]
        self.acl_calls = 0
        self.xmls.clear()
        self.order.clear()
        self.elevated_calls = 0

        second = self.install()
        self.assertFalse(second["runtime_changed"])
        self.assertFalse(second["task_changed"])
        self.assertFalse(second["task_registered"])
        self.assertFalse(second["daemon_start_attempted"])
        self.assertEqual(self.acl_calls, 0)
        self.assertEqual(self.xmls, [])
        self.assertEqual(self.elevated_calls, 0)
        self.assertEqual(self.start_calls, 1)
        self.assertEqual(self.marker()["updated_at"], stamp_before)
        self.assertEqual(second["previous_version"], first["runtime_version"])

    def test_install_idempotent_starts_stopped_daemon(self):
        self.install()
        self.running = False
        self.start_calls = 0
        result = self.install()
        self.assertFalse(result["runtime_changed"])
        self.assertTrue(result["daemon_start_attempted"])
        self.assertTrue(result["daemon_started"])
        self.assertTrue(result["daemon_running"])
        self.assertEqual(self.start_calls, 1)

    def test_install_upgrade_replaces_runtime_keeps_task(self):
        first = self.install()
        installed_at = self.marker()["installed_at"]
        self.bump_source()
        self.xmls.clear()
        result = self.install()
        self.assertTrue(result["runtime_changed"])
        self.assertFalse(result["task_changed"])
        self.assertFalse(result["task_registered"])
        self.assertEqual(self.xmls, [])
        self.assertEqual(
            (hi.runtime_dir(self.root) / "host_daemon.py").read_text(encoding="utf-8"), "print('daemon v2')\n"
        )
        marker = self.marker()
        self.assertEqual(marker["installed_at"], installed_at)
        self.assertEqual(marker["files"]["host_daemon.py"]["sha256"],
                         hi.build_source_manifest(self.src)["files"]["host_daemon.py"]["sha256"])
        self.assertEqual(first["runtime_version"], result["runtime_version"])

    def test_install_version_upgrade_from_older_marker(self):
        self.install()
        marker = self.marker()
        marker["runtime_version"] = "0.9.0"
        hi.host_state.atomic_write_json(hi.version_path(self.root), marker)
        result = self.install()
        self.assertEqual(result["previous_version"], "0.9.0")
        self.assertTrue(result["runtime_changed"])
        self.assertEqual(self.marker()["runtime_version"], hi.RUNTIME_VERSION)

    def test_install_task_signature_change_reregisters(self):
        self.install()
        self.xmls.clear()
        with mock.patch.object(hi, "_resolve_python", return_value=r"C:\other\pythonw.exe"):
            result = self.install()
        self.assertFalse(result["runtime_changed"])
        self.assertTrue(result["task_changed"])
        self.assertTrue(result["task_registered"])
        self.assertEqual(len(self.xmls), 1)
        marker = self.marker()
        self.assertEqual(marker["task"]["command"], r"C:\other\pythonw.exe")
        self.assertTrue(marker["task_signature"])

    def test_install_refuses_downgrade_and_force_overrides(self):
        self.install()
        marker = self.marker()
        marker["runtime_version"] = "9.9.9"
        hi.host_state.atomic_write_json(hi.version_path(self.root), marker)
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "downgrade_refused")
        self.assertEqual(self.marker()["runtime_version"], "9.9.9")
        forced = self.install(force=True)
        self.assertEqual(forced["previous_version"], "9.9.9")
        self.assertEqual(self.marker()["runtime_version"], hi.RUNTIME_VERSION)

    def test_install_corrupt_or_unversioned_runtime_refused(self):
        runtime = hi.runtime_dir(self.root)
        runtime.mkdir(parents=True)
        (runtime / "keep.py").write_text("keep\n", encoding="utf-8")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertTrue((runtime / "keep.py").is_file())

        hi.version_path(self.root).write_text("{not json", encoding="utf-8")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")

        hi.version_path(self.root).write_text(
            json.dumps({"schema": 2, "runtime_version": "1.0.0", "protocol_version": 1, "files": {}}),
            encoding="utf-8",
        )
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "unsupported_install_version")

    def test_install_daemon_running_guard_stops_or_blocks(self):
        self.install()
        self.bump_source()
        self.running = True
        self.stop_releases = False
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "daemon_running")
        self.assertEqual(self.stop_calls, 1)
        self.assertEqual(
            (hi.runtime_dir(self.root) / "host_daemon.py").read_text(encoding="utf-8"), "print('daemon')\n"
        )
        self.stop_releases = True
        self.running = True
        result = self.install()
        self.assertTrue(result["runtime_changed"])
        self.assertTrue(result["daemon_stopped"])
        self.assertEqual(
            (hi.runtime_dir(self.root) / "host_daemon.py").read_text(encoding="utf-8"), "print('daemon v2')\n"
        )

    def test_install_blocks_foreign_daemon_without_task(self):
        self.running = True
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "daemon_running")
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertEqual(self.stop_calls, 0)

    def test_install_uac_declined_keeps_nothing_for_retry(self):
        self.elevated = False
        self.elevated_rc = (1223, "UAC 提权被取消")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "uac_declined")
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertIsNone(self.marker())
        self.elevated_rc = None
        result = self.install()
        self.assertTrue(result["runtime_changed"])
        self.assertIsNotNone(self.marker())

    def test_install_payload_carries_hashes_and_xml_to_child(self):
        self.elevated = False
        seen: list[dict] = []
        real_main = hi.main

        def _spy(args, **kwargs):
            self.elevated_calls += 1
            seen.append(hi.decode_payload(args[-1]))
            with contextlib.redirect_stderr(io.StringIO()):
                rc = real_main([hi.ELEVATED_APPLY_FLAG, args[-1]])
            return rc, ""

        with mock.patch.object(hi, "_run_elevated", side_effect=_spy):
            self.install()
        self.assertEqual(len(seen), 1)
        payload = seen[0]
        self.assertEqual(payload["action"], "install")
        self.assertEqual(payload["root"], str(self.root))
        manifest = hi.build_source_manifest(self.src)
        self.assertEqual(payload["files"], {k: v["sha256"] for k, v in manifest["files"].items()})
        self.assertIn("<RunLevel>HighestAvailable</RunLevel>", payload["xml"])
        self.assertTrue(host_state.is_within_root(str(self.root), payload["staged_dir"]))

    def test_install_elevated_uses_bare_python_command(self):
        self.elevated = False
        seen: list[list[str]] = []
        real_main = hi.main

        def _spy(args, **kwargs):
            seen.append(list(args))
            with contextlib.redirect_stderr(io.StringIO()):
                rc = real_main([hi.ELEVATED_APPLY_FLAG, args[-1]])
            return rc, ""

        with mock.patch.object(hi, "_run_elevated", side_effect=_spy):
            self.install()
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][0], "pythonw.exe")
        self.assertNotIn(str(SCRIPTS_DIR), seen[0][0])
        self.assertNotIn(os.sep, seen[0][0])

    def test_install_elevated_timeout_reports_and_not_registered(self):
        self.elevated = False
        self.elevated_rc = (124, "提权命令等待超时")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "elevate_failed")
        self.assertIsNone(self.marker())

    def test_install_task_query_failure_stops_install(self):
        self.task_state = "unknown"
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "task_query_failed")
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertEqual(self.elevated_calls, 0)

    def test_install_task_absent_after_register_raises(self):
        self.register_effect = False
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "task_register_failed")
        self.assertTrue(hi.runtime_dir(self.root).is_dir())
        marker = self.marker()
        self.assertIsNotNone(marker)
        self.assertEqual(marker["task_signature"], "")

    def test_install_register_failure_propagates_and_marker_unwritten(self):
        self.register_error = hi.InstallError("task_register_failed", "schtasks 拒绝")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "task_register_failed")
        self.assertIsNone(self.marker())

    def test_install_non_windows_skips_task(self):
        with mock.patch.object(hi, "IS_WINDOWS", False):
            result = self.install()
        self.assertTrue(result["runtime_changed"])
        self.assertTrue(result["task_skipped"])
        self.assertEqual(result["task_skip_reason"], "unsupported_os")
        self.assertFalse(result["task_registered"])
        self.assertFalse(result["daemon_start_attempted"])
        self.assertEqual(self.xmls, [])
        self.assertEqual(self.start_calls, 0)
        self.assertTrue(hi.runtime_dir(self.root).is_dir())
        self.assertEqual(self.marker()["task_signature"], "")

    def test_install_lock_timeout_maps_error(self):
        with mock.patch.object(hi.host_state, "FileLock", _FailingLock):
            with self.assertRaises(hi.InstallError) as ctx:
                self.install()
        self.assertEqual(ctx.exception.code, "lock_timeout")

    def test_install_acl_failure_keeps_old_runtime_and_skips_task(self):
        """F16: 加固失败必须落在 rename 之前 —— 旧运行时原样、不注册任务、标记不变。"""
        self.install()
        marker_before = self.marker()
        self.bump_source()
        self.acl_ok = False
        self.xmls.clear()
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "acl_failed")
        self.assertEqual(
            (hi.runtime_dir(self.root) / "host_daemon.py").read_text(encoding="utf-8"), "print('daemon')\n"
        )
        self.assertEqual(self.xmls, [], "加固失败时不得注册最高权限任务")
        self.assertEqual(self.marker(), marker_before, "加固失败不得改写版本标识")
        leftovers = [p.name for p in self.root.iterdir() if p.name.startswith(f".{hi.RUNTIME_SUBDIR}.new.")]
        self.assertEqual(leftovers, [])


class UninstallFlowTest(InstallFlowBase):
    def test_uninstall_removes_task_runtime_preserves_data(self):
        self.install()
        self.place_data()
        result = self.uninstall()
        self.assertTrue(result["task_removed"])
        self.assertTrue(result["runtime_removed"])
        self.assertTrue(result["marker_removed"])
        self.assertEqual(result["data_state"], "preserved")
        self.assertEqual(result["task_state"], "absent")
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertFalse(hi.version_path(self.root).exists())
        self.assertTrue((self.data / "sessions" / "sessions.txt").is_file())
        again = self.uninstall()
        self.assertFalse(again["task_removed"])
        self.assertFalse(again["runtime_removed"])

    def test_uninstall_keeps_lock_file(self):
        self.install()
        lock_file = self.root / hi.LOCK_FILENAME
        self.uninstall()
        self.assertTrue(lock_file.exists(), "卸载不得删除安装锁文件(会破坏并发互斥)")

    def test_uninstall_purge_data_only_known_subdirs(self):
        self.install()
        self.place_data()
        result = self.uninstall(purge_data=True)
        self.assertEqual(result["data_state"], "purged")
        self.assertEqual(len(result["purged_dirs"]), 3)
        for name in ("sessions", "jobs", "logs"):
            self.assertFalse((self.data / name).exists(), name)
        self.assertTrue((self.data / "other.txt").is_file())

    def test_uninstall_purge_refused_outside_data_dir(self):
        self.install()
        hi.version_path(self.root).write_text("{broken", encoding="utf-8")
        outside = self.base / "outside-data"
        (outside / "sessions").mkdir(parents=True)
        with self.assertRaises(hi.InstallError) as ctx:
            hi.uninstall(str(self.root), environ={"COMMANDS_HOST_DATA_DIR": str(outside)}, purge_data=True)
        self.assertEqual(ctx.exception.code, "purge_refused")
        self.assertTrue((outside / "sessions").is_dir())
        self.assertTrue(hi.runtime_dir(self.root).is_dir())

    def test_uninstall_daemon_guard_stops_or_blocks(self):
        self.install()
        self.running = True
        self.stop_releases = False
        with self.assertRaises(hi.InstallError) as ctx:
            self.uninstall()
        self.assertEqual(ctx.exception.code, "daemon_running")
        self.assertTrue(hi.runtime_dir(self.root).is_dir())
        self.stop_releases = True
        result = self.uninstall()
        self.assertTrue(result["task_removed"])
        self.assertFalse(hi.runtime_dir(self.root).exists())

    def test_uninstall_blocks_foreign_daemon(self):
        self.install()
        self.delete_calls = 0
        self.task_state = "absent"
        self.running = True
        with self.assertRaises(hi.InstallError) as ctx:
            self.uninstall()
        self.assertEqual(ctx.exception.code, "daemon_running")
        self.assertTrue(hi.runtime_dir(self.root).is_dir())

    def test_uninstall_task_query_failure_stops_uninstall(self):
        self.install()
        self.task_state = "unknown"
        with self.assertRaises(hi.InstallError) as ctx:
            self.uninstall()
        self.assertEqual(ctx.exception.code, "task_query_failed")
        self.assertTrue(hi.runtime_dir(self.root).is_dir())
        self.assertEqual(self.delete_calls, 0)

    def test_uninstall_non_windows_skips_task(self):
        self.install()
        with mock.patch.object(hi, "IS_WINDOWS", False):
            result = self.uninstall()
        self.assertEqual(result["task_state"], "unsupported")
        self.assertFalse(result["task_removed"])
        self.assertTrue(result["runtime_removed"])
        self.assertFalse(hi.runtime_dir(self.root).exists())


class UninstallWithoutRootTest(InstallFlowBase):
    """F18: 安装根被手工删掉时仍要核查/删除计划任务, 不能合成 absent 留孤儿任务。"""

    def setUp(self):
        super().setUp()
        self.assertFalse(self.root.exists())

    def test_uninstall_without_root_deletes_orphan_task(self):
        self.task_state = "present"
        result = self.uninstall()
        self.assertTrue(result["root_missing"])
        self.assertTrue(result["task_removed"])
        self.assertEqual(result["task_state"], "absent")
        self.assertEqual(self.delete_calls, 1)
        self.assertFalse(result["runtime_removed"])
        self.assertFalse(result["marker_removed"])

    def test_uninstall_without_root_marks_unknown_instead_of_absent(self):
        self.task_state = "unknown"
        result = self.uninstall()
        self.assertEqual(result["task_state"], "unknown")
        self.assertFalse(result["task_removed"])
        self.assertEqual(self.delete_calls, 0)
        self.assertIn("状态未能确认", result["task_note"])

        rc, out = _run_cli_uninstall(self.root, self.data)
        self.assertIn("task=CommandsHostForward unknown", out)
        self.assertIn("[WARN]", out)
        self.assertIn("安装目录不存在", out)
        self.assertEqual(rc, 0)

    def test_uninstall_without_root_delete_failure_raises(self):
        self.task_state = "present"

        def _stuck():
            self.delete_calls += 1
            return None  # 任务删不掉, 复核仍 present

        with mock.patch.object(hi, "_delete_task", side_effect=_stuck):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "task_delete_failed")

    def test_uninstall_without_root_purge_refused_outside_data_dir(self):
        outside = self.base / "outside-data"
        (outside / "sessions").mkdir(parents=True)
        with self.assertRaises(hi.InstallError) as ctx:
            hi.uninstall(str(self.root), environ={"COMMANDS_HOST_DATA_DIR": str(outside)}, purge_data=True)
        self.assertEqual(ctx.exception.code, "purge_refused")
        self.assertTrue((outside / "sessions").is_dir())

        result = hi.uninstall(str(self.root), environ={}, purge_data=True)  # 数据目录就是安装根本身 → 无事可做
        self.assertEqual(result["data_state"], "missing")
        self.assertEqual(result["purged_dirs"], [])

    def test_uninstall_without_root_non_windows(self):
        with mock.patch.object(hi, "IS_WINDOWS", False):
            result = self.uninstall()
        self.assertEqual(result["task_state"], "unsupported")
        self.assertFalse(result["task_removed"])
        self.assertEqual(self.delete_calls, 0)


class InspectTest(InstallFlowBase):
    def test_inspect_install_states(self):
        fresh = self.inspect()
        self.assertFalse(fresh["installed"])
        self.assertEqual(fresh["runtime_state"], "missing")
        self.assertEqual(fresh["task_state"], "absent")
        self.assertFalse(fresh["task_current"])

        self.install()
        current = self.inspect()
        self.assertTrue(current["installed"])
        self.assertEqual(current["runtime_state"], "current")
        self.assertTrue(current["runtime_current"])
        self.assertEqual(current["version"], hi.RUNTIME_VERSION)
        self.assertEqual(current["task_state"], "present")
        self.assertTrue(current["task_current"])
        self.assertEqual(current["task_command"], hi._resolve_python())
        # 裸命令名靠 PATH 解析, task_python_exists 的 cwd 相对文件检查不再代表可用性
        self.assertTrue(current["task_python_matches"])
        self.assertNotIn(os.sep, current["task_command"])
        self.assertNotIn("/", current["task_command"])

        self.bump_source()
        outdated = self.inspect()
        self.assertEqual(outdated["runtime_state"], "outdated")
        self.assertFalse(outdated["runtime_current"])

        self.task_state = "unknown"
        unknown = self.inspect()
        self.assertEqual(unknown["task_state"], "unknown")
        self.assertFalse(unknown["task_current"])

    def test_inspect_flags_missing_task_interpreter(self):
        self.install()
        marker = self.marker()
        marker["task"]["command"] = str(self.base / "gone" / "pythonw.exe")
        hi.host_state.atomic_write_json(hi.version_path(self.root), marker)
        info = self.inspect()
        self.assertFalse(info["task_python_exists"])
        self.assertFalse(info["task_python_matches"])

    def test_inspect_corrupt_runtime(self):
        hi.runtime_dir(self.root).mkdir(parents=True)
        info = self.inspect(check_task=False)
        self.assertEqual(info["runtime_state"], "corrupt")
        self.assertIsNotNone(info["error"])
        self.assertFalse(info["installed"])


class RealAclTest(unittest.TestCase):
    """F23: 真跑 ctypes 加固路径, 再用 GetNamedSecurityInfoW 读回校验(非 Windows 跳过)。

    两档:
     - 必跑档: 用「owner 指向当前用户」的产品同构 SDDL 真跑 _harden_runtime_acl, 验证 SDDL 解析、
       owner 设置、PROTECTED_DACL 切断父目录继承、递归覆盖子项、BUILTIN\\Users 只剩读+执行。
       其中「加固后新建文件」的 owner 取自令牌而非目录继承: 提权会话下允许是 Administrators。
     - 提权档: 只有当前会话已提权时才跑产品原样 SDDL, 断言 owner 变成 S-1-5-32-544(Administrators)。
    """

    WRITE_MASK = 0x2 | 0x4 | 0x10 | 0x40 | 0x10000 | 0x40000 | 0x80000 | 0x40000000 | 0x10000000
    BUILTIN_USERS = "S-1-5-32-545"
    EVERYONE = "S-1-1-0"
    ADMINISTRATORS = "S-1-5-32-544"
    FULL_CONTROL = 0x1F01FF

    def setUp(self):
        if not hi.IS_WINDOWS:
            self.skipTest("ACL 加固仅 Windows 有实现")
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.me = _current_user_sid()
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        self._restore(self.base)

    def _restore(self, root: Path):
        """把树恢复成当前用户完全控制, 让 TemporaryDirectory 能删掉(否则加固后自己也改不动)。"""
        for dirpath, dirnames, filenames in os.walk(root, topdown=False):
            for name in filenames:
                self._restore_one(Path(dirpath) / name, is_dir=False)
            for name in dirnames:
                self._restore_one(Path(dirpath) / name, is_dir=True)
        self._restore_one(root, is_dir=True)

    def _restore_one(self, path: Path, *, is_dir: bool):
        flags = "OICI" if is_dir else ""
        try:
            hi._apply_protected_acl(path, f"O:{self.me}G:SYD:P(A;{flags};FA;;;{self.me})")
        except (hi.InstallError, OSError):
            pass

    def _assert_no_write_for(self, aces, sid, where="-"):
        for ace_type, _flags, mask, ace_sid in aces:
            if ace_type == 0 and ace_sid == sid:
                self.assertEqual(mask & self.WRITE_MASK, 0, f"{where}: {sid} 仍带写权限 {hex(mask)}")

    def _assert_sid_absent(self, aces, sid, where="-"):
        found = [hex(mask) for _t, _f, mask, ace_sid in aces if ace_sid == sid]
        self.assertEqual(found, [], f"{where}: 不应出现 {sid} 的 ACE(继承未被切断)")

    def test_harden_runtime_acl_really_applies_protected_admin_only_acl(self):
        parent = self.base / "parent"
        parent.mkdir()
        # 父目录留一条 Everyone 可继承写权限: 加固过的子项必须切断它
        hi._apply_protected_acl(parent, f"O:{self.me}G:SYD:P(A;OICI;FA;;;{self.me})(A;OICI;0x2;;;WD)")
        tree = parent / "runtime"
        tree.mkdir()
        (tree / "host_daemon.py").write_text("print(1)\n", encoding="utf-8")
        sub = tree / "__pycache__"
        sub.mkdir()
        (sub / "cached.py").write_text("x\n", encoding="utf-8")

        sddl = (
            f"O:{self.me}G:SYD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;{self.me})(A;OICI;GRGX;;;BU)"
        )
        _pre_owner, pre_aces = _read_acl(sub)
        self.assertTrue(
            any(sid == self.EVERYONE for _t, _f, _m, sid in pre_aces),
            f"前置条件: 加固前子目录应继承父目录的 Everyone 写权限, 实际 {pre_aces}",
        )
        with mock.patch.object(hi, "_RUNTIME_ACL_SDDL", sddl):
            try:
                hi._harden_runtime_acl(tree)
            except hi.InstallError as exc:
                self.skipTest(f"当前会话无权设置 owner/DACL: {exc}")

        owner, aces = _read_acl(tree)
        self.assertEqual(owner, self.me)
        self._assert_no_write_for(aces, self.BUILTIN_USERS, "runtime")
        self._assert_sid_absent(aces, self.EVERYONE, "runtime")
        self.assertTrue(
            any(sid == self.me and mask & self.FULL_CONTROL for _t, _f, mask, sid in aces),
            f"owner 应保留完全控制: {aces}",
        )
        for path in (tree / "host_daemon.py", sub, sub / "cached.py"):
            child_owner, child_aces = _read_acl(path)
            self.assertEqual(child_owner, self.me, path)
            self._assert_no_write_for(child_aces, self.BUILTIN_USERS, str(path))
            self._assert_sid_absent(child_aces, self.EVERYONE, str(path))

        # 部署顺序是「先加固目录, 再写文件」: 加固后新建的文件也必须只读继承, 不带 Everyone 写
        # 注意 owner 不随目录继承: 新建对象的默认 owner 取自令牌, 提权会话(High IL)下是 Administrators
        expected_late_owner = self.ADMINISTRATORS if hi._is_elevated() else self.me
        late = tree / "written_after_harden.py"
        late.write_text("print(2)\n", encoding="utf-8")
        late_owner, late_aces = _read_acl(late)
        self.assertEqual(late_owner, expected_late_owner)
        self._assert_no_write_for(late_aces, self.BUILTIN_USERS, "written_after_harden.py")
        self._assert_sid_absent(late_aces, self.EVERYONE, "written_after_harden.py")

    def test_harden_runtime_acl_sets_administrators_owner_when_elevated(self):
        if not hi._is_elevated():
            self.skipTest("需要提权会话才能把 owner 设为 Administrators")
        tree = self.base / "runtime-real"
        tree.mkdir()
        (tree / "host_daemon.py").write_text("print(1)\n", encoding="utf-8")
        hi._harden_runtime_acl(tree)
        owner, aces = _read_acl(tree)
        self.assertEqual(owner, self.ADMINISTRATORS)
        self._assert_no_write_for(aces, self.BUILTIN_USERS, "runtime-real")
        file_owner, file_aces = _read_acl(tree / "host_daemon.py")
        self.assertEqual(file_owner, self.ADMINISTRATORS)
        self._assert_no_write_for(file_aces, self.BUILTIN_USERS, "host_daemon.py")


class DeployRuntimeTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.root = self.base / "install"
        self.root.mkdir()
        self.staged = self.base / "stage"
        self.staged.mkdir()
        (self.staged / "host_daemon.py").write_text("print('new')\n", encoding="utf-8")
        (self.staged / "host_protocol.py").write_text("VERSION = 2\n", encoding="utf-8")
        self.files = {
            name: hi._sha256_file(self.staged / name)
            for name in ("host_daemon.py", "host_protocol.py")
        }
        self.runtime = hi.runtime_dir(self.root)
        # 真实 ACL 加固在单测里一律打桩; 记录调用点用于验证「先加固再写」
        self.harden_calls: list[dict] = []

        def _record_harden(path):
            target = Path(path)
            self.harden_calls.append({
                "path": target,
                "exists": target.is_dir(),
                "entries": sorted(p.name for p in target.iterdir()) if target.is_dir() else None,
                # 加固时必须还没 rename: runtime 里不该出现新运行时的文件
                "runtime_has_new_file": (self.runtime / "host_daemon.py").exists(),
            })

        self._harden_patch = mock.patch.object(hi, "_harden_runtime_acl", side_effect=_record_harden)
        self._harden_patch.start()
        self.addCleanup(self._harden_patch.stop)

    def _place_old_runtime(self):
        self.runtime.mkdir(parents=True)
        (self.runtime / "keep.py").write_text("old\n", encoding="utf-8")

    def test_deploy_runtime_success(self):
        self._place_old_runtime()
        result = hi._deploy_runtime(self.root, self.staged, self.files)
        self.assertEqual(result, self.runtime)
        self.assertEqual((self.runtime / "host_daemon.py").read_text(encoding="utf-8"), "print('new')\n")
        self.assertFalse((self.runtime / "keep.py").exists())
        self.assertEqual([p for p in self.root.iterdir() if p.name != hi.RUNTIME_SUBDIR], [])

    def test_deploy_runtime_verify_failure_keeps_old(self):
        self._place_old_runtime()
        bad = dict(self.files)
        bad["host_daemon.py"] = "0" * 64
        with self.assertRaises(hi.InstallError) as ctx:
            hi._deploy_runtime(self.root, self.staged, bad)
        self.assertEqual(ctx.exception.code, "copy_verify_failed")
        self.assertEqual((self.runtime / "keep.py").read_text(encoding="utf-8"), "old\n")
        self.assertFalse((self.runtime / "host_daemon.py").exists())
        self.assertEqual([p.name for p in self.root.iterdir() if p.name.startswith(".runtime.new.")], [])

    def test_deploy_runtime_rename_failure_rolls_back(self):
        self._place_old_runtime()
        real_rename = os.rename
        calls = {"n": 0}

        def _flaky(src, dst):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("假 rename 失败")
            return real_rename(src, dst)

        with mock.patch.object(hi.os, "rename", side_effect=_flaky):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._deploy_runtime(self.root, self.staged, self.files)
        self.assertEqual(ctx.exception.code, "runtime_replace_failed")
        self.assertEqual((self.runtime / "keep.py").read_text(encoding="utf-8"), "old\n")
        self.assertFalse((self.runtime / "host_daemon.py").exists())

    def test_deploy_runtime_backup_removal_tolerated(self):
        self._place_old_runtime()
        real_rmtree = hi.shutil.rmtree

        def _flaky_rmtree(path, *args, **kwargs):
            if ".runtime.old." in str(path):
                raise OSError("假删除失败")
            return real_rmtree(path, *args, **kwargs)

        with mock.patch.object(hi.shutil, "rmtree", side_effect=_flaky_rmtree):
            hi._deploy_runtime(self.root, self.staged, self.files)
        self.assertEqual((self.runtime / "host_daemon.py").read_text(encoding="utf-8"), "print('new')\n")
        leftovers = [p.name for p in self.root.iterdir() if p.name.startswith(".runtime.old.")]
        self.assertEqual(len(leftovers), 1)

    def test_remove_tree_under_rejects_symlink_and_escape(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_text("keep\n", encoding="utf-8")
        with self.assertRaises(hi.InstallError) as ctx:
            hi._remove_tree_under(self.root, outside)
        self.assertEqual(ctx.exception.code, "unsafe_path")
        self.assertTrue((outside / "secret.txt").is_file())

        inside = self.root / "data"
        inside.mkdir()
        (inside / "file.txt").write_text("x\n", encoding="utf-8")

        # 符号链接/联接拒绝分支: 用桩覆盖(不依赖本机建链接的权限)
        with mock.patch.object(hi.Path, "is_symlink", return_value=True):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._remove_tree_under(self.root, inside)
        self.assertEqual(ctx.exception.code, "unsafe_path")
        self.assertTrue((inside / "file.txt").is_file())
        with mock.patch.object(hi.Path, "is_junction", return_value=True, create=True):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._remove_tree_under(self.root, inside)
        self.assertEqual(ctx.exception.code, "unsafe_path")
        self.assertTrue((inside / "file.txt").is_file())

        # 有权限时额外跑一遍真实目录符号链接(无权限则跳过该子断言, 上面的桩已覆盖分支)
        link = self.root / "link"
        try:
            os.symlink(outside, link, target_is_directory=True)
        except (OSError, NotImplementedError, AttributeError):
            link = None
        if link is not None:
            with self.assertRaises(hi.InstallError) as ctx:
                hi._remove_tree_under(self.root, link)
            self.assertEqual(ctx.exception.code, "unsafe_path")
            self.assertTrue((outside / "secret.txt").is_file())
            self.assertTrue(link.exists())

        hi._remove_tree_under(self.root, inside)
        self.assertFalse(inside.exists())

    # ---------------------------------------------------------- F15/F16 加固与独占写

    def test_deploy_hardens_stage_before_first_byte(self):
        self._place_old_runtime()
        hi._deploy_runtime(self.root, self.staged, self.files)
        self.assertEqual(len(self.harden_calls), 1, self.harden_calls)
        call = self.harden_calls[0]
        self.assertTrue(call["path"].name.startswith(f".{hi.RUNTIME_SUBDIR}.new."), call["path"])
        self.assertTrue(call["exists"], "加固时 stage 目录必须已建好")
        self.assertEqual(call["entries"], [], "加固必须发生在写第一个文件之前")
        self.assertFalse(call["runtime_has_new_file"], "加固必须发生在 rename 之前(runtime 尚未被替换)")
        self.assertEqual(
            sorted(p.name for p in self.runtime.glob("*.py")), ["host_daemon.py", "host_protocol.py"]
        )
        self.assertEqual([p.name for p in self.root.iterdir() if p.name.startswith(".runtime.new.")], [])

    def test_deploy_acl_failure_leaves_runtime_and_backup_untouched(self):
        self._place_old_runtime()

        def _boom(path):
            raise hi.InstallError("acl_failed", "假加固失败")

        with mock.patch.object(hi, "_harden_runtime_acl", side_effect=_boom):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._deploy_runtime(self.root, self.staged, self.files)
        self.assertEqual(ctx.exception.code, "acl_failed")
        self.assertEqual((self.runtime / "keep.py").read_text(encoding="utf-8"), "old\n")
        self.assertFalse((self.runtime / "host_daemon.py").exists())
        names = sorted(p.name for p in self.root.iterdir())
        self.assertEqual(names, [hi.RUNTIME_SUBDIR], f"stage 必须清理干净, 实际: {names}")

    def test_write_file_exclusive_refuses_existing_target(self):
        target = self.base / "victim.txt"
        target.write_text("victim", encoding="utf-8")
        with self.assertRaises(hi.InstallError) as ctx:
            hi._write_file_exclusive(target, b"attack")
        self.assertEqual(ctx.exception.code, "stage_conflict")
        self.assertEqual(target.read_text(encoding="utf-8"), "victim")

        fresh = self.base / "fresh.bin"
        hi._write_file_exclusive(fresh, b"payload")
        self.assertEqual(fresh.read_bytes(), b"payload")
        with self.assertRaises(hi.InstallError):
            hi._write_file_exclusive(fresh, b"again")
        self.assertEqual(fresh.read_bytes(), b"payload")

    def test_write_error_file_never_overwrites(self):
        victim = self.base / "victim.json"
        victim.write_text("victim", encoding="utf-8")
        hi._write_error_file({"error_path": str(victim)}, "acl_failed", "boom")
        self.assertEqual(victim.read_text(encoding="utf-8"), "victim", "占位的错误文件不得被提权写入覆盖")

        target = self.base / "err.json"
        hi._write_error_file({"error_path": str(target)}, "acl_failed", "boom")
        data = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(data, {"code": "acl_failed", "message": "boom"})
        hi._write_error_file({"error_path": str(target)}, "other", "again")
        self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["code"], "acl_failed")
        hi._write_error_file({}, "x", "y")
        hi._write_error_file({"error_path": ""}, "x", "y")


class PayloadAndApplyTest(InstallFlowBase):
    def test_payload_roundtrip_and_rejects_garbage(self):
        payload = {"schema": hi.PAYLOAD_SCHEMA, "action": "install", "root": str(self.root), "files": {}}
        token = hi.encode_payload(payload)
        self.assertEqual(hi.decode_payload(token), payload)
        cases = {
            "not base64": "!!!not-base64!!!",
            "empty": "",
            "oversize": "A" * (hi.MAX_PAYLOAD_CHARS + 8),
        }
        for name, raw in cases.items():
            with self.assertRaises(hi.InstallError, msg=name) as ctx:
                hi.decode_payload(raw)
            self.assertEqual(ctx.exception.code, "bad_payload")
        bad_schema = hi.encode_payload(dict(payload, schema=99))
        with self.assertRaises(hi.InstallError):
            hi.decode_payload(bad_schema)
        bad_action = hi.encode_payload(dict(payload, action="format"))
        with self.assertRaises(hi.InstallError) as ctx:
            hi.decode_payload(bad_action)
        self.assertEqual(ctx.exception.code, "bad_payload")
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(dict(payload, action="format"))
        self.assertEqual(ctx.exception.code, "bad_payload")

    def test_apply_install_validates_payload_paths(self):
        self.root.mkdir(parents=True, exist_ok=True)
        outside_stage = self.base / "outside-stage"
        outside_stage.mkdir()
        base_payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "install",
            "root": str(self.root),
            "files": {"host_daemon.py": "0" * 64},
            "staged_dir": str(outside_stage),
            "xml": "",
        }
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(base_payload)
        self.assertEqual(ctx.exception.code, "bad_payload")
        self.assertFalse(hi.runtime_dir(self.root).exists())

        bad_name = dict(base_payload, staged_dir=str(self.root), files={"../evil.py": "0" * 64})
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(bad_name)
        self.assertEqual(ctx.exception.code, "bad_payload")

        missing_root = dict(base_payload, root=str(self.base / "no-such-root"))
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(missing_root)
        self.assertEqual(ctx.exception.code, "bad_payload")

    def test_apply_install_hardens_acl_before_register(self):
        self.install()
        self.assertEqual(self.order, ["acl", "register"])
        runtime = hi.runtime_dir(self.root)
        self.assertTrue(runtime.is_dir())

        # ACL 加固失败必须 fail-closed: 不注册最高权限任务
        second = self.base / "second"
        second.mkdir()
        self.acl_ok = False
        self.order.clear()
        self.xmls.clear()
        with self.assertRaises(hi.InstallError) as ctx:
            hi.install(str(second), source_dir=str(self.src), environ=self.env)
        self.assertEqual(ctx.exception.code, "acl_failed")
        self.assertEqual(self.xmls, [])
        self.assertFalse(hi.version_path(second).exists())

    def test_apply_uninstall_validates_purge_targets(self):
        self.install()
        payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "uninstall",
            "root": str(self.root),
            "purge": True,
            "data_dir": str(self.data),
            "purge_targets": ["../escape"],
        }
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(payload)
        self.assertEqual(ctx.exception.code, "bad_payload")

    def test_main_reports_usage_and_errors(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(hi.main([]), 2)
        self.assertIn("用法", err.getvalue())
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = hi.main([hi.ELEVATED_APPLY_FLAG, "!!!bad!!!"])
        self.assertEqual(rc, 1)
        self.assertIn("bad_payload", err.getvalue())

    def test_main_writes_error_file(self):
        self.root.mkdir(parents=True, exist_ok=True)
        error_path = self.root / "err.json"
        payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "install",
            "root": str(self.root),
            "files": {"host_daemon.py": "0" * 64},
            "staged_dir": str(self.root),
            "xml": "",
            "error_path": str(error_path),
        }
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = hi.main([hi.ELEVATED_APPLY_FLAG, hi.encode_payload(payload)])
        self.assertEqual(rc, 1)
        data = json.loads(error_path.read_text(encoding="utf-8"))
        self.assertEqual(data["code"], "copy_read_failed")


class LowLevelTest(unittest.TestCase):
    def test_task_state_mapping(self):
        exe = r"C:\Windows\System32\schtasks.exe"
        cases = {
            (0, "TaskName  CommandsHostForward"): "present",
            (1, "ERROR: The system cannot find the file specified."): "absent",
            (1, "错误: 找不到文件"): "absent",
            (1, "ERROR: Access is denied."): "unknown",
            (127, "找不到可信的 schtasks.exe"): "unknown",
        }
        for (rc, out), expected in cases.items():
            with mock.patch.object(hi, "IS_WINDOWS", True), \
                    mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                    mock.patch.object(hi, "_run_schtasks", return_value=(rc, out)):
                self.assertEqual(hi._task_state(), expected, out)
        with mock.patch.object(hi, "IS_WINDOWS", False):
            self.assertEqual(hi._task_state(), "unsupported")

    def test_start_stop_and_query_failure(self):
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_run_schtasks", return_value=(0, "")) as run:
            self.assertTrue(hi._start_task())
            self.assertTrue(hi._stop_task())
        self.assertEqual(
            [c.args[0] for c in run.call_args_list],
            [["/Run", "/TN", hi.TASK_NAME], ["/End", "/TN", hi.TASK_NAME]],
        )
        with mock.patch.object(hi, "IS_WINDOWS", False):
            self.assertFalse(hi._start_task())
            self.assertFalse(hi._stop_task())

        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_task_state", return_value="unknown"):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._require_task_state("安装")
            self.assertEqual(ctx.exception.code, "task_query_failed")

        with mock.patch.object(hi, "_wait_daemon_stopped") as wait, \
                mock.patch.object(hi, "_stop_task") as stop:
            self.assertIsNone(hi._stop_daemon_for_change(True))
            stop.assert_called_once_with()
            wait.assert_called_once_with()
        with mock.patch.object(hi, "_wait_daemon_stopped") as wait:
            with self.assertRaises(hi.InstallError) as ctx:
                hi._stop_daemon_for_change(False)
            self.assertEqual(ctx.exception.code, "daemon_running")
            self.assertFalse(wait.called)

    def test_delete_task_paths(self):
        exe = r"C:\Windows\System32\schtasks.exe"
        tail = ["/Delete", "/TN", hi.TASK_NAME, "/F"]
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_is_elevated", return_value=True), \
                mock.patch.object(hi, "_run_schtasks", return_value=(0, "")) as run:
            self.assertIsNone(hi._delete_task())
            run.assert_called_once_with(tail)
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=None), \
                mock.patch.object(hi, "_is_elevated", return_value=False), \
                mock.patch.object(hi, "_run_schtasks", return_value=(1, "denied")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._delete_task()
            self.assertEqual(ctx.exception.code, "schtasks_missing")
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_is_elevated", return_value=True), \
                mock.patch.object(hi, "_run_schtasks", return_value=(1, "denied")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._delete_task()
            self.assertEqual(ctx.exception.code, "task_delete_failed")
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_is_elevated", return_value=False), \
                mock.patch.object(hi, "_run_schtasks", return_value=(1, "denied")), \
                mock.patch.object(hi, "_run_elevated", return_value=(0, "")) as elev:
            self.assertIsNone(hi._delete_task())
            elev.assert_called_once_with([exe, *tail])
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_is_elevated", return_value=False), \
                mock.patch.object(hi, "_run_schtasks", return_value=(1, "denied")), \
                mock.patch.object(hi, "_run_elevated", return_value=(1223, "cancel")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._delete_task()
            self.assertEqual(ctx.exception.code, "uac_declined")

    def test_register_task_xml_protected_temp_file(self):
        exe = r"C:\Windows\System32\schtasks.exe"
        seen: dict = {}

        def _harden(path):
            seen["path"] = Path(path)
            seen["content_at_harden"] = Path(path).read_text(encoding="utf-16")

        def _run(args):
            path = Path(args[-2])
            seen["exists_at_schtasks"] = path.is_file()
            seen["xml"] = path.read_text(encoding="utf-16")
            return 0, ""

        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_is_elevated", return_value=True), \
                mock.patch.object(hi, "_harden_task_xml_file", side_effect=_harden), \
                mock.patch.object(hi, "_run_schtasks", side_effect=_run):
            hi._register_task_xml("<Task/>")
        # 先加固(此时内容还是空) -> 再写入 -> 再交给 schtasks
        self.assertEqual(seen["content_at_harden"], "")
        self.assertTrue(seen["exists_at_schtasks"])
        self.assertEqual(seen["xml"], "<Task/>")
        self.assertFalse(seen["path"].exists(), "任务 XML 临时文件应使用后删除")

    def test_register_task_xml_error_codes(self):
        exe = r"C:\Windows\System32\schtasks.exe"
        base_patches = [
            mock.patch.object(hi, "IS_WINDOWS", True),
            mock.patch.object(hi, "_schtasks_exe", return_value=exe),
            mock.patch.object(hi, "_harden_task_xml_file"),
        ]
        with contextlib.ExitStack() as stack:
            for patch in base_patches:
                stack.enter_context(patch)
            stack.enter_context(mock.patch.object(hi, "_is_elevated", return_value=True))
            stack.enter_context(mock.patch.object(hi, "_run_schtasks", return_value=(0, "")))
            hi._register_task_xml("<Task/>")
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_harden_task_xml_file"), \
                mock.patch.object(hi, "_is_elevated", return_value=True), \
                mock.patch.object(hi, "_run_schtasks", return_value=(1223, "")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._register_task_xml("<Task/>")
            self.assertEqual(ctx.exception.code, "uac_declined")
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_harden_task_xml_file"), \
                mock.patch.object(hi, "_is_elevated", return_value=True), \
                mock.patch.object(hi, "_run_schtasks", return_value=(124, "timeout")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._register_task_xml("<Task/>")
            self.assertEqual(ctx.exception.code, "task_register_timeout")
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_harden_task_xml_file"), \
                mock.patch.object(hi, "_is_elevated", return_value=True), \
                mock.patch.object(hi, "_run_schtasks", return_value=(1, "bad xml")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._register_task_xml("<Task/>")
            self.assertEqual(ctx.exception.code, "task_register_failed")
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_harden_task_xml_file"), \
                mock.patch.object(hi, "_is_elevated", return_value=False), \
                mock.patch.object(hi, "_run_elevated", return_value=(1223, "cancel")) as elev:
            with self.assertRaises(hi.InstallError) as ctx:
                hi._register_task_xml("<Task/>")
            self.assertEqual(ctx.exception.code, "uac_declined")
            self.assertTrue(elev.called)

    def test_wait_child_terminates_on_timeout(self):
        class _Api:
            def __init__(self, waits, code=0):
                self.waits = list(waits)
                self.code = code
                self.terminated = []
                self.waited = []

            def wait(self, handle, ms):
                self.waited.append(ms)
                return self.waits.pop(0)

            def terminate(self, handle, code):
                self.terminated.append(code)
                return True

            def exit_code(self, handle):
                return self.code

        api = _Api([hi._WAIT_TIMEOUT, 0])
        rc, detail = hi._wait_child(object(), 0.5, api)
        self.assertEqual(rc, 124)
        self.assertEqual(api.terminated, [1])
        self.assertIn("超时", detail)

        api = _Api([0], code=7)
        self.assertEqual(hi._wait_child(object(), 0.5, api), (7, ""))

        api = _Api([0], code=None)
        rc, detail = hi._wait_child(object(), 0.5, api)
        self.assertEqual(rc, 127)
        self.assertIn("GetExitCodeProcess", detail)

    def test_harden_tree_acl_platform_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(hi, "IS_WINDOWS", False):
                hi._harden_tree_acl(Path(tmp) / "missing", hi._RUNTIME_ACL_SDDL)
            with mock.patch.object(hi, "IS_WINDOWS", True):
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._harden_tree_acl(Path(tmp) / "missing", hi._RUNTIME_ACL_SDDL)
                self.assertEqual(ctx.exception.code, "acl_failed")


class CliTest(InstallFlowBase):
    def setUp(self):
        super().setUp()
        self.env_patch = mock.patch.dict(os.environ, {"COMMANDS_HOST_DATA_DIR": str(self.data)}, clear=False)
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)

    def run_capture(self, func, *args, **kwargs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = func(*args, **kwargs)
        return rc, out.getvalue()

    def test_cli_install_uninstall_status_output(self):
        rc, out = self.run_capture(cli.cmd_install, str(self.root))
        self.assertEqual(rc, 0, out)
        self.assertIn(f"install_root={self.root}", out)
        self.assertIn("runtime=updated", out)
        self.assertIn(f"version={hi.RUNTIME_VERSION}", out)
        self.assertIn(f"task={hi.TASK_NAME} registered", out)
        self.assertIn("daemon=started", out)

        self.start_calls = 0
        rc, out = self.run_capture(cli.cmd_install, str(self.root), force=False)
        self.assertEqual(rc, 0, out)
        self.assertIn("runtime=unchanged", out)
        self.assertIn(f"task={hi.TASK_NAME} unchanged", out)
        self.assertIn("daemon=running", out)
        self.assertEqual(self.start_calls, 0)

        with mock.patch.object(hi, "install", side_effect=hi.InstallError("uac_declined", "cancel")):
            rc, out = self.run_capture(cli.cmd_install, str(self.root))
        self.assertEqual(rc, 1)
        self.assertIn("[STOP] host.install", out)
        self.assertIn("uac_declined", out)

        self.running = False
        self.place_data()
        rc, out = self.run_capture(cli.cmd_uninstall, str(self.root), purge_data=False)
        self.assertEqual(rc, 0, out)
        self.assertIn("runtime=removed", out)
        self.assertIn(f"task={hi.TASK_NAME} removed", out)
        self.assertIn("data=preserved", out)
        self.assertTrue((self.data / "sessions" / "sessions.txt").is_file())

        with mock.patch.object(hi, "uninstall", side_effect=hi.InstallError("daemon_running", "busy")):
            rc, out = self.run_capture(cli.cmd_uninstall, str(self.root))
        self.assertEqual(rc, 1)
        self.assertIn("[STOP] host.uninstall", out)
        self.assertIn("daemon_running", out)

        status_resp = {
            "ok": True, "code": "ok", "status": "ok", "protocol_version": 1,
            "runtime_version": hi.RUNTIME_VERSION, "daemon_pid": 88,
            "data_dir": str(self.data), "job_max_seconds": 7200,
            "queue": {"concurrency": 1, "running": ["AAAA-BBBB"], "queued": []},
            "active_jobs": [{}], "jobs_total": 1, "sessions_active": 1,
        }
        info = {
            "install_root": str(self.root), "data_dir": str(self.data),
            "installed": True, "version": hi.RUNTIME_VERSION,
            "source_version": hi.RUNTIME_VERSION, "runtime_state": "current",
            "task_state": "present", "task_current": True, "error": None,
        }
        with mock.patch.object(cli, "_install_info", return_value=info), \
                mock.patch.object(cli, "_require_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value=status_resp):
            rc, out = self.run_capture(cli.cmd_status)
        self.assertEqual(rc, 0, out)
        self.assertIn(f"install_root={self.root}", out)
        self.assertIn(f"installed=yes version={hi.RUNTIME_VERSION}", out)
        self.assertIn("runtime=current", out)
        self.assertIn("task=present", out)
        self.assertIn("pipe=", out)
        self.assertIn("state=online", out)
        self.assertIn("daemon=online protocol=1", out)
        self.assertIn(f"runtime_version={hi.RUNTIME_VERSION}", out)
        self.assertIn("running=AAAA-BBBB", out)
        self.assertIn("concurrency=1", out)

        with mock.patch.object(cli, "_install_info", return_value=info), \
                mock.patch.object(cli, "_require_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value={
                    "ok": False, "code": "pipe_unavailable", "message": "无法连接",
                }):
            rc, out = self.run_capture(cli.cmd_status)
        self.assertEqual(rc, 1)
        self.assertIn("installed=yes", out)
        self.assertIn("state=offline", out)
        self.assertIn("[STOP] host.status", out)
        self.assertIn("host.install", out)

    def test_cli_install_start_failure_warn(self):
        self.start_result = False
        rc, out = self.run_capture(cli.cmd_install, str(self.root))
        self.assertEqual(rc, 0, out)
        self.assertIn("daemon=offline", out)
        self.assertIn("[WARN] 计划任务已就绪但立即启动失败", out)
        self.assertNotIn("计划任务解释器位于易被重建/清理的路径", out)

        # 无变更且未尝试启动时不得谎报「启动失败」(非 Windows 降级即无启动尝试)
        with mock.patch.object(hi, "IS_WINDOWS", False):
            rc, out = self.run_capture(cli.cmd_install, str(self.root))
        self.assertEqual(rc, 0, out)
        self.assertIn("daemon=offline", out)
        self.assertNotIn("立即启动失败", out)
        self.assertIn("本次未尝试启动", out)

    def test_cli_status_hints_missing_task_interpreter(self):
        info = {
            "install_root": str(self.root), "data_dir": str(self.data),
            "installed": True, "version": hi.RUNTIME_VERSION,
            "source_version": hi.RUNTIME_VERSION, "runtime_state": "current",
            "task_state": "present", "task_current": False,
            "task_command": r"C:\gone\pythonw.exe", "task_python_exists": False,
            "error": None,
        }
        with mock.patch.object(cli, "_install_info", return_value=info), \
                mock.patch.object(cli, "_require_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value={"ok": True, "code": "ok", "queue": {}}):
            rc, out = self.run_capture(cli.cmd_status)
        self.assertEqual(rc, 0, out)
        self.assertIn("解释器已不存在", out)
        self.assertIn("host.install", out)

        info["task_python_exists"] = True
        with mock.patch.object(cli, "_install_info", return_value=info), \
                mock.patch.object(cli, "_require_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value={"ok": True, "code": "ok", "queue": {}}):
            rc, out = self.run_capture(cli.cmd_status)
        self.assertIn("计划任务签名与当前安装不一致", out)

    def test_cli_install_info_fallback(self):
        with mock.patch.object(hi, "inspect_install", side_effect=RuntimeError("boom")):
            info = cli._install_info(str(self.root))
        self.assertFalse(info["installed"])
        self.assertEqual(info["runtime_state"], "unknown")
        self.assertIn("boom", info["error"])

    def test_cli_parser_install_uninstall_status(self):
        with mock.patch.object(cli, "cmd_install", return_value=0) as install_cmd:
            self.assertEqual(cli.main(["install", "--install-dir", "D:\\host", "--force"]), 0)
            install_cmd.assert_called_once_with("D:\\host", force=True)
        with mock.patch.object(cli, "cmd_uninstall", return_value=0) as uninstall_cmd:
            self.assertEqual(cli.main(["uninstall", "--purge-data"]), 0)
            uninstall_cmd.assert_called_once_with(None, purge_data=True)
        with mock.patch.object(cli, "cmd_status", return_value=0) as status_cmd:
            self.assertEqual(cli.main(["status", "--install-dir", "D:\\host"]), 0)
            status_cmd.assert_called_once_with("D:\\host")


class ServiceStatusTest(InstallFlowBase):
    def test_service_status_reports_runtime_version(self):
        repo = self.base / "repo"
        (repo / ".commands").mkdir(parents=True)
        service = hs.HostService(self.data, job_max_seconds=60)
        self.addCleanup(service.close)
        token = service.sessions.ensure_session(repo, "sess-s5")["token"]
        resp = service.handle(HostControlRequest(op="status", token=token))
        self.assertTrue(resp["ok"], resp)
        self.assertEqual(resp["runtime_version"], hi.RUNTIME_VERSION)
        self.assertEqual(resp["runtime_version"], proto.RUNTIME_VERSION)


if __name__ == "__main__":
    unittest.main()