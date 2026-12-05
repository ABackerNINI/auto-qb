# 7423 passed + 9 skipped + 1 xfailed —— S5 端点 gzip 落地后基线

> 摘要: S5 端点 gzip 落地后基线（含评审三轮修复：字节守阵自证标准库、q 边界、夹具自证带过窄）
> 基线时间: 2026-12-05 14:08

## 验收数字

```
TOTAL                                                32116  32116     0%
7423 passed, 9 skipped, 1 xfailed, 14 warnings in 315.76s (0:05:15)
```

相对上一条切片（7401 passed / 9 skipped / 1 xfailed）：passed +22（S5 gzip 端点 22 例：q 值边界、1KB 门槛、Vary/Content-Encoding/Content-Length、不反射参数、422 不压、SSE 不受影响、字节量级守阵）。测在评审三轮收敛、修复全部落地的树上。Linux 侧未重测。

**Refs:** memory-bank/tasks/26-12-05-0050-webui-state-delivery-overhaul.yaml

## 本改动面

- `src/auto_qb/webui/server/routes/state.py`：仅 `/api/state` 端点内按 `Accept-Encoding` 保守解析（显式 gzip、大小写不敏感、q 缺失=1、q 非法/越界/负值/同编码冲突拒绝、通配符不算），对 `JSONResponse` 成品字节 gzip（compresslevel=9、mtime=0），体 <1024 B 不压；`Vary: Accept-Encoding` 恒带，压缩时补 `Content-Encoding/Content-Type/Content-Length`。不挂全局中间件、不引 brotli、不碰 SSE；不退回 `jsonable_encoder`（解压后字节与直出逐字一致）；rid/view 只入 `ensure_state` 不回显（压缩侧信道前提）、422 端点前校验天然不压（D8 + 计划 line 185 前提）。
- 守阵 `tests/unit/test_web_state_gzip.py`（新增 22 例）：S0 夹具 seed_delta 32 行大载荷定版 compact=81134/gzip=18972、裸 ASGI 响应字节锁 [18500,20500]（夹具自证与响应守阵共用同区间，避免 zlib 版本漂移先假红），登记入 `_tmp_bootstrap.py`。
- 评审：分面（正确性 + 安全 + 测试缺口）三轮收敛至零 actionable，计数取 `review.findings.counts`（全轮累计口径见本批提交信息的 `Review:` trailer）。变异验证删压缩、改 compresslevel=1、放宽 q 下界、last-wins 冲突四类均转红后还原，src/ SHA 一致零残留。
