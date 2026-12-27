"""kb 工位场景夹具: 真实本地 git 仓库 + 真实命令引擎 + 真实 memory-bank 脚本 (计划 26-12-07-1946)。

自包含口径: 本夹具**不读安装项目自己的任何文件** —— kb 包配置与项目绑定配置都由 `fixtures/` 自带,
路径只按「本 skill 根」与「引擎兄弟目录」探测。所以这套测试随 skill 整目录搬进任何项目都能跑
(口径见 [PORTING.md](../references/PORTING.md) 单位 1/2)。

不在这里复刻任何命令行为: 每个断言都来自 `commands run <task>` 的真实子进程输出或其落盘产物。
最小挂载 = 自带的 kb 包配置 + commands 引擎 + 本 skill 的 scripts/templates/config;
其余包与文档不拷, 保持夹具小且不会触发无关闸门。
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

SKILL_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "nav_page.html")
_META_RE = re.compile(r'<meta\s+name="([^"]+)"\s+content="([^"]*)"')


def meta(path: Path, name: str) -> str | None:
    found = _META_RE.findall(path.read_text(encoding="utf-8"))
    return dict(found).get(name)


def user_skill_roots() -> list[Path]:
    """用户级 skills 目录候选。

    探测面不得窄于解析面: 引擎自己认 `.workbuddy-ai/skills` 与 `.codebuddy/skills` 两处,
    这里少探一处就会出现「占位符本可解析、夹具却报缺引擎」的假失败。
    """
    try:
        home = Path.home()
    except RuntimeError:  # 无 HOME 的容器环境: 只剩同轨兄弟目录这一条
        return []
    return [home / ".workbuddy-ai" / "skills", home / ".codebuddy" / "skills"]


def find_engine() -> Path:
    """定位 commands 引擎: 先取同轨兄弟 skill, 再落用户级; 都没有就 fail-fast。

    不静默跳过 —— 移植时最容易漏的正是「引擎没搬」, 静默跳过会把「没装引擎」伪装成「没测试」。
    """
    candidates = [SKILL_ROOT.parent / "commands" / "scripts" / "run.py"]
    candidates += [root / "commands" / "scripts" / "run.py" for root in user_skill_roots()]
    for path in candidates:
        if path.is_file():
            return path
    raise RuntimeError(
        "找不到 commands 引擎(试过: " + ", ".join(str(p) for p in candidates) +
        ") —— 场景套件需要 commands skill 同轨安装, 见 references/PORTING.md 单位 2"
    )


class Workstation:
    """一个可重复使用的本地工位: tmp_path 内 git init + 本地 identity + 首提交。"""
    def __init__(self, repo: Path, engine: Path) -> None:
        self.repo = repo
        self.mb = repo / "memory-bank"
        self.engine = engine
        # 引擎必须来自工位内的拷贝: 指向源仓库会让 `<skill-dir:memory-bank>` 解析到真实 skill,
        # 脚本再按自己的 __file__ 定位仓库根, 把测试件直接写进宿主 memory-bank(实测踩过一次)。
        assert engine.is_relative_to(repo), (f"引擎必须来自工位内的拷贝, 实得 {engine} —— 指向源仓库会让测试写进宿主 memory-bank")
        self.env = dict(os.environ)
        # 引擎用 shell 执行 `python <script>`; 把 pytest 的解释器放到 PATH 首位, 否则 Windows
        # 会落到 WindowsApps 的 python 桩, 脚本拿不到项目里的依赖。
        self.env["PATH"] = os.pathsep.join([str(Path(sys.executable).resolve().parent), self.env.get("PATH", "")])
        self.env["PYTHONIOENCODING"] = "utf-8"
        self.env["PYTHONDONTWRITEBYTECODE"] = "1"
        self.env["GIT_TERMINAL_PROMPT"] = "0"
        self._seq = 0

    def _run(self, argv: list[str], expect: int | None = 0) -> subprocess.CompletedProcess[str]:
        proc = subprocess.run(
            argv,
            cwd=str(self.repo),
            env=self.env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        if expect is not None:
            assert proc.returncode == expect, (
                f"{' '.join(argv)}\nrc={proc.returncode}\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
            )
        return proc

    def cmd(self, task_id: str, *args: str, expect: int | None = 0) -> subprocess.CompletedProcess[str]:
        """走真实命令引擎: `commands run <task_id> -- <args>`。"""
        argv = [sys.executable, str(self.engine), "run", task_id]
        if args:
            argv.append("--")
            argv.extend(args)
        return self._run(argv, expect)

    def show(self, task_id: str, expect: int | None = 0) -> subprocess.CompletedProcess[str]:
        """走真实命令引擎: `commands show <task_id>`(不执行, 只展开)。"""
        return self._run([sys.executable, str(self.engine), "show", task_id], expect)

    def git(self, *args: str, expect: int | None = 0) -> subprocess.CompletedProcess[str]:
        return self._run(["git", *args], expect)

    def touch_change(self, label: str) -> Path:
        self._seq += 1
        path = self.repo / "src" / f"p4_{label}_{self._seq}.txt"
        path.parent.mkdir(exist_ok=True)
        path.write_text(f"P4 work item {label} #{self._seq}\n", encoding="utf-8")
        return path

    def commit(self, label: str) -> str:
        self.touch_change(label)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", f"feat: P4 {label} {self._seq}")
        return self.git("rev-parse", "--short", "HEAD").stdout.strip()

    def task_paths(self, topic: str) -> list[Path]:
        return sorted((self.mb / "tasks").glob(f"*-{topic}.yaml"))

    def task_path(self, topic: str) -> Path:
        found = self.task_paths(topic)
        assert len(found) == 1, f"topic {topic!r} 应有且仅有一份 task YAML, 实得 {found}"
        return found[0]

    def task_data(self, topic: str) -> dict:
        return yaml.safe_load(self.task_path(topic).read_text(encoding="utf-8"))

    def plan_path(self, topic: str) -> Path:
        found = sorted((self.mb / "plans").glob(f"*-plan-{topic}.html"))
        assert len(found) == 1, f"topic {topic!r} 应有一份 plan, 实得 {found}"
        return found[0]

    def issue_path(self, slug: str) -> Path:
        found = [p for p in (self.mb / "issues").glob("*.html") if p.name.endswith(f"-{slug}.html")]
        assert len(found) == 1, f"slug {slug!r} 应有一份 issue, 实得 {found}"
        return found[0]

    def plan_meta(self, topic: str, name: str) -> str | None:
        return meta(self.plan_path(topic), name)

    def issue_meta(self, slug: str, name: str) -> str | None:
        return meta(self.issue_path(slug), name)

    def snapshot(self) -> tuple[dict[str, bytes], tuple[str, ...]]:
        files = {str(p.relative_to(self.mb)): p.read_bytes() for p in self.mb.rglob("*") if p.is_file()}
        dirs = tuple(sorted(str(p.relative_to(self.mb)) for p in self.mb.rglob("*") if p.is_dir()))
        return files, dirs

    def timeline(self) -> str:
        # kb.active 已无 --all / -n 逃生口(4000 字符硬上限, 每文件一行), 直接无参跑
        return self.cmd("kb.active").stdout


@pytest.fixture
def ws(tmp_path: Path) -> Workstation:
    engine = find_engine()
    repo = tmp_path / "workstation"
    (repo / ".commands" / "kb").mkdir(parents=True)
    skill = repo / ".agents" / "skills" / "memory-bank"
    # 包配置与项目绑定配置都来自 fixtures/, 不碰安装项目的 .agents/skills/memory-bank/commands.toml 与 config/project.toml
    shutil.copy2(FIXTURES / "kb-package.toml", repo / ".commands" / "kb" / "config.toml")
    shutil.copytree(engine.parent, repo / ".agents" / "skills" / "commands" / "scripts", ignore=IGNORE)
    shutil.copytree(SKILL_ROOT / "scripts", skill / "scripts", ignore=IGNORE)
    shutil.copytree(SKILL_ROOT / "templates", skill / "templates", ignore=IGNORE)
    (skill / "config").mkdir(parents=True)
    shutil.copy2(FIXTURES / "project.toml", skill / "config" / "project.toml")
    for sub in ("plans", "tasks", "issues", "active-context"):
        (repo / "memory-bank" / sub).mkdir(parents=True)
    station = Workstation(repo, repo / ".agents" / "skills" / "commands" / "scripts" / "run.py")
    station.git("init", "-q")
    station.git("config", "user.name", "P4 Workstation Test")
    station.git("config", "user.email", "p4@example.test")
    station.git("config", "commit.gpgsign", "false")
    (repo / "README.md").write_text("# P4 local workstation\n", encoding="utf-8")
    station.git("add", "-A")
    station.git("commit", "-q", "-m", "chore: init fixture")
    return station
