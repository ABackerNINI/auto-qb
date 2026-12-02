# `_free_port()` 动态选座不保真 —— 并行 TOCTOU 撞段, 真绑定断言偶发红

> 摘要: 真绑定生命周期用例用 `_free_port()` 探空闲端口当候选表基底, 再连号持段(全占断言要 3 位全空/顺延断言钉精确端口)—— 「探测时空闲 ⇒ 真 bind 时被占」的 TOCTOU 窗在 `-n 8` 并行下关不掉: 另一 worker 同窗选中同段(或其子集), 断言精确端口的用例偶发判红, 单跑/复跑恒绿。计划 26-11-05-0808 实施期 T3/T5/T6/T8c 四轮全量各中一次(`tests/unit/test_hr_discovery.py` 生命周期组), 四次均单跑复绿, 零代码缺陷。
> 触发: 写真绑定用例, _free_port, 动态端口, 并行偶发红, TOCTOU, 端口被占, xdist 端口冲突, 连号候选表, 全占断言, 单跑恒绿
**Refs:** memory-bank/tasks/26-11-05-0823-backend-relocate-fastresume-finalize.md

### 动态空闲端口只保「探测那刻」空闲, 不保「真 bind 那刻」空闲

- **触发**: 写/改「真绑定 + `_free_port()` 选基底」的用例, 尤其持连号段或断言精确绑定端口的(候选表语义: 首位被占顺延次位 / 三候选全占返回 False); 排查「全量并行偶发红、单跑/复跑恒绿」的 bind 失败或 bound_port 断言红。
- **判别**: 失败点在 `bind`/`bound_port`/候选顺延断言; 端口来自 `_free_port()` 当拍探测而非模型默认; 同批并行里还有别族真绑定用例(webui bind/桩服务/hr 全占断言)。与 [fixed-port-test-collision.md](fixed-port-test-collision.md) 区分 —— 那条是**模型默认固定端口**(18788)被真实实例/其它 worker 占; 本条端口是动态选的, 红在选完之后的窗口。同文件 docstring 已写「动态空闲端口当基底」仍会中, 就是本条。
- **复发**: +1 (2026-11-20, WEBUI 列风格 S3/S6a 两轮): test_hr_discovery.py::test_runtime_discovery_bind_failure_keeps_data_endpoint 并行偶发红两次(B3 提交闸门 / B6a 首轮 test.quick), 均单跑定向复绿后复跑闸门即过 —— 全程按本条处置走(定向复跑定性, 没追假 bug), 属本坑固有碰撞面内的记账命中(立档前摘要所记 T3/T5/T6/T8c 四轮系立档前史, 不计入本编号)。
- **处置**: 排查期先单跑复跑定性 —— 恒绿即并行碰撞, 不是代码缺陷, 别顺着堆栈追假 bug; 改用例缩短窗口: 持段动作提前(先 hold 后断言)/断言放宽到「落在候选集内」/同族真绑定用例挂 xdist 串行组; 全占断言类(`test_start_all_busy_*`)碰撞面最大(3 位全要空), 复跑前确认无本机真实实例共享端口段。
