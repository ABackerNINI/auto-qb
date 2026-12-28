"""test_locking 测试计划: 单实例锁 (基于 filelock + 伴生 meta)

## 测试计划 (每个测试函数一条)
- test_lock_acquire_release_basic: 锁文件创建/释放, 伴生 meta 产生/消失 (锁文件删除随平台: Windows 删, POSIX 残留)
- test_lock_contention_raises_with_holder_info: 第二次获取抛 SingleInstanceLockError, 消息含 PID/时间/路径
- test_lock_skipped_when_no_lock_flag: QbManager no_lock=True 不创建锁文件 (导出模式)
- test_lock_file_path_derives_from_state_file: state_file 去掉扩展名, 锁文件为 `<base>.lock`
- test_single_instance_lock_release_idempotent_and_cm: 未持锁 release 幂等 / with 协议 / 重复 release
- test_single_instance_lock_release_failure_paths: filelock 释放炸与 meta 删不掉都静默
- test_single_instance_lock_meta_write_failure: meta 写失败不阻塞持锁
- test_release_file_lock_none_and_failure_logger: 释放单点 —— None 锁静默返回; 释放炸且带 logger 时留 DEBUG(不外抛)
"""
import os
import re

import pytest

from auto_qb.config import ConfigError
from auto_qb.infra.errors import AutoQbError
from auto_qb.infra.locking import SingleInstanceLock, SingleInstanceLockError
from helpers import FakeConfig, capture_logs, make_manager


def test_lock_acquire_release_basic(tmp_path):
    """锁文件创建/释放, 伴生 meta 产生/消失

    注: filelock 底层行为随平台不同 — Windows(msvcrt) 释放时删除锁文件,
    POSIX(flock) 不删除锁文件(这是 flock 的标准语义, 删除锁文件反而不安全)。
    因此仅伴生 meta 无条件删除; 锁文件残留与否按平台断言。
    """
    state_file = str(tmp_path / "state.json")
    lock = SingleInstanceLock(state_file)
    lock.acquire()
    assert os.path.exists(lock.lock_path), "acquire 后锁文件应存在"
    assert os.path.exists(lock.meta_path), "acquire 后伴生 meta 应存在"
    lock.release()
    # 伴生 meta 无条件删除 (本程序负责清理)
    assert not os.path.exists(lock.meta_path), "release 后伴生 meta 应消失"
    # 锁文件: Windows(msvcrt) 由 filelock 释放时删除, POSIX(flock) 残留是正常行为
    if os.name == "nt":
        assert not os.path.exists(lock.lock_path), "release 后锁文件应消失"


def test_lock_contention_raises_with_holder_info(tmp_path):
    """第二次获取抛 SingleInstanceLockError, 消息含持有者 PID/时间/路径"""
    state_file = str(tmp_path / "state.json")
    lock1 = SingleInstanceLock(state_file)
    lock1.acquire()  # meta 在 acquire 内同步写完(with open 落盘)才返回, 无竞态窗
    try:
        lock2 = SingleInstanceLock(state_file)
        with pytest.raises(SingleInstanceLockError) as excinfo:
            lock2.acquire()
        msg = str(excinfo.value)
        # 错误为 ConfigError 子类, 走 CLI 单点捕获 (退出码 1)
        assert isinstance(excinfo.value, AutoQbError)
        assert "另一实例已持有锁" in msg
        # 含持有者信息
        assert "PID" in msg
        assert str(os.getpid()) in msg
        assert state_file.replace(".json", ".lock") in msg
    finally:
        lock1.release()


def test_lock_skipped_when_no_lock_flag(tmp_path):
    """QbManager no_lock=True 不创建锁文件 (导出模式)"""
    cfg = FakeConfig()
    cfg.state_file = str(tmp_path / "state.json")
    lock_path = str(tmp_path / "state.lock")
    assert not os.path.exists(lock_path)
    mgr = make_manager(cfg=cfg)
    try:
        assert not os.path.exists(lock_path), "no_lock=True 不应创建锁文件"
        assert mgr._lock is None
    finally:
        if mgr._lock is not None:
            mgr._lock.release()


