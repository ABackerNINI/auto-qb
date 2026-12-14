# 诊断透镜表

11 个成熟透镜, 每个回答一个「这个模块有没有病、病在哪」的问题。用法: 对目标模块逐条过, **每条都记命中/阴性/不适用**, 命中的写下证据; 每条结论都必须带「透镜 + 证据 + 出处」。

## 透镜表

| 症状(怎么看出有问题) | 透镜(成熟概念) | 怎么查(可操作判据) | 出处 |
|---|---|---|---|
| 改一条规则/一个行为要同时动好几处, 漏一处就出 bug | 变更放大 change amplification | `git log --stat` 看单次修复触碰的文件数; 问「这条规则改一次要改几处」; 数同一事实的副本数 | Ousterhout《A Philosophy of Software Design》第 2 章 |
| 读一条规则要在 3 个以上文件间来回跳, 新人说不清它到底在哪 | 认知负担 cognitive load | 挑一条核心规则, 数理解它必须读的文件数与间接层数; 数纯转发的 pass-through 层 | 同上 第 2 章 |
| 改了 A 处, B 处悄悄坏掉; 看不出两者有依赖 | 未知的未知 unknown unknowns | 找没有 import/调用关系却共享同一约定的事实: 魔法值、字符串码、schema 字段、state 键、文件命名约定 | 同上 第 2 章 |
| 文件/模块按流程阶段命名(plan / exec / lifecycle / pre / post) | 时间分解 temporal decomposition | 问「这个模块存在的理由是它在流程里的时间位置, 还是它藏着一个别人不知道的决策」; 按时间位置立的模块, 改一个行为必然横跨多文件 | 同上 第 5 章 |
| 同一判据在两个模块各写一遍, 改一处漏一处 | 信息泄漏 information leakage | grep 同一谓词、同一条件表达式、同一常量表的重复定义; 找「两边都以为自己是对的」的判据 | 同上 第 5 章 |
| 接口方法数跟实现差不多, 方法体只是转发 | 浅模块 shallow module / 穿透方法 pass-through | 数公开方法数 vs 实际干活的方法数; 找只做 delegate 的方法; 找只有一两个方法的薄包装 | 同上 第 4、7 章 |
| 说不出这个模块「对外隐藏了什么」, 但它独立成一个文件 | 信息隐藏 information hiding | 让模块回答「我的秘密是什么」; 模块应隐藏一个最可能变的决策, 答不出的没有独立存在的理由 | Parnas 1972《On the Criteria To Be Used in Decomposing Systems into Modules》 |
| 拆开看每块都不难, 合起来改就出事; 一谈降耦就想抽接口加层 | Connascence + 耦合三维 | 逐条依赖标出形式(名字<类型<含义<位置<算法<执行顺序<时序<值<身份), 乘「两处隔多远」和「要同步几处」; 再用「强度 x 距离 x 易变度」三维 triage——三者同时成立才值得拆, 稳定依赖/总是一起改/局部且封装良好就别拆 | Page-Jones《What Every Programmer Should Know About Object-Oriented Design》; Khononov《Balancing Coupling in Software Design》 |
| 想测这个模块, 必须绕过接口去戳内部 | Seam / 接口即测试面 | 能否只经公开接口驱动全部行为; 不能则接缝位置或接口形状不对 | Feathers《Working Effectively with Legacy Code》(seam); mattpocock/codebase-design(the interface is the test surface) |
| 不确定某模块是否在干活 | 删除测试 deletion test | 假设删掉它: 复杂度消失 = pass-through(该删); 复杂度搬到 N 个调用方 = 它在干活(该留/该加深) | mattpocock/codebase-design |
| 不知道先动哪里 | 热点 hotspot / 变更耦合 | 变更频次 x 复杂度(行数/圈复杂度)排序; 看哪些文件总是一起被改(temporal coupling) | Tornhill《Your Code as a Crime Scene》《Software Design X-Rays》 |

## 判定规则

- **透镜覆盖表必出。** 11 条逐条写 `命中 / 阴性 / 不适用` 加一句证据; 不能只列命中的, 否则无法判断是没病还是没查。
- **单条症状只记录, 不下病灶结论。** 至少 2 条同源症状互相印证, 才写「病灶」。
- **证据必须是仓库事实。** 文件:行、命令输出、提交数据; 不接受印象描述。说「散布在 N 处」附检索命令与结果, 并查反向映射(如 `form -> alias_kind` 与 `alias_kind -> form` 两个方向)。
- **先读代码自己的理由。** 某处现有设计被写成缺陷前, 读该函数 docstring / 设计注释 / 相关修复提交正文。代码写明了「有意如此」及理由(例如「两个不同语义: 安全决策保守 True, 识别决策精判」)的, 要么拿出反驳证据, 要么降级为「存疑」, 不许写成病灶。复发归因必须引修复提交正文, 只看标题会把「错共享的后果」写成「拆分的罪状」。
- **时间分解要按决策判, 不凭文件名。** 文件名叫 plan/exec/probe 只是线索; 逐个文件回答「它藏了哪个别人不知道的决策」, 答得出就说明它不只是时间位置, 不能整包打成时间分解。
- **提拆分/合并前先跑 connascence 三维。** 强度 x 距离 x 易变度三者同时成立才值得拆; 两个权威/两个函数各判一件事(语义不同、保守方向相反)不算信息泄漏, 判据副本才叫信息泄漏。
- **优先级**: 先修结构病(时间分解、信息泄漏、浅模块), 再谈 connascence 降级与耦合拆解; 结构病不修, 降耦只会把耦合藏到新层后面。
- **每条结论的出处写到书/作者/概念即可**, 不抄原文定义——定义 Agent 本来就知道, 抄了挤掉判断规则。
- **查不到出处的结论**, 标注「自研假设」并写清为什么现有框架覆盖不了。
