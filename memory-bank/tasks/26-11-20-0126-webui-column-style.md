# 26-11-20-webui-column-style — WEBUI 列风格切换(进度条样式/分档色阶/单位色组)

**Status:** Done
**Added:** 2026-11-20 01:26
**Updated:** 2026-11-22 01:26
**Summary:** WEBUI 列风格切换五维(进度条样式/进度条颜色/速度色阶/数值列色阶/单位色组)收口: S1-S6 七批落地(colstyle.v1 引擎+表头菜单+进度/速度/数值/单位四渲染面+node 电池/静态守阵/e2e 测试面), 计划 26-11-20-0009 Done; 五维默认=现状零视觉变化, 配置侧零改动, 计划外发现 2 条入池。2026-11-22 续修入池件 26-11-20-0404: 四皮肤 tone 两档经 :is() 提特异度在状态行真生效, prism member 半边同修, 静态守阵+四皮肤 e2e 回归, issue Done。
**Topics:** webui-column-style
**Refs:** memory-bank/plans/26-11-20-0009-plan-webui-column-style.html, memory-bank/testing/baselines/26-11-22-1136-tone-cascade-specificity.md, memory-bank/pitfalls/web-ui/css-specificity-vs-source-order.md

## 本篇只回答

列风格五维功能「实际做到哪了」—— 执行与验证台账。方案与取舍权威在计划(Refs, D1-D14), 本档案只引用不重写。

## 原始请求

用户提案(2026-11-19, 「WEBUI列风格切换」):

1. 进度条可选择常规进度条 / 或控制台版本的方块控制条;
2. 进度条可选择颜色跟随进度本身而不是种子状态;
3. 下载/上传速度颜色可选择根据限速设置变化颜色;
4. 剩余时间/分享率/活动时间/最近活动/可用性等颜色参考上方;
5. 文件大小/速度单位颜色可选择统一或预设几组不同颜色, 包括大小/总大小/已下载/上传/下载等所有 B/MiB[/s] 类单位。

指令: 「完善想法, grilling, 然后出一个计划」。

## 思考过程与决策

- 取证: 两轮只读子代理 —— ①种子表渲染链(四皮肤/行模型/进度条/numTone/单位单点/ui_prefs/守阵面); ②表头右键菜单机制(ctx-menus.html 手写块/openSub 钳位锚/timeFmt 写链范式/13 候选令牌四皮肤×五主题逐主题核对全齐)。
- grilling 三轮 19 问全拍板(2026-11-20, 「按推荐」收敛), 结论 D1-D14 全量在计划 §06。关键改判(相对我的推荐): 入口从设置面板改**表头右键菜单**; 色阶从单一冷→熟谱扩成 **4 预设谱目录**; 单位色组从 5 组扩到 **8 组**; 菜单项从循环切换改 **radio 子菜单+色样**; 进度/速度分档取 **20% 一档+端点特殊**(0/100 与 >100%); ETA 加 &lt;1min 特殊。
- 不变量: 五维默认=现状零变化; 零新增令牌; 展示偏好不进 config.yml(既有拍板 D3); 纯前端展示面, 免真机轨(D14); 判定纯函数单点(format.js 家族)+颜色映射走 CSS(data-cs-* 属性派生), JS 不产颜色值。

## 实现计划

计划 §04, 六期各自可收口(全部落地, 落点见子任务状态表):

- **S1** 引擎与存储: colstyle.v1 单键 + ui_prefs 登记 + state 注入 + html 五枚 data-cs-* 属性同步 + 跨标签 storage 监听(范式抄 timeFmt)。
- **S2** 表头菜单面: 根菜单尾 5 维度项(page==='torrent' 门控)+ 各自二级 flyout(radio+色样)+ openSub 钳位锚参数化 + 写链 headMenuStyle*。
- **S3** 进度条两维: 样式维纯 CSS(常规/LED 移植)+ 颜色维档位类(csb-*)×4 谱映射, 0/100 特殊, 组行同口径。
- **S4** 速度色阶(speedBand 20% 分档+over 档, 分母 speedLimitBytes)与数值列色阶(ratio/availability/ETA 语义类)。
- **S5** 单位拆分(fmtSizeParts/fmtSpeedParts≡fmt 串)+ 双 span(恒产, 零值 dash 不拆)+ 8 色组映射。
- **S6** 测试面收口(静态守阵 7 处同步+node 电池+e2e 新 spec+回归面)+ docs 回写 + 基线切片。

## 子任务状态表

| 步 | 内容 | 状态 |
|---|---|---|
| S1 | 引擎与存储(colstyle.v1/ui_prefs/state/data-cs-*/跨标签) | Done · 158384b6 |
| S2 | 表头菜单面(5 维度项+flyout+色样+openSub 参数化) | Done · e3420f00 |
| S3 | 进度条两维(样式常规/LED+颜色 20% 分档×4 谱) | Done · 2587c27a |
| S4 | 速度色阶与数值列色阶(分档/over/语义类) | Done · 94066579 |
| S5 | 单位拆分(parts 家族+双 span)与 8 色组 | Done · 725becb2 |
| S6 | 测试面收口(a4254294 电池+守阵 / 4ff09f16 e2e)+docs 回写+基线(本批) | Done · a4254294 + 4ff09f16 |

