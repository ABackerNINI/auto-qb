#!/usr/bin/env python3
"""commands run cpp.test wrapper(计划 26-12-29-0020 D11: cpp.unit lane)。

经 `scripts/_test_lanes.py exec --lane cpp.unit -- <原命令>` 拿锁/整删/设 TMPDIR/TEMP/TMP/放锁,
使 C++ `std::filesystem::temp_directory_path()` 落 `<base>/<slug>-<hash8>/cpp.unit/`。
仅当已继承本仓本 lane 的 TMPDIR(exec 重入)时幂等直调, 不重复拿锁整删。
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
import _test_lanes as lanes  # noqa: E402

sys.path.insert(0, str(ROOT / "src-cpp" / "tools" / "build"))
import test  # noqa: E402

LANE = "cpp.unit"


def _in_target_lane() -> bool:
    return lanes.inherited_lane_dir_ok(os.environ.get("TMPDIR"), LANE, repo_root=ROOT)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if _in_target_lane():
        return test.main(args)
    return subprocess.call([
        sys.executable, str(ROOT / "scripts" / "_test_lanes.py"),
        "exec", "--lane", LANE, "--",
        sys.executable, str(Path(__file__).resolve()), *args,
    ])


if __name__ == "__main__":
    raise SystemExit(main())
