"""默认 pytest 调度守阵: 主套件 addopts 必须保留 xdist worksteal 调度(issue 26-12-21-0427)。

load 调度(未指定 --dist 时的默认)在慢 worker 上不再补货、也不窃取: 慢文件占住一个 worker 形成长尾。
2026-12-23 本机同口径全量: load 两轮 / worksteal 四轮, 中位墙钟 350s -> 286s(-18%); 以 load 轮累计
1042s 为固定工作基准(理想墙钟 145s), 距理想差距 201s -> 141s(中位), 加速比 3.0x -> 3.65x。
用例累计跨调度不可比(worksteal 下 48 条重测试与其余套件并发, 单条放大 2.2~2.8x), 不拿 sum 跨调度比。
`--maxschedchunk=1` 累计放大到 2272s、墙钟反升(357s), 不采用。
回退位 = 删 addopts 里的 `--dist=worksteal`(同时删/改本守阵); 只留 `-n 8` 即静默退回 load。

## 测试计划(每个测试函数一条)

- test_default_addopts_keep_worksteal_scheduler: pyproject `[tool.pytest.ini_options].addopts` 含 `-n 8` 且 `--dist` 唯一取 `worksteal`
"""

from __future__ import annotations

import shlex
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_default_addopts_keep_worksteal_scheduler() -> None:
    with (REPO_ROOT / "pyproject.toml").open("rb") as fh:
        addopts = tomllib.load(fh)["tool"]["pytest"]["ini_options"]["addopts"]
    tokens = shlex.split(addopts)
    n_idx = tokens.index("-n") if "-n" in tokens else -1
    assert 0 <= n_idx < len(tokens) - 1 and tokens[n_idx + 1] == "8", tokens
    dist: list[str] = []
    for i, tok in enumerate(tokens):
        if tok == "--dist":
            dist.append("--dist=" + (tokens[i + 1] if i + 1 < len(tokens) else ""))
        elif tok.startswith("--dist="):
            dist.append(tok)
    assert dist == ["--dist=worksteal"], f"默认调度必须是 worksteal(issue 26-12-21-0427): {dist!r} in {addopts!r}"
