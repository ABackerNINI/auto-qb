"""test_webui_static_dom_panel_traffic 测试计划: webui 前端静态守阵: 详情面板 / 弹窗 / 浮层

## 测试计划(每个测试函数一条)
- test_frontend_qb_traffic_chart_wiring: qB 口径流量图前端接线守阵(P5a+P5b, plan 26-10-03-0946 §07; 契约适配 26-11-18-0037 阶段 3) —— enabled=false 三挂点入口不渲染不请求(全局入口按钮 v-if="qbHistEntryOn" / 抽屉流量页签与组右键菜单项 v-if="qbTrafficOn", 门在 flags.qb_traffic_enabled, /api/webui/flags 下发 fail-closed)+ uPlot 双系列 spanGaps=false 断线不连线 + 点列->_qbPointsToData 直读 node 真跑(schema=2 样本分组点列每点带 t 直读(非等距真值 t/float 组距)/显式空值点 {t, dl:null, up:null} y=null 断线/尾组最新样本 ts 恒真值/anchor={xs} 全列真值时刻/空列与 interval 非法回落; agg 段窗旧「桶值|null」定长数组兼容面保留(D4 零改动): null 槽栅格重建/前导 null 推算/S3b 月行真值落点与空槽内插) + 轮询下界常量 1500(A4, S3b §05.5)+ 三挂点作用域表与低频轮询口径(sample_interval_s 夹取全窗统一(F7/26-11-15-1104 D6 反转旧「低频轮询=桶宽」口径) + immediate 首拍立即(F8/D4) + document.hidden 跳过 + 关闭/切走 clearInterval)+ 静默续拉(loading 空态只在「尚无落袋结果」时接管正文(qbCurPending = loading + 无数据 + 无错误) + 同宿主 setData 原地快路 + 换肤先销毁再重建 + 错误态由成功落袋清除, 2026-10-04 修轮询期闪烁 / 2026-10-05 补齐空态与错误态闪烁)+ FX-29 软切换落定登记(_qbLoad 落袋 _drawerDone("traffic") 与 _drawerWaitSources 成对, 2026-10-04 修流量页签单击换行遮罩挂死)+ 三主题登记链(tpl/vendor/mixin/manifest)+ escBusy 与 Esc 退栈链同步(含退栈顺序: 历史弹层遮罩 130 先于抽屉 80, 2026-10-06 两图同开报障)+ 建图后宿主 ResizeObserver 自适应与销毁断开(便签 26-10-04-0134)+ 缺口三态文案与空态钉住(P4, plan 26-10-04-0721 §05: 0 桶状态行/缺口合并文案/图例 hint 两处/单种空态收窄为从未传输 + node 三段混排回归(显式空值点形态)); T4a(plan 26-11-18-0037)追钉: openDrawerTraffic 打开路径改首拉 + _qbStreamStart(SSE 主路径, GET 轮询骨架退役为降级态取数)/drawer_store 流量页签同改 + _stopDrawerPoll 同收流; 名义窗头部修剪纯函数 _qbTrimStaleHead node 电池(2026-11-21, 修「SSE 步进列只增尾不剪头 -> auto range 跨度变宽 -> 整列 x 向压缩 + L0 min 恒驻左端不出窗」): 陈旧头部点按 尾t-span_s 剪除(修剪线含界 t>=line 保留)/纯函数不 mutate 入参(落地面在 _qbStreamFrame 数据入口面 —— store 列与显示列恒对齐, 悬停取值零错位; 见 SSE 电池 A7)/fresh 列与 span 覆盖全列原引用返回/列尾点恒存活不剪空/span_s 非法(0/负/缺参)与旧契约 null 元素(无 t 即停)防御
- test_frontend_qb_traffic_window_persist_and_single_source: 流量图「视图选择」持久化 + 窗口档位单点(2026-10-05) —— QB_WINDOW_NAMES 十三档与后端 traffic_qb.WINDOW_NAMES 逐字一致, 为展示(模板 v-for 走 qbWindowNames)/前后切换(qbCycleWindow)/持久化校验(qbInitialWindow)三处唯一来源(任一处硬编码即与后端 400 校验漂移); 持久化粒度 = 全局单独(autoqb.ui.qbWinGlobal)/组与种子共用(autoqb.ui.qbWinShared), 键按 scope 单点分派, 初值只认合法档位且坏值回落默认, 换窗即落盘并吞写入异常; 初值函数在 qb_traffic_chart.js 且全部皮肤(_UI_ALL)的 tpl-manifest 里排在 state.js 之前(否则 state data() 调它未定义 = 启动白屏); R8 追加 state.js 数值面板接线静态钉(fx: qbInitialFx() / fxPanel 显式建字段, plan 26-11-12-1139 §05.5), 修复轮追加状态行展示值 computed 落位钉(qbFxPeriodS/qbFxBeatMs 恰 1 次定义且夹在 computed: { 与 mounted() { 之间, fx-panel.html 保持裸插值不带括号 —— 落 methods 即复现 toDisplayString 函数源码渲染 blocker)
- test_frontend_qb_fx_store_and_sanitize_battery: 数值面板持久化读路径与逐字段校验 node 电池(R8, plan 26-11-12-1139 §05.5, §09 脏值探针) —— qbInitialFx 桩 localStorage 钉四脏值场景(坏 JSON/v:0/数组根/空串)整体回落默认且键保留(全程零 removeItem) + _qbFxSanitize 逐字段: 错类型(数字字段 null/布尔/数组不得被 Number() 误收、布尔严格 ===true/false 且类型归位、合法 false 保真)/未知枚举与空串回落/clamp 边界(impact/particles [0,1]、shiftRatio [0.2,1] 双侧, 数字串"0.9"抢救)/未知键静默丢弃(旧版残留 scene/amp/tpl 清场)/合法值全字段保真 + layers 残缺(数组根/缺键)逐层补默认。无 node 静默跳过(同 _NODE_QB_TRAFFIC_PROBE 口径)
- test_frontend_qb_fx_overlay_close_registry_and_reduced_motion: 数值面板收层七处登记 + IO 兜底 + reduced-motion 红线静态守阵(R8 S0-b, plan 26-11-12-1139 §05.6/§05.7/§05.9) —— lifecycle 点空白名单与 Esc 退栈链(紧跟 drawerMenu 之后: 后开先关, 面板开着 Esc 只关面板)/dialogs_meta escBusy/closeDrawer/drawerTab/换目标收口六处在位(shortcuts _kbOverlayBusy 末尾项归 test_drawer_dock_keyboard_w2 书写序守阵) + IO 观察 .qb-chart-host 在 _qbFxListen 开面板支路建/关面板支路断(ratio===0 走 fxClose 单点, 不挂 _qbChartDestroy 防换肤误关; 七处直写 visible=false 的断开由 state.js 'fxPanel.visible' watcher 统一汇到 _qbFxListen(false)) + reduce 红线: 判定单点内联 matchMedia 不引用 AQB_FX.reduced(flux-only 三套旧皮肤 ReferenceError)/有效值单点 fxOn = enabled && !reduce/change 监听 mounted 装beforeUnmount 摘/AQB_FX_CFG._qbFxCfgSync 附加 on 且 fx+fxReduce 两 watcher 汇入/面板总开关 :checked=fxOn + :disabled=fxReduce 置灰与说明行/有效值 on 不进持久化形状(QB_FX_DEFAULTS 无 on 键) + S4-a 轮追加 section 5(§05.9 第 6 项/第 9 项的电池级等价): openFxPanel 经 overlay_fit 单点钳位 + 图宿主右缘钳位(右缘 >=8px)/重开复位 alt/Alt 看穿三路(keydown+keyup 同处理器按 e.altKey 写态 + 面板不可见早退 + blur 失焦复位)/四皮肤 .fx-panel CSS 成对(fixed 本体/max-height 兜底/fx-alt/120ms 仅 opacity/reduce 零动画)/D20 渗色禁令(fx CSS 段剥注释零 --today-up/--today-down)
- test_frontend_qb_beat_kernel_battery: 节拍内核 S1 电池 + 接缝静态钉(plan 26-11-12-1139 §03 节奏模型/L0/L1, §06 S1 行; 尾锚显式视口换代 26-11-22-0858) —— node 电池双发(new Function 取出口径): 节奏公式四组(multiplier 1/2/8 与 600s 长窗 -> beat 600/夹顶 1000, 下限 320 与非法 period 防御) + 每拍时间线(impact 0.12/shift=shiftRatio×beat 防御夹取/converge [0,0.6](t=0 起步; impact 窗 shown 已移动 + ease 越界夹取 + I4 单调无 overshoot 全域扫 + 装饰帧保障零 Δ 兜底)/tail=min(period-beat,2000) 封顶非常驻, animEnd<=beat<=1000 全域扫 = I1) + easeOut 三次多项式单调无 overshoot(D9) + 0.75px 最小可见位移规则(短窗播平移/长窗瞬时/0.75 边界/量不到宽瞬时) + L1 双轨独立(上传 Δ=0 恒 Lv.1 下限(F1) + 下载 Lv.3/Δ 分档端点归属 0.005/0.05/0.30/真 0 与缺口轨恒静默/缺参向后兼容/复活轨直落真值/分母可视下限防爆炸/0->0 守卫) + 以显示值接续不回跳(I3) + 锚视口纯函数面 _qbAnchorJudge(J1-J10: 单调锚 anchor=max(st.anchor,tail) 旧窗响应晚到不回拖/组距标称与名义窗长变化 rewin/±2 组距滚动域恰边界 slide 保持/位移上界不含/J8 首拍锚起步/J9-J10 meta 缺席防御)+ _qbAnimAnchorAt(L1-L4: 在途锚现值单点 帧循环与打断续滑共用/clock=0=anchorFrom/clock>=shiftMs 钳 anchorTo/末帧 ulp 吸附/easeOut 特征值 0.875/零 mutate)+ _qbRetainHistory(L5-L7: t<新列头恰等不并入 与 keepLine 含界对称/keepLine 外弃/引用共享/防御空列与新头无 t)+ _qbTrimStaleHead 余量线(L8-L9c: 保留窗 span+margin=2 组距/尾点无 t 不剪/keepS 非法不剪/锚=视口锚优先 领先尾按锚修剪列仍覆盖视口左缘 无锚回落尾/摘要窗内桶数 余量列不计 缺 span_s/旧契约回落全列长) + 调度器面 S0-S20b(S0/S0b 桩忠实性含 redraw(false,true) 不重写 x pending —— 尾锚显式视口依赖此语义/S1-S2 平移全生命周期: 视口落滑动起点=上一收敛视口 左右缘双连续 + 逐帧锚单调不减两缘同步跨度恒名义窗 + 收敛帧 setData 后显式重申覆盖列全宽 auto + 锚记账落位/S3 打断接续 L1 值面与锚续滑面/S4 隐藏暂停恢复/S5 reduce 显式视口一次落笔(旧零 setScale 交 auto 随换代退役)/S6 enabled=false 不短路/S7 零变化拍 fx 在场 + 显式视口照常落笔/S7a 真 0 静默 + 显式视口照常/S7b 尾值不变滚窗平移照播尾点零改写/S8 长窗 gate 拒绝瞬时落地目标锚视口 恰一次 x+y —— 旧 auto 落地面退役 instant/长窗恒定压缩变体随补点退役消失/S9-S9c 换档瞬时(组距标称+名义窗长变化)/滚动域外(delta>2x step)/恰 2 组距边界仍平移/S10 销毁终止/S11 rescale 显式视口重申锚不动/S12-S12b 零变化连拍显式视口每拍同值落笔/S13-S13b 悬停读数面/S14 零位移打断续滑全链(在途锚直读 零回跳 —— 旧 _qbInheritedViewport 公式重建退役)/S15 真滚动打断单调锚到新尾/S16 rewin 打断瞬时落地新窗长锚视口/S17 单调锚尾回退不回拖/S18 instant 档瞬时落地目标锚视口 恒定压缩变体随补点退役消失/S19 建图拍底座 anchor=列尾真值 step=meta 组距标称 span=meta 名义窗长 + 建图初始视口播种 [锚-span,锚] 免首绘 auto 全列宽闪帧/S20b 余量列变异盲区封堵: 列含余量点 setData 的列全宽 auto 必须被收敛帧显式重申覆盖 重申行删除即红 —— 其余场景列恒真值无余量 auto 与锚视口同形拦不住/S20c 余量持峰: 余量列含真实峰值点 收敛帧 y 成对钉 终态 y == 全列钉值且动画期零泵动(y 钉行删除即红)) + 接缝静态钉 a-k(a 快路纯 setData 三列原样落袋->同帧 _qbBeatStart 补点构造/继承捕获退役/b 判定帧显式视口无条件落笔 vAnchor-j.span + y 成对钉 + 帧循环 anchor=a-_qbAnimAnchorAt(a) 单锚位守卫 + min=anchor-a.span max=anchor + y 成对 + 纯数值收敛帧先钉 y 再 redraw + yMax 全列扫描 + 收敛帧 setData+显式重申+y 成对钉+redraw(false,true)/c 右缘刻位过滤+标签逐帧现算+tick freeze 退役/d reduce 读有效值单点/e destroy 先 cancel/f beat 展示值复用单点/g BOM 纪律/h I3 反向钉/i tooltip 读数面接缝/j rescale 收口 setData 后 x 重申 + y 成对钉(y 紧跟 x, 按新 cap 全列重算 yMax, 钉 b 同款成对形态)/k 尾锚反向钉: 退役件 _qbRollJudge/_qbPadTailColumns/_qbInheritedViewport/_qbBeatVpRem/_qbPad 剥注释全文件零残留 + _qbAnchorJudge 单点消费 + st.anchor/step/span 记账 + 悬停索引直通 + yMax 全列 + anchorPrev/disp 单点 + 历史保留合并单点; 取数窗口分量钉在 wiring 电池)。无 node 静默跳过(同 _NODE_QB_TRAFFIC_PROBE 口径)

- test_frontend_qb_fx_visual_engine_battery: 视觉引擎 V + N 霓虹元素层 S2-a 电池 + 接缝静态钉(S2-a, plan 26-11-12-1139 §03 V 表/N 节/D1-D4, §06 S2 行) —— node 电池真跑(同节拍内核范式): I6 图层顺序常量逐字(geometry/neon 恒在 curve 前、anchor 在后)+ I11 N 层白名单六元素(S2-b 增 bandHalo 数值光带辉光)/黑名单八元素逐字且零交集 + V1 Lv 色表逐字(#7AD9FF/#FEFFA9/#FF6BD6; 四皮肤无 --qb-lv* 令牌已核查, 计划色值常量落 shared 层)+ 三档配色 blur 上限(neon 10/glitch 14/calm 0)+ V2 环边数映射(3/6/8)+ I9 预算常量(粒子 ≤32/每轨半套 ≤16/N 0.33×beat/粒子窗 0.55×beat/y 间距 26px/切片 ≤5/微震 3px/光点 ≤2/全宽巡回(旧末段 6 桶常量退役)) + D3 lead 仲裁(argmax 优先非缺口非静默轨/双轨静默 null/恰等取 up) + partCap(D5 模板基数 6+7×lv=13/20/27 x 密度, clamp 32 保留, 密度 ≤0 零粒子; P9 兼容 Lv.1 仍发射) + D3 三策略分配(both 对半各 ≤16 合计守恒全域扫/lead 全套从属零/merge 中点一次/未知回落 both) + D4 y 间距缩小(线性 /26 下限 0.4 不合并不取消) + N 回落 0.33×beat + 冲击环(C3 模板式: pf=t/(0.6×beat) 线性扩张 r=(4+24pf)×rScale×gapScale, alpha=0.85×(1−pf)×impact×rScale×gapScale, rScale 半套系数 both 0.5/lead 1/merge 1, pf≥1 null —— B3 环窗 0.6) + V3 粒子三阶段(爆发 ×4.5 闭式/拖尾 easeOut 减速位移步单调收缩/末态恰 dist/C8 模板式 alpha=0.78×(1−t/T)×impact 与 rot=t/260+idx 匀速单向 —— rot0/vr 退役/carryPx 随 L0 末点滑动) + 喷射清单(三/四/五边非圆点/同种子恒同/360° 全向 + 行程上限静态钳(P1, 旧左向 270° 弧 D2 退役)/尺寸 1.6-4.2 C8/行程界) + R6 撕裂切片(≤5/|offX| ≤3 x 向微震 dy0/ph 退役 —— C2/D3/长 10-80/同参数恒同) + 锚旋转周期常量 2639(C1/D6) + I9 逐元素窗常量(模板保真二轮 S2: 顶门最大窗 0.7/切片独立窗 0.25/束 fade 窗 0.7 —— 旧 0.55 单一顶门退役, 粒子 0.55/环 0.6 各自独立保留) + 伪随机确定性; 调度器 fx 面(真 mixin 方法 + 桩 uPlot 含 valToPos/bbox 全量): 判定帧 fx 生成门(cfg.on=false fx null 但 L0/L1 照常/reduce 无 anim/缺口轨 lead 单轨/双轨真 0 零装饰 —— F1 后值>0 恒 >=Lv.1)+ both/lead/merge 三策略落 fx 清单 + D4 y 间距实测缩小 + 装饰帧保障(无 shift 长窗 impact 窗零提交帧强制重绘 + y 钉 31.5 成对)+ 次区相位(收敛帧衔接/光点 ≤4 alpha 0.3×(1−qt) ≤0.3 位置在绘图区内/全宽巡回 x 跨多段非末段/1px 量化去重零空转/窗尽收尾 anim null/拍内关 tail 下一帧收尾)+ merge+缺口轨落位退 lead 末点 y(F7: specs.merge[0].y0 === yOf(lead.shown), 与底边的假中点即红 —— 评审修复2; S2-b 起切片锚带改 R6 撕裂带 ±(0.08+0.30×min(1,Δ/0.5))×H, 断言带内且清单无条件生成)+ spawn 满额清单与密度解耦(F8: 密度 0.4 仍 14/13 —— D5 基数 27, cap=partCap(lv,1), 评审修复3) + R6 撕裂带 spawn 公式逐条紧断言(F9: halfBand=(0.08+0.30×min(1,Δ/0.5))×H + strat×hash01(尾桶,slot) + 带内钳边与梳齿绘图区钳 —— 评审 minor4: 半带系数与归一分母变异即红); 绘制面 ctx 桩电池(G0-G16, 记账式 2d context 真 _qbDrawFx/_qbDrawFxAnchor; 模板保真二轮 S2: stroke 记 strokeMeta 笔画元数据/fillText 记 {s,font,alpha}): blur 预算(非零赋值恰 1 施加点/带 blur stroke = spots 数 ≤2/逐帧扫帧末 shadowBlur 恒 0/palette=calm 恒不赋非零 —— 评审修复7, 变异自证删 blur 清零行必红; 旧场景 shown=prev 光带零长 bandHalo 不参与, 完整辉光预算在 scan_band 电池)+ neon=false 白名单断言面收窄(I11 例外注记 —— D7: lvBadge 常显 fillText 恰 1 + 判定帧全高冲击闪光 rgba Lv 色lw2 恰 1 笔不挂 neon 门; 环外圈辉光/短亮段/粒子外圈仍零 Lv 直色落笔, 锚段同验)+ 密度拍内即时(0.4→15/1→31/0.1→7 —— D5 基数 27 + 每活性轨 +2 fill: C10 小菱形 + P4 判定线小菱形)+ 切片门 C2+calm 排除(非 calm 且 (glitch || lv≥2 —— neon 档 Lv.3 即画 5 条 2px 级/Lv.1 neon 零切片/拍内切 glitch 下一帧即画 2 条 1.5px 级/calm 档 Lv.3 亦零切片 —— 模板 demo:1086 isCalm() 早退同口径), 独立窗 0.25×beat; 计数按 x<绘图右缘滤除束体梳齿)+ 环旋转与外圈新式(G13: t=100 顶点逐点吻合 rot=t/300/外圈 rot+0.4 半径 9+31pf alpha 0.55(1-pf)impact, 主环 lw2/短亮段 lw3 alpha 0.55×q×impact(P2); 环心观测 G8/G11 改 t=0 对径两点 + neon=false 摘 N 层噪声, 粒子镜像 G12 改 t=130 避闪光窗; 判定线小菱形 P4: poly(xJudge,y,2.6,4,t/420) rgba(trackCol,0.35) 钉 x=L+W, 与 C10 并存)+ draw 侧 merge+缺口轨环心 = yOf(lead.shown)(x=tipX 顶点四点均值观测, 假中点即红)+ lead 加亮跨缺口重新 moveTo 不桥接([20,null,25] vs [20,22,25] 对照 —— 评审修复6) + S3 轮追加(G15 曲线辉光 A1: 拍内 t<beat 独立窗/t=800 顶门外仍画/两轨 trackCol blur 2 道计入 I9 <=5/calm blurCap=0 退化普通描边; G16 N 锚辉光 C7: 6 边/两轨各 6 顶点/alpha=0.5xqximpact/rot=t/320/tipX —— 机检归属本电池, CSS 逐字钉在锚电池) + 缺陷修补轮追加 G17 ctx transform 配平(drawGlow 返回后 save==restore 计数相等 —— _qbCanvasScale 的 save+scale 必须由函数自还; uPlot 1.6.x 渲染循环无顶层 save 兕底, pxRatio>1 泄漏 scale 逐帧叠加 = 真机全图放大错位乱跳); 静态钉: I6/I11/V1/I9 常量行逐字 + 钩子注册序 = 层序(vendor 1.6.32 源实证: 主渲染序 clearRect→drawClear→Pl.forEach[axes→series]→draw, Ci("drawAxes") 在 Dl.axes 末尾 = 网格后系列前 —— drawClear 斜纹恒最底/drawAxes fx(挂 drawClear 会被网格盖住违 I6)/draw 限速→锚)+ 背景零铺色(fx 域剥注释后 fillRect 恰 1 处且为切片 1px 级、锚/次区域零 fillRect)+ I11 黑名单(fx 域零触碰 legend/cursor/series)+ I3 反向钉(fx 域零 destroy/new uPlot/loading)+ 生效条件门(spawn 与 fx 装饰段逐帧复核 cfg.on、tail 域复核 cfg.tail)+ 收敛帧次区衔接(phase tail/fxTail/cfg.tail 门)+ 装饰帧保障行 + 次区相位分支在 _qbBeatFrame(装饰帧挂调度器循环, 无独立循环) + S4-a 轮 F1e/G9(§10 双轨探针「上传零粒子零环、下载有反馈」两面; F1 后静默面收窄为真 0/缺口轨): F1e 上轨真 0(target==0 -> level 0)时 lead=dl 真零轨不参与仲裁/act.up=false/act.dl=true/次区资格只 dl —— 与 F1d 缺口轨(live=false)互补的「live=true 但真 0」面; B3 追加 F1e2(F1 下限 spawn 消费面: 值>0 delta=0 恒 Lv.1 -> act/次区资格全开 + 装饰清单在场)与 G0(fx 主 clip 实参记账: 右缘放宽到画布右缘宽 840 + 上下缘放宽到画布上下缘(P6, [60,0,840,320]), 束体/锚段只右缘放宽 —— F5+P6)/G11(环心去钳制: P6 删旧 F5/P3 近底/近顶 clamp, 越下界 305/越上界 24.3 原样通过, 旧钳到 282/38 回潮即红)/G12(粒子底缘去镜像: 90° 单粒子 ps.y 越底 -> fill 顶点均值 = 真位, 旧折回值回潮即红); G9 绘制面计数(spawn 侧 alloc 照发 both 半套, spots 组装被 fx.act 门滤除 —— 真 0 注入态 13 vs 双活性对照 27(D5 基数), act 门删掉即翻倍) + 裁决轮追加 F1f/G10 并经评审 major 修正(calm 档零粒子: plan §04 原型 partCap 的 isCalm 口径, §10「克制档零粒子」原文补齐; 生产只采纳 calm 分量 —— 原型另有 leadLevel()<=1->0 门, Lv.1 发粒子系用户拍板维持现状/P9 未采纳; 唯一闸 = 绘制面 eff 逐帧门, spawn 恒满额清单与配色档解耦(F1f 钉, F8 同款 —— spawn 冻 palette 会让拍内切出 calm 余下冲击窗零粒子到下一拍才恢复且切片带 yCenter 漂移) + 拍内切 calm 下一帧零粒/切出恢复(G10 记账 ctx, neon 同参数 27 对照); isCalm 的 reduce 分量由 spawn 顶门 cfg.on !== true 承接) + 粒子三形态因子对齐模板(plan 26-11-26-0227 §3.2/S2): y 位移纵向压 0.7 椭圆喷雾(同帧同 ang, y 行程 = 0.7×x 行程同相 —— P9)/life = 1−t/T 线性衰减与 alpha 同源(alpha = 0.78×life×impact —— P10)+ 绘制侧 _qbFxPolyPath 半径 = size×life(旧恒定半径调用形态退役静态钉 —— P10 绘制接线)/边数 = 3+(i%3) 按清单序号轮换(伪随机分配退役, 序列漂移即红 —— P11)。无 node 静默跳过(同 _NODE_QB_TRAFFIC_PROBE 口径)
- test_frontend_qb_fx_scan_band_battery: T6 综合表现层 S2-b 电池 + 接缝静态钉(S2-b, plan 26-11-12-1139 §03 T4/T6 行/R6 节/D17-D19, §02 R5/R6/R7) —— node 电池真跑(同视觉引擎范式): R6 确定性伪随机(_qbFxHash01 同(拍,槽)恒同且恒 [0,1)/分布 45/35/20 ±0.05 —— plan §04 原型带符号 >> 版本实测 90% 落 [0,0.5) 色池失真, 生产改 Math.imul+>>> 雪崩, 分布断言守)/strat 分层采样恒 [0,1) 且第 i 条只在第 i 层内不聚集/tearRnd 三档(fixed 恒 0.5/random 连续调用不恒同/linked=hash01)/撕裂切片(2/3/5 按等级且 ≤5/长 10-80 随 Δ/alpha 线性式 (0.10+0.08×lv)×q×impact —— q/impact 由绘制侧逐帧乘, 表常量退役 C2/y 在撕裂带 ±(0.08+0.30×min(1,Δ/0.5))×H 内且钳绘图区/同参数恒同/fixed 跨拍序号同形/linked 跨拍序号异形)+ 梳齿(3/5/7 按等级/长 4-24 随 Δ/带内/fixed 等距恒长) + 回声数学(D19/R7: span=clamp(0.22×绘图宽,100,200) 且不超绘图宽/full 恢复整幅 s=w —— A2 回退, 模板 demo:1152-1158 对照档口径/100-150-200 直取; fall=pow(1−d/span,0.85) 且 d≥span 恒 0 几何硬停/单调不增; echoQ 0.18-0.45beat 匀速且 q=1 即到点) + 束包络 stops(双峰分立/贴近 <0.08 合并单峰/钳 [0.02,0.98]/NaN 退 0.5) + T5 联动单点(lvColor: grade 关恒 Lv.1, 开随等级, 非法等级退 Lv.3; beamWScale 已退役 A2 —— 六层晕恒 hw[0], 行为面 S9) + 束体指令计数(_qbDrawFxScan 记账 ctx: 逐帧扫 t=0..beat 步 30 ≤23 且 Lv.3 色散+回声双开窗恰 23/回声窗止 450ms 恰 21/色散窗止 500ms 恰 19/束 fade 窗 0.7×beat(B2 模板保真二轮 —— 550-690ms 恰 19, 700ms 起零)/palette=calm 0/layers.scan=false 0/impact=0 0; 相位 A 行程: x0 从判定线+1.2 格 easeOut 单调收敛、0.12beat(冲击窗)内抵达; 除回声外全部竖笔 x ≥ 判定线不横穿数据、回声 x ≥ 判定线−200(I9-R7 探针); 回声 1px 核 alpha ≤0.20 不变 + 9px 晕 0.34×fall(B4 模板保真二轮, 旧 0.20 晕上限退役)且 d=span 帧零回声指令而束体仍在)+ T2 光带(_qbDrawFx 记账 ctx: layers.band=true 双轨各一道渐变 stroke 于末点 x/shown=prev 零长不落笔/band=false 零渐变笔/bandHalo 仅 lead 一道 blur 描边 —— 同帧 blur stroke = 环外圈 2 + 光带 1 = 3 ≤ 5(I9 辉光预算修订 ≤5: 曲线辉光 2 预留 S3, S2 实测 3)/非零 blur 赋值点 ≤2/帧末 shadowBlur 恒清零)+ 横向线条(C2 门 glitch 下切片 5 条 2px 级且 x<右缘、束体+切片 5+23=28 合计(观测帧 t=210 = 切片窗 0.25×beat 与回声窗双开)、横向细线 5+7=12)+ 微震让位(_drawerAnimRaf 非零时切片零落笔, 归零恢复 —— §09)+ T5 grade=false 全域(描边/填充/渐变 stop/阴影色)无 Lv.3 色 + 冲击闪光白名单(S10, C4/D7: t<impactMs 判定线全高 lw2 alpha 0.75×(1−t/impactMs)×impact 恰 1 笔/窗外零笔/neon=false 仍在/calm 档亦显/impact=0 零笔 —— I9 装饰指令修订注记 +1 stroke 仅 impact 窗内, 几何面由视觉引擎电池 G13 ops 钉); 静态钉: 层开关接线点(cfg.layers.band/scan/grade 字面量 + _qbDrawFx 调用 _qbDrawFxScan 行在位)/束体绘制域(_qbDrawFxScan)剥注释后 fillRect 恰 1 处且为梳齿 1px 级、光带块零 fillRect/I3 反向钉扩 scan 域(零 destroy/new uPlot/loading)/切片微震让位门(!this._drawerAnimRaf 在切片条件内)/_qbFxLvColor(fx.lv, cfg.layers.grade === true) 恰 3 处(fx/锚/束)/束体常量行逐字(六层晕表/强度 0.78/条数表/回声八常量含 _QB_FX_ECHO_HALO_ALPHA=0.34; 束宽度感表与切片 alpha 表退役缺残留断言 —— A2/C2)。无 node 静默跳过(同 _NODE_QB_TRAFFIC_PROBE 口径)
- test_frontend_qb_fx_anchor_battery: F2 常驻菱形锚 node 电池 + 接缝静态钉(S2b, plan 26-11-14-1313 §03 F2/D2, §04 S2b 行, R3) —— DOM 常驻层真跑(桩 uPlot 域对象 + DOM 桩元素 + 假 rAF 时钟, 同节拍内核范式): ensure 幂等建(恰两枚 .qb-fx-anchor 挂 .u-wrap, 类名 up/dl 可寻址; 颜色 = tk 语义色内联 I10; 初始隐藏; 再调零操作 —— 与 _qbFxBound 同款纪律) + 同步单点位置公式(判定线 x = bbox 右缘 + 末点 y = yOf(shown) 对当前 y 轴档; 门全开复显; 同位置重同步零改写 —— 变值才写) + K RO 面等价(bbox 宽变判定线 x 立即跟随) + 门三态(enabled=false / reduce(on=false) 隐藏、翻回复显; root 拆走隐藏; 死轨该轨隐藏活性轨照显 —— I10 模板 live 门同款) + D calm 档 .qb-fx-anchor-calm 挂/摘随同步对齐(模板 isCalm 同款) + E 四处同步点行为面(判定帧=显示末点 shown/收敛帧=终值 target/zero-change 早退拍同步仍执行按新档重算/锚钩子逐帧跟提交帧且 yMax 读 anim.yMax 与画布钉档同尺 —— I4) + G 门面 _qbFxCfgSync(翻关即时隐藏/翻开复显) + 销毁清面(_qbChartDestroy 清 u._qbFxAnchors, 元件随 u.destroy 拆 root —— 换肤重建零残留); 静态钉: CSS 注入单点逐字(.u-wrap overflow:clip 把逐拍越界动画锚裁在装饰层, 不污染抽屉滚动几何/.qb-fx-anchor 本体/8px+margin 居中+2639ms linear infinite keyframes/calm border-radius:50%/prefers-reduced-motion display:none —— P2 隐藏不是静态方块) + 画布侧菱形本体移除(F2: 锚段零 ctx.fill() 本体 + N 锚辉光新式 6 边/r=(7+4q)*role*gapScale/rot=t/320/alpha=0.5*q*impact/位置 tipX + clip(F5)/lead 加亮保留) + 曲线宽/palette 联动(2.4/calm 2, _qbFxCfgSync 现写 series.width+redraw) + 曲线辉光常驻+视口裁剪(plan 26-11-26-0227 §3.1: 抽独立 _qbDrawFxCurveGlow, 无 t<beat 窗/无 tail 门, 严格绘图区 clip 不采 F5 放宽, blurCap 语义色, 缺口断段, calm 退化) + 四处同步点在位(判定帧在轨道推进后/收敛帧在 setData 后/锚钩子块首行/RO 在 setSize 后同回调) + 门面/建图/销毁接线(cfgSync 块内 sync、build 在 new uPlot 后 ensure、destroy 在 u.destroy 前清记录) + I3 反向钉扩锚 DOM 域(零 destroy/new uPlot/loading)。无 node 静默跳过(同 _NODE_QB_TRAFFIC_PROBE 口径)
- test_frontend_qb_fx_panel_wiring_battery: 面板接线 S3 电池 + 接缝静态钉(S3, plan 26-11-12-1139 §05.3/§05.4/§05.9/§06 S3 行, D21) —— node 电池双发(真 mixin 方法 + 桩 uPlot/记账 ctx, 同节拍内核范式): 预览一拍六条语义逐条真跑(1) 不动窗口: needsShift=false/dx0=0 + 预览全程零 setScale("x") + xs/u.scales.x 逐帧零变化 + 末帧 setData 交还 auto; 2) 假 Δ 贴近真实量级: 相对 Δ 恰 clamp(0.18+0.35×密度,0.10,0.50) 且方向按轨 up 减/dl 加、密度 0->0.18 Lv.2 不固定拉满 Lv.3、target 钳 [0,yMax] 零跳轴(贴轴 Δ 被轴档压制 —— 计划伪代码值域钳的生产域适配)、零流量 up 减钳 0 诚实静默、死轨不造假复活; 3) 连点重启: previewToken 递增 + anim 携带当前 token(帧循环令牌门失效旧帧) + 从当前显示值接续不回跳 + 还原点继承首拍捕获; 4) 真值抢占: 真拍 setData 整组落袋 + 判定帧取消预览/镜像清/新拍以中断显示值接续照常收敛 + 对偶(真拍主区在途预览忽略、次区相位可被接管); 5) 不写 store: 预览三方法域零 persistQbFx/localStorage(静态钉) + 末帧还原真值 + 状态机复位真值对齐 + 在途重排走 _qbPreviewRestore 假 target 不落真值面; 6) 同预算: spawn 走真拍同一条 _qbFxSpawn(cap ≤32/半套 ≤16/切片 ≤5/梳齿 ≤7) + 记账 ctx 预览帧束体 ≤23、束+切片 ≤28(glitch 双开、分域计数合成 —— _qbDrawFx 内部调 scan 同 ctx 直数会重复计束) + 有墨量防空转(峰值 ≥19) + 连点 5 次单一 fx 粒子合计 ≤32)+ ease 消费(§05.3 ease 行 + D21 例外条款: _qbFxCurve 单点 out/linear/未知回落 + _qbFxLinear 恒等夹取 + _qbFxShown 单次施加(修正 S1 帧循环预 easeOut 的双重施加, 对齐计划 §03 公式与 §04 演示) + out vs linear 收敛序列形状不同(out 前载 clock200 帧 24.07 vs 16.67) + 拍中改 ease 当前拍不换式(冻结引用不变逐帧一致) + 下一拍起用(判定帧重读) + 预览同款冻结)+ 字段贯通收口(shift=instant 下一拍 L0 不播但 L1 照常收敛 + 拍中改档不中断; shiftRatio 拍中改在途时间线不变下一拍生效; enabled 面板全链 fxCheck 写唯一字段 -> persistQbFx 真落盘 -> _qbFxCfgSync 同步 on=false -> 下一拍装饰零绘制但 L0 照滚 + enabled=false 预览空操作; tail/impact/tear/echoSpan/layers/palette/particles/dual/neon 归 S2-a/S2-b 既有电池)+ 状态行镜像(fxBeatAt 只写当前 scope 真拍/预览不写 + fxPreviewing 翻转沿 + qbFxBeatAgeText 三态: —/4.2 s 前/时钟未追上钳 0.0)+ 缺省 scope=qbCurScope; 静态钉: 预览三方法域零持久化零定时器(不自动循环 —— D21)/ease 消费单点唯一(_qbFxCurve 定义1+调用2 恰两判定帧、cfg.ease 恰 2 处、S1 预折算行退场、L0 dx 行恒 easeOut)/shift=instant 消费点在判定帧(零消费字段补齐)/预览接缝(令牌门 + _qbPreviewEnd 先于 _qbBeatConverge + 重排预览支路 + _qbBeatCancel 清镜像 + 预览收口 x 显式重申 + y 成对钉在位钉 —— B 案例列与锚视口同形的行为电池盲区)/状态行(模板 qbFxBeatAgeText + v-if fxPreviewing「· 预览中」+ state.js 三镜像字段显式建 + 1s 时钟开面板装/关面板与 beforeUnmount 双清)/双入口单状态源(总开关唯一入口 :checked=fxOn + fxCheck('enabled') 唯一写入、chart 零 fx.enabled 赋值面、contextmenu 只 openFxPanel —— D24 终态); 行为面另含评审修正轮 4 断言: 连点早退(!moving/!n)同走还原核心(假值不留痕的早退面, minor1)/连点 rAF 单飞钉(删 _qbBeatCancel 变异即红)/令牌门兜底触发同步清镜像(minor2)/ease+shift+shiftRatio 处理器全链 fxPick/fxRange->store->CFG(minor4) + S4-a 轮追加: N 块字段闭环 15 控件(§05.9 第 1 项电池级: fxPick 六下拉/fxRange 三滑杆/fxCheck 六复选含 layers.* 四键, 逐控件 -> fx 写入 + 单键 JSON 落盘(fxRange 验 @change 落盘一次) + watch 等价 -> CFG 同步 + fxPick 非法枚举回落现值不落盘)/静态钉 g(fx-panel.html 15 控件绑定串全量 —— 处理器/字段键改名 = 死控件, 行为电池直接调方法测不到模板漂移)。无 node 静默跳过(同 _NODE_QB_TRAFFIC_PROBE 口径)
- test_frontend_qb_traffic_drawer_page_guard: 流量图抽屉的页面守卫(2026-10-06 修「qB 全局流量图出现在设置页」) —— drawerVisible 两形态先挡非主内容页且状态位不随切页翻(回页连数据/窗口选择一起回来) + 轮询与建图 active 同源含 page 判据(面板不在 DOM 还拉还画 = 对空气取数) + openDrawerTraffic 先切回主内容页 + state.js drawerVisible watcher 退场销毁图/进场补拉(种子详情支路 !s 的 $nextTick _dtSync 回页变体重挂, 归 test_drawer_seed_reentry_variant_remount)
- test_frontend_qb_traffic_yaxis_and_annotation: 流量图纵轴固定模式 + 画布注解层守阵(2026-10-08, issue 26-10-07-0149 认领一并做; 缺口/缝判据点列适配 26-11-18-0037 阶段 3) —— _qbYRange/_qbGapRuns 纯函数 node 真跑(自动 = peak*1.05 / 固定上限取 max(cap, peak*1.05) 峰值超上限按峰值显示 / 缺口 = 上下行皆 null 才算 —— schema=2 显式空值点与旧契约 null 桶转列后同判); 限速三作用域同源 = qB 全局限速上下行**较大者**(_qbGlobalLimit -> speedLimitBytes); 上限派生单点 _qbYCapOf(limit×1.2 / manual MiB); 三作用域**各自独立**持久化(qbYAxisStoreKey 三键 + qbInitialYAxis 只认合法模式与正数 + persistQbYAxis 吞异常) + 切档落盘重排(qbSetYAxisMode/qbSetYAxisManual -> _qbChartRescale 走 setData 重算 scale 不重建) + 限速变化重排 watcher(mounted 注册, this.drawer 守卫剔除 BaseTransition 假实例); 建图 y range 接纯函数 + draw/drawClear 两钩子画限速虚线/缺口斜纹(共享图面三挂点全生效, uPlot.pxRatio 设备像素换算, 限速线只画落在可视值域内的); 模板 .qb-tools/.qb-seg 控件 + CSS 三皮肤成对 + **控件组唯一挂点**(图下统计栏 .qb-statctl; 2026-10-16 版式改: 流量形态头部不再挂控件, 全局/分组与种子流量图三挂点对齐, 上限读数 qbYAxisCapText/.qb-tools-hint 随 UI 移除退役) + P4 重启缝提示(plan 26-10-15-0829; 左端口径修订 2026-10-16, issue 26-10-16-0954): _qbSeamHint 判据纯函数 node 真跑(重启贴近链末->提示(含首采即链末桶的实测帧形态)/链到右沿或链确已接续或旧后端->null, 边界含尾区起点、右沿与左端前一桶三点; schema=2 形态 26-11-18-0037 阶段 3: 链末按列值判(显式空值点不算观测)/右沿 = 末点真值 t(旧等距外推退役)/尾组真值点链到右沿->null/全空值点空态面->null) + computed qbCurSeamHint 消费单点 + drawer.html 提示行文案单源带重启时刻锚 + 断线语义不变(spanGaps:false ×2)
- test_frontend_qb_traffic_scope_stale_polarity: 流量图三挂点 stale 谓词极性守阵(2026-10-12 修「种子流量图加载不出来」) —— W2–W6 机械改名把 torrent/group 两处 `!(...)` 写成 `!!(...)`(取反变双重取反), 恰在本图活跃时判「响应已过期」⇒ 数据不落袋 + loading 不复位 + 早退不建图 ⇒ 种子「流量」页签恒停「正在加载流量数据…」且轮询被 loading 卡住不自愈(global 未中招, 故症状只在种子/分组图)。既有静态锚(源码字符串级)对单/双 bang 天然失明, 本守阵补两层: 1. node 电池用 `new Function(源码 + "return _QB_SCOPES;")` 取出作用域表, 对三挂点喂「活跃/切走/关闭/换目标/功能关」五类上下文断言 stale 真假 + `active => stale === false` 同向性; 2. 静态极性兜底钉 `!(...)` 书写形态、`!!(...)` 不得回潮
- test_frontend_qb_traffic_load_stall_fallback: 流量图轮询「在途悬挂」兜底守阵(issue 26-10-16-0954-bug-webui-chart-fetch-no-timeout 方案 #2, 2026-10-16; T4a 起 GET 轮询骨架为降级态取数路径, 本守阵语义不变) —— loading 是单向「请求在途」标志(_qbLoad 入口无条件置 true, 唯一复位路径是它的 finally), 请求悬挂时 finally 不执行 ⇒ tick 守卫把之后每一拍都挡掉, 图表永久停在旧帧且无提示(与 10-12 修的同链另一入口 stale 谓词取反不同)。三层静态锚: 1. 阈值常量 _QB_LOAD_STALL_MS(=30000, 请求级超时的两倍余量); 2. 判据单点 _qbLoadStalled 在且 tick 必须经它(合体写法 `document.hidden || this[def.loading]` 不得回潮); 3. _qbLoad 置位处写计时起点 _qbLoadAt[scope] 且 finally 不擦(擦会把换目标场景下新请求的起点抹成 0)。行为面 node 电池真跑(无 node 静默跳过): 真 _qbLoad + 永不 settle 的 api 桩 —— 在途未悬挂照旧挡拍 / 悬挂放行且只留一条警告 / 新起点生效故后续照常挡拍 / 图不活跃与页面隐藏照旧跳过 / 判据边界(29s 不判、31s 判、无起点不判); 附 R5#182 死代码反向锚(loadQbHistory 兼容别名零残留, 入口全走 openQbHistory/openDrawerTraffic)
- test_frontend_qb_poll_rhythm_and_immediate_first_beat: F7/F8/A7 电池(plan 26-11-15-1104; 组距口径 26-11-18-0037 阶段 3; T4a 子波 2 起 GET 轮询骨架 = 降级态取数路径, 逐拍面不变) —— 轮询节奏 = 采样间隔全窗统一(D6): _qbPollMs 读 meta.sample_interval_s(生效采样间隔)经 [1.5s,600s] 防御夹取, si 1.5/30/600/900/0.8 逐值 + 只带 interval_s 的旧形状(桶宽 3600)不吃(30000 兜底, 旧「被夹成 600000」形态即旧口径回潮) + meta 缺失/si 非法(0/负)兜底; A7 状态行两组值同源: 周期实算 qbFxPeriodS/beat qbFxBeatMs 与采样行 qbFxSampleText 都从 sample_interval_s 来(schema=2 样本分组契约两值形态 si=1.5/iv=174(schema 2, stride 116) -> 「1.5 s · 组距 174.0 s」(interval_s = 组距标称 k x si, 桶面退役)+ beat 600, 旧口径吃组距 beat 恒 1000 即回潮; agg 段窗无 schema 键二值仍「1.5 s · 桶宽 3600.0 s」(D4 零改动); 相等形态回落单值逐字一致); F8 冷开首拍立即(D4): startPoll immediate 首拍立即(delay 0)/非 immediate 调用面零变化/直拉在途首拍被 mutex 挡掉不双发 + 短重试 AQB_POLL_FIRST_RETRY_MS=1500 不落 30s fallback/直拉落定后首拍真实执行记账清位回归节律周期/隐藏期首拍跳过拉数但重排仍短间隔; 静态钉: AQB_POLL_FIRST_RETRY_MS=1500 + 骨架首拍记账表达式 + 流量侧 immediate: true 声明; 行为面 node 电池真跑(真骨架 + 真 _qbPollMs/_qbLoad/computed, 无 node 静默跳过)
- test_frontend_qb_tick_label_and_isolated_idxs: R5#192 —— x 轴刻度与孤点索引 node 电池(同文件其余纯函数均有电池, 唯这两处标着纯函数却零执行): _qbTickLabel 四族分支 13 档逐档断言(1m/5m 标到秒 / 30m-24h 只标时刻 / 3d/7d/30d 标日期 / 6mo/1y/all 标年月; 期望值由同一 Date 本地时区现算, 与机器时区无关)+ torrent 挂点读自己的窗口字段(三挂点窗口互不串) + _qbIsolatedIdxs 三态(两侧皆 null 的孤点收/任一侧非 null 的链中链端不收/贴边孤点与空系列边界)
- test_frontend_qb_themechange_event_pair: R5#194 —— theme.js↔qb_traffic_chart.js 换肤事件契约成对静态锚(此前 theme.js 全文件零测试, 事件名/派发点被改名或删除时流量图 canvas 换肤残旧色且无测试变红): theme.js 手动切换(set)与系统明暗跟随(onSys, R5#180 补)两路都必须派发 autoqb:themechange 且落在 documentElement 上, qb_traffic_chart.js 必须监听同名事件且挂在同一 target(documentElement) —— 成对断言, 单侧改名/换 target 即红
- test_frontend_qb_stream_merge_degrade_and_badge_battery: SSE 主路径 node 电池 + 生命周期静态钉(T4a, plan 26-11-18-0037 阶段 3 子波 2; D7/D9/E1/E4/E7) —— 判定帧节拍源换轴后的前端事件驱动面, 行为级真跑(真骨架 polling.js + 真图方法 + EventSource/票据桩): 合并语义纯函数 _qbStreamAppend(t > 列末追加「最新测量」尾点=步进 / t == 列末尾点替代 / 同值重发 false / t < 列末丢弃(GET 竞态不得回退) / 显式空值点透传 / 超预算 500+64 从头截断) + wiring(换票 POST /api/events/ticket -> EventSource ?scope=&ticket= 建流 / 对账 30s + watchdog 两张骨架定时器 / hello+onopen 双源 live) + 数据帧(首帧基线=后端「断档检测在基线之后」契约 / seq 连续推进 / 断档立即 GET 重拉 + 3s 节流防断档风暴 / GET 快照晚于事件按 ts 归并: t > GET 列末保留其余折叠) + 徽标 D3(两文案两态: 滞后 Ns = 末样本 ts vs 墙钟超 3 x si / 已断连 = retry/degraded/pullFail 叠加静默 / connecting 不惊扰; 恢复自动消显; 位置 = 判定线 x/绘图区顶沿, 变值才写; ensure 幂等) + 降级 E7(票据 503 计失败轮, 连续 3 轮 3s/轮失败 -> GET 轮询 qb:<scope> 接管 + 对账停摆 + 60s 保守重试; 恢复 = 流回来撤销降级 + 轮询退役 + 立即对账) + 清理面(_qbStreamStop 收 ES/重试定时器/三张定时器/状态缓冲, 幂等; 重开先停后起不泄漏; 目标未就绪不开流; 落票后复查= polling.js #7 同款竞态窗口); 静态钉: E4 常量五件(对账 30000/静默 3/重连 3000/失败上限 3/降级恢复 60000)+ 尾点预算(500+64)+ _QB_SCOPES stream 构建器三形态(与后端 _parse_scope 同语法)+ 生命周期挂钩(openDrawerTraffic _qbStreamStart / drawer_store 页签 _qbStreamStart("torrent") / _stopDrawerPoll 与 _qbTeardown 收流 / _qbReloadOnEnter _qbStreamResume / 换窗不动流)+ 徽标接线(build ensure + _qbFxAnchorSync 顶部搭车(anc 早退之前, 不受 FX 门控)+ destroy 清记录)+ CSS 单点(transform 右收/pointer-events:none/z-index 2 照 tooltip 惯例, --warn 断连色)+ 会话代际三件(_qbStreamStop 翻代 gen / _qbStreamConnect 两处 await 后核验 / onopen/hello/帧/onerror 四监听器来连核验 st.es === es)+ 失败计数单点(onopen 不清 —— 握手成功 ≠ 可用 / _qbStreamFrame 来帧清); 行为面含 watchdog 静默沿(>3 x si)三检查点: 静默沿立即 GET 重拉一次(D6)+ silentPull 记账防同段静默重复重拉(D6b)+ 新帧到复位(下一次静默重新判, D6c) + A7 名义窗头部修剪真跑(2026-11-21, 修「左移时左边曲线不出窗口而是整列 x 向压缩」): _qbStreamFrame 数据入口面按保留窗剪: 修剪线 = 视口锚 − (span_s + margin=2×组距)(锚缺/无效回落尾点) 剪除头部陈旧点(schema=2 + span_s 门) —— store 列与显示列恒对齐(悬停取值/缺口区段索引零错位面) + 建图触发; 无 span_s 门关不剪(旧后端/agg 回落)。无 node 静默跳过(同 _NODE_QB_TRAFFIC_PROBE 口径)

## 皮肤档位口径
- 皮肤清单单点在 webui_helpers._UI_ALL(atlas/prism/console/flux); flux(第四套, plan 26-10-31-2316 S5)
  fork 自 console, 按 _UI_ALL 枚举的接线守阵随常量自动收编; 单独点名的成对面(qb-tabs 生效面/
  --qb-gap-hatch 令牌/纵轴控件版式/.opt-pill.is-gated/.meta-dialog/ctx-item hover)已显式加 flux 档。
"""

# ============================================================================================
# S4-a 覆盖矩阵(S4-a 盘点轮 2026-11-14; plan 26-11-12-1139 §10「建议新增」九组探针 + §05.9
# 面板九项 -> 本文件电池映射; 三类结论: [已覆盖]=指认 / [本批补]=本轮新增断言 / [P8]=e2e 或真机):
# G1 逐帧探针: [已覆盖] 节拍内核电池 B/C(时间线 animEnd<=beat<=1000 全域扫) + S1/S2(起拍同帧/
#   I1 电池级/收敛序列单调无回跳) + 静态钉 a(快路逐字行后追加 _qbBeatStart); 帧级 <=16ms 采样
#   为真机面 -> P8。
# G2 左移连续性(R1): [已覆盖] S2(dx 单调收缩归零)/S9b(roll 恰边界)/0.75px 规则(D/S8) + S3 面板
#   电池 G(smooth 基线 + instant 下一拍不播 L0)/静态钉 b/c; 三档口径: smooth/instant 双档交付
#   (P6 拍板「不左移」生产不可选, instant 即对照档); 「连拍 30 次相邻两拍边界像素位移 <=1px」
#   为画布像素面 -> P8。
# G3 视觉引擎(R2): [已覆盖] 纯函数面 J/K(t=0 环与粒子同判定帧/0.55xbeat 后 null) + G1-G7(blur
#   预算/密度即时/切片门) + I9 常量钉; 三档配色 calm 零辉光零束体零切片(G3/S1 门面)、glitch 切片
#   (G7/S7); [裁决轮补, 评审 major 修正] calm 零粒子唯一闸 = 绘制面 eff 逐帧门(G10), spawn 恒
#   满额清单与配色档解耦(F1f 钉, F8 同款) —— plan §04 原型 partCap 的 isCalm 口径, §10「克制档
#   零粒子」原文补齐; 原型另有 leadLevel()<=1->0 门, Lv.1 发粒子系用户拍板维持现状(P9 未采纳,
#   生产只采纳 isCalm 的 calm 分量); 曲线像素对比度 -> P8(电池级等价 = 静态钉 b 层序)。
# G4 双轨(R3): [已覆盖] E/F(状态机独立/缺口轨/复活轨) + F1a/F2(三策略) + F7/G5/G8(缺口落位/
#   加亮不桥接/环心) + alloc 全域扫; [本批补] F1e(上轨真 0 的 act 门) + G9(绘制面真 0 轨零
#   粒子 16 vs 32) + S7b(F1 后: 零变化滚窗 fx 恒在场 lv=1 + 尾点零改写, L0 照滚)。
# G5 背景静态(R4): [已覆盖](电池级等价) 静态钉 c/b(fx/束体域 fillRect 恰 1 处且 1px 级) + S7
#   (切片几何/右端不越判定线); 「连拍 30 次固定两点 RGB 恒定」为画布采样面 -> P8。
# G6 N 层作用域(R4): [已覆盖] B(白/黑名单逐字零交集) + 静态钉 d(fx 三域零触碰 legend/cursor/
#   series) + V1 色表/_qbFxNeonQ(0.33xbeat 回落)/G4(neon=false 零落笔); 任一帧 strokeStyle
#   像素面 -> P8(电池级等价 = 曲线描边恒 uPlot 系列原生 + 黑名单钉)。
# G7 T6 组合(R4/R5): [已覆盖] S1-S8 + S6b(束体指令/行程/包络/回声/光带/切片/微震让位/grade 收口/
#   env 接线); 「与单独 T2-T5 逐帧对比」随 D25 只交付 T6 而 N/A, 不变量 I1/I4/I9/I10/I11 各自有钉。
# G8 扫描束(R5/R7): [已覆盖] S1(<=23 分窗恰值 + 整块 fillRect=0)/S2(相位 A 行程)/S3(不进绘图区 +
#   墨量可见)/S4(回声 alpha 硬停 + echoSpan 各档)/S5(梳齿冻结)/S6b(env 峰位); 第 8 项「full 扫得更远」
#   按 A2 回退 full 恢复整幅 s=w 落地(S4 电池逐档断言 full s=w, 模板 demo:1152-1158 对照档口径 ——
#   与计划 §10 第 8 项一致), 旧「生产降格 auto」注记退役。
# G9 周期参数化: [已覆盖] 节拍内核电池 A/B(multiplier 1/2/8 与 600s 夹顶 + tail 封顶非常驻 +
#   animEnd 全域扫)。
# G10 零变化静默/reduced-motion/四皮肤 rect/动画中悬停: 零变化静默 [本批补] S7b(F1 后 fx 恒在场 lv=1) + S12
#   (零变化连拍 10 次累积零绘制; F6/26-11-15-1104 后改钉: 值>0 连拍 fx 即抛即清零累积 —— S12/S12b
#   双面, 全静默面收窄真 0); reduced-motion [已覆盖](S5 短路/F1c 无 anim + 收层电池 3a-3e);
#   [本批补] S13(动画中悬停读数面行为化: points 真值/索引钳制/缺口区段); 四皮肤 rect 与滑杆可用
#   -> P8(静态面 [本批补] 收层电池 section 5: openFxPanel 钳位/Alt 三路接线/四皮肤 CSS 成对/渗色
#   禁令)。
# G11 横向线条(R6): [已覆盖] 纯函数面 E/E+/F(2/3/5 与 3/5/7/撕裂带公式逐条/钳边/三档对照) + S5
#   (同拍几何冻结/合计 12) + S7(绘制域/束+切片 28) + F9(spawn 侧紧断言)。
# 面板九项(§05.9 + §10 R8): 第 1 项字段闭环 [本批补] N(15 控件处理器闭环 store+CFG) + section g(模板
#   绑定全量) + 存储电池(回读保真); 第 2 项脏值回落 [已覆盖](存储电池四场景 + layers 数组根/缺键);
#   第 3 项预览不动数据/第 4 项真值抢占/第 5 项收层顺序/第 7 项总开关单状态源(§05.9 原文
#   「双向」因 D24 收敛为单状态源 —— 第二开关撤, contextmenu 只 openFxPanel, 静态钉 f)/
#   第 8 项 reduced-motion [已覆盖](面板电池
#   B-E/I-K/M1/M2 + 收层电池 1-3 + 静态钉 a-f); 第 6 项不遮挡/第 9 项四皮肤 rect -> P8(静态面 [本批补]
#   收层电池 section 5)。
# ============================================================================================

import json

import os

import re

import shutil

import subprocess

from pathlib import Path

from auto_qb.webui.commands import REANNOUNCE_BLOCKED_STATES as _PY_BLOCKED_STATES

from auto_qb.webui.commands import REANNOUNCE_INACTIVE_SKIP as _PY_INACTIVE_SKIP

from webui_helpers import read_shared
from webui_helpers import (
    STATIC_ROOT,
    _UI_ALL,
    _ui_manifest,
    _ui_aggregate,
    _ui_css_aggregate,
    _ui_css_effective,
    _app_bundle_files,
    _app_bundle_text,
)

from webui_dom_panel_support import _tpl_body


def _tpl_top_level_tags(body: str):
    """返回模板体里 **depth-0** 的元素 (tag, attrs) 清单 —— 即该片段的根元素, 忽略注释/文本。

    为什么需要它(而不是数类名出现次数): W3(计划 26-10-11-2106)把档位/纵轴控件组收进**多根**
    片段 <aq-qb-ctl>(tpl/drawer-head.html), 其两根 `.qb-tabs` / `.qb-tools` 是**直接子元素**这件事
    被三皮肤 CSS 依赖 —— `.qb-statctl > .qb-tabs` / `.qb-statctl > .qb-tools` 与
    `.hist-summary > .qb-statctl`(atlas prism views.css / console dialogs.css)全是**直接子选择器**。
    一旦有人给片段包一层 wrapper(哪怕只是"顺手加个容器"),
    这些规则全部**静默**不命中: 类名 count 一个不变, 观感却错版。故这里按**结构**判根数 ——
    单个根 = 有人加了 wrapper, 立刻判红。
    """
    import html.parser as _hp  # 局部导入: 仅本助手需要, 不污染模块级命名空间

    class _Roots(_hp.HTMLParser):
        # HTML 空元素(不改变嵌套深度) —— 片段里出现的只有这些是无闭合标签的
        VOID = frozenset(
            [
                "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track",
                "wbr"
            ]
        )

        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.depth = 0
            self.roots = []

        def handle_starttag(self, tag, attrs):
            if self.depth == 0:
                self.roots.append((tag, dict(attrs)))
            if tag not in self.VOID:
                self.depth += 1

        def handle_startendtag(self, tag, attrs):
            if self.depth == 0:
                self.roots.append((tag, dict(attrs)))

        def handle_endtag(self, tag):
            if tag not in self.VOID and self.depth > 0:
                self.depth -= 1

    parser = _Roots()
    parser.feed(body)
    return parser.roots


# node 探针 stdin 包装器: 电池脚本本体经 subprocess input= 送 stdin, -e 位固定为这一小串
# eval(readFileSync(0)) —— 旧形 -e 直接内联探针在 Windows 触顶 CreateProcess 32k 命令行
# 上限(WinError 206, 2026-11-21 节拍电池 S21 追加时实爆)。argv 形状不变: 图表路径恒
# argv[1], 各探针内 process.argv[1] 契约不动; require/process 经 -e 的 CJS 作用域可达,
# 探针脚本体(含其内层 eval 图表文件)在同一次 eval 作用域内闭合。
_NODE_STDIN_WRAPPER = "eval(require('fs').readFileSync(0,'utf8'))"

# node 单测探针(P5a): 加载真实 qb_traffic_chart.js, 对模块级纯函数 _qbPointsToData 跑
# 点列直读 + 断线语义电池(26-11-18-0037 阶段 3 契约适配: schema=2 样本分组点列每点带 t 直读
# / 显式空值点 y=null / 变长真值 t / 空列与 interval 非法防御; agg 段窗旧「桶值 | null」定长
# 数组(D4 零改动)兼容面保留 —— null 槽内插/外推/月行真值落点)。无 node 静默跳过(同
# _scan_js_syntax_with_node 口径)。
_NODE_QB_TRAFFIC_PROBE = r"""
const fs = require("fs");
global.window = {};
eval(fs.readFileSync(process.argv[1], "utf8"));
const P = (t, up, dl) => ({ t, up, dl });
const G = (t) => ({ t, dl: null, up: null });   // schema=2 显式空值点(缺口标记)
const checks = [];
// —— schema=2 样本分组契约(26-11-18-0037 §03): 每点必带 t, 三列直读 ——
let pts = [P(1000, 1, 2), P(1015, 3, 4), P(1031, 5, 6)];
let d = _qbPointsToData(pts, 15);
checks.push(["点列直读 xs = 真值 t(非等距也按真值, 等距重建机器退役)",
  !!d && JSON.stringify(d.xs) === "[1000,1015,1031]"]);
checks.push(["点列直读值透传", !!d && d.up.join() === "1,3,5" && d.dl.join() === "2,4,6"]);
pts = [P(1000, 1, 2), G(1015), P(1030, 5, 6)];
d = _qbPointsToData(pts, 15);
checks.push(["显式空值点 x = 自带真值 t(缺口 = 折叠点, 位置不漂移)",
  !!d && JSON.stringify(d.xs) === "[1000,1015,1030]"]);
checks.push(["显式空值点 y=null(spanGaps=false 断线)", !!d && d.up[1] === null && d.dl[1] === null]);
checks.push(["尾组 = 最新样本 ts 恒真值点", !!d && d.xs[2] === 1030 && d.up[2] === 5]);
checks.push(["anchor = { xs } 全列真值时刻(悬停取值锚)", !!d && d.anchor.xs[1] === 1015
  && d.anchor.xs.length === 3 && d.anchor.k === undefined && d.anchor.t0 === undefined]);
// 变长点列(相位 ±1 + 缺口标记)与 float 组距: 契约只增, 直读对算术面无取整假设
pts = [P(1000.5, 1, 2), G(1002), P(1003, 3, 4)];
d = _qbPointsToData(pts, 1.5);
checks.push(["float 组距 + 缺口点真值直读", !!d && JSON.stringify(d.xs) === "[1000.5,1002,1003]"
  && d.up[1] === null]);
pts = [P(1000, 1, 2), G(1015)];
d = _qbPointsToData(pts, 15);
checks.push(["尾点即缺口点(断连尾面)照实直读", !!d && JSON.stringify(d.xs) === "[1000,1015]"
  && d.up[1] === null && d.dl[1] === null]);
checks.push(["空列回落(后端已归一 [])", _qbPointsToData([], 30) === null]);
checks.push(["interval 非法回落", _qbPointsToData([P(1, 1, 1)], 0) === null]);
// P4 回归(plan 26-10-04-0721 §07): 停机/断连 = 显式空值点(spanGaps:false 如实断线);
// 空闲 = (0,0) 真实观测点(0 平线, 不是缺口) —— 三段混排(活跃/缺口/空闲/活跃)一次钉住
pts = [P(1000, 5, 6), G(1030), G(1045), P(1090, 0, 0), P(1120, 0, 0), G(1150), P(1180, 2, 3)];
d = _qbPointsToData(pts, 15);
checks.push(["三段混排 xs 全按真值 t", !!d && JSON.stringify(d.xs) === "[1000,1030,1045,1090,1120,1150,1180]"]);
checks.push(["停机/断连显式空值点 y=null(如实断线)",
  !!d && d.up[1] === null && d.up[2] === null && d.up[5] === null && d.dl[5] === null]);
checks.push(["空闲段 (0,0) 是观测点不成缺口",
  !!d && d.up[3] === 0 && d.up[4] === 0 && d.dl[3] === 0 && d.dl[4] === 0]);
checks.push(["三段混排活跃值透传", !!d && d.up[0] === 5 && d.up[6] === 2 && d.dl[6] === 3]);
// —— agg 段窗旧契约兼容面(D4 零改动): 「桶值 | null」定长数组, null 槽无 t 走栅格重建 ——
pts = [P(1000, 1, 2), null, P(1060, 5, 6)];
d = _qbPointsToData(pts, 30);
checks.push(["旧契约 null 槽 x 栅格重建(缺口位置不漂移)", !!d && JSON.stringify(d.xs) === "[1000,1030,1060]"]);
checks.push(["旧契约 null 槽 y=null", !!d && d.up[1] === null && d.dl[1] === null]);
pts = [null, P(1030, 3, 4), null, P(1090, 7, 8)];
d = _qbPointsToData(pts, 30);
checks.push(["旧契约前导 null 整列重建", !!d && JSON.stringify(d.xs) === "[1000,1030,1060,1090]"]);
checks.push(["旧契约前导/中断 null y=null", !!d && d.up[0] === null && d.up[2] === null && d.up[3] === 7]);
checks.push(["旧契约全 null 回落", _qbPointsToData([null, null], 30) === null]);
// S3b 月视图(plan 26-10-04-1957 §05.3): month 行按行间隔 28-31 天非等距 —— 非 null 点
// 按真值 t 落点, null 槽在两真值点间线性内插; anchor.xs 供 tooltip 真值
const jan = 1735689600, feb = 1738368000, mar = 1740787200;  // 2025-01/02/03-01(31d/28d)
pts = [P(jan, 1, 2), P(feb, 3, 4), P(mar, 5, 6)];
d = _qbPointsToData(pts, 2592000);
checks.push(["月行真值 x 落点(按行间隔非等距)", !!d && JSON.stringify(d.xs) === JSON.stringify([jan, feb, mar])]);
checks.push(["anchor.xs 悬停真值", !!d && d.anchor.xs[2] === mar]);
pts = [P(jan, 1, 2), null, P(mar, 5, 6)];
d = _qbPointsToData(pts, 2592000);
checks.push(["月视图空槽真值内插", !!d && d.xs[1] === (jan + mar) / 2 && d.up[1] === null]);
checks.push(["月视图值透传", !!d && d.up[0] === 1 && d.dl[2] === 6]);
// —— 名义窗头部修剪 _qbTrimStaleHead(2026-11-21; SSE 步进列左缘锚 = 尾t - span_s)——
let tr = [P(940, 1, 1), P(1000, 2, 2), P(1030, 3, 3)];
let trCut = _qbTrimStaleHead(tr, 60);   // 修剪线 = 1030-60 = 970: P(940) 陈旧
checks.push(["陈旧头部点按名义窗剪除(xs[0] 前移到修剪线右侧首点)", !!trCut && trCut.length === 2
  && trCut[0].t === 1000 && trCut[1].t === 1030]);
checks.push(["修剪返回新数组, 入参列零改写(纯函数不 mutate)", trCut !== tr && tr.length === 3]);
checks.push(["恰在修剪线上的点保留(t >= line 含界)", _qbTrimStaleHead([P(970, 1, 1), P(1030, 2, 2)], 60)[0].t === 970]);
const fresh = [P(1000, 1, 1), P(1030, 2, 2)];
checks.push(["fresh 列(全部点 >= 修剪线)原引用返回(零拷贝零重建)", _qbTrimStaleHead(fresh, 60) === fresh]);
checks.push(["span 覆盖全列跨度(短窗大 span)不剪", _qbTrimStaleHead([P(1000, 1, 1), P(1030, 2, 2)], 300)[0].t === 1000]);
checks.push(["列尾点恒存活(修剪线由尾点定义, 列不剪空)", _qbTrimStaleHead([P(100, 1, 1), P(200, 2, 2), P(1030, 3, 3)], 60).length === 1]);
checks.push(["span_s 非法(0/负/缺参)不剪(旧后端/agg 段窗门)", (() => {
  const a = [P(100, 1, 1), P(1030, 2, 2)];
  return _qbTrimStaleHead(a, 0) === a && _qbTrimStaleHead(a, -5) === a && _qbTrimStaleHead(a, undefined) === a;
})()]);
checks.push(["旧契约 null 元素防御(无 t 即停, 不越界剪)", (() => {
  const a = [null, P(1030, 2, 2)];
  const r = _qbTrimStaleHead(a, 60);
  return r.length === 2 && r[0] === null && r[1].t === 1030;
})()]);
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""


def test_frontend_qb_traffic_chart_wiring():
    """qB 口径流量图前端接线守阵(P5a+P5b, plan 26-10-03-0946 §07)

    五类"漏一处 = 静默失效 / P5 验收被破坏"的故障形态机械钉住:
    1. enabled=false 三挂点入口不渲染不请求(P5 验收): 全局入口按钮 v-if="qbHistEntryOn" 挂今日
       流量面板内; 抽屉「流量」页签按钮 v-if="qbTrafficOn"; 组右键「qB 口径流量图」菜单项
       (W3 计划 26-10-20-0024 起改注册表单点) gate: "qb_traffic" -> flags.qb_traffic_enabled;
       门单点在 flags.qb_traffic_enabled(/api/webui/flags 下发, fail-closed 默认 false,
       state.js 显式建字段 + lifecycle.loadWebFlags 写入), _qbLoad 里再兜一道 —— 无旗标无入口,
       无入口无触发路径 = 三挂点零请求;
    2. uPlot 双系列断线语义(§5.2): 两 series 显式 spanGaps=false(纯断线, 无最大跨越);
      桶序 -> uPlot 数据的栅格重建 _qbPointsToData 用 node 真跑(null 槽 y=null + x 等距
      不漂移 / 前导 null 锚推算 / 全 null 与 interval 非法回落), 无 node 静默跳过;
      容器尺寸自适应(便签 26-10-04-0134 + 2026-10-04 高度跟随): 建图后宿主挂 ResizeObserver,
      宽/高任一变化 u.setSize 重画(高度取宿主 clientHeight, 随抽屉拖拽调高), _qbChartDestroy
      断开 + 回调自摘/0 尺寸守卫;
    3. 三主题登记链(§07): tpl 分片 + uPlot vendor + 组件 mixin 在三份 index.html 的
      tpl-manifest 同步登记(逐份断言, 三清单一致性另由 test_frontend_template_split_wiring
      钉住), app.mixin 注入 + 抽屉/Esc 退栈/escBusy 名单同步 + _logout 清理;
    4. 挂点形态(2026-10-04 三挂点并入底部详情抽屉): 今日流量面板入口(TM 历史入口旁并列按钮),
      图层/取值 CSS 三套 UI 成对(.qb-* 结构类 + .sb-qb 入口类 + .drawer-body.is-traffic 撑满段;
      tooltip 与图例复用 .hist-* 同源色义);
    5. 三挂点并入抽屉与低频轮询(§07 表): 全局/分组 = drawer.kind === "traffic"(scope 记挂点),
      单种 = drawer.kind === "seed" + drawer.tab === "traffic"(drawer.js _loadDrawerTab 进,
      关抽屉/切页签/换形态由 _stopDrawerPoll + _qbTeardown 统一收); 三挂点建图落点统一
      ref="qbChartHost"、共用同一段正文块(qbTrafficActive -> qbCur*); 组右键菜单项直用
      menu.key 的 group_key_fingerprint 通道(不自行编码); 轮询三挂点统一: 间隔从
      meta.sample_interval_s 夹取(F7/26-11-15-1104 D6 起读生效采样间隔全窗统一; 旧口径
      interval_s=桶宽, [15s,600s] 夹到上界保续拉的形态已反转) + document.hidden 跳过
      (对齐 _startDrawerPoll 先例)+ _qbPollStop 显式 clearInterval(只挂打开期间, 不后台常驻)。
      静默续拉(2026-10-04 修「每隔几秒闪一次」; 2026-10-05 补齐空态/错误态): loading 空态只在
      「本作用域尚无任何落袋结果」时接管正文(qbCurPending = loading + 无数据 + 无错误), 落袋走
      setData 原地快路(不 destroy+new 清屏), 换肤先销毁再整图重建; 错误态改由下一次成功落袋清除
      (发请求前清 = 续拉把错误文案换成 loading/空态再换回 = 每个轮询周期闪一次)。FX-29 软切换落定登记
      (2026-10-04 修「流量页签单击换行『正在加载…』挂死」): _qbLoad 落袋登记
      _drawerDone("traffic"), 与 _drawerWaitSources 成对, 缺一边遮罩等永不到手的源。
      drawer-dock 落点已自种子视图上提为 app 级分片(dock.html), 入口任意页可达(触发即切回主内容
      页), 面板本体由 drawerVisible 限主内容页 —— 见 test_frontend_qb_traffic_drawer_page_guard。
    6. 缺口文案与空态(plan 26-10-04-0721 §05, P4; 2026-10-30 按区段改): 悬停 0 桶状态行(空闲段
      z 派生 (0,0) 真实观测点, 与 null 缺口可辨)/ 悬停缺口按「区段 × 作用域」出文案 —— 数据链
      之外(首次采样之前 / 最后一次之后)只陈述「该时段无此种子(该分组/无)数据」, 链中间的洞才
      说「采样中断 · 该时段无数据」; 判据单点 _qbChainBounds/_qbGapZone 只认本帧 points, **不**
      用种子 added_on 推算(跳检 = 删同 hash 再重加且流量按 infohash 留存, 拿 added_on 切一刀会
      把早期真实数据误判成「尚未添加」); 文案收进 computed qbCurGapText 单点(模板只引用不重算)
      且旧的「一律归因」合并文案必须退场; 单种空态改为「从未产生传输采样」。三皮肤共用 shared
      分片与 mixin(tpl-manifest 登记链见上面第 3 点), 文案单点钉住即可。2026-10-08 版式改(用户
      动议)推翻「图例 hint 两处」旧口径:
      窗口档位/纵轴控件上提流量形态头部标题栏, 图例(上行/下行)并入统计栏, 两处 hint 与独立
      图例行全退场 —— 这里改为钉上提/并入/退场三条新结构口径。"""
    shared = os.path.join(STATIC_ROOT, "shared")
    js = open(os.path.join(shared, "qb_traffic_chart.js"), encoding="utf-8").read()
    state_js = open(os.path.join(shared, "state.js"), encoding="utf-8").read()
    lifecycle_js = open(os.path.join(shared, "lifecycle.js"), encoding="utf-8").read()
    auth_js = open(os.path.join(shared, "auth.js"), encoding="utf-8").read()
    dialogs_js = read_shared("dialogs.js")
    app_js = open(os.path.join(shared, "app.js"), encoding="utf-8").read()
    drawer_js = read_shared("drawer.js")
    store_js = open(os.path.join(shared, "drawer_store.js"), encoding="utf-8").read()  # W1: 数据/行为层
    statusbar = open(os.path.join(shared, "tpl", "statusbar.html"), encoding="utf-8").read()
    drawer_tpl = open(os.path.join(shared, "tpl", "drawer.html"), encoding="utf-8").read()
    # W3(计划 26-10-11-2106): 头部外壳与流量档位/纵轴控件组自 drawer.html 收进组件模板
    head_tpl = open(os.path.join(shared, "tpl", "drawer-head.html"), encoding="utf-8").read()
    dock_tpl = open(os.path.join(shared, "tpl", "dock.html"), encoding="utf-8").read()
    ctx_menus = open(os.path.join(shared, "tpl", "ctx-menus.html"), encoding="utf-8").read()

    # 1. enabled 门(fail-closed 单点; 三挂点共用 qbTrafficOn, 全局入口另挂今日流量面板本体)
    # ctx_menu(计划 26-10-20-0024 W2/W3): 行右键菜单布局下发键, 与两个旗标同一通道同一显式建字段口径
    assert 'flags: { skip_check_menu: false, qb_traffic_enabled: false, relocate_enabled: false, ctx_menu: null }' in state_js, \
        "state.js flags 默认缺 qb_traffic_enabled/relocate_enabled: false(fail-closed 初值必须显式建)或 ctx_menu: null"
    assert "qb_traffic_enabled: !!(f && f.qb_traffic_enabled)" in lifecycle_js, \
        "loadWebFlags 必须写回 qb_traffic_enabled(缺了旗标恒 false = 功能永不可见)"
    assert "ctx_menu: (f && f.ctx_menu) || null" in lifecycle_js, \
        "loadWebFlags 必须透传 ctx_menu(漏写 = 布局数据到不了前端, 用户重排静默失效)"
    assert "qb_traffic_enabled: false" in lifecycle_js, "loadWebFlags 失败分支必须保持 fail-closed"
    # boot 韧性(issue 26-11-11-0633): flagsLoaded 态显式建 + 键盘入口"未取到先补拉再判"
    assert "flagsLoaded: false" in state_js, \
        "state.js 缺 flagsLoaded 显式建字段(非响应式盲区, 且'未取到'与'未启用'的判据单点)"
    mo = re.search(r"async openQbHistory\(\) \{\n(.*?)\n    \},", js, re.S)
    assert mo and "ensureWebFlags" in mo.group(1) and "flagsLoaded" in mo.group(1), \
        "openQbHistory 缺'flags 未取到先补拉一次再判'(boot 期偶发失败会把'没取到'误报成'没启用')"
    assert "await this.ensureWebFlags()" in mo.group(1), \
        "openQbHistory 补拉必须 await 落地再落门控(fire-and-forget 会在补拉未落地时就误报'没启用')"
    # boot 韧性(issue 26-11-11-0633): 两条 boot 入口(lifecycle 本机免鉴权 / auth bootstrap)必须走
    # loadWebFlagsBoot(带有限重试), 回退成裸 loadWebFlags = boot 韧性丢失
    assert "this.loadWebFlagsBoot()" in lifecycle_js and "this.loadWebFlagsBoot()" in auth_js, \
        "boot 入口必须调 loadWebFlagsBoot(lifecycle 本机免鉴权路径 + auth bootstrap 成功路径)"
    mo = re.search(r"qbTrafficOn\(\) \{\n(.*?)\n    \},", js, re.S)
    assert mo and "this.flags.qb_traffic_enabled" in mo.group(1), \
        "qb_traffic_chart.js 缺 qbTrafficOn 功能总门单点(抽屉流量页签/组右键菜单项的 v-if 门)"
    mo = re.search(r"qbHistEntryOn\(\) \{\n(.*?)\n    \},", js, re.S)
    assert mo, "qb_traffic_chart.js 缺 qbHistEntryOn 入口门单点"
    body = mo.group(1)
    assert "this.flags.qb_traffic_enabled" in body and "this.todayTraffic" in body, \
        "入口门必须同时消费 flags.qb_traffic_enabled 与今日流量面板(挂点本体)"
    # 入口按钮: v-if 门 + 面板内并列(TM 历史入口同组)。类名自 S6(计划 26-11-14-0041)起带
    # 键帽挂点类(.aq-kbd-host 角标定位 + .sb-top/.sb-left 栏顶空带落位) —— 断言按前缀匹配, 别再写死整串
    assert 'v-if="qbHistEntryOn"' in statusbar and re.search(r'class="sb-qb\b', statusbar), \
        "statusbar 缺 qB 入口按钮(v-if 门是 P5 验收的静态锚)"
    today_blk = re.search(r'<template v-if="todayTraffic">(.*?)</template>', statusbar, re.S)
    assert today_blk and re.search(r'class="sb-qb\b', today_blk.group(1)), \
        "qB 入口必须挂在今日流量面板组内(挂点 = 今日流量面板, plan §07 表)"

    # 2. uPlot 断线语义 + 悬停取值对齐
    assert js.count("spanGaps: false") == 2, "上行/下行两 series 都必须显式 spanGaps=false(§5.2)"
    assert "setCursor" in js and "qbHistHoverIdx" in js, "缺 uPlot setCursor -> 悬停取值通道"
    assert "_qbPointsToData" in js and "function _qbPointsToData" in js, \
        "缺栅格重建纯函数(模块级单例, 供 node 单测)"
    # 容器 resize 自适应(便签 26-10-04-0134): 建图宽度一次取定后画布不重算 —— 宿主必须挂
    # ResizeObserver, 宽度变了 uPlot setSize 重画; _qbChartDestroy 必须断开(不留对旧宿主的观察);
    # 回调要有自摘/0 宽守卫(挂点 DOM 随 v-if 拆除后 RO 报 0 宽, setSize(0) 会把图画没)
    assert "new ResizeObserver(" in js, "qb_traffic_chart.js 缺宿主 ResizeObserver(resize 后画布不重算)"
    assert "u.setSize(" in js, "qb_traffic_chart.js resize 回调缺 uPlot setSize 重画"
    destroy_blk = re.search(r"_qbChartDestroy\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert destroy_blk and "disconnect()" in destroy_blk.group(1), \
        "_qbChartDestroy 必须断开 ResizeObserver(图已销毁还观察旧宿主)"
    assert "host.isConnected" in js and "w > 0" in js, \
        "ResizeObserver 回调缺自摘/0 宽守卫(挂点拆除后 RO 报 0 宽, 不得对旧宿主 setSize)"
    # 有 node 时真跑 null 断线语义电池(无 node 静默跳过, 不引入 skip)
    node = shutil.which("node")
    if node:
        proc = subprocess.run(
            [node, "-e", _NODE_STDIN_WRAPPER,
             os.path.join(shared, "qb_traffic_chart.js")],
            input=_NODE_QB_TRAFFIC_PROBE,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace"
        )
        assert proc.returncode == 0, f"_qbPointsToData node 电池跑挂: {proc.stderr.strip()}"
        report = json.loads(proc.stdout.strip().splitlines()[-1])
        assert report["failed"] == [], f"null 断线语义电池 {report['ok']}/{report['total']} 过, 失败: {report['failed']}"

    # 3. 三主题登记链 + 接线(2026-10-04: 抽屉落点上提 app 级 -> dock.html 分片)
    for ui in _UI_ALL:
        mf = _ui_manifest(ui)
        assert "/shared/tpl/dock.html" in [p["src"] for p in mf["parts"]], f"{ui} 清单缺 dock.html 分片"
        assert "/shared/tpl/drawer.html" in [p["src"] for p in mf["parts"]], f"{ui} 清单缺 drawer.html 分片"
        assert "/shared/vendor/uPlot.iife.min.js" in mf["scripts"], f"{ui} 清单缺 uPlot vendor"
        assert "/shared/qb_traffic_chart.js" in mf["scripts"], f"{ui} 清单缺组件 mixin"
        assert os.path.isfile(os.path.join(STATIC_ROOT, "shared", "vendor", "uPlot.iife.min.js")), \
            "uPlot.iife.min.js 不在盘上(404 = 整页停在错误占位)"
    assert 'class="drawer-dock"' in dock_tpl, "dock.html 缺 .drawer-dock 落点(boot 会 fail-fast)"
    assert "app.mixin(window.AQB_QB_TRAFFIC)" in app_js, "app.js 未注入 AQB_QB_TRAFFIC(整块功能静默消失)"
    # 三挂点并入抽屉后, Esc/escBusy 单点写 drawerVisible(dialogs.js + lifecycle.js 两处同步):
    # 面板 DOM 已退场(不在主内容页)时不吃 Esc —— 那条 Esc 要留给当前页面(设置页退回首页)
    assert "this.drawerVisible ||" in dialogs_js, \
        "escBusy 名单缺抽屉项(drawerVisible; 抽屉承载流量图, 与 Esc 退栈链两处同步纪律)"
    assert "else if (this.drawerVisible) this.closeDrawer();" in lifecycle_js, \
        "Esc 退栈链缺抽屉分支(种子详情与流量图共用 closeDrawer; 判据必须是 drawerVisible)"
    # 两图同开时的退栈顺序: 历史流量弹层(.modal-mask, z-index 130)盖在停靠抽屉(80)之上,
    # 视觉最上层必须**先**被 Esc 关掉, 否则那次 Esc 会穿过遮罩去关底下被盖住的抽屉
    # (2026-10-06 报障: qB 口径流量图与历史流量图同开时 Esc 先关了抽屉 —— 顺序即视觉层叠)
    hist_at = lifecycle_js.find("else if (this.historyOpen) this.historyOpen = false;")
    drawer_at = lifecycle_js.find("else if (this.drawerVisible) this.closeDrawer();")
    assert 0 <= hist_at < drawer_at, \
        "Esc 退栈链顺序错误: 历史弹层(遮罩 130)必须先于抽屉(80)关闭, 否则两图同开时 Esc 穿过遮罩关错层"
    assert "this.drawer.open = false" in auth_js and "this._qbTeardown()" in auth_js, \
        "_logout 必须收起抽屉并 _qbTeardown(不留对 /api/traffic/qb/* 的后台请求)"
    assert "this.qbHistData = null" in auth_js and "this.qbGroupData = null" in auth_js \
        and "this.qbTorrentData = null" in auth_js, \
        "_logout 必须清三挂点数据(受保护内容同 historyOpen 先例)"

    # 4. CSS 三套 UI 成对(.qb-* 结构类 + .sb-qb 入口; tooltip/图例复用 .hist-* 不在此列)
    # 判据落在**最终生效面**(皮肤聚合 + shared 共用层, link 序): .qb-tabs 组件本体自
    # issue 26-10-20-2231 起收敛进 shared/console_hub.css(三皮肤逐条同, 单点一份),
    # 只读皮肤聚合会恒红; 用共用层兜住「三皮肤都吃到」这件事, 而 .qb-note/.qb-chart
    # 等仍由各皮肤自带(未收敛) —— 两处断言的语义因此都还是「三皮肤成对」。
    for css, name in (
        (_ui_css_effective("atlas"), "atlas 生效样式面(聚合 + shared)"),
        (_ui_css_effective("console"), "console 生效样式面(聚合 + shared)"),
        (_ui_css_effective("prism"), "prism 生效样式面(聚合 + shared)"),
        (_ui_css_effective("flux"), "flux 生效样式面(聚合 + shared)"),
    ):
        for rule, what in (
            (".qb-tabs button.active", "窗口切换激活态"),
            (".qb-note", "加载/空态"),
            (".qb-chart {", "图表容器(悬停 tooltip 定位锚)"),
            (".sb-qb {", "今日流量面板入口按钮"),
            (".drawer-body.is-traffic { display: flex;", "抽屉流量形态正文 flex 纵列"),
            (".drawer-body.is-traffic .qb-chart-host { height: 100%; }", "图高撑满抽屉可用高"),
        ):
            assert rule in css, f"{name} 缺 {rule}({what}) —— 三套 UI 必须成对改"

    # 5. 三挂点并入抽屉 + 低频轮询(plan §07 表 1/2/3 + 「轮询/取数」列)
    # 作用域表 = 三挂点单一描述源: 三作用域齐全, 各持 state 字段名/容器 ref/端点 url;
    # 2026-10-04 并入抽屉后三挂点建图落点统一 qbChartHost(同一时刻只渲染一个流量形态)
    assert js.count('host: "qbChartHost"') == 3, \
        "_QB_SCOPES 三挂点必须统一建图落点 ref=qbChartHost(抽屉内共用一段正文块)"
    assert 'url: (h, w) => "/api/traffic/qb/torrent/" + h + "?window=" + w' in js, \
        "单种作用域端点串漂移(/api/traffic/qb/torrent/{hash})"
    assert 'url: (k, w) => "/api/traffic/qb/group/" + k + "?window=" + w' in js, \
        "分组作用域端点串漂移(/api/traffic/qb/group/{key}; key 原样内插 = group_key_fingerprint 通道, 不自行编码)"
    # 单种挂点(§07 表 2): 种子详情头部「流量」页签 v-if 门 + drawer.js 接线三处
    assert 'v-if="qbTrafficOn"' in drawer_tpl and 'drawerTab(\'traffic\')' in drawer_tpl, \
        "drawer.html 缺「流量」页签按钮(v-if=qbTrafficOn 门 + drawerTab 入口)"
    assert 'tab === "traffic" && this.qbTrafficOn' in store_js and 'this._qbStreamStart("torrent")' in store_js, \
        "drawer_store.js _loadDrawerTab 缺流量页签分支(加载 + 起 SSE 流; W1 起取数在数据层; T4a 起主路径为流)"
    assert 'this._qbPollStop("torrent")' in store_js and 'this._qbStreamStop("torrent")' in store_js, \
        "drawer_store.js _stopDrawerPoll 缺流量轮询/流收口(关抽屉/切页签/换目标全走这里 = 关闭即停; W1 起在数据层)"
    assert 'last === "traffic" && !this.qbTrafficOn' in drawer_js, \
        "drawer.js 打开抽屉缺流量页签初值归一(功能关闭时上次停留页签须落回常规页)"
    # 全局/分组挂点: 组右键菜单项(v-if 门) + 抽屉流量形态(共用正文块/建图落点/关闭/窗口切换)
    # W3(计划 26-10-20-0024)起组右键菜单项改注册表单点(ctx_menu.js group 支): 门控与分派
    # 从模板文本搬到注册表定义(gate: "qb_traffic" / act: vm.openQbGroup(vm.menu.key))
    reg = open(os.path.join(shared, "ctx_menu.js"), encoding="utf-8").read()
    assert 'gate: "qb_traffic"' in reg and "vm.openQbGroup(vm.menu.key)" in reg, \
        "ctx_menu.js 缺组右键「qB 口径流量图」菜单项(注册表 gate: qb_traffic + menu.key 直用的 group_key_fingerprint 通道)"
    assert reg.count("vm.openQbGroup(vm.menu.key)") == 1, "组右键菜单项只能挂在单组菜单(多选/剧集菜单不得出现)"
    assert 'ctxItems(ctxMenuKind())' in ctx_menus, \
        "ctx-menus.html 行菜单必须 v-for 消费注册表(支名走 menu.js::ctxMenuKind() 单点; 回退静态直写 = 四支人肉奇偶复发)"
    assert 'v-if="qbTrafficActive"' in drawer_tpl and 'ref="qbChartHost"' in drawer_tpl \
        and 'qbCurSummary' in drawer_tpl, \
        "drawer.html 缺流量形态正文块(三挂点共用: qbTrafficActive 门 / 建图落点 / 汇总)"
    # W3(计划 26-10-11-2106): 头部外壳与「档位 + 纵轴」控件组自 drawer.html 收进组件模板 ——
    # 口径一字不变(三挂点控件齐全 / 标题取 qbTrafficTitle), 断言面换到组件模板与调用点。
    # !建图落点 ref="qbChartHost" 仍**必须**留在 drawer.html(壳模板): _qbChartBuild 取宿主走
    #   this.$refs[def.host], 而该 this 恒是根实例(Vue 的 $refs 只在声明它的实例上登记) ——
    #   搬进组件 = 图永远不画且无报错, 见 tpl/drawer.html 流量正文段的长注与计划 §05 W3「落地」。
    # 26-10-20-2231: 两组分段钮改 <aq-seg> 数据驱动, 按钮本体不再逐个写死在模板里 ——
    # 判据从「模板里有这几个回调」升级为「模板把两组的 items/value/pick 都接到 $root 单点」。
    assert ':on-pick="$root.qbSetWindow"' in head_tpl and ':on-pick="$root.qbSetYAxisMode"' in head_tpl, \
        "tpl/drawer-head.html 的 <aq-qb-ctl> 缺档位/纵轴控件(三挂点控件必须齐全)"
    assert '<aq-qb-ctl></aq-qb-ctl>' in drawer_tpl, \
        "drawer.html 缺 <aq-qb-ctl> 挂点(流量形态头部中部与种子流量页签统计栏各一个)"
    assert 'drawerIsTraffic' in drawer_tpl and 'qbTrafficTitle' in drawer_tpl, \
        "drawer.html 缺流量形态头部调用点(形态判据 drawerIsTraffic + 标题取 qbTrafficTitle)"
    assert 'this.openDrawerTraffic("global", "")' in js and 'this.openDrawerTraffic("group", key)' in js, \
        "openQbHistory/openQbGroup 必须归一到 openDrawerTraffic(打开流量形态抽屉)"
    assert 'this._qbLoad(scope);' in js and 'this._qbStreamStart(scope);' in js, \
        "openDrawerTraffic 缺打开拉取 + 起 SSE 流(T4a: 主路径为流 + 30s 对账; GET 轮询骨架保留为降级态取数)"
    assert 'if (!this.qbTrafficOn || !key) return;' in js, "openQbGroup 缺 fail-closed 兜底门(入口 v-if 之外的加载路径)"
    # 低频轮询(§07; F7/26-11-15-1104 D6 起读 meta.sample_interval_s 生效采样间隔全窗统一,
    # 「低频轮询=桶宽」旧口径反转): [1.5s,600s] 夹取(配置校验界, A4 下界对齐 v3 采样间隔放宽
    # 后的真实下界; 上界自此纯防御) + 30s 兜底(缺键/非法 —— 旧缓存降级响应) + document.hidden
    # 跳过(对齐 drawer.js _startDrawerPoll 先例) + 关闭路径显式 clearInterval
    assert "_QB_POLL_FALLBACK_MS = 30000" in js and "_QB_POLL_MIN_MS = 1500" in js and "_QB_POLL_MAX_MS = 600000" in js, \
        "轮询间隔常量漂移(30s 兜底 / [1.5s,600s] 夹取界 = §06 配置校验边界, A4: 15000 -> 1500)"
    assert "Number(d && d.meta && d.meta.sample_interval_s)" in js, \
        "轮询节奏必须读 meta.sample_interval_s(F7/D6 全窗统一 —— 读回 interval_s(桶宽)即旧口径回潮)"
    assert "Math.min(_QB_POLL_MAX_MS, Math.max(_QB_POLL_MIN_MS, s * 1000))" in js, \
        "轮询间隔必须经 [1.5s,600s] 夹取(防御界)"
    assert "immediate: true," in js, \
        "流量轮询缺 immediate 首拍立即(F8/D4 —— 冷开首拍不再 arm 成 30s fallback 干等)"
    # 三判据(不活跃 / 页面隐藏 / 在途未落袋)语义不变, 书写形态 2026-10-22 再变一次: 轮询生命周期
    # 收敛进 polling.js 骨架(startPoll)—— 页面隐藏由骨架的**恒等守卫**兜(不再每处手写 document.hidden),
    # 在途互斥 + 悬挂兜底改为声明 `stall` / `mutex` 两个键。故这里按语义钉: 声明齐全 + 文件内零裸
    # 定时器(启停一律经骨架); 细分行为(未悬挂挡拍 / 悬挂放行 / 抽屉侧同口径)由
    # test_frontend_qb_traffic_load_stall_fallback 与 test_frontend_poll_skeleton_single_point 逐拍钉住。
    assert "this.startPoll(`qb:${scope}`, {" in js, \
        "流量轮询必须走骨架 startPoll 单点(文件内不得再手写 setInterval/clearInterval 启停)"
    assert "guard: () => _QB_SCOPES[scope].active(this)," in js, \
        "流量轮询缺「图还活跃」守卫声明(页面隐藏由骨架恒等守卫兜, 但活跃判据要自己声明)"
    assert "stall: () => this[_QB_SCOPES[scope].loading]," in js and "mutex: true," in js, \
        "流量轮询缺在途互斥 / 悬挂兜底声明(判据退回裸早退 = loading 卡死即永久挡拍, issue 26-10-16-0954)"
    # 定时器白名单(S3 起唯一例外 = 面板状态行 1s 时钟 _qbFxClock: 开面板装 / 关面板与
    # beforeUnmount 双清 —— 非轮询定时器, 显示面专用; 轮询定时器仍一律收口骨架 _polls 表,
    # 文件内出现第二处裸写定时器即回潮):
    assert js.count("setInterval(") == 1 and js.count("clearInterval(") == 2 \
        and "setInterval(() => { this.fxNow = Date.now(); }, 1000)" in js \
        and js.count("clearInterval(this._qbFxClock)") == 2, \
        "qb_traffic_chart.js 定时器白名单: 唯一裸写 = 面板状态行 1s 时钟(_qbFxClock, 配对启停); " \
        "轮询启停收口到骨架, 手柄在 _polls 表, 第二处裸写定时器即回潮"
    # 关闭路径统一收口(2026-10-04): closeDrawer 收抽屉即 _qbTeardown(停三挂点轮询 + 销毁三挂点图)
    assert "this._qbTeardown();" in drawer_js, \
        "drawer.js 缺 _qbTeardown 调用(关抽屉/换形态时轮询与图不停, P5 验收)"
    teardown_blk = re.search(r"_qbTeardown\(\) \{\n(.*?)\n    \},", js, re.S)
    assert teardown_blk and "this._qbPollStop(s)" in teardown_blk.group(1) \
        and "this._qbChartDestroy(s)" in teardown_blk.group(1), \
        "_qbTeardown 必须停三挂点轮询并销毁三挂点图(单点收口)"
    # 静默续拉(2026-10-04 修「每隔几秒闪一次」; 2026-10-05 补齐空态/错误态): 续拉对用户不可见 ——
    # loading 空态只在「本作用域尚无任何落袋结果」时接管正文(判据 qbCurPending 三合一 = loading +
    # 无数据 + 无错误), 数据落袋走 setData 原地快路(destroy+new uPlot 清屏一帧), 换肤因 canvas 色
    # 烘焙必须先销毁再整图重建(setData 不换色)。2026-10-04 那版只门了「有图」一态
    # (!qbCurPoints.length): 空数据集的空态文案与错误文案仍被每个轮询周期的 loading 顶掉一帧
    # (真机报「流量图闪烁 暂无…」), 判据因此改为按「有无落袋结果」而不是按「有无点」。
    assert 'v-if="qbCurPending"' in drawer_tpl, \
        "drawer.html loading 空态必须门在 qbCurPending 上(按有无落袋结果而不是有无点: 空态/错误态被接管 = 每个轮询周期闪一次)"
    pending_blk = re.search(r"qbCurPending\(\) \{\n(.*?)\n    \},", js, re.S)
    assert pending_blk and "this.qbCurLoading && !this.qbCurData && !this.qbCurError" in pending_blk.group(1), \
        "qbCurPending 必须三合一(loading + 无数据 + 无错误): 少任一项都有一种既有状态(图/空态/错误)被续拉顶掉"
    load_blk = re.search(r"async _qbLoad\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert load_blk, "qb_traffic_chart.js 缺 _qbLoad(取数单点)"
    # R5#182: loadQbHistory「P5a 兼容别名」零调用死代码已删(全快照 grep 仅定义一处, 入口全走
    # openQbHistory/openDrawerTraffic) —— 反向钉防复活: 复活即与 _qbLoad 双写取数入口
    assert "loadQbHistory" not in js, \
        "qb_traffic_chart.js 残留 loadQbHistory 兼容别名(R5#182 已删的死代码, 复活即双写取数入口)"
    load_body = load_blk.group(1)
    assert load_body.index("await this.api(") < load_body.index('this[def.error] = "";') \
        and load_body.index("this[def.data] = data;") < load_body.index('this[def.error] = "";'), \
        "错误态只允许在**成功落袋**分支清(发请求前清 = 续拉把错误文案换成 loading/空态再换回 = 每个轮询周期闪一次)"
    # 取数有效性不变量(3)(计划 26-11-22-0858): 发射时快照窗口名, 成败两路 stale 判据都带窗口
    # 分量 —— 旧窗口在途响应不得覆盖新窗数据(换窗竞态: 1m 选择下整列呈旧窗跨度 = x 向压缩)。
    assert "const w0 = this[def.window];" in load_body \
        and load_body.index("const w0 = this[def.window];") < load_body.index("await this.api(") \
        and load_body.count("def.stale(this, ctx) || this[def.window] !== w0") == 2, \
        "_qbLoad 必须发射时快照窗口名(先于 await —— 快照挪 await 后 stale 恒等判真)且成败两路" \
        " stale 判据都带窗口分量(旧窗口在途响应落袋 = 换窗竞态回潮)"
    assert "prev.setData([data.xs, data.up, data.dl]);" in js and "prev.root.parentElement === host" in js, \
        "qb_traffic_chart.js 缺 setData 原地快路(每次轮询 destroy+new uPlot 清屏 = 每隔一个轮询周期闪一次; 尾锚显式视口: 三列原样落袋 + 判定帧显式视口)"
    theme_blk = re.search(r"_qbOnThemeChange = \(\) => \{\n(.*?)\n        \};", js, re.S)
    assert theme_blk and theme_blk.group(1).find("this._qbChartDestroy(s)") < theme_blk.group(1).find("this._qbChartBuild(s)"), \
        "换肤处理器必须先 _qbChartDestroy 再 _qbChartBuild(canvas 色建图时烘焙, setData 快路不换色)"
    # FX-29 软切换落定登记(2026-10-04 修「流量页签单击换行『正在加载…』挂死」): 换目标软切换的
    # 待到集合含 "traffic"(_drawerWaitSources 通用分支), 但 _drawerDone 只有 detail/trackers/
    # files/peers 四个 fetcher 在调 —— _qbLoad 落袋不登记则集合永不清空, drawer.switching 遮罩
    # 挂死盖住图(双击走 openTorrentDrawer 整体重置不经待到集合, 只有单击跟随软切换踩中)
    assert 'if (scope === "torrent") this._drawerDone("traffic", ctx, 0);' in js, \
        "qb_traffic_chart.js _qbLoad 落袋必须登记 FX-29 落定(_drawerDone('traffic')), 否则软切换遮罩等一个永不到手的源挂死"
    wait_blk = re.search(r"_drawerWaitSources\(tab\) \{\n(.*?)\n    \},", store_js, re.S)
    assert wait_blk and 'return ["detail", tab]' in wait_blk.group(1), \
        "drawer_store.js _drawerWaitSources 通用分支必须覆盖 traffic 页签(与 _qbLoad 的落定登记成对, 拆开即挂死; W1 起在数据层)"
    # state.js 根选项显式建字段(Vue 响应式前置, frontend-split 纪律)
    for field in (
        "qbTorrentWindow", "qbTorrentData", "qbTorrentLoading", "qbTorrentError", "qbTorrentHoverIdx",
        "qbTorrentHoverLeft", "qbGroupKey", "qbGroupName", "qbGroupWindow", "qbGroupData", "qbGroupLoading",
        "qbGroupError", "qbGroupHoverIdx", "qbGroupHoverLeft"
    ):
        assert re.search(rf"^\s+{field}: ", state_js, re.M), f"state.js 缺 {field} 初值(根选项显式建字段)"
    assert 'kind: "seed", scope: ""' in state_js, \
        "state.js drawer 缺 kind/scope 初值(抽屉双形态, vue-reactivity 前置)"

    # 6. 缺口三态文案与空态(plan 26-10-04-0721 §05, P4): 三皮肤共用 shared/tpl/drawer.html 与
    # shared/qb_traffic_chart.js(登记链已在上面第 3 点逐皮肤钉住), 文案单点改动三皮肤同时
    # 生效 —— 这里钉文案本体 + 触发判据 + 旧文案退场, 不逐皮肤重复
    assert 'v-if="qbCurHover.up + qbCurHover.dl === 0">0 B/s · 空闲/做种</span>' in drawer_tpl, \
        "悬停 0 桶缺状态行(空闲段 z 派生 (0,0) 真实观测点, 必须与 null 缺口可辨; 速率行照旧)"
    # 2026-10-30 按区段改: 文案离开模板收进 computed 单点 qbCurGapText(按「区段 × 作用域」
    # 输出)。plan 26-10-04-0721 §05 当年「两态区分依赖可选 API 形状增强, 拍板不做」随之作废
    # —— 新判据不需要任何 API 增强, 只用本帧 points 的数据链边界。
    for gap_txt in ("该时段无此种子数据", "该时段无该分组数据", "该时段无数据", "采样中断 · 该时段无数据"):
        assert gap_txt in js, f"缺口悬停文案缺: {gap_txt}(应在 qbCurGapText 单点内)"
    assert "<span>{{ qbCurGapText }}</span>" in drawer_tpl, \
        "悬停缺口文案必须引用 qbCurGapText 单点(webui.md 单点口径: 模板不得内联重算)"
    assert "无采样 · 程序未运行或 qB 断连" not in drawer_tpl and "无采样 · 程序未运行或 qB 断连" not in js, \
        "旧合并文案必须退场(对所有 null 一视同仁归因为「qB 断联」; 评注里也不得留原文, 免得 grep 误命中)"
    assert "断线 · 无数据" not in drawer_tpl, "旧缺口文案「断线 · 无数据」必须退场"
    # 2026-10-08 版式改(用户动议): 两处 hint 全移除 —— 图下那行独立图例(含口径注释)并入统计栏,
    # 口径说明不再以常驻文案出现(信息在悬停 tooltip 里给)。原「两处 hint 同步」的守阵随之退役,
    # 改为钉「文案已退场」+「图例已入统计栏」+「档位/纵轴控件已上提头部」三条新口径。
    assert "缺口 = 无采样" not in drawer_tpl and "悬停查看详情" not in drawer_tpl, \
        "图例 hint 两处(工具条 + 图例)已按用户要求全部移除(2026-10-08 版式改), 不得复现"
    assert "断线处不连线" not in drawer_tpl, "旧图例 hint「断线处不连线」必须退场"
    # 版式改结构钉住: 1. 图例(上行/下行)在统计栏 .hist-summary 内, 不再是独立的 .hist-legend 行;
    # 2. 档位/纵轴控件在图下统计栏 .qb-statctl 内(2026-10-16 版式改: 流量形态头部不再挂控件,
    # 全局/分组与种子流量图对齐 —— 头部调用点必须**不再**接 <aq-qb-ctl>)
    # W3(计划 26-10-11-2106): 头部外壳收进 <aq-drawer-head>; 2026-10-16 起控件组唯一挂点 =
    # 统计栏, 头部调用点退回空插槽(仅标题 + 关闭钮)。
    traffic_call = re.search(r'<aq-drawer-head v-if="drawerIsTraffic"[^>]*>(.*?)</aq-drawer-head>', drawer_tpl, re.S)
    assert traffic_call and '<aq-qb-ctl>' not in traffic_call.group(1), \
        "流量形态头部不得再挂档位/纵轴控件组(2026-10-16 版式改: 与种子流量图对齐, 控件统一落图下统计栏)"
    assert 'class="qb-tabs"' in head_tpl and 'class="qb-tools"' in head_tpl, \
        "<aq-qb-ctl> 缺 .qb-tabs/.qb-tools(控件组的唯一实现)"
    # 2026-10-09 第 2 轮(用户动议): 种子流量图(kind === "seed" + tab === "traffic")的档位/纵轴
    # 控件组**从种子头部挪走** —— 头部已承载五页签导航 + 模板切换器, 13 档再并进去太挤、窄视口下
    # 会变形; 改落**图下统计栏** .hist-summary, 排在「下载累计」之后(用户: 「即『下载累计』后」)。
    seed_call = re.search(r'<aq-drawer-head v-else[^>]*>(.*?)</aq-drawer-head>', drawer_tpl, re.S)
    assert seed_call and 'qb-statctl' not in seed_call.group(1) \
        and 'qb-headctl' not in seed_call.group(1) and 'aq-qb-ctl' not in seed_call.group(1), \
        "种子头部不得再挂流量档位/纵轴控件组(2026-10-09 第 2 轮: 已改落图下统计栏, 头部保持单行 44px)"
    stat_blk = drawer_tpl[drawer_tpl.index('class="hist-summary"'):drawer_tpl.index('种子详情形态正文(五页签)')]
    assert 'class="qb-statctl"' in stat_blk and '<aq-qb-ctl></aq-qb-ctl>' in stat_blk, \
        "档位/纵轴控件组必须落在图下统计栏 .hist-summary 内(2026-10-09 第 2 轮; 2026-10-16 起为唯一挂点; W3 起经 <aq-qb-ctl>)"
    # 2026-10-16 版式改: 控件组不再按 scope 分叉 —— 三挂点(全局/分组/单种)统一落统计栏且恒渲染
    # (本段整体已在 qbTrafficActive 正文内), 「torrent 专属门」不得回潮。
    assert '<div v-if="qbCurScope === \'torrent\'" class="qb-statctl">' not in drawer_tpl \
        and '<div class="qb-statctl">' in stat_blk, \
        "统计栏控件组必须恒渲染(2026-10-16 三挂点统一), 不得再门在 qbCurScope === 'torrent'"
    # 落点次序(用户口径「即『下载累计』后」): 图例 → 窗口 N 点 → 上传累计 → 下载累计 → 控件组
    _order = [stat_blk.index(k) for k in ("hs-leg", "窗口", "上传累计", "下载累计", "qb-statctl")]
    assert _order == sorted(_order), \
        "统计栏次序必须为 图例 → 窗口 N 点 → 上传累计 → 下载累计 → 档位/纵轴控件组"
    assert 'hs-leg' in stat_blk and '上传' in stat_blk and '下载' in stat_blk, \
        "统计栏(.hist-summary)必须含上传/下载图例(.hs-leg), 且排在「窗口 N 点」之前"
    # 口径注解(2026-10-09 第 3 轮, 用户动议): 常驻文案退场, 改为两个累计读数的悬浮提示。
    # title 走全局断供管道(ui_feedback.js 落 DOM 即迁 data-aq-tip), 文案单点仍是 qbCurSummaryHint。
    assert stat_blk.count(':title="qbCurSummaryHint"') == 2, \
        "「上传累计 / 下载累计」两处都要挂口径注解的悬浮提示(文案单一来源 qbCurSummaryHint)"
    assert 'class="hist-hint"' not in drawer_tpl, \
        "统计栏常驻口径文案(.hist-hint)必须退场(已改为两个累计读数的 tooltip; 弹层 popovers.html 里那处是另一用途)"

    # W3(计划 26-10-11-2106): 「两处控件组逐字同源」升级为「只有一处实现」—— 旧写法是两份复写
    # + 本处的字符串比对守阵(坑档 drawer-multi-form-hosts 的处置条: 无 partial 机制只能复写,
    # 复写必须逐字同源并加守阵); 本仓库现在有 partial 了(Vue 组件), 故改钉单点: 控件组标记在
    # 面板模板层只出现一次(在 tpl/drawer-head.html 的 <aq-qb-ctl> 里), drawer.html 只剩一个挂点
    # (图下统计栏; 2026-10-16 起头部挂点退役)——
    # 谁把控件抄回 drawer.html(复写回潮)即红, 覆盖强度不降反升(单点强于同源)。
    assert drawer_tpl.count('class="qb-tabs"') == 0 and drawer_tpl.count('class="qb-tools"') == 0, \
        "drawer.html 仍手写档位/纵轴控件组(复写回潮: 控件组只有 <aq-qb-ctl> 一份实现)"
    assert head_tpl.count('class="qb-tabs"') == 1 and head_tpl.count('class="qb-tools"') == 1, \
        "<aq-qb-ctl> 模板必须恰一份 .qb-tabs 与 .qb-tools(控件组的唯一实现)"
    assert drawer_tpl.count("<aq-qb-ctl></aq-qb-ctl>") == 1, \
        "控件组唯一挂点(图下统计栏)必须接 <aq-qb-ctl>(2026-10-16 起头部挂点退役, 恰此一处)"
    assert 'class="hist-legend"' not in drawer_tpl, \
        "独立的图例行(.hist-legend)必须退场: 上行/下行图例已并入统计栏 .hist-summary"
    assert '暂无该种子的 qB 口径流量数据(从未产生传输采样)' in js, \
        "单种空态文案未收窄为「从未产生传输采样」(plan §03.3 拍板: 空闲不再产生空态; " \
        "2026-10-30 起与缺口悬停同口径 —— 只陈述采样条件, 不替用户归因)"
    assert "暂无该分组的 qB 口径流量数据(成员产生传输采样期间才有数据)" in js, \
        "分组空态文案未改中性口径(旧句归因于「成员活跃传输期间」)"
    assert "暂无 qB 口径流量数据(该时段无任何采样)" in js, \
        "全局空态文案未改中性口径(旧句归因于「程序运行期间」, 程序在跑而该作用域无数据时是错的)"
    assert "累计为窗口内增量(无数据期不计)" in js, \
        "累计注解未改中性口径(「断线期」是归因, 「无数据期」是事实)"
    assert "仅活跃传输期间有采样" not in js, \
        "旧单种空态文案必须退场(空闲段现在是 0 平线, 空态语义只剩从未传输)"


def test_frontend_qb_traffic_window_persist_and_single_source():
    """流量图「视图选择」持久化 + 窗口档位单点(2026-10-05, 拍板粒度: 全局单独 / 组与种子共用)

    背景: 窗口档位(13 档)此前只活在 state.js 根 data 里, 刷新即回默认 24h —— 视图选择是
    用户意图, 该像 drawerTab / view / page 一样落 localStorage。三条**静默**失效形态钉住:
    1. 档位清单单点: QB_WINDOW_NAMES 十三档(与后端 traffic_qb.WINDOW_NAMES 逐字一致)是
       展示(模板 v-for 走 qbWindowNames computed)/ 前后切换(qbCycleWindow)/ 持久化校验
       (qbInitialWindow)三处唯一来源 —— 任一处再硬编码就会与后端校验漂移(非法档 400);
    2. 持久化粒度: 全局一份(autoqb.ui.qbWinGlobal), 分组与种子共用一份(autoqb.ui.qbWinShared);
       键按 scope 单点分派(qbWinStoreKey); 初值 qbInitialWindow 只认合法档位(坏值/无存储回落
       默认); 换窗即落盘(_qbSetWindow -> persistQbWindow)且写失败吞异常(与 persistDrawerTab
       同纪律);
    3. 装载序: 初值函数定义在 qb_traffic_chart.js, 该文件在全部皮肤(_UI_ALL)的 tpl-manifest 里
       均排在 state.js 之前(逐份断言)—— 否则 state.js 的 data() 调它时未定义, 整页启动即白屏。"""
    from auto_qb.webui.server.traffic_qb import WINDOW_NAMES  # noqa: PLC0415

    shared = os.path.join(STATIC_ROOT, "shared")
    js = open(os.path.join(shared, "qb_traffic_chart.js"), encoding="utf-8").read()
    state_js = open(os.path.join(shared, "state.js"), encoding="utf-8").read()
    drawer_tpl = open(os.path.join(shared, "tpl", "drawer.html"), encoding="utf-8").read()
    # W3(计划 26-10-11-2106): 档位/纵轴控件组的唯一实现(<aq-qb-ctl>)与头部外壳住在这里
    head_tpl = open(os.path.join(shared, "tpl", "drawer-head.html"), encoding="utf-8").read()
    # R8(修复轮): 数值面板分片(状态行展示值的裸插值消费面, 见下方 computed 落位守阵)
    fx_tpl = open(os.path.join(shared, "tpl", "fx-panel.html"), encoding="utf-8").read()

    # 1. 档位清单单点 + 与后端逐字一致 + 展示面走 computed(模板不再硬编码)
    m = re.search(r"const QB_WINDOW_NAMES = \[(.*?)\];", js, re.S)
    assert m, "qb_traffic_chart.js 缺 QB_WINDOW_NAMES 单点(档位清单)"
    names = re.findall(r'"([^"]+)"', m.group(1))
    assert tuple(names) == tuple(WINDOW_NAMES), \
        f"前端档位清单与后端 traffic_qb.WINDOW_NAMES 漂移: 前端 {names} / 后端 {list(WINDOW_NAMES)}"
    assert 'QB_WINDOW_DEFAULT = "24h"' in js, "缺 QB_WINDOW_DEFAULT(初值 / 非法档回落值)"
    assert re.search(r"qbWindowNames\(\) \{\n\s*return QB_WINDOW_NAMES;", js), \
        "qbWindowNames computed 必须直返 QB_WINDOW_NAMES(模板 v-for 的唯一来源)"
    # W3(计划 26-10-11-2106): 档位按钮自 drawer.html 收进 <aq-qb-ctl> 组件模板(两挂点共用一份
    # 实现), 故登记面换成组件模板 —— 口径不变(展示面走 computed, 不硬编码档位清单)。
    # 26-10-20-2231: 模板侧再降一层 —— 按钮本体也交给 <aq-seg>, 模板只交 items/value/pick;
    # 展示面仍只吃 computed(qbWindowTabs 投影自 QB_WINDOW_NAMES + qbWindowLabel), 零硬编码。
    assert ':items="$root.qbWindowTabs"' in head_tpl and ':value="$root.qbCurWindow"' in head_tpl, \
        "tpl/drawer-head.html 的 <aq-qb-ctl> 窗口按钮必须吃 qbWindowTabs + qbCurWindow(经 $root 回调根实例)"
    assert re.search(r"qbWindowTabs\(\) \{\n\s*return QB_WINDOW_NAMES\.map\(", js), \
        "qbWindowTabs 必须投影自 QB_WINDOW_NAMES(档位展示面仍只有一份清单)"
    assert 'v-for="w in qbWindowNames"' not in drawer_tpl and "v-for=\"w in ['1m'" not in drawer_tpl, \
        "drawer.html 仍手写档位按钮/硬编码档位清单(复写回潮: 控件组只有 <aq-qb-ctl> 一份实现)"
    # 前后切换: 按单点序定位(非法档回落默认) + 端点夹取不环绕 + 走 qbSetWindow 单点
    cyc = re.search(r"qbCycleWindow\(delta\) \{\n(.*?)\n    \},", js, re.S)
    assert cyc, "qb_traffic_chart.js 缺 qbCycleWindow(窗口前后切换落点)"
    cb = cyc.group(1)
    assert "QB_WINDOW_NAMES.indexOf(cur)" in cb and "QB_WINDOW_NAMES.indexOf(QB_WINDOW_DEFAULT)" in cb, \
        "切换必须按 QB_WINDOW_NAMES 定位当前档(非法档回落默认)"
    assert "Math.min(QB_WINDOW_NAMES.length - 1, i + delta)" in cb and "Math.max(0," in cb, \
        "切换必须端点夹取(从「全部」环绕回「1分」是惊扰)"
    assert "this.qbSetWindow(next)" in cb, "切换必须走 qbSetWindow 单点(重拉 + 轮询重排 + 落盘一体)"
    assert "if (!s) return;" in cb, "无流量形态(qbCurScope 空)必须零副作用"

    # 2. 持久化粒度 + 键单点 + 初值校验 + 换窗落盘
    assert 'QB_WIN_STORE_KEY_GLOBAL = "autoqb.ui.qbWinGlobal"' in js, "缺全局窗口存储键"
    assert 'QB_WIN_STORE_KEY_SHARED = "autoqb.ui.qbWinShared"' in js, "缺共用窗口存储键(组/种子)"
    key_fn = re.search(r"function qbWinStoreKey\(scope\) \{\n(.*?)\n\}", js, re.S)
    assert key_fn and 'scope === "global" ? QB_WIN_STORE_KEY_GLOBAL : QB_WIN_STORE_KEY_SHARED' in key_fn.group(1), \
        "qbWinStoreKey 必须按 scope 分派(全局单独 / 其余共用一份)"
    init_fn = re.search(r"function qbInitialWindow\(scope\) \{\n(.*?)\n\}", js, re.S)
    assert init_fn, "缺 qbInitialWindow(窗口初值读取)"
    ib = init_fn.group(1)
    assert "localStorage.getItem(qbWinStoreKey(scope))" in ib and "QB_WINDOW_NAMES.includes(v)" in ib, \
        "初值必须读存储且只认合法档位(坏值回落默认)"
    assert "return QB_WINDOW_DEFAULT;" in ib and "catch" in ib, "初值读取失败必须吞异常回落默认"
    setw = re.search(r"async _qbSetWindow\(scope, w\) \{\n(.*?)\n    \},", js, re.S)
    assert setw and "this.persistQbWindow(scope, w);" in setw.group(1), \
        "换窗必须落盘(_qbSetWindow -> persistQbWindow)"
    persist = re.search(r"persistQbWindow\(scope, w\) \{\n(.*?)\n    \},", js, re.S)
    assert persist and "localStorage.setItem(qbWinStoreKey(scope), w)" in persist.group(1) \
        and "catch" in persist.group(1), "persistQbWindow 必须写键单点且吞写入异常(与 persistDrawerTab 同纪律)"
    # state.js 三字段按 scope 取初值(全局单独 / 组与种子共用同一键)
    assert 'qbHistWindow: qbInitialWindow("global")' in state_js, "state.js 全局窗口初值未接持久化"
    assert 'qbTorrentWindow: qbInitialWindow("torrent")' in state_js, "state.js 种子窗口初值未接持久化"
    assert 'qbGroupWindow: qbInitialWindow("group")' in state_js, "state.js 分组窗口初值未接持久化"
    # 数值面板持久化(R8, plan 26-11-12-1139 §05.5): state.js 显式建 fxPanel/fx 字段(根选项显式建
    # 字段纪律, undefined 是非响应式盲区)并接 qbInitialFx 初值 —— 默认值/逐字段校验/键单点在
    # qb_traffic_chart.js 属主三件套(同 qbInitialWindow 范式), 行为面由 test_frontend_qb_fx_store_and_sanitize_battery 真跑
    assert "fx: qbInitialFx()" in state_js, "state.js fx 初值未接 qbInitialFx(持久化 autoqb.ui.qbFx 未接线)"
    assert "fxPanel: { visible: false, x: 0, y: 0, alt: false }" in state_js, \
        "state.js 缺 fxPanel 显式建字段(右键浮层视图态, 非响应式盲区)"
    # R8 修复轮: 状态行展示值必须住 computed 块 —— fx-panel.html 裸插值展示值不加括号, 落
    # methods 域会被 toDisplayString 渲染成函数源码字符串(首轮 blocker 的回潮形态, 静态面零
    # 引用即无测试变红, 故钉落位)。判据 = 定义名恰出现 1 次且夹在 computed: { 与 mounted() {
    # 之间(mixin 结构里 methods 在 mounted 之后, 落 methods 即越过 mounted 界)。
    # F6(plan 26-11-14-1313): 采样显示改走 qbFxSampleText 两值口径(sample_interval_s ≠
    # interval_s 时「X s · 桶宽 Y s」), qbFxPeriodS 退居其相等/缺失回落值 —— 两者同钉落位。
    comp_start = js.index("computed: {")
    mounted_at = js.index("mounted() {")
    for name in ("qbFxPeriodS", "qbFxBeatMs", "qbFxSampleText"):
        n_def = js.count(name + "()")
        assert n_def == 1, f"qb_traffic_chart.js 里 {name}() 应恰出现 1 次(现 {n_def} 次, 多半是模板/注释带出了带括号引用)"
        assert comp_start < js.index(name + "()") < mounted_at, \
            f"{name} 不在 computed 块(computed: {{ 与 mounted() {{ 之间) —— 回潮到 methods 即复现" \
            "「状态行渲染函数源码」blocker"
    assert "{{ qbFxSampleText }}" in fx_tpl and "{{ qbFxBeatMs }}" in fx_tpl, \
        "fx-panel.html 状态行必须裸插值展示值 computed(不加括号; F6 采样两值口径走 qbFxSampleText)"
    assert "qbFxPeriodS(" not in fx_tpl.replace("{{ qbFxPeriodS }}", "") \
        and "qbFxBeatMs(" not in fx_tpl.replace("{{ qbFxBeatMs }}", "") \
        and "qbFxSampleText(" not in fx_tpl.replace("{{ qbFxSampleText }}", ""), \
        "fx-panel.html 不得带括号调用展示值(qbFxSampleText/qbFxBeatMs 是 computed 不是方法)"

    # 3. 装载序: qb_traffic_chart.js 必须排在 state.js 之前(初值函数在 state data() 时可用)
    for ui in _UI_ALL:
        scripts = _ui_manifest(ui)["scripts"]
        assert scripts.index("/shared/qb_traffic_chart.js") < scripts.index("/shared/state.js"), \
            f"{ui}: qb_traffic_chart.js 必须排在 state.js 之前(qbInitialWindow 定义处, 否则启动白屏)"


# 数值面板持久化 node 电池(R8, plan 26-11-12-1139 §05.5): qbInitialFx 读路径 + _qbFxSanitize
# 逐字段校验真跑(桩 localStorage; §09 四脏值场景: 错类型/未知枚举/v:0/空串)。无 node 静默跳过
# (与 _NODE_QB_TRAFFIC_PROBE 同口径, 不引入 skip)。
_NODE_QB_FX_PROBE = r"""
const fs = require("fs");
global.window = {};
const store = {};
const removed = [];
global.localStorage = {
  getItem: (k) => (k in store ? store[k] : null),
  setItem: (k, v) => { store[k] = String(v); },
  removeItem: (k) => { removed.push(k); delete store[k]; },
};
// 模块级 const 不随 sloppy eval 外泄(同 test_frontend_qb_traffic_scope_stale_polarity 的
// new Function 取出口径), 函数声明 qbInitialFx 可直接取
const { qbInitialFx, QB_FX_DEFAULTS, QB_FX_STORE_KEY } = new Function(
  fs.readFileSync(process.argv[1], "utf8") + "\nreturn { qbInitialFx, QB_FX_DEFAULTS, QB_FX_STORE_KEY };"
)();
const checks = [];
const D = QB_FX_DEFAULTS;
const KEY = QB_FX_STORE_KEY;
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);
// —— 读路径(qbInitialFx, §05.5): 坏 JSON / v:0 / 非对象根 / 空串 -> 整体回落默认 且 键保留 ——
checks.push(["无存储回落默认", eq(qbInitialFx(), D)]);
store[KEY] = "{oops";
checks.push(["坏 JSON 整体回落默认", eq(qbInitialFx(), D)]);
checks.push(["坏 JSON 键保留(不清键, 供诊断)", KEY in store && removed.length === 0]);
store[KEY] = JSON.stringify({ v: 0, impact: 1 });
let fx = qbInitialFx();
checks.push(["v:0 整体回落默认(不按缺省合并个别字段)", fx.impact === D.impact && fx.v === 1]);
checks.push(["v:0 键保留", KEY in store && removed.length === 0]);
store[KEY] = "[1,2]";
checks.push(["数组根整体回落", eq(qbInitialFx(), D)]);
store[KEY] = "";
checks.push(["空串整体回落", eq(qbInitialFx(), D)]);
checks.push(["读路径零 removeItem(永不删键)", removed.length === 0]);
// —— 逐字段校验(_qbFxSanitize): 场景 A 错类型 ——
// 数字字段给 null/布尔/数组: Number(null)===0 / Number(true)===1 的误收必须被拦下(缺省即默认)
store[KEY] = JSON.stringify({ v: 1, impact: null, particles: true, shiftRatio: [0.5],
  neon: "no", tail: 0, enabled: false, layers: { band: 1, scan: false } });
fx = qbInitialFx();
checks.push(["数值 null 回落默认(不得误收成 0)", fx.impact === D.impact]);
checks.push(["数值布尔回落默认", fx.particles === D.particles]);
checks.push(["数值数组回落默认", fx.shiftRatio === D.shiftRatio]);
checks.push(["布尔字符串/数字严格回落(类型也归位)", typeof fx.neon === "boolean" && fx.neon === D.neon
  && typeof fx.tail === "boolean" && fx.tail === D.tail]);
checks.push(["显式合法 false 保真(用户意图不被洗回)", fx.enabled === false && fx.layers.scan === false]);
// 场景 B 未知枚举与空串: 白名单外/空串一律逐字段回落
store[KEY] = JSON.stringify({ v: 1, ease: "bogus", palette: 42, shift: "", dual: "solo",
  tear: "chaos", echoSpan: "999" });
fx = qbInitialFx();
checks.push(["未知枚举/空串逐字段回落默认", fx.ease === "out" && fx.palette === "neon"
  && fx.shift === "smooth" && fx.dual === "both" && fx.tear === "linked" && fx.echoSpan === "auto"]);
// 场景 C clamp 边界: impact/particles 钳 [0,1], shiftRatio 钳 [0.2,1]; 边界值与数字串的取值面
store[KEY] = JSON.stringify({ v: 1, impact: 5, particles: -3, shiftRatio: 0.05 });
fx = qbInitialFx();
checks.push(["越界钳位(impact->1, particles->0, shiftRatio->0.2)", fx.impact === 1 && fx.particles === 0 && fx.shiftRatio === 0.2]);
store[KEY] = JSON.stringify({ v: 1, shiftRatio: 9 });
fx = qbInitialFx();
checks.push(["shiftRatio 越上界钳 1", fx.shiftRatio === 1]);
store[KEY] = JSON.stringify({ v: 1, impact: 0, particles: 1, shiftRatio: 0.2 });
fx = qbInitialFx();
checks.push(["clamp 边界值保真(0/1/0.2 合法)", fx.impact === 0 && fx.particles === 1 && fx.shiftRatio === 0.2]);
store[KEY] = JSON.stringify({ v: 1, impact: "0.9" });
checks.push(["数字串抢救(Number 可解析)", qbInitialFx().impact === 0.9]);
// 场景 D 未知键丢弃: 旧版本键残留的已删字段(如 scene/amp/tpl)读时清场
store[KEY] = JSON.stringify({ v: 1, scene: "x", amp: 2, tpl: 3 });
fx = qbInitialFx();
checks.push(["未知键静默丢弃(现建新对象)", !("scene" in fx) && !("amp" in fx) && !("tpl" in fx) && eq(fx, D)]);
// 合法值全字段保真(防校验器把合法手改值洗回默认)
store[KEY] = JSON.stringify({ v: 1, enabled: false, impact: 0.35, ease: "linear", palette: "glitch",
  particles: 0.5, neon: false, tail: false, shift: "instant", shiftRatio: 1, dual: "lead",
  tear: "random", echoSpan: "200", layers: { band: false, particles: false, scan: true, grade: false } });
fx = qbInitialFx();
checks.push(["合法值全字段保真", fx.enabled === false && fx.impact === 0.35 && fx.ease === "linear"
  && fx.palette === "glitch" && fx.particles === 0.5 && fx.neon === false && fx.tail === false
  && fx.shift === "instant" && fx.shiftRatio === 1 && fx.dual === "lead" && fx.tear === "random"
  && fx.echoSpan === "200" && fx.layers.band === false && fx.layers.particles === false
  && fx.layers.scan === true && fx.layers.grade === false]);
// layers 残缺(数组/缺键) -> 逐层回落默认(缺省即默认合并, §05.5 aside)
store[KEY] = JSON.stringify({ v: 1, layers: [] });
fx = qbInitialFx();
checks.push(["layers 数组根逐层回落默认", eq(fx.layers, D.layers)]);
store[KEY] = JSON.stringify({ v: 1, layers: { band: false } });
fx = qbInitialFx();
checks.push(["layers 缺键逐层补默认(其余三层)", fx.layers.band === false && fx.layers.particles === D.layers.particles
  && fx.layers.scan === D.layers.scan && fx.layers.grade === D.layers.grade]);
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""


def test_frontend_qb_fx_store_and_sanitize_battery():
    """数值面板持久化读路径 + 逐字段校验 node 电池(R8, plan 26-11-12-1139 §05.5)

    动效参数是单键 JSON 观感偏好, 手改/旧版本残留/隐私模式都会喂进脏值 —— §05.5 读纪律
    与 §09 面板探针(脏值回落)钉成行为面(无 node 静默跳过, 同 _NODE_QB_TRAFFIC_PROBE 口径):
    1. 读路径(qbInitialFx): 坏 JSON / v:0 / 数组根 / 空串 -> **整体**回落默认 且 **键保留**
      (不清键, 原始串留诊断; 全程零 removeItem —— 重置语义是写回默认不删键, 读路径更不许删);
    2. 逐字段校验(_qbFxSanitize): §09 四脏值场景 —— 错类型(数字字段喂 null/布尔/数组不得被
      Number() 误收成 0/1, 布尔字段喂字符串/数字类型也归位; 显式合法 false 保真)/未知枚举与
      空串逐字段回落/clamp 边界(impact/particles [0,1] 与 shiftRatio [0.2,1] 双侧越界, 边界值
      保真, 数字串 "0.9" 抢救)/未知键静默丢弃(旧版残留 scene/amp/tpl 现建新对象自然清场);
    3. 合法值全字段保真 + layers 残缺(数组根/缺键)逐层补默认(缺省即默认合并)。
    state.js 接线面(fx: qbInitialFx() / fxPanel 显式建字段)由
    test_frontend_qb_traffic_window_persist_and_single_source 静态钉住。"""
    node = shutil.which("node")
    if not node:
        return
    proc = subprocess.run(
        [node, "-e", _NODE_STDIN_WRAPPER,
         os.path.join(STATIC_ROOT, "shared", "qb_traffic_chart.js")],
        input=_NODE_QB_FX_PROBE,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace"
    )
    assert proc.returncode == 0, f"qbFx 持久化 node 电池跑挂: {proc.stderr.strip()}"
    report = json.loads(proc.stdout.strip().splitlines()[-1])
    assert report["failed"] == [], \
        f"qbFx 持久化电池 {report['ok']}/{report['total']} 过, 失败: {report['failed']}"


# 节拍内核 node 电池(S1, plan 26-11-12-1139 §03 节奏模型/L0/L1): 公式/时间线/easeOut/状态机/
# 0.75px 规则真跑。new Function 取出口径(模块级 const 不随 sloppy eval 外泄, 同 _NODE_QB_FX_PROBE);
# 无 node 静默跳过(同 _NODE_QB_TRAFFIC_PROBE 口径)。
_NODE_QB_BEAT_PROBE = r"""
const fs = require("fs");
global.window = {};
const src = fs.readFileSync(process.argv[1], "utf8");
const {
  _qbBeatMs, _qbBeatTimeline, _qbFxEaseOut, _qbFxCellPx, _qbFxShouldShift,
  _qbFxLevel, _qbFxTrackNext, _qbFxShown, _qbAnchorJudge, _qbAnimAnchorAt, _qbFxShiftGate,
  _qbRetainHistory, _qbTrimStaleHead, _qbDropRightEdgeSplits, _QB_X_SPLIT_EPS,
} = new Function(src + "\nreturn { _qbBeatMs, _qbBeatTimeline, _qbFxEaseOut, _qbFxCellPx,"
  + " _qbFxShouldShift, _qbFxLevel, _qbFxTrackNext, _qbFxShown, _qbAnchorJudge, _qbAnimAnchorAt,"
  + " _qbFxShiftGate, _qbRetainHistory, _qbTrimStaleHead, _qbDropRightEdgeSplits, _QB_X_SPLIT_EPS };")();
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
const close = (a, b, eps) => Math.abs(a - b) <= (eps === undefined ? 1e-9 : eps);
// —— A. 节奏公式四组(I1/I2, §03 自适应示例表: multiplier 1/2/8 与 600s 长窗) ——
ok("multiplier=1 (period 1.5s) -> beat 600ms", _qbBeatMs(1500) === 600);
ok("multiplier=2 (period 3s) -> beat 夹顶 1000ms", _qbBeatMs(3000) === 1000);
ok("multiplier=8 (period 12s) -> beat 夹顶 1000ms", _qbBeatMs(12000) === 1000);
ok("600s 长窗 -> beat 夹顶 1000ms", _qbBeatMs(600000) === 1000);
ok("beat 下限 320(period 800ms)", _qbBeatMs(800) === 320);
ok("period 非法(NaN/0/负)回落下限 320", _qbBeatMs(NaN) === 320 && _qbBeatMs(0) === 320 && _qbBeatMs(-5) === 320);
// —— B. 每拍时间线(§03 公式代码块: impact 0.12 / shift=shiftRatio×beat / converge [0,0.6]
//       (t=0 起步 —— B5/D1, 旧 [0.12,0.6] 退役) / tail = min(period-beat, 2000) 封顶非常驻) ——
let tl = _qbBeatTimeline(1500, 0.6);
ok("1.5s 拍: beat 600 / impact 72 / shift 360", tl.beat === 600 && close(tl.impactMs, 72) && close(tl.shiftMs, 360));
ok("1.5s 拍: 收敛窗 360ms(0-0.6 beat, t=0 起步), animEnd=360(I1 不变)",
  close(tl.convergeMs, 360) && close(tl.animEndMs, 360));
ok("1.5s 拍: 次区 tail 900ms", tl.tailMs === 900);
tl = _qbBeatTimeline(3000, 0.6);
ok("3s 拍: beat 夹顶 1000 / impact 120 / shift 600", tl.beat === 1000 && close(tl.impactMs, 120) && close(tl.shiftMs, 600));
tl = _qbBeatTimeline(12000, 0.6);
ok("12s 拍: tail 封顶 2000(绝不常驻)", tl.tailMs === 2000 && tl.beat === 1000);
tl = _qbBeatTimeline(600000, 0.6);
ok("600s 长窗: tail 2000 / beat 1000 / period 夹取保持", tl.tailMs === 2000 && tl.beat === 1000 && tl.period === 600000);
ok("timeline period 下限夹取(800 -> 1500)", _qbBeatTimeline(800, 0.6).period === 1500);
ok("animEnd <= beat <= 1000(I1 真值落地保证; period x shiftRatio 全域扫)", (() => {
  for (const period of [1500, 3000, 12000, 600000]) {
    for (const sr of [0.2, 0.6, 1]) {
      const t = _qbBeatTimeline(period, sr);
      if (!(t.animEndMs <= t.beat + 1e-9 && t.beat <= 1000)) return false;
    }
  }
  return true;
})());
ok("shiftRatio 防御夹取(0 与越下界钳 0.2/越上界钳 1/缺省 undefined 回落 0.6)", _qbBeatTimeline(3000, 0).shiftMs === 200
  && _qbBeatTimeline(3000, 0.05).shiftMs === 200 && _qbBeatTimeline(3000, 5).shiftMs === 1000
  && _qbBeatTimeline(3000, undefined).shiftMs === 600);
// —— C. easeOut(D9: 三次多项式, 严格单调无 overshoot, 值域 [0,1]) ——
ok("端点 f(0)=0 f(1)=1; 越界夹取 f(-1)=0 f(2)=1", _qbFxEaseOut(0) === 0 && _qbFxEaseOut(1) === 1
  && _qbFxEaseOut(-1) === 0 && _qbFxEaseOut(2) === 1);
ok("f(0.5)=0.875(三次多项式特征值)", close(_qbFxEaseOut(0.5), 0.875));
ok("1000 采样单调不减且恒在 [0,1]", (() => {
  let prev = -1;
  for (let i = 0; i <= 1000; i++) {
    const v = _qbFxEaseOut(i / 1000);
    if (v < prev || v < 0 || v > 1) return false;
    prev = v;
  }
  return true;
})());
// —— D. 0.75px 最小可见位移规则(单格像素 = 绘图宽/点数) ——
ok("短窗 40 点/800px = 20px/格 -> 播 L0 过渡", _qbFxCellPx(800, 40) === 20 && _qbFxShouldShift(20));
ok("长序列 2880 点/800px ~ 0.28px/格(旧 24h 形, F1 后生产不可达, 保留为内核行为钉) -> 瞬时落地", _qbFxCellPx(800, 2880) < 0.75
  && !_qbFxShouldShift(_qbFxCellPx(800, 2880)));
ok("边界 0.75px 恰好可播(>= 判据)", _qbFxShouldShift(0.75) && !_qbFxShouldShift(0.749));
ok("量不到宽/零点数 -> 瞬时(宁可不动画不可错动画)", !_qbFxShouldShift(_qbFxCellPx(0, 40))
  && !_qbFxShouldShift(_qbFxCellPx(800, 0)));
// —— E. L1 双轨独立(上传 Δ=0 恒 Lv.1 下限(F1: 值>0) + 下载 Lv.3 各自正确, 互不串味 —— I10/D2) ——
let up = _qbFxTrackNext({ prev: 100, target: 100, shown: 100, delta: 0, level: 0, live: true }, 100, 2);
let dl = _qbFxTrackNext({ prev: 50, target: 50, shown: 50, delta: 0, level: 0, live: true }, 100, 2);
ok("上传 Δ=0(值>0) -> Lv.1(F1 活跃轨恒 >=1 下限, 不再整段静默)", up.live && up.delta === 0 && up.level === 1);
ok("下载 50->100(delta=1.0) -> Lv.3", dl.level === 3 && close(dl.delta, 1) && dl.live);
ok("两轨 prev/shown 各自接续不串味", up.prev === 100 && up.shown === 100 && dl.prev === 50 && dl.shown === 50);
// —— F. Δ 分档阈值(0.005 静默线 / 0.05 / 0.30; 端点归属: >=0.005 起 Lv.1, >=0.05 起 Lv.2, >=0.3 Lv.3) ——
// F1(plan 26-11-14-1313): 值>0 的活跃轨恒 >=Lv.1(下限), 分档上限语义不变; 真 0(target==0)
// 与缺口轨(live=false)维持 Lv.0 静默。
const lvl = (prev, target, fl) => _qbFxTrackNext({ shown: prev }, target, fl === undefined ? 1 : fl).level;
ok("值>0 且 Δ<0.5% -> Lv.1(F1 下限; 旧静默线只降档不再归零)", lvl(1000, 1004.9) === 1);
ok("Δ=0.5% -> Lv.1", lvl(1000, 1005) === 1);
ok("Δ<5% Lv.1", lvl(1000, 1049.9) === 1);
ok("Δ=5% -> Lv.2", lvl(1000, 1050) === 2);
ok("Δ<30% Lv.2", lvl(1000, 1299.9) === 2);
ok("Δ=30% -> Lv.3", lvl(1000, 1300) === 3);
ok("真 0(target==0)恒 level 0(零流量静默 —— D2/A3; Δ 大也不升档)",
  _qbFxLevel(9, true, 0) === 0 && lvl(1000, 0) === 0 && _qbFxLevel(0.001, true, 0) === 0);
ok("live=false 恒 level 0(缺口轨静默; target 参不参与缺口判定)",
  _qbFxLevel(9, false) === 0 && _qbFxLevel(0.9, false, 100) === 0);
ok("target 缺参(旧 2 参调用形态)不炸且按 delta 分档(向后兼容 —— 缺参无值可判, 不吃 F1 下限)",
  _qbFxLevel(0.5, true) === 3 && _qbFxLevel(0.001, true) === 0);
// —— G. 缺口轨(live=false)与复活轨(D4/I10: 单列 null 该轨断线不插值, 另一轨照常) ——
let dead = _qbFxTrackNext({ prev: 42, target: 42, shown: 42, delta: 0, level: 1, live: true }, null, 2);
ok("尾桶 null -> 轨死: live=false/level 0/shown null(不插值)", !dead.live && dead.level === 0
  && dead.shown === null && dead.prev === null);
let rev = _qbFxTrackNext({ prev: null, target: null, shown: null, delta: 0, level: 0, live: false }, 500, 2);
ok("复活轨: 无从接续直落真值(不造 0->500 斜坡撒谎, delta=0 零插值), 值>0 恒 >=Lv.1(F1 下限 —— 复活即活跃轨)",
  rev.live && rev.prev === 500 && rev.shown === 500 && rev.delta === 0 && rev.level === 1);
// —— H. 分母可视下限(防 prev≈0 相对爆炸)与 0->0 守卫 ——
let tiny = _qbFxTrackNext({ shown: 0 }, 1, 2);
ok("prev=0: 分母=max(0,floor)=2, delta 有界(0.5)", close(tiny.delta, 0.5) && tiny.level === 3);
let zero = _qbFxTrackNext({ shown: 0 }, 0, 0);
ok("0->0: 分母 0 守卫 delta=0 -> level 0(零流量静默)", zero.delta === 0 && zero.level === 0 && zero.live);
// —— I. 以显示值接续不回跳(I3): 打断中值作为下一拍 prev, 收敛序列单调落在 [prev, target] ——
const seq = (prevShown, target, p) => _qbFxShown(_qbFxTrackNext({ shown: prevShown }, target, 0.01), p);
ok("上拍打断在 0.7, 新拍 target 1.0: prev=0.7 接续(禁止回跳)", _qbFxTrackNext({ shown: 0.7 }, 1.0, 0.01).prev === 0.7);
ok("上行收敛单调不回跳不越界(0.7 -> 1.0, 终点恰真值)", (() => {
  let prev = -1;
  for (let i = 0; i <= 100; i++) {
    const v = seq(0.7, 1.0, i / 100);
    if (v < prev - 1e-12 || v < 0.7 - 1e-12 || v > 1.0 + 1e-12) return false;
    prev = v;
  }
  return close(seq(0.7, 1.0, 0), 0.7) && close(seq(0.7, 1.0, 1), 1.0);
})());
ok("下行收敛同样单调(0.7 -> 0.3, 不回跳不上穿)", (() => {
  let prev = 2;
  for (let i = 0; i <= 100; i++) {
    const v = seq(0.7, 0.3, i / 100);
    if (v > prev + 1e-12 || v < 0.3 - 1e-12 || v > 0.7 + 1e-12) return false;
    prev = v;
  }
  return true;
})());
ok("收敛终点恒为真值(shown(p=1) === target)", close(seq(0.7, 1.0, 1), 1.0) && close(seq(10, 20, 1), 20));
// —— I-bis. converge 起步 t=0(模板保真二轮 S5/B5/D1): p=clock/convergeMs(convergeMs=0.6×beat),
//      impact 窗不再钉 prev; ease 越界夹取保留; I4 单调无 overshoot 全域扫(含 p>1 段) ——
ok("I-bis t=0 起步: convergeMs=0.6×beat(非 0.48), clock=0 shown=prev 但 clock>0 立即离开 prev", (() => {
  const tl = _qbBeatTimeline(1500, 0.6);   // beat 600, impact 72
  if (!close(tl.convergeMs, 360)) return false;
  const tr = _qbFxTrackNext({ shown: 10 }, 30, 1);
  const shownAt = (clock) => _qbFxShown(tr, clock / tl.convergeMs);
  return close(shownAt(0), 10) && shownAt(50) > 10 && shownAt(50) < 30;
})());
ok("I-bis impact 窗内(clock=0.06×beat<impact 0.12×beat)shown 已移动, 不再钉 prev", (() => {
  const tl = _qbBeatTimeline(3000, 0.6);   // beat 1000, impact 120
  const tr = _qbFxTrackNext({ shown: 10 }, 30, 1);
  const v = _qbFxShown(tr, 60 / tl.convergeMs);   // 60ms 在 impact 窗内
  return v > 10 && v < 30 && tl.impactMs === 120;
})());
ok("I-bis ease 越界夹取(p>1 shown=target, p=0 shown=prev)且无 overshoot", (() => {
  const tl = _qbBeatTimeline(1500, 0.6);
  const tr = _qbFxTrackNext({ shown: 10 }, 30, 1);
  return close(_qbFxShown(tr, (tl.convergeMs + 100) / tl.convergeMs), 30)
    && close(_qbFxShown(tr, 0), 10);
})());
ok("I-bis I4 单调无 overshoot 全域扫(clock 0..1.2×beat 含 p>1 段, 上行+下行恒在 [prev,target])", (() => {
  const tl = _qbBeatTimeline(1500, 0.6);
  for (const [a, b] of [[10, 30], [30, 10]]) {
    const tr = _qbFxTrackNext({ shown: a }, b, 1);
    let prev = a;
    for (let clock = 0; clock <= tl.beat * 1.2; clock += 5) {
      const v = _qbFxShown(tr, clock / tl.convergeMs);
      if ((b > a ? v < prev - 1e-12 : v > prev + 1e-12)
        || v < Math.min(a, b) - 1e-12 || v > Math.max(a, b) + 1e-12) return false;
      prev = v;
    }
  }
  return true;
})());
// —— J. 锚视口判定单点(计划 26-11-22-0858 换代; 旧 _qbRollJudge/_qbPadTailColumns 退役) ——
// 判据: anchor = max(st.anchor, tail)(单调 —— 旧窗响应晚到不回拖), 组距标称/名义窗长变化
// 或锚位移 > 2 组距滚动域 -> rewin 瞬时落地(防假 morph 语义承袭); 其余位移拍 slide;
// 位移 <= 2 组距恰边界 slide 保持(上界承袭 <= 口径)。
{
  const st0 = { anchor: 1000, step: 1.5, span: 60 };
  ok("J1 锚滑动拍: anchor=max(1000,1001.5)=1001.5 / delta=1.5 / slide / 不 rewin",
    (() => { const j = _qbAnchorJudge(st0, 1001.5, 1.5, 60);
      return j.anchor === 1001.5 && j.delta === 1.5 && j.slide === true && j.rewin === false
        && j.step === 1.5 && j.span === 60; })());
  ok("J2 锚单调(尾回退不回拖 —— 旧窗响应晚到与取数窗口分量构成双防线): anchor 恒 1000 / 零位移",
    (() => { const j = _qbAnchorJudge(st0, 999, 1.5, 60);
      return j.anchor === 1000 && j.delta === 0 && j.slide === false && j.rewin === false; })());
  ok("J3 滚动域外(delta 10 > 2x step) -> rewin 瞬时(缺口折叠多格补拍/停摆补齐不假 morph)",
    (() => { const j = _qbAnchorJudge(st0, 1010, 1.5, 60);
      return j.rewin === true && !j.slide && j.anchor === 1010; })());
  ok("J4 恰 2 组距边界(delta=3)不 rewin(上界承袭 <= 口径)",
    (() => { const j = _qbAnchorJudge(st0, 1003, 1.5, 60); return !j.rewin && j.slide; })());
  ok("J5 组距标称变化 -> rewin(换窗/采样档变更/分组口径上调)",
    (() => { const j = _qbAnchorJudge(st0, 1001.5, 3, 60); return j.rewin === true && j.step === 3; })());
  ok("J6 名义窗长变化 -> rewin(换窗跨段)",
    (() => { const j = _qbAnchorJudge(st0, 1001.5, 1.5, 300); return j.rewin === true && j.span === 300; })());
  ok("J7 位移 3.1 > 3 -> rewin(上界不含, 变异面: 判据改 <= 即红)",
    (() => { const j = _qbAnchorJudge(st0, 1003.1, 1.5, 60); return j.rewin === true; })());
  ok("J8 首拍(st 无 anchor 记账): anchor=tail / delta=0 / 不滑不换档(建图锚起步)",
    (() => { const j = _qbAnchorJudge(null, 1000, 1.5, 60);
      return j.anchor === 1000 && j.delta === 0 && !j.slide && !j.rewin; })());
  ok("J9 meta 缺席防御: step/span 回落 st 记账(判据照常)",
    (() => { const j = _qbAnchorJudge(st0, 1001.5, NaN, NaN);
      return j.step === 1.5 && j.span === 60 && j.slide === true; })());
  ok("J10 全缺参防御: step/span 恒 0(调用方退 auto, 不动画)",
    (() => { const j = _qbAnchorJudge({ anchor: 1000, step: 0, span: 0 }, 1001.5, 0, 0);
      return j.step === 0 && j.span === 0; })());
}
// —— K. x 轴右缘刻位过滤(issue 26-11-17-0936 第三次纠正, 模块级纯函数真跑) ——
{
  const max = 1794896895;   // 5s 整点, 1.5s 桶网格可精确落在其上
  const eps = _QB_X_SPLIT_EPS(max);
  ok("K1 eps 口径: max(1e-9, |vMax|×1e-12), 小域走绝对下限",
    close(eps, max * 1e-12, 1e-18) && _QB_X_SPLIT_EPS(0) === 1e-9
    && _QB_X_SPLIT_EPS(1e-6) === 1e-9);
  // 复刻 vendor $e: 固定 5s 网格, 把 <= vMax 的刻位全算进来(含恰好压在 vMax 的那一条)
  const gridGen = (u, i, min, mx) => {
    const out = [];
    for (let v = Math.ceil(min / 5) * 5; v <= mx; v += 5) out.push(v);
    return out;
  };
  const wrapped = _qbDropRightEdgeSplits(gridGen);
  const interior = [max - 10, max - 5];
  ok("K2 右缘整点被丢, 内部刻位全留(最右纵线不随 vMax 压整点进出)",
    JSON.stringify(wrapped(null, 0, max - 10, max, [], 0, false))
      === JSON.stringify(interior));
  ok("K3 vMax 未压整点时不过滤(vMax 与整点差 > eps)",
    JSON.stringify(wrapped(null, 0, max - 10, max + 1.5 - 1e-3, [], 0, false))
      === JSON.stringify([...interior, max]));
  ok("K4 eps 内微越界也丢(钳零后 1e-3 秒级残差不回潮)",
    JSON.stringify(wrapped(null, 0, max - 10, max + eps / 2, [], 0, false))
      === JSON.stringify(interior));
  ok("K5 透传生成器全部实参 + 返回新数组(不改生成器原结果)",
    (() => {
      const seen = [];
      const ret = [max];
      const spy = function () { seen.push([...arguments]); return ret; };
      const out = _qbDropRightEdgeSplits(spy)("u", 3, 0, max, [1, 5], 2, true);
      return out !== ret && seen.length === 1 && seen[0][0] === "u" && seen[0][1] === 3
        && seen[0][4][1] === 5 && seen[0][5] === 2 && seen[0][6] === true && out.length === 0;
    })());
  ok("K6 生成器返回 null 时回落空数组(不抛)",
    Array.isArray(_qbDropRightEdgeSplits(() => null)(null, 0, 0, max, [], 0, false))
    && _qbDropRightEdgeSplits(() => null)(null, 0, 0, max, [], 0, false).length === 0);
}
// —— L. 在途锚现值 + 历史保留合并 + 余量修剪(尾锚显式视口纯函数面, 计划 26-11-22-0858;
//       旧 _qbBeatVpRem/_qbInheritedViewport 打断继承重建随三不变量退役) ——
{
  const mkAnim = (over) => Object.assign({ needsShift: true, clock: 0, preview: undefined,
    anchorFrom: 1000, anchorTo: 1030, tl: { shiftMs: 600 } }, over || {});
  ok("L1 在途锚: clock=0 = anchorFrom(滑动起点), clock>=shiftMs = anchorTo(目标), [from,to] 单调",
    _qbAnimAnchorAt(mkAnim({ clock: 0 })) === 1000
    && _qbAnimAnchorAt(mkAnim({ clock: 600 })) === 1030
    && _qbAnimAnchorAt(mkAnim({ clock: 5000 })) === 1030
    && (() => { let prev = 999; for (let c = 0; c <= 600; c += 25) {
      const v = _qbAnimAnchorAt(mkAnim({ clock: c }));
      if (!(v >= prev && v <= 1030)) return false; prev = v; } return true; })());
  ok("L2 末帧吸附(clock=599: rem 约 1e-6 < 1e-3 阈值 -> 恰 anchorTo —— issue 26-11-17-0936 口径)",
    _qbAnimAnchorAt(mkAnim({ clock: 599 })) === 1030);
  ok("L3 中段 easeOut 三次曲线特征值(clock=300: e=0.875 -> 锚 = 1000 + 30x0.875)",
    Math.abs(_qbAnimAnchorAt(mkAnim({ clock: 300 })) - (1000 + 30 * 0.875)) < 1e-9);
  ok("L4 纯函数: anim 零 mutate(打断续滑捕获不得污染在途拍状态面)",
    (() => { const a = mkAnim({ clock: 200 }); const snap = JSON.stringify(a);
      _qbAnimAnchorAt(a); return JSON.stringify(a) === snap; })());
  // 历史保留合并(GET 落地清空余量列 -> 旧列真值点回填左缘裁剪数据; F5 补点携带的数据层等价替代)
  const newPts = [{ t: 1100, up: 1, dl: 2 }, { t: 1101.5, up: 1, dl: 2 }];
  const oldPts = [{ t: 1094, up: 1, dl: 2 }, { t: 1096, up: 1, dl: 2 }, { t: 1097.5, up: 1, dl: 2 }, { t: 1099, up: 1, dl: 2 }, { t: 1100, up: 1, dl: 2 }];
  ok("L5 保留合并: t < 新列头(1100, 恰等不并入 —— 与 keepLine 含界 >= 对称)且 >= 余量线(1096)"
    + "的真值点并入, 升序不破",
    (() => { const r = _qbRetainHistory(oldPts, newPts, 1096);
      return r.length === 3 && r[0].t === 1096 && r[2].t === 1099; })());
  ok("L6 保留线外旧点弃(1094 < 1096)且引用共享(点 dict 只读直传)",
    (() => { const r = _qbRetainHistory(oldPts, newPts, 1096); return r[0] === oldPts[1]; })());
  ok("L7 防御: 旧列空/新列空/null/新头无 t -> 空数组(调用方 concat 零操作)",
    _qbRetainHistory([], newPts, 1096).length === 0 && _qbRetainHistory(oldPts, [], 1096).length === 0
    && _qbRetainHistory(null, newPts, 1096).length === 0
    && _qbRetainHistory(oldPts, [{ up: 1 }], 1096).length === 0);
  // 余量修剪(列不变量: [anchor − (span+margin), anchor], margin = 2 组距; 修剪线视口锚优先、
  // 尾点回落 —— 左缘裁剪数据面)
  const pts = Array.from({ length: 45 }, (_, i) => ({ t: 1000 + i * 1.5, up: 1, dl: 2 }));
  const kept = _qbTrimStaleHead(pts, 60 + 3);   // tail=1066, 线=1003 -> 剪 2 点(1000/1001.5)
  ok("L8 余量修剪: 保留窗 = span+margin(63s) -> 列首 1003, 窗内点全留",
    kept.length === 43 && kept[0].t === 1003 && kept[kept.length - 1].t === 1066);
  ok("L9 防线: 尾点无 t 不剪 / keepS 非法不剪(调用方门已滤, 纯函数面零假设)",
    _qbTrimStaleHead([{ up: 1 }], 60).length === 1 && _qbTrimStaleHead(pts, 0) === pts);
  ok("L9b 锚优先: anchorT 领先尾时修剪线按锚(列仍覆盖视口左缘 —— G-B 防回潮; 锚=尾时同形)",
    (() => {
      const ptsA = Array.from({ length: 45 }, (_, i) => ({ t: 1000 + i * 1.5, up: 1, dl: 2 }));
      // 锚 1080 领先尾 1066: 线 = 1080 − 63 = 1017 -> 保留 t >= 1017: 列首 1018(首格 1016.5
      // 落线外), 33 点; 无锚回落尾 1066 -> 线 1003 -> 列首 1003, 43 点
      const keptA = _qbTrimStaleHead(ptsA, 63, 1080);
      return keptA.length === 33 && keptA[0].t === 1018
        && _qbTrimStaleHead(ptsA, 63).length === 43;  // 无锚回落尾 1066 -> 线 1003 -> 列首 1003
    })());

}
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""

# 节拍调度器行为面 node 电池(S1): 真 mixin 方法 + 桩 uPlot 域对象 + 假 rAF/performance 时钟,
# 逐帧断言判定帧语义(起拍摆回/单调收敛/打断接续/隐藏暂停/reduce 短路/0.75px/跨窗/销毁终止)。
# 无 node 静默跳过(同 _NODE_QB_TRAFFIC_PROBE 口径)。
_NODE_QB_BEAT_SCHED_PROBE = r"""
const fs = require("fs");
global.window = {};
const src = fs.readFileSync(process.argv[1], "utf8");
const { methods, _qbAnimAnchorAt } = new Function(src
  + "\nreturn { methods: window.AQB_QB_TRAFFIC.methods, _qbAnimAnchorAt: _qbAnimAnchorAt };")();
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
const close_ = (a, b) => Math.abs(a - b) < 1e-9;
// —— 桩环境: 假 rAF 队列 + 可拨动的毫秒时钟 + 可开关的页面可见性 ——
let rafId = 0;
const rafMap = new Map();
global.requestAnimationFrame = (cb) => { rafMap.set(++rafId, cb); return rafId; };
global.cancelAnimationFrame = (id) => { rafMap.delete(id); };
let nowMs = 0;
Object.defineProperty(global, "performance", { value: { now: () => nowMs }, configurable: true });
global.document = { hidden: false };
/* 桩 uPlot 域对象, 提交语义按 vendor qn 忠实复刻: setScale 只写 pending(Kl), commit 消费;
 * redraw(l, e) 按 vendor 语义建模(l !== false 才写 x pending = current —— redraw(false, true)
 * 只提交既有 pending 并强制轴重算, 不写 x scale; 尾锚显式视口下收敛帧 setData(auto 全列宽)后
 * 的显式 setScale pending 必须由 redraw(false, true) 原样提交, 桩不忠实即把显式视口吃掉)。 */
function mkU(xs, up, dl) {
  const u = {
    root: { isConnected: true },
    data: [xs, up, dl],
    scales: { x: { min: xs[0], max: xs[xs.length - 1] }, y: { min: 0, max: 1 } },
    bbox: { left: 60, top: 10, width: 800, height: 300 },
    yCap: 0,
    pending: {},
    setScaleLog: [], setDataCount: 0, redrawCount: 0, destroyed: false,
    setScale(k, r) {
      this.pending[k] = { min: r.min, max: r.max };
      this.setScaleLog.push([k, r.min, r.max]);
    },
    setData(d) {
      this.data = d;
      this.setDataCount++;
      this.pending = { x: { min: d[0][0], max: d[0][d[0].length - 1] } };  // resetScales=true: x auto 全列
      this.commit();
    },
    redraw(l, e) {
      this.redrawCount++;
      if (l !== false) this.pending.x = { min: this.scales.x.min, max: this.scales.x.max };
      this.commit();
    },
    commit() {
      const px = this.pending.x;
      const py = this.pending.y;
      this.pending = {};
      if (!px) {
        if (py) this.scales.y = { min: py.min, max: py.max };
        return;
      }
      const xs2 = this.data[0];
      let lo = 0;
      let hi = xs2.length - 1;
      while (lo < hi && xs2[lo] < px.min) lo++;
      while (hi > lo && xs2[hi] > px.max) hi--;
      if (py) {
        this.scales.y = { min: py.min, max: py.max };  // Kl.y 非 null: 原样拷贝, 跳过重推(vendor Bl)
      } else {
        let dmax = 0;  // y.auto: 按可视窗重算(vendor An(!0) + bn) —— 偏置窗会剔出窗沿峰值
        for (const col of [this.data[1], this.data[2]]) {
          for (let i = lo; i <= hi; i++) {
            const v = col[i];
            if (v != null && v > dmax) dmax = v;
          }
        }
        const top = dmax > 0 ? dmax * 1.05 : 1;
        this.scales.y = { min: 0, max: this.yCap > 0 ? Math.max(this.yCap, top) : top };
      }
      this.scales.x = { min: px.min, max: px.max };
    },
    destroy() { this.destroyed = true; },
  };
  return u;
}
/* 拍记账底座(尾锚显式视口换代): anchor = 上一收敛锚(单调跨拍记账), step/span = 组距标称/名义窗长
 * (meta 缺席时 judge 回落本记账 —— 场景不设 qbHistData 即走此路)。 */
function mkBeat(anchor, step, span, upShown, dlShown) {
  return {
    raf: 0, anim: null, anchor, step, span,
    tracks: {
      up: { prev: upShown, target: upShown, shown: upShown, delta: 0, level: 0, live: true },
      dl: { prev: dlShown, target: dlShown, shown: dlShown, delta: 0, level: 0, live: true },
    },
  };
}
const self = Object.assign({}, methods, {
  _qbPollMs: () => 3000,  // multiplier=2: period 3s -> beat 1000 / shift 600 / converge [0,600](t=0 起步)
  _qbCharts: {},
});
const CFG_ON = { enabled: true, on: true, shiftRatio: 0.6 };
global.window.AQB_FX_CFG = CFG_ON;
const XS1 = [1030, 1060, 1090, 1120, 1150];   // 5 点 x 30, 尾 1150
const SPAN1 = 120;                            // 名义窗长(场景不设 meta -> judge 回落 st.span)
const pump = () => {
  const fns = [...rafMap.values()];
  rafMap.clear();
  fns.forEach((f) => f());
  const cu = self._qbCharts.global;
  if (cu && cu.commit) cu.commit();  // 微任务渲染等价(同步块内 setScale 攒 pending, 帧末提交)
};
const drain = () => { let g = 0; while (rafMap.size && g++ < 200) { nowMs += 50; pump(); } return g; };
// —— S0: 桩忠实性对照 —— 无 y 钉的裸 x 提交确实按可视窗重推 y + redraw(false,true) 不写 x pending ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u.setScale("x", { min: 1000, max: 1120 });  // 判定帧显式视口
  u.commit();
  ok("S0 桩忠实性: 无 y 钉的 x 提交重推 y(峰值出窗 -> dmax=0 -> top=1, 复现 vendor 漂移)",
    u.scales.y.max === 1);
  const u2 = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u2.setData([XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]]);  // setData 交还 auto(全列宽, 复刻收敛帧)
  u2.setScale("x", { min: 1000, max: 1120 });   // 显式视口 pending(复刻 setData 后的显式重申)
  ok("S0b 桩忠实性: setData 的 auto 与显式视口不同值(auto 全列宽 vs 锚窗), redraw(false,true)"
    + " 只提交既有 pending 不重写 x(尾锚显式视口依赖此语义 —— 桩吃掉 pending 即收敛态回 auto 全列宽)",
    (() => { const before = u2.setScaleLog.length;
      u2.redraw(false, true);
      return u2.scales.x.min === 1000 && u2.scales.x.max === 1120
        && u2.setScaleLog.length === before; })());
}
// —— S1/S2: 完整一拍 —— 起拍视口落滑动起点(上一收敛视口, 左缘连续) + 尾点摆回显示值 + 逐帧锚
//            平移(两缘同步) + 收敛帧真值写回 + 显式视口重申(I1/I3/I4/I8 电池级) ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 10, 55);  // 上一收敛锚 1120(旧尾), 尾 1150 -> delta=30 滑动
  self._qbCharts = { global: u };
  const t0 = nowMs;
  self._qbBeatStart("global", u);
  u.commit();
  ok("S1 起拍: rAF 已挂 + 尾点摆回显示值(10/55) + 视口落滑动起点 [1000,1120](= 上一收敛视口,"
    + " 左/右缘双连续 —— 尾锚平移的连续性锚) + y 钉成对(63)", rafMap.size === 1
    && u.data[1][4] === 10 && u.data[2][4] === 55
    && u.setScaleLog.length === 2 && u.setScaleLog[0][0] === "x"
    && u.setScaleLog[0][1] === 1000 && u.setScaleLog[0][2] === 1120
    && u.setScaleLog[1][0] === "y" && u.setScaleLog[1][2] === 63);
  ok("S1 anim 记账: anchorFrom=1120/anchorTo=1150/span=120/needsShift+needsTail 双在场",
    u._qbBeat.anim !== null && u._qbBeat.anim.anchorFrom === 1120
    && u._qbBeat.anim.anchorTo === 1150 && u._qbBeat.anim.span === SPAN1
    && u._qbBeat.anim.needsShift === true && u._qbBeat.anim.needsTail === true);
  const tails = [];
  const ySeen = [];
  while (rafMap.size) {
    nowMs += 50;
    pump();
    if (u._qbBeat.anim && u._qbBeat.anim.phase !== "tail") {
      tails.push([u.data[1][4], u.data[2][4]]);
      ySeen.push(u.scales.y.max);
    }
  }
  ok("S2 I1 电池级: 动画结束时刻 - 判定时刻 <= beat(1000ms)", nowMs - t0 <= 1000);
  ok("S2 尾点序列单调收敛(10->30 与 55->60 无回跳无 overshoot)", tails.length > 3
    && tails.every((v, i) => i === 0 || (v[0] >= tails[i - 1][0] - 1e-12 && v[1] >= tails[i - 1][1] - 1e-12))
    && tails[0][0] >= 10 && tails[tails.length - 1][0] <= 30);
  const xLog = u.setScaleLog.filter((r) => r[0] === "x");
  ok("S2 锚位单调不减滑向目标(min 单调 -> 1150-120=1030, 两缘同步平移跨度恒 120 —— 尾锚平移"
    + "几何; 收敛帧显式重申与末帧锚位同值故取不减), 末笔 max = anchorTo 1150(ulp 吸附落锚)",
    xLog.length > 3
    && xLog.every((r, i) => i === 0 || r[1] >= xLog[i - 1][1] - 1e-9)
    && xLog.every((r) => close_(r[2] - r[1], SPAN1))
    && xLog[xLog.length - 1][2] === 1150);
  ok("S2 I4 纵轴定档: 每帧 y 恒 63(动画全程零漂移), 收敛帧成对钉同值(终态与全列钉值同尺)",
    ySeen.length > 3 && ySeen.every((v) => v === 63) && u.scales.y.max === 63);
  ok("S2 每个 x 提交都成对补 y(x 后紧跟 y; impact 首帧装饰帧保障允许一笔无 x 的独立 y 钉 ——"
    + " 成对面钉的是「x 不单独出现」; 收敛帧末笔显式重申也成对钉 —— 终态不吃锚窗可视重推)",
    u.setScaleLog.every((r, i) => r[0] === "x"
      ? (i + 1 < u.setScaleLog.length && u.setScaleLog[i + 1][0] === "y") : true)
    && u.setScaleLog.filter((r) => r[0] === "y").length >= xLog.length - 1);
  ok("S2 收敛: setData 真值写回 + 显式锚视口重申 [1030,1150](auto 全列宽被覆盖 —— 不变量(1))"
    + " + 锚记账落位 1150", u._qbBeat.anim === null && u.setDataCount === 1
    && u.data[1][4] === 30 && u.data[2][4] === 60
    && u.scales.x.min === 1030 && u.scales.x.max === 1150
    && u._qbBeat.anchor === 1150 && u.redrawCount > 0);
}
// —— S3: 打断接续(L1 值面: 上拍未收敛即被新拍打断, 中断值作新拍 prev; 锚面 = 打断位续滑) ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 10, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  for (let i = 0; i < 5; i++) { nowMs += 50; pump(); }  // clock 200: 尾点已越过 impact 窗
  const midUp = u.data[1][4];
  u.data = [[1060, 1090, 1120, 1150, 1180], [0, 0, 0, 0, 80], [0, 0, 0, 0, 60]];
  self._qbBeatStart("global", u);
  ok("S3 打断: 新拍以当前显示值接续(prev=中断值, 不回跳到 10), 旧 rAF 已摘 + 锚续滑(打断在途"
    + "位 -> 新目标 1180)", rafMap.size === 1
    && midUp > 10 && u._qbBeat.tracks.up.prev === midUp && u.data[1][4] === midUp
    && u._qbBeat.anim.anchorFrom > 1120 && u._qbBeat.anim.anchorTo === 1180);
  drain();
  ok("S3 新拍照常收敛到新真值(80) + 显式视口落 [1060,1180]", u.data[1][4] === 80
    && u._qbBeat.anim === null && u.scales.x.min === 1060 && u.scales.x.max === 1180);
}
// —— S4: 页面隐藏暂停 + 恢复从当前显示值接续(不重播整拍) ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 10, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  for (let i = 0; i < 3; i++) { nowMs += 50; pump(); }  // clock 100
  const before = { scale: u.setScaleLog.length, tail: u.data[1][4] };
  global.document.hidden = true;
  nowMs += 5000;
  pump(); pump(); pump();  // 隐藏期 rAF 照常回调但时钟不推进
  ok("S4 隐藏暂停: 拍内时钟冻结(clock 恒 100, 视口/尾点零变化)", u._qbBeat.anim !== null
    && u._qbBeat.anim.clock === 100 && u.setScaleLog.length === before.scale
    && u.data[1][4] === before.tail);
  global.document.hidden = false;
  nowMs += 50;
  pump();  // 恢复首帧: dt 从 0 起算(不吞隐藏 5s), 锚位与 shown 均无变化 -> 不提交
  ok("S4 恢复接续: 不重播整拍(clock 仍 100 续跑, 未吞 5s 未归 0)", u._qbBeat.anim !== null
    && u._qbBeat.anim.clock === 100);
  nowMs += 50;
  pump();  // 下一帧 clock 150: 正常推进
  ok("S4 恢复后正常推进(clock 150)", u._qbBeat.anim !== null && u._qbBeat.anim.clock === 150);
  drain();
  ok("S4 恢复后照常收敛至真值", u.data[1][4] === 30 && u._qbBeat.anim === null);
}
// —— S5/S6: reduce 短路(I7) vs enabled=false 不短路(§05.6) ——
{
  global.window.AQB_FX_CFG = { enabled: true, on: false, shiftRatio: 0.6 };
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 10, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("S5 reduce 短路: 零 rAF/真值直落 + 显式锚视口一次落笔 [1030,1150](目标锚 —— 列含余量后"
    + " auto 恒偏宽, reduce 拍的瞬时平移也走显式视口; 旧「零 setScale 交 auto」随显式视口换代)",
    rafMap.size === 0 && u.data[1][4] === 30 && u.data[2][4] === 60
    && u._qbBeat.tracks.up.shown === 30
    && u.setScaleLog.length === 2 && u.setScaleLog[0][0] === "x"
    && u.setScaleLog[0][1] === 1030 && u.setScaleLog[0][2] === 1150);
  // S6 换一份新落袋数据(尾点 +1 格 + 尾值变化), enabled=false 时 L0/L1 必须照常执行
  global.window.AQB_FX_CFG = { enabled: false, on: false, shiftRatio: 0.6 };
  u.data = [[1060, 1090, 1120, 1150, 1180], [0, 0, 0, 0, 40], [0, 0, 0, 0, 60]];
  const xBefore6 = u.setScaleLog.filter((r) => r[0] === "x").length;
  self._qbBeatStart("global", u);
  const xw6 = u.setScaleLog.filter((r) => r[0] === "x").slice(xBefore6);
  ok("S6 enabled=false 不短路: L0/L1 照常执行(数据刷新语义, 不是装饰) + 视口落滑动起点"
    + " [1030,1150](锚 1150 - span 120, S5 reduce 拍已落目标锚; 判定帧新增笔迹)", rafMap.size === 1
    && xw6.length === 1 && xw6[0][1] === 1030 && xw6[0][2] === 1150
    && u.data[1][4] === 30);
  drain();
  ok("S6 enabled=false 收敛落地 + 显式视口 [1060,1180]", u.data[1][4] === 40
    && u._qbBeat.anim === null && u.scales.x.max === 1180);
  global.window.AQB_FX_CFG = CFG_ON;
}
// —— S7/S7a/S7b: 零变化拍(锚零位移)F6 环境层解绑后只跑 fx / 双轨真 0 静默(显式视口照常落笔) /
//            尾值不变滚窗(尾点 +1 格) L0 照常 ——
{
  // F6/D3(plan 26-11-15-1104): 零变化拍 spawn 与早退门解绑 —— 值>0 恒 >=Lv.1(D1)贯彻全窗,
  // 数据面零动画(L0/L1 零 rAF 保留), 只跑 fx 的 impact 窗。显式视口无条件落笔(不变量(1):
  // setData 的列全宽 auto 必须被锚视口覆盖 —— 零变化拍也如此, 旧「零 setScale」随换代退役)。
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1150, 30, SPAN1, 30, 60);  // 锚已收敛(=尾), 零位移 + 尾值无变化
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("S7 零变化拍(F6 环境层解绑): anim.fx 在场 lv=1 且 anim 不带 shift/tail, 显式视口照常落笔"
    + " [1030,1150](零位移 -> vAnchor=目标), 数据零改写", u._qbBeat.anim !== null
    && u._qbBeat.anim.fx !== null && u._qbBeat.anim.fx.lv === 1
    && u._qbBeat.anim.needsShift === false && u._qbBeat.anim.needsTail === false
    && u.setScaleLog.length === 2 && u.setScaleLog[0][1] === 1030 && u.setScaleLog[0][2] === 1150
    && u.data[1][4] === 30 && u.data[2][4] === 60);
  drain();
  ok("S7 零变化拍收敛: 只跑 fx impact 窗(装饰帧保障 redraw 在场)+ 收敛帧 setData 清场 +"
    + " 显式视口重申", u.redrawCount > 0 && u.setDataCount === 1 && u._qbBeat.anim === null
    && u.scales.x.min === 1030 && u.scales.x.max === 1150 && u.data[1][4] === 30);
}
{
  // F6 收窄后的「双静默」面: 双轨真 0(值恒 0)零变化拍 lead=null -> spawn null -> 零 anim
  // 零 rAF 零数据提交(I10/D2); 显式视口照常落笔(视口面不是数据提交)。
  const u = mkU(XS1, [0, 0, 0, 0, 0], [0, 0, 0, 0, 0]);
  u._qbBeat = mkBeat(1150, 30, SPAN1, 0, 0);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("S7a 双轨真 0 零变化拍: spawn null 零 rAF 零 anim 零数据提交(I10/D2) + 显式视口照常落笔",
    rafMap.size === 0 && u._qbBeat.anim === null && u.setDataCount === 0 && u.redrawCount === 0
    && u.setScaleLog.length === 2 && u.setScaleLog[0][1] === 1030 && u.setScaleLog[0][2] === 1150);
}
{
  // 尾值不变滚窗(尾点 +1 格, 值不变): 锚平移照播(delta=si) + 尾点零改写(L0 与数据驱动解耦)。
  // 旧「头切驱动摆回」形态(F5 dx0)随尾锚平移退役 —— 头切不动视口, 视口只随尾锚走。
  const u = mkU([1060, 1090, 1120, 1150, 1180], [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1150, 30, SPAN1, 30, 60);  // 锚 1150(旧尾), 尾 1180 -> delta=30 滑动
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("S7b 尾值不变滚窗: L0 锚平移起拍(rAF=1 + 视口落滑动起点 [1030,1150] + y 钉成对) + fx 在场"
    + " lv=1(F1 下限)", rafMap.size === 1
    && u.setScaleLog.length === 2 && u.setScaleLog[0][0] === "x"
    && u.setScaleLog[0][1] === 1030 && u.setScaleLog[0][2] === 1150
    && u.setScaleLog[1][0] === "y"
    && u._qbBeat.anim !== null && u._qbBeat.anim.fx !== null && u._qbBeat.anim.fx.lv === 1);
  const tailAtStart = [u.data[1][4], u.data[2][4]];
  drain();
  ok("S7b 收敛: 尾点零改写(L0 滚动与数据驱动解耦不变) + 显式锚视口重申 [1060,1180]"
    + " + impact 窗装饰帧保障补 redraw", u.data[1][4] === tailAtStart[0]
    && u.data[2][4] === tailAtStart[1] && u.redrawCount > 0 && u.setDataCount === 1
    && u._qbBeat.anim === null && u.scales.x.min === 1060 && u.scales.x.max === 1180);
}
// —— S8: 长窗 0.75px 规则(gate 拒绝 -> 瞬时落地到目标锚视口, 尾点真变化仍收敛) ——
{
  const xs = Array.from({ length: 2880 }, (_, i) => 1000 + i * 30);
  const up = new Array(2880).fill(0);
  up[2879] = 30;
  const dl = new Array(2880).fill(0);
  const u = mkU(xs, up, dl);
  // 上一收敛锚 = 旧尾 87340(= 1000 + 2878x30), 尾 87370 -> delta=30; nWin = span/step = 2880
  // -> cellPx = 800/2880 约 0.28 < 0.75 -> gate 拒绝 -> 瞬时落地目标锚视口 [970, 87370]
  u._qbBeat = mkBeat(87340, 30, 86400, 10, 0);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("S8 长窗 0.75px 规则: gate 拒绝不播平移(零滑动帧), 显式目标视口一次落笔 [970,87370]"
    + "(瞬时落地也有真值视口 —— 旧 auto 落地面退役, instant/长窗恒定压缩变体随补点退役消失)",
    u.setScaleLog.length === 2 && u.setScaleLog[0][0] === "x"
    && u.setScaleLog[0][1] === 970 && u.setScaleLog[0][2] === 87370
    && rafMap.size === 1 && u.data[1][2879] === 10);
  const drawn = () => u.setScaleLog.length + u.redrawCount + u.setDataCount;
  const ySeen = [];
  let guard = 0;
  let lastDrawn = drawn();
  while (rafMap.size && guard++ < 100) {
    nowMs += 50;
    pump();
    if (u._qbBeat && u._qbBeat.anim && drawn() > lastDrawn) {
      lastDrawn = drawn();
      ySeen.push(u.scales.y.max);
    }
  }
  ok("S8 长窗尾点收敛落地(逐帧 y 钉 + redraw 重画)", u.data[1][2879] === 30 && u._qbBeat.anim === null
    && u.redrawCount > 3 && u.setScaleLog.every((r) => r[0] !== "x" || (r[1] === 970 && r[2] === 87370))
    && ySeen.length > 3 && ySeen.every((v) => v === 31.5));
}
// —— S9/S9b/S9c: 跨窗换档瞬时(组距标称/名义窗长变化 -> rewin)/滚动域外(delta > 2x step)瞬时/
//            恰 2 组距边界仍平移 ——
{
  // 真换档: 组距标称 30 -> 60 + 名义窗长 120 -> 240(meta 显式传入 —— 生产 meta 恒在场,
  // 场景经 qbHistData 提供)。数据/视口面瞬时落地到新窗长锚视口(不造假 morph), fx 照常在场。
  self.qbHistData = { meta: { interval_s: 60, span_s: 240 } };
  const u = mkU([1120, 1180, 1240], [0, 0, 50], [0, 0, 70]);
  u._qbBeat = mkBeat(1000, 30, 120, 10, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("S9 真换档(组距 30->60 + 窗长 120->240 -> rewin): 瞬时落地新窗长锚视口 [1000,1240]"
    + "(尾桶已非同一桶, 不造假 morph) + shown 直落真值 + fx 环境层在场(F6 解绑)",
    rafMap.size === 1 && u.setScaleLog.length === 2 && u.setScaleLog[0][0] === "x"
    && u.setScaleLog[0][1] === 1000 && u.setScaleLog[0][2] === 1240
    && u._qbBeat.tracks.up.shown === 50 && u._qbBeat.anim !== null
    && u._qbBeat.anim.fx !== null && u._qbBeat.anim.needsShift === false
    && u._qbBeat.anim.needsTail === false && u._qbBeat.step === 60 && u._qbBeat.span === 240);
  drain();
  self.qbHistData = undefined;
}
{
  // 滚动域外: delta = 210 > 2x step(60) -> rewin 瞬时(停摆多拍补齐不假 morph)
  const u = mkU([1090, 1120, 1150, 1180, 1210], [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1000, 30, SPAN1, 30, 60);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("S9b 滚动域外(delta=210 > 2x step): 瞬时落地目标锚视口 [1090,1210] + fx 照常在场",
    rafMap.size === 1 && u.setScaleLog.length === 2 && u.setScaleLog[0][1] === 1090
    && u.setScaleLog[0][2] === 1210 && u._qbBeat.tracks.up.shown === 30
    && u._qbBeat.anim !== null && u._qbBeat.anim.needsShift === false);
  drain();
}
{
  // 恰 2 组距边界(delta = 60 = 2x step 30): 仍在滚动语义内, 照播锚平移(判据改 < 即红)
  const u = mkU([1060, 1090, 1120, 1150, 1180], [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 30, 60);  // 锚 1120(旧尾), 尾 1180 -> delta=60=2x step
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("S9c 恰边界(delta=2x step): 仍播锚平移(rAF=1 + 视口落滑动起点 [1000,1120] + y 钉成对)",
    rafMap.size === 1 && u.setScaleLog.length === 2 && u.setScaleLog[0][0] === "x"
    && u.setScaleLog[0][1] === 1000 && u.setScaleLog[0][2] === 1120
    && u.setScaleLog[1][0] === "y");
  drain();
  ok("S9c 恰边界收敛落地: 尾值无变化(数据面零改写), setData + 显式视口重申 [1060,1180]",
    u._qbBeat.anim === null && u.redrawCount > 0 && u.setDataCount === 1
    && u.data[1][4] === 30 && u.data[2][4] === 60
    && u.scales.x.min === 1060 && u.scales.x.max === 1180);
}
// —— S10: 销毁终止(换肤/关抽屉路径) ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 10, 55);
  self._qbCharts = { global: u };
  self._qbChartRos = { global: { disconnect() { } } };
  self._qbBeatStart("global", u);
  ok("S10 起拍就绪", rafMap.size === 1);
  const atStart = { scale: u.setScaleLog.length, data: u.setDataCount };
  self._qbChartDestroy("global");
  ok("S10 销毁终止: rAF 先摘 + 图已销毁(不留半帧)", rafMap.size === 0 && u.destroyed === true
    && self._qbCharts.global === null);
  pump();  // 已摘的回调不得再跑
  ok("S10 销毁后无残余帧(提交数停在起拍时刻)", u.setScaleLog.length === atStart.scale
    && u.setDataCount === atStart.data);
}
// —— S11: 在途拍内 _qbChartRescale(y 切档/限速变化入口): 终止在途拍直接落真值 + 显式视口重申 ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 10, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  for (let i = 0; i < 4; i++) { nowMs += 50; pump(); }  // clock 150: 插值中
  ok("S11 前置: 在途拍插值中(尾点偏离真值)", u._qbBeat.anim !== null && u.data[1][4] > 10
    && u.data[1][4] < 30);
  self._qbChartRescale("global");
  ok("S11 rescale: 在途拍终止 + 真值直接落袋 + setData + 显式锚视口重申 [1030,1150]"
    + "(锚记账不动 —— y 重排不搬窗口)", rafMap.size === 0 && u._qbBeat.anim === null
    && u.data[1][4] === 30 && u.data[2][4] === 60 && u.setDataCount === 1
    && u.scales.x.min === 1030 && u.scales.x.max === 1150);
  pump();
  ok("S11 rescale 后无残余帧", u.setDataCount === 1 && u._qbBeat.anim === null);
}
// —— S12: 零变化连拍(plan §03 I6 行验收列「Δ≈0 连拍 10 次叠加层零绘制(静态网格不计)」
//          的电池级等价)。F6/D3 后口径: 连拍不整拍静默 —— 值>0 每拍出 fx 的 impact 窗,
//          每拍 fx 即抛即清(收敛帧清场零残留)、数据面零改写、显式视口每拍落笔(静止态同值)、
//          setData 恰收敛帧一笔; 全静默半边(真 0)归 S12b。 ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1150, 30, SPAN1, 30, 60);  // 锚已收敛 = 尾: 每一拍都是零变化拍
  self._qbCharts = { global: u };
  const d0 = u.setDataCount;
  let clean = true;
  for (let i = 0; i < 10; i++) {
    const xBefore = u.setScaleLog.filter((r) => r[0] === "x").length;
    self._qbBeatStart("global", u);
    if (!(u._qbBeat.anim !== null && u._qbBeat.anim.fx !== null && u._qbBeat.anim.fx.lv === 1
      && u._qbBeat.anim.needsShift === false && u._qbBeat.anim.needsTail === false)) clean = false;
    const xw = u.setScaleLog.filter((r) => r[0] === "x").slice(xBefore);
    if (!(xw.length === 1 && xw[0][1] === 1030 && xw[0][2] === 1150)) clean = false;
    drain();
    if (!(u._qbBeat.anim === null && u.setDataCount === d0 + i + 1
      && u.data[1][4] === 30 && u.data[2][4] === 60
      && u.scales.x.min === 1030 && u.scales.x.max === 1150)) clean = false;
  }
  ok("S12 零变化连拍 10 次(F6 口径): 每拍 fx 在场即抛即清(收敛帧清场零残留), 数据面零改写,"
    + " 显式视口每拍同值落笔(零位移 -> 目标锚), setData 恰收敛帧一笔(叠加层零累积 —— I6)", clean);
}
{
  // 真 0 连拍(F6 后全静默面只属于真 0/缺口): 双轨恒 0 -> lead=null -> spawn null ->
  // 连拍 10 次每拍零 rAF 零 anim 零数据提交; 显式视口照常落笔(视口面非数据面)。
  const u = mkU(XS1, [0, 0, 0, 0, 0], [0, 0, 0, 0, 0]);
  u._qbBeat = mkBeat(1150, 30, SPAN1, 0, 0);
  self._qbCharts = { global: u };
  const at0 = { scale: u.setScaleLog.length, data: u.setDataCount, redraw: u.redrawCount };
  let silent = true;
  for (let i = 0; i < 10; i++) {
    self._qbBeatStart("global", u);
    if (rafMap.size !== 0 || u._qbBeat.anim !== null) silent = false;
    if (u.setDataCount !== at0.data || u.redrawCount !== at0.redraw) silent = false;
    if (u.setScaleLog.length !== at0.scale + 2 * (i + 1)) silent = false;
  }
  ok("S12b 双轨真 0 零变化连拍 10 次: 每拍零 rAF 零 anim 零数据提交(I10/D2) + 显式视口照常"
    + " 落笔(静止态)", silent);
}
// —— S13: 动画中悬停读数面(I4 行为化, 静态钉 i 的运行时等价): tooltip 读 points 真值,
//          与 L1 插值写面(u.data)零交集; 索引钳制(越界/负值 -> null) ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 10, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  for (let i = 0; i < 4; i++) { nowMs += 50; pump(); }  // clock 200: 尾点插值中(收敛窗内)
  ok("S13 前置: 动画在途且 u.data 尾点已偏离真值(插值写面有假值)", u._qbBeat.anim !== null
    && u.data[1][4] > 10 && u.data[1][4] < 30);
  self.qbHistData = { points: [{ t: 1030, up: 30, dl: 60 }, null, { t: 1090, up: 28, dl: 58 },
      { t: 1120, up: 29, dl: 59 }, { t: 1150, up: 30, dl: 60 }],
    limits: [], meta: { interval_s: 30 } };
  self.qbHistHoverIdx = 4;
  self.qbHistHoverLeft = 0;
  self._qbChartWs = { global: 800 };
  self.fmtTime = (ts) => "T" + ts;
  const h = self._qbHoverOf("global");
  ok("S13 动画中悬停: 读 points 真值 30/60(不读 u.data 插值面 —— tooltip 与已落袋真值逐字一致)",
    !!h && h.up === 30 && h.dl === 60 && h.gap === undefined && h.flip === false);
  self.qbHistHoverIdx = 99;
  ok("S13 索引越界 -> null(I8 钳制: 不越界读不造 undefined)", self._qbHoverOf("global") === null);
  self.qbHistHoverIdx = -1;
  ok("S13 负索引 -> null", self._qbHoverOf("global") === null);
  self.qbHistHoverIdx = 1;
  const hg = self._qbHoverOf("global");
  ok("S13 缺口桶悬停: gap=true + 区段 mid(链中间的洞走区段判据 —— 链 [0,4] 内 idx1 的洞), 同样零 u.data 触碰",
    !!hg && hg.gap === true && hg.zone === "mid");
  self.qbHistData = { points: [{ t: 1030, up: 30, dl: 60 }, { t: 1060, dl: null, up: null },
      { t: 1090, up: 28, dl: 58 }, { t: 1120, up: 29, dl: 59 }, { t: 1150, up: 30, dl: 60 }],
    limits: [], meta: { interval_s: 30 } };
  self.qbHistHoverIdx = 1;
  const hg2 = self._qbHoverOf("global");
  ok("S13b 显式空值点悬停(schema=2): gap=true + 区段 mid(双 null 分支真执行 —— 不按数据点渲染"
    + " null 速率, 零 u.data 触碰)",
    !!hg2 && hg2.gap === true && hg2.zone === "mid" && hg2.up === undefined && hg2.dl === undefined);
  self.qbHistHoverIdx = 0;
  const ht2 = self._qbHoverOf("global");
  ok("S13b 对照: 空值点列的真值点照常出速率(gap 分支不误吞真值点)",
    !!ht2 && ht2.up === 30 && ht2.dl === 60 && ht2.gap === undefined);
  self.qbHistData = undefined;
  drain();
}
// —— S14: 打断续滑(统一语义, 计划 26-11-22-0858; 旧方向B S21/S24/S25/S26 四场景随「在途锚
//          直读」统一为一族): 在途平移拍被零位移对账拍打断(GET 落袋撞滑动窗)—— 新拍从在途锚
//          续滑剩余位移(视口连续零回跳; 旧形态此处视口会跳回列全宽 auto) ——
{
  global.window.AQB_FX_CFG = CFG_ON;
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 30, 60);   // 拍 A: 锚 1120 -> 1150 平移
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  for (let i = 0; i < 3; i++) { nowMs += 50; pump(); }   // clock 150: 平移中段
  const hold = _qbAnimAnchorAt(u._qbBeat.anim);
  ok("S14 捕获: 在途平移拍取消瞬间锚位(自身状态直读 —— 旧 _qbInheritedViewport 公式重建退役)",
    hold > 1120 && hold < 1150);
  // 零位移对账拍打断(GET 落袋, 列同形同值: 尾 1150 == st.anchor -> delta=0)
  const logLenA = u.setScaleLog.length;
  self._qbBeatStart("global", u);
  const jx = u.setScaleLog[logLenA];
  const jy = u.setScaleLog[logLenA + 1];
  ok("S14 判定帧: 零位移打断照续滑(剩余位移 > 0 -> slide), 视口落打断瞬间锚位(零回跳 —— 旧形态"
    + " 此处会落到列全宽 auto)+ x/y 钉成对 + anim anchorFrom = 在途锚",
    rafMap.size === 1 && !!jx && jx[0] === "x"
    && Math.abs(jx[1] - (hold - SPAN1)) < 1e-9 && Math.abs(jx[2] - hold) < 1e-9
    && !!jy && jy[0] === "y"
    && u._qbBeat.anim !== null && u._qbBeat.anim.needsShift === true
    && Math.abs(u._qbBeat.anim.anchorFrom - hold) < 1e-9
    && u._qbBeat.anim.anchorTo === 1150);
  const logLenB = u.setScaleLog.length;
  drain();
  const xLog14 = u.setScaleLog.slice(logLenB).filter((r) => r[0] === "x");
  ok("S14 收敛: 剩余位移滑完(min 从打断位单调滑向 1030, 全程无回跳) + 显式视口重申 [1030,1150]"
    + " + 锚记账落位", u._qbBeat.anim === null && u.setDataCount === 1
    && xLog14.length > 2
    && xLog14.every((r, i) => i === 0 || r[1] >= xLog14[i - 1][1] - 1e-9)
    && xLog14[0][1] >= hold - SPAN1 - 1e-9 && xLog14[xLog14.length - 1][2] === 1150
    && u.scales.x.min === 1030 && u._qbBeat.anchor === 1150);
}
// —— S15: 真滚动打断(新样本拍打断在途平移拍: 尾点 +1 格真推进)—— 新拍从打断位续滑到新目标
//          (单调锚 max(旧目标, 新尾)), 不回跳旧锚 ——
{
  global.window.AQB_FX_CFG = CFG_ON;
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 30, 60);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  for (let i = 0; i < 3; i++) { nowMs += 50; pump(); }
  const hold15 = _qbAnimAnchorAt(u._qbBeat.anim);
  // 新样本拍打断(尾点 t 1180 推进一格 + 尾值真变化)
  u.data = [[1060, 1090, 1120, 1150, 1180], [0, 0, 0, 0, 80], [0, 0, 0, 0, 60]];
  const logLenC = u.setScaleLog.length;
  self._qbBeatStart("global", u);
  const jx15 = u.setScaleLog[logLenC];
  ok("S15 真滚动打断: 视口落打断位(min/max 都从打断位续滑 —— 不回跳旧锚 1120) + anim"
    + " anchorTo = 1180(单调锚 max(旧目标 1150, 新尾 1180))+ 尾值真变化 needsTail 同拍",
    rafMap.size === 1 && !!jx15 && jx15[0] === "x"
    && Math.abs(jx15[1] - (hold15 - SPAN1)) < 1e-9 && Math.abs(jx15[2] - hold15) < 1e-9
    && u._qbBeat.anim.anchorTo === 1180 && u._qbBeat.anim.needsTail === true
    && u._qbBeat.anim.needsShift === true);
  const logLenD = u.setScaleLog.length;
  drain();
  const xLog15 = u.setScaleLog.slice(logLenD).filter((r) => r[0] === "x");
  ok("S15 收敛: 平移滑过旧目标 1150 滑向新尾 1180(帧循环 x 提交末笔 max > 1150)"
    + " + 尾值 80 真值写回 + 显式视口 [1060,1180]",
    u._qbBeat.anim === null && u.data[1][4] === 80
    && xLog15.length >= 2 && xLog15[xLog15.length - 1][2] > 1150
    && u.scales.x.min === 1060 && u.scales.x.max === 1180);
}
// —— S16: 换窗(rewin)打断在途平移拍不续滑 —— 几何不连续瞬时落地到新窗长锚视口(继承位让位
//          原生锚形; 旧继承门 !rewin 语义承袭) ——
{
  global.window.AQB_FX_CFG = CFG_ON;
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 30, 60);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  for (let i = 0; i < 3; i++) { nowMs += 50; pump(); }
  const logLenE = u.setScaleLog.length;
  // 换窗打断(组距标称 30 -> 60 + 窗长 120 -> 240 = 真换档) —— meta 在拍 A 起拍之后才落,
  // 拍 A 走 st 回落正常滑动, 打断拍读新 meta 判 rewin(生产换窗 = 新 meta 随响应落袋)。
  self.qbHistData = { meta: { interval_s: 60, span_s: 240 } };
  u.data = [[1000, 1060, 1120, 1180, 1240], [7, 0, 0, 0, 80], [9, 0, 0, 0, 60]];
  self._qbBeatStart("global", u);
  const jx16 = u.setScaleLog[logLenE];
  ok("S16 rewin 打断不续滑: 瞬时落地新窗长锚视口 [1000,1240](尾 1240 - span 240, 不落打断位)"
    + " + anim 无 needsShift + step/span 重定标", rafMap.size === 1 && !!jx16 && jx16[0] === "x"
    && jx16[1] === 1000 && jx16[2] === 1240
    && u._qbBeat.anim !== null && u._qbBeat.anim.needsShift === false
    && u._qbBeat.step === 60 && u._qbBeat.span === 240);
  drain();
  ok("S16 rewin 打断收敛: fx-only 拍照常收口 + 显式视口保持", u._qbBeat.anim === null
    && u.scales.x.min === 1000 && u.scales.x.max === 1240);
  self.qbHistData = undefined;
}
// —— S17: 旧窗响应晚到(tail < 锚)不回拖 —— 单调锚(不变量(1))调度器面: 视口静止在当前锚 ——
{
  global.window.AQB_FX_CFG = CFG_ON;
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1150, 30, SPAN1, 30, 60);   // 锚已收敛 1150
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);   // 先落一笔目标视口 [1030,1150]
  drain();
  const minBefore = u.scales.x.min;
  // 旧窗响应(尾 1120 < 锚 1150)落袋: delta=0 -> 视口静止(不回拖)
  u.data = [[1000, 1030, 1060, 1090, 1120], [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]];
  self._qbBeatStart("global", u);
  ok("S17 单调锚: 尾回退(delta<0 -> j.anchor=max=1150)零位移 -> 视口静止 [1030,1150](不回拖)"
    + " + 锚记账保持", u.setScaleLog.filter((r) => r[0] === "x").slice(-1)[0][1] === 1030
    && u.scales.x.min === minBefore && u._qbBeat.anchor === 1150
    && u._qbBeat.anim !== null && u._qbBeat.anim.needsShift === false);
  drain();
  ok("S17 收敛: 视口恒 [1030,1150]", u._qbBeat.anim === null
    && u.scales.x.min === 1030 && u.scales.x.max === 1150);
}
// —— S18: instant 档(gate 拒绝)瞬时落地目标锚视口 —— 旧方向A「auto 落地含补点全宽 = 恒定压缩」
//          变体随补点退役结构性消失: 显式目标视口恒等名义窗 ——
{
  global.window.AQB_FX_CFG = { enabled: true, on: true, shiftRatio: 0.6, shift: "instant" };
  const u = mkU([1060, 1090, 1120, 1150, 1180], [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1150, 30, SPAN1, 30, 60);   // delta=30 滑动候选
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("S18 instant 档: gate 拒绝 -> 瞬时落地目标锚视口 [1060,1180](跨度恰名义窗 —— 压缩不可表达)"
    + " + 零滑动帧 + fx 照常在场", rafMap.size === 1
    && u.setScaleLog.filter((r) => r[0] === "x").length === 1
    && u.setScaleLog[0][1] === 1060 && u.setScaleLog[0][2] === 1180
    && u._qbBeat.anim !== null && u._qbBeat.anim.needsShift === false
    && u._qbBeat.anim.fx !== null);
  drain();
  ok("S18 instant 档收敛: 显式视口保持 [1060,1180]", u._qbBeat.anim === null
    && u.scales.x.min === 1060 && u.scales.x.max === 1180);
  global.window.AQB_FX_CFG = CFG_ON;
}
// —— S19: 建图拍底座: 真 _qbChartBuild + 桩 uPlot/DOM 全链跑通 —— 拍底座 anchor/step/span
//          初值取列尾/meta 组距标称/名义窗长 + 建图初始视口播种(免首绘 auto 全列宽闪帧) ——
{
  global.document.getElementById = () => null;
  global.document.createElement = () => ({});
  global.document.head = { appendChild() {} };
  global.document.documentElement = { addEventListener() {} };
  global.getComputedStyle = () => ({ getPropertyValue: () => "" });
  global.ResizeObserver = function () { return { observe() {}, disconnect() {} }; };
  let builtOpts = null;
  global.uPlot = function (opts, data) {
    builtOpts = opts;
    return { root: { isConnected: true, querySelector: () => null }, data,
      scales: { x: { min: data[0][0], max: data[0][data[0].length - 1] }, y: { min: 0, max: 1 } },
      bbox: { left: 60, top: 10, width: 800, height: 300 },
      setData() {}, redraw() {}, setScale() {}, destroy() {} };
  };
  const host19 = { isConnected: true, clientWidth: 800, clientHeight: 300, addEventListener() {} };
  self.$refs = { qbChartHost: host19 };
  self.drawerIsTraffic = true;
  self.drawer = { open: true, scope: "global" };
  self.page = "groups";
  self._qbCharts = {};
  self._qbChartRos = {};
  self._qbThemeBound = false;
  // schema=2 相位抖动列(真值 t 间距 29/2/29/30 浮动) + meta 组距标称 30 / 名义窗长 150
  self.qbHistData = { points: [{ t: 1000, up: 1, dl: 2 }, { t: 1029, up: 3, dl: 4 },
      { t: 1031, up: 5, dl: 6 }, { t: 1060, up: 7, dl: 8 }, { t: 1090, up: 9, dl: 10 }],
    totals: [], limits: [],
    meta: { interval_s: 30, span_s: 150, sample_interval_s: 1.5, schema: 2, stride: 1 } };
  self._qbChartBuild("global");
  const u19 = self._qbCharts.global;
  ok("S19 建图拍底座(anchor = 列尾真值 1090 / step = meta 组距标称 30(非 xs[1]-xs[0]=29) /"
    + " span = meta 名义窗长 150) + 悬停锚 anchor.xs 全列真值",
    !!u19 && u19._qbBeat.anchor === 1090 && u19._qbBeat.step === 30 && u19._qbBeat.span === 150
    && !!self._qbAnchors.global && self._qbAnchors.global.xs.length === 5);
  ok("S19 建图初始视口播种: opts.scales.x.min/max = [锚-span, 锚] = [940,1090](免首绘 auto 全列宽"
    + " 闪帧 —— 旧 auto 起步随显式视口换代)",
    !!builtOpts && builtOpts.scales.x.min === 940 && builtOpts.scales.x.max === 1090);
  self.qbHistData = undefined;
  self.$refs = undefined;
  self.drawerIsTraffic = false;
  self.drawer = { open: false, scope: "" };
  self.page = "";
  self._qbThemeBound = false;
}
// —— S20b: 收敛帧显式视口重申的变异盲区封堵(列含余量): 列 = [余量点 1000] + 窗内 [1030..1150]
//          —— setData 交还的 auto = 列全宽 [1000,1150](跨度 150 != 名义窗 120), 收敛帧必须重申
//          锚视口 [1030,1150] —— 重申行删除即本用例红(其余场景列恒真值无余量, auto 与锚视口
//          同形拦不住) ——
{
  const u = mkU([1000].concat(XS1), [0, 0, 0, 0, 0, 30], [0, 0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 0, 0);   // 锚 1120, 尾 1150 -> delta=30 平移; 双轨有收敛面(shown=0 vs 尾值 30/60 经 _qbFxTrackNext -> needsTail=true), 断言面不变
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("S20b 起拍: 视口落滑动起点 [1000,1120](余量点 1000 恰贴视口左缘 —— 左缘裁剪数据在位)",
    u.setScaleLog.length === 2 && u.setScaleLog[0][1] === 1000 && u.setScaleLog[0][2] === 1120);
  drain();
  ok("S20b 收敛: setData 交还列全宽 auto [1000,1150] 被显式锚视口 [1030,1150] 覆盖(跨度恰名义窗)"
    + " —— 收敛帧重申行删除即本断言红(变异盲区封堵)",
    u._qbBeat.anim === null && u.scales.x.min === 1030 && u.scales.x.max === 1150
    && u.scales.x.max - u.scales.x.min === SPAN1);
}
// —— S20c: 余量持峰(收敛帧 y 成对钉的变异盲区封堵): 余量列含真实峰值点(80 > 可视窗峰 60)——
//          判定帧全列扫描钉 y=84, 收敛帧 setData 后 x 重申的 pending 被 redraw(false,true) 消费
//          时 vendor 按锚窗可视数据重推 y(余量峰值剔出 -> 63), 不成对钉即终态 y=63 != 全列钉值
//          84 —— 每拍纵轴泵动两次(收敛帧掉档/下拍判定帧弹回), 峰值滑出余量才止 ——
{
  const u = mkU([1000].concat(XS1), [80, 0, 0, 0, 0, 30], [0, 0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 0, 0);   // 锚 1120, 尾 1150 -> delta=30 平移
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("S20c 起拍: 全列扫描钉 y=84(余量峰值 80 入档 —— 全列真值基准, 非可视窗) + 视口落滑动起点"
    + " [1000,1120]",
    u.setScaleLog.length === 2 && u.setScaleLog[0][0] === "x"
    && u.setScaleLog[0][1] === 1000 && u.setScaleLog[0][2] === 1120
    && u.setScaleLog[1][0] === "y" && u.setScaleLog[1][2] === 84);
  const ySeen20c = [];
  let guard20c = 0;
  while (rafMap.size && guard20c++ < 200) {
    nowMs += 50;
    pump();
    if (u._qbBeat.anim) ySeen20c.push(u.scales.y.max);
  }
  ok("S20c 收敛: 终态 y == 全列钉值 84 且动画期零泵动(可视窗基准 63 被成对钉盖住 —— 收敛帧 y"
    + " 钉行删除即红)",
    u._qbBeat.anim === null && ySeen20c.length > 0 && ySeen20c.every((v) => v === 84)
    && u.scales.y.max === 84 && u.scales.x.min === 1030 && u.scales.x.max === 1150);
}
  ok("L9c 摘要窗内桶数(schema=2): 余量列不计(t >= 尾t − span_s 现数), 缺 span_s/旧契约回落全列长"
    + " —— 变异面: 比较符/线常数/回落分支各自变异即红",
    (() => {
      const mkVmL = (data) => Object.assign(Object.create(self), { qbHistData: data });
      const win = { points: [{ t: 1000, up: 1, dl: 2 }, { t: 1010, up: 1, dl: 2 }, { t: 1020, up: 1, dl: 2 }],
        totals: [], limits: [], meta: { schema: 2, interval_s: 10, span_s: 20 } };
      const margin = { points: [{ t: 995, up: 1, dl: 2 }].concat(win.points),
        totals: [], limits: [], meta: { schema: 2, interval_s: 10, span_s: 20 } };
      const agg = { points: [null, { up: 5 }, null, { up: 7 }], totals: [], limits: [],
        meta: { interval_s: 3600 } };
      const r1 = mkVmL(margin)._qbSummaryOf("global");   // 余量点 995 < 1020-20=1000 -> 不计
      const r2 = mkVmL(agg)._qbSummaryOf("global");      // 旧契约回落全列长 4
      return !!r1 && r1.buckets === 3 && !!r2 && r2.buckets === 4
        && mkVmL(win)._qbSummaryOf("global").buckets === 3;
    })());
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));

"""


def test_frontend_qb_beat_kernel_battery():
    """节拍内核 S1 电池 + 接缝静态钉(plan 26-11-12-1139 §03 节奏模型/L0/L1, §06 S1 行)

    行为面(node 电池, 无 node 静默跳过, 同 _NODE_QB_TRAFFIC_PROBE 口径):
    1. 节奏公式四组(I1/I2): multiplier 1(1.5s->600ms)/2(3s->夹顶 1000)/8(12s->夹顶)/600s 长窗
      (夹顶); beat 下限 320 与非法 period 防御;
    2. 每拍时间线(§03 公式代码块): impact 0.12 / shift=shiftRatio×beat(防御夹取 [0.2,1] 与
      缺省 0.6)/ converge [0,0.6](t=0 起步 —— B5/D1; impact 窗 shown 已移动不再钉 prev) /
      tail = min(period-beat, 2000) 封顶非常驻(P5);
      animEnd <= beat <= 1000 全域扫(I1 真值在 t<=beat<=1s 完全落地的可验证面, 公式
      max(shiftRatio,0.6)×beat 不变);
    3. easeOut 单调无 overshoot(D9 禁 spring): 1000 采样单调不减、恒在 [0,1]、端点/特征值;
      越界夹取保留(p=clock/convergeMs 越界自然落 prev/target 端点); I4 全域 clock 扫
      (0..1.2×beat, 含 p>1 段)单调无 overshoot 且值恒 [prev,target];
    4. 0.75px 最小可见位移规则: 短窗播 L0 / 长序列(旧 2880 点 24h 形, F1 后生产不可达, 保留为内核行为钉)瞬时 / 0.75 边界(>=)/ 量不到宽瞬时;
    5. L1 双轨独立(I10/D2): 上传 Δ=0 恒 Lv.1 下限(F1 值>0) + 下载 Lv.3 各自正确; Δ 分档端点归属(0.005/0.05/0.30, 上限不变); 真 0/缺口轨恒静默;
      缺口轨 live=false 不插值(D4)/复活轨直落真值不造斜坡/分母可视下限防爆炸/0->0 守卫;
    6. 以显示值接续不回跳(I3): 打断中值作下一拍 prev, 上下行收敛序列单调落在 [prev,target] 内、
      终点恰真值;
    7. 调度器行为面(_NODE_QB_BEAT_SCHED_PROBE: 真 mixin 方法 + **提交语义忠实 vendor 的桩 uPlot**
      (setScale 攒 pending、x 提交即 An(!0)、y 无钉按可视窗重算/有钉原样拷贝, S0 对照用例先证桩
      会漂移) + 假 rAF/时钟, 逐帧断言): 完整一拍(起拍视口摆回旧位 [xs0-old] + 尾点摆回显示值
      -> 逐帧 dx 单调收缩归零 + 两轨尾点单调收敛 + 收敛帧 setData 交还 auto/真值写回/强制轴重算,
      动画结束-判定 <= beat = I1 电池级)/打断接续(中断值作新拍 prev 不回跳, 旧 rAF 已摘)/页面
      隐藏暂停(时钟冻结零变化)与恢复接续(不吞隐藏时长不重播)/reduce 短路(零 rAF 零 setScale
      真值面) vs enabled=false 不短路(L0/L1 照常)/零变化拍 F6 环境层解绑(只跑 fx 的 impact
      窗, 数据面零 x 提交零改写; 真 0 全静默归 S7a)/长窗 0.75px(零 setScale 但尾点
      真变化仍收敛)/跨窗换档瞬时(数据/视口面 —— fx 照常在场, F6)/多桶滚动(roll 上界
      dx0>2x step)瞬时(同 F6 口径)/_qbChartDestroy 先摘 rAF
      后销毁无残余帧;
    8. I4 纵轴定档电池级(评审 #1 回归钉): 起拍与每个 shift 帧 setScale("x") 成对补 setScale("y",
      全窗真值档位 yMax = _qbYRange x _qbYCapOf 口径) —— 动画全程 y 恒定零漂移(桩忠实复刻下,
      无钉时 y 会随偏置窗剔出窗沿峰值垂直跳), 收敛帧与 x 重申成对钉同值(终态与全列钉值同尺
      —— 余量列持峰时 auto 重推按锚窗可视基准会泵动, S20c 封堵); x/y 提交计数相等;
      零变化滚窗(S7b)与纯数值收敛帧(S8)的 y 钉面各自覆盖;
    9. rescale 在途拍收口(评审 #6 回归钉): _qbChartRescale 在插值中触发 -> 在途拍终止 + 真值
      直接落袋 + setData 交还(不留半帧), 后续无残余帧;
    10. S4-a 盘点轮补三面(plan §10 探针的电池级等价; F1 后 S7b 改钉 fx 恒在场 lv=1 —— 值>0 恒 >=Lv.1, 原「双轨静默零装饰」面收窄为真 0/缺口轨(
      调度器面 —— L0 窗口滚动照滚); F6/D3 后 S7 改钉零变化拍只跑 fx 的 impact 窗(数据面零
      x 提交零改写)+ S7a 真 0 全静默 + S12 零变化连拍 10 次 fx 即抛即清(叠加层零累积)/S12b
      真 0 连拍全静默; S13 动画中悬停读数面行为化(_qbHoverOf 读 Vue points 真值 30/60 不读 u.data 插值面 +
      索引越界与负值 null(I8 钳制) + 链中洞 gap=true 区段 mid —— 静态钉 i 的运行时等价,
      「动画中悬停 tooltip 取值用例」不再依赖真浏览器) + S13b 显式空值点对照(schema=2 洞位
      {t, dl:null, up:null}: _qbHoverOf 双 null 分支真执行, 空值点不出速率出缺口文案 + 真值点
      照常出速率对照 —— 该分支回退成 !p 时全电池仍绿的变异盲区封堵, 评审 T3-R2)。
    11. 尾锚显式视口(计划 26-11-22-0858 换代; 旧 F5 补尾格/_qbRollJudge/_qbPadTailColumns/
      方向B打断继承四层退役): 纯函数面 _qbAnchorJudge(锚 = max(st.anchor, tail) 单调 —— 旧窗
      响应晚到不回拖; 组距标称/名义窗长变化 或 锚位移 > 2 组距滚动域 -> rewin 瞬时; 恰边界
      slide 保持)+ _qbAnimAnchorAt(在途锚现值单点 —— 帧循环与打断续滑共用, 公式漂移即续滑回跳)
      + _qbRetainHistory(GET 落地历史保留合并)+ _qbTrimStaleHead 余量线(span+2 组距) + 调度器面
      S14(零位移打断续滑全链)/S15(真滚动打断 —— 单调锚到新尾)/S16(rewin 打断瞬时落地)/S17
      (单调锚不回拖)/S18(instant 档瞬时落地目标锚视口 —— 方向A恒定压缩变体随补点退役消失)/
      S19(建图拍底座: anchor/step/span 初值 + 建图初始视口播种)/S20b(余量列盲区封堵 —— 收敛帧
      显式重申行删除即红)/S20c(余量持峰 —— 收敛帧 y 成对钉行删除即红, 终态 y == 全列钉值)。
    接缝面(静态钉):
    a. 续拉快路逐字序(尾锚显式视口): 纯 setData 落袋三列原样 -> 同帧 _qbBeatStart(补点构造/
      继承捕获退役 —— 打断续滑由判定帧读自身在途锚, 锚不依赖列形状, 无捕获时序约束);
    b. 显式视口无条件落笔(判定帧 setScale("x", 锚视口) + y 成对钉档)与每帧锚平移
      (_qbAnimAnchorAt 单点)与收敛帧 setData + 显式视口重申的成对在位;
    c. x 轴右缘刻位过滤 + 标签逐帧现算(issue 26-11-17-0936 三次纠正): 模块级
      _qbDropRightEdgeSplits 建图后挂 axes[0].splits 丢掉 >= vMax-eps 的右缘刻位;
      tick freeze 整体退役, 收敛帧 u.redraw(false, true) 强制轴重算保留;
    d. reduce 短路判据读 AQB_FX_CFG 的 on 有效值(on=false 的 reduce 分量才短路, I7);
    e. _qbChartDestroy 先 _qbBeatCancel 再 u.destroy()(换肤/关抽屉终止在途动画不留半帧);
    f. 面板 beat 展示值复用 _qbBeatMs 单点(第二份 clamp 公式退场);
    g. BOM 纪律: rAF/performance.now/document.hidden 只出现在 mixin 方法域, 模块级头部零触碰
      (node 探针 eval 本文件的顶层约束);
    h. I3 反向钉: 调度器域零 destroy/new uPlot/零 loading 触碰(逐帧 commit 只走 setScale/redraw);
    i. tooltip 读数面接缝(I4): _qbHoverOf 读 Vue points(d.points[i]) 不读 u.data —— 与 L1 尾点
      插值写面(u.data 绘制面)零交集, 动画期 tooltip 与已落袋真值逐字一致。
    k. 尾锚显式视口反向钉(计划 26-11-22-0858): 剥注释后 _qbRollJudge/_qbPadTailColumns/
      _qbInheritedViewport/_qbBeatVpRem/_qbPad 全文件零残留(四层退役件不得旁路回潮)/ 判定帧
      _qbAnchorJudge 单点消费(meta 组距标称/名义窗长)+ st.anchor/step/span 记账 / 收敛帧显式
      视口重申(dropPad slice 退役) / rescale 显式视口重申 / 悬停索引直通(单列恒等 —— 补点扣减
      退役) / yMax 全列扫描 + _qbLoad 取数窗口分量(stale 判据双路 + w0 快照)+ 历史保留合并
      单点(_qbRetainHistory 调用)。"""
    shared = os.path.join(STATIC_ROOT, "shared")
    js = open(os.path.join(shared, "qb_traffic_chart.js"), encoding="utf-8").read()
    # —— 接缝静态钉 ——
    # a. 快路逐字序(F5; 变长点列适配 26-11-18-0037 阶段 3; 方向B打断继承 2026-11-22):
    #    补尾格判定单点(stepNom = meta 组距标称)-> 打断继承捕获(先于 setData —— setData 会
    #    把视口重置成含补点全宽 auto, 之后再读只剩全宽态; 读的是 prev.data[0] = 拍 A 显示列
    #    补点在内)-> setData 落袋 -> _qbPad 记账 -> 同帧起拍带第三参(既有 setData/_qbBeatStart
    #    相邻语义保持)
    assert re.search(r"prev\.setData\(\[data\.xs, data\.up, data\.dl\]\);\n\s*"
                     r"this\._qbBeatStart\(scope, prev\);", js), \
        "续拉快路必须纯 setData 三列原样落袋 -> 同帧 _qbBeatStart(尾锚显式视口: 补点构造/继承" \
        "捕获退役 —— 打断续滑由判定帧读自身在途锚, 无捕获时序约束)"
    # b. L0 成对: 判定帧摆回旧位 + 每帧 dx 归零 + 收敛帧 setData 交还 auto 后显式重申;
    #    y 钉成对(I4 纵轴瞬时定档): x 提交会让 uPlot 按偏置可视窗重推 y(vendor qn: Kl.x 非 null
    #    -> An(!0) -> y.auto 重算) —— 起拍/每个 shift 帧/收敛帧重申的 setScale("x") 必须成对补
    #    setScale("y", 全窗真值档位), 纯数值收敛帧(y 钉 + redraw)同样要盖; 钉值口径 = 建图
    #    range 单点(_qbYRange x _qbYCapOf), 不是显示尾值。
    #    F5 摆回锚在真窗口上(min = xs[pad] - dxMin0(显示列首点真值实距, 补点不计入真窗口),
    #    max = xs[n-1] - dxN —— 尾组推进拍 dx0=0 max 滑 si)
    start_blk = re.search(r"_qbBeatStart\(scope, u\) \{\n(.*?)\n    \},", js, re.S)
    assert start_blk, "qb_traffic_chart.js 缺 _qbBeatStart(判定帧开工单点)"
    assert 'u.setScale("x", { min: vAnchor - j.span, max: vAnchor });' in start_blk.group(1), \
        "判定帧必须无条件显式落笔锚视口(尾锚显式视口不变量(1): setData 的列全宽 auto 恒偏宽," \
        "显式视口是唯一真值 —— 含零变化早退拍/reduce 拍; vAnchor = 滑动起点或目标锚)"
    frame_blk = re.search(r"_qbBeatFrame\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert frame_blk, "qb_traffic_chart.js 缺 _qbBeatFrame(每帧推进单点)"
    assert 'u.setScale("x", { min: anchor - a.span, max: anchor });' in frame_blk.group(1) \
        and "const anchor = _qbAnimAnchorAt(a);" in frame_blk.group(1) \
        and "if (anchor !== a.lastAnchor)" in frame_blk.group(1), \
        "L0 每帧按真实毫秒推进: anchor = anchorFrom + easeOut(clock/shiftMs) x 位移(两缘同步" \
        "平移 —— 尾锚显式视口; 提交守卫单锚位; 在途锚单点 _qbAnimAnchorAt 与打断续滑共用)"
    # issue 26-11-17-0936 12:35 根因纠正 + 第五次取证上调阈值: 末帧 rem 极小令 x.min 落在
    # 刻度整数边界前一丁点, uPlot splits 首刻位低一格单帧回跳。帧循环必须把 rem 低于阈值的
    # 残差精确钳零, 且 dx/min/max 三个方向都用钳零后的 r 派生(只钳 dx 会让 min/max 仍带残差)。
    # 真机捕获 clock=425 rem=1.71e-4 越过旧阈值 1e-4 未钳零, 残差 0.011px 却令整条网格线跳
    # 一格 —— 阈值上调 1e-3 覆盖末段两帧(4.05e-4/1.71e-4)提前钳零, 几何偏差 <0.01px。
    fb2 = frame_blk.group(1)
    assert "const anchor = _qbAnimAnchorAt(a);" in fb2 \
        and "if (anchor !== a.lastAnchor)" in fb2, \
        "L0 末帧 ulp 吸附: 锚位须取自单点 _qbAnimAnchorAt(钳零在单点内, issue 26-11-17-0936 " \
        "口径承袭 —— 残差视口令 splits 首刻位单帧回跳)"
    vpfn = re.search(r"function _qbAnimAnchorAt\(a\) \{\n(.*?)\n\}", js, re.S)
    assert vpfn and "_qbFxEaseOut(a.clock / a.tl.shiftMs)" in vpfn.group(1) \
        and "a.anchorFrom + (a.anchorTo - a.anchorFrom) * e" in vpfn.group(1) \
        and "_QB_FX_L0_SNAP_REM" in vpfn.group(1), \
        "在途锚现值必须单点 _qbAnimAnchorAt(easeOut + 末帧 ulp 吸附钳在单点内 —— 帧循环与打断" \
        "续滑共用, 两处公式漂移即续滑回跳)"
    assert "const _QB_FX_L0_SNAP_REM = 1e-3;" in js, \
        "L0 末帧 ulp 吸附阈值常量 _QB_FX_L0_SNAP_REM 缺位或未按第五次取证上调到 1e-3" \
        "(1e-4 不足: 真机 rem=1.71e-4 帧未钳零令 splits 首刻位单帧换格)"
    for name, blk in (("_qbBeatStart", start_blk.group(1)), ("_qbBeatFrame", frame_blk.group(1))):
        assert 'u.setScale("y", { min: 0, max: yMax });' in blk or 'u.setScale("y", { min: 0, max: a.yMax });' in blk, \
            f"{name} 缺 y 钉成对(x 提交不配 y 钉 = 动画期纵轴按偏置可视窗重推, I4 纵轴瞬时定档被破)"
    sb, fb = start_blk.group(1), frame_blk.group(1)
    assert sb.index('u.setScale("x", { min: vAnchor - j.span') \
        < sb.index('u.setScale("y", { min: 0, max: yMax });'), \
        "_qbBeatStart 的 y 钉必须紧跟 x 显式视口(同一提交批, 缺 y = 该提交按可视窗重推 y)"
    assert fb.index('u.setScale("x", { min: anchor - a.span') \
        < fb.index('u.setScale("y", { min: 0, max: a.yMax });'), \
        "_qbBeatFrame 的 y 钉必须紧跟 x 提交(同一提交批)"
    # 纯数值收敛帧必须先钉 y 再 redraw(S2-a 起 _qbBeatFrame 前段还有次区相位的清理 redraw,
    # 全方法体首现下标比对失真 —— 改在 tailChanged 块内定位, 守的是同一对不变量)
    tail_conv = re.search(r"if \(tailChanged && !dxChanged\) \{\n(.*?)\n      \}", frame_blk.group(1), re.S)
    assert tail_conv and 'u.setScale("y", { min: 0, max: a.yMax });' in tail_conv.group(1) \
        and tail_conv.group(1).index('u.setScale("y", { min: 0, max: a.yMax });') \
        < tail_conv.group(1).index("u.redraw();"), \
        "纯数值收敛帧必须先钉 y 再 redraw(redraw 内部 setScale(x, current) 同样触发 y 重推)"
    assert "_qbYRange(dmax, this._qbYCapOf(scope))[1]" in sb, \
        "y 钉值必须复用建图 range 单点口径(_qbYRange x _qbYCapOf = 真窗档位 yMax, 不是显示尾值)"
    conv_blk = re.search(r"_qbBeatConverge\(scope, u\) \{\n(.*?)\n    \},", js, re.S)
    assert conv_blk, "qb_traffic_chart.js 缺 _qbBeatConverge(收敛帧单点)"
    assert "u.setData([u.data[0], u.data[1], u.data[2]]);" in conv_blk.group(1) \
        and 'u.setScale("x", { min: st.anchor - st.span, max: st.anchor });' in conv_blk.group(1), \
        "收敛帧必须 setData 真值写回 + 显式锚视口重申(尾锚显式视口: setData 的 resetScales 交还" \
        "列全宽 auto 恒偏宽非真值, 必须重申 [st.anchor - st.span, st.anchor] —— 旧 dropPad slice" \
        " 摘补点随单列恒等退役)"
    assert 'u.setScale("y", { min: 0, max: a.yMax });' in conv_blk.group(1) \
        and conv_blk.group(1).index('u.setScale("x", { min: st.anchor - st.span, max: st.anchor });') \
        < conv_blk.group(1).index('u.setScale("y", { min: 0, max: a.yMax });'), \
        "收敛帧必须成对钉 y(setData 后 x 重申的 pending 被 redraw(false,true) 消费时 vendor qn 按" \
        "锚窗可视数据重推 y —— 余量列持峰即纵轴泵动两次, 峰值滑出余量才止; 成对钉 a.yMax 终态与" \
        "判定帧全列钉值同尺, 行为面 = S20c 余量持峰用例)"
    # c. x 轴右缘刻位过滤 + 标签逐帧现算(issue 26-11-17-0936 第三次纠正): 模块级包装单点
    conv_body = conv_blk.group(1)
    #    建图后挂 axes[0].splits, 丢掉 >= vMax - eps 的右缘刻位; tick freeze 整体退役。
    assert "const _QB_X_SPLIT_EPS = (max) => Math.max(1e-9, Math.abs(max) * 1e-12);" in js, \
        "右缘刻位容差必须模块级单点 eps=max(1e-9, |vMax|×1e-12)"
    assert "function _qbDropRightEdgeSplits(generator) {" in js \
        and "return raw.filter((v) => v < max - eps);" in js, \
        "x 轴 splits 包装必须丢掉 >= vMax - eps 的右缘刻位(最右纵线每两拍进出根治)"
    assert "u.axes[0].splits = _qbDropRightEdgeSplits(u.axes[0].splits);" in js, \
        "建图后必须把包装挂到 x 轴 splits(uPlot 建图时已把默认 generator 规范化进 axes[0].splits)"
    assert "_qbTickFreeze" not in js, \
        "tick freeze 必须整体退役(只冻文字不冻刻位 -> 标签与纵线错相跳)"
    assert "{ ...axis, values: (u, splits) => splits.map((ts) => this._qbTickLabel(ts, scope)) }," in js, \
        "x 轴标签必须每帧从实时 splits 现算(不得缓存/冻结)"
    # issue 26-11-17-0936 二次纠正(保留): L0 末帧钳零后收敛帧 scale 与末帧逐位相同, uPlot
    # 不置轴重算脏标记 -> 本次轴值不刷新。收敛帧必须在 setData 之后强制 mt=true 重算一次。
    assert "u.redraw(false, true);" in conv_body \
        and conv_body.index("u.setData([u.data[0], u.data[1], u.data[2]]);") \
        < conv_body.index("u.redraw(false, true);"), \
        "收敛帧 setData 后必须 u.redraw(false, true) 强制重算 axes(scale 未变时 uPlot 不会" \
        "重算 _values, 轴值刷新慢一拍 = issue 26-11-17-0936 二次根因回潮)"
    # d. reduce 短路读有效值单点(on = enabled && !reduce 的 S0-b 产物)
    assert "cfg.enabled === true && cfg.on === false" in start_blk.group(1) \
        and "window.AQB_FX_CFG" in start_blk.group(1), \
        "reduce 短路必须读 AQB_FX_CFG.on 有效值(只有 reduce 分量短路, enabled=false 不短路 —— §05.6)"
    # e. 销毁终止: _qbBeatCancel 先于 u.destroy()(换肤/关抽屉不留半帧)
    destroy_blk = re.search(r"_qbChartDestroy\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert destroy_blk and "_qbBeatCancel(" in destroy_blk.group(1) \
        and destroy_blk.group(1).index("_qbBeatCancel(") < destroy_blk.group(1).index("u.destroy()"), \
        "_qbChartDestroy 必须先摘节拍 rAF 再销毁图(终止在途动画, 不留半帧)"
    # f. 面板 beat 展示值复用单点(第二份公式退场)
    assert "Math.round(_qbBeatMs(this._qbFxCurPeriodMs()))" in js \
        and "Math.min(1000, Math.max(320" not in js, \
        "beat 展示值必须复用 _qbBeatMs 单点(内联 clamp 公式不得回潮 —— 双写即漂移)"
    # g. BOM 纪律: 模块级头部(window.AQB_QB_TRAFFIC 之前)**代码**零 BOM 触碰(注释先剥掉 ——
    #    注释里提到这些 API 是纪律说明不是调用)
    head = js.split("window.AQB_QB_TRAFFIC = {")[0]
    head_code = re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", head, flags=re.S))
    for bom in ("requestAnimationFrame", "performance.now", "document.hidden", "cancelAnimationFrame"):
        assert bom not in head_code, f"模块级头部代码不得触碰 BOM: {bom}(node 探针 eval 约束, 只准方法域惰性取)"
    # h. I3 反向钉: 调度器域零销毁重建/零 loading 触碰(逐帧 commit 只走 setScale/redraw)
    for blk in (start_blk.group(1), frame_blk.group(1), conv_blk.group(1)):
        assert "new uPlot" not in blk and "destroy(" not in blk and "loading" not in blk, \
            "节拍调度器域不得 destroy/new uPlot/触碰 loading 空态(I3 不闪; 逐帧 commit 只走 setScale/redraw)"
    assert "u.redraw();" in frame_blk.group(1), \
        "纯数值收敛帧(视口未动)必须显式 redraw 重建路径(尾点插值才可见)"
    # i. tooltip 读数面接缝(I4): hover 读 Vue points, 与 L1 插值写面(u.data)零交集
    hover_blk = re.search(r"_qbHoverOf\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert hover_blk and "d.points[i]" in hover_blk.group(1) and "u.data" not in hover_blk.group(1), \
        "悬停取值必须读 Vue points 真值(d.points[i]), 不得读 u.data —— L1 尾点插值写在 u.data 绘制面, 两面零交集"
    # j. rescale 在途拍收口(发现 #6): _qbChartRescale(y 切档/限速变化两入口)在在途拍内触发
    #    必须先落真值 + 终止拍, 再 setData 重排(否则动画帧的 y 钉盖过新档位
    #    一拍、偏置视口与新档位错配一帧); x 重申 + y 成对钉在位(钉 b 同款成对形态 ——
    #    静态钉面: 列与锚窗同形时行为电池拦不住 y 钉行被删); 行为面 = 调度器电池 S11
    rescale_blk = re.search(r"_qbChartRescale\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert rescale_blk, "qb_traffic_chart.js 缺 _qbChartRescale(y 轴重排单点)"
    rb = rescale_blk.group(1)
    assert "st.anim" in rb and "_qbBeatCancel(" in rb, \
        "_qbChartRescale 必须收口在途拍(落真值 + _qbBeatCancel), 再 setData 重排"
    assert rb.index("_qbBeatCancel(") < rb.index("u.setData([u.data[0], u.data[1], u.data[2]]);"), \
        "_qbChartRescale 必须先终止在途拍再 setData(重排不改数据, 终止即落真值不留半帧)"
    assert 'u.setScale("x", { min: stR.anchor - stR.span, max: stR.anchor });' in rb \
        and rb.index("u.setData([u.data[0], u.data[1], u.data[2]]);") \
        < rb.index('u.setScale("x", { min: stR.anchor - stR.span'), \
        "rescale 的 setData 交还列全宽 auto 后必须重申显式锚视口(尾锚显式视口不变量(1); 旧" \
        " dropPad slice/_qbPad 归零随单列恒等退役)"
    assert 'u.setScale("y", { min: 0, max: yMax });' in rb \
        and rb.index('u.setScale("x", { min: stR.anchor - stR.span') \
        < rb.index('u.setScale("y", { min: 0, max: yMax });') \
        and "const yMax = _qbYRange(dmax, this._qbYCapOf(scope))[1];" in rb, \
        "rescale 的 y 钉必须紧跟 x 重申成对(setData 后 x 重申的 pending 被消费时 vendor qn 按" \
        "锚窗可视数据重推 y —— 余量列持峰即两把尺; 重排的动机就是换档位, 按新 cap 全列重算" \
        " yMax 与判定帧基准同尺, 终态不成对钉即回退旧档一拍)"
    # k. 尾锚显式视口反向钉(计划 26-11-22-0858): 四层退役件剥注释后全文件零残留(不得旁路
    #    回潮) + 判定帧 _qbAnchorJudge 单点消费 + st.anchor/step/span 记账 + 悬停索引直通
    #    (单列恒等)+ yMax 全列扫描 + _qbLoad 取数窗口分量 + 历史保留合并单点。
    js_code = re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", js, flags=re.S))
    assert "_qbRollJudge" not in js_code and "_qbPadTailColumns" not in js_code \
        and "_qbInheritedViewport" not in js_code and "_qbBeatVpRem" not in js_code, \
        "尾锚显式视口退役件(_qbRollJudge/_qbPadTailColumns/_qbInheritedViewport/_qbBeatVpRem)" \
        "剥注释后全文件零残留(回潮即绕过三不变量)"
    assert "_qbPad" not in js_code, \
        "补点记账 u._qbPad 剥注释后零残留(单列恒等: store 列 == 显示列, 补点面不得回潮)"
    assert "const j = _qbAnchorJudge(st, xs[n - 1]," in start_blk.group(1) \
        and "st.anchor = j.anchor;" in start_blk.group(1) \
        and "st.step = j.step;" in start_blk.group(1) and "st.span = j.span;" in start_blk.group(1), \
        "判定帧必须走 _qbAnchorJudge 单点(meta 组距标称/名义窗长入参)+ st.anchor/step/span " \
        "跨拍记账(单调锚与换档判据的单点消费面)"
    assert "this[def.hoverIdx] = idx;" in js \
        and "idx - (u._qbPad" not in js_code, \
        "悬停索引必须直通(单列恒等: store 列 == 显示列, 补点扣减面随补点退役)"
    assert "for (let i = 0; i < n; i++)" in start_blk.group(1), \
        "yMax 扫描必须全列(单列恒等: 列即真值, 无补点格跳过面)"
    assert "const anchorPrev = anchorHold != null ? anchorHold : anchorTo - j.delta;" in start_blk.group(1) \
        and "const disp = anchorTo - anchorPrev;" in start_blk.group(1), \
        "判定帧视口锚三态必须经 anchorPrev/disp 单点(打断续滑 anchorHold 与上一收敛锚统一" \
        " —— 全新位移拍与打断续滑拍同路, 旧 roll 伪真继承特判退役)"
    # 取数窗口分量钉(不变量(3))在 test_frontend_qb_traffic_chart_wiring(_qbLoad 块在该电池钉)。
    assert "_qbRetainHistory(oldPoints, d.points, keepLine)" in js \
        and "const oldPoints = this[def.data] && Array.isArray(this[def.data].points)" in js, \
        "GET 落地必须走历史保留合并单点(旧列快照先于整列替换捕获 —— 余量列回填, G-B 防回潮)"
    # —— 行为面 node 电池(纯函数面 + 调度器行为面各一发) ——
    node = shutil.which("node")
    if not node:
        return
    for probe, tag in ((_NODE_QB_BEAT_PROBE, "节拍内核"), (_NODE_QB_BEAT_SCHED_PROBE, "节拍调度器")):
        proc = subprocess.run(
            [node, "-e", _NODE_STDIN_WRAPPER,
             os.path.join(shared, "qb_traffic_chart.js")],
            input=probe,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace"
        )
        assert proc.returncode == 0, f"{tag} node 电池跑挂: {proc.stderr.strip()}"
        report = json.loads(proc.stdout.strip().splitlines()[-1])
        assert report["failed"] == [], \
            f"{tag}电池 {report['ok']}/{report['total']} 过, 失败: {report['failed']}"


# 视觉引擎 V + N 层 node 电池(S2-a, plan 26-11-12-1139 §03 V 表/N 节/D1-D4): 常量/仲裁/预算/
# 粒子运动/清单确定性真跑。new Function 取出口径(同 _NODE_QB_BEAT_PROBE); 无 node 静默跳过。
_NODE_QB_FXVIS_PROBE = r"""
const fs = require("fs");
global.window = {};
const src = fs.readFileSync(process.argv[1], "utf8");
const {
  _QB_FX_LAYER_ORDER, _QB_FX_N_WHITELIST, _QB_FX_N_BLACKLIST, _QB_FX_LV_COLORS,
  _QB_FX_BLUR_CAPS, _QB_FX_RING_SIDES, _QB_FX_PART_MAX, _QB_FX_SHARD_MAX,
  _QB_FX_NEON_RATIO, _QB_FX_PART_RATIO, _QB_FX_RING_RATIO, _QB_FX_Y_GAP_PX, _QB_FX_SLICES_MAX,
  _QB_FX_SLICE_SHAKE_PX, _QB_FX_TAIL_PTS_MAX,
  _QB_FX_ANCHOR_SPIN_MS,
  _qbFxLead, _qbFxPartCap, _qbFxAlloc, _qbFxGapScale, _qbFxNeonQ, _qbFxRingAt,
  _qbFxParticleAt, _qbFxSpawnSpecs, _qbFxTearSlices, _qbFxRand,
} = new Function(src + "\nreturn { _QB_FX_LAYER_ORDER, _QB_FX_N_WHITELIST, _QB_FX_N_BLACKLIST,"
  + " _QB_FX_LV_COLORS, _QB_FX_BLUR_CAPS, _QB_FX_RING_SIDES, _QB_FX_PART_MAX, _QB_FX_SHARD_MAX,"
  + " _QB_FX_NEON_RATIO, _QB_FX_PART_RATIO, _QB_FX_RING_RATIO, _QB_FX_Y_GAP_PX, _QB_FX_SLICES_MAX,"
  + " _QB_FX_SLICE_SHAKE_PX, _QB_FX_TAIL_PTS_MAX, _QB_FX_ANCHOR_SPIN_MS,"
  + " _qbFxLead, _qbFxPartCap, _qbFxAlloc, _qbFxGapScale, _qbFxNeonQ, _qbFxRingAt,"
  + " _qbFxParticleAt, _qbFxSpawnSpecs, _qbFxTearSlices, _qbFxRand };")();
/* I9 逐元素窗常量(S2 模板保真二轮: 顶门最大窗 0.7 / 切片独立窗 0.25 / 束 fade 窗 0.7 —— 旧
 * 「0.55 单一顶门」退役; 常量未落时 EXTRA 取空由 ok() 判红, 不炸整探针) */
const EXTRA = (() => {
  try {
    return new Function(src + "\nreturn { _QB_FX_TOP_RATIO, _QB_FX_SLICE_RATIO, _QB_FX_BEAM_RATIO };")();
  } catch (e) { return {}; }
})();
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
// —— A. I6 图层顺序常量(违反即判失败的单点描述) ——
ok("I6 层序七层逐字", JSON.stringify(_QB_FX_LAYER_ORDER)
  === JSON.stringify(["bg", "grid", "geometry", "neon", "curve", "anchor", "hud"]));
ok("I6 层序: geometry/neon 恒在 curve 之前(装饰不压曲线), anchor 在 curve 之后",
  _QB_FX_LAYER_ORDER.indexOf("geometry") < _QB_FX_LAYER_ORDER.indexOf("curve")
  && _QB_FX_LAYER_ORDER.indexOf("neon") < _QB_FX_LAYER_ORDER.indexOf("curve")
  && _QB_FX_LAYER_ORDER.indexOf("anchor") > _QB_FX_LAYER_ORDER.indexOf("curve"));
// —— B. I11 N 层白名单/黑名单 ——
ok("I11 白名单六元素逐字(判定线短亮段/环外圈/粒子外圈/锚辉光/Lv 徽标/数值光带辉光 bandHalo —— S2-b)",
  JSON.stringify(_QB_FX_N_WHITELIST)
  === JSON.stringify(["judgeFlash", "ringOuter", "partOuter", "anchorHalo", "lvBadge", "bandHalo"]));
ok("I11 黑名单八元素逐字(曲线/绘图区背景/右缘/网格/tooltip/图例/限速虚线恒静态)",
  JSON.stringify(_QB_FX_N_BLACKLIST)
  === JSON.stringify(["curveUp", "curveDl", "plotBg", "edgeBg", "grid", "tooltip", "legend", "limitDash"]));
ok("I11 白名单与黑名单零交集", _QB_FX_N_WHITELIST.every((w) => _QB_FX_N_BLACKLIST.indexOf(w) < 0));
// —— C. V1 Lv 色表(plan §03 V1 行逐字; 四皮肤无令牌已核查, 计划色值常量) ——
ok("V1 Lv 色表: Lv.1 蓝 #7AD9FF / Lv.2 金 #FEFFA9 / Lv.3 品红 #FF6BD6",
  _QB_FX_LV_COLORS[1] === "#7AD9FF" && _QB_FX_LV_COLORS[2] === "#FEFFA9" && _QB_FX_LV_COLORS[3] === "#FF6BD6");
ok("V1 三档配色 shadowBlur 上限: neon 10 / glitch 14 / calm 0",
  _QB_FX_BLUR_CAPS.neon === 10 && _QB_FX_BLUR_CAPS.glitch === 14 && _QB_FX_BLUR_CAPS.calm === 0);
ok("V2 环边数映射: Lv.1 三边 / Lv.2 六边 / Lv.3 八边",
  _QB_FX_RING_SIDES[1] === 3 && _QB_FX_RING_SIDES[2] === 6 && _QB_FX_RING_SIDES[3] === 8);
ok("锚旋转周期常量 2639ms(C1/D6: 2πx420 取整 —— 模板 rot=t/420 一圈时长; CSS 接线/注释改写在后续阶段)",
  _QB_FX_ANCHOR_SPIN_MS === 2639);
// —— D. I9 预算常量(全部两轨合计) ——
ok("I9 预算常量: 粒子 32 / 半套 16 / N 0.33 / 粒子窗 0.55 / 环窗 0.6 / y 间距 26 / 切片 5 / 微震 3px / 光点 2(每轨, 全宽巡回 —— 旧末段 6 桶常量退役)",
  _QB_FX_PART_MAX === 32 && _QB_FX_SHARD_MAX === 16 && _QB_FX_NEON_RATIO === 0.33
  && _QB_FX_PART_RATIO === 0.55 && _QB_FX_RING_RATIO === 0.6 && _QB_FX_Y_GAP_PX === 26 && _QB_FX_SLICES_MAX === 5
  && _QB_FX_SLICE_SHAKE_PX === 3 && _QB_FX_TAIL_PTS_MAX === 2);
ok("I9 逐元素窗常量(模板保真二轮改判): 顶门最大窗 0.7 / 切片独立窗 0.25 / 束 fade 窗 0.7"
  + "(粒子 0.55 / 环 0.6 各自独立窗保留 —— 顶门只做最大窗粗滤, 逐元素窗在各自块内)",
  EXTRA._QB_FX_TOP_RATIO === 0.7 && EXTRA._QB_FX_SLICE_RATIO === 0.25 && EXTRA._QB_FX_BEAM_RATIO === 0.7);
// —— E. D3 lead 仲裁(argmax, 优先非缺口非静默轨) ——
const mkTr = (delta, level, live) => ({ prev: 100, target: 100, shown: 100, delta, level, live: live !== false });
ok("lead = argmax: up 0.5 > dl 0.3 -> up", _qbFxLead(mkTr(0.5, 3), mkTr(0.3, 2)) === "up");
ok("lead: dl 更大 -> dl", _qbFxLead(mkTr(0.1, 1), mkTr(0.4, 3)) === "dl");
ok("双轨皆静默(level 0) -> null(零装饰, L0/L1 照常 —— I10/D2)", _qbFxLead(mkTr(0.001, 0), mkTr(0.002, 0)) === null);
ok("缺口轨(live=false)不参与仲裁, 另一轨全量照常(D4)", _qbFxLead(mkTr(0.9, 3, false), mkTr(0.1, 1)) === "dl");
ok("delta 大但 level 0(静默)不参与(优先非静默轨)", _qbFxLead({ delta: 0.9, level: 0, live: true }, mkTr(0.1, 1)) === "dl");
ok("恰等 delta 取 up(稳定序)", _qbFxLead(mkTr(0.3, 2), mkTr(0.3, 2)) === "up");
// —— F. partCap(lead 等级 + 密度参数, 两轨合计上限; D5 基数 6+7×lv = 13/20/27, 模板 demo:911 同式) ——
ok("partCap 密度 0.7: Lv1 13x0.7=9 / Lv2 20x0.7=14 / Lv3 27x0.7=19(D5 基数 6+7lv)",
  _qbFxPartCap(1, 0.7) === 9 && _qbFxPartCap(2, 0.7) === 14 && _qbFxPartCap(3, 0.7) === 19);
ok("partCap 密度 1: Lv1 13 / Lv2 20 / Lv3 27(D5 模板基数; P9 兼容 Lv.1 仍发射)",
  _qbFxPartCap(3, 1) === 27 && _qbFxPartCap(1, 1) === 13 && _qbFxPartCap(2, 1) === 20);
ok("partCap 密度 0/负/NaN = 0 粒子(密度关到底即无粒子)",
  _qbFxPartCap(3, 0) === 0 && _qbFxPartCap(3, -0.5) === 0 && _qbFxPartCap(3, NaN) === 0);
ok("partCap 密度 >1 钳 1 / level 0 = 0 / 等级超 3 基数钳 Lv.3(D5: clamp 32 保留, 基数 27 触顶)",
  _qbFxPartCap(3, 1.7) === 27 && _qbFxPartCap(0, 1) === 0 && _qbFxPartCap(9, 1) === 27);
// —— G. D3 三策略分配(两轨合计守恒, 各轨 ≤16) ——
ok("both cap22: 11/11 合计守恒", (() => {
  const a = _qbFxAlloc("both", 22, "up");
  return a.up === 11 && a.dl === 11 && a.up + a.dl === 22 && a.merge === 0;
})());
ok("both cap23: ceil 给 up(12/11)", (() => {
  const a = _qbFxAlloc("both", 23, "up");
  return a.up === 12 && a.dl === 11;
})());
ok("both cap32: 各 16 恰半套上限(双轨预算不翻倍 —— I9)", (() => {
  const a = _qbFxAlloc("both", 32, "up");
  return a.up === 16 && a.dl === 16;
})());
ok("lead 策略: 主导轨全套从属零(双向)", (() => {
  const a = _qbFxAlloc("lead", 32, "up");
  const b = _qbFxAlloc("lead", 32, "dl");
  return a.up === 32 && a.dl === 0 && b.up === 0 && b.dl === 32;
})());
ok("merge 策略: 两轨 y 中点一次 merge=cap", (() => {
  const a = _qbFxAlloc("merge", 22, "up");
  return a.merge === 22 && a.up === 0 && a.dl === 0;
})());
ok("未知策略回落 both(保守默认 —— D3-b)", (() => {
  const a = _qbFxAlloc("what", 10, "up");
  return a.up === 5 && a.dl === 5;
})());
ok("cap 0 = 全零", (() => {
  const a = _qbFxAlloc("both", 0, "up");
  return a.up === 0 && a.dl === 0 && a.merge === 0;
})());
ok("全域扫 cap 1..32: both 分配合计守恒且各 ≤16", (() => {
  for (let c = 1; c <= 32; c++) {
    const a = _qbFxAlloc("both", c, "up");
    if (a.up + a.dl !== c || a.up > 16 || a.dl > 16) return false;
  }
  return true;
})());
// —— H. D4 末点 y 间距缩小(<26px 按比例, 下限 0.4 不合并不取消) ——
ok("gapScale: 30px->1 / 26px->1(不放大) / 13px->0.5 / 5px->0.4(下限) / 0 与 NaN->0.4(保留)",
  _qbFxGapScale(30) === 1 && _qbFxGapScale(26) === 1 && _qbFxGapScale(13) === 0.5
  && _qbFxGapScale(5) === 0.4 && _qbFxGapScale(0) === 0.4 && _qbFxGapScale(NaN) === 0.4);
// —— I. N 层回落 0.33×beat(≈20 帧) ——
ok("neonQ: t=0 -> 1 / 半窗 -> 0.5 / >=0.33×beat -> 0 / 负 t -> 0",
  _qbFxNeonQ(0, 1000) === 1 && Math.abs(_qbFxNeonQ(165, 1000) - 0.5) <= 1e-9
  && _qbFxNeonQ(330, 1000) === 0 && _qbFxNeonQ(400, 1000) === 0 && _qbFxNeonQ(-1, 1000) === 0);
// —— J. 冲击扩张环(C3 模板式重写: pf=t/(0.6beat) 线性不 easeOut, r=(4+24pf)×rScale×gapScale,
//          alpha=0.85×(1−pf)×impact×rScale×gapScale, rScale 半套系数 both 0.5/lead 1/merge 1) ——
ok("ring t=0: r=4xrsxgs alpha=0.85ximpactxrsxgs(模板起步半径 4 —— C3)", (() => {
  const r = _qbFxRingAt(0, 1000, 1, 1, 1);
  return r && Math.abs(r.r - 4) <= 1e-12 && Math.abs(r.alpha - 0.85) <= 1e-12;
})());
ok("ring 线性扩张 pf=0.5: r=(4+12)xrsxgs / alpha=0.425ximpactxrsxgs(不 easeOut —— C3)", (() => {
  const r = _qbFxRingAt(300, 1000, 1, 1, 0.7);
  return r && Math.abs(r.r - 16) <= 1e-12 && Math.abs(r.alpha - 0.85 * 0.5 * 0.7) <= 1e-12;
})());
ok("ring 半套系数 both 0.5: r/alpha 各半(lead/merge 1 —— 模板 demo:1388-1390)", (() => {
  const b = _qbFxRingAt(300, 1000, 0.5, 1, 1);
  const g = _qbFxRingAt(300, 1000, 0.5, 0.5, 1);
  return b && g && Math.abs(b.r - 8) <= 1e-12 && Math.abs(b.alpha - 0.2125) <= 1e-12
    && Math.abs(g.r - 4) <= 1e-12 && Math.abs(g.alpha - 0.10625) <= 1e-12;
})());
ok("ring >=0.6×beat -> null(B3 环窗放宽 0.55->0.6)+ 负 t -> null",
  _qbFxRingAt(600, 1000, 1, 1, 1) === null && _qbFxRingAt(601, 1000, 1, 1, 1) === null
  && _qbFxRingAt(-1, 1000, 1, 1, 1) === null);
// —— K. V3 粒子三阶段(爆发 x4.5 / 拖尾减速透明 / 0.55×beat 后零绘制; alpha=0.78×(1−t/T)×impact
//          与 rot=t/260+idx 匀速单向系 C8 模板式 —— rot0/vr 字段退役) ——
const spec = { x0: 100, y0: 50, ang: Math.PI, dist: 100, size: 2, sides: 4 };
const IMP = 0.7;
const V = 100 / (4.5 * 120 + 430);   // beat 1000 / burst 120 / T 550: v = dist/(4.5×burst + trail)
ok("粒子 t=0: 原点起喷 alpha=0.78ximpact(首帧最亮与判定线闪光同帧 —— I9), rot=idx(t/260+idx —— C8)", (() => {
  const p = _qbFxParticleAt(0, 1000, 120, spec, 0, 3, IMP);
  return p && p.x === 100 && p.y === 50 && Math.abs(p.alpha - 0.78 * IMP) <= 1e-12
    && Math.abs(p.rot - 3) <= 1e-12;
})());
ok("爆发期速度 ×4.5: d(60) = 4.5v×60", (() => {
  const p = _qbFxParticleAt(60, 1000, 120, spec, 0, 0, IMP);
  const dExp = 4.5 * V * 60;
  return p && Math.abs(p.d - dExp) <= 1e-9 && Math.abs(p.x - (100 + Math.cos(Math.PI) * dExp)) <= 1e-9;
})());
ok("爆发/拖尾交接连续: d(burst) 恒 4.5v×burst", (() => {
  const p = _qbFxParticleAt(120, 1000, 120, spec, 0, 0, IMP);
  return p && Math.abs(p.d - 4.5 * V * 120) <= 1e-9;
})());
ok("拖尾期减速: 等距采样位移步单调收缩(easeOut 减速)", (() => {
  let prevStep = Infinity;
  let prevD = null;
  for (let t = 120; t < 550; t += 30) {
    const p = _qbFxParticleAt(t, 1000, 120, spec, 0, 0, IMP);
    if (prevD != null) {
      const step = p.d - prevD;
      if (step > prevStep + 1e-12) return false;
      prevStep = step;
    }
    prevD = p.d;
  }
  return true;
})());
ok("末态: d(T-1) 收敛到 dist / alpha(T/2)=0.78x0.5ximpact(C8) / t>=T -> null(0.55×beat 后零绘制)", (() => {
  const near = _qbFxParticleAt(549, 1000, 120, spec, 0, 0, IMP);
  const mid = _qbFxParticleAt(275, 1000, 120, spec, 0, 0, IMP);
  return near && Math.abs(near.d - 100) <= 1e-6 && mid && Math.abs(mid.alpha - 0.78 * 0.5 * IMP) <= 1e-12
    && _qbFxParticleAt(550, 1000, 120, spec, 0, 0, IMP) === null
    && _qbFxParticleAt(551, 1000, 120, spec, 0, 0, IMP) === null;
})());
ok("rot 匀速单向: rot(520,idx=0)=2 且 rot(520,idx=5)=7(t/260 —— C8 模板自旋; 不随种子漂移)", (() => {
  const a = _qbFxParticleAt(520, 1000, 120, spec, 0, 0, IMP);
  const b = _qbFxParticleAt(520, 1000, 120, spec, 0, 5, IMP);
  return a && b && Math.abs(a.rot - 2) <= 1e-12 && Math.abs(b.rot - 7) <= 1e-12;
})());
ok("impact 0/负/NaN -> alpha 0(不反放大; 窗内几何仍有效)", (() => {
  const p0 = _qbFxParticleAt(100, 1000, 120, spec, 0, 0, 0);
  const pn = _qbFxParticleAt(100, 1000, 120, spec, 0, 0, -0.5);
  const pN = _qbFxParticleAt(100, 1000, 120, spec, 0, 0, NaN);
  return p0 && pn && pN && p0.alpha === 0 && pn.alpha === 0 && pN.alpha === 0;
})());
ok("carryPx: 粒子随 L0 末点滑动(x 平移, 与曲线不脱钩)", (() => {
  const p = _qbFxParticleAt(60, 1000, 120, spec, -7, 0, IMP);
  const q = _qbFxParticleAt(60, 1000, 120, spec, 0, 0, IMP);
  return p && q && Math.abs((q.x - p.x) - 7) <= 1e-9;
})());
ok("粒子纵向压 0.7(P9, 模板 demo:1072 椭圆喷雾): 同帧同 ang, y 行程 = 0.7 x x 行程(sin/cos 同相; 旧正圆回潮即红)", (() => {
  const s45 = { x0: 100, y0: 50, ang: Math.PI / 4, dist: 100, size: 2, sides: 4 };
  const p = _qbFxParticleAt(60, 1000, 120, s45, 0, 0, IMP);
  const dx = p.x - 100, dy = p.y - 50;   // carryPx = 0
  return p && dx > 0 && dy > 0 && Math.abs(dy - 0.7 * dx) <= 1e-9;
})());
ok("life = 1 - t/T 线性衰减(P10, 模板 demo:1064): 起点 1 / 中点 0.5 / 单调递减, 且与 alpha 同源(alpha = 0.78 x life x impact)", (() => {
  const a = _qbFxParticleAt(0, 1000, 120, spec, 0, 0, IMP);
  const m = _qbFxParticleAt(275, 1000, 120, spec, 0, 0, IMP);
  const n = _qbFxParticleAt(549, 1000, 120, spec, 0, 0, IMP);
  let prev = Infinity;
  for (let t = 0; t < 550; t += 25) {
    const p = _qbFxParticleAt(t, 1000, 120, spec, 0, 0, IMP);
    if (!p || !(p.life < prev) || Math.abs(p.life - (1 - t / 550)) > 1e-12) return false;
    prev = p.life;
  }
  return a && a.life === 1 && m && Math.abs(m.life - 0.5) <= 1e-12
    && n && n.life > 0 && Math.abs(m.alpha - 0.78 * m.life * IMP) <= 1e-12;
})());
// —— L. 喷射清单(V3 多边形碎片) ——
ok("清单长度 = cap; 同种子恒同清单(同拍重绘不闪变)", (() => {
  const a = _qbFxSpawnSpecs(11, 0, 0, 29, 12345);
  const b = _qbFxSpawnSpecs(11, 0, 0, 29, 12345);
  return a.length === 11 && JSON.stringify(a) === JSON.stringify(b);
})());
ok("碎片三/四/五边(非圆点), 尺寸 1.6-4.2px(C8 模板式 1.6+rnd x 2.6; 上确界超旧式 3.5 —— 旧式回潮即红)", (() => {
  const specs = _qbFxSpawnSpecs(16, 0, 0, 29, 7);
  return specs.every((s) => s.sides >= 3 && s.sides <= 5 && s.size >= 1.6 && s.size <= 4.2)
    && Math.max(...specs.map((s) => s.size)) > 3.5;
})());
ok("rot0/vr 字段退役(C8: 自旋 = t/260+idx 绘制侧现算, 清单不含自旋字段)",
  _qbFxSpawnSpecs(8, 0, 0, 29, 5).every((s) => s.rot0 === undefined && s.vr === undefined));
ok("边数按清单序号 3/4/5 轮换(P11, 模板 demo:944 sides = 3+(i%3); 伪随机分配退役 —— 序列漂移即红)", (() => {
  const specs = _qbFxSpawnSpecs(7, 0, 0, 29, 7);
  return specs.every((s, i) => s.sides === 3 + (i % 3));
})());
ok("绘制尺寸 = size x life(P10 绘制接线): _qbFxPolyPath 半径随寿命缩小, 旧恒定半径调用形态退役(静态钉; P6 起 y 实参 = 粒子真位 ps.y)",
  src.includes("_qbFxPolyPath(ctx, ps.x, ps.y, sp.specs[i].size * ps.life,")
  && !src.includes("_qbFxPolyPath(ctx, ps.x, py, sp.specs[i].size,"));
ok("喷射角 360° 全向(P1, 模板 demo:941 TAU*(i+0.5)/n + (rnd-0.5)*0.6 弧度抖动 —— 旧左向 270° 弧回潮即红)", (() => {
  const n = 32;
  const specs = _qbFxSpawnSpecs(n, 0, 0, 29, 99);
  let min = Infinity, max = -Infinity;
  return specs.every((s, i) => {
    let d = s.ang - (Math.PI * 2 * (i + 0.5)) / n;
    d = ((d % (Math.PI * 2)) + Math.PI * 2) % (Math.PI * 2);
    if (d > Math.PI) d -= Math.PI * 2;
    if (Math.abs(d) > 0.3 + 1e-9) return false;   // 抖动 |d| <= 0.3rad
    min = Math.min(min, s.ang);
    max = Math.max(max, s.ang);
    return true;
  }) && max - min >= Math.PI * 2 - (Math.PI * 2 / n) - 0.6 - 1e-9;   // 覆盖全圆(容抖动收缩)
})());
ok("行程 = 1.1-1.6 x 环最大半径(无 maxDist 直调面 —— 桩/电池缺省不钳)",
  _qbFxSpawnSpecs(16, 0, 0, 40, 3).every((s) => s.dist >= 40 * 1.1 - 1e-9 && s.dist <= 40 * 1.6 + 1e-9));
ok("行程上限静态钳(P1/R6): maxDist 提供时 dist 钳到可用余量, 方向性/尺寸/确定性字段不变(生成时一次算定)", (() => {
  const clamped = _qbFxSpawnSpecs(16, 0, 0, 40, 3, 25);
  const natural = _qbFxSpawnSpecs(16, 0, 0, 40, 3);
  const loose = _qbFxSpawnSpecs(16, 0, 0, 40, 3, 1000);
  return clamped.every((s) => s.dist >= 0 && s.dist <= 25 + 1e-9)
    && clamped.some((s) => Math.abs(s.dist - 25) <= 1e-9)
    && clamped.every((s, i) => s.ang === natural[i].ang && s.size === natural[i].size
      && s.sides === natural[i].sides && Math.abs(s.dist - Math.min(natural[i].dist, 25)) <= 1e-9)
    && loose.every((s, i) => s.dist === natural[i].dist);
})());
ok("不同种子清单不同(跨拍随尾桶时刻自然变化)",
  JSON.stringify(_qbFxSpawnSpecs(8, 0, 0, 29, 1)) !== JSON.stringify(_qbFxSpawnSpecs(8, 0, 0, 29, 2)));
// —— M. R6 撕裂切片(S2-b 重写; 完整面在 scan_band 电池; C2/D3: 微震回 x 向 offX, dy0/ph 退役) ——
ok("切片 Lv.3 5 条, |offX| <= 3px(x 向微震幅值 <=5px 上限 —— C2/D3), dy0/ph 字段退役, len 10-80(R6), 同参数恒同清单", (() => {
  const a = _qbFxTearSlices(3, 100, 40, 0.5, 42, "linked", 10, 310);
  const b = _qbFxTearSlices(3, 100, 40, 0.5, 42, "linked", 10, 310);
  return a.length === 5 && JSON.stringify(a) === JSON.stringify(b)
    && a.every((s) => Math.abs(s.offX) <= 3 && s.dy0 === undefined && s.ph === undefined
      && s.len >= 10 && s.len <= 80);
})());
// —— N. 伪随机确定性 ——
ok("同种子同序列 / 异种子异序列", (() => {
  const r1 = _qbFxRand(7);
  const r2 = _qbFxRand(7);
  const r3 = _qbFxRand(8);
  for (let i = 0; i < 10; i++) {
    const v = r1();
    if (v !== r2() || v === r3()) return false;
  }
  return true;
})());
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""

# 视觉引擎调度器 fx 面 node 电池(S2-a): 真 mixin 方法 + 桩 uPlot(含 valToPos/bbox 全量, 提交语义
# 同节拍调度器电池) —— fx 生成门 / 三策略落 fx / D4 实测 / 装饰帧保障 / 次区相位全生命周期。
# 无 node 静默跳过(同 _NODE_QB_TRAFFIC_PROBE 口径)。
_NODE_QB_FXVIS_SCHED_PROBE = r"""
const fs = require("fs");
global.window = {};
const src = fs.readFileSync(process.argv[1], "utf8");
const { methods, _qbFxHash01, _qbFxStrat } =
  new Function(src + "\nreturn { methods: window.AQB_QB_TRAFFIC.methods, _qbFxHash01, _qbFxStrat };")();
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
let rafId = 0;
const rafMap = new Map();
global.requestAnimationFrame = (cb) => { rafMap.set(++rafId, cb); return rafId; };
global.cancelAnimationFrame = (id) => { rafMap.delete(id); };
let nowMs = 0;
Object.defineProperty(global, "performance", { value: { now: () => nowMs }, configurable: true });
global.document = { hidden: false };
function mkU(xs, up, dl) {
  const u = {
    root: { isConnected: true },
    data: [xs, up, dl],
    scales: { x: { min: xs[0], max: xs[xs.length - 1] }, y: { min: 0, max: 1 } },
    bbox: { left: 60, top: 10, width: 800, height: 300 },
    yCap: 0,
    pending: {},
    setScaleLog: [], setDataCount: 0, redrawCount: 0, destroyed: false,
    setScale(k, r) {
      this.pending[k] = { min: r.min, max: r.max };
      this.setScaleLog.push([k, r.min, r.max]);
    },
    setData(d) {
      this.data = d;
      this.setDataCount++;
      this.pending = { x: { min: d[0][0], max: d[0][d[0].length - 1] } };
      this.commit();
    },
    redraw() {
      this.redrawCount++;
      this.pending.x = { min: this.scales.x.min, max: this.scales.x.max };
      this.commit();
    },
    valToPos(v, k) {
      const s = this.scales[k];
      return k === "x" ? ((v - s.min) / (s.max - s.min)) * 800 : (1 - (v - s.min) / (s.max - s.min)) * 300;
    },
    commit() {
      const px = this.pending.x;
      const py = this.pending.y;
      this.pending = {};
      if (!px) {
        if (py) this.scales.y = { min: py.min, max: py.max };
        return;
      }
      const xs = this.data[0];
      let lo = 0;
      let hi = xs.length - 1;
      while (lo < hi && xs[lo] < px.min) lo++;
      while (hi > lo && xs[hi] > px.max) hi--;
      if (py) {
        this.scales.y = { min: py.min, max: py.max };
      } else {
        let dmax = 0;
        for (const col of [this.data[1], this.data[2]]) {
          for (let i = lo; i <= hi; i++) {
            const v = col[i];
            if (v != null && v > dmax) dmax = v;
          }
        }
        const top = dmax > 0 ? dmax * 1.05 : 1;
        this.scales.y = { min: 0, max: this.yCap > 0 ? Math.max(this.yCap, top) : top };
      }
      this.scales.x = { min: px.min, max: px.max };
    },
    destroy() { this.destroyed = true; },
  };
  return u;
}
function mkBeat(anchor, step, span, upShown, dlShown) {
  return {
    raf: 0, anim: null, anchor, step, span,
    tracks: {
      up: { prev: upShown, target: upShown, shown: upShown, delta: 0, level: 0, live: true },
      dl: { prev: dlShown, target: dlShown, shown: dlShown, delta: 0, level: 0, live: true },
    },
  };
}
const self = Object.assign({}, methods, { _qbPollMs: () => 3000, _qbCharts: {} });
/* tail=false 基准配置(次区相位单独在 F5/F6 开): period 3s -> beat 1000 / impact 120 / animEnd 600 */
const CFG = { enabled: true, on: true, shiftRatio: 0.6, neon: true, particles: 1, tail: false,
  dual: "both", palette: "neon", layers: { band: true, particles: true, scan: true, grade: true } };
global.window.AQB_FX_CFG = CFG;
const XS1 = [1030, 1060, 1090, 1120, 1150];
const pump = () => {
  const fns = [...rafMap.values()];
  rafMap.clear();
  fns.forEach((f) => f());
  const cu = self._qbCharts.global;
  if (cu && cu.commit) cu.commit();
};
const drain = () => { let g = 0; while (rafMap.size && g++ < 200) { nowMs += 50; pump(); } return g; };
// —— F1a: 正常拍(双轨活性, both 默认) ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, 120, 10, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  const fx = u._qbBeat.anim && u._qbBeat.anim.fx;
  ok("F1a 判定帧起 fx(phase=impact) + lead=up Lv.3", u._qbBeat.anim && u._qbBeat.anim.phase === "impact"
    && fx && fx.lead === "up" && fx.lv === 3);
  ok("F1a both 分配: cap 27(D5 基数 6+7lv) -> 14/13, 清单各 14/13(两轨合计不翻倍 —— I9)",
    fx && fx.cap === 27 && fx.alloc.up === 14 && fx.alloc.dl === 13
    && fx.specs.up.length === 14 && fx.specs.dl.length === 13);
  ok("F1a 两轨皆活性(次区资格双轨) + y 间距 214px>26 gapScale 1",
    fx && fx.act.up && fx.act.dl && fx.tail.length === 2 && fx.gapScale === 1);
  ok("F1a 粒子原点 = t=0 显示末点像素位(yOf(prev) 对钉档 yMax=63)",
    fx && Math.abs(fx.specs.up[0].y0 - (10 + 300 * (1 - 10 / 63))) <= 1e-9);
  drain();
  ok("F1a 收敛落地 + tail=false 无次区相位", u.data[1][4] === 30 && u._qbBeat.anim === null);
}
// —— F1b: enabled=false(on=false): L0/L1 照常但 fx null ——
{
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { enabled: false, on: false });
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, 120, 10, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("F1b enabled=false: 起拍照常但 fx null(装饰零绘制, §05.6)", rafMap.size === 1
    && u._qbBeat.anim && u._qbBeat.anim.fx === null);
  drain();
  ok("F1b 收敛落地", u.data[1][4] === 30 && u._qbBeat.anim === null);
  global.window.AQB_FX_CFG = CFG;
}
// —— F1c: reduce(on=false, enabled=true): 无 anim 即无装饰(V 全关, I7) ——
{
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { on: false });
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, 120, 10, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("F1c reduce 短路: 零 rAF 零 anim(退回快路)", rafMap.size === 0 && u._qbBeat.anim === null);
  global.window.AQB_FX_CFG = CFG;
}
// —— F1d: 缺口轨(dl null): lead 单轨, 另一轨零反馈(D4/I10) ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, null]);
  u._qbBeat = mkBeat(1120, 30, 120, 10, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  const fx = u._qbBeat.anim && u._qbBeat.anim.fx;
  ok("F1d 缺口轨: lead=up, dl 零反馈(act false), 次区资格只 up",
    fx && fx.lead === "up" && fx.act.up === true && fx.act.dl === false
    && fx.tail.length === 1 && fx.tail[0] === "up");
  ok("F1d 单轨活性不套 D4 缩小(gapScale 1)", fx && fx.gapScale === 1);
  drain();
  ok("F1d 收敛落地(dl 保持 null)", u.data[1][4] === 30 && u.data[2][4] === null && u._qbBeat.anim === null);
}
// —— F1e: 上轨真 0(target==0 -> level 0) + 下载 Lv.3(§10 双轨探针「上传零粒子零环、下载有反馈」
//          的 spawn 面; 与 F1d 缺口轨互补 —— 那是 live=false, 这是 live=true 但真 0, both 半套
//          分不到静默轨全靠 act 门)。F1(plan 26-11-14-1313)后「live 且 delta=0」不再静默(值>0
//          恒 >=Lv.1), 静默面收窄为真 0/缺口轨 —— 原形态(上轨尾值 30>0 delta=0)改由 F1e2 钉。 ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 0], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, 120, 0, 10);  // up 尾值 0(真 0 -> Lv.0 静默), dl 10->60(delta 0.5 -> Lv.3)
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  const fx = u._qbBeat.anim && u._qbBeat.anim.fx;
  ok("F1e 上真 0 下 Lv.3: lead=dl(真 0 轨不参与仲裁) + act.up=false(零粒子零环) + act.dl=true"
    + " + 次区资格只 dl(I10/D2)",
    !!fx && fx.lead === "dl" && fx.lv === 3 && fx.act.up === false && fx.act.dl === true
    && fx.tail.length === 1 && fx.tail[0] === "dl");
  drain();
  ok("F1e 收敛落地", u.data[1][4] === 0 && u.data[2][4] === 60 && u._qbBeat.anim === null);
}
// —— F1e2: F1 下限的 spawn 消费面(值>0 恒 >=Lv.1): 上轨尾值 30 与显示值相同(旧口径会静默),
//          现恒 Lv.1 -> act/次区资格全开 + 装饰清单在场(A1 稳态流每拍反馈的 spawn 等价面) ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, 120, 30, 10);  // up 尾值 30 与显示值 30 相同(delta=0 -> Lv.1 下限), dl 10->60 Lv.3
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  const fx = u._qbBeat.anim && u._qbBeat.anim.fx;
  ok("F1e2 值>0 恒 >=Lv.1: act.up=true(零变化活跃轨也出环/粒子) + act.dl=true + 次区资格双轨"
    + " + lead=dl( Lv.3 大 Δ 仍主导仲裁 —— 下限不改变上限语义)",
    !!fx && fx.lead === "dl" && fx.lv === 3 && fx.act.up === true && fx.act.dl === true
    && fx.tail.length === 2 && fx.specs.up.length === 14);
  drain();
  ok("F1e2 收敛落地", u.data[1][4] === 30 && u.data[2][4] === 60 && u._qbBeat.anim === null);
}
// —— F1f: calm 档 spawn 满额解耦(评审 major 修正: calm 门只在绘制侧 eff —— spawn 恒满额清单,
//          与 F8 密度解耦/切片无条件生成同款先例。spawn 侧冻 palette 的两个破绽: calm 判定帧
//          specs 全不建后拍内切出 calm, 余下冲击窗零粒子到下一拍才恢复(违 §05.3「立即; 粒子池
//          重建」); alloc.merge=0 把切片带 yCenter 退 lead 末点 y。零粒子落笔的唯一闸 = 绘制面
//          eff 逐帧门, 由 G10 记账 ctx 钉) ——
{
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { palette: "calm" });
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, 120, 10, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  const fx = u._qbBeat.anim && u._qbBeat.anim.fx;
  ok("F1f calm 判定帧: spawn 满额清单与配色档解耦(cap=partCap(lv,1)=27 —— D5 基数, specs.up/dl 各 14/13,"
    + " slices/comb 照建), lead/lv 仲裁照旧",
    !!fx && fx.cap === 27 && !!fx.specs.up && fx.specs.up.length === 14
    && !!fx.specs.dl && fx.specs.dl.length === 13 && fx.slices.length === 5
    && fx.comb.length === 7 && fx.lead === "up" && fx.lv === 3);
  drain();
  ok("F1f calm 收敛落地(L0/L1 不受配色档影响)", u.data[1][4] === 30 && u.data[2][4] === 60
    && u._qbBeat.anim === null);
  global.window.AQB_FX_CFG = CFG;
}
// —— F2: D3 三策略落 fx 清单 ——
{
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { dual: "lead" });
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, 120, 10, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  let fx = u._qbBeat.anim.fx;
  ok("F2 lead 策略: 主导轨全套 27(D5 基数), 从属零清单", fx && fx.alloc.up === 27 && fx.alloc.dl === 0
    && fx.specs.up.length === 27 && fx.specs.dl === undefined);
  drain();
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { dual: "merge" });
  const u2 = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u2._qbBeat = mkBeat(1120, 30, 120, 10, 55);
  self._qbCharts = { global: u2 };
  self._qbBeatStart("global", u2);
  fx = u2._qbBeat.anim.fx;
  ok("F2 merge 策略: 中点一次 merge=27(D5 基数; 原点 y = 两轨 y 中点), 双轨零清单",
    fx && fx.alloc.merge === 27 && fx.alloc.up === 0 && fx.specs.merge.length === 27
    && fx.specs.up === undefined
    && Math.abs(fx.specs.merge[0].y0 - (10 + 300 * (1 - ((10 + 55) / 2) / 63))) <= 1e-9);
  drain();
  global.window.AQB_FX_CFG = CFG;
}
// —— F3: D4 末点 y 间距缩小(实测) ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 32.73], [0, 0, 0, 0, 35]);
  u._qbBeat = mkBeat(1120, 30, 120, 30, 32.73);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  const fx = u._qbBeat.anim.fx;
  const yMax = 35 * 1.05;
  const yUp = 10 + 300 * (1 - 30 / yMax);
  const yDl = 10 + 300 * (1 - 32.73 / yMax);
  const exp = Math.max(0.4, Math.min(1, Math.abs(yUp - yDl) / 26));
  ok("F3 D4: y 间距 <26px 反馈按比例缩小(与 _qbFxGapScale 同式现算, 两轨各自保留)",
    fx && Math.abs(fx.gapScale - exp) <= 1e-9 && fx.gapScale < 1 && fx.act.up && fx.act.dl);
  drain();
}
// —— F4: converge 起步 t=0(impact 窗 L1 已移动) + 零 Δ 拍装饰帧保障(无 shift 长窗零提交帧强制重绘) ——
{
  const xs = Array.from({ length: 2880 }, (_, i) => 1000 + i * 30);
  const up = new Array(2880).fill(0);
  up[2879] = 30;
  const dl = new Array(2880).fill(0);
  const u = mkU(xs, up, dl);
  u._qbBeat = mkBeat(87340, 30, 86400, 10, 0);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("F4-a 前置: 无 shift 长窗 gate 拒绝 -> 瞬时落地目标锚视口恰一次 x+y([970,87370] —— 旧"
    + " auto 落地面随显式视口退役, 长窗恒定压缩变体随补点退役消失) + fx 在",
    u.setScaleLog.length === 2 && u.setScaleLog[0][0] === "x"
    && u.setScaleLog[0][1] === 970 && u.setScaleLog[0][2] === 87370
    && u._qbBeat.anim && !!u._qbBeat.anim.fx);
  for (let i = 0; i < 2; i++) { nowMs += 50; pump(); }   // clock 0/50: 50 < impact 120
  ok("F4-a converge t=0 起步: impact 窗内 L1 已开始移动(shown 10 -> >10, 不再钉 prev), L0 gate"
    + " 拒绝零新增 x 提交", u.data[1][2879] > 10 && u.data[1][2879] < 30
    && u.setScaleLog.filter((r) => r[0] === "x").length === 1);
  drain();
  ok("F4-a 收敛落地(cfg.tail=false 无次区)", u.data[1][2879] === 30 && u._qbBeat.anim === null);
  // 零变化拍: 两轨 prev==target -> needsTail=false, L0 gate 拒绝 -> L0/L1 全零提交,
  // 装饰帧保障分支必须仍在(否则粒子/环/切片冻结在 t=0 帧)。
  const u2 = mkU(xs, up, dl);
  u2._qbBeat = mkBeat(87340, 30, 86400, 30, 0);
  self._qbCharts = { global: u2 };
  self._qbBeatStart("global", u2);
  ok("F4-b 前置: 零变化拍 fx 仍在(F1 下限 Lv.1)且 needsShift/needsTail 双 false",
    !!u2._qbBeat.anim && !!u2._qbBeat.anim.fx && u2._qbBeat.anim.fx.lv === 1
    && !u2._qbBeat.anim.needsShift && !u2._qbBeat.anim.needsTail);
  for (let i = 0; i < 2; i++) { nowMs += 50; pump(); }   // clock 0/50: 零提交帧
  ok("F4-b 装饰帧保障仍在: 零 Δ 拍 L0/L1 零提交帧强制重绘(粒子不冻结在 t=0) + y 钉成对 31.5",
    u2.redrawCount === 2 && u2.setScaleLog.length === 4
    && u2.setScaleLog.slice(2).every((r) => r[0] === "y" && r[2] === 31.5));
  drain();
  ok("F4-b 零变化拍收敛落地(尾点零改写)", u2.data[1][2879] === 30 && u2._qbBeat.anim === null);
}
// —— F5: 次区相位全生命周期(衔接/全宽巡回光点/1px 量化去重/收尾) ——
{
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { tail: true });
  const xs = Array.from({ length: 2880 }, (_, i) => 1000 + i * 30);
  const up = new Array(2880).fill(0);
  up[2879] = 30;
  const dl = new Array(2880).fill(0);
  dl[2879] = 20;
  const u = mkU(xs, up, dl);
  u._qbBeat = mkBeat(87340, 30, 86400, 10, 5);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  for (let i = 0; i < 13; i++) { nowMs += 50; pump(); }   // clock 600: 收敛帧
  ok("F5 收敛帧转次区相位(tail=true + 双轨活性) + 真值已落袋", u._qbBeat.anim
    && u._qbBeat.anim.phase === "tail" && u.data[1][2879] === 30 && u.data[2][2879] === 20);
  // 1px 量化去重零空转: 同一相位时钟连调两次, 第二次 sig 不变不提交(sig 比较行删除即红)
  {
    const a = u._qbBeat.anim;
    const r0 = u.redrawCount;
    self._qbTailFrame.call(self, u, a);
    const r1 = u.redrawCount;
    self._qbTailFrame.call(self, u, a);
    const r2 = u.redrawCount;
    ok("F5 1px 量化去重零空转: 同 clock 再调用不提交(sig 行删即红)",
      r1 > r0 && r2 === r1 && !!a.fxTail.sig && a.fxTail.pts.length > 0);
  }
  const seen = { pts: 0, minX: Infinity, maxX: -Infinity, bad: false };
  let guard = 0;
  while (rafMap.size && guard++ < 200) {
    nowMs += 50;
    pump();
    const a = u._qbBeat.anim;
    if (a && a.phase === "tail" && a.fxTail.pts && a.fxTail.pts.length) {
      if (a.fxTail.pts.length > seen.pts) seen.pts = a.fxTail.pts.length;
      for (const pt of a.fxTail.pts) {
        if (!(pt.alpha > 0 && pt.alpha <= 0.3)) seen.bad = true;
        if (!(pt.x >= 60 && pt.x <= 860 && pt.y >= 10 && pt.y <= 310)) seen.bad = true;
        if (pt.x < seen.minX) seen.minX = pt.x;
        if (pt.x > seen.maxX) seen.maxX = pt.x;
      }
    }
  }
  ok("F5 次区光点: <=2/轨 合计 <=4, alpha 0.3×(1−qt) <=0.3, 位置在绘图区内(极轻 —— I9/G2)",
    seen.pts > 0 && seen.pts <= 4 && !seen.bad);
  ok("F5 全宽巡回(C5): 光点 x 跨越多段而非仅末段 6 桶(旧末段扫过只近右缘即红)",
    seen.maxX - seen.minX > 120 && seen.minX < 620);
  ok("F5 次区收尾: 窗尽 anim null(下一拍前静默, tail=min(period-beat,2000) 非常驻)",
    u._qbBeat.anim === null && rafMap.size === 0);
  global.window.AQB_FX_CFG = CFG;
}
// —— F6: 拍内关 tail: 下一帧收尾 ——
{
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { tail: true });
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, 120, 10, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  for (let i = 0; i < 13; i++) { nowMs += 50; pump(); }
  ok("F6 前置: 次区相位已挂", u._qbBeat.anim && u._qbBeat.anim.phase === "tail");
  global.window.AQB_FX_CFG = CFG;   // tail 回 false(拍内改参, 下一帧生效)
  nowMs += 50;
  pump();
  ok("F6 拍内关 tail: 下一帧收尾(anim null + 清理提交)", u._qbBeat.anim === null);
  global.window.AQB_FX_CFG = CFG;
}
// —— F7: merge + 缺口轨(评审修复2): 落位退 lead 末点 y, 不发「与底边的假中点」——
//    缺口轨 shown=null 会被 yOf 换算成绘图区底边 T+H, 中点成了与真实末点无关的假落位(I10/D4) ——
{
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { dual: "merge" });
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, null]);
  u._qbBeat = mkBeat(1120, 30, 120, 10, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  const fx = u._qbBeat.anim && u._qbBeat.anim.fx;
  const yMax = 31.5;   // dl 缺口 -> 全窗真值峰 30 x1.05
  const yMerge = 10 + 300 * (1 - 10 / yMax);   // yOf(up.shown=10)
  ok("F7 merge+缺口轨: specs.merge[0].y0 === yOf(lead.shown)(假中点 = (yMerge+310)/2 即红)",
    fx && fx.specs.merge && fx.specs.merge.length === 27
    && Math.abs(fx.specs.merge[0].y0 - yMerge) <= 1e-9
    && Math.abs(fx.specs.merge[0].y0 - (yMerge + 310) / 2) > 1);
  const halfBand7 = (0.08 + 0.30 * Math.min(1, 2 / 0.5)) * 300;   // R6 撕裂带: Δ=2 -> pow=1 -> ±114
  ok("F7 切片锚带中心同退 lead 末点 y(R6 撕裂带 ±(0.08+0.30×min(1,Δ/0.5))×H 内, 钳绘图区)"
    + " + 清单无条件生成(palette=neon 也有 —— 修复4)",
    fx && fx.slices && fx.slices.length === 5
    && fx.slices.every((s) => s.y >= Math.max(12, yMerge - halfBand7 - 1e-9)
      && s.y <= Math.min(307, yMerge + halfBand7 + 1e-9)));
  drain();
  global.window.AQB_FX_CFG = CFG;
}
// —— F8: 密度解耦(评审修复3): spawn 满额清单(= partCap(lv,1)), 与拍内 cfg.particles 无关 ——
//    密度/dual 拍内改参由绘制侧逐帧重算 + 钳制生效, cap 冻结会让改密度整拍失效(违 §05.3/D21) ——
{
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { particles: 0.4 });
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, 120, 10, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  const fx = u._qbBeat.anim && u._qbBeat.anim.fx;
  ok("F8 密度 0.4 仍满额清单 14/13(cap 27 = partCap(lv,1) —— D5 基数, 清单长度与密度解耦)",
    fx && fx.cap === 27 && fx.specs.up.length === 14 && fx.specs.dl.length === 13);
  drain();
  global.window.AQB_FX_CFG = CFG;
}
// —— F9: R6 撕裂带 spawn 侧对称紧断言(评审 minor4: 半带系数 0.08/0.30 与 /0.5 归一变异即红) ——
//    夹具: up prev=31.5 -> target=60(delta=0.90476 -> Lv.3 -> n=5, pow=1), dl 静默; dmax=60 ->
//    yMax=63, 撕裂带中心 yOf(31.5)=160, 半带=(0.08+0.30x1)x300=114 -> 带 [46,274] 全在绘图区内
//    (无钳边干扰), 逐条 y 可按 spawn 同式复算(strat x hash01(seed=1150, slot))。
{
  global.window.AQB_FX_CFG = CFG;
  const u = mkU(XS1, [0, 0, 0, 0, 60], [0, 0, 0, 0, 40]);
  u._qbBeat = mkBeat(1120, 30, 120, 31.5, 40);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  const fx = u._qbBeat.anim && u._qbBeat.anim.fx;
  const yC9 = 10 + 300 * (1 - 31.5 / 63);          // = 160
  const half9 = (0.08 + 0.30 * Math.min(1, (60 - 31.5) / 31.5 / 0.5)) * 300;   // = 114
  const n9 = 5;
  const exp9 = [];
  for (let i = 0; i < n9; i++) {
    const raw = yC9 + (_qbFxStrat(i, n9, _qbFxHash01(1150, i * 13 + 3)) - 0.5) * 2 * half9;
    exp9.push(Math.max(12, Math.min(307, raw)));
  }
  ok("F9 撕裂带 spawn 公式逐条紧断言(halfBand=(0.08+0.30xmin(1,delta/0.5))xH + strat x hash01(尾桶,slot) + 带内钳边 —— 半带系数/归一分母/槽位变异即红)",
    fx && fx.slices && fx.slices.length === 5
    && fx.slices.every((s, i) => Math.abs(s.y - exp9[i]) <= 1e-9)
    && fx.comb && fx.comb.length === 7
    && fx.comb.every((c) => c.y >= 12 && c.y <= 307));
  drain();
  global.window.AQB_FX_CFG = CFG;
}
// —— F10: C11 梳齿 fixed 档条数(fixed 恒 7 —— 模板 demo:1212 对照档; linked 仍 3/5/7 按等级) ——
//    夹具: up 30->31(delta=1/30≈0.033 -> Lv.1 lead), dl 55->56(delta≈0.018 Lv.1)—— linked Lv.1
//    梳齿 3, fixed 档恒 7, 两臂差 4 条即 C11 的判别面(旧口径 fixed 只冻随机源条数仍随等级)。 ——
{
  const FIXED_UP = [0, 0, 0, 0, 31];
  const FIXED_DL = [0, 0, 0, 0, 56];
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { tear: "fixed" });
  const u = mkU(XS1, FIXED_UP, FIXED_DL);
  u._qbBeat = mkBeat(1120, 30, 120, 30, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  const fx = u._qbBeat.anim && u._qbBeat.anim.fx;
  ok("F10 梳齿 fixed 档恒 7(C11 模板对照档; lead=Lv.1 —— 条数不再随等级)",
    fx && fx.lead === "up" && fx.lv === 1 && fx.comb && fx.comb.length === 7);
  drain();
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { tear: "linked" });
  const u2 = mkU(XS1, FIXED_UP, FIXED_DL);
  u2._qbBeat = mkBeat(1121, 30, 120, 30, 55);
  self._qbCharts = { global: u2 };
  self._qbBeatStart("global", u2);
  const fx2 = u2._qbBeat.anim && u2._qbBeat.anim.fx;
  ok("F10 对照: linked 档 Lv.1 仍 3(条数表不动 —— C11 只改 fixed 档)",
    fx2 && fx2.comb && fx2.comb.length === 3);
  drain();
  global.window.AQB_FX_CFG = CFG;
}
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""

# 视觉引擎绘制面 node 电池(S2-a 评审修复 2/3/4/6/7): 真 mixin 方法 + 记账式 2d ctx 桩(记录
# shadowBlur 赋值/带 blur 的 stroke/路径落笔 ops/fill/fillRect)直接调 _qbDrawFx/_qbDrawFxAnchor ——
# blur 预算(同帧带 blur stroke <= spots 数/帧末清零/calm 恒不赋非零)、neon=false 零白名单元素落笔、
# 密度拍内即时、切片 palette 逐帧门、draw 侧 merge+缺口轨落位、lead 加亮缺口不桥接。
# 无 node 静默跳过(同 _NODE_QB_TRAFFIC_PROBE 口径)。
_NODE_QB_FXVIS_DRAW_PROBE = r"""
const fs = require("fs");
global.window = {};
const src = fs.readFileSync(process.argv[1], "utf8");
const { methods, _qbFxSpawnSpecs, _qbFxTearSlices, _qbFxComb, _qbFxRingAt, _qbFxParticleAt } =
  new Function(src + "\nreturn { methods: window.AQB_QB_TRAFFIC.methods,"
  + " _qbFxSpawnSpecs, _qbFxTearSlices, _qbFxComb, _qbFxRingAt, _qbFxParticleAt };")();
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
/* 记账式 2d ctx: 只记不画。shadowBlur 用 getter/setter 截获每次赋值(含清零), stroke 时若
 * _blur > 0 记一次「带 blur 的 stroke」(I9 同帧 <=3 次预算的观测面), ops 记路径点(M/L);
 * createLinearGradient 记账(S2-b: T2 光带/束包络/回声走渐变描边 —— strokeVals 收对象引用,
 * 「渐变笔」观测面 = strokeVals 里的对象; S2-b 评审修复: 构造坐标也记录 —— 丢坐标会让
 * 渐变方向变异静默存活); rect/clip 记实参(评审 major: 无裁剪前提下的计数/落笔断言是盲区);
 * canvas 桩宽 900(绘图区右缘 860 -> 判定线右侧留白 40px —— 束体宽 clip 的可见域)。 */
function mkCtx() {
  const ctx = {
    blurSets: [], strokeVals: [], strokeMeta: [], fillRects: [], fillTexts: [], fillAlphas: [], ops: [],
    rects: [], clips: [], grads: [],
    strokesWhileBlur: 0, fillCnt: 0, saveCnt: 0, restoreCnt: 0,
    _blur: 0, shadowColor: "", globalAlpha: 1,
    strokeStyle: "", fillStyle: "", lineWidth: 1, font: "", textAlign: "", textBaseline: "",
    canvas: { width: 900, height: 320 },   // P6: 画布上下缘入桩(绘图区 [10,310], 画布 [0,320])
    beginPath() {}, closePath() {}, arc() {},
    rect(x, y, w, h) { this.rects.push([x, y, w, h]); },
    clip() { this.clips.push(this.rects[this.rects.length - 1] || null); },
    scale() {}, save() { this.saveCnt++; }, restore() { this.restoreCnt++; }, setLineDash() {},
    moveTo(x, y) { this.ops.push([x, y, "M"]); },
    lineTo(x, y) { this.ops.push([x, y, "L"]); },
    stroke() {
      if (this._blur > 0) this.strokesWhileBlur++;
      this.strokeVals.push(this.strokeStyle);
      this.strokeMeta.push({ style: this.strokeStyle, alpha: this.globalAlpha, w: this.lineWidth });
    },
    fill() { this.fillCnt++; this.fillAlphas.push(this.globalAlpha); },
    fillRect(x, y, w, h) { this.fillRects.push([x, y, w, h]); },
    fillText(s, x, y) { this.fillTexts.push({ s: String(s), font: this.font, alpha: this.globalAlpha, x, y }); },
    createLinearGradient(x0, y0, x1, y1) {
      const g = { coords: [x0, y0, x1, y1], stops: [],
        addColorStop(p, c) { g.stops.push([p, c]); } };
      this.grads.push(g);
      return g;
    },
  };
  Object.defineProperty(ctx, "shadowBlur", {
    get() { return ctx._blur; },
    set(v) { ctx._blur = v; ctx.blurSets.push(v); },
    configurable: true,
  });
  return ctx;
}
const YMAX = 63;
const yOfT = (v) => 10 + 300 * (1 - Math.min(v, YMAX) / YMAX);
function mkDrawU(up, dl) {
  const xs = [1030, 1060, 1090, 1120, 1150];
  const u = {
    root: { isConnected: true },
    data: [xs, up, dl],
    scales: { x: { min: xs[0], max: xs[4] }, y: { min: 0, max: YMAX } },
    bbox: { left: 60, top: 10, width: 800, height: 300 },
    valToPos(v, k) {
      const s = this.scales[k];
      return k === "x" ? ((v - s.min) / (s.max - s.min)) * 800 : (1 - (v - s.min) / (s.max - s.min)) * 300;
    },
  };
  u.ctx = mkCtx();
  return u;
}
const LIVE_UP = { prev: 10, target: 30, shown: 10, delta: 2, level: 3, live: true };
const LIVE_DL = { prev: 55, target: 60, shown: 55, delta: 0.09, level: 2, live: true };
const GAP_DL = { prev: null, target: null, shown: null, delta: 0, level: 0, live: false };
function mkBeatSt(up, dl) {
  return { raf: 0, anim: null, xs0: 1030, n: 5, tracks: { up: up, dl: dl } };
}
function mkAnim(fx, over) {
  return Object.assign({ dx0: 0, needsShift: false, needsTail: false, n: 5,
    tl: { beat: 1000, impactMs: 120, shiftMs: 600, convergeMs: 480, animEndMs: 600, tailMs: 0 },
    yMax: YMAX, clock: 100, lastT: 0, lastDx: null, fx: fx, phase: "impact" }, over || {});
}
function mkFx(over) {
  return Object.assign({
    lead: "up", lv: 3, gapScale: 1, rMax: 29, cap: 32,
    alloc: { up: 16, dl: 16, merge: 0 },
    specs: { up: _qbFxSpawnSpecs(16, 860, yOfT(10), 29, 11), dl: _qbFxSpawnSpecs(16, 860, yOfT(55), 29, 12) },
    slices: _qbFxTearSlices(3, yOfT(10), 40, 0.5, 7, "linked", 10, 310),
    comb: _qbFxComb(7, 100, 260, 0.5, 7, "linked", 10, 310),
    tail: ["up", "dl"],
    act: { up: true, dl: true },
    pxPerT: 0.5, dx0: 0, beatMs: 1000, burstMs: 120,
  }, over || {});
}
const TK = { up: "#UP", down: "#DN", grid: "#GRID", gap: "#GAP", axis: "#AXIS" };
const CFG0 = { enabled: true, on: true, shiftRatio: 0.6, neon: true, particles: 1, tail: false,
  dual: "both", palette: "neon", impact: 0.7, echoSpan: "auto", tear: "linked",
  layers: { band: true, particles: true, scan: true, grade: true } };
global.window.AQB_FX_CFG = CFG0;
const draw = (u) => methods._qbDrawFx.call(methods, u, TK);
const drawAnchor = (u) => methods._qbDrawFxAnchor.call(methods, u, TK);
const drawGlow = (u) => methods._qbDrawFxCurveGlow.call(methods, u, TK);
const at = (u, t) => { u._qbBeat.anim.clock = t; draw(u); };
// —— G0: 裁剪面实参记账(F5 + P6, plan 26-11-26-0227 §03.3): fx 段主 clip 右缘放宽到画布右缘
//    (canvas 桩宽 900 -> 宽 840)且上下缘放宽到画布上下缘(桩高 320 -> y=0/高 320 —— P6 仿 F5
//    先例, 贴边环/粒子不被裁; 张力处置: 允许画到画布留白不压轴标签, 静态钉钉「上下缘=画布
//    缘且不铺底」), 束体自含 clip 只放宽右缘(上下缘不动, [10,300]); 锚段 clip 右缘放宽不动
//    (P6 只动 _qbDrawFx 装饰主 clip) ——
{
  const u = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  u._qbBeat.anim = mkAnim(mkFx());
  draw(u);
  ok("G0 fx 段 clip 实参: 恰 2 笔(fx 主 clip + 束体自含 clip); 主 clip = [60, 0, 840, 320](F5 右缘 + P6 上下缘=画布上下缘), 束体 = [60, 10, 840, 300](只右缘放宽)",
    u.ctx.clips.length === 2 && JSON.stringify(u.ctx.clips[0]) === JSON.stringify([60, 0, 840, 320])
    && JSON.stringify(u.ctx.clips[1]) === JSON.stringify([60, 10, 840, 300]));
  const u2 = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u2._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  u2._qbBeat.anim = mkAnim(mkFx());
  drawAnchor(u2);
  ok("G0 锚段 clip 实参: 恰 1 笔且右缘放宽到画布右缘(F5 —— 末点贴判定线的菱形锚右半不再被切; P6 不动锚段)",
    u2.ctx.clips.length === 1 && JSON.stringify(u2.ctx.clips[0]) === JSON.stringify([60, 10, 840, 300]));
}
// —— G1/G2: blur 预算(修复7): 同帧带 blur 的 stroke <= spots 数(<=2), 帧末 shadowBlur 恒清 0 ——
{
  const u = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  u._qbBeat.anim = mkAnim(mkFx());
  at(u, 100);   // 环扩张中 + neon 窗内: 辉光块必经
  ok("G1 blur 预算: 非零赋值恰 1 个施加点 + 带 blur 的 stroke 恰 = spots 数(both 双活性轨 = 2)",
    u.ctx.blurSets.filter((v) => v > 0).length === 1 && u.ctx.strokesWhileBlur === 2);
  ok("G1 帧末态: shadowBlur 用后即清 0(末次赋值 = 0)",
    u.ctx.shadowBlur === 0 && u.ctx.blurSets[u.ctx.blurSets.length - 1] === 0);
}
{
  let endOk = true;
  let budgetOk = true;
  for (const t of [0, 50, 100, 200, 300, 400, 500]) {
    const u = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
    u._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
    u._qbBeat.anim = mkAnim(mkFx(), { clock: t });
    draw(u);
    if (u.ctx.shadowBlur !== 0) endOk = false;
    if (u.ctx.strokesWhileBlur > 2 || u.ctx.blurSets.filter((v) => v > 0).length > 1) budgetOk = false;
  }
  ok("G2 逐帧扫 t=0..500: 帧末 shadowBlur 恒 0 + 带 blur stroke <=2 + 非零赋值点 <=1(每帧)",
    endOk && budgetOk);
}
// —— G3: palette=calm 恒不赋非零 blur(V1 上限 calm=0) ——
{
  let calmOk = true;
  global.window.AQB_FX_CFG = Object.assign({}, CFG0, { palette: "calm" });
  for (const t of [50, 100, 200, 300]) {
    const u = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
    u._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
    u._qbBeat.anim = mkAnim(mkFx(), { clock: t });
    draw(u);
    if (!u.ctx.blurSets.every((v) => v === 0)) calmOk = false;
  }
  global.window.AQB_FX_CFG = CFG0;
  ok("G3 palette=calm: shadowBlur 赋值恒 0(恒不赋非零)", calmOk);
}
// —— G4: cfg.neon=false 白名单断言面收窄(S2 模板保真二轮 D7/I11 例外注记: lvBadge 常显与判定
//          帧全高冲击闪光不挂 neon 门、色走 Lv 表; 余晖线仍在门内待 S4 移出) —— 环外圈辉光/
//          短亮段/粒子外圈/小菱形仍零落笔 ——
{
  global.window.AQB_FX_CFG = Object.assign({}, CFG0, { neon: false });
  const lv = "#FF6BD6";   // Lv.3
  const u = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  u._qbBeat.anim = mkAnim(mkFx());
  draw(u);
  ok("G4 neon=false 收窄面: lvBadge 常显(fillText 恰 1 = 'Lv.3 · lead 上传', 11px, alpha 0.85 无 q 衰减,"
    + " 位置右对齐 x=L+W-4=856 / y=T+4=14 —— C9)"
    + " + 冲击闪光在(rgba Lv 色 lw2 恰 1 笔 —— 不挂 neon 门 D7)"
    + " + 环外圈辉光/短亮段/粒子外圈零 Lv 直色落笔(blur 恒 0)",
    u.ctx.fillTexts.length === 1 && u.ctx.fillTexts[0].s === "Lv.3 · lead 上传"
    && u.ctx.fillTexts[0].font.indexOf("11px") >= 0 && u.ctx.fillTexts[0].alpha === 0.85
    && u.ctx.fillTexts[0].x === 856 && u.ctx.fillTexts[0].y === 14
    && u.ctx.blurSets.every((v) => v === 0)
    && u.ctx.strokeMeta.filter((s) => s.style === lv).length === 0
    && u.ctx.strokeMeta.filter((s) => s.w === 2 && String(s.style).indexOf("255,107,214") >= 0).length === 1);
  // 锚段同验(dual=lead 让从属轨语义色加亮照画, 只有白名单 anchorHalo 不落笔)
  global.window.AQB_FX_CFG = Object.assign({}, CFG0, { neon: false, dual: "lead" });
  const u2 = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u2._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  u2._qbBeat.anim = mkAnim(mkFx({ lead: "up", alloc: { up: 32, dl: 0, merge: 0 },
    specs: { up: _qbFxSpawnSpecs(32, 860, yOfT(10), 29, 14) } }));
  drawAnchor(u2);
  ok("G4 锚段 neon=false: 语义色加亮照画 + 零 Lv 色描边(anchorHalo 不落笔)",
    u2.ctx.strokeVals.every((s) => s !== lv) && u2.ctx.fillTexts.length === 0);
  global.window.AQB_FX_CFG = CFG0;
}
// —— G5: lead 从属轨加亮跨缺口不桥接(修复6): null 处断段重新 moveTo, 与 spanGaps:false 一致 ——
{
  global.window.AQB_FX_CFG = Object.assign({}, CFG0, { dual: "lead" });
  const fxLead = mkFx({ lead: "up", alloc: { up: 32, dl: 0, merge: 0 },
    specs: { up: _qbFxSpawnSpecs(32, 860, yOfT(10), 29, 14) } });
  const u = mkDrawU([0, 0, 0, 0, 30], [null, null, 20, null, 25]);
  u._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  u._qbBeat.anim = mkAnim(fxLead);
  drawAnchor(u);
  const hi = [yOfT(20), yOfT(25)];   // 加亮段落这两桶(末 3 桶窗)
  const seg = u.ctx.ops.filter((o) => hi.some((y) => Math.abs(o[1] - y) < 1e-6));
  ok("G5 加亮缺口 [20,null,25]: moveTo+moveTo 零 lineTo 桥接(gap 后重新起笔 —— spanGaps:false 同款)",
    seg.length === 2 && seg.every((o) => o[2] === "M"));
  const ug = mkDrawU([0, 0, 0, 0, 30], [null, null, 20, null, 25]);
  ug._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  ug._qbBeat.anim = mkAnim(fxLead);
  drawGlow(ug);   // 曲线辉光缺口断段同验(缺陷一+二重构后辉光在独立常驻函数, 不在锚段)
  const gseg = ug.ctx.ops.filter((o) => hi.some((y) => Math.abs(o[1] - y) < 1e-6));
  ok("G5 曲线辉光缺口 [20,null,25]: 同款 moveTo+moveTo 断段零桥接(常驻段独立记账)",
    gseg.length === 2 && gseg.every((o) => o[2] === "M"));
  const u2 = mkDrawU([0, 0, 0, 0, 30], [null, null, 20, 22, 25]);
  u2._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  u2._qbBeat.anim = mkAnim(fxLead);
  drawAnchor(u2);
  const hi2 = [yOfT(20), yOfT(22), yOfT(25)];
  const seg2 = u2.ctx.ops.filter((o) => hi2.some((y) => Math.abs(o[1] - y) < 1e-6));
  ok("G5 对照连续 [20,22,25]: 加亮段 moveTo + lineTo x2(逐段描边原样)",
    seg2.length === 3 && seg2[0][2] === "M" && seg2[1][2] === "L" && seg2[2][2] === "L");
  const ug2 = mkDrawU([0, 0, 0, 0, 30], [null, null, 20, 22, 25]);
  ug2._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  ug2._qbBeat.anim = mkAnim(fxLead);
  drawGlow(ug2);
  const gseg2 = ug2.ctx.ops.filter((o) => hi2.some((y) => Math.abs(o[1] - y) < 1e-6));
  ok("G5 曲线辉光对照连续 [20,22,25]: moveTo + lineTo x2(逐段描边原样)",
    gseg2.length === 3 && gseg2[0][2] === "M" && gseg2[1][2] === "L" && gseg2[2][2] === "L");
  global.window.AQB_FX_CFG = CFG0;
}
// —— G6: 密度拍内即时(修复3): 逐帧 partCap 现算, 拍内改 cfg.particles 下一帧粒子数即变 ——
{
  const u = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  u._qbBeat.anim = mkAnim(mkFx());   // 满额清单 16/16(spawn 夹具; 绘制侧 eff 按密度现算)
  global.window.AQB_FX_CFG = Object.assign({}, CFG0, { particles: 0.4 });
  at(u, 100);
  const low = u.ctx.fillCnt;   // round(27x0.4)=11 -> both 6+5
  u.ctx = mkCtx();
  global.window.AQB_FX_CFG = Object.assign({}, CFG0, { particles: 1 });
  at(u, 100);
  const full = u.ctx.fillCnt;   // 27 = partCap(3,1)(D5 基数) -> both 14+13
  u.ctx = mkCtx();
  global.window.AQB_FX_CFG = Object.assign({}, CFG0, { particles: 0.1 });
  at(u, 100);
  const lower = u.ctx.fillCnt;   // round(2.7)=3 -> both 2+1
  global.window.AQB_FX_CFG = CFG0;
  ok("G6 密度即时: 同拍内 0.4 -> 15(11 粒+2 菱形 C10+2 判定线小菱形 P4) / 1 -> 31(27 粒 D5+2+2) /"
    + " 0.1 -> 7(3 粒+2+2)(下一帧生效; +4 = neon 块每活性轨 C10 小菱形 1 枚 + P4 判定线小菱形 1 枚,"
    + " 粒子差值面不变)",
    low === 15 && full === 31 && lower === 7);
}
// —— G7: 切片门 C2(glitch || lv>=2)+ 厚 1.5(Lv.3 2.0; fixed 3)+ 独立窗 0.25×beat(S2 模板保真
//          二轮; x 向 ±3q 与 alpha 联 impact 已在 S1)—— 束体梳齿也是 1px 级 fillRect 且在
//          x >= 判定线(860)域 —— 切片计数按 x < 860 滤除 ——
{
  // Arm A: neon 档 Lv.3 -> 门开(lv>=2 —— 不再 glitch 唯一门), 5 条 2px 级(Lv.3 厚 2.0)
  const u = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  u._qbBeat.anim = mkAnim(mkFx());
  at(u, 100);
  const slA = u.ctx.fillRects.filter((r) => r[0] < 860);
  ok("G7 C2 门: neon 档 Lv.3 即画 5 条 2px 级切片(lv>=2 即画 —— 「默认霓虹档永不出现」回潮即红)",
    slA.length === 5 && slA.every((r) => r[3] === 2));
  // Arm B: Lv.1 -> neon 门关零切片; 拍内切 glitch 下一帧即画(palette 逐帧门保留), 厚 1.5
  const u2 = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u2._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  u2._qbBeat.anim = mkAnim(mkFx({ lv: 1, slices: _qbFxTearSlices(1, yOfT(10), 40, 0.5, 7, "linked", 10, 310) }));
  at(u2, 100);
  ok("G7 Lv.1 neon: 零切片(lv<2 且非 glitch —— 门另一侧判别面)",
    u2.ctx.fillRects.filter((r) => r[0] < 860).length === 0);
  global.window.AQB_FX_CFG = Object.assign({}, CFG0, { palette: "glitch" });
  at(u2, 100);
  const sl = u2.ctx.fillRects.filter((r) => r[0] < 860);
  global.window.AQB_FX_CFG = CFG0;
  ok("G7 拍内切 glitch: 下一帧即画 2 条 1.5px 级(Lv.1; 切入口整拍无切片回潮即红; 梳齿在 x>=860 域不混入)",
    sl.length === 2 && sl.every((r) => r[3] === 1.5));
  // Arm C: calm 档零切片(评审修复 #1: 门补 calm 排除 —— 模板 demo:1086 isCalm() 早退在前,
  // 「C 类按模板修」拍板; 计划 §02 C2「不限配色」系只抄 demo:1088 门表达式漏看 :1086 前置
  // 早退的引用疏漏, 以模板为准)
  const u3 = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u3._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  u3._qbBeat.anim = mkAnim(mkFx());
  global.window.AQB_FX_CFG = Object.assign({}, CFG0, { palette: "calm" });
  at(u3, 100);
  global.window.AQB_FX_CFG = CFG0;
  ok("G7 calm 档: Lv.3 亦零切片(门补 calm 排除 —— 模板 demo:1086 isCalm() 早退同口径; 克制档细纹回潮即红)",
    u3.ctx.fillRects.filter((r) => r[0] < 860).length === 0);
}
// —— G8: draw 侧 merge + 缺口轨(修复2): 环心 = yOf(lead.shown), 非与底边的假中点 ——
//    观测面(S2 环旋转后改): t=0 时主环 rot=0 -> 8 边环恰两个对径顶点(90°/270°)落 x=tipX,
//    y = 环心 ± r, 两点均值即环心; neon=false 摘外圈与 N 层噪声(短亮段/小菱形/闪光 x=859.5
//    或 y 向远离, 不混入 x=tipX 滤器) ——
{
  global.window.AQB_FX_CFG = Object.assign({}, CFG0, { dual: "merge", neon: false });
  const u = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, null]);
  u._qbBeat = mkBeatSt(LIVE_UP, GAP_DL);
  u._qbBeat.anim = mkAnim(mkFx({ alloc: { up: 0, dl: 0, merge: 32 },
    specs: { merge: _qbFxSpawnSpecs(32, 860, yOfT(10), 29, 15) }, act: { up: true, dl: false } }));
  at(u, 0);
  const ys = u.ctx.ops.filter((o) => Math.abs(o[0] - 860) < 1e-6).map((o) => o[1]);
  const avg = ys.reduce((a, b) => a + b, 0) / ys.length;
  ok("G8 draw merge+缺口: 环心 = yOf(lead.shown)(t=0 对径两点均值; 假中点 = (yOf+310)/2 即红 —— I10/D4)",
    ys.length === 2 && Math.abs(avg - yOfT(10)) <= 1e-6 && Math.abs(avg - (yOfT(10) + 310) / 2) > 1);
  const u2 = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u2._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  u2._qbBeat.anim = mkAnim(mkFx({ alloc: { up: 0, dl: 0, merge: 32 },
    specs: { merge: _qbFxSpawnSpecs(32, 860, (yOfT(10) + yOfT(55)) / 2, 29, 15) } }));
  u2.ctx = mkCtx();
  at(u2, 0);
  const ys2 = u2.ctx.ops.filter((o) => Math.abs(o[0] - 860) < 1e-6).map((o) => o[1]);
  const avg2 = ys2.reduce((a, b) => a + b, 0) / ys2.length;
  ok("G8 对照双轨 live: 环心 = (yUp+yDl)/2 中点(D3-c)", ys2.length === 2
    && Math.abs(avg2 - (yOfT(10) + yOfT(55)) / 2) <= 1e-6);
  global.window.AQB_FX_CFG = CFG0;
}
// —— G9: 真 0 轨零粒子(注入态 level=0 手工构造; F1 后生产侧 level 0 只来自真 0/缺口轨)——
//          §10 双轨探针「上传零粒子零环、下载有反馈」的绘制面计数;
//          spawn 侧 alloc 照发 both 半套, spots 组装被 fx.act 门滤除 —— 绘制侧是最终闸门;
//          对照臂证明 16 不是「恰好只有半套在画」的巧合, act 门删掉即 32/32 翻倍) ——
{
  const ZERO_UP = { prev: 10, target: 10, shown: 10, delta: 0, level: 0, live: true };   // 注入态
  const u = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeatSt(ZERO_UP, LIVE_DL);
  u._qbBeat.anim = mkAnim(mkFx({ lead: "dl", lv: 3, act: { up: false, dl: true } }));
  at(u, 100);   // t=100 < 0.55xbeat: 活粒子窗内, dl 半套 13 全活(D5 基数 27)
  const silent = u.ctx.fillCnt;
  const u2 = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u2._qbBeat = mkBeatSt(ZERO_UP, LIVE_DL);
  u2._qbBeat.anim = mkAnim(mkFx({ lead: "dl", lv: 3, act: { up: true, dl: true } }));
  at(u2, 100);
  ok("G9 上真 0 下 Lv.3(dual=both): 上轨零粒子(fillCnt = dl 半套 13 + dl 小菱形 C10 1 + 判定线小菱形 P4 1 = 15"
    + " —— D5 基数 27) vs 双活性对照 31(27 + 4 菱形 —— C10/P4 每活性轨各 1 枚)(I10/D2)",
    silent === 15 && u2.ctx.fillCnt === 31);
}
// —— G10: calm 档零粒子(绘制面 —— 与切片 glitch 门同款逐帧语义: palette 拍内切入下一帧生效;
//          同一 anim 不重建清单, eff=0 经 m=min(specs.length, n) 落零粒; neon 同参数为对照,
//          绘制侧 eff 门是唯一闸 —— 删门即 specs 满额照画) ——
{
  const u = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  u._qbBeat.anim = mkAnim(mkFx());   // 满额清单 16/16(neon, 密度 1)
  at(u, 100);
  const neonCnt = u.ctx.fillCnt;     // 与 G6 密度 1 同源: 27(D5 基数)
  global.window.AQB_FX_CFG = Object.assign({}, CFG0, { palette: "calm" });
  u.ctx = mkCtx();
  at(u, 100);                        // 同一 anim 拍内切 calm: specs 仍在, eff=0 -> 零粒
  const calmCnt = u.ctx.fillCnt;
  const calmAlphas = u.ctx.fillAlphas;
  global.window.AQB_FX_CFG = CFG0;
  ok("G10 calm 零粒子: neon 同参数 31 落笔对照(27 粒 D5 基数 + 2 小菱形 C10 + 2 判定线小菱形 P4), 拍内切 calm"
    + " 下一帧只剩 2+2 枚(粒子 0 —— 生产 neon 门不挂 palette 系既有适配, demo neonOn():882 含 isCalm"
    + " 此处有意不跟)(plan §04 原型 partCap isCalm 口径; C10 两笔 alpha = 0.7xqximpact —— #5,"
    + " P4 两笔 alpha 恒 0.35)",
    neonCnt === 31 && calmCnt === 4 && calmAlphas.length === 4
    && calmAlphas.slice(0, 2).every((a) => Math.abs(a - 0.7 * (1 - 100 / 330) * 0.7) <= 1e-9)
    && calmAlphas.slice(2).every((a) => a === 0.35));
}
// —— G11: 环心去钳制(P6, 26-11-26-0227 §03.3 —— 旧 F5/P3 近底/近顶 clamp 退役): 环心恒走
//          真位 sp.y, 越界原样通过(贴边环完整可见域由 clip 上下缘放宽承接)。观测面同旧
//          (环/辉光多边形在 x=tipX 处的顶点两点均值 —— G8 同款); dual=lead 单 spot + specs
//          置空消粒子噪声, shown 经 yOf 换算出目标环心(1.05 -> 305 越下界 / 60 -> 24.3 越上
//          界)。旧「钳到 282/38」回潮即红。 ——
{
  const clampCase = (shown) => {
    const u = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, null]);
    u._qbBeat = mkBeatSt({ prev: shown, target: shown, shown, delta: 0.5, level: 3, live: true }, GAP_DL);
    u._qbBeat.anim = mkAnim(mkFx({ lead: "up", alloc: { up: 32, dl: 0, merge: 0 },
      specs: { up: [] }, act: { up: true, dl: false } }));
    global.window.AQB_FX_CFG = Object.assign({}, CFG0, { dual: "lead", neon: false });
    at(u, 0);   // S2 环旋转后观测面改 t=0(rot=0 对径两点落 x=tipX; neon=false 摘外圈/N 层噪声)
    global.window.AQB_FX_CFG = CFG0;
    const ys = u.ctx.ops.filter((o) => Math.abs(o[0] - 860) < 1e-6).map((o) => o[1]);
    return ys.reduce((a, b) => a + b, 0) / ys.length;
  };
  const below = clampCase(1.05);   // yOf -> 305 > T+H-28(282) —— 旧钳制面
  const above = clampCase(60);     // yOf -> 24.286 < T+28(38) —— 旧钳制面
  const inMid = clampCase(20);     // yOf -> 214.76(区间中部)
  const inNear = clampCase(55);    // yOf -> 48.095(距下界仅 10.1px 的区间内侧)
  ok("G11 环心越下界(近底): y=305 原样通过(钳制删除 —— 旧钳到 282 回潮即红)",
    Math.abs(below - 305) <= 1e-6);
  ok("G11 环心越上界(近顶): y=24.29 原样通过(旧钳到 38 回潮即红)",
    Math.abs(above - 24.2857142857) <= 1e-6);
  ok("G11 环心区间内恒等(不咬合): 中部 214.76 与近界 48.10 原样通过 —— 环心恒真位(G8 恒等面)",
    Math.abs(inMid - yOfT(20)) <= 1e-6 && Math.abs(inNear - yOfT(55)) <= 1e-6);
}
// —— G12: 粒子底缘去镜像(P6, 26-11-26-0227 §03.3 —— 旧 F5/P3 折回退役): y 恒走
//          _qbFxParticleAt 真位, 越底不折回(贴底粒子可见域由 clip 上下缘放宽承接)。构造 90°(正
//          下)单粒子 spec: t=130 时 ps.y>310(T+H)。观测 = ops 里 y>278 的顶点(环心 147/r<=13.2
//          的环、judgeFlash/小菱形顶点都在其下; scan 域 y=310 的竖笔由 layers.scan=false 摘除;
//          t=130 >= impactMs=120 闪光窗已过)—— 三顶点均值 == 真位 ps.y, 旧镜像回潮即红。 ——
{
  const spec = { x0: 860, y0: 300, ang: Math.PI / 2, sides: 3, size: 2, dist: 40 };
  const u = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, null]);
  u._qbBeat = mkBeatSt({ prev: 30, target: 30, shown: 30, delta: 0.5, level: 3, live: true }, GAP_DL);
  u._qbBeat.anim = mkAnim(mkFx({ lead: "up", alloc: { up: 32, dl: 0, merge: 0 },
    specs: { up: [spec] }, act: { up: true, dl: false } }));
  global.window.AQB_FX_CFG = Object.assign({}, CFG0, { dual: "lead",
    layers: Object.assign({}, CFG0.layers, { scan: false }) });
  at(u, 130);
  global.window.AQB_FX_CFG = CFG0;
  const ps = _qbFxParticleAt(130, 1000, 120, spec, 0, 0, 1);
  const folded = 2 * (10 + 300) - ps.y;
  const vy = u.ctx.ops.filter((o) => o[1] > 278).map((o) => o[1]);
  const avg = vy.reduce((a, b) => a + b, 0) / vy.length;
  ok("G12 粒子底缘去镜像: ps.y=" + ps.y.toFixed(1) + " 越底缘 -> fill 顶点均值 = 真位 "
    + ps.y.toFixed(1) + "(恰 3 顶点; 旧折回值 " + folded.toFixed(1) + " 回潮即红)",
    vy.length === 3 && Math.abs(avg - ps.y) <= 1e-6 && Math.abs(avg - folded) > 5);
}
// —— G13: 环旋转 + 外圈新式(S2 模板保真二轮 C3): 主环 rot=t/300 / 外圈 rot+0.4, 外圈半径
//          (9+31×pf)×rScale×gapScale 独立扩张(替换恒 +3px), 外圈 alpha 0.55×(1−pf)×impact×
//          rScale×gapScale(替换 q×ringT.alpha —— q 衰减退役), 主环 lw2(模板 demo:1294-1300;
//          gapScale 为生产 D4 适配)。观测: dual=lead 单 spot + specs 空 + scan=false, t=100
//          -> ops[0..27] = 主环 8 顶点(rot=1/3) + 外圈 8 顶点(rot+0.4), 其后恰 12 笔(短亮段 2 +
//             C10 小菱形 4 + 判定线小菱形 4 + 冲击闪光 2); 顶点坐标/笔画宽/alpha 三面全钉(闪光全高几何含在内), 旋转
//          删除或外圈旧式回潮即红 ——
{
  const u = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  u._qbBeat.anim = mkAnim(mkFx({ lead: "up", alloc: { up: 32, dl: 0, merge: 0 },
    specs: { up: [] }, act: { up: true, dl: false } }));
  global.window.AQB_FX_CFG = Object.assign({}, CFG0, { dual: "lead",
    layers: Object.assign({}, CFG0.layers, { scan: false }) });
  at(u, 100);
  global.window.AQB_FX_CFG = CFG0;
  const cy = yOfT(10);
  const pf = 100 / 600;
  const rot = 100 / 300;
  const vert = (r, rt) => {
    const out = [];
    for (let i = 0; i < 8; i++) {
      const a = rt + (Math.PI * 2 * i) / 8;
      out.push([860 + Math.cos(a) * r, cy + Math.sin(a) * r]);
    }
    return out;
  };
  const exp = vert(4 + 24 * pf, rot).concat(vert(9 + 31 * pf, rot + 0.4));
  const qD = 1 - 100 / 330;                       // _qbFxNeonQ(100, 1000) 同式
  const rd = 2.2 * qD + 1;                        // C10 小菱形半径 2.2q+1
  const tail = [[859.5, cy - 10], [859.5, cy + 10]];   // 短亮段两点(判定线-0.5, 单活性轨)
  for (let i = 0; i < 4; i++) {
    const a = rot + (Math.PI * 2 * i) / 4;
    tail.push([860 + Math.cos(a) * rd, cy + Math.sin(a) * rd]);   // 小菱形 4 顶点(C10)
  }
  const rotJ = 100 / 420;                         // P4 判定线小菱形 rot=t/420(模板 demo:1421)
  for (let i = 0; i < 4; i++) {
    const a = rotJ + (Math.PI * 2 * i) / 4;
    tail.push([860 + Math.cos(a) * 2.6, cy + Math.sin(a) * 2.6]);   // 判定线小菱形 4 顶点(P4, r2.6)
  }
  tail.push([859.5, 10], [859.5, 310]);           // 冲击闪光两点(判定线-0.5, T -> T+H 全高 —— C4)
  const all = exp.concat(tail);
  let vOk = u.ctx.ops.length === 28;
  for (let i = 0; i < 28 && vOk; i++) {
    vOk = Math.abs(u.ctx.ops[i][0] - all[i][0]) <= 1e-9 && Math.abs(u.ctx.ops[i][1] - all[i][1]) <= 1e-9;
  }
  ok("G13 环旋转+外圈新式: ops[0..27] 逐点吻合 = 主环(rot=t/300)+外圈(rot+0.4) 16 顶点 + 短亮段 2"
    + "(x=判定线-0.5, y=cy±10)+ C10 小菱形 4 顶点 + 判定线小菱形 4 顶点(P4, r2.6 rot=t/420 钉判定线"
    + " x=L+W) + 冲击闪光 2(x=判定线-0.5, y=T/T+H 全高 —— C4 几何钉死)"
    + "(rot=0 旧式/恒 +3px 外圈/闪光几何漂移/判定线小菱形回退即红)", vOk);
  ok("G13 环笔画: 主环 lw2 alpha=0.85x(1-pf)ximpact(1 处) / 外圈 lw1 alpha=0.55x(1-pf)ximpact Lv 色"
    + "(独立扩张新式 —— 旧 q 衰减与恒 +3px 回潮即红)"
    + " / 短亮段 lw3 alpha=0.55xqximpact Lv 色(P2 模板 demo:1050 —— 旧 lw2/裸 q 回潮即红)",
    u.ctx.strokeMeta.length >= 2
    && u.ctx.strokeMeta[0].w === 2 && Math.abs(u.ctx.strokeMeta[0].alpha - 0.85 * (1 - pf) * 0.7) <= 1e-9
    && u.ctx.strokeMeta[1].w === 1 && Math.abs(u.ctx.strokeMeta[1].alpha - 0.55 * (1 - pf) * 0.7) <= 1e-9
    && u.ctx.strokeMeta[1].style === "#FF6BD6"
    && u.ctx.strokeMeta[2].w === 3 && Math.abs(u.ctx.strokeMeta[2].alpha - 0.55 * qD * 0.7) <= 1e-9
    && u.ctx.strokeMeta[2].style === "#FF6BD6");
  ok("G13 小菱形 alpha: fill 记录面恰 2 笔(单活性轨夹具) —— C10 = 0.7xqximpact = 0.7x(1-100/330)x0.7"
    + " / 判定线小菱形(P4) = 0.35(fill rgba(trackCol,0.35) 恒 alpha 面) —— 两枚不同元素并存(C10 删/判定线小菱形缺一即红)",
    u.ctx.fillAlphas.length === 2 && Math.abs(u.ctx.fillAlphas[0] - 0.7 * qD * 0.7) <= 1e-9
    && u.ctx.fillAlphas[1] === 0.35);
}
// —— G14: 顶门 0.7×beat 行为采样(S2 模板保真二轮): t=570 ∈ (0.55, 0.7)×beat —— 环仍在画
//          (strokeMeta lw2 alpha>0)+ lvBadge 常显 fillText 恰 1 —— 顶门接线回退 0.55 即红
//          (I9 逐元素窗改判的行为面锚点; 0.55-0.7 段此前只被 S1 扫描计数面覆盖) ——
{
  const u = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  u._qbBeat.anim = mkAnim(mkFx({ lead: "up", alloc: { up: 32, dl: 0, merge: 0 },
    specs: { up: [] }, act: { up: true, dl: false } }));
  global.window.AQB_FX_CFG = Object.assign({}, CFG0, { dual: "lead",
    layers: Object.assign({}, CFG0.layers, { scan: false }) });
  at(u, 570);
  global.window.AQB_FX_CFG = CFG0;
  ok("G14 顶门 0.7 行为采样: t=570(0.55-0.7xbeat 之间)环仍落笔(strokeMeta lw2 alpha>0)+ lvBadge 常显"
    + " fillText 恰 1(顶门回退 0.55 即红 —— I9 逐元素窗)",
    u.ctx.fillTexts.length === 1 && u.ctx.fillTexts[0].s === "Lv.3 · lead 上传"
    && u.ctx.strokeMeta.some((s) => s.w === 2 && s.alpha > 0));
}
// —— G15/G16(A1/D4 + C7 机检归属: 本视觉引擎电池; CSS 逐字钉在锚电池) ——
// G15 曲线辉光: 常驻(无 t<beat 窗 / 无 tail 门 —— 缺陷一重构, plan 26-11-26-0227 §3.1) /
//   两轨 trackCol blur 描边 / calm 退化(blurCap=0) ——
{
  const u = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  u._qbBeat.anim = mkAnim(mkFx());
  drawGlow(u);   // t=100, dual=both: 曲线辉光 2 道, 带 blur
  ok("G15 曲线辉光: 两轨 level>0 -> 2 道 trackCol blur 描边(帧末清零, 计入 I9 <=5)",
    u.ctx.blurSets.filter((v) => v > 0).length === 1 && u.ctx.strokesWhileBlur === 2
    && u.ctx.strokeVals.indexOf("#UP") >= 0 && u.ctx.strokeVals.indexOf("#DN") >= 0
    && u.ctx.shadowBlur === 0);
  const u2 = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u2._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  u2._qbBeat.anim = mkAnim(mkFx(), { clock: 800 });   // 0.8xbeat: 顶门外、拍内
  drawGlow(u2);
  ok("G15 常驻 t=800(0.8xbeat): 辉光仍在(无时间窗 —— 旧拍内窗回潮即红)",
    u2.ctx.strokesWhileBlur === 2 && u2.ctx.strokeVals.length === 2);
  const u2b = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u2b._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  u2b._qbBeat.anim = null;   // 拍间静默期(anim 缺席): level 仍在 -> 辉光仍画(缺陷一主判据)
  drawGlow(u2b);
  ok("G15 拍间(anim=null): 辉光仍 2 道(level 判据不依赖 anim —— 旧拍内窗该帧为零)",
    u2b.ctx.strokesWhileBlur === 2 && u2b.ctx.strokeVals.length === 2);
  const u2c = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u2c._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  u2c._qbBeat.anim = mkAnim(mkFx(), { phase: "tail", clock: 1400 });   // tail 清理帧亦画
  drawGlow(u2c);
  ok("G15 tail 相位: 辉光仍 2 道(无 phase 门 —— 拍周期全程常驻)",
    u2c.ctx.strokesWhileBlur === 2 && u2c.ctx.strokeVals.length === 2);
  global.window.AQB_FX_CFG = Object.assign({}, CFG0, { palette: "calm" });
  const u3 = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u3._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  u3._qbBeat.anim = mkAnim(mkFx(), { clock: 100 });
  drawGlow(u3);
  global.window.AQB_FX_CFG = CFG0;
  ok("G15 calm 退化: blurSets 恒 0(零 blur 描边)但两轨仍 trackCol 普通描边",
    u3.ctx.blurSets.every((v) => v === 0) && u3.ctx.strokesWhileBlur === 0
    && u3.ctx.strokeVals.indexOf("#UP") >= 0 && u3.ctx.strokeVals.indexOf("#DN") >= 0);
  // —— G17 ctx transform 配平: drawGlow 返回后 save/restore 计数必须相等 —— _qbCanvasScale
  //    的 save+scale(pxRatio) 由函数自己还(同 _qbDrawLimits/_qbDrawGaps 惯例: 函数内另加 clip
  //    save 也必须配平)。uPlot 1.6.x 渲染循环(clearRect→drawClear→axes/series→draw)**无顶层
  //    save/restore 兜底**: 泄漏的 ctx.scale(px) 跨帧累积 —— pxRatio=1(桩/100% 缩放)时无害,
  //    pxRatio>1(真机 Windows 125%/150% 显示缩放)时首帧泄漏后逐帧叠加, 全图按 px^n 放大重画
  //    = 曲线/网格/图例全错位(clearRect 实参为设备像素, 泄漏 scale 下映射为更大的设备矩形 =
  //    过清整幅无残影 —— 症状只有「越画越大」; 真机「彻底不正常乱跳」根因) ——
  ok("G17 transform 配平: drawGlow 返回后 ctx save==restore 计数相等(clip save 与 _qbCanvasScale save 双配平; pxRatio>1 泄漏 scale 逐帧叠加即真机全图放大错位)",
    u.ctx.saveCnt === u.ctx.restoreCnt);
}
// G16 N 锚辉光新式(C7): 6 边环 / r=(7+4q) / rot=t/320 / alpha=0.5xqximpact / tipX ——
//    轨 level 置 0 与辉光面解耦对照(曲线辉光已抽独立 _qbDrawFxCurveGlow, drawAnchor 只画锚面装饰)。
{
  const noGlowUp = Object.assign({}, LIVE_UP, { level: 0 });
  const noGlowDl = Object.assign({}, LIVE_DL, { level: 0 });
  const u = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeatSt(noGlowUp, noGlowDl);
  u._qbBeat.anim = mkAnim(mkFx(), { clock: 0 });   // rot=0, q=1, imp=0.7 -> alpha 0.35
  drawAnchor(u);
  ok("G16 C7 六边环: 两轨各 6 顶点(共 12 ops) + alpha=0.5x1x0.7=0.35 + Lv 语义色 lw1",
    u.ctx.ops.length === 12 && u.ctx.strokeMeta.length === 2
    && u.ctx.strokeMeta.every((s) => s.w === 1 && Math.abs(s.alpha - 0.35) <= 1e-9 && s.style === "#FF6BD6"));
  const u2 = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u2._qbBeat = mkBeatSt(noGlowUp, noGlowDl);
  u2._qbBeat.anim = mkAnim(mkFx(), { clock: 320 });
  drawAnchor(u2);
  const r0 = 7 + 4 * 1;
  const r320 = 7 + 4 * (1 - 320 / 330);
  ok("G16 rot=t/320 + tipX: t=0 首顶点 x=tipX+11=871, t=320 首顶点 x=tipX+r320xcos(1)(逐帧滑动)",
    Math.abs(u.ctx.ops[0][0] - (860 + r0)) <= 1e-6
    && Math.abs(u2.ctx.ops[0][0] - (860 + r320 * Math.cos(1))) <= 1e-6
    && Math.abs(u2.ctx.ops[0][0] - u.ctx.ops[0][0]) > 0.1);
}
// —— S4: tail 相位余晖线(C6/D7) + 全宽巡回菱形光点(C5) ——
{
  const u = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  u._qbBeat.anim = { phase: "tail", clock: 1400, tl: { beat: 1000, tailMs: 1000 },
    fx: mkFx(), fxTail: { sig: "x", pts: [
      { k: "up", x: 300, y: 100, alpha: 0.3 }, { k: "dl", x: 500, y: 200, alpha: 0.15 },
    ] } };
  // D7: 不挂 neon 门 + calm 档 grade=false 仍画; 色走 Lv 表(Lv.1 蓝, 非 Lv.3 品红)
  global.window.AQB_FX_CFG = Object.assign({}, CFG0, { neon: false, palette: "calm",
    layers: Object.assign({}, CFG0.layers, { grade: false }) });
  draw(u);
  const rot = 1400 / 500;
  ok("S4 余晖线 C6: lw1 + rgba(Lv色,0.14x(1-qt)) + 判定线全高 + neon=false/calm 亦显(D7)",
    u.ctx.strokeMeta.length === 1 && u.ctx.strokeMeta[0].w === 1
    && u.ctx.strokeMeta[0].style === "rgba(122,217,255,0.084)"
    && Math.abs(u.ctx.strokeMeta[0].alpha - 1) <= 1e-9
    && Math.abs(u.ctx.ops[0][0] - 859.5) <= 1e-6 && Math.abs(u.ctx.ops[0][1] - 10) <= 1e-6
    && Math.abs(u.ctx.ops[1][0] - 859.5) <= 1e-6 && Math.abs(u.ctx.ops[1][1] - 310) <= 1e-6);
  ok("S4 光点菱形化 C5: 2 点各 4 顶点(共 8 ops) + 2 fill + rot=t/500",
    u.ctx.ops.length === 10 && u.ctx.fillCnt === 2
    && Math.abs(u.ctx.ops[2][0] - (300 + 2.2 * Math.cos(rot))) <= 1e-6
    && Math.abs(u.ctx.ops[2][1] - (100 + 2.2 * Math.sin(rot))) <= 1e-6);
  // Lv 表联动单点: grade=true 时余晖线色随 lead 等级升到 Lv.3 品红
  const u2 = mkDrawU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u2._qbBeat = mkBeatSt(LIVE_UP, LIVE_DL);
  u2._qbBeat.anim = Object.assign({}, u._qbBeat.anim, { fxTail: { sig: "", pts: [] } });
  global.window.AQB_FX_CFG = CFG0;
  draw(u2);
  ok("S4 余晖线色走 Lv 表联动: grade=true 时 Lv.3 品红 rgba(255,107,214,0.084)",
    u2.ctx.strokeMeta.length === 1 && u2.ctx.strokeMeta[0].style === "rgba(255,107,214,0.084)");
}
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""


def test_frontend_qb_fx_visual_engine_battery():
    """视觉引擎 V + N 层 S2-a 电池 + 接缝静态钉(plan 26-11-12-1139 §03 V 表/N 节/D1-D4, §06 S2 行)

    行为面(node 电池, 无 node 静默跳过, 同节拍内核口径):
    1. I6 图层顺序常量逐字 + 序断言(geometry/neon 恒在 curve 之前, anchor 之后);
    2. I11 N 层白名单六元素(S2-b 增 bandHalo 数值光带辉光)/黑名单八元素逐字且零交集;
    3. V1 Lv 色表逐字(#7AD9FF/#FEFFA9/#FF6BD6) + 三档配色 blur 上限(10/14/0) + V2 环边数(3/6/8);
    4. I9 预算常量(32/16/0.33/0.55/环窗 0.6/26/5/3px/2(每轨, 全宽巡回 —— 旧末段 6 桶常量退役), 全部两轨合计口径)
       + 锚旋转周期常量 2639ms(C1/D6, 本阶段只立常量)
       + I9 逐元素窗常量(模板保真二轮 S2: 顶门最大窗 _QB_FX_TOP_RATIO 0.7 / 切片独立窗
       _QB_FX_SLICE_RATIO 0.25 / 束 fade 窗 _QB_FX_BEAM_RATIO 0.7 —— 旧 0.55 单一顶门退役,
       粒子 0.55 / 环 0.6 各自独立窗保留; 顶门只做最大窗粗滤, 逐元素窗在各自块内);
    5. D3 lead 仲裁(argmax 优先非缺口非静默/双轨静默 null/恰等取 up);
    6. partCap(D5 模板基数 6+7×lv = 13/20/27 x 密度, clamp 32 保留, 密度 <=0 零粒子;
       P9 兼容 Lv.1 仍发射; 等级超 3 基数钳 Lv.3);
    7. D3 三策略分配(both 对半各 <=16 合计守恒全域扫/lead 全套从属零/merge 中点一次/未知回落 both);
    8. D4 y 间距缩小(线性 /26 下限 0.4, 不合并不取消);
    9. N 回落 0.33×beat + 冲击环(C3 模板式: pf=t/(0.6×beat) 线性不 easeOut, r=(4+24pf)×rScale×gapScale
       起步半径 4, alpha=0.85×(1−pf)×impact×rScale×gapScale, rScale 半套系数 both 0.5/lead 1/merge 1,
       pf>=1 null —— B3 环窗 0.55->0.6);
    10. V3 粒子三阶段(爆发 x4.5 闭式/拖尾 easeOut 减速/末态恰 dist/carryPx 随 L0 末点滑动)
        + C8 模板式 alpha=0.78×(1−t/T)×impact(impact 0/负/NaN -> alpha 0)与 rot=t/260+idx 匀速单向
        (rot0/vr 字段退役) + 喷射清单(三/四/五边/同种子恒同/360° 全向 + 行程钳(P1, 旧 270° 左弧 D2 退役)/尺寸 1.6-4.2 C8)
        + 粒子三形态因子对齐模板(plan 26-11-26-0227 §3.2): y 位移纵向压 0.7 椭圆喷雾(y 行程
        = 0.7×x 行程同相 —— P9)/life = 1−t/T 线性衰减与 alpha 同源(alpha = 0.78×life×impact
        —— P10)+ 绘制侧 _qbFxPolyPath 半径 = size×life(旧恒定半径调用形态退役静态钉 ——
        P10 绘制接线)/边数 = 3+(i%3) 按清单序号轮换(伪随机分配退役 —— P11);
    11. glitch 撕裂切片(S2-b R6 重写; C2/D3: <=5/|offX|<=3 x 向微震 dy0/ph 退役/长 10-80/同参数恒同)
        + 伪随机确定性;
    12. 调度器 fx 面: fx 生成门(on=false fx null 但 L0/L1 照常/reduce 无 anim/缺口轨 lead 单轨/
        D4 实测缩小)/三策略落 fx 清单/装饰帧保障(impact 窗强制重绘 + y 钉成对)/次区相位全生命周期
        (衔接/光点 <=4 alpha=0.3x(1-qt)<=0.3 位置在绘图区/全宽巡回 x 跨多段/1px 量化去重零空转/窗尽收尾/拍内关 tail 下一帧收尾)
        + S4 次区面(C5/C6/D7, plan §3.4): 光点 4 边菱形 r2.2 rot=t/500 复用 _qbFxPolyPath(圆点 arc 退役),
        ph=(t/1000×0.12+i/2+轨偏移 up0.31/dl0) mod 1 映射整条 u.data[0] 全列, alpha 0.3×(1−qt) 线性衰减;
        余晖线判定线全高 lw1 rgba(Lv 色,0.14×(1−qt)) 不挂 neon 门(D7, calm 档亦显色走 Lv 表)、
        +1 stroke 记 I9 修订注记; 静态钉禁旧常量/圆点回潮
        + merge+缺口轨落位退 lead 末点 y(F7, specs.merge[0].y0 === yOf(lead.shown), 假中点即红
        —— 评审修复2; 切片锚带中心同退且清单无条件生成)/spawn 满额清单与密度解耦(F8, 密度 0.4
        仍 14/13 —— D5 基数 27, 评审修复3)/梳齿 fixed 档恒 7(F10, C11 模板对照档; linked 仍 3/5/7);
    13. 绘制面 ctx 桩电池(G0-G16 + S4 tail 用例, 记账式 2d context 真 _qbDrawFx/_qbDrawFxAnchor; S2 起 stroke
        另记 strokeMeta 笔画元数据, fillText 记 {s,font,alpha,x,y}): clip 实参记账
        (G0: fx 主 clip 右缘放宽到画布右缘宽 840 + 上下缘放宽到画布上下缘(P6, 桩高 320 -> [60,0,840,320]),
        束体/锚段只右缘放宽 —— F5)+ blur 预算
        (非零赋值恰 1 施加点/带 blur stroke = spots 数 <=2/逐帧扫帧末 shadowBlur 恒 0/palette=calm
        恒不赋非零 —— 评审修复7; 旧场景 tracks shown=prev 光带零长不落笔, bandHalo 不参与,
        完整辉光预算在 scan_band 电池)/neon=false 白名单断言面收窄(G4, I11 例外注记 —— D7:
        lvBadge 常显 fillText 恰 1 = 「Lv.3 · lead 上传」11px alpha 0.85 + 判定帧全高冲击闪光
        rgba Lv 色 lw2 恰 1 笔不挂 neon 门; 环外圈辉光/短亮段/粒子外圈仍零 Lv 直色落笔, 锚段
        同验)/密度拍内即时(0.4->15/1->31/0.1->7 = D5 基数 27 + 每活性轨 +2 fill: C10 小菱形 + P4 判定线小菱形)/
        切片门 C2+calm 排除(G7: 非 calm 且 (glitch || lv>=2) —— neon 档 Lv.3 即画 5 条 2px 级/
        Lv.1 neon 零切片/拍内切 glitch 下一帧即画 2 条 1.5px 级/calm 档 Lv.3 亦零切片 —— 模板
        demo:1086 isCalm() 早退同口径, 独立窗 0.25×beat; 计数按 x<绘图右缘的切片域滤除束体
        梳齿 —— S2-b)/draw 侧 merge+缺口轨环心 = yOf(lead.shown)(G8/G11 观测面 S2 改 t=0 对径
        两点 + neon=false 摘 N 层噪声 —— 环旋转后 rot≠0 无 x=tipX 顶点; 假中点即红)/lead 加亮
        跨缺口重新 moveTo 不桥接([20,null,25] vs [20,22,25] 对照)/环心去钳制(G11: P6 删旧
        F5/P3 近底/近顶 clamp —— 越下界 305/越上界 24.3 原样通过, 旧钳到 282/38 回潮即红;
        评审 major 的钳制机检面反转为去钳制机检面)/粒子底缘去镜像(G12: 90° 单粒子越底 ->
        fill 顶点均值 = 真位 ps.y, 旧折回值回潮即红; 观测帧 t=130 >= impactMs 避开 S2 冲击闪光
        全高 stroke 的 y=310 落笔)/环旋转与外圈新式
        (G13, C3 模板 demo:1294-1300: t=100 ops[0..27] = 主环 8 顶点(rot=t/300)+外圈 8 顶点
        (rot+0.4, 半径 (9+31×pf)×rScale×gapScale)逐点吻合 + 其后恰 12 笔(短亮段 2/C10 小菱形 4/
        判定线小菱形 4(P4, r2.6 rot=t/420 钉判定线 x=L+W, fill rgba(trackCol,0.35) 与 C10 并存)/
        冲击闪光 2 —— 闪光全高几何含在内), 主环 lw2 alpha=0.85×(1−pf)×impact / 外圈 lw1
        alpha=0.55×(1−pf)×impact Lv 色 / 短亮段 lw3 alpha=0.55×q×impact(P2) —— 旧 q 衰减与恒 +3px 外圈回潮即红)
        + 顶门 0.7 行为采样(G14: t=570 ∈ (0.55,0.7)×beat 环仍落笔 lw2 alpha>0 + lvBadge fillText
        恰 1 —— 顶门接线回退 0.55 即红) + 小菱形 alpha(fill 记录面: G13 恰 2 笔(C10 0.7×q×impact + P4 恒 0.35)/G10 calm 恰 4 笔
        (C10 = 0.7×q×impact + P4 = 0.35))+ lvBadge 位置右对齐(G4: x=L+W-4/y=T+4)
        + S3 轮 G15/G16 机检归属本电池(G15 曲线辉光常驻: 两轨 level>0 -> 2 道 trackCol blur 描边
        帧末清零, t=800 拍内 / anim=null 拍间 / tail 相位均仍画(无时间窗无 tail 门 —— 缺陷一),
        calm 档 blurCap=0 退化为普通描边; G16 N 锚辉光 C7:
        两轨各 6 顶点共 12 ops, alpha=0.5xqximpact=0.35, rot=t/320 首顶点随 t 滑动, tipX 末点换算);
    14. S4-a 盘点轮补双面(plan §10 双轨探针「上传零粒子零环、下载有反馈」; F1 后静默面 =
        真 0/缺口轨, 注入态构造): F1e(上轨真 0 = target==0 -> level 0: lead=dl 真零轨不参与仲裁/
        act.up=false/act.dl=true/次区资格只 dl —— 与 F1d 缺口轨(live=false)互补的
        「live=true 但真 0」面) + G9(绘制面计数: spawn 侧 alloc 照发 both 半套, spots 组装被
        fx.act 门滤除 —— 静默 13 vs 双活性对照 27(D5 基数), act 门删掉即翻倍);
    15. 裁决轮补 calm 档零粒子并经评审 major 修正(plan §04 原型 partCap 的 isCalm 口径, §10
        「克制档零粒子」原文; 生产只采纳 calm 分量 —— 原型另有 leadLevel()<=1->0 门, Lv.1 发
        粒子系用户拍板维持现状/P9 未采纳): F1f(spawn 满额清单与配色档解耦 —— cap=partCap(lv,1)=27
        D5 基数, specs.up/dl 各 14/13 且 slices/comb 照建, lead/lv 仲裁照旧, L0/L1 收敛照常;
        与 F8 密度解耦同款, 否则 calm 判定帧 specs 全不建后拍内切出 calm 余下冲击窗零粒子到
        下一拍才恢复, 且 alloc.merge=0 把切片带 yCenter 退 lead 末点 y) + G10(唯一闸在绘制面 eff:
        同一 anim 拍内切 calm 下一帧零粒、eff=0 经 m=min(specs.length, n) 落零粒, neon 同参数 27 对照;
        isCalm 的 reduce 分量由 spawn 顶门 cfg.on !== true 承接 —— F1c 已钉)。
    接缝面(静态钉):
    a. I6/I11/V1/I9 常量行逐字(单点漂移即红);
    b. 钩子注册序 = 层序(vendor 1.6.32 源实证: 主渲染序 clearRect -> drawClear -> Pl.forEach
       [axes -> series] -> draw, Ci("drawAxes") 在 Dl.axes 末尾 = 网格后、系列前 —— drawClear:
       斜纹恒最底; drawAxes: fx(挂 drawClear 会被网格盖住违 I6); draw: 限速 -> 锚; 曲线描边 =
       uPlot 系列原生);
    c. 背景零铺色(I11/G7): fx 绘制域剥注释后 fillRect 恰 1 处且为切片 1px 级(高度字面量 1),
       锚段/次区段零 fillRect;
    d. I11 黑名单: fx 三域零触碰 legend/cursor/series(黑名单元素恒静态基线);
    e. I3 反向钉: fx 四域(spawn/fx 装饰段/锚段/次区段)零 destroy/new uPlot/零 loading;
    f. 生效条件门: spawn 与 fx 装饰段(drawAxes)逐帧复核 cfg.on(拍内改参下一帧生效), 次区帧复核
       cfg.tail;
    g. 收敛帧次区衔接(phase: "tail" + fxTail + cfg.tail === true 门);
    h. 装饰帧保障行(impact 窗零提交帧强制重绘)与次区相位分支在 _qbBeatFrame(装饰帧挂调度器
       循环内, 无独立循环)。"""
    shared = os.path.join(STATIC_ROOT, "shared")
    js = open(os.path.join(shared, "qb_traffic_chart.js"), encoding="utf-8").read()
    # —— a. 常量单点逐字 ——
    assert '_QB_FX_LAYER_ORDER = ["bg", "grid", "geometry", "neon", "curve", "anchor", "hud"]' in js, \
        "缺/漂移 I6 图层顺序常量(违反即判失败的单点)"
    assert '_QB_FX_N_WHITELIST = ["judgeFlash", "ringOuter", "partOuter", "anchorHalo", "lvBadge", "bandHalo"]' in js, \
        "缺/漂移 I11 N 层白名单(S2-b: bandHalo = T2 数值光带辉光)"
    assert '_QB_FX_N_BLACKLIST = ["curveUp", "curveDl", "plotBg", "edgeBg", "grid", "tooltip", "legend", "limitDash"]' in js, \
        "缺/漂移 I11 N 层黑名单"
    assert '_QB_FX_LV_COLORS = { 1: "#7AD9FF", 2: "#FEFFA9", 3: "#FF6BD6" }' in js, \
        "缺/漂移 V1 Lv 色表(plan §03 V1 行逐字)"
    assert "_QB_FX_BLUR_CAPS = { neon: 10, glitch: 14, calm: 0 }" in js, \
        "缺/漂移 V1 三档配色 blur 上限"
    assert "_QB_FX_RING_SIDES = { 1: 3, 2: 6, 3: 8 }" in js, "缺/漂移 V2 环边数映射"
    for line in (
        "_QB_FX_PART_MAX = 32;", "_QB_FX_SHARD_MAX = 16;", "_QB_FX_NEON_RATIO = 0.33;", "_QB_FX_PART_RATIO = 0.55;",
        "_QB_FX_RING_RATIO = 0.6;", "_QB_FX_TOP_RATIO = 0.7;", "_QB_FX_SLICE_RATIO = 0.25;", "_QB_FX_BEAM_RATIO = 0.7;",
        "_QB_FX_Y_GAP_PX = 26;", "_QB_FX_ANCHOR_SPIN_MS = 2639;"
    ):
        assert line in js, f"缺/漂移 I9 预算常量 {line}"
    seg = re.search(r"N 判定线短亮段.*?ctx\.lineWidth = 3;", js, re.S)
    assert seg and "globalAlpha = 0.55 * q * imp" in seg.group(0), \
        "短亮段 lw/alpha 漂移(P2 模板 demo:1050: lw3 / alpha=0.55×q×impact —— 旧 lw2/裸 q 退役)"
    assert "specs.up = _qbFxSpawnSpecs(alloc.up, tipX0, yUp, rMax, seed, maxDist);" in js, \
        "spawn 判定帧必须把画布右余量 maxDist 传入喷射清单(P1/R6 行程静态钳 —— 缺参即旧无界行程回潮)"
    # —— P6(26-11-26-0227 §03.3)装饰 clip 上下缘放宽 + 去钳制/镜像静态钉(张力处置: 允许画到
    #    画布留白但不压轴标签, S4 真机核对; 「不铺底」由 c 项 fillRect 恰 1 处且 1px 级钉承接) ——
    fxb_m = re.search(r"_qbDrawFx\(u, tk\) \{\n(.*?)\n    \},", js, re.S)
    assert fxb_m, "缺 _qbDrawFx(装饰面)"
    fxb_code = re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", fxb_m.group(1), flags=re.S))
    for frag in (
        "const canvasH = hasCanvasH ? ctx.canvas.height / px : H;",
        "ctx.rect(L, hasCanvasH ? 0 : T, Math.max(W, canvasW - L), canvasH);",
    ):
        assert frag in fxb_code, f"P6 装饰 clip 上下缘必须放宽到画布边缘(仿 F5 右缘先例): {frag}"
    assert "ringY" not in fxb_code and "yFloor" not in fxb_code, \
        "P6: 环心钳制(ringY)与粒子底缘镜像(yFloor 折回)必须退役(几何回归模板式, 回潮即红)"
    # —— b. 钩子注册序 = I6 层序(vendor 1.6.32 源实证: 主渲染序 clearRect -> Ci("drawClear") ->
    #      Pl.forEach(axes -> series) -> Ci("draw"), 且 Ci("drawAxes") 在 Dl.axes 函数末尾 = 网格
    #      之后、系列之前 —— fx 挂 drawClear 会被网格盖住, 必须挂 drawAxes) ——
    assert "drawClear: [(u) => this._qbDrawGaps(u, tk)]" in js, \
        "drawClear 只挂缺口斜纹(恒最底, 与网格相互独立)"
    assert "drawAxes: [(u) => this._qbDrawFx(u, tk)]" in js, \
        "fx 装饰段必须挂 drawAxes(uPlot 网格之后、系列原生之前 —— 挂 drawClear 被网格盖住违 I6)"
    assert "draw: [(u) => this._qbDrawLimits(u, tk), (u) => this._qbDrawFxCurveGlow(u, tk), (u) => this._qbDrawFxAnchor(u, tk)]" in js, \
        "draw 层序: 限速虚线 -> 曲线辉光(常驻, 系列原生之后/锚段之前) -> 锚段(曲线描边(系列原生)之后)"
    # —— c. 背景零铺色(I11/G7) ——
    fxb = re.search(r"_qbDrawFx\(u, tk\) \{\n(.*?)\n    \},", js, re.S)
    assert fxb, "缺 _qbDrawFx(drawClear 装饰段)"
    fxb_code = re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", fxb.group(1), flags=re.S))
    fxb_tokens = re.sub(r"\s+", " ", fxb_code)  # 切片门跨行写法的 token 级比较(换行/空白不影响判据)
    assert fxb_code.count("fillRect") == 1 and re.search(r"fillRect\([^;]*, th\);", fxb_code), \
        "fx 装饰段 fillRect 必须 = 切片细条恰一处且高度走 th 变量(C2 模板保真二轮: 1.5/Lv.3 2/fixed 3" \
        " —— 整块铺底回潮即红 —— I11/G7)"
    assert 'cfg.palette !== "calm" && (cfg.palette === "glitch" || fx.lv >= 2)' in fxb_tokens, \
        "切片门漂移(C2 + 评审修复 calm 排除: 非 calm 且 (glitch || lv>=2) —— 模板 demo:1086" \
        " isCalm() 早退同口径)"
    assert 'cfg.tear === "fixed" ? 3 : (fx.lv >= 3 ? 2 : 1.5)' in fxb_code, \
        "切片厚度式漂移(C2 模板 demo:1096: fixed 3 / Lv.3 2.0 / 其余 1.5)"
    anb = re.search(r"_qbDrawFxAnchor\(u, tk\) \{\n(.*?)\n    \},", js, re.S)
    assert anb, "缺 _qbDrawFxAnchor(draw 锚段)"
    tlb = re.search(r"_qbTailFrame\(u, a\) \{\n(.*?)\n    \},", js, re.S)
    assert tlb, "缺 _qbTailFrame(次区相位帧)"
    assert "fillRect" not in anb.group(1), "锚段不得有 fillRect(1px 级以外零铺底)"
    assert "fillRect" not in tlb.group(1), "次区光点域不得有 fillRect"
    # —— S4 次区面新口径静态钉(C5/C6/D7, plan §3.4): 旧常量/圆点断言不得回潮 ——
    assert "_QB_FX_TAIL_SPAN_BUCKETS" not in js, "旧末段 6 桶常量未退役(C5)"
    assert "t / 1000 * 0.12 + i / 2 + off" in tlb.group(1), \
        "全宽巡回 ph 公式漂移(模板 demo:1124: ph=(t/1000×0.12 + i/2 + 轨偏移) mod 1)"
    assert 'k === "up" ? 0.31 : 0' in tlb.group(1), "双轨错峰偏移漂移(模板 demo:1124: up=0.31/dl=0)"
    assert "0.3 * (1 - qt)" in tlb.group(1), "alpha 0.3×(1−qt) 线性衰减漂移(峰值 ≤0.3)"
    assert "a.fx.tail" in tlb.group(1) and "v0 == null || v1 == null" in tlb.group(1), \
        "次区资格门(live && level>0)/缺口跳过丢失"
    assert "Math.round(pt.x)" in tlb.group(1), "1px 量化 sig 去重丢失"
    tail_draw = re.search(r'if \(a\.phase === "tail"\) \{\n(.*?)\n      \}\n      const fx = a\.fx;', js, re.S)
    assert tail_draw, "缺 _qbDrawFx tail 相位绘制分支"
    assert "_qbFxPolyPath(ctx, pt.x, pt.y, 2.2, 4, rot)" in tail_draw.group(1), \
        "光点菱形化漂移(C5: 4 边 r2.2 rot=t/500, 复用 _qbFxPolyPath 单点)"
    assert "ctx.arc(" not in tail_draw.group(1), "tail 光点圆点 arc 回潮(静态钉不得留圆点断言)"
    assert "0.14 * (1 - qt)" in tail_draw.group(1) and "ctx.lineWidth = 1" in tail_draw.group(1), \
        "余晖线 lw1/alpha 0.14×(1−qt) 漂移(C6)"
    assert "_qbFxLvColor(fx.lv" in tail_draw.group(1) and "cfg.neon" not in tail_draw.group(1), \
        "余晖线色未走 Lv 表联动或误挂 neon 门(D7)"
    # —— d. I11 黑名单: fx 三域零触碰图例/十字线/系列 ——
    for blk in (fxb.group(1), anb.group(1), tlb.group(1)):
        assert "legend" not in blk and "cursor" not in blk and "u.series" not in blk, \
            "fx 绘制域不得触碰图例/十字线/系列(黑名单元素恒静态基线 —— I11)"
    # —— e. I3 反向钉: fx 四域零销毁重建/零 loading ——
    spb = re.search(r"_qbFxSpawn\(u, tl, dxTip, needsShift, yMax\) \{\n(.*?)\n    \},", js, re.S)
    assert spb, "缺 _qbFxSpawn(判定帧装饰状态生成单点)"
    for blk in (spb.group(1), fxb.group(1), anb.group(1), tlb.group(1)):
        assert "new uPlot" not in blk and "destroy(" not in blk and "loading" not in blk, \
            "fx 域不得 destroy/new uPlot/触碰 loading(I3 不闪; 装饰帧只经调度器提交)"
    # —— f. 生效条件门(逐帧复核) ——
    assert "cfg.on !== true" in spb.group(1), "spawn 缺 cfg.on 门(有效值单点 —— I7/§05.6)"
    assert "window.AQB_FX_CFG" in fxb.group(1) and "cfg.on !== true" in fxb.group(1), \
        "fx 装饰段(drawAxes)必须逐帧读 AQB_FX_CFG 并复核 on(拍内改参下一帧生效 —— §05.3)"
    assert "cfg.tail !== true" in tlb.group(1), "次区帧缺 cfg.tail 门(拍内关闭下一帧收尾)"
    # —— g. 收敛帧次区衔接 ——
    conv_blk = re.search(r"_qbBeatConverge\(scope, u\) \{\n(.*?)\n    \},", js, re.S)
    assert conv_blk and 'phase: "tail"' in conv_blk.group(1) and "fxTail" in conv_blk.group(1) \
        and "cfg.tail === true" in conv_blk.group(1), \
        "收敛帧缺次区相位衔接(tail 开启且有活性轨才挂, 非常驻)"
    # —— h. 装饰帧保障 + 次区分支挂调度器循环 ——
    frame_blk = re.search(r"_qbBeatFrame\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert frame_blk, "qb_traffic_chart.js 缺 _qbBeatFrame"
    assert (
        'if (a.fx && !dxChanged && !tailChanged && a.clock < a.fx.beatMs * _QB_FX_PART_RATIO) {' in frame_blk.group(1)
    ), "缺装饰帧保障(无 shift 长窗 impact 段零提交帧须强制重绘 —— I5)"
    assert 'if (a.phase === "tail") {' in frame_blk.group(1), \
        "缺次区相位分支(装饰帧必须挂调度器循环内, 无独立循环)"
    # —— 行为面 node 电池(纯函数面 + 调度器 fx 面各一发) ——
    node = shutil.which("node")
    if not node:
        return
    for probe, tag in (
        (_NODE_QB_FXVIS_PROBE, "视觉引擎纯函数"), (_NODE_QB_FXVIS_SCHED_PROBE, "视觉引擎调度器"),
        (_NODE_QB_FXVIS_DRAW_PROBE, "视觉引擎绘制面")
    ):
        proc = subprocess.run(
            [node, "-e", _NODE_STDIN_WRAPPER,
             os.path.join(shared, "qb_traffic_chart.js")],
            input=probe,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace"
        )
        assert proc.returncode == 0, f"{tag} node 电池跑挂: {proc.stderr.strip()}"
        report = json.loads(proc.stdout.strip().splitlines()[-1])
        assert report["failed"] == [], \
            f"{tag}电池 {report['ok']}/{report['total']} 过, 失败: {report['failed']}"


# T6 综合表现层 S2-b 纯函数面 node 电池: R6 确定性伪随机/分层采样/撕裂切片/梳齿清单 +
# 回声行程数学(D19) + 束包络分档 + T5 联动单点。无 node 静默跳过(同 _NODE_QB_TRAFFIC_PROBE 口径)。
_NODE_QB_FXVIS_SCAN_PROBE = r"""
const fs = require("fs");
global.window = {};
const src = fs.readFileSync(process.argv[1], "utf8");
const {
  _QB_FX_TEAR_COUNT, _QB_FX_COMB_COUNT, _QB_FX_TEAR_MAGENTA,
  _QB_FX_BEAM_HALO, _QB_FX_BEAM_INTENSITY, _QB_FX_DISPERSION,
  _QB_FX_BAND_ALPHA, _QB_FX_BAND_WIDTH, _QB_FX_BAND_HALO_ALPHA,
  _QB_FX_ECHO_SPAN_RATIO, _QB_FX_ECHO_SPAN_MIN, _QB_FX_ECHO_SPAN_MAX,
  _QB_FX_ECHO_PHASE_LO, _QB_FX_ECHO_PHASE_HI, _QB_FX_ECHO_FADE_POW, _QB_FX_ECHO_ALPHA_CAP,
  _QB_FX_SLICES_MAX, _QB_FX_LV_COLORS,
  _qbFxHash01, _qbFxStrat, _qbFxTearRnd, _qbFxLvColor, _qbFxFade,
  _qbFxEchoSpan, _qbFxEchoFall, _qbFxEchoQ, _qbFxBeamStops, _qbFxTearSlices, _qbFxComb,
} = new Function(src + "\nreturn { _QB_FX_TEAR_COUNT, _QB_FX_COMB_COUNT,"
  + " _QB_FX_TEAR_MAGENTA, _QB_FX_BEAM_HALO, _QB_FX_BEAM_INTENSITY,"
  + " _QB_FX_DISPERSION, _QB_FX_BAND_ALPHA, _QB_FX_BAND_WIDTH, _QB_FX_BAND_HALO_ALPHA,"
  + " _QB_FX_ECHO_SPAN_RATIO, _QB_FX_ECHO_SPAN_MIN, _QB_FX_ECHO_SPAN_MAX, _QB_FX_ECHO_PHASE_LO,"
  + " _QB_FX_ECHO_PHASE_HI, _QB_FX_ECHO_FADE_POW, _QB_FX_ECHO_ALPHA_CAP, _QB_FX_SLICES_MAX,"
  + " _QB_FX_LV_COLORS, _qbFxHash01, _qbFxStrat, _qbFxTearRnd, _qbFxLvColor,"
  + " _qbFxFade, _qbFxEchoSpan, _qbFxEchoFall, _qbFxEchoQ, _qbFxBeamStops, _qbFxTearSlices,"
  + " _qbFxComb };")();
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
// —— A. 常量单点(R6/T4/T2/D19) ——
ok("R6 条数表: 切片 2/3/5(<=5) / 梳齿 3/5/7, 横向细线条合计上限 5+7=12(I9-R6)",
  _QB_FX_TEAR_COUNT[1] === 2 && _QB_FX_TEAR_COUNT[2] === 3 && _QB_FX_TEAR_COUNT[3] === 5
  && _QB_FX_TEAR_COUNT[3] <= _QB_FX_SLICES_MAX
  && _QB_FX_COMB_COUNT[1] === 3 && _QB_FX_COMB_COUNT[2] === 5 && _QB_FX_COMB_COUNT[3] === 7
  && _QB_FX_TEAR_COUNT[3] + _QB_FX_COMB_COUNT[3] === 12);
ok("T4 六层晕表: 34/24/16/10/5/2.5 px 宽->窄递进, alpha 0.035..0.38", (() => {
  const w = _QB_FX_BEAM_HALO.map((h) => h[0]);
  return w.length === 6 && w.every((x, i) => i === 0 || w[i - 1] > x)
    && JSON.stringify(_QB_FX_BEAM_HALO) === JSON.stringify([[34, 0.035], [24, 0.05], [16, 0.08], [10, 0.13], [5, 0.22], [2.5, 0.38]]);
})());
ok("T4 束强度 0.78(T6) + 色散色 青/品红 ±1.6px 用色(束宽度感分级已退役 —— 模板无宽度感系数, A2)",
  _QB_FX_BEAM_INTENSITY === 0.78
  && _QB_FX_DISPERSION[0] === "#5CF2E8" && _QB_FX_DISPERSION[1] === "#FF4D9D"
  && _QB_FX_TEAR_MAGENTA === "#FF4D9D");
ok("D19 回声七常量: span 比 0.22 / 界 [100,200] / 相位窗 [0.18,0.45] / 衰减幂 0.85 / alpha 上限 0.20",
  _QB_FX_ECHO_SPAN_RATIO === 0.22 && _QB_FX_ECHO_SPAN_MIN === 100 && _QB_FX_ECHO_SPAN_MAX === 200
  && _QB_FX_ECHO_PHASE_LO === 0.18 && _QB_FX_ECHO_PHASE_HI === 0.45
  && _QB_FX_ECHO_FADE_POW === 0.85 && _QB_FX_ECHO_ALPHA_CAP === 0.2);
ok("T2 光带常量: alpha 基数 0.7 / 描边宽 4px / bandHalo 辉光基数 0.5",
  _QB_FX_BAND_ALPHA === 0.7 && _QB_FX_BAND_WIDTH === 4 && _QB_FX_BAND_HALO_ALPHA === 0.5);
// —— B. hash01 确定性 + 均匀分布(R6/D18; 45/35/20 色池配比依赖它) ——
ok("hash01 同(拍,槽)恒同值(可复现可断言), 恒落 [0,1)",
  _qbFxHash01(42, 7) === _qbFxHash01(42, 7) && _qbFxHash01(0, 0) >= 0 && _qbFxHash01(0, 0) < 1
  && (() => { for (let a = -5; a < 3000; a += 97) { const v = _qbFxHash01(a, 3); if (!(v >= 0 && v < 1)) return false; } return true; })());
ok("hash01 分布 45/35/20 ±0.05(色池配比; 原型带符号 >> 版本 90% 落 [0,0.5) 失真, 生产式守)", (() => {
  let c = [0, 0, 0], n = 0;
  for (let bi = 0; bi < 3000; bi++) {
    for (let s = 0; s < 16; s++) {
      const r = _qbFxHash01(bi, s);
      n++;
      if (r < 0.45) c[0]++; else if (r < 0.8) c[1]++; else c[2]++;
    }
  }
  const p = c.map((x) => x / n);
  return Math.abs(p[0] - 0.45) <= 0.05 && Math.abs(p[1] - 0.35) <= 0.05 && Math.abs(p[2] - 0.20) <= 0.05;
})());
// —— C. 分层采样(R6) ——
ok("strat 恒 [0,1) 且第 i 条只落第 i 层内(不聚集不越界)", (() => {
  for (let n = 1; n <= 7; n++) {
    for (let i = 0; i < n; i++) {
      for (const r of [0, 0.31, 0.5, 0.77, 0.999]) {
        const v = _qbFxStrat(i, n, r);
        if (!(v >= i / n && v < (i + 1) / n && v >= 0 && v < 1)) return false;
      }
    }
  }
  return true;
})());
// —— D. tearRnd 三档(R6/D18 对照档) ——
ok("tearRnd: fixed 恒 0.5(旧常量几何对照) / linked = hash01(bi, slot) / random 连续调用不恒同(不可复现对照)",
  _qbFxTearRnd("fixed", 1, 2) === 0.5 && _qbFxTearRnd("fixed", 99, 2) === 0.5
  && _qbFxTearRnd("linked", 42, 7) === _qbFxHash01(42, 7)
  && (() => {
    const seen = new Set();
    for (let i = 0; i < 20; i++) seen.add(_qbFxTearRnd("random", 1, 1));
    return seen.size > 1;
  })());
// —— E. 撕裂切片清单(R6) ——
const sliceCount = (lv) => _qbFxTearSlices(lv, 200, 100, 0.5, 7, "linked", 10, 310).length;
ok("切片 2/3/5 按 lead 等级(Lv.1 2 / Lv.2 3 / Lv.3 5)",
  sliceCount(1) === 2 && sliceCount(2) === 3 && sliceCount(3) === 5);
ok("切片长 10-80 随 Δ(pow=0 -> 10; pow=1 -> 10+70x(0.45..1) <= 80)",
  _qbFxTearSlices(3, 200, 100, 0, 7, "linked", 10, 310).every((s) => s.len === 10)
  && _qbFxTearSlices(3, 200, 100, 1, 7, "linked", 10, 310).every((s) => s.len >= 10 && s.len <= 80));
ok("切片 alpha 线性式 0.10+0.08xlv(C2: 0.18/0.26/0.34 同值不同源 —— q/impact 由绘制侧逐帧乘, 冻结清单不含逐帧因子)",
  _qbFxTearSlices(1, 200, 100, 0.5, 7, "linked", 10, 310).every((s) => Math.abs(s.alpha - (0.10 + 0.08 * 1)) <= 1e-12)
  && _qbFxTearSlices(2, 200, 100, 0.5, 7, "linked", 10, 310).every((s) => Math.abs(s.alpha - (0.10 + 0.08 * 2)) <= 1e-12)
  && _qbFxTearSlices(3, 200, 100, 0.5, 7, "linked", 10, 310).every((s) => Math.abs(s.alpha - (0.10 + 0.08 * 3)) <= 1e-12));
ok("切片 y 在撕裂带 [yC-半带, yC+半带] 内且钳绘图区 [T+2, B-3]", (() => {
  const yC = 200, half = 100, T = 10, B = 310;
  const out = _qbFxTearSlices(3, yC, half, 0.5, 7, "linked", T, B);
  return out.every((s) => s.y >= Math.max(T + 2, yC - half - 1e-9) && s.y <= Math.min(B - 3, yC + half + 1e-9));
})());
ok("切片带越界钳边: 半带 1000(超出绘图区)时 y 恒钳 [T+2, B-3]",
  _qbFxTearSlices(3, 200, 1000, 1, 7, "linked", 10, 310).every((s) => s.y >= 12 && s.y <= 307));
ok("切片右端缩进 0-18px(fixed 恒 0 齐平 —— R5 旧观感), ci ∈ {0,1,2}",
  _qbFxTearSlices(3, 200, 100, 0.5, 7, "linked", 10, 310).every((s) => s.inset >= 0 && s.inset < 18)
  && _qbFxTearSlices(3, 200, 100, 0.5, 7, "fixed", 10, 310).every((s) => s.inset === 0)
  && _qbFxTearSlices(3, 200, 100, 0.5, 7, "linked", 10, 310).every((s) => s.ci >= 0 && s.ci <= 2));
ok("切片同参数恒同(拍内冻结可复现) / fixed 跨拍同形(旧常量几何对照) / linked 跨拍异形(每拍不重复)",
  JSON.stringify(_qbFxTearSlices(3, 200, 100, 0.5, 7, "linked", 10, 310))
    === JSON.stringify(_qbFxTearSlices(3, 200, 100, 0.5, 7, "linked", 10, 310))
  && JSON.stringify(_qbFxTearSlices(3, 200, 100, 0.5, 1, "fixed", 10, 310))
    === JSON.stringify(_qbFxTearSlices(3, 200, 100, 0.5, 999, "fixed", 10, 310))
  && JSON.stringify(_qbFxTearSlices(3, 200, 100, 0.5, 1, "linked", 10, 310))
    !== JSON.stringify(_qbFxTearSlices(3, 200, 100, 0.5, 999, "linked", 10, 310)));
// —— F. 梳齿清单(R6; y 输出侧钳 [tTop+2, tBot-3] —— 评审 minor5) ——
ok("梳齿 3/5/7 条按等级, 长 4-24 随 Δ, y 在包络带内且钳绘图区 [T+2, B-3]",
  _qbFxComb(3, 100, 260, 0.5, 7, "linked", 10, 310).length === 3
  && _qbFxComb(5, 100, 260, 0.5, 7, "linked", 10, 310).length === 5
  && _qbFxComb(7, 100, 260, 0.5, 7, "linked", 10, 310).length === 7
  && _qbFxComb(7, 100, 260, 0, 7, "linked", 10, 310).every((c) => c.len >= 4 && c.len < 12)
  && _qbFxComb(7, 100, 260, 1, 7, "linked", 10, 310).every((c) => c.len >= 4 && c.len <= 24)
  && _qbFxComb(7, 100, 260, 0.5, 7, "linked", 10, 310).every((c) => c.y >= 100 && c.y <= 260 && c.dx >= 0 && c.dx <= 3)
  && _qbFxComb(7, 100, 260, 0.5, 7, "linked", 10, 310).every((c) => c.y >= 12 && c.y <= 307));
ok("梳齿越界钳边: 带 [-50, 400](越出绘图区)时 y 恒钳 [T+2, B-3](越界齿零墨回潮即红 —— 评审 minor5)",
  _qbFxComb(7, -50, 400, 1, 7, "linked", 10, 310).every((c) => c.y >= 12 && c.y <= 307));
ok("梳齿 fixed 档等距恒长(strat(c,n,0.5)) + 同参数恒同",
  (() => {
    const f = _qbFxComb(5, 100, 260, 0.5, 7, "fixed", 10, 310);
    const f2 = _qbFxComb(5, 100, 260, 0.5, 99, "fixed", 10, 310);
    return JSON.stringify(f) === JSON.stringify(f2)
      && f.every((c, i) => Math.abs(c.y - (100 + (260 - 100) * ((i + 0.5) / 5))) <= 1e-9);
  })());
// —— E+. 撕裂切片逐条公式紧断言(评审 minor4: 双端对称钉死 —— 分层采样/槽位/半带宽使用变异即红) ——
ok("切片 y 逐条 = yC + (strat(i,n,hash01(bi,slot))-0.5) x 2 x halfBand(首末双端对称, 全带内无钳)",
  (() => {
    const yC = 200, half = 100, bi = 7, tTop = 10, tBot = 310;
    const out = _qbFxTearSlices(3, yC, half, 0.5, bi, "linked", tTop, tBot);
    const n = 5;
    for (let i = 0; i < n; i++) {
      const exp = yC + (_qbFxStrat(i, n, _qbFxHash01(bi, i * 13 + 3)) - 0.5) * 2 * half;
      if (Math.abs(out[i].y - exp) > 1e-9) return false;
      if (!(out[i].y >= tTop + 2 && out[i].y <= tBot - 3)) return false;
    }
    return Math.abs(out[0].y - (yC + (_qbFxStrat(0, n, _qbFxHash01(bi, 3)) - 0.5) * 2 * half)) <= 1e-9
      && Math.abs(out[n - 1].y - (yC + (_qbFxStrat(n - 1, n, _qbFxHash01(bi, (n - 1) * 13 + 3)) - 0.5) * 2 * half)) <= 1e-9;
  })());
// —— G. 回声行程数学(D19/R7) ——
ok("echoSpan: auto = clamp(0.22x宽,100,200) — 800 宽 176 / 400 宽抬到 100 / 1000 宽钳 200",
  _qbFxEchoSpan("auto", 800) === 176 && _qbFxEchoSpan("auto", 400) === 100 && _qbFxEchoSpan("auto", 1000) === 200);
ok("echoSpan: 100/150/200 直取 + full 恢复整幅 s=w(A2 回退 —— 模板 demo:1152-1158 对照档口径) + 不超绘图宽",
  _qbFxEchoSpan("150", 800) === 150 && _qbFxEchoSpan("200", 300) === 200
  && _qbFxEchoSpan("full", 800) === 800 && _qbFxEchoSpan("full", 80) === 80
  && _qbFxEchoSpan("auto", 80) === 80 && _qbFxEchoSpan("auto", 0) === 100 && _qbFxEchoSpan("auto", NaN) === 100);
ok("echoFall: d=0 -> 1 / pow 衰减 / d>=span 恒 0(几何硬停, 含恰等) / 负 d 钳 0(不反放大) / 单调不增 / 非法 span 0",
  _qbFxEchoFall(0, 176) === 1 && Math.abs(_qbFxEchoFall(88, 176) - Math.pow(0.5, 0.85)) <= 1e-12
  && _qbFxEchoFall(176, 176) === 0 && _qbFxEchoFall(177, 176) === 0 && _qbFxEchoFall(-1, 176) === 1
  && _qbFxEchoFall(10, 0) === 0 && _qbFxEchoFall(NaN, 176) === 0
  && (() => {
    let prev = Infinity;
    for (let d = 0; d <= 176.001; d += 4) {
      const v = _qbFxEchoFall(d, 176);
      if (v > prev + 1e-12) return false;
      prev = v;
    }
    return true;
  })());
ok("echoQ: 0.18beat 前恒 0 / 窗内匀速(等时等距) / 0.45beat 起恒 1(到点)",
  _qbFxEchoQ(0, 1000) === 0 && _qbFxEchoQ(179, 1000) === 0 && _qbFxEchoQ(180, 1000) === 0
  && Math.abs(_qbFxEchoQ(315, 1000) - 0.5) <= 1e-12 && _qbFxEchoQ(450, 1000) === 1 && _qbFxEchoQ(500, 1000) === 1
  && (() => {
    const q1 = _qbFxEchoQ(200, 1000) - _qbFxEchoQ(180, 1000);
    const q2 = _qbFxEchoQ(420, 1000) - _qbFxEchoQ(400, 1000);
    return Math.abs(q1 - q2) <= 1e-12;
  })());
// —— H. 束包络分档(R5) ——
ok("beamStops: 双峰分立(0.2/0.8 各 a=1, 端点 0.07 底噪, 升序)",
  (() => {
    const s = _qbFxBeamStops(0.2, 0.8);
    return s.length === 4 && s[0].p === 0 && s[0].a === 0.07 && s[3].p === 1 && s[3].a === 0.07
      && Math.abs(s[1].p - 0.2) <= 1e-12 && s[1].a === 1 && Math.abs(s[2].p - 0.8) <= 1e-12 && s[2].a === 1;
  })());
ok("beamStops: 两峰贴近(<0.08)合并单峰 / 输入钳 [0.02,0.98] / NaN 退 0.5",
  (() => {
    const m = _qbFxBeamStops(0.5, 0.53);
    const cl = _qbFxBeamStops(-1, 2);
    const nan = _qbFxBeamStops(NaN, NaN);
    return m.length === 3 && Math.abs(m[1].p - 0.515) <= 1e-12 && m[1].a === 1
      && cl[1].p === 0.02 && cl[2].p === 0.98 && nan[1].p === 0.5;
  })());
// —— I. T5 联动单点(grade 收口; 束宽度感联动已退役 A2 —— 色相联动保留) ——
ok("lvColor: grade 开随等级 / grade 关恒 Lv.1(§04 lvColor 语义) / 非法等级退 Lv.3",
  _qbFxLvColor(3, true) === "#FF6BD6" && _qbFxLvColor(1, true) === "#7AD9FF"
  && _qbFxLvColor(3, false) === "#7AD9FF" && _qbFxLvColor(3, undefined) === "#7AD9FF"
  && _qbFxLvColor(9, true) === "#FF6BD6");
// —— J. fade 助手 ——
ok("fade: hex -> rgba 串 / a 钳 [0,1] / 非 hex 原样返回(语义令牌兜底不炸)",
  _qbFxFade("#7AD9FF", 0.5) === "rgba(122,217,255,0.500)"
  && _qbFxFade("#7AD9FF", 2) === "rgba(122,217,255,1.000)" && _qbFxFade("#7AD9FF", -1) === "rgba(122,217,255,0.000)"
  && _qbFxFade("rgb(1,2,3)", 0.5) === "rgb(1,2,3)");
ok("Lv 色表沿用 S2-a 常量(联动色相同源)",
  _QB_FX_LV_COLORS[1] === "#7AD9FF" && _QB_FX_LV_COLORS[2] === "#FEFFA9" && _QB_FX_LV_COLORS[3] === "#FF6BD6");
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""

# T6 综合表现层 S2-b 绘制面 node 电池: 真 mixin 方法 + 记账式 2d ctx 桩直接调 _qbDrawFxScan
# /_qbDrawFx —— 束体指令计数(I9-R5/R6 电池级证据)/相位 A 行程/回声硬停与 alpha 上限/横向线条
# 合计/切片域计数/T2 光带双轨/bandHalo 辉光预算/微震让位/T5 grade 全域色断言。
# 无 node 静默跳过(同 _NODE_QB_TRAFFIC_PROBE 口径)。
_NODE_QB_FXVIS_SCAN_DRAW_PROBE = r"""
const fs = require("fs");
global.window = {};
const src = fs.readFileSync(process.argv[1], "utf8");
const { methods, _qbFxTearSlices, _qbFxComb } =
  new Function(src + "\nreturn { methods: window.AQB_QB_TRAFFIC.methods,"
  + " _qbFxTearSlices, _qbFxComb };")();
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
/* 记账式 2d ctx(stroke 记逐笔元数据: 首笔 x/alpha/宽/blur/渐变 stop/渐变构造坐标; fillRect 记
 * 样式与 alpha; rect/clip 记实参 —— 评审 major: 束体 clip 域断言的观测面; canvas 宽 900 =
 * 绘图区右缘 860 + 判定线右侧留白 40px —— 束体宽 clip 可见域)。 */
function mkCtx() {
  const ctx = {
    strokes: [], fillRects: [], fillTexts: [], ops: [], grads: [],
    rects: [], clips: [],
    strokesWhileBlur: 0, fillCnt: 0, blurSets: [],
    _blur: 0, shadowColor: "", globalAlpha: 1,
    strokeStyle: "", fillStyle: "", lineWidth: 1, font: "", textAlign: "", textBaseline: "",
    canvas: { width: 900 },
    beginPath() {}, closePath() {}, arc() {},
    rect(x, y, w, h) { this.rects.push([x, y, w, h]); },
    clip() { this.clips.push(this.rects[this.rects.length - 1] || null); },
    scale() {}, save() {}, restore() {}, setLineDash() {},
    moveTo(x, y) { this.ops.push([x, y, "M"]); },
    lineTo(x, y) { this.ops.push([x, y, "L"]); },
    stroke() {
      this.strokes.push({ x: this.ops.length ? this.ops[0][0] : NaN,
        alpha: this.globalAlpha, w: this.lineWidth, blur: this._blur,
        style: this.strokeStyle, stops: this.strokeStyle && this.strokeStyle.stops ? this.strokeStyle.stops : null,
        gcoords: this.strokeStyle && this.strokeStyle.coords ? this.strokeStyle.coords : null });
      this.ops.length = 0;
      if (this._blur > 0) this.strokesWhileBlur++;
    },
    fill() { this.fillCnt++; },
    fillRect(x, y, w, h) { this.fillRects.push([x, y, w, h, this.fillStyle, this.globalAlpha]); },
    fillText(s) { this.fillTexts.push({ s: String(s), style: this.fillStyle }); },
    createLinearGradient(x0, y0, x1, y1) {
      const g = { coords: [x0, y0, x1, y1], stops: [],
        addColorStop(p, c) { g.stops.push([p, String(c)]); } };
      this.grads.push(g);
      return g;
    },
  };
  Object.defineProperty(ctx, "shadowBlur", {
    get() { return ctx._blur; },
    set(v) { ctx._blur = v; ctx.blurSets.push(v); },
    configurable: true,
  });
  return ctx;
}
const instr = (ctx) => ctx.strokes.length + ctx.fillRects.length + ctx.fillCnt;
const YMAX = 63;
const yOfT = (v) => 10 + 300 * (1 - Math.min(v, YMAX) / YMAX);
const XS = [1030, 1060, 1090, 1120, 1150];
const R = 860, T = 10, B = 310, W = 800;
const PX_PER_T = W / (XS[4] - XS[0]);   // 800/120 -> cellPx = 30x800/120 = 200
const LIVE_UP_M = { prev: 10, target: 30, shown: 20, delta: 2, level: 3, live: true };
const LIVE_DL_M = { prev: 55, target: 60, shown: 58, delta: 0.09, level: 2, live: true };
const STILL_UP = { prev: 10, target: 30, shown: 10, delta: 2, level: 3, live: true };
const STILL_DL = { prev: 55, target: 60, shown: 55, delta: 0.09, level: 2, live: true };
/* 语义色用 hex 桩(console 皮肤同源 --indigo/--teal)—— fade 助手只对 #RRGGBB 施 alpha */
const TK = { up: "#8B93F8", down: "#2FD4BF", grid: "#GRID", gap: "#GAP", axis: "#AXIS" };
const CFG = { enabled: true, on: true, shiftRatio: 0.6, neon: true, particles: 1, tail: false,
  dual: "both", palette: "neon", impact: 0.7, echoSpan: "auto", tear: "linked",
  layers: { band: true, particles: true, scan: true, grade: true } };
global.window.AQB_FX_CFG = CFG;
const COMB = _qbFxComb(7, 2, 320, 0.5, 7, "linked", T, B);   // 带越出绘图区 -> 钳边真实生效(评审 minor5 的夹具面)
const SLICES = _qbFxTearSlices(3, yOfT(10), 40, 0.5, 7, "linked", T, B);
const CFG_NO_SCAN = Object.assign({}, CFG, { layers: Object.assign({}, CFG.layers, { scan: false }) });
function mkU(upT, dlT) {
  const u = {
    root: { isConnected: true },
    data: [XS, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]],
    scales: { x: { min: XS[0], max: XS[4] }, y: { min: 0, max: YMAX } },
    bbox: { left: 60, top: T, width: W, height: 300 },
    valToPos(v, k) {
      const s = this.scales[k];
      return k === "x" ? ((v - s.min) / (s.max - s.min)) * W : (1 - (v - s.min) / (s.max - s.min)) * 300;
    },
  };
  u._qbBeat = { raf: 0, anim: null, xs0: XS[0], n: 5, tracks: { up: upT, dl: dlT } };
  u._qbBeat.anim = { dx0: 0, needsShift: false, needsTail: false, n: 5,
    tl: { beat: 1000, impactMs: 120, shiftMs: 600, convergeMs: 480, animEndMs: 600, tailMs: 0 },
    yMax: YMAX, clock: 300, lastT: 0, lastDx: null, phase: "impact",
    fx: { lead: "up", lv: 3, gapScale: 1, rMax: 29, cap: 32, alloc: { up: 16, dl: 16, merge: 0 },
      specs: { up: [], dl: [] }, slices: SLICES, comb: COMB, tail: ["up", "dl"],
      act: { up: true, dl: true }, pxPerT: PX_PER_T, dx0: 0, beatMs: 1000, burstMs: 120 } };
  u.ctx = mkCtx();
  return u;
}
const scan = (u) => methods._qbDrawFxScan.call(methods, u, TK);
const scanAt = (u, t) => { u._qbBeat.anim.clock = t; u.ctx = mkCtx(); scan(u); return u.ctx; };
const drawFx = (u, t, cfg) => {
  const saved = global.window.AQB_FX_CFG;
  if (cfg) global.window.AQB_FX_CFG = cfg;
  u._qbBeat.anim.clock = t;
  u.ctx = mkCtx();
  methods._qbDrawFx.call(methods, u, TK);
  global.window.AQB_FX_CFG = saved;
  return u.ctx;
};
/* 回声落笔 = 竖笔 x < 判定线-2(色散在 x0-1.6 属束体, 不混入); d = R + 0.5 - echo.x(亚像素对齐) */
const echoStrokes = (ctx) => ctx.strokes.filter((s) => s.x < R - 2);
const echoD = (ctx) => R + 0.5 - echoStrokes(ctx)[0].x;
// —— S1. 束体指令计数(I9-R5/R6 电池级证据): 逐帧 <=23, 分窗恰值 ——
{
  let cap = 0;
  const at = {};
  for (let t = 0; t <= 990; t += 30) {
    const n = instr(scanAt(mkU(STILL_UP, STILL_DL), t));
    cap = Math.max(cap, n);
    at[t] = n;
  }
  ok("S1 束体逐帧指令 <=23(6 晕+1 核+2 色散+5 彗尾+<=7 梳齿+2 回声 = 23 上限, I9-R5)", cap <= 23);
  ok("S1 Lv.3 回声窗(180,450ms)+色散窗(<500ms)双开恰 23(预算全用不虚设); 180ms 起拍点回声尚未起(q=0)恰 21",
    at[210] === 23 && at[300] === 23 && at[420] === 23 && at[180] === 21);
  {
    const c1 = scanAt(mkU(STILL_UP, STILL_DL), 300);
    ok("S1 束体 clip 实参记账(评审 major): 自含一次 clip 且 = [绘图区左缘, 画布右缘] 宽矩形(宽 840 >= 绘图区 800 > 0, 高 300 > 0 —— 放宽到判定线右侧留白, 非 no-op)",
      c1.clips.length === 1 && JSON.stringify(c1.clips[0]) === JSON.stringify([60, 10, 840, 300]));
  }
  ok("S1 回声窗止(450ms, d=span)恰 21(几何硬停少 2 笔) / 色散窗止(500ms)恰 19",
    at[450] === 21 && at[480] === 21 && at[510] === 19 && at[540] === 19);
  ok("S1 束 fade 窗 0.7xbeat(B2 模板保真二轮, I9 逐元素窗改判): 550-690ms 束体仍画"
    + "(色散/回声均已止 -> 恰 19), 700ms(0.7xbeat)起零绘制",
    at[570] === 19 && at[600] === 19 && at[690] === 19 && at[720] === 0 && at[990] === 0);
}
// —— S9. 六层晕宽度恒 hw[0](A2 回退: 束宽度感分级退役 —— 模板无宽度感系数; T5 色相联动保留):
//         Lv.3 grade 开也不再乘 1.1 系数, 宽度感分级回潮即红 ——
{
  const ctx = scanAt(mkU(STILL_UP, STILL_DL), 300);
  const haloW = ctx.strokes.slice(0, 6).map((s) => s.w);
  ok("S9 六层晕宽度恒 hw[0](34/24/16/10/5/2.5 递进 —— Lv.3 grade 开不乘系数)",
    JSON.stringify(haloW) === JSON.stringify([34, 24, 16, 10, 5, 2.5]));
}
{
  const calm = mkU(STILL_UP, STILL_DL);
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { palette: "calm" });
  const c1 = scanAt(calm, 300);
  global.window.AQB_FX_CFG = CFG_NO_SCAN;
  const c2 = scanAt(calm, 300);
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { impact: 0 });
  const c3 = scanAt(calm, 300);
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { on: false });
  const c4 = scanAt(calm, 300);
  global.window.AQB_FX_CFG = CFG;
  ok("S1 门面: palette=calm / layers.scan=false / impact=0 / cfg.on=false 各自零束体绘制",
    instr(c1) === 0 && instr(c2) === 0 && instr(c3) === 0 && instr(c4) === 0);
}
// —— S2. 相位 A 行程(1.2 格 / 0.12beat, 与冲击窗同长) ——
{
  const xs = [];
  for (let t = 0; t <= 130; t += 10) {
    const ctx = scanAt(mkU(STILL_UP, STILL_DL), t);
    const core = ctx.strokes.find((s) => s.w === 1 && !s.stops && s.alpha === 1
      && s.style.indexOf("242,255,255") >= 0);
    xs.push([t, core ? core.x : NaN]);
  }
  ok("S2 t=0 硬核在判定线右 1.2 格(R+0.5+cellPx x 1.2 = 1100.5)", Math.abs(xs[0][1] - 1100.5) <= 1e-9);
  ok("S2 相位 A 内 x0 单调收敛(easeOut)且 0.12beat(120ms 冲击窗)内抵达判定线",
    xs.every(([t, x], i) => i === 0 || (t > 120 ? x === R + 0.5 : x < xs[i - 1][1]))
    && Math.abs(xs[xs.length - 1][1] - (R + 0.5)) <= 1e-9 && Math.abs(xs[12][1] - (R + 0.5)) <= 1e-9);
}
// —— S3. 亮束不横穿数据: 除回声外竖笔 x >= 判定线, 回声 x >= 判定线-200(I9-R7 探针) ——
{
  let minX = Infinity;
  let echoMin = Infinity;
  for (let t = 0; t <= 540; t += 30) {
    const ctx = scanAt(mkU(STILL_UP, STILL_DL), t);
    for (const s of ctx.strokes) {
      minX = Math.min(minX, s.x);
      if (s.x < R - 2) echoMin = Math.min(echoMin, s.x);
    }
    for (const r of ctx.fillRects) minX = Math.min(minX, r[0]);
  }
  ok("S3 全部束体落笔 x >= 判定线-200(亮束止于判定线, 不横穿数据 —— I9-R7 探针)", minX >= R - 200 - 1e-9);
  ok("S3 回声落笔 x >= 判定线-span(176 < 200)", echoMin >= R - 176 - 1e-9);
  // —— 墨量可见防回潮(评审 blocker): 抵达后(t >= 0.12beat, x0 = 判定线)束体每笔落笔区间
  //    [x-w/2, x+w/2](fillRect 取 [x, x+len])必须与束体 clip [L, 画布右缘] 求交 > 0 ——
  //    「按死指令计满却零墨」的 clip 失明回潮即红 ——
  {
    const arr = scanAt(mkU(STILL_UP, STILL_DL), 300);
    const hit = (x0, x1) => x0 < 900 && x1 > 60;
    const vis = arr.strokes.filter((s) => hit(s.x - s.w / 2, s.x + s.w / 2)).length
      + arr.fillRects.filter((r) => hit(r[0], r[0] + r[2])).length;
    const visComb = arr.fillRects.filter((r) => hit(r[0], r[0] + r[2])).length;
    const visCore = arr.strokes.some((s) => s.w === 1 && !s.stops
      && s.style.indexOf("242,255,255") >= 0 && hit(s.x - 0.5, s.x + 0.5));
    const visDispR = arr.strokes.some((s) => s.w === 1 && !s.stops
      && s.style.indexOf("255,77,157") >= 0 && hit(s.x - 0.5, s.x + 0.5));
    const visComet = arr.strokes.filter((s) => s.x >= R + 2 && s.x < R + 20 && s.w < 1.3 && s.w > 0.2).length;
    ok("S3 抵达帧(x0=判定线)23 笔全部墨量可见(落笔区间 x clip 求交 > 0) —— 硬核/右色散/彗尾/梳齿逐类在位",
      vis === 23 && visComb === 7 && visCore && visDispR && visComet === 5);
    const early = scanAt(mkU(STILL_UP, STILL_DL), 30);
    const earlyVis = early.strokes.filter((s) => hit(s.x - s.w / 2, s.x + s.w / 2)).length
      + early.fillRects.filter((r) => hit(r[0], r[0] + r[2])).length;
    const midVis = (() => {
      const c = scanAt(mkU(STILL_UP, STILL_DL), 90);
      return c.strokes.filter((s) => hit(s.x - s.w / 2, s.x + s.w / 2)).length
        + c.fillRects.filter((r) => hit(r[0], r[0] + r[2])).length;
    })();
    ok("S3 相位 A 滑入: 起步在留白外零墨(1.2 格行程 240px > 留白 40px, 计划相位 A 语义) -> 入画布帧当帧指令全可见(21/21) -> 抵达后 23/23",
      earlyVis === 0 && midVis === 21 && vis === 23);
  }
}
// —— S4. 回声: alpha <=0.20 + d=span 该帧零回声指令而束体仍在 + echoSpan 各档 ——
{
  const ctx = scanAt(mkU(STILL_UP, STILL_DL), 300);
  const echo = echoStrokes(ctx);
  ok("S4 回声恰 2 笔(1px 包络核 + 9px 淡晕), 位置 = 判定线 - span x q(匀速)",
    echo.length === 2
    && Math.abs(echoD(ctx) - 176 * (300 / 1000 - 0.18) / 0.27) <= 1e-9);
  ok("S4 回声 alpha: 核 = 渐变 stop 峰值 0.2xfallxa0(I9 修订: 1px 包络核仍 <=0.20 不变), "
    + "晕 = 0.34xfall(B4 模板保真二轮 —— 模板 demo:1246 同式, 旧 0.20 晕上限对 9px 晕退役; "
    + "晕随 fall 同步收, d=span 仍零笔)", (() => {
    const core = echo.find((s) => s.w === 1);
    const halo = echo.find((s) => s.w === 9);
    if (!core || !halo || !core.stops) return false;
    const peak = Math.max(...core.stops.map(([, c]) => {
      const m = /rgba\([^,]+,[^,]+,[^,]+,([0-9.]+)\)/.exec(c);
      return m ? parseFloat(m[1]) : 0;
    }));
    const fall = Math.pow(1 - echoD(ctx) / 176, 0.85);
    return peak <= 0.2001 && Math.abs(halo.alpha - 0.34 * fall) <= 1e-9;
  })());
  const hard = scanAt(mkU(STILL_UP, STILL_DL), 450);
  ok("S4 d=span(450ms): 该帧零回声指令(x<判定线-2)而束体仍在(21 笔 = 竖笔 14 + 梳齿 7 —— I9-R7 探针)",
    echoStrokes(hard).length === 0 && hard.strokes.length + hard.fillRects.length === 21);
  const d200 = mkU(STILL_UP, STILL_DL);
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { echoSpan: "200" });
  scan(d200);
  const d100 = mkU(STILL_UP, STILL_DL);
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { echoSpan: "100" });
  scan(d100);
  const dfull = mkU(STILL_UP, STILL_DL);
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { echoSpan: "full" });
  scan(dfull);
  global.window.AQB_FX_CFG = CFG;
  ok("S4 echoSpan 200 -> d=88.9 / 100 -> d=44.4 / full 整幅 s=W(d=800xq —— A2 回退恢复整幅对照档)",
    Math.abs(echoD(d200.ctx) - 200 * (300 / 1000 - 0.18) / 0.27) <= 1e-9
    && Math.abs(echoD(d100.ctx) - 100 * (300 / 1000 - 0.18) / 0.27) <= 1e-9
    && Math.abs(echoD(dfull.ctx) - 800 * (300 / 1000 - 0.18) / 0.27) <= 1e-9);
}
// —— S5. 梳齿冻结(同拍重绘几何逐像素恒同)+ 横向细线条合计 ——
{
  const a = scanAt(mkU(STILL_UP, STILL_DL), 300).fillRects;
  const b = scanAt(mkU(STILL_UP, STILL_DL), 440).fillRects;
  const geom = (rs) => JSON.stringify(rs.map((r) => r.slice(0, 4)));
  ok("S5 梳齿 7 条 1px 级 fillRect(x>=判定线域, y 在绘图区 [T+2, B-3] 内 —— 评审 minor5 钳边), 同拍重绘几何逐像素冻结(只判定帧重算 —— R6; alpha 随束衰减不算几何)",
    a.length === 7 && b.length === 7 && geom(a) === geom(b)
    && a.every((r) => r[3] === 1) && a.every((r) => r[0] >= R)
    && a.every((r) => r[1] >= 12 && r[1] <= 307));
  ok("S5 横向细线条合计 = 切片 5 + 梳齿 7 = 12 <= 12(I9-R6)", SLICES.length + COMB.length === 12);
}
// —— S6. T2 光带(两轨各自 + 零长不落笔 + bandHalo 辉光预算; 光带计数用 scan=false 档隔离束体渐变笔) ——
{
  const ctx = drawFx(mkU(LIVE_UP_M, LIVE_DL_M), 300, CFG_NO_SCAN);
  const gradStrokes = ctx.strokes.filter((s) => s.stops);
  ok("S6 layers.band: 双轨各一道渐变 stroke 于末点 x(读数过渡两轨都必须画 —— L1 aside)",
    gradStrokes.length === 2 && gradStrokes.every((s) => Math.abs(s.x - R) <= 1e-9 && s.w === 4));
  const stopsUp = gradStrokes[0].stops;
  ok("S6 光带渐变底透明顶峰值(轨道语义色 #8B93F8)", stopsUp[0][1] === "rgba(139,147,248,0.000)"
    && stopsUp[1][1].indexOf("139,147,248") >= 0
    && parseFloat(/,([0-9.]+)\)/.exec(stopsUp[1][1])[1]) > 0.1);
  ok("S6 光带渐变构造坐标 = (0, yOf(prev), 0, yOf(shown)) 逐轨(评审 minor3: 爬升方向变异静默反转即红)",
    JSON.stringify(gradStrokes[0].gcoords) === JSON.stringify([0, yOfT(10), 0, yOfT(20)])
    && JSON.stringify(gradStrokes[1].gcoords) === JSON.stringify([0, yOfT(55), 0, yOfT(58)]));
  const full = drawFx(mkU(LIVE_UP_M, LIVE_DL_M), 300);
  ok("S6 同帧 blur 描边 <=5(I9 辉光预算修订: 环外圈 <=2 + bandHalo 1 + 曲线辉光 2 预留 S3 落地"
    + " —— S2 实测 3, 断言按新口径 <=5 写), 非零 blur 赋值点 <=2, 帧末清零",
    full.strokesWhileBlur <= 5 && full.blurSets.filter((v) => v > 0).length === 2
    && full.shadowBlur === 0);
  const halo = full.strokes.filter((s) => s.blur > 0 && s.w === 4);
  ok("S6 bandHalo 仅 lead 轨一道(白名单 bandHalo; 双轨都画即超 <=3 预算)",
    halo.length === 1 && halo[0].style === "#FF6BD6");
  const none = drawFx(mkU(STILL_UP, STILL_DL), 300, CFG_NO_SCAN);
  ok("S6 shown=prev(impact 窗)光带零长不落笔(零渐变笔)", none.strokes.filter((s) => s.stops).length === 0);
  const off = mkU(LIVE_UP_M, LIVE_DL_M);
  const offCtx = drawFx(off, 300, Object.assign({}, CFG, {
    layers: Object.assign({}, CFG.layers, { band: false, scan: false }) }));
  ok("S6 layers.band=false: 零光带落笔(层开关逐帧读 AQB_FX_CFG)",
    offCtx.strokes.filter((s) => s.stops && s.w === 4).length === 0);
}
// —— S6b. 束包络接线(评审 minor6): env 渐变峰位 p = (yOf(shown)-T)/H —— 错用 prev / 缺口轨不退让变异即红;
//    渐变构造坐标 = (0, T, 0, T+H)(评审 minor3) ——
{
  const envOf = (u) => {
    const c = scanAt(u, 300);
    return c.strokes[0];
  };
  // 双峰分立: LIVE shown 20/58 -> p = (yOfT(20)-10)/300 与 (yOfT(58)-10)/300, 差 > 0.08
  const live = envOf(mkU(LIVE_UP_M, LIVE_DL_M));
  const pUp = (yOfT(20) - 10) / 300;
  const pDl = (yOfT(58) - 10) / 300;
  ok("S6b env 双峰分立: 构造坐标 (0,T,0,T+H) + 升序 stop 峰位 = 两轨末点 shown 的归一化 y(非 prev —— 接线变异即红)",
    JSON.stringify(live.gcoords) === JSON.stringify([0, 10, 0, 310])
    && Math.abs(live.stops[1][0] - Math.min(pUp, pDl)) <= 1e-9
    && Math.abs(live.stops[2][0] - Math.max(pUp, pDl)) <= 1e-9
    && live.stops[1][1].indexOf("255,107,214") >= 0 && live.stops[0][0] === 0 && live.stops[3][0] === 1);
  // 贴近合并: shown 30/33 -> 两峰差 0.0476 < 0.08 -> 单峰 = 中点
  const CLOSE_UP = { prev: 28, target: 32, shown: 30, delta: 2, level: 3, live: true };
  const CLOSE_DL = { prev: 31, target: 35, shown: 33, delta: 0.09, level: 2, live: true };
  const close = envOf(mkU(CLOSE_UP, CLOSE_DL));
  const pMid = ((yOfT(30) - 10) / 300 + (yOfT(33) - 10) / 300) / 2;
  ok("S6b env 贴近合并: 两峰差 < 0.08 -> 单峰 p = 两轨末点 y 中点",
    close.stops.length === 3 && Math.abs(close.stops[1][0] - pMid) <= 1e-9
    && close.stops[1][1].indexOf("255,107,214") >= 0);
  // 缺口轨退让: dl 缺口 -> 两源同退 lead 末点 y -> 单峰 = lead shown 的 p(缺口轨 shown=null 直算得底边 p=1 即红)
  const gap = envOf(mkU(LIVE_UP_M, { prev: null, target: null, shown: null, delta: 0, level: 0, live: false }));
  ok("S6b env 缺口轨退 lead 末点 y: 单峰 p = (yOf(lead.shown)-T)/H(假底边峰 p=1 即红 —— I10/D4)",
    gap.stops.length === 3 && Math.abs(gap.stops[1][0] - (yOfT(20) - 10) / 300) <= 1e-9
    && Math.abs(gap.stops[1][0] - 1) > 0.1);
  // 回声同包络: 渐变构造坐标同 (0, T, 0, T+H)
  const echoEnv = (() => {
    const c = scanAt(mkU(LIVE_UP_M, LIVE_DL_M), 300);
    return c.strokes.find((s) => s.x < R - 2 && s.w === 1 && s.stops);
  })();
  ok("S6b 回声渐变构造坐标 = (0,T,0,T+H)(按曲线包络着色 —— 评审 minor3)",
    echoEnv && JSON.stringify(echoEnv.gcoords) === JSON.stringify([0, 10, 0, 310]));
}
// —— S7. R6 切片绘制域(C2 门 glitch || lv>=2 / 厚 1.5(Lv.3 2.0; fixed 3) / 独立窗 0.25×beat
//          / 右缘域)+ 束体+切片合计 <=28 + 微震让位。观测帧 t=210: 切片窗(<250ms)与束体回声
//          窗(180-450ms)双开 -> 切片 5 + 束体 23 = 28 恰满(冲击闪光 +1 stroke 仅 impact 窗
//          t<120, 不在本帧, 不入本合计 —— I9 装饰指令修订注记) ——
{
  const ctx = drawFx(mkU(LIVE_UP_M, LIVE_DL_M), 210, Object.assign({}, CFG, { palette: "glitch" }));
  const sl = ctx.fillRects.filter((r) => r[0] < R);
  ok("S7 C2 切片: t=210(0.25xbeat 窗内)5 条 2px 级(Lv.3 厚 2.0; fixed 档 3), x<判定线右缘域, len 10-80, 右端 <=判定线",
    sl.length === 5 && sl.every((r) => r[3] === 2)
    && sl.every((r) => r[0] + r[2] <= R + 1e-9 && r[2] >= 10 && r[2] <= 80));
  ok("S7 切片色池以故障色为主(45/35/20 -> 池序 Lv 色/品红/lead 语义色 #8B93F8)",
    sl.every((r) => ["#FF6BD6", "#FF4D9D", "#8B93F8"].indexOf(r[4]) >= 0)
    && sl.filter((r) => r[4] === "#FF6BD6").length >= 1);
  ok("S7 束体+切片合计 5+23=28 <=28(I9-R6; 切片窗 0.25xbeat 独立 q —— t>=250 切片先于束体退场)",
    sl.length + 23 <= 28);
  methods._drawerAnimRaf = 7;
  const paused = drawFx(mkU(LIVE_UP_M, LIVE_DL_M), 210, Object.assign({}, CFG, { palette: "glitch" }));
  methods._drawerAnimRaf = 0;
  const resumed = drawFx(mkU(LIVE_UP_M, LIVE_DL_M), 210, Object.assign({}, CFG, { palette: "glitch" }));
  ok("S7 抽屉入场 rAF 在途(_drawerAnimRaf 非零): 切片与微震暂停(零切片落笔), 归零恢复 —— §09 让位",
    paused.fillRects.filter((r) => r[0] < R).length === 0 && paused.fillRects.filter((r) => r[0] >= R).length === 7
    && resumed.fillRects.filter((r) => r[0] < R).length === 5);
  // 窗界外采样(#4): t=300 >= 0.25xbeat(250ms)切片窗已尽而束体仍在 —— 切片窗回退 0.55/0.7 即红。
  // 束体计数走 scan 单域(scanAt): t=300 回声+色散双开 = 16 笔 stroke + 7 梳齿 = 23(修复单「束体 19」
  // 系 510/540ms 档(色散+回声均止)的恰值, t=300 实为 23 —— 以现场恰值为准)。
  const late = drawFx(mkU(LIVE_UP_M, LIVE_DL_M), 300, Object.assign({}, CFG, { palette: "glitch" }));
  ok("S7 切片窗 0.25xbeat 窗界外(t=300>=250): 切片 0 条且束体全预算仍在(scan 单域恰 23)—— 窗回退即红",
    late.fillRects.filter((r) => r[0] < R).length === 0
    && (() => { const c = scanAt(mkU(LIVE_UP_M, LIVE_DL_M), 300); return c.strokes.length + c.fillRects.length; })() === 23);
}
// —— S8. T5 grade=false: 全域(描边/填充/渐变 stop/阴影色)无 Lv.3 色, 恒 Lv.1 ——
{
  const lv3 = "#FF6BD6";
  const ctx = drawFx(mkU(LIVE_UP_M, LIVE_DL_M), 300);
  ok("S8 grade 开: Lv.3 色在位(对照)", ctx.strokes.some((s) => s.style === lv3)
    && ctx.strokes.some((s) => s.blur > 0 && s.style === lv3));
  const off = mkU(LIVE_UP_M, LIVE_DL_M);
  const offCtx = drawFx(off, 300, Object.assign({}, CFG, {
    layers: Object.assign({}, CFG.layers, { grade: false }) }));
  const bad = []
    .concat(offCtx.strokes.filter((s) => s.style === lv3))
    .concat(offCtx.fillRects.filter((r) => r[4] === lv3))
    .concat(offCtx.fillTexts.filter((f) => f.style === lv3))
    .concat(offCtx.strokes.filter((s) => s.stops && s.stops.some(([, c]) => c.indexOf(lv3) >= 0)));
  ok("S8 grade 关: 描边/填充/渐变 stop 全域无 Lv.3 色(bandHalo/徽标/束包络/切片池恒 Lv.1 —— T5 收口)",
    bad.length === 0 && offCtx.fillTexts.some((f) => f.style === "#7AD9FF"));
}
// —— S10. 判定帧全高冲击闪光(C4 模板保真二轮): t < impactMs 判定线全高 lw2 stroke,
//          alpha 0.75x(1-t/impactMs)ximpact 线性回落; 不挂 neon 门、calm 档亦显、色走 Lv 表
//          (D7/I11 例外注记); I9 装饰指令白名单: +1 stroke 仅 impact 窗内(束 <=23/束+切片
//          <=28/横线 <=12 原样不抬) —— 闪光记录面 = lw2 + rgba Lv 色(短亮段直色 #FF6BD6 不
//          混入; 本 ctx fill 不清 ops, 闪光 x 记录面被小菱形顶点污染, 全高几何(x=判定线-0.5,
//          T->T+H)由视觉引擎电池 G13 ops[16..27] 逐点钉死 —— ops[16..17] 短亮段/[18..21] C10 小
//          菱形/[22..25] 判定线小菱形(P4)/[26..27] 闪光) ——
{
  const flashOf = (t, over) => {
    const c = drawFx(mkU(LIVE_UP_M, LIVE_DL_M), t,
      Object.assign({}, CFG, { layers: Object.assign({}, CFG.layers, { scan: false }) }, over || {}));
    return c.strokes.filter((s) => s.w === 2 && String(s.style).indexOf("255,107,214") >= 0);
  };
  const f60 = flashOf(60);
  const alphaOf = (s) => {
    const m = /,([0-9.]+)\)$/.exec(String(s.style));
    return m ? parseFloat(m[1]) : NaN;
  };
  ok("S10 impact 窗内(t=60<120): 冲击闪光恰 1 笔, alpha = 0.75x(1-0.5)x0.7 = 0.2625(线性回落)",
    f60.length === 1 && Math.abs(alphaOf(f60[0]) - 0.2625) <= 1e-3);
  ok("S10 impact 窗外(t=150>=120): 零闪光笔(窗有界 —— I9 装饰指令白名单仅窗内 +1)",
    flashOf(150).length === 0);
  ok("S10 不挂 neon 门(D7): neon=false 闪光仍在(恰 1 笔)",
    flashOf(60, { neon: false }).length === 1);
  ok("S10 calm 档亦显(D7): palette=calm 闪光仍在(色走 Lv 表 —— 不随配色降档熄灭)",
    flashOf(60, { palette: "calm" }).length === 1);
  ok("S10 impact=0: 零闪光笔(全零 alpha 不落笔, 同束体 a0 门口径)",
    flashOf(60, { impact: 0 }).length === 0);
}
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""


def test_frontend_qb_fx_scan_band_battery():
    """T6 综合表现层 S2-b 电池 + 接缝静态钉(plan 26-11-12-1139 §03 T4/T6 行/R6 节/D17-D19, §02 R5/R6/R7)

    行为面(node 电池, 无 node 静默跳过, 同视觉引擎口径):
    1. R6 确定性伪随机: hash01 同(拍,槽)恒同且恒 [0,1)、分布 45/35/20 ±0.05(plan §04 原型带符号
       >> 版本实测 90% 落 [0,0.5) 色池配比失真 —— 生产改 Math.imul+>>> 雪崩, 分布断言守);
       strat 分层采样恒 [0,1) 且第 i 条只在第 i 层内; tearRnd 三档(fixed=0.5 恒同形对照/
       random 不可复现对照/linked=hash01 默认);
    2. R6 撕裂切片清单: 2/3/5 条按 lead 等级(<=5)、长 10-80 随 Δ、alpha 线性式 (0.10+0.08×lv)×q×impact
       (C2: 0.18/0.26/0.34 同值不同源; q/impact 由绘制侧逐帧乘, 冻结清单不含逐帧因子, 表常量退役)、
       y 在撕裂带 ±(0.08+0.30×min(1,Δ/0.5))×H 内且钳绘图区、右端缩进 0-18(fixed 恒 0 齐平)、
       同参数恒同 / fixed 跨拍同形 / linked 跨拍异形 + 逐条公式紧断言(y = yC + (strat(i,n,
       hash01(bi,slot))-0.5)×2×halfBand, 首末双端对称 —— 评审 minor4: 分层采样/槽位/半带使用
       变异即红; spawn 侧同式紧断言在调度器电池 F9, 半带系数 0.08/0.30 与 /0.5 归一变异即红);
    3. R6 梳齿清单: 3/5/7 条按等级、长 4-24 随 Δ、带内、fixed 等距恒长(strat(c,n,0.5)) +
       y 输出侧钳 [tTop+2, tBot-3](带越出绘图区的夹具断言钳边真实生效 —— 评审 minor5,
       越界齿计入预算却被裁零墨回潮即红);
    4. D19 回声数学: span=clamp(0.22×绘图宽,100,200) 不超绘图宽、full 恢复整幅 s=w(A2 回退,
       模板 demo:1152-1158 对照档口径)、100/150/200 直取; fall=pow(1−d/span,0.85) 且 d≥span 恒 0
       (几何硬停)单调不增; echoQ 0.18-0.45beat 匀速;
    5. 束包络 stops(R5): 双峰分立/贴近 <0.08 合并单峰/钳 [0.02,0.98]/NaN 退 0.5;
    6. T5 联动单点: lvColor grade 关恒 Lv.1、开随等级、非法等级退 Lv.3(束宽度感联动 beamWScale
       已退役 A2 —— 六层晕恒 hw[0], 行为面见绘制面电池 S9); fade 助手;
    7. 绘制面束体指令计数(_qbDrawFxScan 记账 ctx): 逐帧 ≤23、Lv.3 双开窗恰 23/回声窗止 21/
       色散窗止 19/束 fade 窗 0.7×beat(B2 模板保真二轮: 550-690ms 恰 19, 700ms 起零)/calm/
       scan=false/impact=0/on=false 各自 0 + 束体 clip 实参
       记账断言(自含一次 clip 且 = [绘图区左缘, 画布右缘] 宽矩形, 宽 >= 绘图区宽 > 0 ——
       评审 major: rect/clip 记实参, no-op 前提下的计数/落笔断言是盲区);
    8. 相位 A 行程: t=0 硬核在判定线右 1.2 格(cellPx×1.2)、easeOut 单调收敛、0.12beat 内抵达;
    9. 亮束止于判定线: 全部落笔 x ≥ 判定线−200、回声 x ≥ 判定线−span + **墨量可见防回潮**
       (评审 blocker: 束体 clip 放宽到画布右缘后, 抵达帧 23 笔落笔区间与 clip 求交全 > 0,
       硬核/右色散/彗尾/梳齿逐类在位; 相位 A 起步在留白外零墨 -> 入画布帧当帧全可见 ——
       按死指令计满却零渲染回潮即红);
    10. 回声: 恰 2 笔、位置 = 判定线 − span×q、1px 核 alpha ≤0.20 不变 + 9px 晕 0.34×fall(B4
        模板保真二轮, 旧 0.20 晕上限退役 —— I9 修订表)、d=span 帧零回声指令而束体仍在、
        echoSpan 各档(200/100 直取, full 整幅 s=W —— A2 回退);
    11. 梳齿冻结(同拍重绘几何逐像素恒同, y 在绘图区内)+ 横向细线条合计 12;
    12. T2 光带: 双轨各一道渐变 stroke 于末点 x、底透明顶峰值、shown=prev 零长不落笔、
        band=false 零落笔、bandHalo 仅 lead 一道(同帧 blur stroke = 环外圈 2 + 光带 1 = 3
        ≤ 5 —— I9 辉光预算修订 ≤5, 曲线辉光 2 预留 S3, S2 实测 3; 非零赋值点 ≤2、帧末清零)
        + 渐变构造坐标逐轨断言
        (0, yOf(prev), 0, yOf(shown) —— 评审 minor3: 坐标丢失会让爬升方向变异静默反转);
    13. 切片绘制域(C2 模板保真二轮 + 评审修复 calm 排除): 门 非 calm 且 (glitch || lv>=2)
        (模板 demo:1086 isCalm() 早退同口径)、t=210(0.25×beat 独立窗与回声窗双开)
        5 条 2px 级(Lv.3 厚 2.0; fixed 档 3)x<判定线、色池故障色为主、束体+切片 28、
        _drawerAnimRaf 在途切片暂停归零恢复(§09 微震让位)、窗界外采样(t=300 切片 0 条而束体
        恰 23 —— 窗回退 0.55/0.7 即红);
    14. T5 grade=false 全域(描边/填充/渐变 stop/阴影)无 Lv.3 色;
    15. 冲击闪光白名单(S10, C4/D7/I11 例外注记): t<impactMs 判定线全高 lw2 恰 1 笔 alpha
        0.75×(1−t/impactMs)×impact 线性回落/窗外零笔/neon=false 仍在/calm 档亦显/impact=0
        零笔 —— I9 装饰指令修订注记 +1 stroke 仅 impact 窗内(束 ≤23/束+切片 ≤28/横线 ≤12
        原样不抬), 几何面(x=判定线−0.5 全高)由视觉引擎电池 G13 ops 钉;
    16. 束包络接线(评审 minor6): env 渐变峰位 p = (yOf(shown)-T)/H —— 双峰分立/贴近合并单峰/
        缺口轨退 lead 末点 y(错用 prev/缺口不退让变异即红); env 与回声渐变构造坐标
        (0,T,0,T+H)(评审 minor3)。
    接缝面(静态钉):
    a. 层开关接线点: cfg.layers.band/scan/grade 字面量在各自绘制域 + _qbDrawFx 内调用
       _qbDrawFxScan 行在位且在 _qbDrawFx 自身 restore 之后(嵌套 clip 只收不放 —— 评审
       blocker 的 clip 放宽前提)+ 束体域自含 ctx.scale(px,px) 与 clip=画布右缘
       (u.ctx.canvas + Math.max(W, canvasW-L))字面量;
    b. 束体绘制域(_qbDrawFxScan)剥注释后 fillRect 恰 1 处且为梳齿 1px 级(零整块铺底 —— I9-R6),
       T2 光带块零 fillRect;
    c. I3 反向钉扩 scan 域(零 destroy/new uPlot/零 loading);
    d. 切片微震让位门(!this._drawerAnimRaf 在切片条件内);
    e. _qbFxLvColor(fx.lv, cfg.layers.grade === true) 恰 3 处(fx/锚/束);
    f. 束体常量行逐字(六层晕表/强度 0.78/条数表/回声八常量含 _QB_FX_ECHO_HALO_ALPHA = 0.34
       —— B4 模板保真二轮/T2 三常量; 束宽度感表与切片 alpha 表
       退役 —— A2/C2, 缺残留断言)。
    变异自证(S2-b 评审修复轮, 10 发全 KILLED): M1 宽clip->绘图区clip/M2 clip no-op(桩)/
    M3a band渐变坐标反转/M3b env渐变坐标漂移/M4a 半带系数0.30->0.20/M4b 0.08->0.05/
    M4c 归一分母0.5->1/M5 梳齿钳边移除(纯函数带越界夹具)/M6a env错用prev/
    M6b 缺口轨不退让 —— 逐发由对应新断言判红。
    既有电池口径保持: 束体+切片 ≤28 由 S7 分域计数合成, 横向 ≤12 由 S5 清单长度合成。"""
    shared = os.path.join(STATIC_ROOT, "shared")
    js = open(os.path.join(shared, "qb_traffic_chart.js"), encoding="utf-8").read()
    # —— a. 层开关接线点(逐帧读 AQB_FX_CFG 的三个新开关 + 扫描束调用行与宽 clip 域) ——
    fxb = re.search(r"_qbDrawFx\(u, tk\) \{\n(.*?)\n    \},", js, re.S)
    assert fxb, "缺 _qbDrawFx(drawAxes 装饰段)"
    scb = re.search(r"_qbDrawFxScan\(u, tk\) \{\n(.*?)\n    \},", js, re.S)
    assert scb, "缺 _qbDrawFxScan(T4 扫描束绘制单点)"
    assert "this._qbDrawFxScan(u, tk);" in fxb.group(1), \
        "_qbDrawFx 内必须调用 _qbDrawFxScan(束体挂 drawAxes 段 = 网格后系列前, I6 层序)"
    fxb_body = fxb.group(1)
    assert fxb_body.rfind("ctx.restore();") < fxb_body.find("this._qbDrawFxScan(u, tk);"), \
        "束体调用必须在 _qbDrawFx 自身 restore 之后(评审 blocker: 嵌套 clip 只收不放, 束体 clip 放宽到画布右缘必须在绘图区 clip 之外)"
    scb_code_raw = scb.group(1)
    assert "ctx.scale(px, px);" in scb_code_raw, \
        "束体绘制域必须自含 save+scale(CSS px 坐标系 —— 调用点已 restore, 不再共享调用方变换)"
    assert "u.ctx.canvas" in scb_code_raw and "Math.max(W, canvasW - L)" in scb_code_raw, \
        "束体 clip 必须放宽到画布右缘(canvas.width/px, 下限绘图区宽)—— 判定线右侧留白是相位 A 滑入与右向结构的可见域(评审 blocker)"
    assert "cfg.layers.band === true" in fxb_body, \
        "T2 光带缺 cfg.layers.band 逐帧门(层开关拍内改参下一帧生效 —— §05.3)"
    assert "cfg.layers.scan !== true" in scb_code_raw, \
        "T4 扫描束缺 cfg.layers.scan 逐帧门(层开关拍内改参下一帧生效 —— §05.3)"
    assert "cfg.layers.grade === true" in fxb_body and "cfg.layers.grade === true" in scb_code_raw, \
        "T5 分级联动: fx 与束体绘制域必须逐帧读 cfg.layers.grade(grade 关恒 Lv.1 色)"
    # —— b. 束体绘制域零整块铺底(fillRect 恰 1 处 = 梳齿 1px 级; T2 光带块零 fillRect) ——
    scb_code = re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", scb.group(1), flags=re.S))
    assert scb_code.count("fillRect") == 1 and re.search(r"fillRect\([^;]*, 1\);", scb_code), \
        "束体绘制域 fillRect 必须 = 梳齿 1px 级横条恰一处(整块铺底回潮即红 —— I9-R6/R4)"
    band_blk = re.search(r"if \(cfg\.layers\.band === true\) \{\n(.*?)\n      \}", js, re.S)
    assert band_blk, "缺 T2 光带块(cfg.layers.band 分支)"
    assert "fillRect" not in band_blk.group(1), "T2 光带块不得有 fillRect(渐变描边, 零铺底)"
    # —— c. I3 反向钉: scan 域零销毁重建/零 loading ——
    assert "new uPlot" not in scb.group(1) and "destroy(" not in scb.group(1) and "loading" not in scb.group(1), \
        "束体绘制域不得 destroy/new uPlot/触碰 loading(I3 不闪; 装饰帧只经调度器提交)"
    # —— d. 切片微震让位门(§09: 抽屉入场 rAF 追赶循环在途时切片与 ±3px 微震暂停) ——
    assert "!this._drawerAnimRaf" in fxb.group(1), \
        "切片绘制条件缺 !this._drawerAnimRaf 让位门(抽屉入场逐帧改 dock 高会经 RO->setSize 连锁重画)"
    # —— e. T5 联动色相单点恰 3 处(fx 装饰段/锚段/束体) ——
    assert js.count("_qbFxLvColor(fx.lv, cfg.layers.grade === true)") == 3, \
        "Lv 色解析单点 _qbFxLvColor(fx.lv, grade) 必须恰 3 处(fx/锚/束), 内联 Lv 色表取值回潮即双写漂移"
    assert "_QB_FX_LV_COLORS[fx.lv] ||" not in js, \
        "fx 绘制域不得再内联取 Lv 色(全部走 _qbFxLvColor 单点 —— grade 关恒 Lv.1 的收口面)"
    # —— f. 束体常量行逐字(单点漂移即红) ——
    assert "const _QB_FX_BEAM_HALO = [[34, 0.035], [24, 0.05], [16, 0.08], [10, 0.13], [5, 0.22], [2.5, 0.38]];" in js, \
        "缺/漂移 T4 六层晕宽度表(R5: 宽到窄递进, 低 alpha 叠层逼近高斯)"
    assert "const _QB_FX_BEAM_INTENSITY = 0.78;" in js, "缺/漂移 T6 束强度系数 0.78"
    assert "const _QB_FX_TEAR_COUNT = { 1: 2, 2: 3, 3: 5 };" in js, "缺/漂移 R6 切片条数表"
    assert "const _QB_FX_COMB_COUNT = { 1: 3, 2: 5, 3: 7 };" in js, "缺/漂移 R6 梳齿条数表"
    for line in (
        "const _QB_FX_ECHO_SPAN_RATIO = 0.22;",
        "const _QB_FX_ECHO_SPAN_MIN = 100;",
        "const _QB_FX_ECHO_SPAN_MAX = 200;",
        "const _QB_FX_ECHO_PHASE_LO = 0.18;",
        "const _QB_FX_ECHO_PHASE_HI = 0.45;",
        "const _QB_FX_ECHO_FADE_POW = 0.85;",
        "const _QB_FX_ECHO_ALPHA_CAP = 0.2;",
        "const _QB_FX_ECHO_HALO_ALPHA = 0.34;",
    ):
        assert line in js, f"缺/漂移 D19 回声常量 {line}"
    assert "const _QB_FX_BAND_ALPHA = 0.7;" in js and "const _QB_FX_BAND_WIDTH = 4;" in js \
        and "const _QB_FX_BAND_HALO_ALPHA = 0.5;" in js, "缺/漂移 T2 光带常量"
    # 束宽度感分级退役(A2 回退 —— 模板无宽度感系数, 六层晕恒 hw[0]; T5 色相联动保留):
    assert "_QB_FX_BEAM_WSCALE" not in js and "_qbFxBeamWScale" not in js, \
        "束宽度感表/联动函数残留(A2 回退: 六层晕恒 hw[0], 宽度感分级退役)"
    # 切片 alpha 表退役(C2 —— 改线性式 0.10+0.08×lv, q/impact 由绘制侧逐帧乘):
    assert "_QB_FX_TEAR_ALPHA" not in js, \
        "切片 alpha 表残留(C2: 改线性式 0.10+0.08xlv, 表常量退役)"
    # —— 行为面 node 电池(纯函数面 + 绘制面各一发) ——
    node = shutil.which("node")
    if not node:
        return
    for probe, tag in (
        (_NODE_QB_FXVIS_SCAN_PROBE, "T6 表现层纯函数"),
        (_NODE_QB_FXVIS_SCAN_DRAW_PROBE, "T6 表现层绘制面"),
    ):
        proc = subprocess.run(
            [node, "-e", _NODE_STDIN_WRAPPER,
             os.path.join(shared, "qb_traffic_chart.js")],
            input=probe,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace"
        )
        assert proc.returncode == 0, f"{tag} node 电池跑挂: {proc.stderr.strip()}"
        report = json.loads(proc.stdout.strip().splitlines()[-1])
        assert report["failed"] == [], \
            f"{tag}电池 {report['ok']}/{report['total']} 过, 失败: {report['failed']}"


# 面板接线 S3 调度器行为 node 电池(plan 26-11-12-1139 §05.4 六条语义 + §05.3 ease/shift 行 +
# D21): 真 mixin 方法 + 桩 uPlot(含 valToPos/bbox 全量, 提交语义同节拍调度器电池) —— 预览一拍
# 六条逐条真跑 + ease 消费(out/linear 形状差/拍内冻结/下一拍生效) + shift=instant 与 shiftRatio
# 下一拍语义 + enabled 面板操作链路 + 状态行镜像。无 node 静默跳过(同 _NODE_QB_TRAFFIC_PROBE 口径)。
_NODE_QB_FXPANEL_SCHED_PROBE = r"""
const fs = require("fs");
global.window = {};
const src = fs.readFileSync(process.argv[1], "utf8");
const { methods, computed, _qbFxCurve, _qbFxLinear, _qbFxEaseOut, _qbFxShown, QB_FX_STORE_KEY } =
  new Function(src + "\nreturn { methods: window.AQB_QB_TRAFFIC.methods, computed: window.AQB_QB_TRAFFIC.computed,"
  + " _qbFxCurve, _qbFxLinear, _qbFxEaseOut, _qbFxShown, QB_FX_STORE_KEY };")();
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
const close = (a, b, eps) => Math.abs(a - b) <= (eps === undefined ? 1e-9 : eps);
let rafId = 0;
const rafMap = new Map();
global.requestAnimationFrame = (cb) => { rafMap.set(++rafId, cb); return rafId; };
global.cancelAnimationFrame = (id) => { rafMap.delete(id); };
let nowMs = 0;
Object.defineProperty(global, "performance", { value: { now: () => nowMs }, configurable: true });
global.document = { hidden: false };
function mkU(xs, up, dl) {
  const u = {
    root: { isConnected: true },
    data: [xs, up, dl],
    scales: { x: { min: xs[0], max: xs[xs.length - 1] }, y: { min: 0, max: 63 } },
    bbox: { left: 60, top: 10, width: 800, height: 300 },
    yCap: 0,
    pending: {},
    setScaleLog: [], setDataCount: 0, redrawCount: 0, destroyed: false,
    setScale(k, r) {
      this.pending[k] = { min: r.min, max: r.max };
      this.setScaleLog.push([k, r.min, r.max]);
    },
    setData(d) {
      this.data = d;
      this.setDataCount++;
      this.pending = { x: { min: d[0][0], max: d[0][d[0].length - 1] } };
      this.commit();
    },
    redraw() {
      this.redrawCount++;
      this.pending.x = { min: this.scales.x.min, max: this.scales.x.max };
      this.commit();
    },
    valToPos(v, k) {
      const s = this.scales[k];
      return k === "x" ? ((v - s.min) / (s.max - s.min)) * 800 : (1 - (v - s.min) / (s.max - s.min)) * 300;
    },
    commit() {
      const px = this.pending.x;
      const py = this.pending.y;
      this.pending = {};
      if (!px) {
        if (py) this.scales.y = { min: py.min, max: py.max };
        return;
      }
      if (py) this.scales.y = { min: py.min, max: py.max };
      this.scales.x = { min: px.min, max: px.max };
    },
    destroy() { this.destroyed = true; },
  };
  return u;
}
function mkBeat(anchor, step, span, upShown, dlShown) {
  return {
    raf: 0, anim: null, anchor, step, span,
    tracks: {
      up: { prev: upShown, target: upShown, shown: upShown, delta: 0, level: 0, live: true },
      dl: { prev: dlShown, target: dlShown, shown: dlShown, delta: 0, level: 0, live: true },
    },
  };
}
const self = Object.assign({}, methods, { _qbPollMs: () => 3000, _qbCharts: {}, qbCurScope: "global",
  fxPreviewing: false, fxBeatAt: 0, fxNow: 0 });
/* 全字段 CFG(与 §05.5 存储形状一致; S3 消费面: ease/shift/shiftRatio/particles/tail/on) */
const CFG = { v: 1, enabled: true, on: true, impact: 0.7, ease: "out", palette: "neon",
  particles: 0.7, neon: true, tail: false, shift: "smooth", shiftRatio: 0.6, dual: "both",
  tear: "linked", echoSpan: "auto", layers: { band: true, particles: true, scan: true, grade: true } };
global.window.AQB_FX_CFG = CFG;
const XS1 = [1030, 1060, 1090, 1120, 1150];
const pump = () => {
  const fns = [...rafMap.values()];
  rafMap.clear();
  fns.forEach((f) => f());
  const cu = self._qbCharts.global;
  if (cu && cu.commit) cu.commit();
};
const drain = () => { let g = 0; while (rafMap.size && g++ < 200) { nowMs += 50; pump(); } return g; };
// —— A. ease 曲线选择单点(§05.3 ease 行; 数值插值单次施加, L0/装饰不随 ease 变) ——
ok("A _qbFxCurve: out -> easeOut / linear -> _qbFxLinear / 未知回落 out",
  _qbFxCurve("out") === _qbFxEaseOut && _qbFxCurve("linear") === _qbFxLinear && _qbFxCurve("bogus") === _qbFxEaseOut);
ok("A _qbFxLinear 恒等且越界夹取(与 out 同口径)", _qbFxLinear(0.5) === 0.5 && _qbFxLinear(-1) === 0 && _qbFxLinear(2) === 1);
ok("A _qbFxShown 单次施加(修正 S1 双重 easeOut): out(0.5)=0.875 / linear(0.5)=0.5",
  close(_qbFxShown({ prev: 0, target: 1 }, 0.5), 0.875) && close(_qbFxShown({ prev: 0, target: 1 }, 0.5, _qbFxLinear), 0.5));
ok("A 收敛插值终点/起点与曲线无关(p=1 -> target, p<0 -> prev)",
  close(_qbFxShown({ prev: 2, target: 7 }, 1, _qbFxLinear), 7) && close(_qbFxShown({ prev: 2, target: 7 }, -3, _qbFxLinear), 2));
// —— B. 预览一拍 §05.4 第 1 条: 不动窗口(dx ≡ 0, xs / u.scales.x 零变化) ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1150, 30, 120, 30, 60);  // 收敛稳态 + 同网格(无真位移可借道)
  self._qbCharts = { global: u };
  const xsBefore = JSON.stringify(u.data[0]);
  const xScaleBefore = { min: u.scales.x.min, max: u.scales.x.max };
  const yMaxBefore = u.scales.y.max;
  self._qbPreviewBeat("global");
  const a = u._qbBeat.anim;
  ok("B 预览起拍: anim.preview=token(1) + needsShift=false + 锚零位移(anchorFrom === anchorTo"
    + " —— 窗口搬运整体跳过)",
    !!a && a.preview === 1 && u._qbBeat.previewToken === 1 && a.needsShift === false
    && a.anchorFrom === a.anchorTo);
  ok("B 起拍零 setScale(\"x\") + y 钉在当前档位(零跳轴)", u.setScaleLog.length === 0
    && a.yMax === yMaxBefore);
  ok("B 镜像 fxPreviewing 翻 true(状态行「· 预览中」)", self.fxPreviewing === true);
  const xLogs = [];
  let frames = 0;
  let guard = 0;
  while (rafMap.size && guard++ < 200) {
    nowMs += 50;
    pump();
    frames++;
    if (u._qbBeat && u._qbBeat.anim) xLogs.push(...u.setScaleLog.filter((r) => r[0] === "x"));
  }
  ok("B 预览全程 xs / u.scales.x 零变化(§05.9 预览拍探针口径)", JSON.stringify(u.data[0]) === xsBefore
    && u.scales.x.min === xScaleBefore.min && u.scales.x.max === xScaleBefore.max);
  ok("B 预览全程零 setScale(\"x\")(dx ≡ 0 —— L0 块整体跳过)", xLogs.length === 0);
  ok("B 预览多帧插值后末帧还原真值 + anim 收口 + 镜像清",
    u.data[1][4] === 30 && u.data[2][4] === 60 && u._qbBeat.anim === null && self.fxPreviewing === false);
  ok("B 末帧 setData 交还 auto(与收敛帧同款; 预览帧数与真实拍主区同窗)", u.setDataCount === 1 && frames >= 8);
  ok("B 双轨状态机复位到真值对齐(假值不留痕, 下一真拍从真值接续)",
    u._qbBeat.tracks.up.target === 30 && u._qbBeat.tracks.up.delta === 0 && u._qbBeat.tracks.up.level === 0
    && u._qbBeat.tracks.dl.target === 60 && u._qbBeat.tracks.dl.shown === 60);
}
// —— C. §05.4 第 2 条: 假 Δ 贴近真实量级 + 方向按轨(up 减 / dl 加), 不固定拉满 Lv.3 ——
{
  const run = (particles) => {
    global.window.AQB_FX_CFG = Object.assign({}, CFG, { particles });
    const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
    u._qbBeat = mkBeat(1150, 30, 120, 30, 60);
    self._qbCharts = { global: u };
    self._qbPreviewBeat("global");
    const snap = {
      upT: u._qbBeat.tracks.up.target, upD: u._qbBeat.tracks.up.delta, upL: u._qbBeat.tracks.up.level,
      dlT: u._qbBeat.tracks.dl.target, dlD: u._qbBeat.tracks.dl.delta,
    };
    drain();
    return snap;
  };
  const mag = (particles) => Math.min(0.5, Math.max(0.1, 0.18 + 0.35 * particles));
  const s07 = run(0.7);
  ok("C 密度 0.7: mag=0.425, up 减(dl 加)且相对 Δ 恰 mag(Lv.3)",
    close(s07.upD, mag(0.7)) && s07.upT < 30 && s07.upL === 3);
  ok("C 密度 0.7: dl target 贴轴钳 63(yMax) —— 预览零跳轴优先, Δ 被轴档压制(计划伪代码值域钳的生产域适配)",
    close(s07.dlT, 63) && close(s07.dlD, 0.05));
  const s0 = run(0);
  ok("C 密度 0: mag=0.18(下限保护) -> Δ 0.18 Lv.2 —— 不固定拉满 Lv.3(密度低预览就低)",
    close(s0.upD, 0.18) && s0.upL === 2);
  const s1 = run(1);
  ok("C 密度 1: mag 钳上限 0.50 -> Lv.3(钳上界生效)", close(s1.upD, 0.5) && s1.upL === 3);
  // 尾值 0: up 减被钳 0(诚实静默 —— 数值域非负), dl 加照发(Δ 恰 mag)
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { particles: 0.7 });
  const u2 = mkU(XS1, [0, 0, 0, 0, 0], [0, 0, 0, 0, 0]);
  u2._qbBeat = mkBeat(1150, 30, 120, 0, 0);
  self._qbCharts = { global: u2 };
  self._qbPreviewBeat("global");
  ok("C 零流量: up target 钳 0 静默(delta 0), dl 加发 Δ=mag(单轨照常)",
    u2._qbBeat.tracks.up.target === 0 && u2._qbBeat.tracks.up.delta === 0
    && close(u2._qbBeat.tracks.dl.delta, mag(0.7)) && u2._qbBeat.tracks.dl.target > 0);
  drain();
  // 缺口/死轨: 预览不造斜坡(复活直落真值语义, 预览不造假复活)
  const u3 = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, null, 60]);
  u3._qbBeat = mkBeat(1150, 30, 120, 30, 60);
  u3._qbBeat.tracks.up = { prev: null, target: null, shown: null, delta: 0, level: 0, live: false };
  self._qbCharts = { global: u3 };
  self._qbPreviewBeat("global");
  ok("C 死轨不参与预览(live=false 跳过, 状态原样), 活轨照常起拍",
    u3._qbBeat.tracks.up.target === null && u3._qbBeat.tracks.up.live === false
    && u3._qbBeat.tracks.dl.target > 60 && u3._qbBeat.anim !== null);
  drain();
  global.window.AQB_FX_CFG = CFG;
}
// —— D. §05.4 第 3 条: 连点重启(previewToken 递增令旧帧失效, 从当前显示值重起, 不排队不叠加) ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1150, 30, 120, 30, 60);
  self._qbCharts = { global: u };
  for (let i = 1; i <= 5; i++) {
    self._qbPreviewBeat("global");
    ok("D 连点 " + i + " rAF 单飞(旧帧已摘, 不与新回调并存 —— 不排队不叠加)", rafMap.size === 1);
    const a = u._qbBeat.anim;
    ok("D 连点 " + i + ": token=" + i + " 且 anim 携带当前 token(旧帧被令牌门失效)",
      u._qbBeat.previewToken === i && a.preview === i && self.fxPreviewing === true
      && a.fx.cap <= 32 && a.fx.specs.up.length <= 16 && a.fx.specs.dl.length <= 16);
    nowMs += 50;
    pump();
  }
  const a5 = u._qbBeat.anim;
  ok("D 重启从当前显示值接续(禁止回跳 —— I3), 还原点继承首拍捕获(中途假值不落还原点)",
    a5.restore.up === 30 && a5.restore.dl === 60 && a5.preview === 5);
  drain();
  ok("D 连点 5 次末态: 单一 fx(粒子合计 <=32, 无两套叠加)+ 原真值还原 + 镜像清",
    u._qbBeat.anim === null && u.data[1][4] === 30 && u.data[2][4] === 60 && self.fxPreviewing === false);
}
// —— E. §05.4 第 4 条: 真值抢占(判定帧先取消预览态, 真实拍走正常链路 —— 真值永远优先) ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1150, 30, 120, 30, 60);
  self._qbCharts = { global: u };
  self._qbPreviewBeat("global");
  for (let i = 0; i < 5; i++) { nowMs += 50; pump(); }  // clock 200: 收敛窗内, 假值已上屏
  const midShown = u.data[1][4];
  ok("E 前置: 预览在途(尾点已偏离真值)", u._qbBeat.anim !== null && u._qbBeat.anim.preview !== undefined
    && midShown < 30 && midShown > 17.25);
  // 真实拍到达 = 快路 setData 整组落真窗口(预览假值随数组替换消亡) -> 判定帧 _qbBeatStart
  u.data = [[1060, 1090, 1120, 1150, 1180], [0, 0, 0, 0, 40], [0, 0, 0, 0, 60]];
  self._qbBeatStart("global", u);
  ok("E 抢占: 判定帧取消预览(anim.preview undefined) + 镜像清 + 真拍正常起(rAF 在)",
    u._qbBeat.anim !== null && u._qbBeat.anim.preview === undefined && self.fxPreviewing === false
    && rafMap.size === 1);
  ok("E 抢占: 新拍以当前显示值接续(prev = 预览中断值, 禁止回跳 —— I3) + target 新真值",
    u._qbBeat.tracks.up.prev === midShown && u._qbBeat.tracks.up.target === 40);
  drain();
  ok("E 真实拍照常收敛到新真值(链路无残扰)", u.data[1][4] === 40 && u._qbBeat.anim === null);
  // 对偶: 真拍主区在途时预览点击被忽略(§05.4 第 4 条的对偶面)
  const u2 = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u2._qbBeat = mkBeat(1120, 30, 120, 10, 55);
  self._qbCharts = { global: u2 };
  self._qbBeatStart("global", u2);
  self._qbPreviewBeat("global");
  ok("E 对偶: 真拍主区在途预览忽略(真值优先, 零令牌零镜像)", u2._qbBeat.anim.preview === undefined
    && u2._qbBeat.previewToken === undefined && self.fxPreviewing === false);
  drain();
  // 次区装饰相位无真值语义: 可被预览接管
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { tail: true });
  const u3 = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u3._qbBeat = mkBeat(1120, 30, 120, 10, 55);
  self._qbCharts = { global: u3 };
  self._qbBeatStart("global", u3);
  for (let i = 0; i < 14; i++) { nowMs += 50; pump(); }  // 有界推进: 过收敛帧(600)入次区相位, 不抽干
  ok("E 前置: 真拍收敛后转入次区相位(tail=true)", u3._qbBeat.anim !== null
    && u3._qbBeat.anim.phase === "tail");
  self._qbPreviewBeat("global");
  ok("E 次区相位可被预览接管(anim 换成 preview + 镜像翻 true)",
    u3._qbBeat.anim !== null && u3._qbBeat.anim.preview === 1 && self.fxPreviewing === true);
  drain();
  ok("E 接管后预览照常收口(还原真值, 无次区相续)", u3.data[1][4] === 30 && u3._qbBeat.anim === null
    && self.fxPreviewing === false);
  global.window.AQB_FX_CFG = CFG;
}
// —— F. ease 消费(§05.3 ease 行 + D21 例外条款): out vs linear 形状差 / 拍内不换式 / 下一拍起用 ——
{
  const runBeat = (ease, easeFlipAt) => {
    const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
    u._qbBeat = mkBeat(1120, 30, 120, 10, 55);
    self._qbCharts = { global: u };
    global.window.AQB_FX_CFG = Object.assign({}, CFG, { ease });
    self._qbBeatStart("global", u);
    const easeF0 = u._qbBeat.anim.easeF;
    const seq = [];
    let frozen = true;
    for (let i = 0; i < 20; i++) {
      if (easeFlipAt === i) global.window.AQB_FX_CFG = Object.assign({}, CFG, { ease: "linear" });
      nowMs += 50;
      pump();
      seq.push(u.data[1][4]);
      if (u._qbBeat.anim && u._qbBeat.anim.easeF !== easeF0) frozen = false;
    }
    return { easeF0, seq, frozen };
  };
  const out = runBeat("out", -1);
  const lin = runBeat("linear", -1);
  ok("F 判定帧冻结曲线引用(anim.easeF): out 拍恒 _qbFxEaseOut / linear 拍恒 _qbFxLinear",
    out.easeF0 === _qbFxEaseOut && lin.easeF0 === _qbFxLinear);
  ok("F out vs linear 收敛序列形状不同(out 前载): clock 200 帧 out 24.07 vs linear 16.67(p=200/600)",
    out.seq[4] > lin.seq[4] && close(out.seq[4], 10 + 20 * (1 - Math.pow(1 - 200 / 600, 3)), 1e-6)
    && close(lin.seq[4], 10 + 20 * (200 / 600), 1e-6));
  ok("F 两序列都单调收敛且终点恰真值(I4/D9 不变)",
    out.seq.every((v, i) => i === 0 || v >= out.seq[i - 1] - 1e-12)
    && lin.seq.every((v, i) => i === 0 || v >= lin.seq[i - 1] - 1e-12)
    && out.seq[out.seq.length - 1] === 30 && lin.seq[lin.seq.length - 1] === 30);
  const flip = runBeat("out", 4);  // clock 200(收敛窗内)切 linear
  ok("F 拍中改 ease 当前拍不换式(D21 唯一例外条款): 冻结引用不变 + 逐帧序列与全程 out 参考拍一致",
    flip.frozen && flip.seq.length === out.seq.length
    && flip.seq.every((v, i) => close(v, out.seq[i], 1e-9)));
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { ease: "linear" });
  const u2 = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u2._qbBeat = mkBeat(1120, 30, 120, 10, 55);
  self._qbCharts = { global: u2 };
  self._qbBeatStart("global", u2);
  ok("F 下一拍起用: 新拍 anim.easeF = linear(判定帧重读 cfg.ease)",
    u2._qbBeat.anim.easeF === _qbFxLinear);
  const seq2 = [];
  for (let i = 0; i < 6; i++) { nowMs += 50; pump(); seq2.push(u2.data[1][4]); }
  ok("F 下一拍 linear 数值形状(clock 200 帧: 10 + 20×(200/600), Δ=target30−prev10)",
    close(seq2[4], 10 + 20 * (200 / 600), 1e-6));
  drain();
  // 预览同样消费 cfg.ease(起拍冻结)
  const u3 = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u3._qbBeat = mkBeat(1150, 30, 120, 30, 60);
  self._qbCharts = { global: u3 };
  self._qbPreviewBeat("global");
  ok("F 预览起拍同款冻结(anim.easeF = linear)", u3._qbBeat.anim.easeF === _qbFxLinear);
  drain();
  global.window.AQB_FX_CFG = CFG;
}
// —— G. §05.3 shift 行消费端(S3 补齐): instant = 退回瞬时跳变(对照), 下一拍起 ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, 120, 10, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("G smooth 基线: L0 过渡在播(x 提交在 + rAF 在)", rafMap.size === 1
    && u.setScaleLog.some((r) => r[0] === "x"));
  const xAt = u.setScaleLog.filter((r) => r[0] === "x").length;
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { shift: "instant" });
  nowMs += 50;
  pump();
  nowMs += 50;
  pump();  // 两帧: 首帧 dt=0 时钟未动(dx 同 t=0 不提交), 第二帧 clock 50 dx 收缩 -> x 提交继续涨
  ok("G 拍中改 instant 当前拍不中断(x 提交继续涨 —— 读点在判定帧 = 下一拍起)",
    u.setScaleLog.filter((r) => r[0] === "x").length > xAt);
  drain();
  ok("G smooth 拍照常收敛", u.data[1][4] === 30 && u._qbBeat.anim === null);
  u.data = [[1060, 1090, 1120, 1150, 1180], [0, 0, 0, 0, 40], [0, 0, 0, 0, 60]];
  const yBefore = u.setScaleLog.length;
  self._qbBeatStart("global", u);
  const xwG = u.setScaleLog.slice(yBefore).filter((r) => r[0] === "x");
  ok("G instant 下一拍: gate 拒绝 -> 瞬时落地目标锚视口恰一笔 x 提交([1060,1180] —— 旧 auto"
    + " 落地面随显式视口退役) + 数据语义不变(真值已落袋, L1 照跑)",
    xwG.length === 1 && xwG[0][1] === 1060 && xwG[0][2] === 1180
    && rafMap.size === 1 && u._qbBeat.anim.needsShift === false);
  drain();
  ok("G instant 拍尾点照常收敛(L1 不受左移策略影响)", u.data[1][4] === 40 && u._qbBeat.anim === null);
  global.window.AQB_FX_CFG = CFG;
}
// —— H. §05.3 shiftRatio 行: 下一拍起(拍中改不影响在途拍时间线) ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, 120, 10, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("H shiftRatio 0.6 -> 本拍 shiftMs 600", u._qbBeat.anim.tl.shiftMs === 600);
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { shiftRatio: 0.2 });
  nowMs += 50;
  pump();
  ok("H 拍中改 0.2 在途拍时间线不变(600)", u._qbBeat.anim !== null && u._qbBeat.anim.tl.shiftMs === 600);
  drain();
  u.data = [[1060, 1090, 1120, 1150, 1180], [0, 0, 0, 0, 40], [0, 0, 0, 0, 60]];
  self._qbBeatStart("global", u);
  ok("H 下一拍 shiftMs 200(判定帧重读)", u._qbBeat.anim.tl.shiftMs === 200);
  drain();
  global.window.AQB_FX_CFG = CFG;
}
// —— I. §05.3 enabled 行 + §06 S3 行: 面板操作 -> 单一状态源 -> 下一拍装饰零绘制但 L0 照滚 ——
{
  const store = {};
  global.localStorage = {
    getItem: (k) => (k in store ? store[k] : null),
    setItem: (k, v) => { store[k] = String(v); },
    removeItem: () => {},
  };
  // 真处理器链: fxCheck(写 fx.enabled) -> persistQbFx(真方法, 写 store) -> _qbFxCfgSync(watcher
  // 等价, 真方法; fxOn 走 getter = enabled && !reduce) -> AQB_FX_CFG -> 下一拍
  const s2 = Object.assign({}, methods, { _qbPollMs: () => 3000, _qbCharts: {}, qbCurScope: "global",
    fxReduce: false, fx: JSON.parse(JSON.stringify(CFG)),
    fxPreviewing: false, fxBeatAt: 0, fxNow: 0 });
  Object.defineProperty(s2, "fxOn", { get() { return this.fx.enabled === true && !this.fxReduce; } });
  s2._qbFxCfgSync();
  ok("I 面板链前置: CFG.on = true(单一状态源同步面)", global.window.AQB_FX_CFG.on === true
    && global.window.AQB_FX_CFG.enabled === true);
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, 120, 10, 55);
  s2._qbCharts = { global: u };
  s2._qbBeatStart("global", u);
  ok("I 开关开: 真拍 fx 在(装饰面启用)", u._qbBeat.anim.fx !== null);
  drain();
  s2.fxCheck("enabled", { target: { checked: false } });  // 面板总开关关闭(唯一写入入口)
  ok("I fxCheck 写唯一字段 fx.enabled + 真落盘(单键 JSON, enabled=false)",
    s2.fx.enabled === false && Object.keys(store).length === 1
    && JSON.parse(store[Object.keys(store)[0]]).enabled === false);
  s2._qbFxCfgSync();  // state.js watch.fx 的等价步(单点同步)
  ok("I CFG 同步: on=false(有效值 = enabled && !reduce 单点)", global.window.AQB_FX_CFG.on === false
    && global.window.AQB_FX_CFG.enabled === false);
  u.data = [[1060, 1090, 1120, 1150, 1180], [0, 0, 0, 0, 40], [0, 0, 0, 0, 60]];
  s2._qbBeatStart("global", u);
  ok("I 下一拍: L0 照滚(x 提交在, 数据刷新语义不是装饰 —— §05.6)",
    u.setScaleLog.some((r) => r[0] === "x" && r[1] === 1030) && rafMap.size === 1);
  ok("I 下一拍: 装饰零绘制(spawn 门 cfg.on !== true -> fx null)", u._qbBeat.anim.fx === null);
  drain();
  ok("I 关总开关收敛落地", u.data[1][4] === 40 && u._qbBeat.anim === null);
  // enabled=false 下预览空操作(没有动效可预览 —— §05.6/I7 同门)
  const before = { anim: u._qbBeat.anim, mirror: s2.fxPreviewing };
  s2._qbPreviewBeat("global");
  ok("I enabled=false 预览空操作(anim 不建, 镜像不动)", u._qbBeat.anim === before.anim
    && s2.fxPreviewing === false);
  // 处理器全链(评审 minor4): ease/shift/shiftRatio 与 enabled 同款端到端 —— 面板处理器 ->
  // store 单键 -> watch 等价(_qbFxCfgSync) -> CFG(绘制面唯一读点)
  s2.fxPick("ease", { target: { value: "linear" } });   // 下拉: change 直落盘
  s2._qbFxCfgSync();
  ok("I ease 处理器全链: fxPick 白名单放行 -> store.ease=linear -> CFG.ease=linear",
    s2.fx.ease === "linear" && JSON.parse(store[Object.keys(store)[0]]).ease === "linear"
    && global.window.AQB_FX_CFG.ease === "linear");
  s2.fxPick("shift", { target: { value: "instant" } });  // 左移策略对照档
  s2._qbFxCfgSync();
  ok("I shift 处理器全链: store.shift=instant -> CFG.shift=instant",
    JSON.parse(store[Object.keys(store)[0]]).shift === "instant"
    && global.window.AQB_FX_CFG.shift === "instant");
  s2.fxRange("shiftRatio", { target: { value: "40" } });  // 滑杆: input 写内存(显示 40 -> 存储 0.4)
  s2.persistQbFx();  // @change 落盘一次(拖拽全程不逐 tick 写 —— §05.5)
  s2._qbFxCfgSync();
  ok("I shiftRatio 处理器全链: /100 量纲 -> 0.4 + store + CFG",
    s2.fx.shiftRatio === 0.4 && JSON.parse(store[Object.keys(store)[0]]).shiftRatio === 0.4
    && global.window.AQB_FX_CFG.shiftRatio === 0.4);
  global.window.AQB_FX_CFG = CFG;  // 复原(本块 _qbFxCfgSync 已把 CFG 换成 on=false, 污染后续块)
}
// —— J. 状态行镜像(§05.3 状态行格式): fxBeatAt 只写当前 scope 的真拍; 预览不写 ——
{
  const s3 = Object.assign({}, methods, { _qbPollMs: () => 3000, _qbCharts: {}, qbCurScope: "",
    fxPreviewing: false, fxBeatAt: 0, fxNow: 0 });
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, 120, 10, 55);
  s3._qbCharts = { global: u };
  s3._qbBeatStart("global", u);
  ok("J scope 不对齐不写镜像(qbCurScope=\"\")", s3.fxBeatAt === 0);
  drain();
  s3.qbCurScope = "global";
  s3._qbBeatStart("global", u);
  ok("J 真拍判定帧写 fxBeatAt(墙钟, 当前 scope)", s3.fxBeatAt > 0);
  drain();
  const at = s3.fxBeatAt;
  const u2 = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u2._qbBeat = mkBeat(1150, 30, 120, 30, 60);
  s3._qbCharts = { global: u2 };
  s3._qbPreviewBeat("global");
  drain();
  ok("J 预览不是真拍: fxBeatAt 不动(「上次真实拍」只吃真实拍)", s3.fxBeatAt === at
    && s3.fxPreviewing === false);
  // computed 展示面: 无真拍 — / 有真拍 X.X s 前 / 时钟未追上钳 0.0
  const age = computed.qbFxBeatAgeText;
  ok("J qbFxBeatAgeText: 无真拍显示 —", age.call({ fxBeatAt: 0, fxNow: 0 }) === "—");
  ok("J qbFxBeatAgeText: 4.2s 前", age.call({ fxBeatAt: 10000, fxNow: 14200 }) === "4.2 s 前");
  ok("J qbFxBeatAgeText: 时钟未追上钳 0.0(fxNow < fxBeatAt 不回 —)",
    age.call({ fxBeatAt: 14200, fxNow: 14000 }) === "0.0 s 前");
}
// —— K. 预览在途重排(_qbChartRescale): 假 target 不得当真值写回 ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1150, 30, 120, 30, 60);
  self._qbCharts = { global: u };
  self._qbPreviewBeat("global");
  for (let i = 0; i < 5; i++) { nowMs += 50; pump(); }  // clock 200: 收敛窗内, 假值已上屏
  ok("K 前置: 预览在途(假值已上屏)", u._qbBeat.anim !== null && u.data[1][4] !== 30
    && u.data[1][4] < 30);
  self._qbChartRescale("global");
  ok("K 重排走预览还原核心: 尾点回真值 + 状态机复位 + 镜像清(假值不落真值面)",
    u.data[1][4] === 30 && u.data[2][4] === 60 && self.fxPreviewing === false
    && u._qbBeat.tracks.up.target === 30 && u._qbBeat.tracks.up.delta === 0);
  ok("K 重排 setData 落真值 + anim 清", u.setDataCount >= 1 && u._qbBeat.anim === null);
}
// —— L. 面板缺省 scope: fxPreview() 无参走 qbCurScope(处理器面) ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1150, 30, 120, 30, 60);
  self._qbCharts = { global: u };
  self._qbPreviewBeat();
  ok("L 缺省 scope = qbCurScope(面板浮在当前图上)", u._qbBeat.anim !== null
    && u._qbBeat.anim.preview === 1);
  drain();
}
// —— M1. 假值不留痕的早退面(评审 minor1): 双轨钳在界(up 钳 0 + dl 钳轴顶)连点 -> !moving 早退,
//          取消的是在途预览(假值已上屏)必须走还原核心再退, 不滞留到下次真值落袋 ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 0], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1150, 30, 120, 0, 60);
  self._qbCharts = { global: u };
  self._qbPreviewBeat("global");  // dl 60->63(贴轴钳, Δ0.05), up 0->0 钳 0 静默
  for (let i = 0; i < 5; i++) { nowMs += 50; pump(); }
  ok("M1 前置: 预览在途(假值已上屏, up 恒 0)", u._qbBeat.anim !== null
    && u._qbBeat.anim.preview === 1 && u.data[2][4] > 60);
  u._qbBeat.tracks.dl.shown = 63;  // 状态面预设(S11 同口径): dl 恰轴顶 —— 自然收敛仅 p=1 可达,
  u.data[2][4] = 63;               // 连点此刻起 target=63=shown -> moving=0 早退
  self._qbPreviewBeat("global");
  ok("M1 连点早退(!moving): 假值还原真值(尾点回 0/60) + 状态机复位 + 镜像清 + 不起新 anim",
    u.data[1][4] === 0 && u.data[2][4] === 60 && self.fxPreviewing === false
    && u._qbBeat.anim === null && u._qbBeat.tracks.dl.target === 60
    && u._qbBeat.tracks.dl.delta === 0);
}
// —— M2. 令牌失效门的兜底触发(评审 minor2): 门置空 anim 即同步清镜像, 「· 预览中」不卡常亮 ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1150, 30, 120, 30, 60);
  self._qbCharts = { global: u };
  self._qbPreviewBeat("global");
  u._qbBeat.previewToken = 99;  // 病理预设(状态面, S11 同口径): 令牌已走而 anim 未换 —— 门即触发
  nowMs += 50;
  pump();
  ok("M2 令牌门触发: anim 清 + 镜像清(兜底路径不把「· 预览中」卡成 true)",
    u._qbBeat.anim === null && self.fxPreviewing === false);
}
// —— N. 字段闭环 15 控件(§05.9 探针 第 1 项的电池级等价): 处理器逐个改 -> this.fx 写入 -> 单键 JSON
//          落盘 -> watch 等价(_qbFxCfgSync) -> CFG 同步。enabled(总开关, 第 16 个)已由块 I 端到端
//          覆盖; 「刷新后回读一致」面由 test_frontend_qb_fx_store_and_sanitize_battery 的
//          「合法值全字段保真」真跑 ——
{
  const store = {};
  global.localStorage = {
    getItem: (k) => (k in store ? store[k] : null),
    setItem: (k, v) => { store[k] = String(v); },
    removeItem: () => {},
  };
  const s4 = Object.assign({}, methods, { _qbPollMs: () => 3000, _qbCharts: {}, qbCurScope: "global",
    fxReduce: false, fx: JSON.parse(JSON.stringify(CFG)) });
  Object.defineProperty(s4, "fxOn", { get() { return this.fx.enabled === true && !this.fxReduce; } });
  s4._qbFxCfgSync();
  const stored = () => JSON.parse(store[QB_FX_STORE_KEY]);
  const cases = [
    ["pick", "ease", "linear", (fx) => fx.ease === "linear"],
    ["pick", "palette", "glitch", (fx) => fx.palette === "glitch"],
    ["pick", "shift", "instant", (fx) => fx.shift === "instant"],
    ["pick", "dual", "lead", (fx) => fx.dual === "lead"],
    ["pick", "tear", "random", (fx) => fx.tear === "random"],
    ["pick", "echoSpan", "200", (fx) => fx.echoSpan === "200"],
    ["range", "impact", 35, (fx) => fx.impact === 0.35],
    ["range", "particles", 50, (fx) => fx.particles === 0.5],
    ["range", "shiftRatio", 80, (fx) => fx.shiftRatio === 0.8],
    ["check", "neon", false, (fx) => fx.neon === false],
    ["check", "tail", true, (fx) => fx.tail === true],
    ["check", "layers.band", false, (fx) => fx.layers.band === false],
    ["check", "layers.particles", false, (fx) => fx.layers.particles === false],
    ["check", "layers.scan", false, (fx) => fx.layers.scan === false],
    ["check", "layers.grade", false, (fx) => fx.layers.grade === false],
  ];
  let bad = "";
  for (const [kind, key, val, expect] of cases) {
    const ev = kind === "check" ? { target: { checked: val } } : { target: { value: String(val) } };
    if (kind === "pick") s4.fxPick(key, ev);
    else if (kind === "range") s4.fxRange(key, ev);
    else s4.fxCheck(key, ev);
    if (kind === "range") s4.persistQbFx();  // 模板 @change 落盘一次(input 只写内存 —— §05.5)
    s4._qbFxCfgSync();                        // state.js watch.fx 的等价步
    if (!expect(s4.fx)) { bad = key + "(fx 未写)"; break; }
    if (!expect(stored())) { bad = key + "(store 未落盘)"; break; }
    if (!expect(global.window.AQB_FX_CFG)) { bad = key + "(CFG 未同步)"; break; }
  }
  ok("N 字段闭环 15 控件: 处理器逐个改 -> fx 写入 + 单键 JSON 落盘 + watch 等价 -> CFG 同步"
    + (bad ? " —— 失败于 " + bad : ""), bad === "");
  // 白名单兜一道: 非法枚举回落现值, 不落盘不生效(fxPick 的第二道防线)
  const before = stored();
  s4.fxPick("ease", { target: { value: "bogus" } });
  ok("N fxPick 非法枚举: 回落现值且 store 不动(白名单外的值写不进去)",
    s4.fx.ease === "linear" && JSON.stringify(stored()) === JSON.stringify(before));
}
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""

# 面板接线 S3 预览同预算 node 电池(§05.4 第 6 条 + I9): 记账式 2d ctx 真 _qbDrawFx/_qbDrawFxScan
# 跑预览帧 —— 预览与真实拍共用同一 spawn/绘制代码路径, I9 预算(束体 ≤23 / 束+切片 ≤28 / 粒子
# ≤32)不为预览放宽。无 node 静默跳过(同 _NODE_QB_TRAFFIC_PROBE 口径)。
_NODE_QB_FXPANEL_BUDGET_PROBE = r"""
const fs = require("fs");
global.window = {};
const src = fs.readFileSync(process.argv[1], "utf8");
const { methods } =
  new Function(src + "\nreturn { methods: window.AQB_QB_TRAFFIC.methods };")();
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
let rafId = 0;
const rafMap = new Map();
global.requestAnimationFrame = (cb) => { rafMap.set(++rafId, cb); return rafId; };
global.cancelAnimationFrame = (id) => { rafMap.delete(id); };
let nowMs = 0;
Object.defineProperty(global, "performance", { value: { now: () => nowMs }, configurable: true });
global.document = { hidden: false };
/* 记账式 2d ctx(同 S2-b 绘制电池口径: 只记不画) */
function mkCtx() {
  const ctx = {
    strokes: [], fillRects: [], ops: [], grads: [],
    _blur: 0, shadowColor: "", globalAlpha: 1,
    strokeStyle: "", fillStyle: "", lineWidth: 1, font: "", textAlign: "", textBaseline: "",
    canvas: { width: 900 },
    beginPath() {}, closePath() {}, arc() {},
    rect() {}, clip() {},
    fillText() {},
    scale() {}, save() {}, restore() {}, setLineDash() {},
    moveTo(x, y) { this.ops.push([x, y, "M"]); },
    lineTo(x, y) { this.ops.push([x, y, "L"]); },
    stroke() {
      this.strokes.push({ x: this.ops.length ? this.ops[0][0] : NaN, alpha: this.globalAlpha });
      this.ops.length = 0;
    },
    fill() {},
    fillRect(x, y, w, h) { this.fillRects.push([x, y, w, h, this.globalAlpha]); },
    createLinearGradient(x0, y0, x1, y1) {
      const g = { coords: [x0, y0, x1, y1], stops: [],
        addColorStop(p, c) { g.stops.push([p, String(c)]); } };
      this.grads.push(g);
      return g;
    },
  };
  return ctx;
}
const self = Object.assign({}, methods, { _qbPollMs: () => 3000, _qbCharts: {}, qbCurScope: "global",
  fxPreviewing: false, fxBeatAt: 0, fxNow: 0 });
/* glitch 档: 切片绘制门开 —— 束体+切片合计预算才有观测面(neon 档切片零绘制) */
const CFG = { v: 1, enabled: true, on: true, impact: 0.7, ease: "out", palette: "glitch",
  particles: 0.7, neon: true, tail: false, shift: "smooth", shiftRatio: 0.6, dual: "both",
  tear: "linked", echoSpan: "auto", layers: { band: true, particles: true, scan: true, grade: true } };
global.window.AQB_FX_CFG = CFG;
const XS1 = [1030, 1060, 1090, 1120, 1150];
const TK = { up: "#8B93F8", down: "#2FD4BF", grid: "#GRID", gap: "#GAP", axis: "#AXIS" };
function mkU(up, dl) {
  const u = {
    root: { isConnected: true },
    data: [XS1, up, dl],
    scales: { x: { min: XS1[0], max: XS1[4] }, y: { min: 0, max: 63 } },
    bbox: { left: 60, top: 10, width: 800, height: 300 },
    yCap: 0,
    pending: {},
    setScale(k, r) { this.pending[k] = { min: r.min, max: r.max }; },
    setData(d) { this.data = d; this.pending = { x: { min: d[0][0], max: d[0][d[0].length - 1] } }; this.commit(); },
    redraw() { this.pending.x = { min: this.scales.x.min, max: this.scales.x.max }; this.commit(); },
    valToPos(v, k) {
      const s = this.scales[k];
      return k === "x" ? ((v - s.min) / (s.max - s.min)) * 800 : (1 - (v - s.min) / (s.max - s.min)) * 300;
    },
    commit() {
      const px = this.pending.x, py = this.pending.y;
      this.pending = {};
      if (px) this.scales.x = { min: px.min, max: px.max };
      if (py) this.scales.y = { min: py.min, max: py.max };
    },
  };
  return u;
}
const pump = () => { const fns = [...rafMap.values()]; rafMap.clear(); fns.forEach((f) => f()); };
function mkBeatConv() {
  return { raf: 0, anim: null, xs0: 1000, n: 5, tracks: {
    up: { prev: 30, target: 30, shown: 30, delta: 0, level: 0, live: true },
    dl: { prev: 60, target: 60, shown: 60, delta: 0, level: 0, live: true } } };
}
// —— B1. 预览 spawn 预算面(与真拍同一 _qbFxSpawn/常量: 粒子 ≤32 / 半套 ≤16 / 切片 ≤5 / 梳齿 ≤7) ——
{
  const u = mkU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeatConv();
  self._qbCharts = { global: u };
  self._qbPreviewBeat("global");
  const fx = u._qbBeat.anim && u._qbBeat.anim.fx;
  ok("B1 预览 spawn 走真拍同一条 _qbFxSpawn(fx 非 null, lead/等级在)",
    !!fx && fx.lead === "up" && fx.lv === 3);
  ok("B1 I9 预算面: cap <= 32 / 半套各 <= 16 / 合计守恒 / 清单长度 = alloc",
    !!fx && fx.cap <= 32 && fx.alloc.up <= 16 && fx.alloc.dl <= 16
    && fx.alloc.up + fx.alloc.dl + fx.alloc.merge <= 32
    && fx.specs.up.length === fx.alloc.up && fx.specs.dl.length === fx.alloc.dl);
  ok("B1 R6 清单预算: 切片 <= 5 / 梳齿 <= 7(横向细线合计 <= 12)",
    !!fx && fx.slices.length <= 5 && fx.comb.length <= 7 && fx.slices.length + fx.comb.length <= 12);
}
// —— B2. 预览帧记账: 束体逐帧 <=23, 束体+切片 <=28(glitch 双开) —— 与真拍同预算不为预览放宽 ——
{
  const u = mkU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeatConv();
  self._qbCharts = { global: u };
  self._qbPreviewBeat("global");
  let capScan = 0;
  let capTotal = 0;
  for (let t = 0; t <= 570; t += 30) {
    u._qbBeat.anim.clock = t;
    // 分域计数(S2-b S7 同款合成): _qbDrawFx 内部会调 _qbDrawFxScan, 同 ctx 直数会重复计束体
    // —— 束体段独立 ctx 计数(<=23), 切片在 scan=false 的 fx 段专数 fillRect(切片是 fx 域唯一
    // fillRect, 其余层全 stroke/fill)
    u.ctx = mkCtx();
    methods._qbDrawFxScan.call(methods, u, TK);
    const scanN = u.ctx.strokes.length + u.ctx.fillRects.length;
    global.window.AQB_FX_CFG = Object.assign({}, CFG,
      { layers: Object.assign({}, CFG.layers, { scan: false }) });
    u.ctx = mkCtx();
    methods._qbDrawFx.call(methods, u, TK);
    global.window.AQB_FX_CFG = CFG;
    const sliceN = u.ctx.fillRects.length;
    capScan = Math.max(capScan, scanN);
    capTotal = Math.max(capTotal, scanN + sliceN);
  }
  ok("B2 预览帧束体逐帧 <=23(与真拍 I9-R5 同一上限)", capScan <= 23);
  ok("B2 预览帧束体+切片逐帧 <=28(glitch 切片门开 —— §05.4 第 6 条同预算)", capTotal <= 28);
  ok("B2 预览帧确有装饰墨量(预算面不是空转: 束体峰值 >= 19 —— 与真拍分窗恰值同源)", capScan >= 19);
  pump();
}
// —— B3. 连点 5 次: 每次整 anim 替换(单一 fx 集, 无两套叠加), 预算不随重启放大 ——
{
  const u = mkU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeatConv();
  self._qbCharts = { global: u };
  let allOk = true;
  for (let i = 0; i < 5; i++) {
    self._qbPreviewBeat("global");
    nowMs += 30;
    pump();
    const fx = u._qbBeat.anim && u._qbBeat.anim.fx;
    const parts = fx ? fx.specs.up.length + fx.specs.dl.length
      + (fx.specs.merge ? fx.specs.merge.length : 0) : -1;
    if (!(fx && fx.cap <= 32 && parts <= 32)) allOk = false;
  }
  ok("B3 连点 5 次全程单一 fx 且粒子合计 <=32(§05.9 连点探针口径 —— 不出现两套叠加)", allOk);
  pump();
}
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""


def test_frontend_qb_fx_panel_wiring_battery():
    """面板接线 S3 电池 + 接缝静态钉(plan 26-11-12-1139 §05.3/§05.4/§05.9/§06 S3 行, D21)

    行为面(node 电池 x2, 无 node 静默跳过, 同节拍内核口径):
    1. 调度器行为电池 —— §05.4 预览一拍六条语义逐条真跑:
       1) 不动窗口: anim.needsShift=false/dx0=0, 预览全程零 setScale("x")(dx ≡ 0), xs 与
         u.scales.x 逐帧零变化(§05.9 预览拍探针口径); 末帧 setData 交还 auto;
       2) 假 Δ 贴近真实量级: mag=clamp(0.18+0.35×密度, 0.10, 0.50) 相对 Δ 恰 mag, 方向按轨
         up 减/dl 加(计划伪代码 k === 'dl' ? mag : -mag), 密度 0 -> 0.18 Lv.2(不固定拉满
         Lv.3)/0.7 -> 0.425 Lv.3/1 -> 0.50 钳上界 Lv.3; 生产域适配: target 钳 [0, yMax]
         (贴轴 Δ 被轴档压制 —— 预览零跳轴优先, 对应计划伪代码 clamp(.., 0.06, 0.94) 值域钳);
         零流量 up 减钳 0 诚实静默; 死轨(live=false)不参与预览不造假复活;
       3) 连点重启: previewToken 逐次递增且 anim 携带当前 token(旧帧被 _qbBeatFrame 令牌门
         失效), 从当前显示值接续(禁止回跳 —— I3), 还原点继承首拍捕获(中途假值不落还原点),
         不排队不叠加 + 连点 rAF 单飞钉(旧帧已摘, 删 _qbBeatCancel 的变异即红);
       4) 真值抢占: 预览在途真拍到达(快路 setData 整组落真窗口 -> 判定帧) -> 预览取消/镜像清/
         新拍以预览中断显示值接续(prev=中断值, target=新真值)并照常收敛; 对偶: 真拍主区在途
         预览忽略(真值优先), 次区装饰相位无真值语义可被预览接管;
       5) 不写 store: 预览零持久化(静态钉 persistQbFx/localStorage 不在预览域), 末帧还原
         真值显示面 + 双轨状态机复位到真值对齐(假值不留痕); 预览在途 _qbChartRescale 走
         _qbPreviewRestore(假 target 不得当真值写回) + 连点早退(!moving/!n)同走还原核心
         (双轨钳在界的连点, 假值不滞留到下次真值落袋 —— 评审 minor1);
       6) 同预算: 见 2;
       附加: 预览不自动循环(静态钉零定时器)/enabled=false(与 reduce 同门 cfg.on)预览空操作/
       状态行镜像(fxBeatAt 只写当前 scope 真拍、预览不写; fxPreviewing 翻转沿; qbFxBeatAgeText
       三态: — / 4.2 s 前 / 时钟未追上钳 0.0)/缺省 scope = qbCurScope(处理器面 fxPreview)/
       令牌门兜底触发同步清镜像(「· 预览中」不卡常亮 —— 评审 minor2)。
    2. 预览同预算电池(记账式 2d ctx 真 _qbDrawFx/_qbDrawFxScan): 预览 spawn 走真拍同一条
       _qbFxSpawn(I9 面逐条: cap ≤32/半套 ≤16/合计守恒/清单=alloc/R6 切片 ≤5+梳齿 ≤7) +
       预览帧逐帧束体 ≤23、束体+切片 ≤28(glitch 双开)且有装饰墨量(峰值 ≥19 防空转)+ 连点
       5 次全程单一 fx 集粒子合计 ≤32(§05.9 连点探针)。
    3. ease 消费(§05.3 ease 行 + D21 唯一例外条款): _qbFxCurve 选择单点(out/linear/未知回落)/
       _qbFxLinear 恒等夹取/_qbFxShown 单次施加(out(0.5)=0.875 —— 修正 S1 遗留的帧循环预
       easeOut + _qbFxShown 再 easeOut 双重施加, 与计划 §03 公式及 §04 演示单次口径对齐);
       真拍 out vs linear 收敛序列形状不同(out 前载, clock 200 帧 24.07 vs 16.67, p=200/600)且都单调
       收敛终点恰真值; 拍中改 ease 当前拍不换式(冻结引用不变 + 逐帧序列与全程 out 参考拍
       逐帧一致); 下一拍起用(判定帧重读, linear 数值形状断言); 预览起拍同款冻结。
    4. 字段贯通收口(§05.9 字段闭环的「改值 -> 行为变化」面):
       shift: instant 下一拍 L0 过渡不播(零 x 提交)但数据语义不变(L1 照常收敛), 拍中改档
         当前拍不中断; shiftRatio: 拍中改 0.2 在途拍时间线不变(600), 下一拍 200;
       enabled: 面板操作全链(fxCheck 写唯一字段 fx.enabled -> persistQbFx 真落盘单键 ->
       _qbFxCfgSync 单点同步 on=false) -> 下一拍装饰零绘制(fx null)但 L0 照滚(x 提交在 ——
       §05.6 数据刷新语义不是装饰); ease/shift/shiftRatio 处理器全链同款端到端
       (fxPick/fxRange -> store 单键 -> CFG, shiftRatio 验 /100 量纲与 @change 落盘一次 ——
       评审 minor4);
       tail(=false 无次区相位/t=true 收敛帧衔接/拍内关下一帧收尾)由视觉引擎电池 F1a/F5/F6
       覆盖, impact/tear/echoSpan/layers/palette/particles/dual/neon 由 S2-a/S2-b 电池覆盖;
    5. S4-a 盘点轮补字段闭环面(§05.9 探针 第 1 项电池级): N 块 15 控件逐个改(fxPick 六下拉/
       fxRange 三滑杆/fxCheck 六复选含 layers.* 四键) -> this.fx 写入 + 单键 JSON 落盘
       (fxRange 验 @change 落盘一次/input 只写内存) + watch 等价(_qbFxCfgSync) -> CFG 同步 +
       fxPick 非法枚举回落现值不落盘(白名单兜一道); enabled(总开关)已由块 I 端到端覆盖,
       「刷新后回读一致」面由存储电池「合法值全字段保真」真跑; 接缝 g: fx-panel.html 15 控件
       绑定串全量钉住(处理器/字段键改名 = 面板死控件, 行为电池直接调方法测不到模板漂移)。
    接缝面(静态钉):
    a. 预览三方法域(_qbPreviewBeat/_qbPreviewRestore/_qbPreviewEnd)剥不出 persistQbFx/
       localStorage(不写 store)/零 setInterval 与 setTimeout(不自动循环 —— 与真实拍撞车且
       真假不可辨, D21);
    b. ease 消费单点唯一: function _qbFxCurve 定义恰 1 + 调用恰 2(真拍 _qbBeatStart 与预览
       _qbPreviewBeat 两个判定帧)、cfg.ease 恰 2 处、S1 的帧循环预折算行
       `_qbFxEaseOut((a.clock` 已退场、L1 两轨经 _qbFxShown(track, p, a.easeF) 消费冻结曲线、
       L0 每帧 dx 行恒 easeOut(经单点 _qbFxEaseOut(_qbAnimAnchorAt 内, a.clock / a.tl.shiftMs) —— 插值曲线只作用于数值收敛);
    c. shift 消费点: cfg.shift === "instant" 在 _qbBeatStart 判定帧(零消费字段补齐);
    d. 预览接缝: _qbBeatFrame 令牌失效门(a.preview !== st.previewToken) + 末帧分支
       _qbPreviewEnd(scope, u) 先于 _qbBeatConverge + 预览收口显式锚视口在位钉(_qbPreviewEnd
       域内 setScale("x", 锚视口) —— 不变量(1)第四个写点, 列与锚视口同形时行为电池拦不住
       重申行被删)+ y 成对钉在位(y 紧跟 x 重申, rescale 静态钉 j 同款形态) +
       _qbChartRescale 预览支路
       _qbPreviewRestore(u, st.anim) + _qbBeatCancel 清镜像(真值抢占/销毁/宿主被拆三路覆盖);
    e. 状态行: fx-panel.html 状态行含 qbFxBeatAgeText 回填与 v-if="fxPreviewing"「· 预览中」
       后缀(§05.3 状态行格式), state.js 显式建 fxPreviewing/fxBeatAt/fxNow 三镜像字段
       (undefined 是非响应式盲区), 1s 步进时钟装在 _qbFxListen 开面板支路/关面板与
       beforeUnmount 双清(无常驻定时器);
    f. 双入口单状态源(§06 S3 行「两个开关入口状态一致」的 R8 终态): P4 右键勾选项已被 D24
       关闭 —— 面板总开关是唯一入口, 图宿主 contextmenu 监听只 openFxPanel 零开关语义,
       qb_traffic_chart.js 零 fx.enabled 赋值面(第二状态源无从产生); fx-panel.html 总开关
       :checked="fxOn"(显示有效值)+ @change="fxCheck('enabled')"(唯一写入入口)。"""
    shared = os.path.join(STATIC_ROOT, "shared")
    js = open(os.path.join(shared, "qb_traffic_chart.js"), encoding="utf-8").read()
    tpl = open(os.path.join(shared, "tpl", "fx-panel.html"), encoding="utf-8").read()
    stjs = open(os.path.join(shared, "state.js"), encoding="utf-8").read()
    # —— a. 预览三方法域零持久化零定时器(§05.4 第 5 条 + 不自动循环) ——
    pvb = re.search(r"_qbPreviewBeat\(scope\) \{\n(.*?)\n    \},", js, re.S)
    pvr = re.search(r"_qbPreviewRestore\(u, a\) \{\n(.*?)\n    \},", js, re.S)
    pve = re.search(r"_qbPreviewEnd\(scope, u\) \{\n(.*?)\n    \},", js, re.S)
    assert pvb and pvr and pve, "缺预览三方法(_qbPreviewBeat/_qbPreviewRestore/_qbPreviewEnd)"
    for name, blk in (
        ("_qbPreviewBeat", pvb.group(1)), ("_qbPreviewRestore", pvr.group(1)), ("_qbPreviewEnd", pve.group(1))
    ):
        assert "persistQbFx" not in blk and "localStorage" not in blk, \
            f"{name} 域不得触碰持久化面(预览不写 store —— §05.4 第 5 条)"
        assert "setInterval" not in blk and "setTimeout" not in blk, \
            f"{name} 域不得有定时器(预览不自动循环 —— D21: 与真拍撞车且真假不可辨)"
    assert "this._qbPreviewBeat();" in js, "面板 fxPreview 处理器必须交调度器域 _qbPreviewBeat"
    # —— b. ease 消费单点唯一(§05.3 ease=数值插值曲线; D21 拍内不换式) ——
    # 计数面剥注释(注释里的口径描述不计 —— 只钉代码事实)
    js_code = re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", js, flags=re.S))
    assert js.count("function _qbFxCurve(ease)") == 1, "ease 曲线选择单点 _qbFxCurve 必须恰 1 处定义"
    assert js_code.count("_qbFxCurve(") == 4, \
        "_qbFxCurve 恰 定义1+调用3(真拍 _qbBeatStart 主路 + 零变化拍 F6/D3 环境层解绑支路 + 预览" \
        " _qbPreviewBeat 三个判定帧), 第四处读点回潮即双写漂移"
    assert js_code.count("cfg.ease") == 3, \
        "cfg.ease 读点必须恰 3 处(三个判定帧冻结), 帧循环/绘制面直读 cfg.ease 回潮即拍内换式"
    assert "_qbFxEaseOut((a.clock" not in js, \
        "S1 的帧循环预折算(预 easeOut 后 _qbFxShown 再 easeOut 的双重施加)必须退场 —— ease 单次施加于 _qbFxShown(计划 §03 公式/§04 演示口径)"
    assert "_qbFxShown(tr.up, p, a.easeF)" in js and "_qbFxShown(tr.dl, p, a.easeF)" in js, \
        "L1 两轨收敛必须消费判定帧冻结的 anim.easeF(拍内不换式 —— D21)"
    assert js.count("_qbFxEaseOut(a.clock / a.tl.shiftMs)") == 1, \
        "L0 每帧 dx 行恒 easeOut 恰 1 处(单点 _qbAnimAnchorAt 内 —— 帧循环与打断捕获续滑共用," \
        " 第二处 easeOut 时钟行回潮即 rem 漂移/打断回潮; ease 只作用于数值收敛, L0 位移不随 ease 变 —— §05.3)"
    # —— c. shift 消费点(S3 补齐零消费字段; instant 判据随滑动门 _qbFxShiftGate 单点,
    #    消费仍在判定帧链路 —— 门内判据 + 判定帧调用双钉) ——
    gate_blk = re.search(r"function _qbFxShiftGate\(cfg, u, nWin\) \{\n(.*?)\n\}", js, re.S)
    assert gate_blk and 'cfg.shift === "instant"' in gate_blk.group(1), \
        "滑动门缺 cfg.shift === instant 消费(面板左移策略对照档零消费即字段贯通缺口)"
    bsb = re.search(r"_qbBeatStart\(scope, u\) \{\n(.*?)\n    \},", js, re.S)
    assert bsb, "缺 _qbBeatStart(判定帧)"
    assert "const slide = !reduce && !j.rewin && disp > 0 && haveVp && _qbFxShiftGate(cfg, u, nWin);" in bsb.group(1), \
        "判定帧缺滑动门消费(instant 判据不在判定帧链路 = 字段贯通缺口; 尾锚显式视口下滑动门 = " \
        " _qbFxShiftGate(cfg, u, nWin), reduce/rewin/零位移/亚可见四分量在位 —— 打断续滑同门)"
    # —— d. 预览接缝(令牌门/末帧分支/重排支路/取消清镜像) + 预览收口 x 重申 + y 成对钉在位 ——
    frb = re.search(r"_qbBeatFrame\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert frb, "缺 _qbBeatFrame"
    frb_body = frb.group(1)
    assert "a.preview !== undefined && a.preview !== st.previewToken" in frb_body, \
        "帧循环缺预览令牌失效门(previewToken 递增即令旧帧失效 —— §05.4 第 3 条)"
    assert frb_body.find("this._qbPreviewEnd(scope, u);") < frb_body.find("this._qbBeatConverge(scope, u);") \
        and "this._qbPreviewEnd(scope, u);" in frb_body, \
        "预览末帧必须走 _qbPreviewEnd(还原真值显示面)且先于 _qbBeatConverge 分支(那是把 target 当真值写回)"
    assert 'u.setScale("x", { min: st.anchor - st.span, max: st.anchor });' in pve.group(1), \
        "预览收口缺显式锚视口在位钉(不变量(1)第四个 setData 写点: B 案例列与锚视口同形, 交还" \
        " auto 与重申值相等、xLogs 只采 anim 在途帧 —— 重申行被删行为电池拦不住, rescale 静态钉" \
        " j 同款形态)"
    assert 'u.setScale("y", { min: 0, max: a.yMax });' in pve.group(1) \
        and pve.group(1).index('u.setScale("x", { min: st.anchor - st.span, max: st.anchor });') \
        < pve.group(1).index('u.setScale("y", { min: 0, max: a.yMax });'), \
        "预览收口的 y 钉必须紧跟 x 重申成对(setData 交还 auto 后 pending 消费按锚窗可视数据重推" \
        " y —— 预览起拍读到的 yMax 原样钉回终态零跳变, rescale 静态钉 j 同款形态)"
    rsb = re.search(r"_qbChartRescale\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert rsb and "this._qbPreviewRestore(u, st.anim);" in rsb.group(1), \
        "重排收口缺预览支路(预览在途假 target 不得走真值落袋路)"
    ccb = re.search(r"_qbBeatCancel\(u\) \{\n(.*?)\n    \},", js, re.S)
    assert ccb and "st.anim.preview !== undefined" in ccb.group(1) and "this.fxPreviewing = false;" in ccb.group(1), \
        "取消在途拍必须同步清「· 预览中」镜像(真值抢占/销毁/宿主被拆三路覆盖)"
    assert "easeF: _qbFxCurve(cfg ? cfg.ease : undefined)" in bsb.group(1), \
        "真拍判定帧缺 ease 冻结进 anim(_qbFxCurve 单点)"
    assert "easeF: _qbFxCurve(cfg.ease)" in pvb.group(1), \
        "预览判定帧缺 ease 冻结进 anim(与真拍同款 —— §05.4 预览与真实拍同构)"
    # —— e. 状态行(§05.3 格式: 三值 + 预览中后缀)与镜像字段/1s 时钟 ——
    assert "qbFxBeatAgeText" in tpl and 'v-if="fxPreviewing"' in tpl and "· 预览中" in tpl, \
        "面板状态行缺「上次真实拍 Xs 前」回填与「· 预览中」后缀(§05.3 状态行格式)"
    assert "fxPreviewing: false" in stjs and "fxBeatAt: 0" in stjs and "fxNow: 0" in stjs, \
        "state.js 缺状态行镜像显式建字段(undefined 是非响应式盲区)"
    assert "setInterval(() => { this.fxNow = Date.now(); }, 1000)" in js \
        and js.count("clearInterval(this._qbFxClock)") == 2, \
        "1s 步进时钟必须装在开面板支路且关面板/beforeUnmount 双清(无常驻定时器)"
    assert "if (scope === this.qbCurScope) this.fxBeatAt = Date.now();" in bsb.group(1), \
        "判定帧缺「上次真实拍」镜像写入(仅当前 scope —— 面板浮着的图)"
    # —— f. 双入口单状态源(R8 终态: 面板总开关唯一入口, D24) ——
    assert ':checked="fxOn"' in tpl and "@change=\"fxCheck('enabled', $event)\"" in tpl, \
        "面板总开关必须显示有效值 fxOn 并经 fxCheck('enabled') 唯一写入"
    assert re.search(r"fx\.enabled\s*=(?!=)", js_code) is None, \
        "qb_traffic_chart.js 不得出现 fx.enabled 赋值面(enabled 只经 fxCheck/fxReset 通用路径写 —— 第二状态源无从产生)"
    assert "this.openFxPanel(ev.clientX, ev.clientY);" in js, \
        "图宿主 contextmenu 监听只开面板(右键勾选项已被 R8 D24 关闭 —— 无第二开关入口)"
    # —— g. 15 控件模板绑定全量(§05.9 探针 第 1 项的接线面: 处理器/字段键被改名 = 面板死控件,
    #        行为电池直接调方法测不到模板漂移, 故逐条钉绑定串) ——
    for bind in (
        "@input=\"fxRange('impact', $event)\"",
        "@input=\"fxRange('particles', $event)\"",
        "@input=\"fxRange('shiftRatio', $event)\"",
        "@change=\"fxPick('ease', $event)\"",
        "@change=\"fxPick('palette', $event)\"",
        "@change=\"fxPick('shift', $event)\"",
        "@change=\"fxPick('dual', $event)\"",
        "@change=\"fxPick('tear', $event)\"",
        "@change=\"fxPick('echoSpan', $event)\"",
        "@change=\"fxCheck('enabled', $event)\"",
        "@change=\"fxCheck('neon', $event)\"",
        "@change=\"fxCheck('tail', $event)\"",
        "@change=\"fxCheck('layers.band', $event)\"",
        "@change=\"fxCheck('layers.particles', $event)\"",
        "@change=\"fxCheck('layers.scan', $event)\"",
        "@change=\"fxCheck('layers.grade', $event)\"",
        # 滑杆落盘面(fx-panel.html impact/particles/shiftRatio 三行): @input 只写内存,
        # @change 落盘一次(§05.5) —— 与 fxRange 输入绑定的成对串逐条钉(漏一条 = 拖完不落盘)
        "@input=\"fxRange('impact', $event)\" @change=\"persistQbFx()\"",
        "@input=\"fxRange('particles', $event)\" @change=\"persistQbFx()\"",
        "@input=\"fxRange('shiftRatio', $event)\" @change=\"persistQbFx()\"",
    ):
        assert bind in tpl, f"fx-panel.html 缺控件绑定 {bind}(15 控件逐个接线, 任一漂移 = 死控件)"
    # —— 行为面 node 电池(调度器行为 + 预览同预算各一发) ——
    node = shutil.which("node")
    if not node:
        return
    for probe, tag in (
        (_NODE_QB_FXPANEL_SCHED_PROBE, "S3 面板接线调度器行为"),
        (_NODE_QB_FXPANEL_BUDGET_PROBE, "S3 预览同预算"),
    ):
        proc = subprocess.run(
            [node, "-e", _NODE_STDIN_WRAPPER,
             os.path.join(shared, "qb_traffic_chart.js")],
            input=probe,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace"
        )
        assert proc.returncode == 0, f"{tag} node 电池跑挂: {proc.stderr.strip()}"
        report = json.loads(proc.stdout.strip().splitlines()[-1])
        assert report["failed"] == [], \
            f"{tag}电池 {report['ok']}/{report['total']} 过, 失败: {report['failed']}"


def test_frontend_qb_fx_overlay_close_registry_and_reduced_motion():
    """数值面板收层七处登记 + IntersectionObserver 兜底 + reduced-motion 红线(R8 S0-b, plan 26-11-12-1139 §05.6/§05.7)

    非模态浮层的收层登记散在五个文件里, 任一处漏/被重构掉都是「面板浮死在页面上」的静默故障
    (遮住内容/跟随到别的图上), 前端无 JS 测试框架只能静态钉住:
    1. 七处登记(§05.7 表逐行): lifecycle 点空白名单(与 drawerMenu 同组) + Esc 退栈链(紧跟
      drawerMenu 之后 —— 面板比菜单"重"一层, 后开先关: 面板开着按 Esc 只关面板, 再按 Esc 才轮到
      抽屉) + dialogs_meta escBusy(两处同步 WARN 的另一处) + closeDrawer(面板不能比抽屉活得久)
      + drawerTab(切页签图宿主被替换) + drawer_store 换目标收口(与 drawerTab/closeDrawer 同口径;
      IO 只在宿主被真拆掉时兜底, 光靠 IO 会漏)。shortcuts_engine _kbOverlayBusy **末尾**追加项
      由 test_drawer_dock_keyboard_w2 钉住(书写序守阵在那边, 不在此重复); 面板根
      @keydown.esc="fxEsc" —— 面板可见才 stop+prevent+fxClose(焦点在面板控件内按 Esc 也只关
      面板, 一次 Esc 只关一层), 退场过渡期放行 Esc 给 document 退栈链(.stop/.prevent 修饰符与
      无处理器两种回潮形态都钉住, §05.1/§05.9);
    2. IO 兜底: 观察 .qb-chart-host, 开面板时装(_qbFxListen(true), 与宿主 RO 同点)、关面板时断
      (装卸对称防泄漏; 七处登记直写 visible=false 不经 fxClose, 断开统一由 state.js 的
      'fxPanel.visible' watcher 汇到 _qbFxListen(false)), ratio===0 即 fxClose —— 一条机制覆盖
      「滚出视口」「切页签」「抽屉关闭」; **不得挂 _qbChartDestroy**(换肤也走 destroy->build,
      会把面板误关; 系统明暗变化宿主不重挂不触发, 面板保留);
    3. reduced-motion 红线(§05.6): 判定单点在 qb_traffic_chart.js —— 内联 matchMedia + change
      监听, **不引用 AQB_FX.reduced()**(它只在 flux 皮肤挂载, 三套旧皮肤引用即 ReferenceError,
      而 test_frontend_fx_wiring 只查 shell 照绿不报); 有效值单点 fxOn = enabled && !reduce
      (面板任何操作都写不出有效值打开, enabled 只存用户意图、reduce 自动置位永不回写 store);
      matchMedia change 监听 mounted 装 / beforeUnmount 摘(系统设置恢复后有效值立即回到手动值);
      AQB_FX_CFG 同步单点 _qbFxCfgSync 附加 on 字段且 fx/fxReduce 两 watcher 都汇入(reduce 翻转
      on 必须立即跟着翻); 面板总开关显示有效值并置灰(:checked="fxOn" + :disabled="fxReduce"),
      顶部说明行「系统要求减弱动效，当前不生效」; 有效值 on 不进持久化形状(QB_FX_DEFAULTS 无 on)。
    4. S4-a 盘点轮补 §05.9 探针 第 6 项/第 9 项的电池级等价(section 5): openFxPanel 经 overlay_fit 单点
      钳位 + 图宿主右缘钳位(面板右缘距宿主右缘 >= 8px, QB_FX_PANEL_W 单点) + 重开复位 alt;
      Alt 看穿三路接线(keydown/keyup 同处理器按 e.altKey 写态 + 面板不可见早退 + blur 失焦
      复位防卡看穿态); 四皮肤 .fx-panel CSS 成对(fixed 本体/max-height 视口兜底/fx-alt 看穿/
      120ms 仅 opacity/reduce 零动画) + D20 渗色禁令(fx CSS 段剥注释后零 --today-up/
      --today-down)。rect 实测(底边不出视口/滑杆可用/Alt 穿透到画布)仍归 e2e(P8)。S4-b 轮追加
      5b(评审 major1/minor3): 面板实高变化的三条 refit 触发面静态钉 —— details @toggle="fxRefitSoon"
      恰 1 处 + fxRefitSoon 转发定义恰 1 处 + state.js fxPreviewing/fxReduce 两翻转沿汇 fxRefitSoon
      恰 2 处(高级折叠/预览中后缀/reduce 说明行改变面板高度, 不重钳位则贴底面板底边越出视口)。"""
    shared = os.path.join(STATIC_ROOT, "shared")
    js = open(os.path.join(shared, "qb_traffic_chart.js"), encoding="utf-8").read()
    state_js = open(os.path.join(shared, "state.js"), encoding="utf-8").read()
    lifecycle_js = open(os.path.join(shared, "lifecycle.js"), encoding="utf-8").read()
    dialogs_meta_js = open(os.path.join(shared, "dialogs_meta.js"), encoding="utf-8").read()
    drawer_general_js = open(os.path.join(shared, "drawer_general.js"), encoding="utf-8").read()
    store_js = open(os.path.join(shared, "drawer_store.js"), encoding="utf-8").read()
    fx_tpl = open(os.path.join(shared, "tpl", "fx-panel.html"), encoding="utf-8").read()

    # 1a. lifecycle 点空白名单(与 drawerMenu 同组; 面板根 @click.stop 已拦截, 不误收面板内点击)
    click_m = re.search(r"this\._onDocClick = \(\) => \{(.*?)\n    \};", lifecycle_js, re.S)
    assert click_m, "lifecycle.js 缺 _onDocClick(点空白收层名单)"
    click_body = click_m.group(1)
    assert "this.fxPanel.visible = false;" in click_body, "点空白收层名单缺动效数值面板(§05.7 第 1 处)"
    assert click_body.index("this.drawerMenu.visible = false;") < click_body.index("this.fxPanel.visible = false;"), \
        "点空白名单上面板项应与 drawerMenu 同组(同层临时浮层, §05.7)"
    # 1b. Esc 退栈链: 紧跟 drawerMenu 之后(后开先关), 且先于历史弹层与抽屉分支
    fx_esc = "else if (this.fxPanel.visible) this.fxPanel.visible = false;"
    assert fx_esc in lifecycle_js, "Esc 退栈链缺动效数值面板分支(§05.7 第 2 处)"
    menu_esc = lifecycle_js.index("else if (this.drawerMenu.visible) this.drawerMenu.visible = false;")
    fx_at = lifecycle_js.index(fx_esc)
    hist_esc = lifecycle_js.index("else if (this.historyOpen) this.historyOpen = false;")
    drawer_esc = lifecycle_js.index("else if (this.drawerVisible) this.closeDrawer();")
    assert menu_esc < fx_at < hist_esc, "Esc 退栈顺序错: 面板必须紧跟 drawerMenu 之后(面板比菜单重一层, 后开先关)"
    assert fx_at < drawer_esc, "Esc 退栈顺序错: 面板开着按 Esc 只关面板, 再按 Esc 才轮到抽屉"
    # 1c. escBusy(config_hub「Esc 返回设置首页」守门的同一份浮层名单; WARN 明写新增浮层两处同步)
    busy_m = re.search(r"escBusy\(\) \{(.*?)\n    \},", dialogs_meta_js, re.S)
    assert busy_m and "this.fxPanel.visible" in busy_m.group(1), "escBusy 缺动效数值面板项(与 Esc 退栈链两处同步, §05.7 第 3 处)"
    # 1d. closeDrawer / drawerTab(面板不能比抽屉活得久; 切页签图宿主被替换, 面板会浮在新内容上)
    cd_m = re.search(r"closeDrawer\(\) \{\n(.*?)\n    \},", drawer_general_js, re.S)
    assert cd_m and "this.fxPanel.visible = false;" in cd_m.group(1), "closeDrawer 缺收面板(面板不能比抽屉活得久, §05.7 第 4 处)"
    dt_m = re.search(r"drawerTab\(tab\) \{\n(.*?)\n    \},", drawer_general_js, re.S)
    assert dt_m and "this.fxPanel.visible = false;" in dt_m.group(1), "drawerTab 缺收面板(切页签图宿主被替换, §05.7 第 5 处)"
    # 1e. 换目标/换 kind 收口单点(与 drawerTab/closeDrawer 同口径; 宿主不一定被真拆, 光靠 IO 会漏)
    sw_m = re.search(r"_switchDrawerTarget\(hash\) \{(.*?)\n    \},", store_js, re.S)
    assert sw_m and "this.fxPanel.visible = false;" in sw_m.group(1), \
        "换目标收口单点缺收面板(与 drawerTab/closeDrawer 同口径, §05.7 第 6 处; shortcuts 末尾项第 7 处在 test_drawer_dock_keyboard_w2)"

    # 2. IO 兜底: _qbFxListen 开面板支路建/观察, 关面板支路断(装卸对称); 不挂 _qbChartDestroy
    listen_m = re.search(r"_qbFxListen\(on\) \{\n(.*?)\n    \},", js, re.S)
    assert listen_m, "qb_traffic_chart.js 缺 _qbFxListen(窗口级监听装卸)"
    listen_body = listen_m.group(1)
    assert "new IntersectionObserver(" in listen_body, "IO 兜底缺位(滚出视口/切页签/抽屉关闭三路无收口, §05.7)"
    assert "en.intersectionRatio === 0" in listen_body, "IO 回调缺 ratio===0 关面板判据(§05.9 收层探针)"
    assert "this.fxClose();" in listen_body, "IO 回调必须走 fxClose 单点收层(整对象替换 + 监听断开一体)"
    assert "this._qbFxHostIo.observe(host)" in listen_body, "IO 必须观察图宿主(.qb-chart-host ref)"
    assert listen_body.count("this._qbFxHostIo.disconnect()") == 1, "IO 必须在关面板支路断开(装卸对称防泄漏)"
    destroy_m = re.search(r"_qbChartDestroy\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert destroy_m and "IntersectionObserver" not in destroy_m.group(1), \
        "IO 不得挂 _qbChartDestroy(换肤也走 destroy->build, 会把面板误关)"
    # 断开兜底的汇入点: 七处登记直写 visible=false 不经 fxClose -> state.js watcher 统一汇到
    # _qbFxListen(false), 否则点空白/Esc/抽屉关闭那几路收层后监听与 IO 永不摘(泄漏 + Alt 卡死面)
    visw_m = re.search(r'"fxPanel\.visible"\(v\) \{(.*?)\n    \},', state_js, re.S)
    assert visw_m and "this._qbFxListen(false)" in visw_m.group(1), \
        "state.js 缺 'fxPanel.visible' watcher(七处登记直写 visible 不经 fxClose, 监听/IO 断开必须统一汇到 _qbFxListen(false))"

    # 3a. reduced-motion 判定单点在本模块: 内联 matchMedia, 不引用 AQB_FX.reduced()
    assert "AQB_FX.reduced" not in js, "不得引用 AQB_FX.reduced()(只在 flux 皮肤挂载, 三套旧皮肤 ReferenceError; §05.6)"
    init_m = re.search(r"function qbInitialFxReduce\(\) \{\n(.*?)\n\}", js, re.S)
    assert init_m and "matchMedia" in init_m.group(1) and "catch" in init_m.group(1), \
        "缺 qbInitialFxReduce(reduced-motion 判定单点; matchMedia 函数体内惰性取, node 探针顶层不碰 BOM)"
    # 3b. 有效值单点: effectiveOn = enabled && !reduce(两因子缺一即红线失守)
    fxon_m = re.search(r"fxOn\(\) \{\n(.*?)\n    \},", js, re.S)
    assert fxon_m and "this.fx.enabled" in fxon_m.group(1) and "this.fxReduce" in fxon_m.group(1), \
        "缺有效值单点 fxOn = enabled && !reduce(面板任何操作都写不出有效值打开, §05.6)"
    assert "fxReduce: qbInitialFxReduce()" in state_js, "state.js 缺 fxReduce 显式建字段(undefined 是非响应式盲区)"
    # 3c. matchMedia change 监听: mounted 装 / beforeUnmount 摘(成对; 系统设置恢复 -> 有效值立即回手动值)
    mo_m = re.search(r"mounted\(\) \{\n(.*?)\n  \},\n  beforeUnmount\(\) \{", js, re.S)
    assert mo_m and 'matchMedia("(prefers-reduced-motion: reduce)")' in mo_m.group(1) \
        and 'addEventListener("change"' in mo_m.group(1), \
        "mounted 缺 matchMedia change 监听(系统设置恢复后有效值回不到用户手动值, §05.6)"
    # 恢复面处理器极性(§05.9 第 8 项「恢复 no-preference 后总开关回到用户手动值」的单步):
    # change 处理器必须按 matches === true 写 fxReduce(极性写反 = 恢复后有效值不跟手)
    assert "this.fxReduce = this._qbFxMql.matches === true" in mo_m.group(1), \
        "mounted 的 reduce change 处理器缺极性行(this.fxReduce = _qbFxMql.matches === true —— " \
        "恢复 no-preference 后 fxReduce 翻回 false, 有效值回到用户手动值)"
    bu_m = re.search(r"beforeUnmount\(\) \{\n(.*?)\n  \},", js, re.S)
    assert bu_m and 'removeEventListener("change"' in bu_m.group(1), \
        "beforeUnmount 缺 matchMedia change 监听摘除(MediaQueryList 持实例引用, 泄漏)"
    # 3d. AQB_FX_CFG 同步单点: 附加有效值 on; fx/fxReduce 两 watcher 都汇入(reduce 翻转 on 立即跟着翻)。
    # fxOn 是 computed, 同步面只允许 getter 读取形态(this.fxOn 不带括号 —— 带括号即把 getter 的值
    # 当函数调, TypeError 整页白屏, 守阵 test_frontend_computed_not_invoked_as_function 同口径)
    sync_m = re.search(r"_qbFxCfgSync\(\) \{\n(.*?)\n    \},", js, re.S)
    assert sync_m and "cfg.on = this.fxOn;" in sync_m.group(1), \
        "AQB_FX_CFG 缺有效值 on 字段(S1/S3 引擎侧开关消费面, §05.6); fxOn 是 computed 只许 getter 读取"
    assert "this.fxOn(" not in js, "computed fxOn 不得以 this.fxOn() 调用(getter 值再调即 TypeError 白屏)"
    assert "handler() { this._qbFxCfgSync(); }" in state_js, "state.js fx watcher 未汇入 _qbFxCfgSync 单点"
    # fxReduce 是双 watcher 数组(S4-b 评审轮 2: pre 沿管 CFG 同步, 重钳沿必须 flush post ——
    # pre 在重渲染前触发, leading 分支读旧高且单次调用不排 trailing, 贴底面板底边越出视口)
    redw_m = re.search(r"fxReduce: \[(.*?)\n    \],", state_js, re.S)
    assert redw_m and "this._qbFxCfgSync()" in redw_m.group(1) \
        and 'flush: "post"' in redw_m.group(1) and "this.fxRefitSoon();" in redw_m.group(1), \
        "state.js fxReduce 缺双 watcher(pre 沿 _qbFxCfgSync + post 沿 fxRefitSoon 重钳 —— " \
        "reduce 翻转 on 必须立即跟翻, 且实高变化的重钳沿不得用默认 pre)"
    # 有效值不进持久化形状: QB_FX_DEFAULTS 无 on 键(persistQbFx 只写 fx; reduce 态的强关是
    # 运行期事实不是用户意图, 落盘会把红线值带进 store)
    defaults_m = re.search(r"const QB_FX_DEFAULTS = \{(.*?)\n\};", js, re.S)
    assert defaults_m and not re.search(r"\bon:", defaults_m.group(1)), \
        "QB_FX_DEFAULTS 不得含 on 键(有效值不进持久化形状, store 只存 15+1 字段)"
    # 3e. 面板面: 总开关显示有效值并置灰 + 顶部说明行
    assert ':checked="fxOn"' in fx_tpl and ':disabled="fxReduce"' in fx_tpl, \
        "总开关必须显示有效值且 reduce 态置灰(:checked=fxOn + :disabled=fxReduce, §05.6)"
    assert ':checked="fx.enabled"' not in fx_tpl, \
        "总开关不得直接显示 fx.enabled(那是用户意图; reduce 态必须显示有效值为关, 灰而不能是勾着不生效)"
    assert 'v-if="fxReduce"' in fx_tpl and "系统要求减弱动效，当前不生效" in fx_tpl, \
        "缺 reduce 说明行(置灰读不出原因是系统层可访问性红线, 用户会当故障报; §05.6)"

    # 4. 面板根 Esc(§05.1 关闭路径 + §05.9 探针): 根处理器走 fxEsc —— 面板可见才 stopPropagation
    # + preventDefault + fxClose(焦点在面板控件内如刚拖完滑杆按 Esc 也只关面板, 同一次 Esc 不再
    # 推进抽屉退栈链, 一次 Esc 只关一层); 退场过渡(fx-pop-leave-active 120ms)期 visible 已翻
    # false 而焦点仍在面板控件里时**放行**该次 Esc 给 document 退栈链 —— 与面板外二次 Esc 关
    # 抽屉行为一致。.stop/.prevent 修饰符不得回潮: 修饰符的阻断先于处理器表达式, 退场期那次
    # Esc 被整体吞掉(两处行为不一致, 评审 nit 轮裁决); 无处理器形态(只拦不关)同样不得回潮。
    assert '@keydown.esc="fxEsc"' in fx_tpl, \
        "面板根 Esc 缺 fxEsc 处理器(只拦不关或修饰符吞 Esc 均破坏 §05.1/§05.9 关闭语义)"
    assert "@keydown.esc.stop" not in fx_tpl and "@keydown.esc.prevent" not in fx_tpl, \
        "面板根 Esc 不得用 .stop/.prevent 修饰符(阻断先于处理器, 退场过渡期吞掉本应放行的 Esc)"
    fxe_m = re.search(r"fxEsc\(e\) \{\n(.*?)\n    \},", js, re.S)
    assert fxe_m, "qb_traffic_chart.js 缺 fxEsc(面板根 Esc 处理器)"
    fxe_body = fxe_m.group(1)
    assert "this.fxPanel.visible" in fxe_body and "return;" in fxe_body, \
        "fxEsc 缺可见性早退(退场过渡期须放行该次 Esc 给 document 退栈链)"
    assert "stopPropagation" in fxe_body and "preventDefault" in fxe_body and "this.fxClose();" in fxe_body, \
        "fxEsc 可见分支必须 stopPropagation + preventDefault + fxClose(同一次 Esc 只关面板一层)"

    # 5. 不遮挡与看穿(§05.9 探针 第 6 项/第 9 项的电池级等价): openFxPanel 钳位(面板右缘距图宿主右缘
    #    >= 8px, overlay_fit 单点只夹视口不压缩尺寸) + Alt 看穿三路接线(keydown/keyup/blur) +
    #    四皮肤 .fx-panel CSS 成对(中性令牌) + D20 渗色禁令(--today-up/down 不进面板 CSS 段)。
    #    rect 实测(底边不出视口/滑杆可用)仍归 e2e(P8), 这里钉的是接线与令牌面。
    open_blk = re.search(r"openFxPanel\(px, py\) \{\n(.*?)\n    \},", js, re.S)
    assert open_blk, "qb_traffic_chart.js 缺 openFxPanel(右键开面板单点)"
    ob = open_blk.group(1)
    assert "window.AQB_OVERLAY_FIT" in ob and "FIT.fitInViewport(null, x" in ob, \
        "openFxPanel 必须经 overlay_fit 单点钳位(手写夹取回潮即红 —— 几何单点纪律)"
    assert "host.getBoundingClientRect().right - FIT.EDGE - QB_FX_PANEL_W" in ob, \
        "openFxPanel 缺图宿主右缘钳位(面板右缘距宿主右缘 >= 8px —— §05.9 不遮挡探针的静态面)"
    assert "alt: false" in ob, "openFxPanel 必须复位 alt(重开不残留看穿态)"
    assert "window.addEventListener(\"keydown\", this._qbFxOnAltKey)" in listen_body \
        and "window.addEventListener(\"keyup\", this._qbFxOnAltKey)" in listen_body, \
        "Alt 看穿缺 keydown/keyup 监听(按住 Alt 临时透明, 松开恢复 —— §05.9 第 6 项)"
    assert "this.fxPanel.alt = e.altKey === true;" in listen_body \
        and "if (!this.fxPanel.visible) return;" in listen_body, \
        "Alt 处理器必须按 e.altKey 写看穿态且面板不可见早退"
    assert "this._qbFxOnBlur = () => { this.fxPanel.alt = false; };" in listen_body \
        and "window.addEventListener(\"blur\", this._qbFxOnBlur)" in listen_body, \
        "Alt+Tab 离场 keyup 丢失必须 blur 复位(防卡在看穿态 —— §05.1)"
    for css, name in (
        (_ui_css_aggregate("atlas"), "atlas"),
        (_ui_css_aggregate("console"), "console"),
        (_ui_css_aggregate("prism"), "prism"),
        (_ui_css_aggregate("flux"), "flux"),
    ):
        for rule, what in (
            (".fx-panel { position: fixed", "面板浮层本体(fixed 非模态, z-index 90)"),
            ("max-height: calc(100vh - 16px)", "视口内兜底(底边不出视口 + 正文内部滚动)"),
            (".fx-panel.fx-alt { opacity: .22; pointer-events: none; }", "Alt 看穿(临时透明 + 放行指针)"),
            (
                ".fx-pop-enter-active, .fx-pop-leave-active { transition: opacity 120ms var(--ease); }",
                "开合 120ms 仅 opacity(零位移)"
            ),
            (
                "@media (prefers-reduced-motion: reduce) { .fx-pop-enter-active, .fx-pop-leave-active"
                " { transition: none; } }", "reduce 零动画(面板不能成为动效后门)"
            ),
        ):
            assert rule in css, f"{name} 缺 {rule}({what}) —— 四皮肤 CSS 必须成对改"
        # 渗色禁令(D20): fx 面板 CSS 段剥注释后零 --today-up/--today-down(曲线语义色冒用到设置件
        # 会让人以为滑杆调的是某条曲线; 段从块头注释起, 先剥 /* */ 再查 —— 注释里的禁令原文不计)
        seg = css[css.index("/* ================= 动效数值面板"):]
        seg_code = re.sub(r"/\*.*?\*/", "", seg, flags=re.S)
        assert "--today-up" not in seg_code and "--today-down" not in seg_code, \
            f"{name} 的 fx 面板 CSS 段出现曲线语义色令牌(D20 渗色禁令)"

    # 5b. 实高变化的 refit 触发面(S4-b): 高级折叠开合 / 状态行「· 预览中」后缀翻转 / reduce
    #     说明行翻转三者都改变面板真实高度, 而 _qbFxRefitSoon 的既有触发面(fxPanel watcher/
    #     resize/scroll/宿主 RO)都不含它们 —— 不重钳位, 贴底钳位过的面板底边越出视口(§05.9),
    #     底栏按钮点不到。两条静态钉钉「接线在位」: rect 实测归 e2e(traffic-fx-panel 的
    #     四皮肤 rect 用例展开高级后 poll 底边)。Vue 生产构建(vue.global.prod.js 3.5.13)对模板缺
    #     失处理器**完全静默**(警告仅 dev 构建 —— 无 console.warn, e2e 的 installRuntimeErrorGuard
    #     只收 console.error/pageerror, 对此同样零捕获) —— 接线断掉没有任何运行时报错面, 这里是
    #     fxRefitSoon 的**接线面唯一闸**
    #     (行为面另由 traffic-fx-panel 四皮肤 rect 展开例覆盖, 但其判红依赖贴底钳位几何成立,
    #     点击点不在贴底区时不会红 —— 两层闸互补, 各管各的面)。
    #     计数面剥 HTML 注释(注释里的口径描述不计 —— 只钉代码事实)。
    fx_tpl_code = re.sub(r"<!--.*?-->", "", fx_tpl, flags=re.S)
    assert fx_tpl_code.count('@toggle="fxRefitSoon"') == 1, \
        "fx-panel.html 高级折叠缺 @toggle=\"fxRefitSoon\" 恰 1 处(开合改变面板实高, 不重钳位则贴底面板底边越出视口)"
    assert fx_tpl_code.count("fxRefitSoon") == 1, \
        "fx-panel.html 出现多余 fxRefitSoon 引用(模板只负责 details 开合一处, 其余高度变化走 state.js 翻转沿)"
    refit_m = re.search(r"fxRefitSoon\(\) \{\n(.*?)\n    \},", js, re.S)
    assert refit_m and refit_m.group(1).strip() == "this._qbFxRefitSoon();", \
        "qb_traffic_chart.js 缺 fxRefitSoon 公开转发单点或转发面变了(必须原样转 _qbFxRefitSoon 节流单点 —— 模板触达不得带 _ 前缀)"
    assert js.count("fxRefitSoon() {") == 1, "fxRefitSoon 定义恰 1 处(第二定义 = 钳位节奏分叉)"
    assert state_js.count("this.fxRefitSoon();") == 2, \
        "state.js 缺 fxPreviewing/fxReduce 两翻转沿的 fxRefitSoon 重钳(预览中后缀/reduce 说明行改变面板实高 —— §05.9)"


# 纵轴固定模式 + 缺口游程 + 重启缝判据 node 电池(2026-10-08; P4 追加 _qbSeamHint, plan 26-10-15-0829):
# 模块级纯函数 _qbYRange/_qbGapRuns/_qbChainBounds/_qbGapZone/_qbPointsColumns/_qbSeamHint 真跑。无 node 静默跳过(与 _NODE_QB_TRAFFIC_PROBE 同口径)。
_NODE_QB_YAXIS_PROBE = r"""
const fs = require("fs");
global.window = {};
eval(fs.readFileSync(process.argv[1], "utf8"));
const checks = [];
const eq = (n, got, want) => checks.push([n, JSON.stringify(got) === JSON.stringify(want)]);
const ok = (n, cond) => checks.push([n, !!cond]);
// 值域: 自动 = peak*1.05(无数据回落 1); 固定上限取 max(cap, peak*1.05) —— 峰值超上限按峰值显示
eq("auto 无数据回落 1", _qbYRange(0, 0), [0, 1]);
eq("auto 峰值", _qbYRange(100, 0), [0, 105]);
eq("固定上限高于峰值(上限即顶)", _qbYRange(100, 120), [0, 120]);
eq("峰值超固定上限按峰值显示", _qbYRange(200, 120), [0, 210]);
eq("手动上限无峰值(上限即顶)", _qbYRange(0, 50), [0, 50]);
// 缺口游程: 上下行皆 null 才算缺口(单列 null 防御性不误判)
eq("缺口游程 中段+尾段", _qbGapRuns([1, null, null, 4, null], [1, null, null, 4, null]), [[1, 2], [4, 4]]);
eq("缺口游程 前导", _qbGapRuns([null, 2, 3], [null, 2, 3]), [[0, 0]]);
eq("缺口游程 全 null", _qbGapRuns([null, null], [null, null]), [[0, 1]]);
eq("缺口游程 无缺口", _qbGapRuns([1, 2, 3], [1, 2, 3]), []);
eq("单列 null 不算缺口", _qbGapRuns([null, 2], [1, 2]), []);

// 缺口**区段归类**(2026-10-30): 数据链之外只陈述「没有数据」, 链中间的洞才谈「中断」。
// 边界只认本帧 points, 不用种子 added_on —— 跳检是删同 hash 再重加且流量按 infohash 留存,
// 拿 added_on 切一刀会把早期真实数据误判成「尚未添加」(与本次要修的失真同型反向)。
eq("数据链边界 前导空洞", _qbChainBounds([null, null, 3, 4], [null, null, 3, 4]), [2, 3]);
eq("数据链边界 尾随空洞", _qbChainBounds([3, 4, null], [3, 4, null]), [0, 1]);
eq("数据链边界 全空", _qbChainBounds([null, null], [null, null]), [-1, -1]);
eq("数据链边界 无缺口", _qbChainBounds([1, 2], [1, 2]), [0, 1]);
eq("数据链边界 单列有点即算观测", _qbChainBounds([null, 3], [5, null]), [0, 1]);
eq("区段 链首之前->outside", _qbGapZone(0, 2, 3), "outside");
eq("区段 链尾之后->outside", _qbGapZone(3, 0, 1), "outside");
eq("区段 全空->outside(>-1 恒真)", _qbGapZone(0, -1, -1), "outside");
eq("区段 链中间的洞->mid", _qbGapZone(2, 0, 4), "mid");
eq("区段 恰在链首->mid(首桶有观测)", _qbGapZone(0, 0, 3), "mid");
// hover 侧把 points 转成 uPlot 同形状两列, 与画布侧共用上面同一判据
eq("转列 对齐 uPlot 形状(旧契约 null 桶)", _qbPointsColumns([null, { t: 10, up: 1, dl: 2 }]), [[null, 1], [null, 2]]);
eq("转列 全空", _qbPointsColumns([null, null]), [[null, null], [null, null]]);
// schema=2 显式空值点(26-11-18-0037 E3): 元素恒为字典, 双 null 值转列后同缺口判据
const GP = (t) => ({ t, dl: null, up: null });
eq("转列 显式空值点 = 双 null 列位", _qbPointsColumns([GP(5), { t: 10, up: 1, dl: 2 }]), [[null, 1], [null, 2]]);
eq("缺口游程 显式空值点游程", _qbGapRuns([1, null, null, 4], [1, null, null, 4]), [[1, 2]]);
eq("链边界 显式空值点不算观测", _qbChainBounds([null, null, 3, 4], [null, null, 3, 4]), [2, 3]);

// 重启缝提示判据(P4, plan 26-10-15-0829; 左端口径修订 2026-10-16, issue 26-10-16-0954): _qbSeamHint 真跑
// —— 数据链末点早于右沿 + 重启贴近链末(∈ [链末桶前一桶起点, 右沿]) -> 提示; 链到右沿/链确已接续/旧后端不提示
// 场景重建: 链止于 t=130 桶(覆盖端 160), 尾区 [160, 250], 服务 178 起 -> 提示
const mkP = (t, dl, up) => ({ t, dl, up });
const seamPts = [mkP(100, 5, 5), mkP(130, 6, 6), null, null, null];
eq("重启缝 尾区含重启->提示", _qbSeamHint(seamPts, 30, { server_started_at: 178 }), { startedAt: 178 });
eq("重启缝 边界 恰在尾区起点->提示", _qbSeamHint(seamPts, 30, { server_started_at: 160 }), { startedAt: 160 });
eq("重启缝 边界 恰在右沿->提示", _qbSeamHint(seamPts, 30, { server_started_at: 250 }), { startedAt: 250 });
eq("重启缝 链到右沿->null(末桶观测/当前桶未采完是常态)", _qbSeamHint([mkP(100, 5, 5), mkP(130, 6, 6)], 30, { server_started_at: 178 }), null);
eq("重启缝 重启落在链末桶覆盖窗->提示(修订: 链末桶晚于重启时刻不再是豁免)", _qbSeamHint(seamPts, 30, { server_started_at: 140 }), { startedAt: 140 });
eq("重启缝 边界 恰在链末前一桶起点->提示", _qbSeamHint(seamPts, 30, { server_started_at: 100 }), { startedAt: 100 });
eq("重启缝 早于链末前一桶->null(链确已接续)", _qbSeamHint(seamPts, 30, { server_started_at: 99 }), null);
eq("重启缝 重启远早于链末->null(链确已接续)", _qbSeamHint(seamPts, 30, { server_started_at: 40 }), null);
eq("重启缝 晚于右沿->null(防御)", _qbSeamHint(seamPts, 30, { server_started_at: 300 }), null);
eq("重启缝 旧后端无新键->null(不猜)", _qbSeamHint(seamPts, 30, {}), null);
eq("重启缝 meta缺失->null", _qbSeamHint(seamPts, 30, null), null);
eq("重启缝 interval非法->null", _qbSeamHint(seamPts, 0, { server_started_at: 178 }), null);
eq("重启缝 全null->null(空态面)", _qbSeamHint([null, null], 30, { server_started_at: 178 }), null);
eq("重启缝 空数组->null", _qbSeamHint([], 30, { server_started_at: 178 }), null);
// 反例回归(issue 26-10-16-0954 实测帧重建): 1m 窗 interval=2s —— 04:45:00 记 100, 04:45:01 重启(101),
// 首采桶 04:45:02(102, 全窗唯一非 null; 左侧停机洞 + 右侧开放零游程读侧未交付均 null), 右沿 140;
// 修订前判据在 started < 链末桶覆盖端(104) 处恒返回 null(现场 04:45:40 帧零提示的机制)
const seamFrame = new Array(30).fill(null);
seamFrame[11] = mkP(102, 0, 0);
eq("重启缝 实测帧 首采即链末桶->提示(旧口径恒 null)", _qbSeamHint(seamFrame, 2, { server_started_at: 101 }), { startedAt: 101 });
eq("重启缝 实测帧 边界 恰在链末前一桶起点->提示", _qbSeamHint(seamFrame, 2, { server_started_at: 100 }), { startedAt: 100 });
eq("重启缝 实测帧 早一桶宽->null", _qbSeamHint(seamFrame, 2, { server_started_at: 99 }), null);

// —— schema=2 显式空值点形态(26-11-18-0037 阶段 3): 链末按**列值**判(空值点不算观测),
//    右沿 = 末点真值 t(旧等距外推 (n-last)*interval 退役; 旧契约末桶无 t 时承袭外推) ——
const seamPts2 = [mkP(100, 5, 5), mkP(130, 6, 6), GP(160), GP(190), GP(220)];
eq("重启缝(schema=2) 尾部显式空值点 + 重启贴近链末->提示", _qbSeamHint(seamPts2, 30, { server_started_at: 178 }), { startedAt: 178 });
eq("重启缝(schema=2) 边界 恰在末点真值 t(右沿)->提示", _qbSeamHint(seamPts2, 30, { server_started_at: 220 }), { startedAt: 220 });
eq("重启缝(schema=2) 晚于末点真值 t->null(链在重启前已断/重启尚未产生观测, 断连走徽标面)", _qbSeamHint(seamPts2, 30, { server_started_at: 250 }), null);
eq("重启缝(schema=2) 边界 恰在链末前一个组距起点->提示", _qbSeamHint(seamPts2, 30, { server_started_at: 100 }), { startedAt: 100 });
eq("重启缝(schema=2) 早于链末前一个组距->null(链确已接续)", _qbSeamHint(seamPts2, 30, { server_started_at: 99 }), null);
eq("重启缝(schema=2) 链末真值点(尾组恒真值, 链到右沿)->null", _qbSeamHint([mkP(100, 5, 5), GP(130), mkP(190, 1, 1)], 30, { server_started_at: 178 }), null);
eq("重启缝(schema=2) 链末即显式空值点->按列值判不算观测", _qbSeamHint([mkP(100, 5, 5), mkP(130, 6, 6), GP(160)], 30, { server_started_at: 145 }), { startedAt: 145 });
eq("重启缝(schema=2) 全空值点->null(空态面)", _qbSeamHint([GP(100), GP(130)], 30, { server_started_at: 178 }), null);

/* ---------- 缺口斜纹**配色 + 几何**真跑(2026-10-08 两轮) ----------
 * 用记账式假 ctx 调**真实的** AQB_QB_TRAFFIC.methods._qbDrawGaps, 断言:
 *   1. 配色: 写进画布的 strokeStyle/globalAlpha 是高对比专用令牌而非 --hairline 系极低 alpha;
 *   2. 几何: 逐 run 追加的**缺口矩形 clip** 恰好等于 [xa, xb] x [T, T+H], 且每条斜纹线段都被该
 *      矩形包含(端点 x 落在 [xa, xb])—— 钉死"斜纹铺成竖矩形"的语义: 若有人删掉 per-run clip
 *      (退回只裁绘图区), 斜带(宽 H 的平行四边形)的端点会越出 [xa, xb], 断言立刻变红。
 * 这条电池的价值: 把"颜色够不够看得见""斜纹落在哪"从"读源码字符串"升级为"实跑取真值并做数值/
 * 几何判定" —— 静态锚可能被同步改掉, 数值下界与几何包含判定不会。 */
function _mkCtx2() {
  const noop = () => {};
  return {
    style: null, alpha: null, segCount: 0, _x0: 0,
    clips: [], _pendingRect: null, _segs: [],
    save: noop, restore: noop, beginPath: noop, setLineDash: noop,
    rect(x, y, w, h) { this._pendingRect = { x, y, w, h }; },
    clip() { if (this._pendingRect) this.clips.push(this._pendingRect); },
    moveTo(x, y) { this._sx = x; },
    lineTo(x, y) { this.segCount++; this._segs.push([this._sx, x]); },
    stroke() {},
    set strokeStyle(v) { this.style = v; },
    get strokeStyle() { return this.style; },
    set globalAlpha(v) { this.alpha = v; },
    get globalAlpha() { return this.alpha; },
    set lineWidth(v) {}, get lineWidth() { return 1; },
  };
}
(function () {
  const AQB2 = global.window.AQB_QB_TRAFFIC;
  const fn = AQB2 && AQB2.methods && AQB2.methods._qbDrawGaps;
  ok("_qbDrawGaps 可取(配色电池)", !!fn);
  if (!fn) return;
  const xs2 = [0, 60, 120, 180, 240];
  const ctx2 = _mkCtx2();
  const u2 = {
    data: [xs2, [5, 5, null, null, 5], [5, 5, null, null, 5]],
    bbox: { left: 50, top: 17, width: 825, height: 233 },
    ctx: ctx2,
    valToPos: (v) => (xs2.indexOf(v) / 4) * 825,
  };
  /* tk.gap = 高对比专用令牌值; tk.grid = 旧的 --hairline 极低 alpha 值 —— 必须选前者 */
  fn.call({ _qbCanvasScale: (uu) => { uu.ctx.save(); return 1; } }, u2,
    { grid: "rgba(255,255,255,.055)", gap: "rgba(255,255,255,.22)" });
  eq("斜纹取 gap 专用令牌(不取 --hairline)", ctx2.style, "rgba(255,255,255,.22)");
  eq("斜纹不再叠 globalAlpha 折半", ctx2.alpha, 1);
  ok("斜纹确实画了线段(>0 条)", ctx2.segCount > 0);
  /* 数值下界: 令牌 alpha 必须 >= 0.15(--hairline 系 0.055 量级的 3 倍以上才算"看得见") */
  const m2 = /rgba\(\s*[\d.]+\s*,\s*[\d.]+\s*,\s*[\d.]+\s*,\s*([\d.]+)\s*\)/.exec(
    "rgba(255,255,255,.22)");
  ok("专用令牌 alpha 量级 >= 0.15(0.05 级别等同不可见)", m2 && parseFloat(m2[1]) * ctx2.alpha >= 0.15);

  // ---- 几何: per-run 缺口矩形 clip + 扫线覆盖 ----
  // 注: 真实 ctx 的 clip 是**画布操作**, 不会改写我们记账到的原始端点 —— 故原始 moveTo/lineTo
  // 端点本就会越出 [xa, xb](越界部分由 canvas clip 收掉)。几何正确性由两点钉死:
  //   1. per-run 缺口矩形 clip 存在且 == [xa, xb] x [T, T+H](删掉它即退回"只裁绘图区"= 平行四边形缺陷);
  //   2. 扫线范围**覆盖**缺口带(有线段右下端 >= xb, 有线段左上端 <= xa)—— 保证裁剪后左/右竖直边都铺满, 无半边留白。
  const xa = 50 + (xs2.indexOf(120) / 4) * 825;   // 缺口 = 桶 2..3
  const xb = 50 + (xs2.indexOf(180) / 4) * 825;
  const T = 17, H = 233;
  const gapClips = ctx2.clips.filter((c) => Math.abs(c.x - xa) < 1e-6 && Math.abs(c.w - (xb - xa)) < 1e-6
    && Math.abs(c.y - T) < 1e-6 && Math.abs(c.h - H) < 1e-6);
  ok("存在逐 run 缺口矩形 clip(ctx.rect(xa, T, xb-xa, H))", gapClips.length >= 1);
  ok("缺口矩形 clip 与绘图区 clip 并存(外层仍收在绘图区)",
    ctx2.clips.some((c) => Math.abs(c.w - 825) < 1e-6));
  const segs = ctx2._segs || [];
  // 扫线覆盖: 每条线段 = [左上端 x0, 右下端 x1](x0 = x-H, x1 = x); 需有 x1 >= xb(右端铺满)
  // 且有 x0 <= xa(左端铺满)。
  ok("扫线覆盖缺口左边界(有线段左上端 <= xa)", segs.some((s) => s[0] <= xa + 1e-6));
  ok("扫线覆盖缺口右边界(有线段右下端 >= xb)", segs.some((s) => s[1] >= xb - 1e-6));
  // 扫线步长恒定 8px(斜纹间距), 且每条线段水平跨度 = H(45 度硬约束)
  ok("每条斜纹线段跨度 = H(45 度)", segs.every((s) => Math.abs((s[1] - s[0]) - H) < 1e-6));
})();

(function () {
  /* ---------- 缺口斜纹**只给数据链中段**(2026-10-30) ----------
   * 斜纹是「中断」的视觉记号; 链外的空白(首次采样之前 / 最后一次之后 / 全帧无观测)同样是
   * 「不知道原因的没有数据」, 铺斜纹等于在视觉上重复一遍 tooltip 已纠掉的归因错误。
   * 用同一份记账式假 ctx 实跑真 _qbDrawGaps, 断言那些段**一笔都没画**。 */
  const fn3 = global.window.AQB_QB_TRAFFIC && global.window.AQB_QB_TRAFFIC.methods._qbDrawGaps;
  ok("_qbDrawGaps 可取(区段电池)", !!fn3);
  if (!fn3) return;
  const xs3 = [0, 60, 120, 180];
  const paint = (up, dl) => {
    const c = _mkCtx2();
    fn3.call({ _qbCanvasScale: (z) => { z.ctx.save(); return 1; } }, {
      data: [xs3, up, dl],
      bbox: { left: 50, top: 17, width: 825, height: 233 },
      ctx: c,
      valToPos: (v) => (xs3.indexOf(v) / 3) * 825,
    }, { grid: "rgba(255,255,255,.055)", gap: "rgba(255,255,255,.22)" });
    return c;
  };
  const head = paint([null, null, 5, 6], [null, null, 5, 6]);     // 链首之前的空白
  ok("链首之外的空白不铺斜纹(0 条线段)", head.segCount === 0);
  ok("链首之外不落逐 run 缺口 clip", head.clips.length === 0);
  const tail = paint([5, 6, null, null], [5, 6, null, null]);     // 链尾之后的空白
  ok("链尾之外的空白不铺斜纹(0 条线段)", tail.segCount === 0);
  const none = paint([null, null, null, null], [null, null, null, null]);
  ok("全帧无观测不铺斜纹(0 条线段)", none.segCount === 0);
  const inner = paint([5, null, null, 6], [5, null, null, 6]);    // 链中间的洞
  ok("链中间的洞照旧铺斜纹", inner.segCount > 0);
  ok("链中间的洞仍落逐 run 缺口 clip", inner.clips.length >= 2);
})();

(function () {
  /* ---------- 限速分段(plan 26-10-12-0535 D4/D7)真跑: _qbLimitSegs/_qbLimitAt ----------
   * 用真实的模块级纯函数断言: 每段几何(区间/末段到 tEnd)/退化段不画/悬停二分取值
   * (含记录起点前 null)。若有人把分段改回单值画满整窗, 本电池立刻红。 */
  ok("_qbLimitSegs 可取", typeof _qbLimitSegs === "function");
  ok("_qbLimitAt 可取", typeof _qbLimitAt === "function");
  const EV = [[100, 1024, 2048], [200, 0, 4096], [300, 512, 512]];
  eq("分段几何: 每段 = 相邻事件区间", _qbLimitSegs(EV, 400),
    [{ t0: 100, t1: 200, up: 1024, down: 2048 }, { t0: 200, t1: 300, up: 0, down: 4096 }, { t0: 300, t1: 400, up: 512, down: 512 }]);
  eq("分段: 末段延伸到 tEnd", _qbLimitSegs(EV.slice(0, 1), 250), [{ t0: 100, t1: 250, up: 1024, down: 2048 }]);
  eq("分段: 空事件空段", _qbLimitSegs([], 400), []);
  eq("分段: 非法输入空段", _qbLimitSegs(null, 400), []);
  eq("分段: tEnd 非法空段", _qbLimitSegs(EV, 0), []);
  eq("分段: 越出右沿的退化段不画", _qbLimitSegs([[500, 1, 1]], 400), []);
  eq("悬停二分: 取 <= ts 最近事件", _qbLimitAt(EV, 250), [0, 4096]);
  eq("悬停二分: 精确命中", _qbLimitAt(EV, 200), [0, 4096]);
  eq("悬停二分: 记录起点前 null(D5 不猜)", _qbLimitAt(EV, 50), null);
  eq("悬停二分: 空事件 null", _qbLimitAt([], 100), null);
  eq("悬停二分: 末事件之后仍取末值", _qbLimitAt(EV, 999), [512, 512]);
})();
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""

# _QB_SCOPES 是模块级 `const`, sloppy 模式下的直接 eval 不会把它漏到外层作用域(只有 function/var
# 声明会漏) —— 故这里用 `new Function(源码 + "return _QB_SCOPES;")` 把它从函数体内部取出来,
# 再对三个作用域的 `stale` 谓词喂真值上下文做**行为**断言(不读源码字符串)。
_NODE_QB_SCOPE_STALE_PROBE = r"""
const fs = require("fs");
global.window = {};
const src = fs.readFileSync(process.argv[1], "utf8");
const SCOPES = new Function(src + "\nreturn _QB_SCOPES;")();
const checks = [];
const ok = (n, cond) => checks.push([n, !!cond]);

/* stale 谓词语义(见 qb_traffic_chart.js 文件头): stale=true = 在途响应**已过期** -> 丢弃
 * (不落袋 + loading 不清)。故「本图正在被看」必须 stale=false, 其余一律 stale=true。
 * 2026-10-12 修: W2–W6 机械改名把 torrent/group 两处 `!(...)` 写成 `!!(...)`, 语义整个翻转
 * (恰在本图活跃时判过期) -> 数据永不落袋、loading 卡死 -> 种子流量页签恒停「正在加载…」。
 * 本电池就是那个漏网的运行时判据: 取反写反(单/双 bang 互换)立刻红。 */
const G = (over) => Object.assign(
  { drawer: { open: true, scope: "global" }, drawerIsTraffic: true, drawerIsSeed: false, page: "groups" },
  over || {});
ok("global: 正看全局图 stale=false(数据必须落袋)", SCOPES.global.stale(G()) === false);
ok("global: 已切到分组图 stale=true(旧响应丢弃)",
  SCOPES.global.stale(G({ drawer: { open: true, scope: "group" } })) === true);
ok("global: 面板已关 stale=true", SCOPES.global.stale(G({ drawer: { open: false, scope: "global" } })) === true);

const H = "a".repeat(40);
const T = (over) => Object.assign(
  { drawer: { open: true, tab: "traffic", hash: H }, drawerIsSeed: true, qbTrafficOn: true }, over || {});
ok("torrent: 正看该种子流量页签 stale=false(本次报障点: 恒 true 即卡在加载态)",
  SCOPES.torrent.stale(T(), H) === false);
ok("torrent: 已换目标(hash 不符) stale=true", SCOPES.torrent.stale(T(), "b".repeat(40)) === true);
ok("torrent: 已切到别的页签 stale=true",
  SCOPES.torrent.stale(T({ drawer: { open: true, tab: "general", hash: H } }), H) === true);
ok("torrent: 面板已关 stale=true",
  SCOPES.torrent.stale(T({ drawer: { open: false, tab: "traffic", hash: H } }), H) === true);
ok("torrent: 非种子形态(流量形态) stale=true",
  SCOPES.torrent.stale(T({ drawerIsSeed: false }), H) === true);
ok("torrent: 功能未启用 stale=true", SCOPES.torrent.stale(T({ qbTrafficOn: false }), H) === true);

const K = "Z3JvdXA";  // 分组 key(base64url 形态, 内容无关)
const R = (over) => Object.assign(
  { drawer: { open: true, scope: "group" }, drawerIsTraffic: true, qbGroupKey: K, qbTrafficOn: true },
  over || {});
ok("group: 正看分组流量图 stale=false", SCOPES.group.stale(R(), K) === false);
ok("group: 已换分组 stale=true", SCOPES.group.stale(R(), "other") === true);
ok("group: 面板已关 stale=true", SCOPES.group.stale(R({ drawer: { open: false, scope: "group" } }), K) === true);
ok("group: 已切到全局图 stale=true",
  SCOPES.group.stale(R({ drawer: { open: true, scope: "global" } }), K) === true);

/* active 与 stale 必须**同向**: active=true(该图应显示/可拉)时 stale 必须=false —— 两谓词
 * 若各自漂移(本次根因), 这一条把「图该显示但数据被判过期」的组合直接钉死。 */
ok("同向性: global active 时 stale=false",
  !SCOPES.global.active(G()) || SCOPES.global.stale(G()) === false);
ok("同向性: torrent active 时 stale=false",
  !SCOPES.torrent.active(T()) || SCOPES.torrent.stale(T(), H) === false);
ok("同向性: group active 时 stale=false",
  !SCOPES.group.active(R()) || SCOPES.group.stale(R(), K) === false);

/* ---------- 消费端真跑: _qbLoad 落袋 + loading 复位(用户可见症状的判据) ----------
 * 只钉谓词还不够 —— 真正让用户看到「加载不出来」的是 _qbLoad 里 stale=true 触发的
 * 「数据不落袋 + loading 不复位 + 早退不建图」。这里用真实的方法体配一个假 vm 跑一遍,
 * 断言成功响应确实落进 qbTorrentData/qbGroupData 且 loading 归位(即图会画)。 */
const M = global.window.AQB_QB_TRAFFIC.methods;
const mkVm = (scope) => ({
  qbTrafficOn: true,
  drawer: { open: true, tab: "traffic", hash: H, scope: scope === "torrent" ? undefined : "group" },
  drawerIsSeed: scope === "torrent",
  drawerIsTraffic: scope !== "torrent",
  page: "groups",
  qbGroupKey: K,
  qbTorrentWindow: "24h", qbTorrentLoading: false, qbTorrentData: null, qbTorrentError: "",
  qbGroupWindow: "24h", qbGroupLoading: false, qbGroupData: null, qbGroupError: "",
  api: async () => ({ points: [{ t: 1000, up: 10, dl: 20 }], totals: [{ up: 10, dl: 20 }], limits: [],
    meta: { interval_s: 30 } }),
  $nextTick: (fn) => { if (fn) fn(); },
  _qbChartBuild: () => {}, _qbPollResync: () => {}, _drawerDone: () => {},
  _qbStreamOnLoad: () => {},  // T4a: GET 落袋的对账基准单点(无流态零操作 —— 桩面同生产守卫)
});
(async () => {
  const vt = mkVm("torrent");
  await M._qbLoad.call(vt, "torrent");
  ok("落袋: 种子流量响应进入 qbTorrentData(非 null)", vt.qbTorrentData !== null);
  ok("落袋: 种子 loading 已复位(false)", vt.qbTorrentLoading === false);
  ok("落袋: 无错误态", vt.qbTorrentError === "");

  const vg = mkVm("group");
  await M._qbLoad.call(vg, "group");
  ok("落袋: 分组流量响应进入 qbGroupData(非 null)", vg.qbGroupData !== null);
  ok("落袋: 分组 loading 已复位(false)", vg.qbGroupLoading === false);

  console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
    failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
})();
"""


def test_frontend_qb_traffic_scope_stale_polarity():
    """流量图三挂点 stale 谓词极性守阵(2026-10-12 修「种子流量图加载不出来」)

    缺陷: W2–W6 抽屉重构的机械改名(``drawer.kind === "seed"`` -> ``drawerIsSeed``)把 torrent 与
    group 两处 ``stale`` 谓词从 ``!(...)`` 写成 ``!!(...)`` —— 取反变双重取反, 语义**整个翻转**:
    恰在本图活跃时判「响应已过期」。后果链: ``_qbLoad`` 里 ``stale=true`` -> 数据不落袋 + loading
    不复位 + 早退不建图 -> ``qbCurPending``(loading && 无数据 && 无错误)恒真 -> 种子「流量」页签
    永远停在「正在加载流量数据…」; 轮询 tick 又被 ``loading`` 卡住 -> 不会自愈。global 挂点未中招
    (仍是 ``!(...)``), 故症状只在种子/分组图。

    为什么既有守阵没拦住: 本文件对 ``_QB_SCOPES`` 的断言全是**源码字符串**级的(字段名/字面量
    在不在), 而 ``!!`` 与 ``!`` 的差别只在运行时语义 —— 静态锚对它天然失明。

    本守阵两层:
    1. **运行时行为**(node 电池, 主判据): 用 ``new Function(源码 + "return _QB_SCOPES;")`` 取出
       作用域表, 对三挂点喂「本图活跃 / 已切走 / 已关闭 / 换目标 / 功能关闭」五类真值上下文, 断言
       ``stale`` 取假/取真与契约一致, 并钉 ``active => stale === false`` 同向性;
    2. **静态极性**(无 node 兜底, 也钉书写形态): 两处 ``stale`` 谓词必须是否定式 ``!(``, ``!!(``
       形态不得回潮(本次根因的书写面)。
    """
    shared = os.path.join(STATIC_ROOT, "shared")
    js = open(os.path.join(shared, "qb_traffic_chart.js"), encoding="utf-8").read()

    # 1. 静态极性: stale 谓词是否定式(`!(`), 禁双重取反 `!!(`
    scopes = re.search(r"const _QB_SCOPES = \{\n(.*?)\n\};", js, re.S)
    assert scopes, "缺 _QB_SCOPES 作用域表(三挂点单一描述源)"
    sb = "\n" + scopes.group(1)
    for scope in ("torrent", "group"):
        seg = sb.split("\n  %s: {" % scope)[1].split("stale:")[1]
        expr = seg.split("),")[0]
        assert re.search(r"=>\s*!\(t", expr), \
            f"{scope}.stale 必须是否定式 `!(...)`(stale=true 表示响应已过期丢弃; " \
            f"写成 `!!(...)` 语义翻转 -> 图恒不加载), 实测: stale:{expr[:60]}"
        assert "!!(" not in expr, \
            f"{scope}.stale 出现双重取反 `!!(...)`(2026-10-12 事故书写形态: 恰在活跃时判过期)"

    # 2. 运行时行为(node 电池; 无 node 静默跳过, 静态极性仍已生效)
    node = shutil.which("node")
    if node:
        proc = subprocess.run(
            [node, "-e", _NODE_STDIN_WRAPPER,
             os.path.join(shared, "qb_traffic_chart.js")],
            input=_NODE_QB_SCOPE_STALE_PROBE,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace"
        )
        assert proc.returncode == 0, f"stale 极性 node 电池跑挂: {proc.stderr.strip()}"
        rep = json.loads(proc.stdout.strip().splitlines()[-1])
        assert rep["failed"] == [], f"stale 极性电池 {rep['ok']}/{rep['total']} 过, 失败: {rep['failed']}"


def test_frontend_qb_traffic_yaxis_and_annotation():
    """流量图纵轴固定模式 + 画布注解层守阵(2026-10-08, issue 26-10-07-0149 认领一并做)

    用户需求: 纵轴最大值可固定(自动 / 限速+20% / 手动 MiB/s), 峰值超出固定上限时**按峰值显示**;
    附限速虚线 + 缺口斜纹注解层(共享图面, 三挂点 + 经典/所有变体全生效)。钉住四条静默失效面:
    1. 值域语义(_qbYRange 纯函数 node 真跑): 自动 = peak*1.05(无数据回落 1); 固定上限取
       max(cap, peak*1.05) —— **上限只保底不裁剪**(峰值超上限按峰值显示, 用户拍板); 限速三
       作用域同源 = qB 全局限速上下行**较大者**(单点 _qbGlobalLimit -> speedLimitBytes);
    2. 缺口游程(_qbGapRuns node 真跑): 上下行**皆** null 才算缺口(单列 null 防御性不误判;
       schema=2 显式空值点与旧契约 null 桶转列后同判, 26-11-18-0037 阶段 3);
    3. 持久化粒度 = **三作用域各自独立**(qbYAxisStoreKey 三键, 与窗口档位的「全局单独/组种
       共用」不同); 初值 qbInitialYAxis 只认合法模式 + 正数手动值, 坏值/无存储回落默认;
    4. 接线与三皮肤成对: 切模式/改值/落盘/重排四件 + 建图 y range 走 _qbYRange(_qbYCapOf(scope))
       + draw/drawClear 两钩子画注解层(uPlot 1.6.x ctx 无 transform = 设备像素, 按 uPlot.pxRatio
       换算; 限速线只画落在可视值域内的)+ 模板控件(.qb-seg 三态 + 手动输入 + 生效上限读数) +
       CSS .qb-seg/.qb-yaxis-input 三皮肤成对。
    5. 缺口斜纹**配色**(2026-10-08 修用户报「颜色几乎不可分辨」): 斜纹色原走 tk.grid =
       --hairline(装饰性 1px 发丝线令牌, 实测 alpha 仅 0.05~0.08)再叠 globalAlpha 0.5 ⇒ 有效
       不透明度约 3%, 深浅底上**都**等于没画。守阵 = node 电池实跑 _qbDrawGaps 取真值断言
       strokeStyle 走专用令牌 --qb-gap-hatch 且不叠 alpha 折半 + 令牌量级下界 >=0.15; 静态锚
       钉令牌在三皮肤 + prism 五主题成对定义、亮主题(frost/golden)不得用白色(镜面缺陷)。
       附: 斜纹**几何**经逐条线段比对与代数验证与原式恒等, 故**不设**"位移"类锚(该说法经实测
       证伪, 设了就是假锚)。
    6. 重启缝提示(P4, plan 26-10-15-0829; 左端口径修订 2026-10-16, issue 26-10-16-0954;
       右沿改真值 t + 链末按列值判 26-11-18-0037 阶段 3): 判据单点 _qbSeamHint 纯函数 node 真跑
       (重启贴近链末 -> 提示, 含「重启后首采即链末桶」的实测帧形态 / 链到右沿或链确已接续
       (重启早于链末前一桶)或旧后端无新键 -> null, 边界含尾区起点、右沿与左端「链末桶前一桶
       起点」三点; schema=2 显式空值点形态: 显式空值点不算观测/右沿 = 末点真值 t/尾组真值点
       链到右沿 -> null/全空值点空态面 -> null) + computed qbCurSeamHint 消费单点 + drawer.html
       提示行(三挂点共用正文块一处, 文案单源, 带服务重启时刻锚 fmtTime) + null 不连线
       spanGaps:false 原样。
    7. 缺口的**区段分治**(2026-10-30, 用户报「种子添加之前的时间提示说成 qB 断联不符合实际」):
       判据 _qbChainBounds/_qbGapZone node 真跑(数据链 = 首/末个非空桶; outside = 链首之前 /
       链尾之后 / 全帧无观测, 判据**只认本帧 points**、不碰种子 added_on —— 跳检即删同 hash
       再重加且流量按 infohash 留存, 用 added_on 切一刀会把早期真实数据误判成「尚未添加」);
       斜纹只给链中段的洞(node 电池实跑 _qbDrawGaps: 链外段线段数与 clip 数皆 0, 链中段照旧
       铺), 链外空白由 tooltip 用中性文字陈述; 文案按「区段 × 作用域」收在 computed 单点
       qbCurGapText(全局态没有"种子"这一主语, 一律套「此种子」是又一次瞎编)。"""
    shared = os.path.join(STATIC_ROOT, "shared")
    js = open(os.path.join(shared, "qb_traffic_chart.js"), encoding="utf-8").read()
    state_js = open(os.path.join(shared, "state.js"), encoding="utf-8").read()
    drawer_tpl = open(os.path.join(shared, "tpl", "drawer.html"), encoding="utf-8").read()
    # W3(计划 26-10-11-2106): 档位/纵轴控件组的唯一实现住在这里(<aq-qb-ctl>)
    head_tpl = open(os.path.join(shared, "tpl", "drawer-head.html"), encoding="utf-8").read()

    # 1. 常量单点(模式清单 / 默认 / 倍率 / MiB 换算)
    assert 'const QB_YAXIS_MODES = ["auto", "limit", "manual"];' in js, "缺 QB_YAXIS_MODES 三态单点"
    assert 'QB_YAXIS_DEFAULT = "auto"' in js, "缺 QB_YAXIS_DEFAULT(初值/坏值回落)"
    assert "QB_YAXIS_LIMIT_FACTOR = 1.2" in js, "缺限速倍率 1.2 单点"
    assert "QB_YAXIS_MIB = 1024 * 1024" in js, "缺手动值 MiB 换算单点"

    # 2. 值域 + 缺口游程 node 真跑(无 node 静默跳过)
    node = shutil.which("node")
    if node:
        proc = subprocess.run(
            [node, "-e", _NODE_STDIN_WRAPPER,
             os.path.join(shared, "qb_traffic_chart.js")],
            input=_NODE_QB_YAXIS_PROBE,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace"
        )
        assert proc.returncode == 0, f"纵轴值域/缺口游程 node 电池跑挂: {proc.stderr.strip()}"
        rep = json.loads(proc.stdout.strip().splitlines()[-1])
        assert rep["failed"] == [], f"纵轴/缺口电池 {rep['ok']}/{rep['total']} 过, 失败: {rep['failed']}"

    # 3. 限速来源单点(三作用域同源): qB 全局限速上下行较大者
    lim = re.search(r"_qbGlobalLimit\(\) \{\n(.*?)\n    \},", js, re.S)
    assert lim, "缺 _qbGlobalLimit(全局限速单点)"
    lb = lim.group(1)
    assert "this.speedLimitBytes" in lb, "_qbGlobalLimit 必须取 speedLimitBytes 单点(与状态栏/速度染色同源)"
    # 2026-10-08 版式改后常驻说明区退役; D4 文案挂在统计栏悬浮说明单点(qbCurSummaryHint)
    assert "限速虚线 = 当时生效的 qB 全局限速" in js and "记录起点前不显示" in js, \
        "缺 D4 文案(限速线取值口径 + 记录起点前不显示, qbCurSummaryHint 单点)"
    assert "up" in lb and "down" in lb and "best" in lb, \
        "全局限速必须取上下行**较大者**(纵轴上下行共用一条, 取大者两条曲线都落在上限内)"

    # 4. 上限派生单点: limit = 全局限速×1.2 / manual = MiB 换算 / auto = 0(不固定)
    cap = re.search(r"_qbYCapOf\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert cap, "缺 _qbYCapOf(固定上限派生单点)"
    cb = cap.group(1)
    assert 'y.mode === "limit"' in cb and "* QB_YAXIS_LIMIT_FACTOR" in cb, "limit 模式必须 = 全局限速 ×1.2"
    assert 'y.mode === "manual"' in cb and "* QB_YAXIS_MIB" in cb, "manual 模式必须按 MiB 换算"

    # 5. 建图接线: y range 走纯函数 + 两钩子画注解层(共享图面)
    assert "y: { range: (u, dmin, dmax) => _qbYRange(dmax, this._qbYCapOf(scope)) }" in js, \
        "建图 y range 未接 _qbYRange/_qbYCapOf(固定上限不生效)"
    # S2-a 起钩子序即 I6 图层序(vendor 1.6.32 实证: drawAxes 在 Dl.axes 末尾 = 网格后、系列前):
    # drawClear = 斜纹(恒最底), drawAxes = 几何/N 层(网格后系列前), draw = 限速线 → 锚(系列之上)
    assert "drawClear: [(u) => this._qbDrawGaps(u, tk)]" in js, \
        "缺缺口斜纹 drawClear 钩子(恒最底, 与网格相互独立)"
    assert "drawAxes: [(u) => this._qbDrawFx(u, tk)]" in js, \
        "缺 fx 装饰段 drawAxes 钩子(网格之后、系列原生之前 —— 挂 drawClear 会被网格盖住, I6 层序)"
    assert "draw: [(u) => this._qbDrawLimits(u, tk), (u) => this._qbDrawFxCurveGlow(u, tk), (u) => this._qbDrawFxAnchor(u, tk)]" in js, \
        "缺限速虚线 draw 钩子(画在系列之上; 曲线辉光常驻段居中, 锚段紧随其后)"

    # 6. 重启缝提示(P4, plan 26-10-15-0829): 判据单点 + computed 消费单点 + 模板提示行
    #    (node 真跑在上面第 2 段电池里; 这里钉接线与文案单源)
    assert js.count("function _qbSeamHint") == 1, "缺/多 _qbSeamHint 判据定义(重启缝 vs 停机洞区分判据必须单点)"
    # 左端口径活性锚(issue 26-10-16-0954): 左端必须为「链末桶前一桶起点」而非链末桶覆盖端 —— 旧口径
    # 把「重启后首采已入账」形态静默漏判; 整行匹配, 改口径须同步 node 电池(判据语义由电池钉住)
    assert "if (started < chainPrevStart || started > rightEdge) return null;" in js, \
        "缺 重启缝判据左端行(chainPrevStart = 链末桶前一桶起点; 修订见 issue 26-10-16-0954)"
    seam_cmp = re.search(r"qbCurSeamHint\(\) \{\n(.*?)\n    \},", js, re.S)
    assert seam_cmp and "_qbSeamHint(d.points" in seam_cmp.group(1), \
        "缺 qbCurSeamHint computed(模板消费单点, 必须经 _qbSeamHint 判据)"
    assert 'v-if="qbCurSeamHint"' in drawer_tpl and "qb-seam" in drawer_tpl, \
        "drawer.html 缺重启缝提示行(数据接缝中, 三挂点共用正文块)"
    assert drawer_tpl.count("数据接缝中") == 1, "接缝文案必须单源(只此一处)"
    assert "fmtTime(qbCurSeamHint.startedAt)" in drawer_tpl, "接缝提示必须带服务重启时刻锚(fmtTime)"
    # 断线语义不变(P4 纪律): null 不连线与斜纹钩子原样, 提示只是追加状态行
    assert js.count("spanGaps: false") == 2, "断线语义不得变(spanGaps:false 上下载两系列都在)"
    for member in ("_qbCanvasScale(u)", "_qbDrawGaps(u, tk)", "_qbDrawLimits(u, tk)"):
        assert member in js, f"缺画布注解层成员 {member}"
    assert "uPlot.pxRatio" in js, "画布注解层必须按 uPlot.pxRatio 换算设备像素(uPlot ctx 无 transform)"
    dl = re.search(r"_qbDrawLimits\(u, tk\) \{\n(.*?)\n    \},", js, re.S)
    assert dl, "缺 _qbDrawLimits(限速虚线注解)"
    dlb = dl.group(1)
    # D4(plan 26-10-12-0535)分段化: 取值改图记录上的事件序列(不再读 speedLimitBytes 单值),
    # 段几何走纯函数, 可见性逐段(0 < v < ymax), 末段延伸到图右沿
    assert "u._qbLimits" in dlb, "_qbDrawLimits 必须取图记录上的限速事件序列(u._qbLimits, D4 分段)"
    assert "speedLimitBytes" not in dlb, "_qbDrawLimits 不得再读单点当前值(旧「单值画满整窗」回潮)"
    assert "_qbLimitSegs(" in dlb, "限速段必须走 _qbLimitSegs 纯函数(段几何 node 电池同源)"
    assert "seg.up < ymax" in dlb and "seg.down < ymax" in dlb, \
        "限速虚线可见性必须逐段判(每段每方向 0 < v < ymax)"
    assert "seg.up > 0" in dlb and "seg.down > 0" in dlb, "0(不限速)/缺值段不画"
    # 快路/建图两路都要把 limits 暂存在图记录上(否则限速变更要等整图重建才可见)
    assert js.count("prev._qbLimits =") == 1 and js.count("u._qbLimits =") == 1, \
        "limits 暂存必须同时接在 setData 快路(prev._qbLimits)与整图重建(u._qbLimits)两路"
    # D7: 悬停读数走纯函数 _qbLimitAt + 模板两支(正常/缺口)都接当时限速行
    assert "_qbLimitAt(d.limits || [], ts)" in js, "悬停读数必须走 _qbLimitAt(当时值, D7)"
    assert drawer_tpl.count('v-if="qbCurHover.lim"') == 2, \
        "当时限速行必须在正常/缺口两支 tooltip 各接一处(限速是时间真值, 缺口也读)"
    assert 'class="h-limit"' in drawer_tpl, "当时限速行缺 h-limit 类(样式挂点)"

    # 5b. 缺口斜纹**配色 + 几何**守阵(2026-10-08 两轮: 先修「颜色几乎不可分辨」, 再修「未落到
    # 正确区域 / 倾斜超出范围」)
    # 配色根因: 斜纹色原走 tk.grid = --hairline(装饰性 1px 发丝线令牌, 实测 alpha 仅 0.05~0.08),
    # 再叠 globalAlpha 0.5 ⇒ 有效不透明度约 3%, 深/亮底色上**都**等于没画。修法 = 专用高对比
    # 令牌 --qb-gap-hatch + 去掉多余的 globalAlpha 折半。
    # 几何根因(第二轮, 首轮曾误判为"颜色不可见导致无法判读落点"): 斜纹原只按底端 x 扫
    # [xa-H, xb+H] 再让外层 clip 收到**整个绘图区** —— 45 度线段水平跨度恒为 H, 并集是"宽 H 的
    # **斜向平行四边形**"(左右边界皆斜边), 缺口右段下半留白、左段上半越界到缺口左侧, 即用户报
    # 「未落到正确区域, 倾斜超出范围」。修法 = **逐 run 追加一次 clip 到缺口矩形**(见 _qbDrawGaps
    # 内「几何硬约束」注释), 斜纹被裁成以缺口区间为左右竖直边的竖矩形。
    gp = re.search(r"_qbDrawGaps\(u, tk\) \{\n(.*?)\n    \},", js, re.S)
    assert gp, "缺 _qbDrawGaps(缺口斜纹注解)"
    gb = gp.group(1)
    assert "ctx.strokeStyle = tk.gap || tk.grid;" in gb, \
        "缺口斜纹色必须走专用令牌 tk.gap(回退 tk.grid 兜底), 不得直用极低 alpha 的 tk.grid"
    assert "ctx.globalAlpha = 1;" in gb, \
        "缺口斜纹不得再叠 globalAlpha <1(--hairline 已是 0.055, 再砍半等于不可见)"
    assert "ctx.moveTo(x - H, T + H)" in gb and "ctx.lineTo(x, T)" in gb, \
        "斜纹线段必须为 (x-H, T+H) -> (x, T)(45 度, 右下角在 x)"
    assert "ctx.rect(L, T, W, H)" in gb and "ctx.clip()" in gb, \
        "缺口斜纹必须裁剪在绘图区内(两端超出部分不得越 y 轴/时间轴)"
    # 几何硬约束: 逐 run 裁到**缺口矩形** [xa, xb] x [T, T+H](把斜带裁成竖矩形)
    assert "ctx.rect(xa, T, xb - xa, H)" in gb, \
        "缺口斜纹必须逐 run 裁到缺口矩形 ctx.rect(xa, T, xb-xa, H) —— 否则 45 度斜带铺成" \
        "平行四边形: 缺口右段留白、斜边越出缺口带(用户报「未落到正确区域/倾斜超出范围」)"
    assert "if (!(xb > xa)) continue;" in gb, \
        "缺口宽度非正(退化 run)必须跳过, 不得画零宽/负宽矩形"
    tkb = re.search(r"_qbChartTokens\(\) \{\n(.*?)\n    \},", js, re.S)
    assert tkb, "缺 _qbChartTokens(建图令牌单点)"
    assert 'gap: pick("--qb-gap-hatch"' in tkb.group(1), \
        "建图令牌必须产出 gap = --qb-gap-hatch(缺口斜纹专用高对比令牌)"
    # 令牌各皮肤 + prism 五主题必须各自定义(缺一个就是那套皮肤下斜纹不可见; flux 收编 S5)
    for css, name in (
        (_ui_css_aggregate("atlas"), "atlas"),
        (_ui_css_aggregate("console"), "console"),
        (_ui_css_aggregate("prism"), "prism"),
        (_ui_css_aggregate("flux"), "flux"),
    ):
        assert "--qb-gap-hatch:" in css, f"{name} 皮肤缺 --qb-gap-hatch 令牌(缺口斜纹不可见)"
    for theme in ("ocean", "galaxy", "orbit", "frost", "golden"):
        tf = os.path.join(STATIC_ROOT, "prism", "css", "themes", f"{theme}.css")
        tt = open(tf, encoding="utf-8").read()
        assert "--qb-gap-hatch:" in tt, f"prism 主题 {theme} 缺 --qb-gap-hatch 令牌"
        # 亮主题必须用深墨色而非白色(白纹在白底/米底上等于无 —— 与深主题同式的镜面缺陷)
        if theme in ("frost", "golden"):
            hx = re.search(r"--qb-gap-hatch:\s*([^;]+);", tt).group(1)
            assert "255, 255, 255" not in hx, f"亮主题 {theme} 的斜纹色不得用白色(底纹不可见)"

    # 6. 持久化: 三作用域各自独立 + 键单点 + 初值校验 + 落盘吞异常 + 切档重排(不重取数)
    for scope, key in (
        ("global", "autoqb.ui.qbYAxisGlobal"), ("torrent", "autoqb.ui.qbYAxisTorrent"),
        ("group", "autoqb.ui.qbYAxisGroup")
    ):
        assert f'{scope}: "{key}"' in js, f"缺 {scope} 纵轴存储键(三作用域各自独立一份)"
    yk = re.search(r"function qbYAxisStoreKey\(scope\) \{\n(.*?)\n\}", js, re.S)
    assert yk and "QB_YAXIS_STORE_KEYS[scope]" in yk.group(1), "qbYAxisStoreKey 必须按 scope 单点分派"
    yi = re.search(r"function qbInitialYAxis\(scope\) \{\n(.*?)\n\}", js, re.S)
    assert yi, "缺 qbInitialYAxis(纵轴初值读取)"
    yib = yi.group(1)
    assert "localStorage.getItem(qbYAxisStoreKey(scope))" in yib and "QB_YAXIS_MODES.includes(v.mode)" in yib, \
        "初值必须读存储且只认合法模式(坏值回落默认)"
    assert "catch" in yib, "初值读取失败必须吞异常回落默认"
    ps = re.search(r"persistQbYAxis\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert ps and "localStorage.setItem(qbYAxisStoreKey(scope)" in ps.group(1) and "catch" in ps.group(1), \
        "persistQbYAxis 必须写键单点且吞写入异常(与 persistQbWindow 同纪律)"
    for sig in ("qbSetYAxisMode(mode)", "qbSetYAxisManual(v)"):
        blk = re.search(rf"{re.escape(sig)} \{{\n(.*?)\n    \}},", js, re.S)
        assert blk, f"缺 {sig}(纵轴切换入口)"
        bd = blk.group(1)
        assert "this.persistQbYAxis(s);" in bd and "this._qbChartRescale(s);" in bd, \
            f"{sig} 必须落盘 + 立即重排 y 轴(不改数据/不重建图, 重取数等于白拉一发)"
    rs = re.search(r"_qbChartRescale\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert rs and "u.setData([u.data[0], u.data[1], u.data[2]]);" in rs.group(1) \
        and 'u.setScale("x", { min: stR.anchor - stR.span, max: stR.anchor });' in rs.group(1), \
        "_qbChartRescale 必须走 setData 重算 scale + 显式锚视口重申(重跑 range 与 draw 钩子, 不重建" \
        "图 —— 旧 dropPad slice 形随单列恒等退役)"
    # 限速随主轮询变化重排(mounted 注册; 全局 mixin 必须先按 this.drawer 守卫剔除假实例)
    assert "this._qbLimitUnwatch = this.$watch(() => this._qbGlobalLimit()" in js, \
        "缺限速变化重排 watcher(长窗轮询可夹到 600s, 不重排则固定上限迟迟不生效)"
    assert "if (!this.drawer) return;" in js, \
        "mounted 注册必须先按 this.drawer 守卫剔除 BaseTransition 假实例(全局 mixin 会注入它)"

    # 7. 作用域表三挂点各持 yaxis 字段(单一描述源)
    scopes = re.search(r"const _QB_SCOPES = \{\n(.*?)\n\};", js, re.S)
    assert scopes, "缺 _QB_SCOPES 作用域表"
    sb = scopes.group(1)
    for field in ('yaxis: "qbHistYAxis"', 'yaxis: "qbTorrentYAxis"', 'yaxis: "qbGroupYAxis"'):
        assert field in sb, f"_QB_SCOPES 缺 {field}(三挂点各自独立纵轴字段)"

    # 8. state.js 三字段按 scope 取初值 + computed 单点
    for field in (
        'qbHistYAxis: qbInitialYAxis("global")', 'qbTorrentYAxis: qbInitialYAxis("torrent")',
        'qbGroupYAxis: qbInitialYAxis("group")'
    ):
        assert field in state_js, f"state.js 缺 {field}(根选项显式建字段)"
    for comp in ("qbCurYAxis()", "qbYAxisMode()", "qbYAxisManual()"):
        assert comp in js, f"缺纵轴 computed {comp}"
    # 2026-10-16(用户动议): 工具条上限读数 qbYAxisCapText(「上限 …(全局限速 ×1.2)」)随 UI 移除,
    # computed 退役不得回潮(图面自解释, 不再要常驻读数)。
    assert "qbYAxisCapText" not in js, "qbYAxisCapText 已随 2026-10-16 上限字样移除退役, 不得回潮"

    # 9. 模板控件(2026-10-16 版式改: 三挂点统一落图下统计栏 .qb-statctl, 头部不再挂控件)
    # W3(计划 26-10-11-2106): 控件组收进 <aq-qb-ctl>(**唯一实现**), 故旧口径
    # 「三态 × 2 处 = 6」改为「实现里三态各一(3) + drawer.html 零复写 + 唯一挂点接它」——
    # 覆盖强度不降反升(单点强于同源): 谁把按钮抄回 drawer.html, 下面的 == 0 与挂点断言同时判红。
    # 26-10-20-2231(R23-B-17): 纵轴三态改 <aq-seg> —— 模板不再有 3 个按钮, 判据换成
    # 「模板一处接 qbYAxisTabs + 三档合法值与文案在 JS 单点各一份」: 覆盖强度不降(谁把档位
    # 写回模板, 下面的 count == 0 与 qbYAxisTabs 投影断言同时判红), 且「加一档要改几处」从
    # 3 处(清单/文案/模板)降到 2 处(清单/文案, 同域相邻)。
    assert head_tpl.count("qbSetYAxisMode(") == 0, \
        "<aq-qb-ctl> 不应手写纵轴三态按钮(应交 <aq-seg>, 清单单点在 qbYAxisTabs)"
    assert ':items="$root.qbYAxisTabs"' in head_tpl and ':on-pick="$root.qbSetYAxisMode"' in head_tpl, \
        "<aq-qb-ctl> 纵轴三态必须吃 qbYAxisTabs + 回调 qbSetYAxisMode"
    assert re.search(r"qbYAxisTabs\(\) \{\n\s*return QB_YAXIS_MODES\.map\(", js), \
        "qbYAxisTabs 必须投影自 QB_YAXIS_MODES(合法值仍只有一份清单)"
    assert drawer_tpl.count("qbSetYAxisMode(") == 0, \
        "drawer.html 仍手写纵轴按钮(复写回潮: 控件组只有 <aq-qb-ctl> 一份实现)"
    traffic_call = re.search(r'<aq-drawer-head v-if="drawerIsTraffic"[^>]*>(.*?)</aq-drawer-head>', drawer_tpl, re.S)
    assert traffic_call and '<aq-qb-ctl>' not in traffic_call.group(1), \
        "纵轴控件不得落在流量形态头部内(2026-10-16 版式改: 三挂点统一落图下统计栏)"
    assert 'class="qb-tools"' in head_tpl and 'class="qb-seg"' in head_tpl, \
        "<aq-qb-ctl> 缺纵轴控件本体(.qb-tools/.qb-seg)"
    # 9b. **结构**守阵(数类名探不到 wrapper): <aq-qb-ctl> 必须恰两根(.qb-tabs / .qb-tools), 无 wrapper。
    # 三皮肤 CSS 的 `.qb-statctl > .qb-tabs` / `.qb-statctl > .qb-tools` 与
    # `.hist-summary > .qb-statctl` 全是**直接子选择器**(2026-10-16 起统计栏是唯一挂点,
    # 头部侧的 `.drawer-head > .qb-*` 选择器已随挂点退役删除) —— 片段被包一层
    # (任何理由的容器)即全部静默失配(类名 count 不变, 观感错版)。Vue 3 片段不留 wrapper 元素,
    # 唯二会破坏它的就是源模板里自己写一个, 故此处在源文本上钉根数。
    ctl_roots = _tpl_top_level_tags(_tpl_body(head_tpl, "tpl-aq-qb-ctl"))
    assert len(ctl_roots) == 2, (
        f"<aq-qb-ctl> 必须是**多根**片段(恰两根), 实测 {len(ctl_roots)} 根 —— "
        "包 wrapper 会隔开 .qb-statctl > .qb-tabs 这些直接子选择器, "
        "三皮肤下控件错版且无报错(静默失效)"
    )
    assert [t for t, _ in ctl_roots] == ["div", "div"], \
        "<aq-qb-ctl> 两个根必须是 div(.qb-tabs 档位 / .qb-tools 纵轴)"
    ctl_classes = [a.get("class") for _, a in ctl_roots]
    assert ctl_classes == ["qb-tabs", "qb-tools"], \
        f"<aq-qb-ctl> 两根的类必须依序为 qb-tabs/qb-tools(直接子选择器按类名命中), 实测 {ctl_classes}"
    # 头部壳片段同理: 恰一个根 <header class="drawer-head">(两形态共用一处; 再长出第二个 = 复写回潮)
    head_roots = _tpl_top_level_tags(_tpl_body(head_tpl, "tpl-aq-drawer-head"))
    assert len(head_roots) == 1 and head_roots[0][0] == "header" \
        and head_roots[0][1].get("class") == "drawer-head", \
        f"<aq-drawer-head> 必须恰一个根 <header class=\"drawer-head\">(两形态共用的唯一头部壳), 实测 {head_roots}"
    assert "v-if=\"$root.qbYAxisMode === 'manual'\"" in head_tpl \
        and "$root.qbSetYAxisManual($event.target.value)" in head_tpl, \
        "<aq-qb-ctl> 手动模式必须给输入框且 @change 走 qbSetYAxisManual(经 $root 回调根实例)"
    # 2026-10-16(用户动议): 生效上限读数(qb-tools-hint / qbYAxisCapText)已随 UI 移除, 不得回潮。
    assert "qb-tools-hint" not in head_tpl and "$root.qbYAxisCapText" not in head_tpl, \
        "纵轴工具条的上限读数字样已移除(2026-10-16), 不得回潮"
    # 2026-10-09 第 2 轮: 种子「流量」页签同款控件组改落图下统计栏(.qb-statctl; 2026-10-16 起为唯一挂点)
    stat_hdr = drawer_tpl[drawer_tpl.index('class="hist-summary"'):drawer_tpl.index('种子详情形态正文(五页签)')]
    assert 'class="qb-statctl"' in stat_hdr and '<aq-qb-ctl></aq-qb-ctl>' in stat_hdr, \
        "纵轴/档位控件组必须落在图下统计栏 .hist-summary 内(2026-10-09 第 2 轮; 2026-10-16 起为唯一挂点; W3 起经 <aq-qb-ctl>)"

    # 10. CSS 各皮肤成对(纵轴控件 + 图下统计栏控件组版式; flux 收编 S5)
    for css, name in (
        (_ui_css_aggregate("atlas"), "atlas css 聚合"),
        (_ui_css_aggregate("console"), "console css 聚合"),
        (_ui_css_aggregate("prism"), "prism css 聚合"),
        (_ui_css_aggregate("flux"), "flux css 聚合"),
    ):
        for rule in (
            ".qb-tools {",
            ".qb-seg button.active",
            ".qb-yaxis-input",
            ".hist-summary > .qb-statctl {",
        ):
            assert rule in css, f"{name} 缺 {rule}(纵轴控件/图下统计栏控件组三套 UI 必须成对改)"
        # 2026-10-16(用户动议「统计栏未对齐」): 统计栏 .hist-summary 各子项必须**垂直居中**。
        # 判据: flex 默认 align-items:stretch 把纯文本读数(「窗口 N 点」/上下载累计)拉到与
        # 控件组同高、文字贴顶(实测比中线高 3.7px), 而图例(.hs-leg)与控件组(.qb-statctl)
        # 自带 align-items:center 使内容居中 —— 三族文字因此落成三条线, 真浏览器量布局才现形
        # (类名/结构断言全绿)。三皮肤成对钉住, 只改一处即判红。
        assert re.search(r"\.hist-summary\s*\{[^}]*align-items:\s*center", css), \
            f"{name} 的 .hist-summary 缺 align-items:center(统计栏子项错行: 文本贴顶 vs 图例/控件居中)"


def test_frontend_qb_traffic_drawer_page_guard():
    r"""流量图抽屉的页面守卫(2026-10-06 修「qB 全局流量图错误地出现在设置页」)

    抽屉是 app 级 sticky 吸底的停靠面板(.drawer-dock), 而 drawerVisible 原先对流量形态无条件为真
    (口径「任意页可开」) —— 在设置页(整幅配置工作台, 自己的滚动容器铺满)面板会压住页面底部内容,
    看着像设置页自带的一块。四类**守不全就复发**的形态钉住:
    1. 可见性单点 drawerVisible: 两形态一律先挡非主内容页(page !== "groups"); **状态位不随切页翻**
       (面板 DOM 退场、抽屉状态保住 —— 回主内容页连数据/窗口选择一起回来 = 方案A W1 验收项);
    2. 轮询与建图的 active 同源守卫: 三挂点一律含 page 判据 —— 面板不在 DOM 还拉还画 = 对着空气取数
       (同 pitfalls/web-ui/dock-panel「停靠面板隐藏后轮询要随可见性收口」);
    3. 入口可达性: 状态栏按钮与全局快捷键(Ctrl+Backslash)任意页可达 —— openDrawerTraffic 必须先把页
       切回主内容页, 否则「点了没反应」(状态翻了、面板不在 DOM);
    4. 图的生命周期(state.js watch drawerVisible): Vue 的 v-if 拆装会**换掉建图宿主**, uPlot 的
       root/canvas 挂在被拆走的旧 .qb-chart-host 上且不自愈(要等下一拍轮询, 而间隔可能夹到 600s)
       ⇒ 症状「回主内容页后面板里有文字没图」—— 退场销毁图、进场补拉一发(_qbLoad 内含建图);
       种子详情支路(!s)的变体宿主回页重挂归 test_drawer_seed_reentry_variant_remount。
    5. 同目标幂等短路(2026-10-07 修「再按 Ctrl+\ 闪烁」): 抽屉已开着同一形态同一目标时重按入口
       (快捷键/状态栏钮)必须短路返回 —— 全量路径会把收图销毁 + 抽屉重建 + 首拉 loading 各闪一遍
       (pitfalls/web-ui/drawer-switch-flicker「快中间态本身就是闪」)。"""
    shared = os.path.join(STATIC_ROOT, "shared")
    js = open(os.path.join(shared, "qb_traffic_chart.js"), encoding="utf-8").read()
    state_js = open(os.path.join(shared, "state.js"), encoding="utf-8").read()
    drawer_js = read_shared("drawer.js")

    # 1. 可见性单点: 守卫在形态分支之前, 状态位不被改写
    vis = re.search(r"drawerVisible\(\) \{\n(.*?)\n    \},", drawer_js, re.S)
    assert vis, "drawer.js 缺 drawerVisible(面板可见性单点, 移动了就同步本守阵)"
    vb = vis.group(1)
    assert "if (!this.drawer.open) return false;" in vb, "抽屉可见性必须先挡 drawer.open"
    assert 'if (this.page !== "groups") return false;' in vb, \
        "drawerVisible 缺主内容页守卫(设置页会浮着一张不属于它的流量图/种子详情面板)"
    assert 'return this.viewMode === "torrents";' not in vb, \
        "种子详情不得再限种子视图(2026-10-08 计划 26-10-08-1217: 三视图共用面板, 成员行三视图同源)"
    assert re.search(r"^      return true;", vb, re.M), \
        "drawerVisible 末尾必须无条件 return true(过了主内容页守卫即显示; 形态分支已收归页面级)"
    assert "this.drawer.open = false" not in vb, \
        "可见性不得改写抽屉状态位(面板 DOM 退场 ≠ 关闭: 回主内容页状态还要回来)"

    # 2. 三挂点 active 同源守卫(轮询 tick / 建图判据同宽)
    scopes = re.search(r"const _QB_SCOPES = \{\n(.*?)\n\};", js, re.S)
    assert scopes, "qb_traffic_chart.js 缺 _QB_SCOPES 作用域表(三挂点单一描述源)"
    body = "\n" + scopes.group(1)  # 还原段首换行(正则捕获从 `  global: {` 起), 便于按段切分
    for scope in ("global", "group", "torrent"):
        seg = body.split("\n  %s: {" % scope)[1].split("stale:")[0]
        assert 'page === "groups"' in seg, \
            f"{scope} 挂点 active 缺主内容页守卫(面板已退场仍拉 /api/traffic/qb/* 且继续画不可见的图)"

    # 3. 入口可达(状态栏/快捷键任意页可达): 触发即切回主内容页
    op = re.search(r"async openDrawerTraffic\(scope, key\) \{\n(.*?)\n    \},", js, re.S)
    assert op, "qb_traffic_chart.js 缺 openDrawerTraffic(打开流量形态抽屉的单点)"
    ob = op.group(1)
    assert 'if (this.page !== "groups") this.page = "groups";' in ob, \
        "openDrawerTraffic 缺页面归一: 在设置页点状态栏入口/按 Ctrl+Backslash 会「点了没反应」"
    assert ob.index('this.page !== "groups"') < ob.index("this._stopDrawerPoll()"), \
        "页面归一必须在重置抽屉状态之前(切页会引发重排, 先于所有副作用)"

    # 5. 同目标幂等短路: 已开着同一形态同一目标(分组再比 key)时重按入口不重建(否则收图销毁+
    #    抽屉重建+首拉各闪一遍); 短路必须落在 _stopDrawerPoll 等副作用之前才算短路
    assert 'this.drawerIsTraffic' in ob and "this.qbGroupKey === key" in ob, \
        "openDrawerTraffic 缺同目标幂等短路: 再按 Ctrl+\\ 会把收图+重建+首拉各闪一遍(W6 起形态判据走单点)"
    assert ob.index('this.drawerIsTraffic') < ob.index("this._stopDrawerPoll()"), \
        "同目标短路必须在收图/重建副作用之前(落在后面 = 短路失效, 闪烁回归)"

    # 4. watch(drawerVisible): 退场销毁图 / 进场补拉重建(uPlot 宿主随 v-if 拆装被换掉)
    #    种子详情支路(!s)W7 恢复进场补挂($nextTick 等 aside 补进 DOM 再 _dtSync; 见
    #    test_drawer_seed_reentry_variant_remount 全套钉法, 此处只钉挂点存在)
    wt = re.search(r"drawerVisible\(v\) \{\n(.*?)\n    \},", state_js, re.S)
    assert wt, "state.js 缺 watch(drawerVisible)(换宿主后图不自愈 = 回页只剩文字)"
    wb = wt.group(1)
    assert "const s = this.qbCurScope;" in wb and "if (!s) {" in wb and "$nextTick(() => this._dtSync())" in wb, \
        "watcher 缺种子详情支路进场补挂(!s 分支 $nextTick -> _dtSync; W7 随变体层恢复)"
    assert "this._qbChartDestroy(s);" in wb and "this._qbReloadOnEnter(s);" in wb, \
        "drawerVisible watcher 必须退场销毁图 + 进场补拉重画(补拉内含 $nextTick 建图单点)"
    re_b = re.search(r"_qbReloadOnEnter\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert re_b, "qb_traffic_chart.js 缺 _qbReloadOnEnter(面板进场补拉单点)"
    rb = re_b.group(1)
    assert "this._qbLoad(scope);" in rb, "_qbReloadOnEnter 必须走 _qbLoad 单点(内含建图, 不另写请求)"
    assert 'this[def.loading]' in rb, \
        "_qbReloadOnEnter 缺在途不叠加守卫(打开路径已先发一发, 进场 watcher 会把首次请求翻倍)"


# node 单测探针(issue 26-10-16-0954 方案 #2; 2026-10-22 随轮询骨架改写): 加载真实 polling.js +
# qb_traffic_chart.js, 用**真骨架 + 真 _qbLoad** 驱动「在途悬挂」兜底路线 —— api 桩返回永不 settle 的
# promise(悬挂), 断言: 在途未悬挂照旧挡拍 / 悬挂(超阈值)放行且只留一条警告 / 补偿后重新计时故后续
# 照常挡拍 / 图不活跃与页面隐藏照旧跳过 / 停止后句柄摘除。无 node 静默跳过(同 _NODE_QB_TRAFFIC_PROBE)。
_NODE_QB_POLL_STALL_PROBE = r"""
const fs = require("fs");
global.window = {};
global.document = { hidden: false };
eval(fs.readFileSync(process.argv[1], "utf8"));   // polling.js(骨架)
eval(fs.readFileSync(process.argv[2], "utf8"));   // qb_traffic_chart.js
const P = window.AQB_POLL.methods;
const M = window.AQB_QB_TRAFFIC.methods;
const checks = [];
let tick = null;
global.setTimeout = (fn) => { tick = fn; return 1; };   // 捕获下一拍, 不真跑定时器
global.clearTimeout = () => {tick = null;};
const realNow = Date.now; let off = 0;
Date.now = () => realNow() + off;                       // 可控时钟: 免得真睡 30s
const warns = [];
console.warn = (...a) => { warns.push(a.join(" ")); };
const mk = (over) => {
  const t = Object.assign({
    qbTrafficOn: true,
    drawerIsTraffic: true,
    drawer: { open: true, scope: "global" },
    page: "groups",
    qbHistData: { meta: { interval_s: 30, sample_interval_s: 30 } },
    qbHistLoading: false,
    apiCalls: 0,
  }, over || {});
  t.api = () => { t.apiCalls += 1; return new Promise(() => {}); };  // 悬挂: await 永不返回
  t.startPoll = P.startPoll;
  t.stopPoll = P.stopPoll;
  t._qbPollStop = M._qbPollStop;
  t._qbPollMs = M._qbPollMs;
  t._qbLoad = M._qbLoad;
  return t;
};
const run = (t) => { M._qbPollStart.call(t, "global"); tick(); };
// 1. 在途未悬挂(刚置位): 照旧挡拍(骨架记下计时起点后 mutex 挡住)
off = 0;
let t = mk({ qbHistLoading: true });
run(t);
checks.push(["在途未悬挂照旧挡拍", t.apiCalls === 0 && warns.length === 0]);
// 2. 悬挂(起点记下后时钟跳过 60s): 放行 + 一条警告; 补偿后重新计时 => 后续拍照常挡、警告只一条
warns.length = 0;
t = mk({ qbHistLoading: true });
run(t);          // 第一拍只记起点
off = 60000;     // 时钟跳过阈值
tick();
checks.push(["悬挂放行(强制续拉)", t.apiCalls === 1 && warns.length === 1 && t.qbHistLoading === true]);
for (let i = 0; i < 5; i++) tick();
checks.push(["补偿后重新计时: 后续照常挡拍且警告只一条", t.apiCalls === 1 && warns.length === 1]);
// 3. 图不活跃(切走页面) / 页面隐藏: 照旧跳过(兜底不越界)
t = mk({ qbHistLoading: true, page: "settings" });
run(t);
checks.push(["图不活跃跳过", t.apiCalls === 0]);
global.document.hidden = true;
t = mk({ qbHistLoading: true });
run(t);
checks.push(["页面隐藏跳过", t.apiCalls === 0]);
global.document.hidden = false;
// 4. 停止收口: _qbPollStop 后句柄从表里摘掉(不再有拍)
t = mk({ qbHistLoading: false });
run(t);
t._qbPollStop("global");
checks.push(["停止后句柄摘除", !t._polls["qb:global"]]);
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""


def test_frontend_qb_traffic_load_stall_fallback():
    """流量图轮询「在途悬挂」兜底守阵(issue 26-10-16-0954-bug-webui-chart-fetch-no-timeout 方案 #2)

    故障链(2026-10-16 复验实测): loading 是单向「请求在途」标志 —— `_qbLoad` 入口无条件置 true,
    唯一复位路径是它的 finally; 请求悬挂时 finally 不执行 ⇒ 轮询 tick 的守卫(`this[def.loading]`)
    把之后每一拍都挡掉, 图表永久停在旧帧、无提示也不自愈(10-12 修的是同链另一入口: stale 谓词取反)。

    2026-10-22(issue 26-10-20-2231-refactor-fe-polling-family-dup): 兜底随轮询生命周期收进
    polling.js 骨架, 阈值常量上提为 `AQB_POLL_STALL_MS`(抽屉侧自此同口径 —— 此前同一类卡死只修了
    流量图一边)。!T4a(plan 26-11-18-0037)起 GET 轮询骨架为降级态取数路径(E7), 本守阵钉的
    stall/mutex 声明与行为面随之服务于降级态 —— 语义不变。本守阵改钉三层, 任一层被拆即红:
      1. 阈值常量 `AQB_POLL_STALL_MS` 在 polling.js(30000 = 请求级超时 15s 的两倍余量);
      2. 流量侧**声明**齐全: `stall: () => this[_QB_SCOPES[scope].loading]` + `mutex: true`
         (合体式早退 `document.hidden || this[def.loading]` 不得回潮 —— 那正是本 issue 的成因形态);
      3. 抽屉侧必有同口径兜底(`stall` + `onStall`), 否则「同一类卡死只修一边」复发。
    行为面走 node 电池真跑(无 node 静默跳过): 真骨架 + 真 `_qbLoad` + 永不 settle 的 api 桩。
    """
    shared = os.path.join(STATIC_ROOT, "shared")
    js_path = os.path.join(shared, "qb_traffic_chart.js")
    store_path = os.path.join(shared, "drawer_store.js")
    poll_path = os.path.join(shared, "polling.js")
    js = open(js_path, encoding="utf-8").read()
    store_js = open(store_path, encoding="utf-8").read()
    poll_js = open(poll_path, encoding="utf-8").read()

    m = re.search(r"^const AQB_POLL_STALL_MS = (\d+);", poll_js, re.M)
    assert m, "polling.js 缺 AQB_POLL_STALL_MS 常量(悬挂兜底阈值, 骨架单点)"
    assert int(m.group(1)) == 30000, \
        "兜底阈值应 = 请求级超时(15s)的两倍余量 30000 —— 改它必须同步本守阵与常量注释里的依据"
    assert "document.hidden || this[def.loading]" not in js, \
        "tick 跳过判据回潮成 loading 合体式 —— loading 卡死即永久挡拍(issue 26-10-16-0954 的成因)"
    assert "stall: () => this[_QB_SCOPES[scope].loading]," in js and "mutex: true," in js, \
        "流量轮询缺在途悬挂兜底声明(stall)或在途互斥(mutex)"
    # 抽屉侧同口径(2026-10-22 补的实质缺陷面): 卡死判据 + 补偿动作都在, 否则面板仍可能永久冻结
    dp = re.search(r"_startDrawerPoll\(\) \{\n(.*?)\n    \},", store_js, re.S)
    assert dp, "drawer_store.js 缺 _startDrawerPoll(结构漂移? 同步本守阵)"
    assert "stall: () => this._drawerPollStuck()," in dp.group(1) and "onStall:" in dp.group(1), \
        "抽屉页签轮询缺悬挂兜底声明 —— 同一类卡死只修了流量图一边(issue 26-10-20-2231 的实质缺陷面)"

    node = shutil.which("node")
    if node:
        proc = subprocess.run(
            [node, "-e", _NODE_STDIN_WRAPPER, poll_path, js_path],
            input=_NODE_QB_POLL_STALL_PROBE,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert proc.returncode == 0, f"悬挂兜底 node 电池跑挂: {proc.stderr.strip()}"
        report = json.loads(proc.stdout.strip().splitlines()[-1])
        assert report["failed"] == [], \
            f"悬挂兜底电池 {report['ok']}/{report['total']} 过, 失败: {report['failed']}"


# F7/F8/A7 电池(plan 26-11-15-1104): 轮询节奏 = 采样间隔全窗统一(D6) + 冷开首拍立即(D4) +
# 状态行两组值同源(A7)。真骨架(polling.js)+ 真 _qbPollMs/_qbLoad/computed 驱动; setTimeout
# 桩捕获 (fn, delay) 二元组 —— F8 的断言面就是重排 delay 本身(0 / 短重试 / 节律周期三态)。
_NODE_QB_POLL_RHYTHM_PROBE = r"""
const fs = require("fs");
global.window = {};
global.document = { hidden: false };
eval(fs.readFileSync(process.argv[1], "utf8"));   // polling.js(骨架)
eval(fs.readFileSync(process.argv[2], "utf8"));   // qb_traffic_chart.js
const P = window.AQB_POLL.methods;
const M = window.AQB_QB_TRAFFIC.methods;
const C = window.AQB_QB_TRAFFIC.computed;
const checks = [];
const ok = (n, c) => checks.push([n, !!c]);

// —— F7: _qbPollMs 读 meta.sample_interval_s(生效采样间隔)全窗统一, [1.5s,600s] 防御夹取 ——
const pollMs = (meta) => M._qbPollMs.call({ qbHistData: { meta } }, "global");
ok("F7 si=1.5 -> 1500(生产档, D6 全窗统一)", pollMs({ sample_interval_s: 1.5 }) === 1500);
ok("F7 si=30 -> 30000", pollMs({ sample_interval_s: 30 }) === 30000);
ok("F7 si=600 -> 600000(上界恰触)", pollMs({ sample_interval_s: 600 }) === 600000);
ok("F7 si=900 -> 600000(防御夹取; 旧口径吃桶宽的形态不再存在)", pollMs({ sample_interval_s: 900 }) === 600000);
ok("F7 si=0.8 -> 1500(下界夹取)", pollMs({ sample_interval_s: 0.8 }) === 1500);
ok("F7 只带 interval_s=3600(旧形状缺键) -> 30000 兜底, 不吃桶宽(旧口径会被夹成 600000)",
  pollMs({ interval_s: 3600 }) === 30000);
ok("F7 meta 缺失 -> 30000 兜底", pollMs(undefined) === 30000);
ok("F7 si 非法(0/负) -> 30000 兜底", pollMs({ sample_interval_s: 0 }) === 30000
  && pollMs({ sample_interval_s: -2 }) === 30000);

// —— A7: 状态行两组值(采样行 / beat·周期派生量)同源一致 —— 都从 sample_interval_s 来 ——
// 26-11-18-0037 阶段 3: schema=2 样本分组契约下 interval_s = 组距标称 k x si(桶面退役),
// 二值形态出「组距」; agg 段窗(D4 零改动)无 schema 键, 二值仍「桶宽」。
const mkVm = (meta) => {
  const vm = Object.assign({}, M, C, {
    qbCurScope: "global", qbHistData: { meta }, fxNow: 0, fxBeatAt: 0,
  });
  // Vue 运行时 computed 经 this.X 解析为**求值结果**; 裸合并 vm 上是函数本体 —— 把被其它
  // computed 引用的展示值钉成求值结果(qbFxSampleText 相等/缺失回落分支读 qbFxPeriodS)。
  Object.defineProperty(vm, "qbFxPeriodS", { get: () => C.qbFxPeriodS.call(vm), configurable: true });
  return vm;
};
{
  const vm = mkVm({ interval_s: 174, sample_interval_s: 1.5, schema: 2, stride: 116 });
  ok("A7 两值形态(schema=2 样本分组契约): 周期实算 1.5(与采样行同源) + 采样行「1.5 s · 组距 174.0 s」"
    + "(interval_s = 组距标称 116 x si, 桶面退役)+ beat 600ms(旧口径吃组距 174 -> beat 恒 1000 即回潮)",
    C.qbFxPeriodS.call(vm) === "1.5"
    && C.qbFxSampleText.call(vm) === "1.5 s · 组距 174.0 s"
    && C.qbFxBeatMs.call(vm) === 600);
}
{
  const vm = mkVm({ interval_s: 3600, sample_interval_s: 1.5 });
  ok("A7 两值形态(agg 段窗, D4 零改动): 无 schema 键二值仍「1.5 s · 桶宽 3600.0 s」",
    C.qbFxSampleText.call(vm) === "1.5 s · 桶宽 3600.0 s");
}
{
  const vm = mkVm({ interval_s: 30, sample_interval_s: 30 });
  ok("A7 相等形态: 采样行回落单值与周期实算逐字一致(「30.0 s」)",
    C.qbFxSampleText.call(vm) === "30.0 s" && C.qbFxPeriodS.call(vm) === "30.0");
}

// —— F8: startPoll immediate 首拍立即 + 首拍未落地短重试不落 fallback + mutex 不双发 ——
{
  const timers = [];
  let seq = 0;
  global.setTimeout = (fn, ms) => { timers.push({ fn, ms, id: ++seq }); return seq; };
  global.clearTimeout = () => {};
  const mk = (over) => {
    const t = Object.assign({
      qbTrafficOn: true, drawerIsTraffic: true, drawer: { open: true, scope: "global" },
      page: "groups", qbHistData: { meta: {} },   // 冷开: meta 未落袋 -> ms() 回 30000 fallback
      qbHistLoading: false, apiCalls: 0,
    }, over || {});
    t.api = () => { t.apiCalls += 1; return new Promise(() => {}); };  // 悬挂桩
    t.startPoll = P.startPoll;
    t.stopPoll = P.stopPoll;
    t._qbPollStop = M._qbPollStop;
    t._qbPollMs = M._qbPollMs;
    t._qbLoad = M._qbLoad;   // 真 _qbLoad(同步置 loading -> api 悬挂, 与生产时序同构)
    return t;
  };
  const opts = (t) => ({ immediate: true, ms: () => t._qbPollMs("global"),
    fn: () => t._qbLoad("global"), guard: () => true, stall: () => t.qbHistLoading, mutex: true });

  // a. immediate 首拍立即(delay 0); 非 immediate 首臂照旧 = period(主轮/抽屉调用面零变化)
  const t1 = mk();
  P.startPoll.call(t1, "qb:global", opts(t1));
  ok("F8 immediate 首拍立即(首臂 delay=0, 非 30000 fallback 干等)", timers[0].ms === 0
    && t1.apiCalls === 0);   // 尚未 fire, 只验排程形态
  timers.length = 0;
  P.stopPoll.call(t1, "qb:global");
  const t1b = mk();
  P.startPoll.call(t1b, "qb:global", Object.assign({}, opts(t1b), { immediate: false }));
  ok("F8 非 immediate 首臂 = period(30000 兜底; 旧语义不回归)", timers[0].ms === 30000);
  timers.length = 0;
  P.stopPoll.call(t1b, "qb:global");

  // b. 冷开时序: 直拉在途(loading true) -> 首拍被 mutex 挡掉不双发 + 短重试(1500)不落 30s
  const t2 = mk();
  t2.qbHistLoading = true;   // 开门直拉已发出(_qbLoad 同步置位)
  P.startPoll.call(t2, "qb:global", opts(t2));
  timers[0].fn();            // 首拍: loading true -> mutex 跳过
  ok("F8 直拉在途: 首拍被 mutex 挡掉不双发(apiCalls 0), 短重试重排 1500(不落 30000 干等)",
    t2.apiCalls === 0 && timers[1].ms === 1500);
  // c. 直拉落定(loading false) -> 重试拍真实拉数, 首拍记账清位 -> 重排回归节律周期
  t2.qbHistLoading = false;
  timers[1].fn();            // 重试拍: loading false -> 真实拉数(api 悬挂 -> loading 又 true)
  ok("F8 直拉落定后重试拍真实拉数(apiCalls 1), 首拍落地后重排回归节律周期(30000 兜底)",
    t2.apiCalls === 1 && timers[2].ms === 30000);
  // d. 首拍落地后 mutex 跳拍重排恒节律周期(短重试只在首拍未落地窗口)
  timers[2].fn();            // 下一拍: loading true -> mutex 跳过
  ok("F8 首拍落地后 mutex 跳拍重排 = 节律周期(30000)", timers[3].ms === 30000);
  P.stopPoll.call(t2, "qb:global");

  // e. 页面隐藏首拍: 跳过拉数但重排仍短间隔(回页后下一拍即续, 不落 30s)
  const t3 = mk();
  global.document.hidden = true;
  P.startPoll.call(t3, "qb:global", opts(t3));
  timers[0].fn();
  ok("F8 隐藏期首拍: 跳过拉数(apiCalls 0), 重排短间隔 1500(回页即续)",
    t3.apiCalls === 0 && timers[1].ms === 1500);
  global.document.hidden = false;
  P.stopPoll.call(t3, "qb:global");
  timers.length = 0;
}
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""


def test_frontend_qb_poll_rhythm_and_immediate_first_beat():
    """F7/F8/A7 电池(plan 26-11-15-1104): 轮询节奏 = 采样间隔全窗统一 + 冷开首拍立即 + 状态行同源

    !T4a(plan 26-11-18-0037 阶段 3 子波 2)起本电池钉的 GET 轮询骨架(_qbPollStart/_qbPollMs)
    是**降级态取数路径**(E7: SSE 主路径 _qbStreamStart 接管事件驱动判定帧, 票据满额/连续
    重连失败才回退轮询) —— 骨架语义与旧「打开期间按 si 续拉」完全一致, 本电池逐拍面不变。
    - F7/D6: _qbPollMs 读 meta.sample_interval_s(生效采样间隔)全窗统一, [1.5s,600s] 防御夹取;
      只带 interval_s 的旧形状(桶宽)不吃 —— 缺键回 30s 兜底(G-F「轮询=桶宽节律错配」的回潮钉)。
    - A7: 状态行两组值同源 —— 周期实算(qbFxPeriodS)/beat(qbFxBeatMs)与采样行(qbFxSampleText)
      都从 sample_interval_s 来; 两值形态(si=1.5/iv=174, schema=2)下 beat=600(旧口径吃组距
      174 -> beat 恒 1000 即回潮; agg 段窗无 schema 键二值仍「桶宽」, D4 零改动), 相等形态
      回落单值逐字一致。
    - F8/D4: startPoll immediate 首拍立即(delay 0); 非 immediate 调用面零变化; 冷开直拉在途
      首拍被 mutex 挡掉不双发 + 短重试(AQB_POLL_FIRST_RETRY_MS=1500)不落 30s fallback; 直拉
      落定后首拍真实执行、记账清位回归节律周期; 隐藏期首拍跳过拉数但重排仍短间隔(回页即续)。
    行为面走 node 电池真跑(真骨架 + 真 _qbPollMs/_qbLoad/computed, 无 node 静默跳过)。
    """
    shared = os.path.join(STATIC_ROOT, "shared")
    poll_path = os.path.join(shared, "polling.js")
    js_path = os.path.join(shared, "qb_traffic_chart.js")
    poll_js = open(poll_path, encoding="utf-8").read()
    js = open(js_path, encoding="utf-8").read()

    # 静态钉: 短重试常量与首拍记账在骨架; 流量侧声明 immediate
    m = re.search(r"^const AQB_POLL_FIRST_RETRY_MS = (\d+);", poll_js, re.M)
    assert m, "polling.js 缺 AQB_POLL_FIRST_RETRY_MS 常量(F8 首拍未落地窗口的短重试单点)"
    assert int(m.group(1)) == 1500, \
        "短重试应 = 采样间隔配置下限 1500(直拉落定后下一拍即回归节律, 落定前只是空转计时)"
    assert "st.first ? Math.min(st.period, AQB_POLL_FIRST_RETRY_MS) : st.period" in poll_js, \
        "骨架重排必须带首拍记账(first 未清位按短重试, 清位后节律周期 —— 删记账即回 30s 干等)"
    assert "immediate: true," in js, \
        "流量轮询缺 immediate 首拍立即声明(F8/D4)"

    node = shutil.which("node")
    if node:
        proc = subprocess.run(
            [node, "-e", _NODE_STDIN_WRAPPER, poll_path, js_path],
            input=_NODE_QB_POLL_RHYTHM_PROBE,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert proc.returncode == 0, f"节奏/首拍 node 电池跑挂: {proc.stderr.strip()}"
        report = json.loads(proc.stdout.strip().splitlines()[-1])
        assert report["failed"] == [], \
            f"节奏/首拍电池 {report['ok']}/{report['total']} 过, 失败: {report['failed']}"


# R5#192: x 轴刻度四族 + 孤点索引三态(同文件其余纯函数均有 node 电池, 唯这两处一直零执行)。
# _qbTickLabel 是 methods 上的方法(消费 this[_QB_SCOPES[scope].window]) —— 经导出面真跑;
# _QB_WINDOW_NAMES/_QB_SCOPES 是模块级 const 不随 sloppy eval 外泄, 用 new Function 取出(同
# _NODE_QB_SCOPE_STALE_PROBE 口径); _qbIsolatedIdxs 是顶层 function 声明, eval 后可直接取用。
_NODE_QB_TICK_ISOLATED_PROBE = r"""
const fs = require("fs");
global.window = {};
const src = fs.readFileSync(process.argv[1], "utf8");
eval(src);
const M = window.AQB_QB_TRAFFIC.methods;
const CST = new Function(src + "\nreturn { WN: QB_WINDOW_NAMES, SCOPES: _QB_SCOPES };")();
const checks = [];
const ok = (n, c) => checks.push([n, !!c]);
const p2 = (n) => String(n).padStart(2, "0");
const ts = 1767225600;  // 任意固定时刻; 期望值按同一 Date 本地时区现算, 与机器时区无关
const d = new Date(ts * 1000);
// 四族期望(与 _qbTickLabel 的分支一一对应; 错档 = 族与 QB_WINDOW_NAMES 对应写错, 这里逐档钉死)
const SEC = `${p2(d.getHours())}:${p2(d.getMinutes())}:${p2(d.getSeconds())}`;
const TIME = `${p2(d.getHours())}:${p2(d.getMinutes())}`;
const DATE = `${p2(d.getMonth() + 1)}-${p2(d.getDate())}`;
const MONTH = `${d.getFullYear()}-${p2(d.getMonth() + 1)}`;
const FAM = {
  "1m": SEC, "5m": SEC,
  "30m": TIME, "3h": TIME, "6h": TIME, "12h": TIME, "24h": TIME,
  "3d": DATE, "7d": DATE, "30d": DATE,
  "6mo": MONTH, "1y": MONTH, "all": MONTH,
};
ok("QB_WINDOW_NAMES 恰 13 档", CST.WN.length === 13 && CST.WN.every((w) => FAM[w] !== undefined));

const vm = { qbHistWindow: "24h", qbTorrentWindow: "24h", qbGroupWindow: "24h" };
for (const w of CST.WN) {
  vm.qbHistWindow = w;
  ok(`刻度 ${w} -> ${FAM[w]}`, M._qbTickLabel.call(vm, ts, "global") === FAM[w]);
}
// 三挂点窗口互不串: torrent 挂点读自己的窗口字段(换 global 的档不影响)
vm.qbHistWindow = "24h";
vm.qbTorrentWindow = "3d";
ok("torrent 挂点读 qbTorrentWindow(作用域窗口不串)", M._qbTickLabel.call(vm, ts, "torrent") === DATE);

// _qbIsolatedIdxs 三态(u.data = [xs, up, dl]; 断言走 up 列)
const iso = (up) => _qbIsolatedIdxs({ data: [up.map((_, i) => i), up, up] }, 1);
ok("孤点(两侧皆 null): 收点标", JSON.stringify(iso([null, 5, null, null, 7, 7, null])) === "[1]");
ok("链中/链端(任一侧非 null): 不收", JSON.stringify(iso([null, 5, 6, 7, null])) === "[]");
ok("贴边孤点(一侧出界视作 null): 收", JSON.stringify(iso([5, null, 7])) === "[0,2]");
ok("单元素系列: 收(零长线段不可见, 靠点标可见)", JSON.stringify(iso([9])) === "[0]");
ok("空系列: 空", JSON.stringify(iso([])) === "[]");
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""


def test_frontend_qb_tick_label_and_isolated_idxs():
    """R5#192: _qbTickLabel 四族 13 档逐档 + _qbIsolatedIdxs 三态 node 电池(无 node 静默跳过)"""
    shared = os.path.join(STATIC_ROOT, "shared")
    node = shutil.which("node")
    if not node:
        return
    proc = subprocess.run(
        [node, "-e", _NODE_STDIN_WRAPPER, os.path.join(shared, "qb_traffic_chart.js")],
        input=_NODE_QB_TICK_ISOLATED_PROBE,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.returncode == 0, f"刻度/孤点 node 电池跑挂: {proc.stderr.strip()}"
    report = json.loads(proc.stdout.strip().splitlines()[-1])
    assert report["failed"] == [], \
        f"刻度/孤点电池 {report['ok']}/{report['total']} 过, 失败: {report['failed']}"


def test_frontend_qb_themechange_event_pair():
    """R5#194(+R5#180): theme.js 与 qb_traffic_chart.js 的换肤事件契约成对静态锚

    事件契约: prism 主题引擎在主题变化处派发 ``autoqb:themechange``(documentElement 上),
    流量图监听同名事件整图重建(canvas 色建图时烘焙令牌值, setData 快路不换色)。
    theme.js 全文件此前零测试 —— 事件名/派发点被改名或删除时, 换肤残旧色且无测试变红。
    成对断言: 派发侧两路(手动 set + 系统明暗跟随 onSys)与监听侧一落点, 任何一侧缺失/
    改名/换 target 即红。
    """
    theme_js = open(os.path.join(STATIC_ROOT, "prism", "js", "theme.js"), encoding="utf-8").read()
    chart_js = open(os.path.join(STATIC_ROOT, "shared", "qb_traffic_chart.js"), encoding="utf-8").read()

    # 派发侧: 手动切换 set() 与系统跟随 onSys() 两路都派发, 且都落在 documentElement
    set_blk = re.search(r"set: function \(id\) \{(.*?)\n    \},", theme_js, re.S)
    assert set_blk and 'document.documentElement.dispatchEvent' in set_blk.group(1) \
        and 'CustomEvent("autoqb:themechange"' in set_blk.group(1), \
        "theme.js set(手动切换)必须在 documentElement 上派发 autoqb:themechange(流量图换肤重建契约)"
    onsys_blk = re.search(r"var onSys = function \(\) \{(.*?)\n    \};", theme_js, re.S)
    assert onsys_blk and 'document.documentElement.dispatchEvent' in onsys_blk.group(1) \
        and 'CustomEvent("autoqb:themechange"' in onsys_blk.group(1), \
        "theme.js onSys(系统明暗跟随)必须在 data-theme 实际变化时派发 autoqb:themechange" \
        "(R5#180: 只 apply 不派发 = OS 切明暗后流量图 canvas 残旧主题)"
    assert theme_js.count('CustomEvent("autoqb:themechange"') == 2, \
        "theme.js 派发点应恰两处(set + onSys); 增删派发路须同步本守阵"

    # 监听侧: 流量图监听同名事件, 且挂在同一 target(documentElement) —— 换 target 即收不到
    assert 'document.documentElement.addEventListener("autoqb:themechange"' in chart_js, \
        "qb_traffic_chart.js 必须监听 autoqb:themechange(派发在 documentElement, 挂别处收不到)"
    on_change = re.search(r"_qbOnThemeChange = \(\) => \{\n(.*?)\n        \};", chart_js, re.S)
    assert on_change and on_change.group(1).find("this._qbChartDestroy(s)") \
        < on_change.group(1).find("this._qbChartBuild(s)"), \
        "换肤处理器必须先 _qbChartDestroy 再 _qbChartBuild(canvas 色建图时烘焙, setData 快路不换色)"

    # 卸载对称(池条目 R5#181): beforeUnmount 内必须按同一引用摘监听并复位 _qbThemeBound,
    # 只挂不摘则 documentElement 持 mixin 实例引用一起泄漏(静态锚: 成对 API + 复位同在卸载点)
    unmount_blk = re.search(r"beforeUnmount\(\) \{(.*?)\n  \},", chart_js, re.S)
    assert unmount_blk, "qb_traffic_chart.js 必须有 beforeUnmount 卸载钩子"
    ub = unmount_blk.group(1)
    assert 'document.documentElement.removeEventListener("autoqb:themechange", this._qbOnThemeChange)' in ub \
        and "_qbThemeBound = false" in ub, \
        "beforeUnmount 必须对称摘除 autoqb:themechange 监听(removeEventListener + _qbThemeBound 复位)"


# ==================== SSE 主路径 node 电池 + 生命周期静态钉(T4a, plan 26-11-18-0037 阶段 3
# 子波 2; D7/D9/E1/E4/E7) ====================
# 真骨架(polling.js)+ 真图方法 + EventSource/票据桩: 开连 / seq 断档重拉 / 30s 对账 / GET 竞态
# 归并 / 降级与恢复 / 清理面 / 徽标两文案两态; 纯函数面 _qbStreamAppend(尾点替代/追加/竞态不回退/
# 预算截断)。生命周期挂钩(打开/页签/收口/登出/换窗)为 python 静态钉。无 node 静默跳过(同
# _NODE_QB_TRAFFIC 口径)。
_NODE_QB_STREAM_PROBE = r"""
const fs = require("fs");
global.window = {};
global.document = { hidden: false };
eval(fs.readFileSync(process.argv[1], "utf8"));   // polling.js(骨架)
eval(fs.readFileSync(process.argv[2], "utf8"));   // qb_traffic_chart.js
const P = window.AQB_POLL.methods;
const M = window.AQB_QB_TRAFFIC.methods;
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
// —— 桩: 定时器捕获(不真跑) / 可控墙钟 / EventSource 桩 / DOM 元素桩 ——
let timers = [];
let tseq = 0;
global.setTimeout = (fn, ms) => { const id = ++tseq; timers.push({ id, fn, ms, cleared: false, fired: false }); return id; };
global.clearTimeout = (id) => { const t = timers.find((x) => x.id === id); if (t) t.cleared = true; };
const fireOne = (ms) => {
  const t = timers.find((x) => !x.cleared && !x.fired && x.ms === ms);
  if (!t) return false;
  t.fired = true;
  t.fn();
  return true;
};
const timerArmed = (ms) => timers.some((x) => !x.cleared && !x.fired && x.ms === ms);
const realNow = Date.now; let off = 0;
Date.now = () => realNow() + off;
const nowS = () => Math.floor((realNow() + off) / 1000);
let esList = [];
global.EventSource = class {
  constructor(url) {
    this.url = url; this.closed = false; this._h = {}; this.onopen = null; this.onerror = null;
    esList.push(this);
  }
  addEventListener(t, fn) { (this._h[t] = this._h[t] || []).push(fn); }
  close() { this.closed = true; }
  emit(t, data) { (this._h[t] || []).forEach((fn) => fn({ data: JSON.stringify(data) })); }
  open() { if (this.onopen) this.onopen(); }
  fail() { if (this.onerror) this.onerror(); }
};
const flush = () => new Promise((r) => setImmediate(r));
const META = { interval_s: 30, sample_interval_s: 1.5, schema: 2, stride: 1 };
function mkVm(over) {
  const v = Object.assign({
    qbTrafficOn: true, drawerIsTraffic: true, drawer: { open: true, scope: "global" },
    page: "groups", qbHistWindow: "24h", qbHistData: null, qbHistLoading: false, qbHistError: "",
    authOk: true, apiCalls: [], apiFail: false, apiData: null,
    _qbCharts: null,
  }, over || {});
  Object.assign(v, M, { _qbChartBuild: () => {} });   // 真方法全域 + 建图桩(帧合并只验数据面)
  v.$nextTick = (fn) => { if (fn) fn(); };   // 渲染等价桩: 同步 flush(落袋/合并后当帧见数)
  v.startPoll = P.startPoll;
  v.stopPoll = P.stopPoll;
  v.api = async (path, opts) => {
    v.apiCalls.push({ path, opts: opts || {} });
    if (v.apiFail) throw new Error(v.apiFailMsg || "HTTP 503");
    if (path === "/api/events/ticket") return { ticket: "T-" + (v.ticketSeq = (v.ticketSeq || 0) + 1), ttl: 30 };
    return JSON.parse(JSON.stringify(v.apiData
      || { points: [], totals: [], limits: [], meta: META }));
  };
  return v;
}
const COL = (tEnd, n) => {
  // 造一列 n 个点(t 步进 30, 末点 t = tEnd, 升序)
  const pts = [];
  for (let i = 0; i < n; i++) pts.push({ t: tEnd - (n - 1 - i) * 30, dl: 1 + i, up: 2 + i });
  return { points: pts, totals: [], limits: [], meta: META };
};

(async () => {
  // —— A: 纯函数 _qbStreamAppend(合并语义三分支 + 预算截断 + 缓冲记账) ——
  {
    const pts = [{ t: 100, dl: 1, up: 2 }];
    const tail = [];
    ok("A1 t > 列末 -> 追加「最新测量」尾点(步进) + tail 缓冲同步登记",
      _qbStreamAppend(pts, tail, { t: 130, dl: 3, up: 4 }, 564) === true && pts.length === 2
      && pts[1].t === 130 && tail.length === 1 && tail[0].t === 130);
    ok("A2 t == 列末 -> 尾点替代(同 tick 重发/尾组刷新)",
      _qbStreamAppend(pts, tail, { t: 130, dl: 9, up: 4 }, 564) === true && pts.length === 2
      && pts[1].dl === 9 && tail.length === 1 && tail[0].dl === 9);
    ok("A3 同值重发 -> false(零变化不触发重画)",
      _qbStreamAppend(pts, tail, { t: 130, dl: 9, up: 4 }, 564) === false && pts.length === 2);
    ok("A4 t < 列末 -> 丢弃(GET 竞态纪律: 不得回退)",
      _qbStreamAppend(pts, tail, { t: 90, dl: 0, up: 0 }, 564) === false && pts[0].t === 100);
    const q = [{ t: 200, dl: null, up: null }];
    const tq = [];
    _qbStreamAppend(q, tq, { t: 230, dl: null, up: null }, 564);
    ok("A5 显式空值点透传(缺口真值, dl/up = null 原样)", q[1].dl === null && q[1].up === null);
    const big = []; const tbig = [];
    let adv = false;
    for (let i = 0; i < 600; i++) adv = _qbStreamAppend(big, tbig, { t: i * 10, dl: i, up: i }, 564) || adv;
    ok("A6 超预算(MAN_RAW 500 + 余量 64)从头截断(防御双通道同故障的无界增长)",
      big.length === 564 && big[0].t === 360 && tbig.length === 564);
    // —— A7: 保留窗头部修剪(计划 26-11-22-0858 换代, _qbStreamFrame 数据入口面): 修剪线 =
    //          视口锚 − (span_s + margin)(margin = 2×组距), 锚缺/无效回落尾点 ——
    //          视口左缘滑动期余量列, store 列与显示列恒对齐(单列恒等)——
    {
      const col = COL(1030, 11);   // t = 730..1030 步进 30(跨度 300)
      col.points = [{ t: 640, dl: 1, up: 2 }].concat(col.points);  // 头部补陈旧点(t=640, 余量线外)
      col.meta = { interval_s: 30, sample_interval_s: 1.5, schema: 2, stride: 1, span_s: 300 };
      const v = mkVm({ qbHistData: col, _qbStreams: { global: { want: true, tail: [], seq: null, lastT: 0 } } });
      let buildCalls = 0;
      v._qbChartBuild = () => { buildCalls += 1; };
      v._qbStreamFrame("global", { seq: 5, points: [{ t: 1060, dl: 9, up: 9 }] });
      // 尾点 1060 -> 保留线 1060 - (300 + 2x30) = 700: 头部 640 剪除(点列 13 -> 12), 700..730
      // 在余量区内保留(视口左缘滑动期的真实历史裁剪数据), store 列即修剪列
      ok("A7 修剪在数据入口面落地: store 列头部陈旧点剪除(首点 640 -> 730, 余量线 700 内的"
        + " 700/730 保留)+ 尾点推进(1060) + store/显示列同源(悬停索引零错位) + 建图触发",
        v.qbHistData.points.length === 12 && v.qbHistData.points[0].t === 730
        && v.qbHistData.points[11].t === 1060 && buildCalls === 1);
      const col2 = COL(1030, 11);
      col2.points = [{ t: 640, dl: 1, up: 2 }].concat(col2.points);   // META 无 span_s: 门关
      const v2 = mkVm({ qbHistData: col2, _qbStreams: { global: { want: true, tail: [], seq: null, lastT: 0 } } });
      v2._qbChartBuild = () => {};
      v2._qbStreamFrame("global", { seq: 6, points: [{ t: 1060, dl: 9, up: 9 }] });
      ok("A7 对照(无 span_s 门关, 旧后端/agg 回落): 列原样不剪(首点 640 保留, 尾点照常追加)",
        v2.qbHistData.points.length === 13 && v2.qbHistData.points[0].t === 640
        && v2.qbHistData.points[12].t === 1060);
      // —— A7b GET 落地历史保留合并行为(尾锚显式视口不变量(2)调用面, 评审轮2 minor):
      //    keepLine = 视口锚 − (span + margin) 锚优先 —— 旧列余量区真值点并入列头 ——
      {
        const col3 = COL(1030, 11);   // t = 730..1030
        col3.meta = { interval_s: 30, sample_interval_s: 1.5, schema: 2, stride: 1, span_s: 300 };
        const v3 = mkVm({ qbHistData: col3, _qbStreams: { global: { want: true, tail: [], seq: null, lastT: 0 } } });
        v3._qbChartBuild = () => {};
        // 锚领先尾(旧窗响应落袋形态): 图记录锚 = 1060(尾 1030 前方 30s)
        v3._qbCharts = { global: { root: { isConnected: true }, data: col3.points.slice(),
          _qbBeat: { raf: 0, anim: null, anchor: 1060, step: 30, span: 300, tracks: {} } } };
        const oldPts3 = [{ t: 610, dl: 1, up: 2 }, { t: 640, dl: 1, up: 2 }, { t: 670, dl: 1, up: 2 }];
        const fresh3 = { points: buildCol(1000, 4), totals: [], limits: [], meta: col3.meta };
        function buildCol(t0, n) { const a = []; for (let i = 0; i < n; i++) a.push({ t: t0 + i * 30, dl: 1, up: 2 }); return a; }
        v3.qbHistData = fresh3;   // 真实流程: _qbLoad 先整列替换再调 _qbStreamOnLoad
        v3._qbStreamOnLoad("global", fresh3, oldPts3);
        // keepLine = max(锚 1060, 尾 1090) − 300 − 60 = 730 -> 旧列 610/640/670 全线外不并入,
        // 新列 [1000..1090] 全保留 —— 锚领先尾时不产生越线并入(负样本)
        const kept3 = v3.qbHistData.points;
        ok("A7b 保留合并(锚领先尾): keepLine 按视口锚, 线外旧点不并入(负样本), 列尾推进",
          kept3.length === fresh3.points.length && kept3[0].t === 1000
          && kept3[kept3.length - 1].t === 1090);
        // 正样本: 旧列含余量区真值点(锚 1060, 线 = 1060 − 360 = 700, 旧列 700..730 并入)
        const v4 = mkVm({ qbHistData: col3, _qbStreams: { global: { want: true, tail: [], seq: null, lastT: 0 } } });
        v4._qbChartBuild = () => {};
        v4._qbCharts = { global: { root: { isConnected: true }, data: col3.points.slice(),
          _qbBeat: { raf: 0, anim: null, anchor: 1060, step: 30, span: 300, tracks: {} } } };
        const oldPts4 = [{ t: 700, dl: 1, up: 2 }, { t: 715, dl: 1, up: 2 }, { t: 670, dl: 1, up: 2 }];
        const fresh4 = { points: [{ t: 1060, dl: 1, up: 2 }], totals: [], limits: [], meta: col3.meta };
        v4.qbHistData = fresh4;   // 同上: 整列替换先行
        v4._qbStreamOnLoad("global", fresh4, oldPts4);
        const kept4 = v4.qbHistData.points;
        ok("A7b 正样本: 旧列余量区点(700/715 >= 线 700)并入列头, 线外(670)弃, 升序不破",
          kept4.length === 3 && kept4[0].t === 700 && kept4[2].t === 1060
          && kept4.every((p, i) => i === 0 || p.t > kept4[i - 1].t));
      }
    }
  }
  // —— B: 开流 wiring(票据 -> EventSource -> live) ——
  const v = mkVm();
  v.qbHistData = COL(1030, 2);
  v._qbStreamStart("global");
  await flush(); await flush(); await flush();
  ok("B1 换票一次(POST /api/events/ticket) + EventSource 以 scope&ticket 建流",
    v.apiCalls.length === 1 && v.apiCalls[0].path === "/api/events/ticket"
    && v.apiCalls[0].opts.method === "POST"
    && esList.length === 1
    && esList[0].url === "/api/traffic/qb/stream?scope=global&ticket=T-1");
  ok("B2 对账 30s + watchdog 两张骨架定时器在表(qb-acc/qb-wd)",
    !!v._polls["qb-acc:global"] && !!v._polls["qb-wd:global"] && !v._polls["qb:global"]);
  const es = esList[0];
  ok("B3 流状态 connecting(票据/握手在途)", v._qbStreams.global.state === "connecting");
  es.emit("hello", { ok: true, scope: "global" });
  ok("B3b live(hello 开流标记 —— 双源汇一)", v._qbStreams.global.state === "live"
    && v._qbStreams.global.failRun === 0);   // 握手成功不清失败计数(R2: 清零认帧不认握手)
  es.open();
  ok("B3c onopen 同源幂等(已 live 再开零变化)", v._qbStreams.global.state === "live");
  const callsR = v.apiCalls.length;
  const esR = esList.length;
  v._qbStreamResume("global");
  ok("B3d 进场核对零操作(_qbStreamResume: 流在场 want=true 直返 —— 核对丢失即拆流重建)",
    esList.length === esR && v.apiCalls.length === callsR
    && v._qbStreams.global.state === "live" && v._qbStreams.global.want === true);
  // —— C: 数据帧(首帧基线 / 尾点替代推进 / seq 断档重拉) ——
  es.emit("traffic", { seq: 1, scope: "global", points: [{ t: 1030, dl: 30, up: 40 }] });
  ok("C1 首帧基线(断档检测在基线之后) + 同 t 尾点替代(GET 组尾点被事件样本真值替代 —— 步进)",
    v._qbStreams.global.seq === 1 && v.qbHistData.points.length === 2
    && v.qbHistData.points[1].t === 1030 && v.qbHistData.points[1].dl === 30);
  es.emit("traffic", { seq: 2, scope: "global", points: [{ t: 1060, dl: 5, up: 6 }] });
  ok("C2 seq 连续 + 新样本尾点追加(每 tick 替代推进) + tail 缓冲登记",
    v._qbStreams.global.seq === 2 && v.qbHistData.points.length === 3
    && v.qbHistData.points[2].t === 1060
    && v._qbStreams.global.tail.length === 2 && v._qbStreams.global.tail[1].t === 1060);
  const callsC3 = v.apiCalls.length;
  es.emit("traffic", { seq: 9, scope: "global", points: [{ t: 1090, dl: 7, up: 8 }] });
  ok("C3 seq 断档(队列满丢弃留痕) -> seq 重基线 + 立即 GET 重拉(D9)",
    v._qbStreams.global.seq === 9 && v.apiCalls.length === callsC3 + 1
    && v.apiCalls[v.apiCalls.length - 1].path.indexOf("/api/traffic/qb/global") === 0);
  await flush(); await flush();
  ok("C3b 重拉落袋: GET 空列(无样本)时事件尾点缓冲全量归并回显示列",
    v.qbHistData.points.length === 3 && v.qbHistData.points[2].t === 1090);
  // C4 重拉节流: 3s 内重复断档不再打 GET(防断档风暴)
  const callsC4 = v.apiCalls.length;
  es.emit("traffic", { seq: 20, scope: "global", points: [{ t: 1120, dl: 1, up: 1 }] });
  ok("C4 重拉 3s 节流(断档风暴防御): 节流窗内断档只重基线不发 GET",
    v._qbStreams.global.seq === 20 && v.apiCalls.length === callsC4);
  // —— C6(评审 T4a-R3/R2): ES onerror 路径 + 失败计数语义(清零认帧不认握手) ——
  {
    const vo = mkVm();
    vo.qbHistData = COL(1030, 2);
    vo._qbStreamStart("global");
    await flush(); await flush(); await flush();
    const eo = esList[esList.length - 1];
    eo.open();
    eo.emit("traffic", { seq: 1, scope: "global", points: [{ t: 1030, dl: 1, up: 1 }] });
    ok("C6pre live 且来帧计数归零(基线)", vo._qbStreams.global.state === "live"
      && vo._qbStreams.global.failRun === 0 && vo._qbStreams.global.es === eo);
    eo.fail();
    ok("C6a ES onerror(live->retry): 关连(st.es=null) + 计失败轮 1 + 3s 换票重开定时器"
      + "(漏置 null = 双连叠加/漏汇 retry = 永不降级, 任一回归即红)",
      eo.closed === true && vo._qbStreams.global.es === null
      && vo._qbStreams.global.state === "retry" && vo._qbStreams.global.failRun === 1
      && timerArmed(3000));
    fireOne(3000); await flush(); await flush(); await flush();
    const eo2 = esList[esList.length - 1];
    eo2.open();   // 握手成功但零帧(空闪连形态)
    ok("C6b 握手成功不清失败计数(onopen 不清 —— 空闪连 0/1 振荡形态被打破, R2)",
      vo._qbStreams.global.state === "live" && vo._qbStreams.global.failRun === 1);
    eo2.fail();
    ok("C6c 空闪连第 2 轮: 计轮 2(可积累到上限降级, E7 可达性)",
      vo._qbStreams.global.failRun === 2 && vo._qbStreams.global.state === "retry");
    fireOne(3000); await flush(); await flush(); await flush();
    const eo3 = esList[esList.length - 1];
    eo3.open();
    eo3.emit("traffic", { seq: 2, scope: "global", points: [{ t: 1060, dl: 2, up: 2 }] });
    ok("C6d 来帧清零(正常瞬断形态: 流过数据后断, 重连来帧即归零不积累)",
      vo._qbStreams.global.failRun === 0 && vo._qbStreams.global.state === "live");
    eo3.fail();
    ok("C6e 瞬断后再断: 计轮从 1 起算(前轮已被帧清零)",
      vo._qbStreams.global.failRun === 1 && timerArmed(3000));
    vo._qbStreamStop("global");
  }
  // —— C6f(评审 T4a-R3): 混合计轮(票据失败 1 轮 + ES 失败 2 轮交叉)达 3 -> 降级 ——
  {
    const vp = mkVm();
    vp.apiFail = true; vp.apiFailMsg = "HTTP 503";
    vp._qbStreamStart("global");
    await flush(); await flush(); await flush();   // 票据失败轮 1
    vp.apiFail = false;
    fireOne(3000); await flush(); await flush(); await flush();   // 重开: 建流成功
    const ep = esList[esList.length - 1];
    ep.open();                                     // 握手成功(零帧, 不清轮 —— R2)
    ep.fail();                                     // ES 失败轮 2
    fireOne(3000); await flush(); await flush(); await flush();   // 重开
    const ep2 = esList[esList.length - 1];
    ep2.open();
    ep2.fail();                                    // ES 失败轮 3 -> 降级
    ok("C6f 混合计轮(票据 1 + ES 2 交叉)达 3 -> 降级 GET 轮询接管(E7)",
      vp._qbStreams.global.failRun === 3 && vp._qbStreams.global.degraded === true
      && !!vp._polls["qb:global"]);
    vp._qbStreamStop("global");
  }
  // —— C5: GET 快照晚于事件(竞态归并): t > GET 列末 t 的尾点保留, t <= 的视为已折叠 ——
  {
    const v2 = mkVm();
    v2.qbHistData = COL(1030, 2);
    v2.apiData = COL(1030, 2);   // GET 列末 t = 1030
    v2._qbStreamStart("global");
    await flush(); await flush(); await flush();
    const e2 = esList[esList.length - 1];
    e2.open();
    e2.emit("traffic", { seq: 1, scope: "global", points: [{ t: 1030, dl: 30, up: 40 }] });
    e2.emit("traffic", { seq: 2, scope: "global", points: [{ t: 1060, dl: 5, up: 6 }] });
    v2.qbHistData = JSON.parse(JSON.stringify(v2.apiData));   // 模拟 _qbLoad 落袋次序(先换数据)
    v2._qbStreamOnLoad("global", v2.apiData);                 // 再做对账归并(生产同序)
    ok("C5 GET 竞态归并: t > GET列末 的事件尾点保留(1060), t <= 的被组粒度列折叠(1030 回 GET 真值)",
      v2.qbHistData.points.length === 3 && v2.qbHistData.points[1].t === 1030
      && v2.qbHistData.points[1].dl === 2 && v2.qbHistData.points[2].t === 1060
      && v2._qbStreams.global.tail.length === 1 && v2._qbStreams.global.tail[0].t === 1060);
    ok("C5b GET 落袋 = 对账基准: pullFail 复位 + lastT 归位(取最新已知样本 ts)",
      v2._qbStreams.global.pullFail === false && v2._qbStreams.global.lastT === 1060);
  }
  // —— D: 徽标(两文案两态 / 恢复消显 / 位置同步) ——
  {
    function mkEl() {
      return {
        className: "", style: {}, textContent: "", isConnected: true, parentElement: null, children: [],
        classList: {
          _set: new Set(),
          toggle(cls, force) {
            const want = force === undefined ? !this._set.has(cls) : !!force;
            if (want) this._set.add(cls); else this._set.delete(cls);
            return want;
          },
          contains(cls) { return this._set.has(cls); },
        },
        remove() {
          if (this.parentElement) {
            const i = this.parentElement.children.indexOf(this);
            if (i >= 0) this.parentElement.children.splice(i, 1);
            this.parentElement = null;
          }
          this.isConnected = false;
        },
        appendChild(c) { c.parentElement = this; this.children.push(c); c.isConnected = true; },
      };
    }
    global.document.createElement = () => mkEl();
    const wrap = mkEl();
    const u = {
      root: { isConnected: true, querySelector: (s) => (s === ".u-wrap" ? wrap : null) },
      _wrap: wrap, bbox: { left: 60, top: 10, width: 800, height: 300 }, data: [],
      _qbScope: "global",
    };
    v._qbCharts = { global: u };
    v._qbStallBadgeEnsure(u);
    ok("D1 徽标建面: .qb-stall-badge 挂 .u-wrap(.u-wrap 末位) + 初始隐藏",
      !!u._qbStallBadge && u._qbStallBadge.className === "qb-stall-badge"
      && wrap.children[wrap.children.length - 1] === u._qbStallBadge
      && u._qbStallBadge.style.display === "none");
    v._qbStallBadgeEnsure(u);
    ok("D1b ensure 幂等(再调零操作 —— 与 _qbFxAnchorEnsure 同款纪律)",
      wrap.children.length === 1 && u._qbStallBadge === wrap.children[0]);
    const st = v._qbStreams.global;
    st.state = "live"; st.degraded = false; st.pullFail = false;
    st.lastT = nowS() - 100;   // 末样本落后墙钟 100s
    v.qbHistData.meta = Object.assign({}, META);   // si = 1.5 -> 阈值 4.5s
    v._qbStallBadgeSync(u);
    ok("D2 冻结态: 「滞后 Ns」(N = 末样本 ts vs 墙钟取整) + qb-stall-down 类不在",
      /^滞后 \d+s$/.test(u._qbStallBadge.textContent)
      && !u._qbStallBadge.classList.contains("qb-stall-down")
      && u._qbStallBadge.style.display === "");
    ok("D2b 位置 = 判定线 x(bbox 右缘 860)/绘图区顶沿(10+3) —— 尾点旁不遮菱形",
      u._qbStallBadge.style.left === "860px" && u._qbStallBadge.style.top === "13px");
    u._qbStallBadge.style.left = "keep";
    v._qbStallBadgeSync(u);
    ok("D2c 同位置重同步零改写(变值才写)", u._qbStallBadge.style.left === "keep");
    st.pullFail = true;
    v._qbStallBadgeSync(u);
    ok("D3 静默叠加对账失败 -> 升格「已断连」(两条取数路径都断) + qb-stall-down 类挂",
      u._qbStallBadge.textContent === "已断连"
      && u._qbStallBadge.classList.contains("qb-stall-down"));
    st.pullFail = false;
    st.lastT = nowS();   // 新帧到: 沉默解除
    v._qbStallBadgeSync(u);
    ok("D4 恢复(新帧到/seq 续上)徽标自动消显", u._qbStallBadge.style.display === "none");
    st.state = "retry";
    v._qbStallBadgeSync(u);
    ok("D5a 重连中(retry)-> 「已断连」(流断开且重连中)", u._qbStallBadge.textContent === "已断连");
    st.state = "live"; st.degraded = true;
    v._qbStallBadgeSync(u);
    ok("D5b 降级态 -> 「已断连」照显(E7)", u._qbStallBadge.textContent === "已断连");
    st.degraded = false; st.state = "connecting"; st.lastT = nowS() - 100;
    v._qbStallBadgeSync(u);
    ok("D5c connecting(票据/握手在途)不惊扰: 隐藏", u._qbStallBadge.style.display === "none");
    st.state = "stopped";
    v._qbStallBadgeSync(u);
    ok("D5d 流已停: 隐藏(want=false 同)", u._qbStallBadge.style.display === "none");
    // D6 静默沿立即 GET 重拉(watchdog 行为面): live + 静默超 3 x si -> 一次 GET
    // (墙钟前跳 10s: 越过 C3 重拉的 3s 节流窗 —— 本拍重拉是对账节流之外的独立通道)
    off += 10000;
    st.state = "live"; st.lastT = nowS() - 100; st.silentPull = false;
    const callsD6 = v.apiCalls.length;
    v._qbStallTick("global");
    ok("D6 静默沿(>3 x si)watchdog 立即 GET 重拉一次(D9) + silentPull 记账防重复",
      v.apiCalls.length === callsD6 + 1 && st.silentPull === true);
    v._qbStallTick("global");
    ok("D6b 同一段静默内不重复重拉(30s 对账兜周期)", v.apiCalls.length === callsD6 + 1);
    es.emit("traffic", { seq: 30, scope: "global", points: [{ t: nowS(), dl: 1, up: 1 }] });
    ok("D6c 新帧到: silentPull 复位(下一次静默重新判)", st.silentPull === false);
    // —— D7(评审 T4a-R4): pullFail 生产分支 —— 流活时对账 GET 失败(feeding 门内):
    //     pullFail 记账 + 数据不清 + 错误态不亮(回旧语义 = 对账失败闪空态一帧, 回归即红) ——
    {
      await flush(); await flush();   // D6 静默重拉的 GET 落定(loading 复位, 计时起点不叠)
      off += 10000;                   // 越过 D6 重拉的 3s 节流窗
      st.lastT = nowS();              // 静默解除基线(徽标先隐)
      v._qbStallBadgeSync(u);
      ok("D7 pre 徽标隐藏(数据面新鲜)", u._qbStallBadge.style.display === "none");
      v.apiFail = true; v.apiFailMsg = "HTTP 500";
      const dataBefore = v.qbHistData;
      const errBefore = v.qbHistError;
      v._qbReconcile("global");
      await flush(); await flush();
      ok("D7a 对账 GET 失败(feeding 门): pullFail 记账 + 显示列不清 + 错误态不亮",
        st.pullFail === true && v.qbHistData === dataBefore
        && v.qbHistError === errBefore && v.qbHistData !== null);
      st.lastT = nowS() - 100;        // 静默叠加 -> 徽标升格
      v._qbStallBadgeSync(u);
      ok("D7b 静默叠加对账失败: 徽标升格「已断连」(两条取数路径都断)",
        u._qbStallBadge.textContent === "已断连");
      v.apiFail = false;
      v.apiData = COL(2000, 3);
      v._qbStreamPullNow("global", true);   // 对账恢复(force: 生产 _qbLoad 全链)
      await flush(); await flush();
      ok("D7c 对账恢复: pullFail 复位 + 徽标退回(「已断连」升格撤销)",
        st.pullFail === false && u._qbStallBadge.textContent.indexOf("已断连") < 0);
      v.apiData = null;
    }
  }
  // —— E: 降级路径(E7: 票据 503 / 连续 3 轮失败 -> GET 轮询兜底; 60s 保守重试恢复) ——
  {
    const v3 = mkVm();
    v3.apiFail = true; v3.apiFailMsg = "HTTP 503";
    const esE = esList.length;
    v3._qbStreamStart("global");
    await flush(); await flush(); await flush();
    ok("E1 票据 503: 计失败轮 1 + 3s 换票重开定时器(照 polling.js 重试纪律)",
      v3._qbStreams.global.state === "retry" && v3._qbStreams.global.failRun === 1
      && timerArmed(3000) && esList.length === esE);   // 建流失败: 无新 ES 实例
    fireOne(3000); await flush(); await flush(); await flush();
    ok("E2 第 2 轮失败: 仍 retry(未达上限)", v3._qbStreams.global.failRun === 2
      && v3._qbStreams.global.degraded === false);
    fireOne(3000); await flush(); await flush(); await flush();
    ok("E3 连续 3 轮失败 -> 降级: GET 轮询接管(qb:global 在表) + 对账停摆 + 60s 恢复定时器",
      v3._qbStreams.global.degraded === true && v3._qbStreams.global.state === "degraded"
      && !!v3._polls["qb:global"] && timerArmed(60000));
    const callsE3 = v3.apiCalls.length;
    v3._qbReconcile("global");
    ok("E3b 降级态对账停摆(_qbStreamPullNow 的 degraded 门)", v3.apiCalls.length === callsE3);
    // 60s 重试(仍失败) -> 再走 retry -> 3 轮 -> 降级(已降级不重复拉轮询)
    fireOne(60000); await flush(); await flush(); await flush();
    fireOne(3000); await flush(); await flush(); await flush();
    fireOne(3000); await flush(); await flush(); await flush();
    fireOne(3000); await flush(); await flush(); await flush();
    ok("E4 降级恢复失败循环: 仍降级 + 轮询不重复重启(幂等)",
      v3._qbStreams.global.degraded === true && !!v3._polls["qb:global"] && timerArmed(60000));
    // 恢复: 票据/建流成功 -> live -> 降级撤销 + GET 轮询退役 + 立即对账
    v3.apiFail = false;
    v3.apiData = COL(2000, 3);
    fireOne(60000); await flush(); await flush(); await flush();
    const e3 = esList[esList.length - 1];
    e3.open();
    await flush(); await flush();
    ok("E5 流恢复: 降级撤销 + GET 轮询退役(qb:global 摘除) + 回 live",
      v3._qbStreams.global.degraded === false && v3._qbStreams.global.state === "live"
      && v3._polls["qb:global"] == null);
    ok("E5b 恢复后立即对账一次(轮询期可能积了滞后)",
      v3.apiCalls.some((c) => c.path.indexOf("/api/traffic/qb/global") === 0)
      && v3.qbHistData.points.length === 3);
    v3._qbStreamStop("global");
  }
  // —— F: 清理面(照 stopEvents 四件; 幂等) ——
  {
    // F0(评审 T4a-R6): 关流清「在挂的重试定时器」—— 先制造一轮票据失败(3s 定时器在挂)再关流
    const v7 = mkVm();
    v7.apiFail = true; v7.apiFailMsg = "HTTP 503";
    v7._qbStreamStart("global");
    await flush(); await flush(); await flush();   // 轮 1 失败 -> 3s 重试定时器在挂
    ok("F0 pre: 重试定时器确在挂(非空转前提)", timerArmed(3000)
      && v7._qbStreams.global.state === "retry");
    v7._qbStreamStop("global");
    ok("F0 关流清在挂重试定时器(fireOne 无拍可点 -> 不会再触发 connect)+ 单柄置 null + state 归位",
      !timerArmed(3000) && v7._qbStreams.global.retry === null
      && v7._qbStreams.global.state === "stopped");
    const v4 = mkVm();
    v4.qbHistData = COL(1030, 2);
    v4._qbStreamStart("global");
    await flush(); await flush(); await flush();
    const es4 = esList[esList.length - 1];
    es4.open();
    es4.emit("traffic", { seq: 1, scope: "global", points: [{ t: 1030, dl: 9, up: 9 }] });
    v4._qbStreamStop("global");
    ok("F1 关流: ES close + retry 清 + 三张定时器(qb-acc/qb-wd/qb)全收 + 状态归位",
      es4.closed === true && !timerArmed(3000) && !timerArmed(60000)
      && v4._polls["qb-acc:global"] == null && v4._polls["qb-wd:global"] == null
      && v4._polls["qb:global"] == null
      && v4._qbStreams.global.state === "stopped" && v4._qbStreams.global.want === false);
    ok("F1b 缓冲/seq/沉默基线随停流归置(重开零残留)",
      v4._qbStreams.global.tail.length === 0 && v4._qbStreams.global.seq === null
      && v4._qbStreams.global.lastT === 0 && v4._qbStreams.global.pullFail === false);
    v4._qbStreamStop("global");
    ok("F2 关流幂等(未开也安全, 重复调用零异常零变化)",
      v4._qbStreams.global.state === "stopped" && v4._qbStreams.global.want === false);
    const esBefore = esList.length;
    v4._qbStreamStart("global");
    await flush(); await flush(); await flush();
    ok("F3 重开: 先停后起(重复开连不泄漏 —— 恰一条新 ES)",
      esList.length === esBefore + 1 && v4._qbStreams.global.want === true);
    v4._qbStreamStop("global");
    // F4 目标未就绪(torrent 无 hash)不开流(防御: 空目标 URL 必 400)
    const v5 = mkVm({ drawer: { open: true, scope: "global" }, drawerIsTraffic: true });
    const esBefore5 = esList.length;
    v5._qbStreamStart("torrent");   // drawer.hash 缺失 -> stream() 给 "torrent:" -> 拒开
    ok("F4 目标未就绪(torrent 无 hash)不开流不发请求", esList.length === esBefore5
      && v5.apiCalls.length === 0);
    // F5 落票后复查(await 期间已停流): 票据到手但代际已翻(want 亦清) -> 不建流
    const esBefore6 = esList.length;
    const v6 = mkVm();
    v6._qbStreamStart("global");
    v6._qbStreamStop("global");   // await 换票期间关流(代际翻新)
    await flush(); await flush(); await flush();
    ok("F5 落票后复查(polling.js #7 同款竞态窗口 + 代际判据): 停流后落票不建流",
      esList.length === esBefore6 && v6._qbStreams.global.state === "stopped");
  }
  // —— G: 会话代际(评审 T4a-R1): stop/restart 翻代 —— 在途换票 continuation 落票即弃 ——
  {
    // a. 重开竞态(页签/抽屉在换票 RTT 内关-开): 旧 continuation 带票丢弃, 恰一条新 ES
    //    (无双建: 双建时 st.es 后写覆盖前写 = 先建 ES 永不 close 的订阅泄漏)
    const vg = mkVm();
    const esG = esList.length;
    vg._qbStreamStart("global");        // connect A 在途(换票 await)
    vg._qbStreamStop("global");         // 代际翻新 + 复位 busy 门
    vg._qbStreamStart("global");        // 新会话 connect B 在途
    await flush(); await flush(); await flush();
    ok("G1 重开竞态: 旧 continuation 带票丢弃不建流(恰一条新 ES —— 双建即泄漏)",
      esList.length === esG + 1 && vg.apiCalls.length === 2   // 两次换票都发出(旧票弃置)
      && vg._qbStreams.global.want === true && vg._qbStreams.global.gen >= 2);
    esList[esList.length - 1].open();
    ok("G1b 新会话状态完好(live 可达)", vg._qbStreams.global.state === "live");
    vg._qbStreamStop("global");
    // b. 在途重试定时器触发的 connect 被 stop 打断(同代际面)
    const vh = mkVm();
    vh.apiFail = true; vh.apiFailMsg = "HTTP 503";
    const esH = esList.length;
    vh._qbStreamStart("global");
    await flush(); await flush(); await flush();   // 轮 1 失败 -> 3s 重试定时器
    vh.apiFail = false;
    fireOne(3000);                      // 重试触发的 connect C 在途(换票 await)
    vh._qbStreamStop("global");         // 代际翻新: connect C 作废
    vh._qbStreamStart("global");        // 新会话 connect D
    await flush(); await flush(); await flush();
    ok("G2 在途重试触发的 connect 被 stop 打断: 旧 continuation 同样带票弃置(恰一条新 ES)",
      esList.length === esH + 1 && vh._qbStreams.global.want === true);
    esList[esList.length - 1].open();
    ok("G2b 新会话 live(重试路径同受代际保护)", vh._qbStreams.global.state === "live");
    vh._qbStreamStop("global");
    // c. 旧连监听器不误伤新会话(来连核验 st.es === es 三面: onerror/onopen/帧)
    const vk = mkVm();
    vk.qbHistData = COL(1030, 2);
    vk._qbStreamStart("global");
    await flush(); await flush(); await flush();
    const ek = esList[esList.length - 1];
    ek.open();
    const ghost = new global.EventSource("/api/traffic/qb/stream?scope=global&ticket=ghost");
    vk._qbStreams.global.es = ghost;    // 手工接管: 模拟新会话已建流、旧连未及 close 的窗口
    const callsK = vk.apiCalls.length;
    ek.fail();
    ok("G3 旧连 onerror: 不动新会话(st.es 保持 ghost / state 不翻 retry / 零重试定时器 / 零新请求)",
      vk._qbStreams.global.es === ghost && vk._qbStreams.global.state === "live"
      && !timerArmed(3000) && vk.apiCalls.length === callsK);
    ek.emit("traffic", { seq: 9, scope: "global", points: [{ t: 1090, dl: 7, up: 8 }] });
    ok("G3b 旧连帧: 不改写新会话显示列(合并零发生)",
      vk.qbHistData.points.length === 2 && vk.qbHistData.points[1].t === 1030);
    vk._qbStreams.global.state = "connecting";   // 模拟 ghost 会话仍在握手
    ek.open();
    ok("G3c 旧连 onopen 不改写新会话状态(仍 connecting —— 防旧连监听器改写 st)",
      vk._qbStreams.global.state === "connecting");
    vk._qbStreamStop("global");
  }
  // —— H: 隐藏渲染节流(评审 T4a-R5): 帧照常合并、建图跳过; 回场恢复 ——
  {
    const vz = mkVm();
    let builds = 0;
    vz._qbChartBuild = () => { builds += 1; };
    vz.qbHistData = COL(1030, 2);
    vz._qbStreamStart("global");
    await flush(); await flush(); await flush();
    const ez = esList[esList.length - 1];
    ez.open();
    ez.emit("traffic", { seq: 1, scope: "global", points: [{ t: 1030, dl: 9, up: 9 }] });
    ok("H1 可见态帧: 合并 + 建图照走(基线)", vz.qbHistData.points[1].dl === 9 && builds === 1);
    global.document.hidden = true;
    ez.emit("traffic", { seq: 2, scope: "global", points: [{ t: 1060, dl: 5, up: 6 }] });
    ok("H2 隐藏期帧: 合并照常(列推进)但建图跳过(渲染节流 —— 极性反转即红)",
      vz.qbHistData.points.length === 3 && vz.qbHistData.points[2].t === 1060 && builds === 1);
    global.document.hidden = false;
    ez.emit("traffic", { seq: 3, scope: "global", points: [{ t: 1090, dl: 7, up: 8 }] });
    ok("H3 回场: 建图恢复(下一帧补上渲染)", builds === 2 && vz.qbHistData.points[3].t === 1090);
    vz._qbStreamStop("global");
  }
  console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
    failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
})().catch((e) => { console.error("PROBE CRASH: " + (e && e.stack || e)); process.exit(1); });
"""


def test_frontend_qb_stream_merge_degrade_and_badge_battery():
    """SSE 主路径 node 电池 + 生命周期静态钉(T4a, plan 26-11-18-0037 阶段 3 子波 2)

    判定帧节拍源换轴(D7)后的前端事件驱动面, 行为级真跑(真骨架 + 真图方法 + 桩):
    - 合并语义(模块级 _qbStreamAppend 纯函数): t > 列末追加「最新测量」尾点(步进) / t == 列末
      尾点替代 / 同值重发 false / t < 列末丢弃(GET 竞态不得回退) / 显式空值点透传 / 超预算
      (500+64)从头截断;
    - wiring: 换票(POST /api/events/ticket)-> EventSource(?scope=&ticket=) 建流; 对账 30s +
      watchdog 两张骨架定时器; live 状态经 onopen/hello 双源; 进场核对零操作
      (_qbStreamResume: 流在场 want=true 直返, 不重连不发票 —— B3d);
    - 数据帧: 首帧基线(断档检测在基线之后, 后端契约)/ seq 连续推进 / 断档立即 GET 重拉 +
      3s 节流防断档风暴 / GET 快照晚于事件按 ts 归并(t > GET 列末保留, 其余折叠);
    - watchdog 静默沿(D9/R7): 流 live 且末样本 ts 落后墙钟超 3 x si -> 立即 GET 重拉一次
      (D6)+ silentPull 记账防同一段静默重复重拉(D6b)+ 新帧到复位(下一次静默重新判, D6c);
    - ES onerror 路径(评审 T4a-R3): live->retry 迁移全链(关连 st.es=null + 计失败轮 + 3s
      换票重开定时器, C6a)/ 空闪连计轮形态(握手成功不清计数 -> 可积累到上限, C6b/C6c)/
      正常瞬断形态(来帧清零不积累, C6d/C6e)/ 混合计轮(票据 1 + ES 2 交叉达 3 降级, C6f);
    - pullFail 生产分支(评审 T4a-R4): 流活时对账 GET 失败(feeding 门内)pullFail 记账 +
      显示列不清 + 错误态不亮(D7a)+ 静默叠加徽标升格「已断连」(D7b)+ 对账恢复复位(D7c);
    - 隐藏渲染节流(评审 T4a-R5): document.hidden 期帧照常合并但建图跳过、回场恢复(H1-H3);
    - 徽标(D3): 两文案两态(滞后 Ns = 末样本 ts vs 墙钟超 3 x si; 已断连 = retry/degraded/
      pullFail 叠加静默; connecting 不惊扰)+ 恢复自动消显 + 位置 = 判定线 x / 顶沿(变值才写);
    - 降级(E7): 票据 503 计失败轮, 连续 3 轮(3s/轮)失败 -> GET 轮询接管(qb:<scope> 骨架句柄)
      + 对账停摆 + 60s 保守重试; 恢复 = 流回来即撤销降级 + 轮询退役 + 立即对账;
    - 清理面: _qbStreamStop 收 ES/重试定时器/三张定时器/状态缓冲, 幂等; 在挂重试定时器真实
      清验(先票据失败一轮再关流, F0 —— 活流直关的空转断言不算数); 重开先停后起不泄漏;
      目标未就绪不开流; 落票后复查(await 期间已停流不建流, polling.js #7 同款 + 代际判据);
    - 会话代际(评审 T4a-R1): stop/restart 翻代 -> 在途换票 continuation 落票即弃(重开竞态
      G1 / 在途重试触发的 connect 被 stop 打断 G2 两形态, 恰一条新 ES = 双建泄漏即红)/
      旧连监听器三面核验(st.es === es: onerror 不误伤新会话 G3、旧帧不改写显示列 G3b、
      旧 onopen 不改写状态 G3c)。
    静态钉: E4 常量五件(对账 30s/静默 3 x si/重连 3s/失败上限 3/降级恢复 60s)+ _QB_SCOPES
    stream 构建器三形态 + 生命周期挂钩(打开 _qbStreamStart / 页签 _qbStreamStart("torrent") /
    _stopDrawerPoll 与 _qbTeardown 收流 / 进场 _qbStreamResume / 换窗不动流)+ 徽标接线
    (build ensure + _qbFxAnchorSync 顶部搭车 + destroy 清记录)+ CSS 单点(pointer-events:none /
    z-index 2 照 tooltip 惯例, --warn 断连色)+ 会话代际三件(stop 翻代 / connect 两处 await 后
    核验 / 四监听器来连核验)+ 失败计数单点(onopen 不清 / _qbStreamFrame 清)。无 node 静默跳过
    (同 _NODE_QB_TRAFFIC 口径)。
    """
    shared = os.path.join(STATIC_ROOT, "shared")
    poll_path = os.path.join(shared, "polling.js")
    js_path = os.path.join(shared, "qb_traffic_chart.js")
    poll_js = open(poll_path, encoding="utf-8").read()
    js = open(js_path, encoding="utf-8").read()
    store_js = open(os.path.join(shared, "drawer_store.js"), encoding="utf-8").read()
    drawer_js = read_shared("drawer.js")
    auth_js = open(os.path.join(shared, "auth.js"), encoding="utf-8").read()

    # —— E4 常量(模块常量不进配置, D5): 值漂移必须同步计划与本守阵 ——
    assert "const _QB_STREAM_RECONCILE_MS = 30000;" in js, \
        "缺对账周期常量 30s(E4: 流活着也低频 GET 全量校准, 缓冲归位组粒度)"
    assert "const _QB_STREAM_SILENCE_X = 3;" in js, \
        "缺静默阈值常量 3(E4: 静默 > 3 x si 起显「滞后 Ns」, R7 诚实等待)"
    assert "const _QB_STREAM_RETRY_MS = 3000;" in js, \
        "缺重连节奏常量 3s(照 polling.js 一次性票据换新票重开同拍)"
    assert "const _QB_STREAM_FAIL_MAX = 3;" in js, \
        "缺连续失败上限常量 3(达到即降级 GET 轮询, E7)"
    assert "const _QB_STREAM_RETRY_DEGRADE_MS = 60000;" in js, \
        "缺降级恢复重试周期常量 60s(保守侧: 降级期 GET 轮询在供数, 每分钟静默重试一次流)"
    assert "const _QB_RAW_POINTS_MAX = 500;" in js and "const _QB_STREAM_TAIL_HEADROOM = 64;" in js, \
        "缺事件尾点预算常量(MAX_RAW_POINTS 500 = §03 契约 + 64 余量; 超界从头截断防无界增长)"
    # —— _QB_SCOPES stream 构建器(与后端 _parse_scope 三形态同语法, 前端不自行编码) ——
    assert 'stream: () => "global",' in js \
        and 'stream: (t) => "torrent:" + (t.drawer.hash || ""),' in js \
        and 'stream: (t) => "group:" + (t.qbGroupKey || ""),' in js, \
        "_QB_SCOPES 缺 SSE 订阅 scope 构建器(global/torrent:<hash>/group:<key>)"
    # —— 生命周期挂钩(打开 / 页签 / 收口 / 进场 / 换窗 / 登出) ——
    od = re.search(r"async openDrawerTraffic\(scope, key\) \{\n(.*?)\n    \},", js, re.S)
    assert od and "this._qbLoad(scope);" in od.group(1) \
        and "this._qbStreamStart(scope);" in od.group(1) \
        and "this._qbPollStart(scope)" not in od.group(1), \
        "openDrawerTraffic 必须首拉 + 起 SSE 流(_qbStreamStart); GET 轮询骨架只在降级态拉起"
    assert 'this._qbLoad("torrent");' in store_js and 'this._qbStreamStart("torrent");' in store_js, \
        "drawer_store.js 流量页签分支缺首拉 + 起 SSE 流"
    assert 'this._qbPollStop("torrent");' in store_js and 'this._qbStreamStop("torrent");' in store_js, \
        "drawer_store.js _stopDrawerPoll 必须同收流量轮询与 SSE 流(页签切走/换目标/关面板即断流)"
    td = re.search(r"_qbTeardown\(\) \{\n(.*?)\n    \},", js, re.S)
    assert td and "this._qbPollStop(s);" in td.group(1) \
        and "this._qbStreamStop(s);" in td.group(1) \
        and "this._qbChartDestroy(s);" in td.group(1), \
        "_qbTeardown 必须单点收三挂点轮询 + SSE 流 + 图(closeDrawer/形态切换/登出全走这里)"
    assert "this._qbTeardown();" in drawer_js and "this._qbTeardown();" in auth_js, \
        "closeDrawer 与 _logout 必须走 _qbTeardown 单点(流随收 —— 登出不留后台流)"
    re_b = re.search(r"_qbReloadOnEnter\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert re_b and "this._qbStreamResume(scope);" in re_b.group(1) \
        and "this._qbLoad(scope);" in re_b.group(1), \
        "_qbReloadOnEnter 必须进场核对流在场(_qbStreamResume; 流活着零操作不重连)"
    sw = re.search(r"async _qbSetWindow\(scope, w\) \{\n(.*?)\n    \},", js, re.S)
    assert sw and "_qbStreamStart" not in sw.group(1) and "_qbStreamStop" not in sw.group(1), \
        "换窗不得动流(窗口是 GET 参数, 流 scope 不变 —— 换窗只首拉 + 流续)"
    # —— 徽标接线(建面/同步搭车/销毁清记录)——
    assert "this._qbStallBadgeEnsure(u);" in js and "u._qbScope = scope;" in js, \
        "建图缺徽标幂等建面(_qbStallBadgeEnsure)或图记录缺 scope 反查标记(_qbSync 点无 scope 参数)"
    fx_sync = re.search(r"_qbFxAnchorSync\(u\) \{\n(.*?)\n      const anc = u && u\._qbFxAnchors;", js, re.S)
    assert fx_sync and "this._qbStallBadgeSync(u);" in fx_sync.group(1), \
        "徽标同步必须搭车 _qbFxAnchorSync 顶部(四处几何同步点覆盖面一致; 不受 FX 门控 —— anc 早退之前)"
    assert "u._qbStallBadge = null;" in js, "_qbChartDestroy 必须清徽标图记录引用(换肤/重建零残留)"
    # —— CSS 单点(_qbChartInjectCss: pointer-events/z-index 照 tooltip 惯例 views.css .hist-tip) ——
    assert ".qb-stall-badge { position: absolute; transform: translateX(-100%); padding-right: 6px;" \
        " pointer-events: none;" in js, \
        "徽标 CSS 缺 transform 右收/pointer-events:none(悬停/FX 不受干扰)"
    assert ".qb-stall-badge.qb-stall-down { color: var(--warn); }" in js, \
        "徽标断连态缺 --warn 色分义(两文案两态的视觉面)"
    # —— 会话代际与来连核验(评审 T4a-R1)/ 失败计数单点(评审 T4a-R2)——
    assert "st.gen = (st.gen || 0) + 1;" in js, \
        "_qbStreamStop 必须翻会话代际(在途换票 continuation 落票即弃 —— 重开竞态双建即订阅泄漏)"
    assert "const myGen = st.gen || 0;" in js and js.count("if (st.gen !== myGen) return;") == 2, \
        "_qbStreamConnect 必须在换票前捕获代际且两处 await 后核验(catch 分支 + 落票后), 旧 continuation 不得建流"
    assert "es.onopen = () => { if (st.es === es)" in js \
        and 'es.addEventListener("hello", () => { if (st.es === es)' in js \
        and js.count("if (st.es !== es) return;") >= 2, \
        "onopen/hello/帧/onerror 四监听器必须核验来连 === st.es(旧连不误伤新会话也不自救)"
    fb = re.search(r"_qbStreamOnOpen\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert fb and "st.failRun = 0" not in fb.group(1), \
        "失败计数不得在 onopen 清(握手成功 ≠ 可用 —— 空闪连 0/1 振荡使 E7 降级不可达, 评审 T4a-R2)"
    frm = re.search(r"_qbStreamFrame\(scope, fr\) \{\n(.*?)\n      if \(st\.seq == null\) \{", js, re.S)
    assert frm and "st.failRun = 0;" in frm.group(1), \
        "失败计数清零单点必须在 _qbStreamFrame(本连产出过数据帧)处 —— onopen 清即 R2 回归"

    node = shutil.which("node")
    if node:
        proc = subprocess.run(
            [node, "-e", _NODE_STDIN_WRAPPER, poll_path, js_path],
            input=_NODE_QB_STREAM_PROBE,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert proc.returncode == 0, f"SSE 主路径 node 电池跑挂: {proc.stderr.strip()}"
        report = json.loads(proc.stdout.strip().splitlines()[-1])
        assert report["failed"] == [], \
            f"SSE 主路径电池 {report['ok']}/{report['total']} 过, 失败: {report['failed']}"


# ==================== F2 常驻菱形锚 node 电池 + 接缝静态钉(S2b, plan 26-11-14-1313 §03 F2/D2,
# §04 S2b 行, R3) ====================
# DOM 常驻层(.qb-fx-anchor x2 挂 .u-wrap) + CSS keyframes 2639ms(注入单点) + 四处位置同步点 +
# 画布侧菱形本体移除(anchorHalo 改 C7 新式 tipX; 曲线辉光常驻段抽独立 _qbDrawFxCurveGlow)。无 node 静默跳过(同 _NODE_QB_TRAFFIC 口径)。
_NODE_QB_FX_ANCHOR_PROBE = r"""
const fs = require("fs");
global.window = {};
const src = fs.readFileSync(process.argv[1], "utf8");
const { methods } =
  new Function(src + "\nreturn { methods: window.AQB_QB_TRAFFIC.methods };")();
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
let rafId = 0;
const rafMap = new Map();
global.requestAnimationFrame = (cb) => { rafMap.set(++rafId, cb); return rafId; };
global.cancelAnimationFrame = (id) => { rafMap.delete(id); };
let nowMs = 0;
Object.defineProperty(global, "performance", { value: { now: () => nowMs }, configurable: true });
function mkEl() {
  return {
    className: "", style: {}, isConnected: true, parentElement: null, children: [],
    classList: {
      _set: new Set(),
      toggle(cls, force) {
        const want = force === undefined ? !this._set.has(cls) : !!force;
        if (want) this._set.add(cls); else this._set.delete(cls);
        return want;
      },
      contains(cls) { return this._set.has(cls); },
    },
    remove() {
      if (this.parentElement) {
        const i = this.parentElement.children.indexOf(this);
        if (i >= 0) this.parentElement.children.splice(i, 1);
        this.parentElement = null;
      }
      this.isConnected = false;
    },
    appendChild(c) { c.parentElement = this; this.children.push(c); c.isConnected = true; },
  };
}
global.document = { hidden: false, createElement: () => mkEl() };
const TK = { up: "#UP", down: "#DN", grid: "#GRID", axis: "#AXIS" };
const CFG = { enabled: true, on: true, shiftRatio: 0.6, neon: true, particles: 1, tail: false,
  dual: "both", palette: "neon", layers: { band: true, particles: true, scan: true, grade: true } };
global.window.AQB_FX_CFG = CFG;
const XS1 = [1030, 1060, 1090, 1120, 1150];
const YMAX = 63;
function mkWrapRoot() {
  const wrap = mkEl();
  return { wrap, root: { isConnected: true, querySelector: (s) => (s === ".u-wrap" ? wrap : null) } };
}
function mkU(up, dl) {
  const { wrap, root } = mkWrapRoot();
  const u = {
    root, _wrap: wrap,
    data: [XS1, up, dl],
    scales: { x: { min: XS1[0], max: XS1[4] }, y: { min: 0, max: YMAX } },
    bbox: { left: 60, top: 10, width: 800, height: 300 },
    yCap: 0, pending: {}, setScaleLog: [], setDataCount: 0, redrawCount: 0, destroyed: false,
    setScale(k, r) {
      this.pending[k] = { min: r.min, max: r.max };
      this.setScaleLog.push([k, r.min, r.max]);
    },
    setData(d) {
      this.data = d;
      this.setDataCount++;
      this.pending = { x: { min: d[0][0], max: d[0][d[0].length - 1] } };
      this.commit();
    },
    redraw() {
      this.redrawCount++;
      this.pending.x = { min: this.scales.x.min, max: this.scales.x.max };
      this.commit();
    },
    valToPos(v, k) {
      const s = this.scales[k];
      return k === "x" ? ((v - s.min) / (s.max - s.min)) * 800 : (1 - (v - s.min) / (s.max - s.min)) * 300;
    },
    commit() {
      const px2 = this.pending.x;
      const py = this.pending.y;
      this.pending = {};
      if (!px2) {
        if (py) this.scales.y = { min: py.min, max: py.max };
        return;
      }
      const xs = this.data[0];
      let lo = 0;
      let hi = xs.length - 1;
      while (lo < hi && xs[lo] < px2.min) lo++;
      while (hi > lo && xs[hi] > px2.max) hi--;
      if (py) {
        this.scales.y = { min: py.min, max: py.max };
      } else {
        let dmax = 0;
        for (const col of [this.data[1], this.data[2]]) {
          for (let i = lo; i <= hi; i++) {
            const v = col[i];
            if (v != null && v > dmax) dmax = v;
          }
        }
        const top = dmax > 0 ? dmax * 1.05 : 1;
        this.scales.y = { min: 0, max: this.yCap > 0 ? Math.max(this.yCap, top) : top };
      }
      this.scales.x = { min: px2.min, max: px2.max };
    },
    destroy() { this.destroyed = true; },
  };
  return u;
}
function mkBeat(upShown, dlShown) {
  return {
    raf: 0, anim: null, xs0: 1000, n: 5,
    tracks: {
      up: { prev: upShown, target: upShown, shown: upShown, delta: 0, level: 0, live: true },
      dl: { prev: dlShown, target: dlShown, shown: dlShown, delta: 0, level: 0, live: true },
    },
  };
}
const yOfT = (v, yMax) => 10 + 300 * (1 - Math.min(v, yMax || YMAX) / (yMax || YMAX));
const num = (s) => parseFloat(String(s));
const self = Object.assign({}, methods, { _qbPollMs: () => 3000, _qbCharts: {} });
const pump = () => {
  const fns = [...rafMap.values()];
  rafMap.clear();
  fns.forEach((f) => f());
};
const drain = () => { let g = 0; while (rafMap.size && g++ < 200) { nowMs += 50; pump(); } return g; };
function mkCtx() {
  return {
    globalAlpha: 1, strokeStyle: "", fillStyle: "", lineWidth: 1, canvas: { width: 900 },
    shadowColor: "", shadowBlur: 0,
    save() {}, restore() {}, scale() {}, beginPath() {}, closePath() {}, rect() {}, clip() {},
    moveTo() {}, lineTo() {}, stroke() {}, fill() {},
  };
}
// —— A: ensure 幂等建(挂 .u-wrap / 语义色内联 / 初始隐藏) ——
{
  const u = mkU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(10, 55);
  self._qbCharts = { global: u };
  self._qbFxAnchorEnsure(u, TK);
  ok("A ensure: 恰两枚 .qb-fx-anchor 挂 .u-wrap(类名 up/dl 可寻址)", u._wrap.children.length === 2
    && u._wrap.children[0].className === "qb-fx-anchor qb-fx-anchor-up"
    && u._wrap.children[1].className === "qb-fx-anchor qb-fx-anchor-dl");
  ok("A 颜色 = tk 语义色内联(I10) + 初始隐藏(首次同步前不显形)",
    u._wrap.children[0].style.background === TK.up && u._wrap.children[1].style.background === TK.down
    && u._wrap.children[0].style.display === "none" && u._wrap.children[1].style.display === "none");
  const first = [u._wrap.children[0], u._wrap.children[1]];
  self._qbFxAnchorEnsure(u, TK);
  ok("A ensure 幂等(再调零操作 —— 与 _qbFxBound 同款纪律)",
    u._wrap.children.length === 2 && u._wrap.children[0] === first[0]
    && u._qbFxAnchors.up === first[0] && u._qbFxAnchors.dl === first[1]);
}
// —— B: 同步单点位置公式(判定线 x + 末点 y, 静止期读当前 y 轴档) + 变值才写 ——
{
  const u = mkU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(10, 55);
  self._qbCharts = { global: u };
  self._qbFxAnchorEnsure(u, TK);
  self._qbFxAnchorSync(u);
  const eu = u._qbFxAnchors.up;
  const ed = u._qbFxAnchors.dl;
  ok("B 位置 = 判定线 x(bbox 右缘 60+800=860) + 末点 y(yOf(shown) 对当前 y 轴档 63)",
    Math.abs(num(eu.style.left) - 860) < 1e-9 && Math.abs(num(eu.style.top) - yOfT(10)) < 1e-9
    && Math.abs(num(ed.style.top) - yOfT(55)) < 1e-9
    && eu.style.left.indexOf("px") > 0 && eu.style.top.indexOf("px") > 0);
  ok("B 门全开: 双轨活性 display 复显(空串 = 类默认)", eu.style.display === "" && ed.style.display === "");
  ok("B calm 类默认不在(palette=neon)", !eu.classList.contains("qb-fx-anchor-calm"));
  eu.style.left = "keep";
  self._qbFxAnchorSync(u);
  ok("B 同位置重同步零改写(变值才写 —— 逐帧同步点不制造无谓布局)", eu.style.left === "keep");
  // —— K(RO 面等价): 宿主尺寸变 -> 判定线 x 跟随新 bbox ——
  u.bbox = { left: 60, top: 10, width: 700, height: 300 };
  self._qbFxAnchorSync(u);
  ok("K bbox 宽变(RO 面): 判定线 x 860 -> 760 立即跟随", Math.abs(num(eu.style.left) - 760) < 1e-9);
}
// —— B2(P5, 26-11-26-0227 §03.3): 动画期锚 x = tipX(末点像素 x, 与画布装饰/N 锚辉光同源),
//          静止期回落判定线 x。复用同步单点 _qbFxAnchorSync(无新 rAF —— 静态钉在测试尾部)。
//          clock=0 时在途锚 = anchorFrom(easeOut(0)=0, 不触吸附), 期望值可从 anim 字段直算。 ——
{
  const u = mkU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(10, 55);
  self._qbCharts = { global: u };
  self._qbFxAnchorEnsure(u, TK);
  u._qbBeat.anim = { dx0: 0, needsShift: true, needsTail: false, n: 5, clock: 0, lastT: 0,
    lastDx: null, phase: "impact", anchorFrom: 1000, anchorTo: 1100, span: 120,
    tl: { beat: 1000, impactMs: 120, shiftMs: 600, convergeMs: 480, animEndMs: 600, tailMs: 0 },
    yMax: YMAX, easeF: null, fx: { pxPerT: 0.5 } };
  self._qbFxAnchorSync(u);
  const eu2 = u._qbFxAnchors.up;
  ok("B2 动画期(P5): 锚 x = tipX = L+W+(anchorTo-在途锚)*pxPerT = 860+100*0.5 = 910(与画布装饰同源)",
    Math.abs(num(eu2.style.left) - (60 + 800 + (1100 - 1000) * 0.5)) < 1e-9
    && Math.abs(num(eu2.style.top) - yOfT(10)) < 1e-9);
  u._qbBeat.anim.phase = "tail";
  self._qbFxAnchorSync(u);
  ok("B2 tail 相位(P5): 回落判定线 x = 860(动画期口径只对非 tail 的 anim)",
    Math.abs(num(eu2.style.left) - 860) < 1e-9);
  u._qbBeat.anim = { dx0: 0, needsShift: false, needsTail: true, n: 5, clock: 100, lastT: 0,
    lastDx: null, phase: "impact", anchorFrom: 1000, anchorTo: 1100, span: 120,
    tl: { beat: 1000, impactMs: 120, shiftMs: 600, convergeMs: 480, animEndMs: 600, tailMs: 0 },
    yMax: YMAX, easeF: null, fx: null };
  self._qbFxAnchorSync(u);
  ok("B2 fx-only 拍(needsShift=false): 恒判定线 x = 860(锚不滑动, 零位移面)",
    Math.abs(num(eu2.style.left) - 860) < 1e-9);
  u._qbBeat.anim.clock = 300;   // 拍中帧: needsShift=false 下在途锚不进公式, 仍恒 860
  self._qbFxAnchorSync(u);
  ok("B2 拍中帧(needsShift=false): 仍恒判定线 x(口径不逐帧漂移)",
    Math.abs(num(eu2.style.left) - 860) < 1e-9);
  u._qbBeat.anim.needsShift = true;
  u._qbBeat.anim.clock = 300;   // 拍中帧 needsShift 翻真 + 补回同源 fx(pxPerT): 在途锚 = 1000+100*easeOut(0.5)
  u._qbBeat.anim.fx = { pxPerT: 0.5 };
  self._qbFxAnchorSync(u);
  const at300 = 1000 + 100 * (1 - Math.pow(1 - 300 / 600, 3));   // easeOut 三次多项式(节拍内核 D9)
  ok("B2 拍中帧(needsShift=true): 锚 x = L+W+(anchorTo-在途锚)*pxPerT, 在途锚随时钟推进(与 L0 同源)",
    Math.abs(num(eu2.style.left) - (60 + 800 + (1100 - at300) * 0.5)) < 1e-6);
}
// —— C: 门三态(enabled=false / reduce) + 图不活跃 + 死轨 ——
{
  const u = mkU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(10, 55);
  self._qbCharts = { global: u };
  self._qbFxAnchorEnsure(u, TK);
  self._qbFxAnchorSync(u);
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { enabled: false, on: false });
  self._qbFxAnchorSync(u);
  ok("C enabled=false(on=false): 双锚隐藏(有效值单点门)", u._qbFxAnchors.up.style.display === "none"
    && u._qbFxAnchors.dl.style.display === "none");
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { enabled: true, on: false });   // reduce 分量
  self._qbFxAnchorSync(u);
  ok("C reduce(on=false): 双锚隐藏(reduced-motion 隐藏 —— P2; CSS 媒体查询为第二道)",
    u._qbFxAnchors.up.style.display === "none");
  global.window.AQB_FX_CFG = CFG;
  self._qbFxAnchorSync(u);
  ok("C 翻回 on=true: 复显(门面即时生效, 不等下一拍)", u._qbFxAnchors.up.style.display === "");
  u.root.isConnected = false;
  self._qbFxAnchorSync(u);
  ok("C 图不活跃(root 拆走): 隐藏", u._qbFxAnchors.up.style.display === "none");
  u.root.isConnected = true;
  u._qbBeat.tracks.dl = { prev: null, target: null, shown: null, delta: 0, level: 0, live: false };
  self._qbFxAnchorSync(u);
  ok("C 死轨(缺口 shown=null): 该轨锚隐藏, 活性轨照显(I10 模板 live 门同款)",
    u._qbFxAnchors.dl.style.display === "none" && u._qbFxAnchors.up.style.display === "");
  // B4 评审 minor 补例: 真 0 与缺口分义 —— live=true 且 shown=0(零流量活性轨)必须显形,
  // top = yOf(0) = T+H(门判据是 shown != null 而非 shown 真值 —— A3「0 流量: 菱形旋转仍在」
  // 的门面 closure; 门真值化变异为 tr.shown 即红)
  u._qbBeat.tracks.dl = { prev: 0, target: 0, shown: 0, delta: 0, level: 0, live: true };
  self._qbFxAnchorSync(u);
  ok("C 真 0(live=true, shown=0): 该轨锚显形且 top = yOf(0) = T+H(A3 门面 closure)",
    u._qbFxAnchors.dl.style.display === ""
    && Math.abs(num(u._qbFxAnchors.dl.style.top) - yOfT(0)) < 1e-9);
}
// —— D: calm 档 border-radius 退化圆点(类切换随同步对齐) ——
{
  const u = mkU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(10, 55);
  self._qbCharts = { global: u };
  self._qbFxAnchorEnsure(u, TK);
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { palette: "calm" });
  self._qbFxAnchorSync(u);
  ok("D palette=calm: 双锚挂 .qb-fx-anchor-calm(CSS border-radius:50% 退化圆点)",
    u._qbFxAnchors.up.classList.contains("qb-fx-anchor-calm")
    && u._qbFxAnchors.dl.classList.contains("qb-fx-anchor-calm"));
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { palette: "glitch" });
  self._qbFxAnchorSync(u);
  ok("D palette=glitch: calm 类即时摘除(类随同步逐次对齐)",
    !u._qbFxAnchors.up.classList.contains("qb-fx-anchor-calm"));
  global.window.AQB_FX_CFG = CFG;
}
// —— E: 判定帧同步点(轨道推进后同帧写; 早退拍也跟新值) ——
{
  const u = mkU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(10, 55);
  self._qbCharts = { global: u };
  self._qbFxAnchorEnsure(u, TK);
  self._qbBeatStart("global", u);   // 滚窗拍: target 30/60, shown 仍 prev 10/55
  ok("E 判定帧: 锚位 = 显示末点(shown=prev 10/55) x=判定线 860",
    Math.abs(num(u._qbFxAnchors.up.style.left) - 860) < 1e-9
    && Math.abs(num(u._qbFxAnchors.up.style.top) - yOfT(10)) < 1e-9
    && Math.abs(num(u._qbFxAnchors.dl.style.top) - yOfT(55)) < 1e-9);
  drain();
  ok("E 收敛帧: 锚位跟终值(target 30/60 —— 同步点 2/4)", u._qbBeat.anim === null
    && Math.abs(num(u._qbFxAnchors.up.style.top) - yOfT(30)) < 1e-9
    && Math.abs(num(u._qbFxAnchors.dl.style.top) - yOfT(60)) < 1e-9);
  global.window.AQB_FX_CFG = Object.assign({}, CFG, { enabled: false, on: false });
  u.data = [[1060, 1090, 1120, 1150, 1180], [0, 0, 0, 0, 35], [0, 0, 0, 0, 60]];
  self._qbBeatStart("global", u);
  ok("E 早退拍(enabled=false): 门关锚隐藏(位置不猜 —— 显示面让位给门; L0/L1 照滚不影响门)",
    u._qbFxAnchors.up.style.display === "none" && u._qbFxAnchors.dl.style.display === "none");
  global.window.AQB_FX_CFG = CFG;
  // 零变化早退拍(on=true, dx0=0 + 双轨无真变化 -> 数据面零动画): 判定帧同步仍执行 ——
  // y 轴档位变(窗内出现新高 120 -> 档 126)后锚位按新档重算, 不落旧档值。F6/D3(26-11-15-1104)
  // 后该拍带 fx-only anim(needsShift/needsTail 双 false —— 只跑 fx impact 窗), 不再整拍静默。
  u.data = [[1030, 1060, 1090, 1120, 1150], [0, 0, 0, 0, 30], [0, 120, 0, 0, 60]];
  u.scales.y = { min: 0, max: 126 };   // 快路 setData 已重推的 y 轴档(模拟真序: setData 先行)
  self._qbBeatStart("global", u);
  ok("E 零变化早退拍(on=true): 判定帧同步仍执行, 锚位按新 y 轴档 126 重算(不落旧档值);"
    + " F6 后该拍带 fx-only anim(双 false)", u._qbBeat.anim !== null
    && u._qbBeat.anim.fx !== null && u._qbBeat.anim.needsShift === false
    && u._qbBeat.anim.needsTail === false
    && Math.abs(num(u._qbFxAnchors.up.style.top) - yOfT(30, 126)) < 1e-9);
  drain();
}
// —— F: 锚钩子同步点(每次画布提交顺路重写; 动画期 yMax 读 anim.yMax 与画布钉档同尺) ——
{
  const u = mkU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(10, 55);
  self._qbCharts = { global: u };
  self._qbFxAnchorEnsure(u, TK);
  u._qbBeat.anim = { dx0: 0, needsShift: false, needsTail: true, n: 5, clock: 100, lastT: 0,
    lastDx: null, phase: "impact",
    tl: { beat: 1000, impactMs: 120, shiftMs: 600, convergeMs: 480, animEndMs: 600, tailMs: 0 },
    yMax: YMAX, easeF: null, fx: null };
  u._qbBeat.tracks.up.shown = 20;   // L1 收敛中的显示面
  u.ctx = mkCtx();
  methods._qbDrawFxAnchor.call(self, u, TK);
  ok("F 锚钩子: 提交帧顺路重写, y = yOf(shown=20) 对 anim.yMax=63(与画布钉档同尺 —— I4)",
    Math.abs(num(u._qbFxAnchors.up.style.top) - yOfT(20, YMAX)) < 1e-9);
  u._qbBeat.tracks.up.shown = 25;
  methods._qbDrawFxAnchor.call(self, u, TK);
  ok("F 锚钩子逐帧: shown 20 -> 25 位置跟帧",
    Math.abs(num(u._qbFxAnchors.up.style.top) - yOfT(25, YMAX)) < 1e-9);
}
// —— G: 门面 _qbFxCfgSync(cfg 翻变即时生效) + 销毁清面(换肤重建零残留) ——
{
  const u = mkU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(10, 55);
  const s2 = Object.assign({}, methods, { _qbPollMs: () => 3000, _qbCharts: { global: u },
    fxReduce: false, fx: JSON.parse(JSON.stringify(CFG)) });
  Object.defineProperty(s2, "fxOn", { get() { return this.fx.enabled === true && !this.fxReduce; } });
  self._qbCharts = { global: u };
  self._qbFxAnchorEnsure(u, TK);
  s2.fx.enabled = false;
  s2._qbFxCfgSync();
  ok("G _qbFxCfgSync 门面: enabled=false -> CFG.on=false -> 锚隐藏(即时, 不等下一拍)",
    global.window.AQB_FX_CFG.on === false && u._qbFxAnchors.up.style.display === "none"
    && u._qbFxAnchors.dl.style.display === "none");
  s2.fx.enabled = true;
  s2._qbFxCfgSync();
  ok("G 门面翻回: 复显", global.window.AQB_FX_CFG.on === true && u._qbFxAnchors.up.style.display === "");
  self._qbChartRos = { global: { disconnect() {} } };
  self._qbChartDestroy("global");
  ok("G 销毁清面: 图记录 _qbFxAnchors 清(元件本体在 u.root 内随 u.destroy 拆 —— 换肤重建零残留)",
    self._qbCharts.global === null && u._qbFxAnchors === null && u.destroyed === true);
}
// —— H: 曲线宽 palette 联动(D4): cfgSync 现写 series.width + redraw(不重建/destroy/loading) ——
{
  const u = mkU([0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(10, 55);
  u.series = [{}, { width: 2 }, { width: 2 }];
  const s3 = Object.assign({}, methods, { _qbPollMs: () => 3000, _qbCharts: { global: u },
    fxReduce: false, fx: JSON.parse(JSON.stringify(CFG)) });
  Object.defineProperty(s3, "fxOn", { get() { return this.fx.enabled === true && !this.fxReduce; } });
  self._qbCharts = { global: u };
  self._qbFxAnchorEnsure(u, TK);
  const beforeRedraw = u.redrawCount;
  s3._qbFxCfgSync();
  ok("H 曲线宽默认档: neon -> 2.4 两轨 + 恰一次 redraw(不重建/destroy)",
    u.series[1].width === 2.4 && u.series[2].width === 2.4
    && u.redrawCount === beforeRedraw + 1 && !u.destroyed);
  s3.fx.palette = "calm";
  s3._qbFxCfgSync();
  ok("H palette=calm: series.width 即时 2(不等下一拍) + 变化才 redraw",
    u.series[1].width === 2 && u.series[2].width === 2 && u.redrawCount === beforeRedraw + 2);
  global.window.AQB_FX_CFG = CFG;
}
const okCount = checks.filter((c) => c[1]).length;
console.log(JSON.stringify({
  total: checks.length, ok: okCount,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]),
}));
"""


def test_frontend_qb_fx_anchor_battery():
    """F2 常驻菱形锚 node 电池 + 接缝静态钉(S2b, plan 26-11-14-1313 §03 F2/D2, §04 S2b 行, R3)

    行为面(node 电池, 无 node 静默跳过, 同 _NODE_QB_TRAFFIC_PROBE 口径; DOM 桩 + 真 mixin 方法):
    A ensure 幂等建(恰两枚 .qb-fx-anchor 挂 .u-wrap, 类名 up/dl 可寻址; 颜色 = tk 语义色内联
    I10; 初始隐藏; 再调零操作 —— 与 _qbFxBound 同款纪律)
    + 同步单点位置公式(P5: 动画期 x = tipX = L+W+剩余锚位移x pxPerT 与画布装饰同源, 静止期回落
    判定线 x = bbox 右缘 860 + 末点 y = yOf(shown) 对当前 y 轴档; px 后缀;
    门全开复显; calm 类默认不在; 同位置重同步零改写 —— 变值才写)
    + K RO 面等价(bbox 宽 800->700 判定线 x 860->760 立即跟随)
    + B2 P5 动画期面(clock=0 tipX=910 / tail 相位回落 860 / fx-only 拍恒 860 / 拍中在途锚随时钟
    推进 —— 与 L0 同源) + 四处同步点全覆盖且无新 rAF(c2 静态钉)
    + C 门三态(enabled=false / reduce(on=false) 隐藏, 翻回复显; root 拆走隐藏; 死轨该轨隐藏
    活性轨照显 —— I10 模板 live 门同款; 真 0(live=true, shown=0)显形且 top=yOf(0)=T+H
    —— A3 零流量菱形旋转仍在的门面 closure, 门真值化变异即红)
    + D calm 档 .qb-fx-anchor-calm 挂/摘随同步对齐(模板 isCalm 同款)
    + E 判定帧同步点(滚窗拍锚位 = 显示末点 shown=prev; 收敛帧跟终值 target; enabled=false
    早退拍门关锚隐藏; 零变化早退拍(on=true, F6 后带 fx-only anim)判定帧同步仍执行 —— y 轴
    档位变后锚位按新档重算不落旧档值)
    + F 锚钩子同步点(每次画布提交顺路重写; 动画期 yMax 读 anim.yMax 与画布钉档同尺 —— I4;
    shown 变位置跟帧)
    + G 门面 _qbFxCfgSync(enabled 翻关锚即时隐藏/翻回复显, 不等下一拍) + 销毁清面
    (_qbChartDestroy 清 u._qbFxAnchors, 元件随 u.destroy 拆 root —— 换肤重建零残留)。

    接缝面(静态钉):
    a. CSS 注入单点(_qbChartInjectCss 逐字): .u-wrap overflow:clip(动画锚越出图根时裁在装饰层,
    不把 scrollable overflow 传给抽屉)/.qb-fx-anchor 本体(8px 方块 + margin 居中 +
    pointer-events:none + will-change:transform + animation ${_QB_FX_ANCHOR_SPIN_MS}ms linear infinite)/
    .qb-fx-anchor-calm(border-radius:50% —— 模板 isCalm 同款)/@keyframes aqb-fx-anchor-spin
    (rotate 0->360deg —— 模板 rot=t/420 是弧度/ms, 一圈 2*pi*420=2639ms; 旧 420ms 系单位误读)/@media(prefers-reduced-motion: reduce) display:none
    (P2: 隐藏不是静态方块; 与 cfg.on 的 !reduce 分量双保险);
    b. 画布侧菱形本体移除(F2 避免双画): 锚段零 ctx.fill() 本体填充面, 旧 "_qbFxPolyPath(ctx, L + W, y, r * 1.8, 4, rot)" 回潮即红;
    N 锚辉光新式(C7): "_qbFxPolyPath(ctx, tipX, y, r, 6, haloRot)" 6 边 + "r = (7 + 4 * q) * role * fx.gapScale"
    + "haloRot = t / 320" + "ctx.globalAlpha = 0.5 * q * imp" + tipX = L + valToPos(xs[a.n - 1], "x")(末点滑动 x, 同 lead 加亮段 x 轴换算);
    锚段 clip 放宽(F5)与 lead 从属轨加亮保留(ctx.clip() 在位);
    b2. 曲线宽/palette 联动(D4): 建图两轨 width 走 _qbFxCurveWidth()(常规 2.4 / calm 2),
    _qbFxCfgSync 现写 u.series[1/2].width + redraw(不重建/destroy/碰 loading —— 下一拍才生效会与面板即时契约错拍);
    曲线辉光(plan 26-11-26-0227 §3.1 缺陷一+二重构): 独立函数 _qbDrawFxCurveGlow(锚段内零辉光残留),
    判据 cfg.on===true 且 tracks[k].level>0(无 t<beat 拍内窗 / 无 phase==="tail" 门), "ctx.shadowColor = trackCol"
    + shadowBlur=blurCap*(lead/both?1:0.45)(calm 0 自然退化) + 缺口 "gStarted = false; continue;" 断段不桥接 + 帧末 shadowBlur=0;
    c. 四处同步点在位: 判定帧(_qbBeatStart 块内 sync 在轨道推进之后)/收敛帧(_qbBeatConverge
    setData 之后)/锚钩子(_qbDrawFxAnchor 块首行)/ResizeObserver(u.setSize 之后同回调内);
    d. 门面接线: _qbFxCfgSync 块内 _qbFxAnchorSync(on/palette 变化即时生效) + _qbChartBuild
    建 ensure+首同步(new uPlot 之后) + _qbChartDestroy 清 u._qbFxAnchors;
    e. I3 反向钉扩锚 DOM 域: ensure/sync 两方法域零 destroy(/new uPlot/loading。
    """
    shared = os.path.join(STATIC_ROOT, "shared")
    js = open(os.path.join(shared, "qb_traffic_chart.js"), encoding="utf-8").read()
    # —— a. CSS 注入单点(四皮肤零侵入 —— 经既有 _qbChartInjectCss) ——
    for line in (
        ".u-wrap { position: relative; user-select: none; overflow: clip; }",
        '.qb-fx-anchor { position: absolute; width: 8px; height: 8px; margin: -4px 0 0 -4px;'
        ' pointer-events: none; will-change: transform; animation: aqb-fx-anchor-spin ${_QB_FX_ANCHOR_SPIN_MS}ms linear infinite; }',
        ".qb-fx-anchor.qb-fx-anchor-calm { border-radius: 50%; }",
        "@keyframes aqb-fx-anchor-spin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }",
        "@media (prefers-reduced-motion: reduce) { .qb-fx-anchor { display: none; } }",
    ):
        assert line in js, f"缺/漂移常驻菱形锚注入 CSS: {line}"
    assert "animation: aqb-fx-anchor-spin ${_QB_FX_ANCHOR_SPIN_MS}ms linear infinite;" in js, \
        "CSS 周期必须走 _QB_FX_ANCHOR_SPIN_MS 现算单点(2639ms; 旧 420ms 单位误读不得回潮)"
    assert "animation: aqb-fx-anchor-spin 420ms" not in js, "旧 420ms 字面周期残留(单位误读回潮即红)"
    inject_blk = re.search(r"_qbChartInjectCss\(\) \{\n(.*?)\n    \},", js, re.S)
    assert inject_blk and "aqb-fx-anchor-spin" in inject_blk.group(1), \
        "锚 CSS 必须经 _qbChartInjectCss 单点注入(四皮肤零侵入)"
    # —— b. 画布侧菱形本体移除 + 辉光同源保留 ——
    anb = re.search(r"_qbDrawFxAnchor\(u, tk\) \{\n(.*?)\n    \},", js, re.S)
    assert anb, "缺 _qbDrawFxAnchor(draw 锚段)"
    anb_code = re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", anb.group(1), flags=re.S))
    assert "ctx.fill()" not in anb_code, \
        "画布侧菱形本体必须移除(F2 避免双画 —— 常驻层交 DOM .qb-fx-anchor; 辉光只用 stroke)"
    assert "_qbFxPolyPath(ctx, L + W, y, r * 1.8, 4, rot);" not in anb_code, \
        "N 锚辉光旧式(4 边/r*1.8/L+W)必须退场(C7 新式回潮即红)"
    for frag in (
        "_qbFxPolyPath(ctx, tipX, y, r, 6, haloRot);",
        "const r = (7 + 4 * q) * role * fx.gapScale;",
        "const haloRot = t / 320;",
        "ctx.globalAlpha = 0.5 * q * imp;",
        'const tipX = L + u.valToPos(xs[a.n - 1], "x");',
    ):
        assert frag in anb_code, f"N 锚辉光新式(C7)缺/漂移: {frag}"
    assert "ctx.clip();" in anb_code, "锚段 clip 放宽(F5)必须保留(lead 加亮/N 锚辉光仍画在画布)"
    assert 'cfg.dual === "lead"' in anb_code, "lead 策略从属轨描边加亮(D3-a)必须保留"
    # —— b2. 曲线宽/palette 联动(D4) + 曲线辉光常驻+视口裁剪(plan 26-11-26-0227 §3.1) ——
    assert 'return p === "calm" ? 2 : 2.4;' in js, \
        "曲线宽单点 _qbFxCurveWidth 必须常规 2.4 / calm 2(D4)"
    assert js.count("width: curveW,") == 2, \
        "建图两轨 width 必须走当前 palette 的 curveW(建图初值即对齐 —— D4)"
    cfg_blk = re.search(r"_qbFxCfgSync\(\) \{\n(.*?)\n    \},", js, re.S)
    assert cfg_blk and "uc.series[1].width = w;" in cfg_blk.group(1) \
        and "uc.series[2].width = w;" in cfg_blk.group(1) \
        and "uc.redraw(false, true);" in cfg_blk.group(1), \
        "palette 切换必须经 _qbFxCfgSync 现写 series.width + redraw(不重建/destroy/碰 loading —— D4)"
    # 曲线辉光已抽独立常驻函数: 锚段内不得残留旧拍内窗/辉光段(缺陷一+二重构回潮即红) ——
    assert "if (t < fx.beatMs)" not in anb_code, \
        "锚段不得残留拍内辉光独立窗(顶门 0.7 粗滤保留 —— 曲线辉光已抽独立常驻函数, 旧窗式回潮即红)"
    assert "shadowBlur" not in anb_code and "gStarted" not in anb_code, \
        "锚段不得残留曲线辉光重描段(blur/gStarted 面已全部迁出)"
    glow_blk = re.search(r"_qbDrawFxCurveGlow\(u, tk\) \{\n(.*?)\n    \},", js, re.S)
    assert glow_blk, "缺 _qbDrawFxCurveGlow(曲线辉光常驻独立函数)"
    glow_code = re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", glow_blk.group(1), flags=re.S))
    assert "t < fx.beatMs" not in glow_code and 'phase === "tail"' not in glow_code, \
        "曲线辉光必须全程常驻: 无拍内时间窗、无 tail 门(缺陷一: level 判据不依赖 anim/窗)"
    assert "if (!(tracks[k].level > 0)) continue;" in glow_code, \
        "曲线辉光判据必须逐轨 level>0(拍间仍在, 不依赖 a.fx)"
    assert "ctx.save();" in glow_code and "ctx.restore();" in glow_code \
        and "ctx.rect(L, T, W, H);" in glow_code \
        and "Math.max(W, canvasW" not in glow_code, \
        "曲线辉光必须自身 save + 严格绘图区 rect(L,T,W,H) clip(缺陷二: 不采 F5 右缘放宽 —— R2)"
    assert "const glowBlur = Math.round(blurCap * (" in glow_code, \
        "曲线辉光 blur 上限必须走 blurCap 派生(语义色同源, calm 0 自然退化)"
    for frag in (
        "ctx.shadowColor = trackCol;",
        "ctx.shadowBlur = glowBlur;",
        "gStarted = false; continue;",
        "if (gStarted) ctx.stroke();",
        "ctx.shadowBlur = 0;",
    ):
        assert frag in glow_code, f"曲线辉光(常驻)缺/漂移: {frag}"
    # —— c. 四处同步点 ——
    bsb = re.search(r"_qbBeatStart\(scope, u\) \{\n(.*?)\n    \},", js, re.S)
    assert bsb and "this._qbFxAnchorSync(u);" in bsb.group(1), \
        "缺判定帧同步点(_qbBeatStart: 轨道推进后同帧写 —— 覆盖零变化/早退拍)"
    assert bsb.group(1).index("_qbFxTrackNext(tr.dl") < bsb.group(1).index("this._qbFxAnchorSync(u);"), \
        "判定帧同步必须在双轨推进之后(锚位读推进后的显示面)"
    conv_blk = re.search(r"_qbBeatConverge\(scope, u\) \{\n(.*?)\n    \},", js, re.S)
    assert conv_blk and conv_blk.group(1).index("u.setData([u.data[0], u.data[1], u.data[2]]);") \
        < conv_blk.group(1).index("this._qbFxAnchorSync(u);"), \
        "缺收敛帧同步点(_qbBeatConverge: setData 真值写回之后写终值)"
    assert anb.group(1).lstrip().startswith("this._qbFxAnchorSync(u);"), \
        "缺锚钩子同步点(_qbDrawFxAnchor 块首行: 每次画布提交顺路重写)"
    ro_m = re.search(r"u\.setSize\(\{ width: w, height: h \}\);.*?this\._qbFxAnchorSync\(u\);", js, re.S)
    assert ro_m and len(ro_m.group(0)) < 600, \
        "缺 ResizeObserver 同步点(u.setSize 之后同回调内重写锚位 —— R3 resize 遗漏即像素漂移)"
    # —— c2. P5 锚 x 新口径 + 无新 rAF(R5): 动画期 tipX 在同步单点内实现, 四处同步点原位搭车 ——
    sync_m = re.search(r"_qbFxAnchorSync\(u\) \{\n(.*?)\n    \},", js, re.S)
    assert sync_m, "缺 _qbFxAnchorSync(位置/门同步单点)"
    sync_code = re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", sync_m.group(1), flags=re.S))
    for frag in (
        "a.needsShift === true ? a.anchorTo - _qbAnimAnchorAt(a) : 0",
        "a.fx && a.fx.pxPerT != null ? a.fx.pxPerT",
    ):
        assert frag in sync_code, f"P5 动画期 tipX 口径缺/漂移: {frag}(静止期 L+W 回落 + 与画布装饰同源)"
    assert "requestAnimationFrame" not in sync_code, \
        "P5/R5: 锚同步不得新增独立 rAF(动画期 tipX 只在四处既有同步点内顺路重写)"
    # —— d. 门面/建图/销毁接线 ——
    cfg_blk = re.search(r"_qbFxCfgSync\(\) \{\n(.*?)\n    \},", js, re.S)
    assert cfg_blk and "_qbFxAnchorSync" in cfg_blk.group(1), \
        "缺门面接线(_qbFxCfgSync: on/palette 变化即时生效, 不等下一拍)"
    assert "this._qbFxAnchorEnsure(u, tk);" in js and "this._qbFxAnchorSync(u);" in js, \
        "缺建图接线(_qbChartBuild: ensure 幂等建 + 首次同步)"
    assert js.index("new uPlot(opts") < js.index("this._qbFxAnchorEnsure(u, tk);"), \
        "锚元件必须建在 uPlot 之后(挂 .u-wrap 需 root 在场)"
    dest_blk = re.search(r"_qbChartDestroy\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert dest_blk and "u._qbFxAnchors = null;" in dest_blk.group(1), \
        "缺销毁清面(_qbChartDestroy 清锚记录 —— 换肤/重建零残留, 与 _qbFxBound 幂等纪律对偶)"
    assert dest_blk.group(1).index("u._qbFxAnchors = null;") < dest_blk.group(1).index("u.destroy()"), \
        "销毁清面必须在 u.destroy 之前落笔(清记录 -> 拆 root)"
    # —— e. I3 反向钉扩锚 DOM 域 ——
    ens_blk = re.search(r"_qbFxAnchorEnsure\(u, tk\) \{\n(.*?)\n    \},", js, re.S)
    sync_blk = re.search(r"_qbFxAnchorSync\(u\) \{\n(.*?)\n    \},", js, re.S)
    assert ens_blk and sync_blk, "缺 _qbFxAnchorEnsure/_qbFxAnchorSync(锚 DOM 层方法域)"
    for blk in (ens_blk.group(1), sync_blk.group(1)):
        assert "new uPlot" not in blk and "destroy(" not in blk and "loading" not in blk, \
            "锚 DOM 域不得 destroy/new uPlot/触碰 loading(I3 反向钉)"
    assert 'el.style.background = k === "up" ? tk.up : tk.down;' in ens_blk.group(1), \
        "锚颜色必须 = tk 语义色内联(建图时捕获, 换肤重建即新令牌 —— I10)"
    # —— 行为面 node 电池 ——
    node = shutil.which("node")
    if not node:
        return
    proc = subprocess.run(
        [node, "-e", _NODE_STDIN_WRAPPER, os.path.join(shared, "qb_traffic_chart.js")],
        input=_NODE_QB_FX_ANCHOR_PROBE,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace"
    )
    assert proc.returncode == 0, f"F2 常驻菱形锚 node 电池跑挂: {proc.stderr.strip()}"
    report = json.loads(proc.stdout.strip().splitlines()[-1])
    assert report["failed"] == [], \
        f"F2 菱形锚电池 {report['ok']}/{report['total']} 过, 失败: {report['failed']}"
