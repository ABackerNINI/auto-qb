"""进程内脚本执行接缝: 把 review 脚本的「python 解释器启动 + 脚本入口」换成进程内 main() 调用。

设计边界(计划 26-12-22-0428 review-fake / D3/D9):
- 只替换「python 子进程启动」这一层壳; 脚本内部真实 git 子进程照旧执行 —— 引文逐字校验、
  基哈希、diff 归因、rename 检出全部走生产代码 + 真 git, 行为结果一字不改;
- 保留 subprocess.CompletedProcess 形状(stdout/stderr/returncode/args), 测试断言无需改;
- 进程内调用需处理 subprocess 本来替我们做的四件事: argv/stdin 注入、stdout/stderr 捕获、
  SystemExit→returncode、cwd/env/argv/sys.path 隔离; 脚本模块每次全新 exec 且模块级代码
  在隔离生效后才跑, sys.path 原样复原, 避免跨用例状态泄漏;
- 每个用例声明式选择 in-process(默认) 还是 real 子进程(少量状态机冒烟) —— 后者走
  run_real(), 仍由 _run_script/_run_dispatch 等按 opt-in 触发, 不另起分支。

! 不适用的场景: 脚本若在 main() 里 sys.exit 之外的路径 os._exit / 起真 daemon 线程, 本项目
  review 脚本无此形态(统一 return int + 顶层 raise SystemExit(main()))。
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import _memory_git  # noqa: E402  # 内存 git 引擎(计划 26-12-22-0803): 只拦 git 子进程, 其余照旧


class _Completed:
    """subprocess.CompletedProcess 的最小同形替身(仅测试断言用到的四个字段)。"""

    def __init__(self, args: list[str], returncode: int, stdout: str, stderr: str) -> None:
        self.args = args
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def load_fresh(script: Path, name: str = "_review_script_under_test") -> ModuleType:
    """每次全新 exec 脚本模块: __file__ 指向真实脚本路径(脚本内 sys.path.insert 依赖它),
    不落 sys.modules —— 避免跨用例共享模块级可变状态(CLI 本是一次性进程)。"""
    spec = importlib.util.spec_from_file_location(name, script)
    assert spec is not None and spec.loader is not None, f"无法加载脚本 {script}"
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_inprocess(
    script: Path,
    args: list[str],
    *,
    cwd: Path | str | None = None,
    input: str | None = None,
    env: dict[str, str] | None = None,
    name: str = "_review_script_under_test",
) -> Any:
    """进程内跑脚本 main() -> CompletedProcess 同形对象。

    env 是「完整替换」语义(与 subprocess.run(env=...) 一致): 传入时临时 os.environ 全量换成它,
    调用后原样恢复。cwd 同理 chdir + finally 恢复。stdin 用 StringIO 注入(脚本对 check '-'
    调 sys.stdin.reconfigure 会 AttributeError, 其 try/except 已吞)。
    """
    out, err = io.StringIO(), io.StringIO()
    saved_argv = sys.argv
    saved_stdin = sys.stdin
    saved_cwd = os.getcwd()
    saved_env = dict(os.environ)
    saved_path = list(sys.path)  # 脚本模块级 sys.path.insert 不得跨用例累积泄漏
    rc = 0
    try:
        sys.argv = [str(script), *args]
        if input is not None:
            sys.stdin = io.StringIO(input)
        if cwd is not None:
            os.chdir(str(cwd))
        if env is not None:
            os.environ.clear()
            os.environ.update(env)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            # load_fresh 必须在 cwd/env/argv 隔离**之后**执行: 脚本模块级代码也是被测行为的一部分
            mod = load_fresh(script, name)
            # 计划 26-12-22-0803 engine: load_fresh 之后、main() 之前装内存 git 引擎。
            # 脚本 import 的 review_content / review_snapshot 等助手模块共享同一个 subprocess
            # 模块对象, 故引擎在 subprocess.run 属性上替换(只拦 argv[0]=git), 其余真调用照旧。
            # run_real 路径不经过本函数, 不安装 —— 真冒烟照旧起真 git。
            _memory_git.install()
            try:
                try:
                    result = mod.main()
                    rc = int(result) if isinstance(result, int) else 0
                except SystemExit as exc:
                    code = exc.code
                    if code is None:
                        rc = 0
                    elif isinstance(code, int):
                        rc = code
                    else:
                        print(code, file=sys.stderr)
                        rc = 1
            finally:
                _memory_git.uninstall()
    finally:
        sys.argv = saved_argv
        sys.stdin = saved_stdin
        sys.path[:] = saved_path  # 原地复原: 模块可能持有 sys.path 引用, 不能改绑新列表
        os.chdir(saved_cwd)
        os.environ.clear()
        os.environ.update(saved_env)
    return _Completed(args, rc, out.getvalue(), err.getvalue())


def run_real(
    script: Path,
    args: list[str],
    *,
    cwd: Path | str | None = None,
    input: str | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    """真 python 子进程路径(少量状态机冒烟用): 与被测脚本生产调用形态一致。"""
    return subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(cwd) if cwd is not None else None,
        input=input,
        env=env,
    )
