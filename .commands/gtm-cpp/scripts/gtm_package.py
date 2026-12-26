#!/usr/bin/env python3
"""commands run gtm-cpp.package wrapper: release 构建 + 刷新 bin/win-x64 + 核对。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools" / "global-traffic-monitor-cpp" / "scripts"))
import package  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(package.main(sys.argv[1:]))