def test_lock_file_path_derives_from_state_file(tmp_path):
    """state_file 去掉扩展名, 锁文件为 `<base>.lock` (避免与 state 文件同名冲突)"""
    # .json -> .lock
    lock1 = SingleInstanceLock(str(tmp_path / "state.json"))
    assert lock1.lock_path.endswith("state.lock")
    assert lock1.lock_path != str(tmp_path / "state.json.lock")
    # 无扩展名也加 .lock
    lock2 = SingleInstanceLock(str(tmp_path / "state"))
    assert lock2.lock_path.endswith("state.lock")
    # 父目录含点(如 lane 目录 pytest.full/ 下的 state.json): 扩展名只能在文件名里找
    dotted_parent = tmp_path / "pytest.full"
    dotted_parent.mkdir()
    lock3 = SingleInstanceLock(str(dotted_parent / "state"))
    assert lock3.lock_path == str(dotted_parent / "state.lock")
    lock4 = SingleInstanceLock(str(dotted_parent / "state.json"))
    assert lock4.lock_path == str(dotted_parent / "state.lock")
    # 多点: foo.bar.json -> foo.bar.lock
    lock3 = SingleInstanceLock(str(tmp_path / "foo.bar.json"))
    assert lock3.lock_path.endswith("foo.bar.lock")


def test_single_instance_lock_release_idempotent_and_cm(tmp_path):
    """锁: 未持锁 release 幂等 / with 协议进入即持锁退出即释放 / 重复 release 不炸"""
    state = str(tmp_path / "state.json")
    lock = SingleInstanceLock(state)
    lock.release()  # 未持锁: 直接清理 meta(不存在 -> FileNotFoundError -> pass)
    with SingleInstanceLock(state) as lk:
        assert lk._held is True
    assert lk._held is False
    lk.release()  # 第二次: 幂等
    import pathlib

    assert not pathlib.Path(lk.meta_path).exists()


def test_single_instance_lock_release_failure_paths(tmp_path, monkeypatch):
    """释放失败静默(filelock 释放炸 / meta 删不掉): 不因收尾失败影响主流程"""
    from auto_qb.infra import locking

    state = str(tmp_path / "state.json")
    lock = SingleInstanceLock(state)
    lock.acquire()
    monkeypatch.setattr(lock._lock, "release", lambda: (_ for _ in ()).throw(RuntimeError("句柄已坏")))
    monkeypatch.setattr(locking.os, "remove", lambda p: (_ for _ in ()).throw(PermissionError(5, "拒绝")))
    lock.release()
    assert lock._held is False
    monkeypatch.undo()


def test_single_instance_lock_meta_write_failure(tmp_path, monkeypatch):
    """meta 写失败不阻塞持锁(锁是主防线, meta 仅辅助报错)"""
    lock = SingleInstanceLock(str(tmp_path / "state.json"))
    lock.meta_path = str(tmp_path / "no-such-dir" / "meta.json")
    lock._write_meta()  # OSError -> debug, 不外抛


def test_release_file_lock_none_and_failure_logger():
    """释放单点(issue 26-10-11-0240): None 锁直接返回; 释放炸且带 logger 时留 DEBUG 不外抛

    单点收口的是「filelock 句柄清理随平台/版本行为不一」的差异, 两处易漏:
    None(未持锁/已释放)不得 AttributeError; 释放失败带 logger 时留一条 debug 供排障
    —— 释放失败不影响主流程正确性, 故绝不能上抛。
    """
    import logging

    from auto_qb.infra.locking import release_file_lock

    release_file_lock(None)  # 未持锁: 静默返回

    class _Boom:
        def release(self):
            raise RuntimeError("句柄已坏")

    # 采集走统一 helper(kb.pit show log-capture): 手写局部捕获器必须给 logger
    # 显式 setLevel —— root 默认 WARNING 时 debug() 在 logger 层就被拦, 自建 handler 恒空,
    # 单跑/净树必挂, 全量只是靠邻居测试泄漏的 root level 才偶发绿(xdist 邻居不定 -> 间歇)。
    with capture_logs("auto_qb.test.locking") as cap:
        release_file_lock(_Boom(), logger=logging.getLogger("auto_qb.test.locking"), what="测试锁")
    assert any(r.levelno == logging.DEBUG and "释放测试锁失败" in r.getMessage() for r in cap.records), cap.messages