## 进度日志

### R0 · 立档 (2026-11-20)

立项轮: 双只读子代理取证(渲染链/表头菜单与令牌) + grilling 三轮 19 问拍板 D1-D14 全落定 + 计划 26-11-20-0009 入库 Open(S1-S6 待显式开工, 认领链双向已补) + 本档案立档; 本轮零代码改动、零生产触碰。

### R1 · 评审收口 (2026-11-20)

分面评审 3 轮(正确性/事实面 + 安全/测试缺口面, 串行 2 派/轮)至零 actionable: 轮 1 送检 16 全过检(review.check 引文逐字)全修(4 major: HR 伴值类事实修正与 D10 共存优先规则 / member 行模型显式纳入 D5 排除 / e2e SKINS_ALL 写死 / 模板类→CSS 新守阵; 8 minor: state.js:96、lifecycle.js:321-327、flux 143-149 行号纠错与令牌计数 13; 4 nit); 轮 2 复评 6 条 minor/nit 全修(修复句自身行号/枚举精度, 引文以修复 Edit 的逐字匹配锚等价核验); 轮 3 双面零发现, 6 项修复逐一确认成立。安全面三收口零命中(无凭据/域名/内网路径, 红线约束句在位)。计划 kb.bump 抬 R1(26-11-20-0052)。

### R2 · 实施收口 (2026-11-20)

七批流水全部落地(逐批 code-review 至 blocker 0, 发现分级处置): **S1** 158384b6 引擎与存储五落点(app.js 常量+容错读 / colstyle.js 属性同步+写入口 / state 注入+watch / lifecycle 首帧+storage 监听+回场补齐 / ui_prefs 登记), 评审 1 轮零发现; **S2** e3420f00 表头菜单五维项+flyout 色样+openSub 钳位锚 hostRef 参数化+五写链, 评审 2 轮修 1(flyout 重开残留先修 openHeadMenu 开层清链, 行为本体计划外入池); **S3** 2587c27a 进度条两维(--cs-fill 机制变量拆形态与颜色+csb-* 档位类×4 谱映射)+progBand 电池 20 断言, 评审 2 轮修 2, 入池 26-11-20-0321; **S4** 94066579 速度色阶(speedBand over 档)+数值列色阶三件(cst-* 语义类+HR 让位), 评审 4 轮修 2(含入池文案迭代), 入池 26-11-20-0404; **S5** 725becb2 单位拆分(parts 家族, 梯子下沉 _fmtLadderParts 单点)+主表 19 格双 span+8 色组, 评审 1 轮零发现, 拆分文本逐字一致经 vue 渲染对照 58 renders 实证; **S6a** a4254294 引擎 node 电池 26 检查项+模板类→CSS 配对守阵(47 used ⊆ 四皮肤 defined, 红验双向实证), 评审 2 轮修 1; **S6b** 4ff09f16 e2e colstyle.spec.mjs 24 例(引擎面+SKINS_ALL 四皮肤计算色, 现读 CSS 变量零写死色值), 评审 2 轮修 6 复评零新增, 容器 e2e 24/24。收口批(本批): docs 回写(architecture「列风格引擎」节 / conventions 机制变量与片段模板配对两纪律 / 根 README Web UI 一句) + 计划 kb.status 翻 Done(R2 记录补 §10) + 本档案翻 Done + 基线切片。

- 2026-11-20 00:14 立项轮: 双只读子代理取证(渲染链/表头菜单与令牌) + grilling 三轮 19 问拍板 D1-D14 + 计划 26-11-20-0009 入库 Open(S1-S6 待显式开工) + 档案立档; 零代码改动
- 接缝终审 2 minor(菜单字面量↔枚举配对守阵/色样修饰类入守阵)已修, nit 1(e2e 引擎面 SKINS 双皮肤口径)留痕

- 2026-11-20 23:52 R3(2026-11-20): 实施收口完成 —— 八批流水 S1-S6b+B7 全提交(158384b6/e3420f00/2587c27a/94066579/725becb2/a4254294/4ff09f16/69a42d27), 接缝终审收敛+两守阵补缝(87e54022); 档案/计划翻 Done, 基线 26-11-20-0839; 两坑档记复发(js-comment-terminator +2/free-port-toctou +1); 待用户提交指令后推送

- 2026-11-22 11:36 issue 26-11-20-0404 修复: 四皮肤 tone 规则用 :is() 举齐状态提至 (0,4,0) 后置胜出, prism member 半边同修, atlas 误判注释纠正; 静态守阵红绿双验 + e2e 四皮肤计算色过 + test.full 全绿; issue 翻 Done
