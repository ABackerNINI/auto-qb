# cpp-core-rewrite baseline 工具与夹具

本目录属于 `cpp-core-rewrite` 的 `baseline` 片，只包含新增的测试夹具、真机测量脚本和原始结果。既有 Python 产品代码 `src/`、真机轨 `tests/real/`、生产配置与运行时数据均未修改。

## 目录索引

- `tests/golden/`：确定性黄金夹具，共 33 个文件、约 94.8 KiB；其中 `README.md` 是来源、归一化规则、覆盖表和复跑说明，`manifest.json` 记录文件哈希。
- `tools/qbt_instance.py`：白名单测试 qB 的 `status|up|down|reset` 命令；只操作 `56589/56590` 与 `real-fake` 自造种子，优雅退出复用 `tests/real/runner.py` 的 `real.down` 口径。
- `tools/golden_capture.py`：小型确定性种子集的黄金采集脚本；输出 qB 同步/文件/tracker、五个写动作、产品 API、schema5 state 分片、manifest 和覆盖矩阵。
- `tools/golden_diff.py`：逐文件字节比较两次采集目录。
- `tools/verify_golden.py`：离线校验 manifest 哈希、JSON 可解析性、必备覆盖文件和五个写动作路径；不启动 qB，可供后续 C++ 回放 CI 直接调用。
- `tools/baseline_5000.py`：Python 版 5000 合成种子真机基线脚本；默认 10 个空闲种子、5000 个满载种子，使用 `tests/real/lib/app.py` 派生配置。
- `tools/cpplib/`：上述脚本复用的 qB、产品进程、记录代理、状态摘要、归一化和引导逻辑。
- `BASELINE-5000.md`：最近一次完整 5000 种子真机基线报告，由脚本从 `results/baseline-5000/report.json` 生成。
- `results/baseline-5000/`：本地运行产物（原始结构化报告、代理请求序列、各阶段派生配置、产品日志、state 摘要和规则分片），已 gitignore、不入库，由脚本复跑重生成。

## 常用命令

以下命令均在仓库根目录执行，Python 使用 `.venv/Scripts/python.exe`。

```powershell
# 测试实例状态/启动/优雅停止/清理自造种子
.venv\Scripts\python.exe src-cpp\tools\qbt_instance.py --port 56590 status
.venv\Scripts\python.exe src-cpp\tools\qbt_instance.py --port 56590 up
.venv\Scripts\python.exe src-cpp\tools\qbt_instance.py --port 56590 reset
.venv\Scripts\python.exe src-cpp\tools\qbt_instance.py --port 56590 down

# 重新采集黄金夹具（默认清理本次 real-fake 与 cpp-golden 分类）
.venv\Scripts\python.exe src-cpp\tools\golden_capture.py

# 比较两次独立采集；第二遍可指定独立输出目录/代理端口
.venv\Scripts\python.exe src-cpp\tools\golden_diff.py `
  src-cpp\tests\golden <第二遍输出目录>

# 离线校验静态夹具（不连 qB）
.venv\Scripts\python.exe src-cpp\tools\verify_golden.py

# 完整 5000 种子真机基线；默认结束清理种子、R: 自建目录和 qB
.venv\Scripts\python.exe src-cpp\tools\baseline_5000.py

# 仅根据已有 report.json 重建 Markdown，不启动 qB/产品
.venv\Scripts\python.exe src-cpp\tools\baseline_5000.py `
  --markdown-from src-cpp\results\baseline-5000\report.json
```

## 测量边界

- 5000 个种子为 256 KiB metadata-only/no-data 合成种子，不写入约 1.25 GiB 载荷；结果反映控制面、状态存储、HTTP 序列化和规则调度，不代表真实下载/上传吞吐。
- 首轮 qB 全量同步后的首份 `/api/state` 视图不等同于 tracker 详情补全和规则任务创建完成；脚本分别记录 `ingest` 与 `tracker_fanout`。
- 产品没有暴露内部主循环 tick 耗时/漂移计数器。外部 qB 同步请求和规则写批次间隔只能作为间接观测；若满载采样窗口内只有一个完整 sync 响应，报告明确不计算同步间隔，不用配置值替代实测。
- 规则吞吐的主口径是 qB 标签计数差；产品日志、代理请求数和 state `exec_history/rule_traces` 作为不同时点的旁证。

## CI 回放边界

`tests/golden/` 是静态文件，后续 C++ 回放和 CI 只读取夹具，不启动 qB、不访问真实 tracker、不依赖 `R:` 或 `%TEMP%`。本基线片尚未新增 C++ 回放可执行程序或 CI workflow；那是后续实现/接入工作，不属于本次采集脚本与夹具交付。
