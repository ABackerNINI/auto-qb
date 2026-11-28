# 坑档 console-encoding.md 外迁: CLI 入口的同一兜底(gtm)

> 摘要: gtm CLI 被管道/服务日志捕获时中文 print 会崩的判据、复现与守阵，原句照搬自坑档主文件。
> 触发: gtm, CLI, print 中文, cp1252, UnicodeEncodeError, PYTHONIOENCODING, _utf8_stdio

## CLI 入口的同一兜底: gtm 非控制台 print 中文会崩(2026-11-03 补, 同因不另立坑档)

- **触发**: 工具的 `python -m gtm` (或 console script) 被管道 / 服务日志捕获时, 帮助与告警里的中文
  经 `print` / `argparse.print_help` / `logging StreamHandler` 写 stdout/stderr; 英文 Windows
  把 stdio 码页定成 cp1252 ⇒ `UnicodeEncodeError: 'charmap' codec can't encode characters`,
  **本该展示的告警变成进程崩溃** (实测 `python -m gtm` 帮助退出码 1、stdout 为空)。
- **判别**: 与「引擎自身的 stdout」同指纹 —— 真控制台正常, 被管道接住就崩; 本机一行复现:
  `PYTHONIOENCODING=cp1252 PYTHONUTF8=0 python -m gtm`。注意方向: 这**不是**子进程收输出
  (上面两条), 是本进程往外写。
- **处置**: CLI 入口第一行 `_utf8_stdio()`(gtm `	ools/global-traffic-monitor/src/gtm/__main__.py`): 对 `io.TextIOWrapper`
  且 `encoding` 非 utf-8 的 stdout/stderr 做 `reconfigure(encoding="utf-8", errors="replace")`。
  只换编码, 不动缓冲 / `-u` / 重定向语义; 中文都在 UTF-8 码表内, `replace` 只兜孤立代理项
  ⇒ 原文不丢; 退出码仍由业务 `return` 决定, 不因编码改变。真控制台本来就是 utf-8
  (WriteConsoleW), 天然跳过。**不要**用全局 `PYTHONUTF8` 假设, 也不要用 `try/except: pass`
  吞编码异常。
- **守阵**: `test_main_run.py` +3 —— ①cp1252 `TextIOWrapper` 重配后按 UTF-8 出整行中文;
  ②`PYTHONIOENCODING=cp1252` 子进程 `python -m gtm` 的 stdout 帮助可见且 exit 0;
  ③同环境 `endpoint` 的 stderr 中文错误行可见且 exit 1(日志前缀契约不变)。前两档修复前必红
  (实测崩在 `argparse.print_help` 的 `file.write`)。
