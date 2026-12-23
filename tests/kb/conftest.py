"""真仓守阵桶 tests/kb 的 D8/D9 真仓只读守阵(计划 26-12-19-0719 / 26-12-24-0053 repo-buckets)。

自 tests/unit/conftest.py:454-542 整段迁入, 层级不变(ROOT/parents[2] 仍指向本仓根);
公共 autouse 守卫(sidefx_recorder / gtm_spike_isolation 等)已上提至 tests/conftest.py(全 tests 根生效),
unit 专属夹具(web_env 等)留在 tests/unit/conftest.py。
"""
import functools
import os
import sys
from pathlib import Path

import pytest

# ---- D8/D9 真仓只读守阵 (计划 26-12-19-0719): 本进程不得写真仓 memory-bank/pitfalls/_data ----
# 两道, 判据实现单点在 kb_test_support:
#   (1) 写入口绊线 —— conftest 加载即装, 覆盖 import / collection / 全部用例, 进程级不卸载:
#      pitfall_index.ensure_index 与 pitfall_find.log_miss 的落点解析到真仓 _data 之下时当场报错,
#      错误里带 PYTEST_CURRENT_TEST(按用例归因)。只判「本进程写没写」, 不受并行会话的生产 kb.find 影响。
#   (2) 快照层 —— 会话级 autouse 夹具收尾比对; 跑前快照在本块(conftest 加载时)取, 早于任何测试模块
#      import; 兜绊线管不到的写穿(子进程、绕开写入口直接写文件), 生产合法差异(db / _misses.jsonl
#      纯追加)只告警。
# 此前只有快照层、且跑前快照取在首个用例 setup 时: 窗口既漏 import/collection 期, 又会把并行会话的
# 一次零命中 kb.find 判成「被测试写穿」(假红且无归因)。
_MB_SKILL_SCRIPTS = Path(__file__).resolve().parents[2] / ".agents" / "skills" / "memory-bank" / "scripts"
if str(_MB_SKILL_SCRIPTS) not in sys.path:
    sys.path.append(str(_MB_SKILL_SCRIPTS))

import pitfall_find as _pf  # noqa: E402
import pitfall_index as _pi  # noqa: E402
from kb_test_support import (  # noqa: E402
    PITFALL_DATA,
    assert_real_data_unchanged,
    real_data_snapshot,
    real_miss_log_bytes,
)


def _install_real_pitfall_data_tripwire() -> None:
    """守阵(1): 包住两个写入口(不是解析点 —— 只解析不写的调用不触发), 落点在真仓 _data 之下即报错。"""
    real_root = PITFALL_DATA.resolve()

    def _check(kind: str, target) -> None:
        resolved = Path(target).resolve()
        if resolved == real_root or real_root in resolved.parents:
            raise AssertionError(
                f"真仓 memory-bank/pitfalls/_data 被测试写穿: 本进程要把{kind}写到 {resolved} "
                f"(用例: {os.environ.get('PYTEST_CURRENT_TEST', 'import/collection 阶段')})。"
                " 只读用例必须把索引 db / _misses.jsonl 落点外置到 tmp "
                "(pitfall_index.ensure_index(db_path=...) 或 AQ_PITFALL_INDEX_DB, "
                "pitfall_find.resolve_misses_path 或 AQ_PITFALL_MISSES)"
            )

    real_ensure_index = _pi.ensure_index
    real_log_miss = _pf.log_miss

    @functools.wraps(real_ensure_index)
    def ensure_index(root, *, force=False, db_path=None):
        _check("索引 db ", _pi.resolve_db_path(Path(root), db_path))
        return real_ensure_index(root, force=force, db_path=db_path)

    @functools.wraps(real_log_miss)
    def log_miss(path, *args, **kwargs):
        _check("零命中落盘 ", path)
        return real_log_miss(path, *args, **kwargs)

    _pi.ensure_index = ensure_index
    _pf.log_miss = log_miss


_install_real_pitfall_data_tripwire()

# 跑前快照: conftest 加载时取(早于本目录全部测试模块 import / collection), 会话收尾比对
_REAL_PITFALL_DATA_AT_START = real_data_snapshot()
_REAL_MISS_LOG_AT_START = real_miss_log_bytes()


@pytest.fixture(scope="session", autouse=True)
def _real_pitfall_data_guard():
    """会话级 D8/D9 守阵(快照层): 收尾比对跑前快照, 条目/词表/目录变了或 `_misses.jsonl` 被截断改写即判红。

    新加直读真仓的模块自动受保护; 本进程经写入口的写穿由绊线 `_install_real_pitfall_data_tripwire`
    当场拦并按用例归因(见上)。
    """
    yield
    assert_real_data_unchanged(
        _REAL_PITFALL_DATA_AT_START,
        real_data_snapshot(),
        miss_log_before=_REAL_MISS_LOG_AT_START,
        data_dir=PITFALL_DATA,
    )


@pytest.fixture(autouse=True)
def no_pitfall_placement_env(monkeypatch):
    """函数级: 清掉两个 D9 外置口, 外部导出的环境变量不得重定向任何用例的 db / `_misses.jsonl` 落点。

    需要外置的用例自己 `monkeypatch.setenv` 覆盖(如 test_kb_pit_find.real_corpus, 夹具/用例体内
    后设仍生效, 且收尾复原)。名字取脚本常量, 改名时这里跟着变; 常量与对外文档化的环境变量名的
    对账钉在 test_kb_pit_find.test_conftest_d9_env_cleared_and_guard_wired。
    """
    monkeypatch.delenv(_pi.DB_ENV_VAR, raising=False)
    monkeypatch.delenv(_pf.MISSES_ENV_VAR, raising=False)
