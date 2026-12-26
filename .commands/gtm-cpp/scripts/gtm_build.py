#!/usr/bin/env python3
"""commands run gtm-cpp.build / gtm-cpp.test wrapper: 同一份构建脚本, 固定参数由 config.toml 的 args 给。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools" / "global-traffic-monitor-cpp" / "scripts"))
import build  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(build.main(sys.argv[1:]))
