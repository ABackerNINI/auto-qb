# 多 clone 并发机载下提交闸门假红

> 摘要: 本机多 clone 并行工作(AI 实例各占一份 clone)时,其它 clone 的测试/闸门会吃满 CPU,本 clone 的提交闸门因此变慢甚至假红——超时被杀与墙钟性能断言翻车两类,都与代码质量无关。

> 触发: 四 clone 并发, 提交闸门假红, test.quick 超时, rc=-1 进程树被杀, CPU 满载, LoadPercentage 60~100, 墙钟性能断言红, 温态 p95 超线, best-of-3 全轮超

> 判别: 失败若是 `test.quick` 超时(rc=-1 进程树被杀)或墙钟性能断言红(如 `test_traffic_qb_bucket_cache_perf.py` A4 线「温态 p95 超 600ms」,best-of-3 全轮超线且数字随负载浮动),先查 `powershell "Get-CimInstance Win32_Processor"` 的 LoadPercentage——高负载即此坑,不是代码回归;改过的代码面与失败面无交集是旁证。实测锚点(2026-11-29): 空闲 test.quick ~365s, 机载 480~729s, 闸门总耗时 606.8~733s。

> 处置: 等低负载窗口重试(配方见下);超时面已抬: ship.commit/ship.gate 600→1200、test.quick 900→1200(2026-11-29 用户授权;test.full 26-11-02 有 900→1800 同款先例 b8f7e870)。不要为过闸改性能判据或绕过闸门——判据本身在本机空闲时是稳的。
>
> 重试环配方(bash 后台): 轮询 `powershell -NoProfile -Command "(Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average"`,连续 3 次 <35% 即跑 `commands run ship.commit -- --no-push`;失败冷却 5 分钟再等下一窗口;期间不改工作树(批次边界靠基哈希锁定)。守阵: 无(环境面坑,机检守不住;判别靠 LoadPercentage 人工核对)。复发: 1(2026-11-29 docs-agent-docs-slim 会话,B2-b 提交连撞 3 次: 600s 截断×2 + A4 断言红×1,等窗口后过;没提前命中的原因: 早批次闸门 300~490s 一路绿,以为 600s 余量够)。
