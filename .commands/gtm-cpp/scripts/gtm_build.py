#!/usr/bin/env python3
"""commands run gtm-cpp.build / gtm-cpp.test wrapper: 同一份构建脚本, 固定参数由 config.toml 的 args 给。

gtm-cpp.test(带 --test)经 `scripts/_test_lanes.py exec --lane gtm.unit -- <原命令>` 拿锁/整删/
设 TMPDIR/TEMP/TMP/放锁, 使 GTM C++ TempDir 落 `<base>/<slug>-<hash8>/gtm.unit/`;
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

sys.path.insert(0, str(ROOT / "tools" / "global-traffic-monitor-cpp" / "scripts"))
import build  # noqa: E402

LANE = "gtm.unit"


def _in_target_lane() -> bool:
    return lanes.inherited_lane_dir_ok(os.environ.get("TMPDIR"), LANE, repo_root=ROOT)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--test" in args and not _in_target_lane():
        return subprocess.call([
            sys.executable, str(ROOT / "scripts" / "_test_lanes.py"),
            "exec", "--lane", LANE, "--",
            sys.executable, str(Path(__file__).resolve()), *args,
        ])
    return build.main(sys.argv[1:] if argv is None else args)


if __name__ == "__main__":
    raise SystemExit(main())
