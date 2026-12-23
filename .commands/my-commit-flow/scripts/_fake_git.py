"""测试用 git 接缝替身: 按命令形状给脚本化响应的调用记录器(不模拟 git 状态机)。

设计边界(计划 26-12-22-0428 D3/D9):
- 只替换 `git` / `git_run` / `run_git` 等模块级接缝, 生产逻辑(run_sync / commit.main /
  _resolve_rebase / _resolve_behind_overlap 等)原样执行;
- 每个用例声明自己关心的命令响应 + 断言输出与副作用, 不造"假仓库状态机"来替代生产判定;
- 写状态的拒绝 / 回滚 / 远端前移等状态机行为另留真 git 冒烟守阵, 不由本替身覆盖。
"""

from __future__ import annotations

from typing import Callable


class FakeProc:
    """subprocess.CompletedProcess 的最小替身(带 run_git 用的 attempts_used)。"""

    def __init__(self, stdout: str = "", stderr: str = "", returncode: int = 0) -> None:
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode
        self.attempts_used = 1


Response = FakeProc | str | Callable[[tuple[str, ...]], FakeProc | str]


class ScriptedGit:
    """按命令前缀返回脚本化响应的 git 接缝。

    `responses` 键为「命令形状」(字符串按空格切或元组), 匹配时取**最长前缀**;
    值为 FakeProc / 字符串(stdout) /  callable(argv) -> FakeProc|str。
    未命中的命令走 `_default`: 回答 rev-parse 与空 stdout, 其余 rc=0。
    `calls` 记录每次接缝调用(去掉开头 `git` 的 argv 元组), 供断言调用策略。
    """

    def __init__(
        self,
        head: str = "1" * 40,
        responses: dict[str | tuple[str, ...], Response] | None = None,
        *,
        root: str = ".",
        staged: list[str] | tuple[str, ...] = (),
        unstaged: list[str] | tuple[str, ...] = (),
    ) -> None:
        self.head = head
        self.root = root
        self.staged = list(staged)
        self.unstaged = list(unstaged)
        self.calls: list[tuple[str, ...]] = []
        self.responses: list[tuple[tuple[str, ...], Response]] = []
        for key, value in (responses or {}).items():
            parts = tuple(key.split()) if isinstance(key, str) else tuple(key)
            self.responses.append((parts, value))
        self.responses.sort(key=lambda item: len(item[0]), reverse=True)

    def _default(self, argv: tuple[str, ...]) -> FakeProc:
        if argv[:2] == ("rev-parse", "HEAD"):
            return FakeProc(self.head + "\n")
        if argv[:2] == ("rev-parse", "--is-inside-work-tree"):
            return FakeProc("true\n")
        if argv[:2] == ("rev-parse", "--show-toplevel"):
            return FakeProc(self.root + "\n")
        if argv[:2] == ("config", "--local"):
            return FakeProc("")
        return FakeProc()

    def respond(self, args) -> FakeProc:
        argv = list(args)
        if argv and argv[0] == "git":
            argv = argv[1:]
        # 剥掉 `-c key=value` 全局选项再匹配命令形状
        shape = argv
        while len(shape) >= 3 and shape[0] == "-c":
            shape = shape[2:]
        tup = tuple(shape)
        self.calls.append(tup)
        if tup[:2] == ("reset", "--hard") and len(tup) >= 3:
            self.head = tup[2]  # 回滚把假 HEAD 退回目标 sha, 与真 git reset --hard 同契约
        for key, value in self.responses:
            if tup[:len(key)] == key:
                result = value(tup) if callable(value) else value
                if isinstance(result, FakeProc):
                    return result
                text = str(result)
                if text.startswith("@HEAD:"):  # 声明式改写假 HEAD(快进 / rebase 落地 / amend)
                    self.head = text[6:]
                    return FakeProc()
                return FakeProc(text)
        return self._default(tup)

    def git(self, *args: str, check: bool = True, attempts: int = 1) -> str:
        # 默认与生产接缝 _pipeline.git(check=True) 对齐: 省略 check 的非零返回必须抛错,
        # 需要静默的生产调用点本来就显式传了 check=False, 替身不得替它吞失败。
        proc = self.respond(["git", *args])
        if check and proc.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)} 失败: {proc.stderr.strip()}")
        return proc.stdout.rstrip("\n")

    def git_run(self, *args: str, attempts: int = 1) -> FakeProc:
        return self.respond(["git", *args])

    def run_git(self, args, env=None, **kwargs) -> FakeProc:
        return self.respond(args)

    def changed_files(self, with_safety: bool = False) -> tuple[list[str], list[str]]:
        return list(self.staged), list(self.unstaged)

    def install(self, monkeypatch, mod, *, silent: bool = True) -> "ScriptedGit":
        """把接缝钉到模块命名空间; silent=True 时静默备份 / 自愈也不做子进程。"""
        monkeypatch.setattr(mod, "git", self.git)
        monkeypatch.setattr(mod, "git_run", self.git_run)
        if hasattr(mod, "run_git"):
            monkeypatch.setattr(mod, "run_git", self.run_git)
        monkeypatch.setattr(mod, "changed_files", self.changed_files)
        if silent:
            if hasattr(mod, "_silent_backup"):
                monkeypatch.setattr(mod, "_silent_backup", lambda *a, **k: None)
            if hasattr(mod, "_silent_venv_heal"):
                monkeypatch.setattr(mod, "_silent_venv_heal", lambda *a, **k: None)
            if hasattr(mod, "_silent_disk_dedup"):
                monkeypatch.setattr(mod, "_silent_disk_dedup", lambda *a, **k: False)
        return self

    @staticmethod
    def _tokens(prefix: tuple[str, ...]) -> tuple[str, ...]:
        out: list[str] = []
        for item in prefix:
            out.extend(item.split())
        return tuple(out)

    def has(self, *prefix: str) -> bool:
        need = self._tokens(prefix)
        return any(call[:len(need)] == need for call in self.calls)

    def count(self, *prefix: str) -> int:
        need = self._tokens(prefix)
        return sum(1 for call in self.calls if call[:len(need)] == need)
