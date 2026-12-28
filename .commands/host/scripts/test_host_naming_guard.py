"""宿主转发命名回归守卫: 通用命名迁移(计划 26-12-19-2157)后防止 doubao 旧名回潮。

## 测试计划
- test_no_legacy_doubao_names_in_source   非测试源码(host_*.py / 引擎脚本目录非 test_*.py / config.toml)禁止出现 DOUBAO_HOST / doubao-host / DoubaoHost; 注释里的 DoubaoWork/MCP_VM_CONVERSATION_ID 来源说明白名单放行
- test_marker_prefix_constants_match      host_protocol.HOST_MARKER_PREFIX 与host_runner.HOST_MARKER_PREFIX 同值, 且为 COMMANDS_HOST_
- test_session_env_constants_match        host_session.SESSION_ID_ENVS 与host_runner.HOST_SESSION_ENVS 同值
- test_session_env_candidates_pinned      会话候选环境变量与优先级钉死: MCP_VM_CONVERSATION_ID 首选, CODEBUDDY_SESSION_ID 次之, 空值跳过, 全缺失返回空串
- test_derived_constants_pinned           派生常量一致: INSTALL_DIR_ENV/DATA_DIR_ENV/两个 marker key 等于 COMMANDS_HOST_ 派生字面量; 提权 XML 临时前缀与新锁名钉死; 三处 HOST_LOG_HINT 同值且指向 commands-host
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
_ROOT = _SCRIPTS_DIR.parents[2]
_ENGINE_SCRIPTS_DIR = _ROOT / ".agents" / "skills" / "commands" / "scripts"

for _p in (str(_SCRIPTS_DIR), str(_ENGINE_SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import host_cli  # noqa: E402
import host_executor  # noqa: E402
import host_install  # noqa: E402
import host_protocol  # noqa: E402
import host_session  # noqa: E402
import host_state  # noqa: E402
import host_runner  # noqa: E402
import conftest as host_conftest  # noqa: E402

FORBIDDEN = ("DOUBAO_HOST", "doubao-host", "DoubaoHost")
WHITELIST_MARKERS = ("DoubaoWork", "MCP_VM_CONVERSATION_ID", "CODEBUDDY_SESSION_ID", "豆包")


def _source_files():
    files = sorted(_SCRIPTS_DIR.glob("host_*.py"))
    files.extend(
        p for p in sorted(_ENGINE_SCRIPTS_DIR.glob("*.py")) if not p.name.startswith("test_")
    )
    files.append(_ROOT / ".commands" / "host" / "config.toml")
    return [p for p in files if p.is_file()]


class HostNamingGuardTest(unittest.TestCase):
    def test_no_legacy_doubao_names_in_source(self):
        offenders = []
        for path in _source_files():
            lines = path.read_text(encoding="utf-8").splitlines()
            for lineno, raw in enumerate(lines, start=1):
                code, _, comment = raw.partition("#")
                for token in FORBIDDEN:
                    if token in code:
                        offenders.append(f"{path.name}:{lineno}: 代码含 {token!r}: {raw.strip()}")
                if comment and not any(w in comment for w in WHITELIST_MARKERS):
                    for token in FORBIDDEN:
                        if token in comment:
                            offenders.append(f"{path.name}:{lineno}: 注释含 {token!r}: {raw.strip()}")
        self.assertEqual(offenders, [])

    def test_marker_prefix_constants_match(self):
        self.assertEqual(host_protocol.HOST_MARKER_PREFIX, host_runner.HOST_MARKER_PREFIX)
        self.assertEqual(host_protocol.HOST_MARKER_PREFIX, "COMMANDS_HOST_")

    def test_session_env_constants_match(self):
        self.assertEqual(host_session.SESSION_ID_ENVS, host_runner.HOST_SESSION_ENVS)

    def test_derived_constants_pinned(self):
        prefix = host_protocol.HOST_MARKER_PREFIX
        self.assertEqual(host_install.INSTALL_DIR_ENV, "COMMANDS_HOST_INSTALL_DIR")
        self.assertEqual(host_state.DATA_DIR_ENV, "COMMANDS_HOST_DATA_DIR")
        self.assertEqual(host_executor.JOB_MARKER_KEY, "COMMANDS_HOST_JOB")
        self.assertEqual(host_executor.SESSION_MARKER_KEY, "COMMANDS_HOST_SESSION")
        self.assertEqual(host_executor.JOB_MARKER_KEY, prefix + "JOB")
        self.assertEqual(host_executor.SESSION_MARKER_KEY, prefix + "SESSION")
        # 提权 XML 临时文件前缀与真管道串行锁名同为新命名集, 防回退旧名
        self.assertEqual(host_install.TASK_XML_TMP_PREFIX, "commands-host-task-")
        self.assertEqual(
            host_conftest.REAL_PIPE_SERIAL_LOCK_NAME,
            "commands-host-real-pipe.serial.lock",
        )
        # 三处 HOST_LOG_HINT 副本同值且指向新数据目录
        self.assertEqual(host_protocol.HOST_LOG_HINT, host_runner.HOST_LOG_HINT)
        self.assertEqual(host_protocol.HOST_LOG_HINT, host_cli.HOST_LOG_HINT)
        self.assertIn("commands-host", host_protocol.HOST_LOG_HINT)

    def test_session_env_candidates_pinned(self):
        self.assertEqual(
            host_session.SESSION_ID_ENVS,
            ("MCP_VM_CONVERSATION_ID", "CODEBUDDY_SESSION_ID"),
        )
        # 优先级: 首选非空即返回; 首选空/空白跳过取次选; 全缺失返回空串
        self.assertEqual(
            host_session.current_session_id(
                {"MCP_VM_CONVERSATION_ID": "conv-a", "CODEBUDDY_SESSION_ID": "wb-b"}
            ),
            "conv-a",
        )
        self.assertEqual(
            host_session.current_session_id({"CODEBUDDY_SESSION_ID": "wb-b"}),
            "wb-b",
        )
        self.assertEqual(
            host_session.current_session_id(
                {"MCP_VM_CONVERSATION_ID": "  ", "CODEBUDDY_SESSION_ID": "wb-b"}
            ),
            "wb-b",
        )
        self.assertEqual(host_session.current_session_id({}), "")
