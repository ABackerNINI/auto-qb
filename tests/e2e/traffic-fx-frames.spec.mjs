// @ts-check
import { expect, test } from '@playwright/test';
import { SKINS } from './harness.mjs';
import { collectRuntimeErrors, installRuntimeErrorGuard } from './lib/errors.mjs';
import { openApp } from './lib/gestures.mjs';
import { INST, readInst, withVm } from './lib/vm.mjs';
import { installBeatWire, pumpStart, pumpStop, pumpT0, waitStreamLive } from './lib/traffic-stream.mjs';
import { installRouteCleanup } from './lib/route-cleanup.mjs';

installRouteCleanup(test);   // 本文件全部用例收尾时卸载全部 route.fetch 桩(收尾竞态兜底, 合流接线)

/* 拍源桩单点在 lib/traffic-stream.mjs::installBeatWire(1500ms 本地 beat, 与生产 main_tick
 * 同档); 预览探针等静图快照用例经 waitForPumpBeatSettledAndPause 在垫窗收场后停发周期 beat。 */
test.beforeEach(async ({ page }) => installBeatWire(page));

/**
 * 节拍动效的**帧级采样探针**(plan 26-11-12-1139 §10 建议新增里判给 P8 的画布/真机面;
 * P7 覆盖矩阵 G1/G2/G5 三条的 e2e 端) —— 对应两条用例:
 *
 *   A. 左移连续性(G2/R1): 尾锚显式视口(viewport = [anchor - span, anchor], 两缘同步平移)下,
 *      判定帧把 u.scales.x 一次钉最终锚, L0 视觉滑动由 st.dispAnchor + _qbDrawBegin 画布变换
 *      表达 —— 故「边界连续」验的是**视觉锚** afrom 与上一帧 dispAnchor 之差(非 rewin 拍 <= 1px,
 *      rewin 一次落地允许前跳 <= 一格、不得回退), 「拍内平滑」验的是 dispAnchor 逐帧推进 >=
 *      半格; 每拍墙钟 <= animEnd + 采样余量(G1「真值落地 <= 1s」的真机面)、data/xs0 全程冻结
 *      且逐拍右移(「L0 不动 data、只改视口」)。
 *
 *   B. 预览拍帧级探针(§05.9 面板拍 + §10 面板探针第 3 条/背景静态 G5): 预览期间逐帧断言
 *      u.data[0](xs)与 u.scales.x.min/max 不变、dx ≡ 0; 背景两点(绘图区中央 / 右缘带)
 *      连拍逐帧 alpha 恒 0 且两点相等(G5「背景 RGB 恒定且两点相等」的画布采样面 —— 画布
 *      未落墨的像素恒为全透明, 装饰描边/曲线/网格的像素 alpha > 0, 所以「alpha 恒 0」
 *      等价于「这两点整轮测试没有任何一笔铺底/呼吸」); 末帧还原真值(假值不留痕);
 *      粒子清单合计 <= 32。
 *
 * 为什么探针点敢选「右缘带」而装饰(束/环/粒子/回声)就在右缘活动: 装饰的空间范围由 I9 常量
 * 决定 —— 环 rMax <= 29px、粒子行程 <= 1.6x29 ≈ 47px、尾光沿末段 6 桶(约 6 格宽)、回声
 * span 用面板下拉钉到 100px; 探针点 2 取 R-130, 与最近装饰行程至少隔 30px。扫描一次透明带
 * 避开曲线/网格的静态像素; 预览期间窗口/轴全程冻结(无 setScale x、y 钉死), 几何不漂移,
 * 静态扫描结果对整窗有效 —— 这是选「预览拍」做像素探针的可行性根据。
 * 断言口径说明: 电池已钉「fx/束体域 fillRect 恰 1 处且 1px 级」(铺底面); 本探针补的是
 * 真渲染面 —— 任何整块铺底/背景呼吸会画到**所有**像素, 探针点虽在装饰行程之外也必红;
 * 装饰描边本身落在探针行程之外是几何常量决定的(见上), 不是断言放水。
 *
 * 采样纪律(对照 drawer-switch-no-flash 的量具模式): 采样器装在页面 rAF 上(Node 侧装不上
 * —— D4 第 2 类 evaluate: vm 内部时序探针), 结束条件是页面侧状态(拍段计数/预览令牌翻转),
 * Node 侧只 expect.poll 这个旗标 —— 零 waitForTimeout、零固定睡等。
 * 容器软件渲染的 rAF 帧距比真机大一个量级: 涉及墙钟的断言(拍时长)用 animEnd + 900ms 余量,
 * 帧数下限压到 3/5/10 —— 帧距变大只减少采样密度, 不改变逐帧不变性断言的语义。
 *
 * 量具裁剪留档(§10 扫描束探针不进 e2e): 束体「逐帧指令 <= 23 / 整块 fillRect = 0 / 回声
 * 行程与硬停」在电池 S1-S8 里用记账 ctx 真跑覆盖; e2e 真渲染下没有指令钩子可挂, 要逐帧数
 * 指令就得给生产热路径包 monkey-patch —— 量具改生产, 违反探针纪律, 故该面按可行性裁剪,
 * e2e 只保留画布像素面(本文件 B 的背景两点 + 左移连续性)。
 *
 * 同批留档(覆盖矩阵 G3/G6 两行「-> P8」的裁决): 曲线像素对比度(G3)与「任一帧 strokeStyle
 * 恒语义色」(G6)也不进 e2e —— 电池级等价 = 曲线描边恒 uPlot 系列原生(I11 黑名单钉: fx 域
 * 零触碰 series/legend/cursor) + 层序钉(drawAxes 整段先于系列原生, I6), 像素面拿不到确定性
 * 基准(描边色走四皮肤令牌现读, 随皮肤/明暗主题变; 抗锯齿混色逐帧噪), 强比对即 flaky。
 *
 * 桩口径(traffic-gap-zones 同款; 26-11-18-0037 阶段 3 改写 —— 拍源细节见文件尾改写注):
 * 只翻 qb_traffic_enabled; /api/traffic/qb/torrent/* 造真契约形状的 60 点列帧(schema=2/
 * stride=1, 每点带 t)。GET 桩一律**静态列**(初始列 + 对账基准), 推进面归事件泵。
 * A 用 interval_s=2(beat 800ms, 泵 2s 一帧, 三拍 ~7s 采完)且泵每帧 t 恰推进一格(与墙钟
 * 解耦), 首帧 t = 桩列末 + 2 x gap(一格 / 两格两档, 见 stubTrafficColumn 注); 值恒定
 * -> L1 静默(needsTail=false), 拍只剩 L0 视觉锚滑动(dispAnchor + 画布变换), 边界断言不被数值收敛干扰。
 * 两格档首帧离桩列末两格, S3 拍门(_qbAnchorJudge)命中一次 rewin: 整份快照一次落地、显示锚
 * 仍钳一格滑入(不逐格拆步, 步进连续性案的数据拍/续滑拍归类即为此设)。
 * B 用 interval_s=30(si=30)且 GET 列固定: 泵恰推一帧(t = 列末 + 30)即自停 —— 该帧出一
 * 次真拍(fxBeatAt 落笔)后数据静止, 预览交互前经 waitForPumpBeatSettledAndPause 等真拍落地归位,
 * 预览语义断言吃 isPreview 令牌过滤(真拍帧不进预览断言域)。
 *
 * S3a 复核(plan 26-11-14-1313, B5 批): F3 栅格 floor+1(尾桶恒「进行中桶」)与 F1 恒 >=Lv.1
 * 落地后逐条对照本文件的判据面 —— 结论:
 *   · A 的 L0 判据面(边界 <=1px / 拍内平滑 / 单调不回跳 / dx0>0 / 拍内数据冻结 / xsLen =
 *     真窗口点数或 +1)与 F3/F5 相容: 60 桶整倍窗真点数恒 60 -> rewin 判据(F5 后 = 窗几何
 *     不连续, 点数退役)恒 false, 每拍必走 roll 路径; F5 补尾格使判定帧显示列 +1(收敛帧出列),
 *     点数断言随之放宽为 {60, 61} 两态 —— 旧 ceil 栅格 n 方波翻转(瞬时多格跳)的形态在本桩
 *     下不可再回潮;
 *   · 「L1 静默」指数值收敛(prev==target, needsTail=false), 口径不变; F1 后值>0 的滚窗拍
 *     另带 Lv.1 装饰(S7b 电池口径: anim.fx 恒在场), 装饰不触碰视口/数据断言面;
 *   · 【按新语义改写】拍段切分: F1 后恒定正值滚窗拍的收敛帧衔接**次区相位**(tail 光点窗,
 *     min(period-beat,2000) 恰填满拍间) -> anim 全程为真, 旧的「anim 连续段 = 拍段」分组
 *     把整段采样并成一段、done 条件(3 段后 anim 归位)永不触发 —— 实测 anim 真 30s 连续。
 *     拍段改按**相位**切: 连续 impact 相位帧 = 一个主区拍段(tail 段的视口恒收敛真位, 恰是
 *     下一拍摆回的旧位, 边界连续性判据经 tail 帧对照依然成立)。零流量拍(A3)真 0 -> fx
 *     null -> 无 tail 相位, 新旧切分等价;
 *   · 尾桶语义变化(未完成桶 -> 恒「进行中桶」): advancing 桩恒给尾桶观测, 与 F4 活尾延伸
 *     后的生产形态同构, 尾值恒定断言不受影响。
 * A1/A3/A5 三条专项用例(计划 §01 验收表)与重写的裁剪面用例(C)追加在本文件尾部, 各自注明
 * 判据与桩面。
 *
 * A2 三窗帧采样(plan 26-11-15-1104, F5 批; 评审轮1 finding4 两类翻动拍签名都逐帧钉)追加在
 * 文件尾部: 左端像素连续性全帧判据(曲线左端 <= 1px —— 补尾格后判定帧左端贴住摆回视图左缘,
 * G-B「摆回固有左缺口瞬移」的判别面)覆盖 1m/5m/24h 三窗(24h = 非整倍窗, 脚本化注入两类相位
 * 翻动拍) —— 翻动拍一(498->497 形: 起点 +1 格/末点不动)零位移瞬时拍(尾点不动 = 锚零位移; 旧 rewin 裸点数
 * 判据误判换档即签名缺席); 翻动拍二(497->498 形: 起点不动/末点 +1 格/点数 +1)不 rewin 且
 * 入 roll(评审轮1 finding1; 尾锚显式视口下翻动拍一 = 零位移瞬时拍): 视口静止,
 * 旧判据瞬跳或 roll 门未放宽缺席即签名红。
 *
 * A3 零变化拍环境层解绑(F6/D3, plan 26-11-15-1104)追加在文件尾部: 稳态零变化拍(base 固定
 * -> dx0=0, 值恒正 -> needsTail false)每拍 anim.fx 在场 lv>=1 + needsShift/needsTail 双 false
 * 签名 + 数据/视口面零改写 —— G-C「粒子时有无」根治面的真机钉(旧判据该类拍整拍静默)。
 *
 * C(裁剪面机制探针, F5/plan 26-11-14-1313, A6 的真机面; B5 改渲染对齐记账): 原版在 rAF
 *   渲染间读右缘带像素 —— 本环境实测渲染管线落定后的画布读不到装饰墨(B5 取证: 装饰墨只在
 *   渲染管线内可观测, rAF 渲染间读数恒 0 假阴性), 像素探针不可落地。改为包住 drawAxes 钩子
 *   + ctx.rect 记账(只读运行时包装, 与 vm 内部时序探针同类), 直接钉裁剪域口径本身(P6,
 *   plan 26-11-26-0227 §03.3 + F5 先例): fx 段主 clip = rect(L, 0, max(W, canvasW-L), canvasH)
 *   —— 右缘放宽到画布右缘(F5)且上下缘放宽到画布上下缘(P6, 贴边环/粒子不被裁); 束体自含
 *   clip 只右缘放宽(上下缘 = 绘图区)。与电池 G0 的 clip 实参记账同契约, 在真浏览器真渲染
 *   路径上复核; 环心钳制与粒子底缘镜像已退役(P6), 几何回归模板式由电池 G11/G12 反向钉。仍走预览拍(窗口/轴冻结, 几何不漂移)。
 *
 * 【26-11-18-0037 阶段 3 改写: 判定帧节拍源 = SSE 事件到达(T4a 后架构)】
 * 旧量具的拍源是「轮询落袋」(每请求恰推进一格的 GET 桩); T4a 后取数主路 = SSE 流
 * (票据 -> EventSource -> traffic 帧), 轮询骨架退役为降级态取数 —— 拍源改**事件泵**:
 *   · 事件泵 = 桩服务 /__harness__/traffic_stream(tests/e2e/lib/traffic-stream.mjs 助手): 把每
 *     tick 显示点真值按到生产同一发布点(publish_traffic_batch), 帧走真 SSE 线; 首帧立即、
 *     每 si 秒一帧、t 每帧前进 si(脚本化时钟, 与旧「每请求恰推进一格」同款墙钟解耦)。
 *   · 事件驱动的滚动拍几何 = 尾组推进拍(D1 全步进): 显示列 = GET 组点列 + 事件尾点,
 *     首端静止(dx0=0)、末样本逐拍推进(dxN=+si) —— 窗口右沿锚末样本, 曲线随视口 max 缘
 *     滑动。旧断言里「min 缘滑一格/dx0>0/xs[0] 逐拍右移」相应改「max 缘滑一格/dxN>0/
 *     xsN 逐拍右移」; 边界连续性/拍内平滑/拍内数据冻结/墙钟时限判据不变。
 *   · 零变化拍(F6)在 SSE 主路径不可达: 事件同 t 同值帧 = 零变化信号, 前端**不重画**
 *     (_qbStreamAppend 同值返回 false)—— 事件驱动的 build 恒带真变化。该面唯一可达
 *     载体 = GET 落同列(30s 对账/降级轮询), 用例改走**降级路径**(票据 503 x3 -> GET
 *     轮询接管, 每 si 一发同列 -> 零变化拍), 语义与旧桩完全同构。
 *   · 相位翻动拍(A2 24h 案)同理: 翻动帧来自 GET 列几何(fold 相位), SSE 事件只追加尾点
 *     造不出翻动 —— 该案改走降级路径脚本化 GET 列, 翻动拍签名断言逐字保留。
 *   · A5 改写(计划 E5/阶段 3 验收): 「冻结期终点=末样本不动」—— 泵推 3 拍(活跃态:
 *     墨达判定线 + xsN 逐拍推进)后停推, 断言冻结窗(>=3s)内 xsLen/xsN/min/max 逐帧
 *     恒定且 max===xsN(终点钉判定线)—— 旧「尾 6 桶真缺口断线」像素面归 traffic-gap-zones
 *     R5(悬停文案面)。
 *   · 泵时序纪律: 先等流 live 再开泵(无订阅者时帧被静默丢弃); 用例开头 pumpStop 清残留
 *     (单泵顶槽 + ttl 自停双保险, 防上一用例残留帧串进本用例计数)。
 *   · 泵 t0 锚墙钟(评审 T4b #1, lib 单点 pumpT0): t0 = floor(now/si)*si + si —— 事件 t 恒
 *     > GET 列末(追加分支), 且事件 lastT 跟住墙钟, watchdog(D9: lastT 落后墙钟 >3x si
 *     立即 GET 重拉)不误触发; 泵运行期的 30s 对账/watchdog 重拉落一帧同列 GET 时, tail
 *     归并产出与停推前逐位相同列 -> 零变化拍段(dx0=dxN=0, F6 下 fx 照常在场 —— A3 零变化
 *     拍案已证合法形态)—— A/A2 泵案的 per-run 断言只吃滑动拍段(dxN > 0 且 shift=true),
 *     零变化拍段跳过(评审 T4b #2)。
 *   · 例外(步进连续性案): t0 = 桩列末 + si 或 + 2 si(首帧一格 / 两格两档), 不锚墙钟 ——
 *     墙钟网格与桩列末错开 1~2 个网格时首帧离列末 2 格, S3 拍门即一次 rewin(积压同拍归零,
 *     不带新点的续滑拍只在打断在途时出现)。代价是事件 lastT 落后墙钟约「装桩->开泵耗时」:
 *     落后量超 3x si 期间, 每个推进帧之后 watchdog 都可能再拉一次(推进帧复位 silentPull,
 *     仅受 3s 节流)。拉的是同列 GET: 落在拍间 = 零变化拍段(dxN=0, 被过滤); 落在在途滑动上
 *     = 从在途位续滑的重启拍(disp>0、needsShift=true, dxN>0 过滤不掉), 进推进拍段被归为
 *     续滑拍并吃 per-run 断言(行程下限按本拍自身位移折算, 见该案注)。
 *
 * 三症状判据改写(plan 26-12-10-1049 S1-S5): 轴刻度由「零位移」反转为「随 L0 同量滑移」;
 * 26-12-11 Y 轴固定回归再校: X 轴时间刻度随 L0 滑(CTM.e > 2 且与 stroke 同量), Y 轴速度
 * 刻度钉左缘(CTM.e≈0, axis.stroke 回调抵消 translate), 一帧 +px/-px/+px 三段 translate +
 * 一对 save/restore; 辉光 lineTo 脱离 tail 相位门独立采集, L1 拍尾段并入辉光达 n-1 / 静止拍回 n-1;
 * hidden->visible 同 seq 回场用例(隐藏收口一次 redraw、零残留 rAF、末帧像素=真值帧), 四皮肤覆盖。
 * 26-12-11 偶发 4 曲线(整条重影)回归钉: 强制 anim.yMax 与 u.scales.y.max 分叉(制造"两把尺"),
 * 逐点比辉光 lineTo 的 y 与原生 Path2D 同点 y —— 必须逐点贴合(辉光 y 映射走 valToPos 与原生同源),
 * 修复前同一数据点错开数十 px(截图实证每轨双线), 修复后 y 差 < 1px。
 */

const N = 60;

/** 造一帧 payload(静态列; 推进面归事件泵 —— 见文件头改写注)。vals 可改两轨速率值
 * (A3 用 { up: 0, dl: 0 } 造真 0 稳态流 —— F1 下真 0 仍 Lv.0 静默的对照面) */
function makePayload(base, interval, vals) {
  const up = vals && vals.up !== undefined ? vals.up : 1000;
  const dl = vals && vals.dl !== undefined ? vals.dl : 2000;
  const points = new Array(N).fill(null);
  const totals = new Array(N).fill(null);
  for (let i = 0; i < N; i++) {
    const t = base + i * interval;
    points[i] = { t, dl, up };
    totals[i] = { t, dl, up };
  }
  return {
    points,
    totals,
    limits: [],
    meta: {
      window: '24h',                 // 前端不校验 points 长度 vs window(traffic-gap-zones 同款偏差)
      interval_s: interval,
      // F7(plan 26-11-15-1104 D6)后轮询节奏读生效采样间隔 —— 生产 _meta 单点全窗携带, 桩对齐
      sample_interval_s: interval,
      // schema=2 样本分组契约(26-11-18-0037 D6): raw 段窗恒带; 本桩 k=1 => interval_s = si
      schema: 2,
      stride: 1,
      source: 'qb',
      stale: false,
      server_started_at: base - 3600,  // 远在链末前 -> 接缝提示出 null, 不干扰
    },
  };
}

async function stubFlags(page) {
  await page.route('**/api/webui/flags', async (route) => {
    const json = await (await route.fetch()).json();
    return route.fulfill({ json: { ...json, qb_traffic_enabled: true } });
  });
}

/** 静态 GET 列桩(A/A1/A3/A5/B/C 统一): base 固定一次算定, 每请求回同一帧。推进面归事件泵
 * (泵每帧 t 前进 si 追加尾点), GET 只承担初始列 + 对账基准。返回列末 t(colEnd)。
 * 泵 t0 两种锚: 多数案锚墙钟 pumpT0(lib 单点 —— 评审 T4b #1); 步进连续性案取 colEnd + si
 * 或 colEnd + 2 si(首帧一格 / 两格两档 —— 一格 = 冷起拍不 rewin 的对照, 两格 = S3 拍门必
 * rewin, 见该案注与文件头例外条)。 */
async function stubTrafficColumn(page, interval, vals) {
  const b0 = Math.floor(Date.now() / 1000 / interval) * interval - (N - 1) * interval;
  await page.route('**/api/traffic/qb/torrent/*', (route) =>
    route.fulfill({ json: makePayload(b0, interval, vals) }));
  return b0 + (N - 1) * interval;
}

/** C 用: base 固定 + up 贴底小值(dl 顶格抬 yMax -> up 落绘图区底部 ~2% 处, 近底装饰实料前提)。
 * up=4200 = yMax(210000) x 2%: P6 去钳制/去镜像后环心/粒子恒走真位, 贴底装饰经放宽后的
 * clip(上下缘 = 画布缘)完整可见 —— 近底轨迹仍为 clip 域探针提供实料;
 * 预览假 Δ(impact 0.425 档)target=4200x(1-0.425)=2415 > 0(真 0 不触发)。 */
async function stubTrafficBottom(page) {
  const interval = 30;
  const b0 = Math.floor(Date.now() / 1000 / interval) * interval - (N - 1) * interval;
  const points = new Array(N).fill(null);
  const totals = new Array(N).fill(null);
  for (let i = 0; i < N; i++) {
    const t = b0 + i * interval;
    points[i] = { t, dl: 200000, up: 4200 };
    totals[i] = { t, dl: 200000, up: 4200 };
  }
  const payload = makePayload(b0, interval);
  payload.points = points;
  payload.totals = totals;
  await page.route('**/api/traffic/qb/torrent/*', (route) => route.fulfill({ json: payload }));
}

/** 降级路径取数桩(A2 24h 案 / F6 零变化拍案): 票据端点恒 503(E7) —— 前端连续 3 轮建流
 * 失败(~6-7s)后 degraded, GET 轮询接管(每 si 一发)。A2 24h 案用它脚本化翻动帧(翻动
 * 只能来自 GET 列几何 —— 见文件头改写注), F6 案用它造「每拍落同一列」的零变化拍。 */
async function stubTicket503(page) {
  await page.route('**/api/events/ticket', (route) =>
    route.fulfill({ status: 503, json: { detail: 'event ticket quota exhausted, retry later' } }));
}

/** A2 三窗案(plan 26-11-15-1104)用: 脚本化帧桩 —— 每请求推进一格(墙钟解耦), script 条目
 * 覆盖该请求的窗形态: 'roll' = 正常一格滚动(n 恒) / 'flipA' = 相位翻动拍一(窗起点 +1 格、
 * 窗末点不动、点数 -1 —— 非整倍窗 498->497 形) / 'flipB' = 相位翻动拍二(窗起点不动、窗末点
 * +1 格、点数 +1 —— 497->498 形)。script 尽后恒 roll。meta.window 只作标签(前端不校验
 * points 长度 vs window —— 文件头同款偏差); 三窗(1m/5m/24h)共用同一推进机理, 差异只在桶数
 * (cellPx 级别)。
 * 状态机(base = 下一 roll/flipA 帧的窗起点, 上一帧起点 = base - iv): roll 发
 * [base..base+(cnt-1)iv] 后 base += iv; flipA 发 [base..base+(cnt-2)iv](丢头桶, 末点 =
 * 上一帧末点)后 base += iv / cnt -= 1; flipB 发 [base-iv..base-iv+cnt·iv](起点 = 上一帧
 * 起点不动, 末点 +1 格 —— 评审轮1 finding4: 旧形发 base 起点会把 flipB 变成「起点+1 格/
 * 末点+2 格」的滚动变形)后 cnt += 1(base 不动)。 */
async function stubTrafficScripted(page, n0, interval, windowLabel, script) {
  let base = Math.floor(Date.now() / 1000 / interval) * interval - (n0 - 1) * interval;
  let cnt = n0;
  let calls = 0;
  await page.route('**/api/traffic/qb/torrent/*', (route) => {
    const kind = script && script[calls] ? script[calls] : 'roll';
    calls++;
    const iv = interval;
    let pts;
    let t0;
    if (kind === 'flipA') {
      pts = cnt - 1;            // 丢头桶: 窗起点 +1 格, 末点不动
      t0 = base;
    } else if (kind === 'flipB') {
      pts = cnt + 1;            // 加尾桶: 窗起点不动(= 上一帧起点 = base - iv, base 已前移), 末点 +1 格
      t0 = base - iv;
    } else {
      pts = cnt;                // 正常滚动帧
      t0 = base;
    }
    const up = 1000;
    const dl = 2000;
    const points = new Array(pts).fill(null);
    const totals = new Array(pts).fill(null);
    for (let i = 0; i < pts; i++) {
      const t = t0 + i * iv;
      points[i] = { t, dl, up };
      totals[i] = { t, dl, up };
    }
    const payload = {
      points,
      totals,
      limits: [],
      meta: {
        window: windowLabel,
        interval_s: interval,
        sample_interval_s: interval,   // F7/D6: 轮询节奏读生效采样间隔, 桩对齐生产契约
        schema: 2,                     // 26-11-18-0037 D6: raw 段窗样本分组契约, 本桩 k=1
        stride: 1,
        span_s: (n0 - 1) * iv,         // 26-11-21-1704 起契约必带; 常量(初始列形状, 不随形变) ——
        source: 'qb',                  // (26-11-22-0858)下列头必须随锚走 —— 旧形状桩缺
        stale: false,                  // span_s 会令修剪门关 -> 列头不随锚 -> 左缘漂移
        server_started_at: t0 - 3600,
      },
    };
    // 状态推进与发帧同序: roll/flipA 窗起点右移一格; flipB 只涨点数(起点不动)
    if (kind === 'flipB') {
      cnt += 1;
    } else {
      base += iv;
      if (kind === 'flipA') cnt -= 1;
    }
    return route.fulfill({ json: payload });
  });
}

/** 打开种子流量页签(不点窗口档: A 靠 interval_s=2 出快拍, B 靠 interval_s=30 隔离真拍) */
async function openTorrentTraffic(page) {
  await page.click('nav.tabs [data-view="torrents"]');
  await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
  await page.dblclick('.torrent-row >> nth=0', { force: true });
  const drawer = page.locator('.drawer-dock > .drawer');
  await expect(drawer).toBeVisible({ timeout: 5_000 });
  // 页签文本含 Alt+5 键帽(f081dd53 起), 定位用「流量 」前缀(traffic-gap-zones 同款)
  await drawer.locator('.drawer-tabs button', { hasText: /^流量 / }).click();
  await expect(drawer.locator('.qb-chart-host canvas')).toBeVisible({ timeout: 15_000 });
  return drawer;
}

/**
 * 读种子流 scope 串(T4a: st.streamScope = "torrent:<hash>", 泵 scope 与它逐字同串)。
 */
async function torrentStreamScope(page) {
  const hash = await readInst(page, 'vm.drawer && vm.drawer.hash');
  if (!hash) throw new Error('drawer.hash 取不到(种子抽屉未开)');
  return 'torrent:' + hash;
}

/** 绘制列末样本(预览垫窗前读一次, 泵首帧落地判据: 新尾点已进 uPlot 列 = 真拍已渲染) */
const LAST_TAIL_EXPR = `(() => {
  const u = vm._qbCharts && vm._qbCharts.torrent;
  const xs = u && u.data && u.data[0];
  return xs && xs.length ? xs[xs.length - 1] : null;
})()`;

/**
 * 等泵首帧真拍落地归位并停发周期 beat(预览两案 B/C 垫窗用; 26-11-18-0037 改写: 拍源 =
 * 事件泵首帧)。1500ms 周期 beat 桩存在时 fxBeatAt 在建图期就 >0, 旧判据会立即返回并
 * 抢在泵首帧渲染前 pauseBeatWire(把垫窗拍压掉), 或停在两拍之间再被下一拍起 anim 打断
 * 预览点击。判据改为**绘制列末样本越过垫窗前值** + anim 归位: 泵恰推一帧(steps=1)后
 * 数据静止, 新尾点进 u.data[0] 只可能来自「吸收该帧的判定帧」; 判定与置 __qbBeatPaused
 * 在同一帧 evaluate 内完成(消除判定后到停拍前的竞拍窗), 随后再等一次 anim 归位(停拍瞬间
 * 若恰有在途拍)。页面侧状态判定, 零睡等。
 */
async function waitForPumpBeatSettledAndPause(page, prevTail) {
  await expect.poll(() => withVm(page, `
    const u = vm._qbCharts && vm._qbCharts.torrent;
    const xs = u && u.data && u.data[0];
    const ok = (vm.fxBeatAt || 0) > 0 && !!u && !!u._qbBeat && !u._qbBeat.anim
      && !!xs && xs.length > 0 && xs[xs.length - 1] > ${Number(prevTail)};
    if (ok) window.__qbBeatPaused = true;
    return ok;
  `), {
    message: '泵首帧真拍未完全落地归位(新尾点未进绘制列 / fxBeatAt 未写 / anim 未清 —— '
      + '预览窗会被真值抢占或主区在途忽略截断)', timeout: 15_000,
  }).toBe(true);
  await expect.poll(() => readInst(page, `(() => {
    const u = vm._qbCharts && vm._qbCharts.torrent;
    return !!u && !!u._qbBeat && !u._qbBeat.anim;
  })()`), {
    message: '停拍瞬间在途拍未落地归位', timeout: 15_000,
  }).toBe(true);
}

/** 图记录快照(xs 界值/尾值/x 尺) —— 预览前后各取一次, 断言「真值零改写 + 末帧还原」 */
const SNAP_EXPR = `(() => {
  const vm = ${INST};
  const u = vm._qbCharts && vm._qbCharts.torrent;
  if (!u || !u.data || !u.data.length) return null;
  const xs = u.data[0];
  const n = xs.length;
  let cks = 0;
  for (let i = 0; i < n; i++) cks += xs[i];
  return { xsLen: n, xs0: xs[0], xsN: xs[n - 1], xsCks: cks,
    tailUp: u.data[1] ? u.data[1][n - 1] : null, tailDl: u.data[2] ? u.data[2][n - 1] : null,
    min: u.scales.x.min, max: u.scales.x.max };
})()`;

async function readSnapshot(page) {
  const snap = await page.evaluate(SNAP_EXPR);
  if (!snap) throw new Error('图记录取不到(vm._qbCharts.torrent 未建图)');
  return snap;
}

/** 帧序列按「主区拍段」分组: 连续 impact 相位帧为一段(F1 后滚窗拍之间常驻次区相位 tail,
 * anim 全程为真 —— 拍段只能按相位切, 见文件头 S3a 复核注)。A/A1/A3 复用。 */
function beatRuns(frames) {
  const runs = [];
  let cur = null;
  for (const f of frames) {
    if (f.anim && f.phase !== 'tail') {
      if (!cur) { cur = []; runs.push(cur); }
      cur.push(f);
    } else {
      cur = null;
    }
  }
  return runs;
}

/** 按拍身份切段(步进连续性案与 A2 全帧案共用; beatRuns 被 A/A1/A3/A5 共用, 行为不动): 相位
 *  切法同 beatRuns, 另加一条 —— anim 对象换新(探针 bid 变)即断段, 一段 = 一次判定帧起拍。
 *  判定帧打断在途拍时新 anim 直接是 impact 相位、两拍之间无非 impact 帧, 只按相位切会把两拍
 *  并成一段(B3 拆步追平拍在 +800ms 起拍, 慢容器里被下一帧打断即并段): 步进案「拍内 xs 末值
 *  冻结」假红, A2 案跨拍 xs[0] 变化也会让「拍内 xs[0] 冻结」假红 —— 两案都须按拍身份断段。 */
function beatRunsById(frames) {
  const runs = [];
  let cur = null;
  for (const f of frames) {
    if (f.anim && f.phase !== 'tail') {
      if (!cur || cur[cur.length - 1].bid !== f.bid) { cur = []; runs.push(cur); }
      cur.push(f);
    } else {
      cur = null;
    }
  }
  return runs;
}

/** 在途滑动帧: anim 在 impact 相位且 needsShift(那一拍正在滑)。判定帧的上一采样帧是这种帧 =
 *  本拍从在途位打断起拍 —— 接缝边界例外(评审 F2)与冷起拍判据(评审 F7)同用此式。 */
function isSlidingFrame(f) {
  return !!(f && f.anim && f.phase !== 'tail' && f.shift);
}

/** 段末未被采到的拍段(评审 F10 从 per-run 循环提成函数, 判据与原循环内写法逐字一致; 步进
 *  连续性案与 A2 全帧案共用)。两种来路 —— 被打断: 紧随本段的采样帧仍在 impact 相位(拍段按拍身份切, 见
 *  beatRunsById —— 紧随帧还在 impact 就必然换了拍身份)= 判定帧在本段 impact 相位在途时起拍
 *  (新数据到 / 静默拍追平续判 / 同列 GET 续滑); 已收敛但没采到段末: 末帧带兜底截断标记 —— 采样器
 *  每帧先于拍帧回调, 收敛发生在末次采样之后那一帧, 下一采样帧之前第 4 个数据拍已起拍(兜底
 *  停止, 见采样器注)。段末没被采到时行程、采样帧数、墙钟都不是「一拍」的量, per-run 断言不验
 *  这三项; 段起点的边界、单调、一拍一格、数据冻结照验。 */
function isCutRun(frames, run) {
  const next = frames[frames.indexOf(run[0]) + run.length];
  return !!(next && next.anim && next.phase !== 'tail') || !!run[run.length - 1].cut;
}

/** 语义色现值(--today-up/--today-down)的 computed rgb(traffic-fx-anchor 同款, A5 用) */
async function readTokenColors(page) {
  return page.evaluate(`(() => {
    const probe = document.createElement('span');
    probe.style.display = 'none';
    document.body.appendChild(probe);
    const read = (name) => {
      probe.style.color = 'var(' + name + ')';
      return getComputedStyle(probe).color;
    };
    const out = { up: read('--today-up'), down: read('--today-down') };
    probe.remove();
    return out;
  })()`);
}

/* ============================================================================ */

test.describe('节拍动效 · 步进连续性(G2/R1 帧级探针; 26-11-18-0037 阶段 3 改: 拍源=SSE 事件泵)', () => {
  installRuntimeErrorGuard(test);

  /* 首帧格数两档(S3, 固化 INV-2 一次 rewin): gap=1 首帧恰一格 —— 冷起拍积压恰一格, 不命中
   * rewin 的对照档(在途打断起拍的钳一格是合法例外, 见采样后首帧两档对照注); gap=2 首帧离
   * 记账锚两格 —— _qbAnchorJudge 必判 rewin 一次落地(显示锚仍钳一格滑入), rewin 断言只在这档
   * 必达(把 _qbAnchorJudge 的 rewin 门拆掉, 这档即红、一格档照绿)。 */
  for (const [skin, gap] of SKINS.flatMap((s) => [1, 2].map((g) => [s, g]))) {
    test(`[${skin}][首帧${gap}格] 相邻两拍视觉锚边界连续(rewin 允许前跳 <= 一格), 拍内视觉锚平滑滑入, 真值落地 <= animEnd+余量 @fast`, async ({ page, request }) => {
      await pumpStop(request).catch(() => null);   // 清上一用例残留泵(文件头时序纪律)
      await stubFlags(page);
      const colEnd = await stubTrafficColumn(page, 2);
      await openApp(page, skin);
      const drawer = await openTorrentTraffic(page);
      await waitStreamLive(page);

      /* 页面侧 rAF 采样器(先于泵安装 —— 泵首帧立即落, 后装会错过首拍的前帧): 记录每帧的
       * x 尺/数据界值/拍状态(含相位与 dxN —— 尾组推进拍位移在 max 侧, 见文件头改写注);
       * 第 3 个**数据拍**出现且离开 impact 相位即停(三个数据拍 = 三条边界, 每条
       * 边界都有前值可对照; 零变化拍段与追平拍不计 —— 见采样后归类注); 慢环境自持链下等不到
       * 时由第 4 个数据拍起拍兜底停(见兜底停止注)。零固定睡等。 */
      await page.evaluate(`(() => {
        const vm = ${INST};
        window.__fs = { frames: [], starts: 0, done: false, bid: 0, lastA: null,
          dataXsN: null, lastAnchor: null };
        const tick = () => {
          const fs = window.__fs;
          if (fs.done) return;
          const u = vm._qbCharts && vm._qbCharts.torrent;
          if (u && u._qbBeat && u.data && u.data.length) {
            const a = u._qbBeat.anim;
            const xs = u.data[0];
            const n = xs.length;
            /* 拍身份: anim 对象换新 = 一次新的判定帧起拍(打断在途拍时新 anim 直接是 impact
             * 相位、两拍之间无非 impact 帧, 只看相位分不出两拍) */
            if (a && a !== fs.lastA) fs.bid++;
            fs.lastA = a || null;
            const prevAnchor = fs.lastAnchor;
            const tailT = xs[n - 1];
            fs.lastAnchor = u._qbBeat.anchor;
            const fr = {
              t: performance.now(),
              anim: !!a,
              phase: a ? a.phase : null,
              dx0: a ? (a.anchorTo - a.anchorFrom) : null,
              dxN: a ? (a.anchorTo - a.anchorFrom) : null,
              shift: a ? a.needsShift : null,
              animEnd: a && a.tl ? a.tl.animEndMs : null,
              min: u.scales.x.min,
              max: u.scales.x.max,
              span: u._qbBeat.span,
              dispAnchor: u._qbBeat.dispAnchor,   // 绘制层视觉锚(S5: scales 一拍一次钉, 逐帧只动它)
              afrom: a ? a.anchorFrom : null,
              ato: a ? a.anchorTo : null,
              w: u.bbox.width,
              dpr: (typeof uPlot !== 'undefined' && uPlot.pxRatio) || 1,
              xsLen: n, xs0: xs[0], xsN: tailT,
              tailUp: u.data[1] ? u.data[1][n - 1] : null,
              tailDl: u.data[2] ? u.data[2][n - 1] : null,
              bid: fs.bid,                  // 拍身份(切段用)
              anchor: u._qbBeat.anchor,     // 记账锚 = 判定帧写入的视口目标
              step: u._qbBeat.step,         // 组距标称(一格的秒数)
              /* S3 单次 rewin 语义(_qbAnchorJudge): 积压格数 = ceil((尾样本 − 上一记账锚) / 组距)
               * >= 2 即 rewin 一次落地整份快照; 显示锚钳一格滑入(_qbBeatStart 的
               * anchorPrev = max(from, anchorTo - step)), 不再有旧拆步 cap / armed 追平拍。
               * 标记必须含产品实测形态(anim.anchorFrom = 钳后显示锚): 仅凭数据积压 >= 2 格是
               * 自算启发式, 拆掉 rewin 门(anchorFrom 退成 anchorTo - 积压 >= 2 格)时该标记须转
               * false, gap=2 的 rewin 断言才能真抓到回归。 */
              rewin: (() => {
                const step = u._qbBeat.step > 0 ? u._qbBeat.step : 0;
                const cells = step > 0 && prevAnchor > 0
                  ? Math.ceil(Math.max(0, tailT - prevAnchor) / step) : 0;
                return cells >= 2 && !!a && step > 0
                  && Math.abs((a.anchorTo - a.anchorFrom) - step) <= 1e-6;
              })(),
            };
            const inImpact = !!(a && a.phase !== 'tail');
            /* 数据拍计数(评审 T4b #2 口径的推广): 推进拍(dxN>0 且 shift)且末样本相对上一个已计
             * 数据拍前移 —— 一帧一事件点; 零变化拍(dxN=0, 对账 GET 落同列)与追平拍/打断续滑拍
             * (末样本不变)都不计, 与采样后的数据拍/追平拍归类同口径 */
            const dataStart = inImpact && fr.dxN > 0 && fr.shift && fr.xsN !== fs.dataXsN;
            /* 兜底停止: 既有停止条件要等「离开 impact」, 前提是链会收尾。慢环境(rAF 帧距约
             * 200ms 以上, dt 钳 100ms 把 480ms 主区拉到 1s 多)下有一种自持链: 任一推进拍在途时
             * 下一判定帧到来(一格档靠同列 GET 起的续滑拍被下一数据帧打断), 判定帧从在途位起算
             * 剩余积压(含或不含新格)> 一格, 合法地钳一格(re-win); 主区又跨过下一个帧间隔, 再被
             * 打断、再钳一格 —— 每拍仍只前进一格(INV-2), 是合法生产行为不是回归, 但采样器永远
             * 等不到停止条件。第 4 个数据拍起拍时仍未停即兜底: 该拍首帧不入窗, 上一采样帧打标记,
             * 其所在段按「段末未被采到」处理(被打断, 或已收敛但下一采样帧前第 4 个数据拍已起拍;
             * 见 isCutRun 注)。常规环境第 3 个数据拍收尾即停, 走不到这里。 */
            if (dataStart && fs.starts >= 3) {
              fs.frames[fs.frames.length - 1].cut = true;
              fs.done = true;
              return;
            }
            fs.frames.push(fr);
            if (dataStart) {
              fs.starts++;
              fs.dataXsN = fr.xsN;
            }
            if (fs.starts >= 3 && !inImpact) fs.done = true;
          }
          requestAnimationFrame(tick);
        };
        requestAnimationFrame(tick);
      })()`);
      /* 事件泵(采样器已先装 —— 见上): 每 2s 一帧、t 每帧 +2(= 组距), 首帧 t = 桩列末 + 2 x gap
       * (首帧 gap 格 —— 文件头「例外」条), 此后每帧恰一格; 值恒定 -> L1 静默(needsTail=false),
       * 拍只剩 L0 视口滑动(max 缘), 边界断言不被数值收敛干扰。 */
      await pumpStart(request, { scope: await torrentStreamScope(page), si: 2, t0: colEnd + 2 * gap });
      await expect.poll(() => readInst(page, 'window.__fs === undefined ? false : window.__fs.done === true'), {
        message: '三个数据拍未在预算内采满(事件泵 2s 一帧, 三拍约 7s; 超时=SSE/节拍链路断了)',
        timeout: 30_000,
      }).toBe(true);
      const frames = await page.evaluate(() => window.__fs.frames);

      /* 拍段 = 一次判定帧起拍(beatRunsById: 相位切 + 拍身份切, 见函数注)。零变化拍段过滤
       * (评审 T4b #2): 泵运行期的 30s 对账/watchdog 静默重拉落一帧同列 GET 且滑动不在途 ->
       * tail 归并同列 -> 数据零推进拍(anim dx0=dxN=0, F6 下 fx 照常在场 —— A3 零变化拍案
       * 已证合法形态), 视口/数据零位移, 吃进「max 缘滑一格/dxN>0」判据即假红 —— per-run 断言
       * 只吃推进拍段(dxN > 0 且 shift)。
       *
       * 推进拍段分两类(S3 尾锚显式视口 / _qbAnchorJudge 一次 rewin): 末样本相对上一推进段前移
       * = **数据拍**(一帧一事件点); 末样本不变 = **续滑拍**, 不带新数据, 归上一数据拍 ——
       *   上一推进段在途被打断 —— 同列 GET 落在滑动上, 或下一 beat 到来时上一拍仍在滑 ——
       *   从在途位续滑, 位移 = 剩余量, 可远小于一格。
       * 积压 >= 2 格由 _qbAnchorJudge 在同拍一次 rewin 归零(显示锚钳一格滑入), 旧「2~4 格拆步
       * cap + 定时器追平拍」已退役, 故不再要求拆步追平拍出现。 */
      const runs = beatRunsById(frames);
      const advRuns = runs.filter((r) => r[0].dxN > 0 && r[0].shift);
      const dataRuns = [];
      const catchRuns = [];
      advRuns.forEach((r, i) => {
        if (i === 0 || r[0].xsN !== advRuns[i - 1][0].xsN) dataRuns.push(r); else catchRuns.push(r);
      });
      expect(dataRuns.length, '采样窗内应记录到 >= 3 个数据拍段(事件泵推进的尾组滚动拍;'
        + ` 全部拍段 ${runs.length} 个, 其中零变化拍段 ${runs.length - advRuns.length} 个、续滑拍 `
        + `${catchRuns.length} 个不计; 各推进拍段首帧点数 [${advRuns.map((r) => r[0].xsLen).join(',')}]`)
        .toBeGreaterThanOrEqual(3);

      /* 首帧两档对照(S3 一次 rewin): 首帧 gap=1 / gap=2 分别制造 1 格 / 2 格积压;
       * 两格档首拍必须命中 _qbAnchorJudge 的 rewin(一次落地整份快照, 显示锚仍钳一格滑入),
       * 一格档冷起拍不 rewin。INV-2 一拍一格仍由下方 per-run dxN <= step 覆盖。 */
      if (gap === 1) {
        expect(dataRuns[0][0].rewin, '首帧一格档: 冷起拍仅一格积压, 不得触发 rewin(两档对照负向臂)')
          .toBe(false);
        /* 兜底不得掩盖主区拉长(评审 F10): 段末未被采到的段免验行程 / 采样帧数 / 墙钟, 而兜底
         * 触发的前提恰是每一拍都被下一判定帧打断 —— 主区被拉长到跨过帧间隔(约 2s 以上)、或
         * impact 相位不收敛的回归正是这个形态: 数据拍全部段末未被采到, 一拍一格 / 单调 / 数据
         * 冻结照过, 用例会由超时红转绿。一格档冷起拍的数据拍不受定时器打断, 只有同列 GET 能
         * 碰它; 全部段末未采到的成因可能是主区跨过帧间隔, 也可能是同列 GET 连着打断在途段 ——
         * 两种都令行程/帧数/墙钟断言全跳过, 故只要求至少一段非 cut, 不把成因唯一归因于主区。 */
        const dataCut = dataRuns.map((r) => isCutRun(frames, r));
        expect(dataCut.some((c) => !c), '首帧一格档: 数据拍里至少一段段末被采到(各数据拍的段末状态 ['
          + `${dataCut.map((c) => (c ? '段末未采到' : '段末已采到')).join(', ')}]; 全部段末未采到`
          + ' = 主区拉长或同列 GET 连续打断, 行程/帧数/墙钟全跳过)')
          .toBe(true);
      } else {
        expect(advRuns.some((r) => r[0].rewin), '首帧两格档: 积压 >= 2 格须命中一次 rewin 落地'
          + `(各推进拍段 rewin 标记 [${advRuns.map((r) => r[0].rewin).join(',')}])`).toBe(true);
        /* 全 cut 防放水(评审 F3): 上面 cut 段免验行程/帧数/墙钟, 慢 CPU 下数据拍若全被判 cut,
         * instant 化(不播 L0)可在 gap=2 全绿 —— 另钉一条与 cut 无关的底线: 采样窗内至少一段
         * 数据拍有段内多帧且视觉锚 dispAnchor 实际推进(段末被截断不妨碍段内照常采样; 若连段内
         * 都不动, 生产已无逐帧滑动)。与 §六「不得全靠兜底, 须保留至少一段完整」同口径, 不看 dataCut。 */
        expect(dataRuns.some((r) => r.length >= 2
          && r[r.length - 1].dispAnchor > r[0].dispAnchor + 1e-6), '首帧两格档: 数据拍至少一段在采样帧内有视觉锚推进'
          + '(防全 cut 时 instant 化被整档放过)').toBe(true);
      }

      for (let i = 0; i < advRuns.length; i++) {
        const run = advRuns[i];
        const idx0 = frames.indexOf(run[0]);
        /* 首拍前帧可能被泵抢跑(帧处理链 $nextTick 先于采样器首个 rAF)—— 有前帧才验边界
         * (i=0 无前帧时跳过, 边界判据由后续两拍承接); 其余断言照验。 */
        const prev = idx0 >= 1 ? frames[idx0 - 1] : null;
        if (prev) {
          expect(idx0, '拍段前必须有前帧(边界对照值)').toBeGreaterThanOrEqual(1);
        }
        /* 段末未被采到(打断 / 兜底截断, 判据与两种来路见 isCutRun 注): 行程、采样帧数、墙钟
         * 不验; 本段起点的边界、单调、一拍一格、数据冻结照验; 段末接缝(下一拍首帧)不验 <=1px
         * (见下), 零回跳由全帧 max 单调判据覆盖。两档同口径。 */
        const cut = isCutRun(frames, run);

        /* 边界连续性(G2 本体, 尾锚显式视口 S5): 判定帧把 u.scales.x 一次钉最终锚
         * [anchorTo - span, anchorTo](两缘同步平移, 不再是「首端恒驻」), 视觉连续性由
         * dispAnchor 承载 —— _qbDrawBegin 把内容平移 (anchorTo - dispAnchor), 故拍首视觉视口
         * = [afrom - span, afrom]。非 rewin 拍须与上一帧视觉视口差 <= 1px; rewin 拍(积压 >= 2 格
         * 一次落地)由 _qbBeatStart 把显示锚钳在 anchorTo - step, 故前跳量恰为
         * (anchorTo - step - prevVis) —— 积压多格时前跳可超一格, 但不越过该钳位、不回退。
         * 视口跨度恒等于 span。
         * 接缝例外(评审 F2): prev 是另一拍在途滑动的 impact 帧时不验 <=1px(续滑拍首帧捕获在途位,
         * 采样器每帧先于拍帧回调执行, 捕获位比末次采样多走一个拍帧距 —— 零回跳由全帧单调覆盖)。 */
        const pxPerUnit = (run[0].w / run[0].dpr) / (run[0].max - run[0].min);
        const cellPx = pxPerUnit * run[0].step;
        const seam = isSlidingFrame(prev);
        expect(Math.abs((run[0].max - run[0].min) - run[0].span),
          `第 ${i + 1} 拍视口跨度须恒等于 span=${run[0].span}`).toBeLessThanOrEqual(1e-6);
        expect(Math.abs(run[0].max - run[0].anchor),
          `第 ${i + 1} 拍视口右缘须等于记账锚 ${run[0].anchor}`).toBeLessThanOrEqual(1e-6);
        if (prev && !seam) {
          const prevVis = prev.dispAnchor != null ? prev.dispAnchor : prev.max;
          const firstVis = run[0].afrom != null ? run[0].afrom : run[0].max;
          const dpxVis = (firstVis - prevVis) * pxPerUnit;
          const maxJumpPx = run[0].rewin
            ? Math.max(0, (run[0].anchor - prevVis - run[0].step) * pxPerUnit) + 2
            : 1;
          expect(dpxVis, `第 ${i + 1} 拍边界视觉锚位移 ${dpxVis.toFixed(3)}px 不得回退`
            + ` [prev.dispAnchor=${prevVis} -> first.afrom=${firstVis}]`).toBeGreaterThanOrEqual(-1);
          expect(dpxVis, `第 ${i + 1} 拍边界视觉锚位移 ${dpxVis.toFixed(3)}px 须 <= `
            + `${maxJumpPx.toFixed(2)}px(${run[0].rewin ? 'rewin 钳位于 anchorTo - step' : '无跳变'})`
            + ` [prev.dispAnchor=${prevVis} -> first.afrom=${firstVis}, anchor=${run[0].anchor}]`)
            .toBeLessThanOrEqual(maxJumpPx);
        }

        /* 拍内平滑(G2 smooth 档, S5 绘制层视觉锚逐帧推进): 视口在 u.scales.x 一拍一次钉终锚,
         * L0 滑入由 st.dispAnchor -> _qbDrawBegin 画布变换表达 —— 验 dispAnchor 行程约半格以上
         * 且逐帧单调不回跳。行程下限按本拍自身位移折算: 续滑拍位移 = 剩余量, 可远小于一格。 */
        const glidePx = (run[run.length - 1].dispAnchor - run[0].dispAnchor) * pxPerUnit;
        const glideMinPx = cellPx * 0.5 * (run[0].dxN / run[0].step);
        if (!cut) {
          expect(glidePx, `第 ${i + 1} 拍视觉锚行程 ${glidePx.toFixed(2)}px 应约本拍位移的一半`
            + `(本拍位移 ${(run[0].dxN / run[0].step).toFixed(3)} 格, >= ${glideMinPx.toFixed(2)}px)`
            + ' —— instant 化(不播 L0)即红')
            .toBeGreaterThanOrEqual(glideMinPx);
          expect(run.length, `第 ${i + 1} 拍应有 >= 3 个采样帧(动画经多帧推进, 非一次跳变)`).toBeGreaterThanOrEqual(3);
        }
        for (let j = 1; j < run.length; j++) {
          expect(run[j].dispAnchor, `第 ${i + 1} 拍第 ${j} 帧视觉锚单调(不回跳)`)
            .toBeGreaterThanOrEqual(run[j - 1].dispAnchor - 1e-6);
          expect(run[j].min, `第 ${i + 1} 拍第 ${j} 帧视口 min 单调(不回跳)`).toBeGreaterThanOrEqual(run[j - 1].min - 1e-6);
          expect(run[j].max, `第 ${i + 1} 拍第 ${j} 帧视口 max 单调(不回跳)`).toBeGreaterThanOrEqual(run[j - 1].max - 1e-6);
        }
        expect(run[0].dx0, `第 ${i + 1} 拍锚位移必须 >= 0(单调锚 —— 尾锚显式视口两缘同步平移)`).toBeGreaterThanOrEqual(0);
        expect(run[0].dxN, `第 ${i + 1} 拍 dxN 必须为正(末样本逐拍推进 —— D1 全步进主信号)`)
          .toBeGreaterThan(0);
        /* INV-2 一拍一格(plan 26-11-26-2333 §01): 每个判定帧起拍的视觉锚位移 dxN <= 一格
         * (组距标称) —— 数据拍与续滑拍同验; 积压 >= 2 格由 _qbAnchorJudge 一次 rewin 钳一格
         * 滑入, 单拍滑多格即 B3 拍门回潮。 */
        expect(run[0].dxN, `第 ${i + 1} 拍视口位移 ${run[0].dxN} 必须不超过一格(${run[0].step})`
          + ' —— 单拍滑多格 = 拍门失效').toBeLessThanOrEqual(run[0].step + 1e-6);

        /* G1 真值落地时限: 拍墙钟 <= animEnd + 900ms(容器软件渲染 rAF 帧距大, dt 钳 100ms
         * 的吞帧机制会拉长墙钟 —— 余量按掉帧形态给, 收紧到 animEnd 是电池面的事) */
        if (!cut) {
          const dur = run[run.length - 1].t - run[0].t;
          expect(dur, `第 ${i + 1} 拍墙钟 ${Math.round(dur)}ms 必须 <= animEnd(${run[0].animEnd}ms)+900ms`).toBeLessThanOrEqual(run[0].animEnd + 900);
        }

        /* 拍内数据冻结: 窗口列与尾值一帧不动(L0 只改视口) */
        for (const f of run) {
          expect(f.xs0, '拍内 xs[0] 冻结(L0 不动 data)').toBe(run[0].xs0);
          expect(f.xsN, '拍内 xs 末值冻结').toBe(run[0].xsN);
        }
      }

      /* 全窗数据不变量(变长点列口径, 26-11-18-0037 阶段 3): 显示列 = GET 组点列 + 事件尾点
       * 逐拍 +1(首端静止 -> 点数单调增, 上限 = _QB_RAW_POINTS_MAX 564 预算); 拍间 xsN 逐拍
       * 右移(末样本推进)、xs0 恒驻(SSE 步进不滚首端); 尾值恒定(L1 静默: 恒定数据零收敛)。 */
      const f0 = frames[0];
      for (const f of frames) {
        expect(f.xsLen > 0 && f.xsLen <= 564, `点数 ${f.xsLen} 必须在预算内(>0 且 <= 564)`)
          .toBe(true);
        expect(f.tailUp, '上传尾值恒定(恒定数据零装饰零收敛)').toBe(f0.tailUp);
        expect(f.tailDl, '下载尾值恒定').toBe(f0.tailDl);
      }
      /* 数据拍逐拍增点(续滑拍与零变化拍段不带新点, 不计入): 常连 1.5s 本地拍源与 2s 事件泵
       * 节奏对齐后恢复「每数据拍严格 +1」精确回归钉, 挡住单次丢拍/重复落列。 */
      for (let i = 1; i < dataRuns.length; i++) {
        expect(dataRuns[i][0].xs0, '相邻两数据拍 xs[0] 恒驻(事件步进不滚首端 —— 首端滚出归 GET 折叠)')
          .toBe(dataRuns[i - 1][0].xs0);
        expect(dataRuns[i][0].xsLen, '相邻两数据拍显示列点数须严格 +1(续滑拍与零变化拍段不加点不计入)')
          .toBe(dataRuns[i - 1][0].xsLen + 1);
        expect(dataRuns[i][0].xsN, '相邻两数据拍 xsN 必须右移(末样本逐拍推进)')
          .toBeGreaterThan(dataRuns[i - 1][0].xsN);
      }
      catchRuns.forEach((run, i) => {
        const head = advRuns[advRuns.indexOf(run) - 1];
        expect(run[0].xsN, `第 ${i + 1} 个续滑拍不带新点(末样本同上一推进拍段 ${head[0].xsN})`)
          .toBe(head[0].xsN);
        expect(run[0].xsLen, `第 ${i + 1} 个续滑拍显示列点数同上一推进拍段`)
          .toBe(head[0].xsLen);
        expect(run[0].xs0, `第 ${i + 1} 个续滑拍不动首端`).toBe(head[0].xs0);
      });

      /* INV-2 无回跳(全帧, 含打断续滑接缝): 显示锚 dispAnchor、视口 max 缘与记账锚只前进不后退
       * —— 摆回 / 打断重建任何一处锚取错(取到上一拍之前)即红。 */
      for (let i = 1; i < frames.length; i++) {
        expect(frames[i].dispAnchor, `第 ${i} 帧视觉锚回跳 [${frames[i - 1].dispAnchor} -> ${frames[i].dispAnchor}]`)
          .toBeGreaterThanOrEqual(frames[i - 1].dispAnchor - 1e-6);
        expect(frames[i].max, `第 ${i} 帧视口 max 缘回跳 [${frames[i - 1].max} -> ${frames[i].max}]`)
          .toBeGreaterThanOrEqual(frames[i - 1].max - 1e-6);
        expect(frames[i].anchor, `第 ${i} 帧记账锚回跳 [${frames[i - 1].anchor} -> ${frames[i].anchor}]`)
          .toBeGreaterThanOrEqual(frames[i - 1].anchor - 1e-6);
      }

      /* 左端连续性(G-B「摆回固有左缺口瞬移」的 e2e 判别面, F5; 事件驱动形态): 全帧曲线左端
       * 像素位 (xs0 - min) x pxPerUnit 必须 <= 1px —— 显式视口 [anchor - span, anchor] 下
       * min 与 xs0 同步平移, 左端恒贴左缘或已滑出; 锚摆错或补点错位会立出一格宽正位, 即红。 */
      for (let i = 0; i < frames.length; i++) {
        const f = frames[i];
        const pxPerUnit = (f.w / f.dpr) / (f.max - f.min);
        const leftEndPx = (f.xs0 - f.min) * pxPerUnit;
        expect(leftEndPx, `第 ${i} 帧曲线左端像素位 ${leftEndPx.toFixed(2)}px 必须 <= 1px(左端贴住`
          + `左缘或已滑出, 格宽 ${((f.w / f.dpr) / f.xsLen).toFixed(2)}px —— 判定帧左端跳进一格即红)`)
          .toBeLessThanOrEqual(1);
      }
    });
  }
});

test.describe('节拍动效 · 预览拍帧级探针(§05.9 面板拍 + G5 背景静态)', () => {
  installRuntimeErrorGuard(test);

  for (const skin of SKINS) {
    test(`[${skin}] 预览期间 xs/x 尺逐帧不变 + dx=0; 背景两点 alpha 恒 0 且相等; 末帧还原真值 @fast`, async ({ page, request }) => {
      await pumpStop(request).catch(() => null);
      await stubFlags(page);
      await stubTrafficColumn(page, 30);
      await openApp(page, skin);
      const drawer = await openTorrentTraffic(page);
      /* 首真拍垫窗(26-11-18-0037 改写): 泵恰推一帧(si=30 = 组距, 末样本推进一格以上)后自停
       * —— 该帧出一次真拍(fxBeatAt 落笔; t0 锚墙钟 pumpT0, 建桩->开泵耗时跨 30s 网格时首帧
       * dxN 为 2 格)。S3 拍门(_qbAnchorJudge)下积压 >= 2 格一次 rewin 落地、显示锚钳一格滑入
       * (不逐格拆步), 判定帧/anim 清场面照走; waitForPumpBeatSettledAndPause 等新尾点进绘制列
       * 且 anim 清空即静图并停发周期 beat。此后数据静止、无后续真拍, 预览交互在静图上进行。 */
      const tail0 = await readInst(page, LAST_TAIL_EXPR);
      await waitStreamLive(page);
      await pumpStart(request, { scope: await torrentStreamScope(page), si: 30, t0: pumpT0(30), steps: 1 });
      await waitForPumpBeatSettledAndPause(page, tail0);

      /* 开面板 -> 高级折叠 -> 把竖扫回声行程钉到 100px(真手势改字段; 回声 span 100 让
       * 探针点 R-130 站在装饰行程之外) */
      await drawer.locator('.qb-chart-host').click({ button: 'right' });
      const panel = page.locator('.fx-panel');
      await expect(panel).toBeVisible({ timeout: 5_000 });
      await panel.locator('.fx-adv summary').click();
      await panel.locator('.fx-row', { hasText: '竖扫回声行程' }).locator('select').selectOption('100');
      await expect.poll(() => readInst(page, 'window.AQB_FX_CFG && window.AQB_FX_CFG.echoSpan'), {
        message: 'echoSpan=100 未贯通 CFG(预览探针的装饰范围前提)', timeout: 5_000,
      }).toBe('100');

      /* 探针点扫描(D4 第 2 类: vm 内部几何探针): 两列各找一段 >= 8px 的透明带取中点。
       * 列 1 = 绘图区中央; 列 2 = 右缘带 R-130(环 <=29px/粒子 <=47px/尾光 6 格/回声 100px
       * 的行程之外)。扫描天然避开曲线/网格的静态像素; 预览期间轴冻结, 几何不漂移。
       * 多候选列(评审 T4b 验证轮补强): x 轴网格竖线随窗口相位落位 —— 单候选列撞上网格
       * 竖线时整列被 1px 竖墨占满(alpha 恒 > 0), 扫描必失败(b0 相位 30s 窗/5min 一轮,
       * 全量轮实测踩中双皮肤同红 —— 同 worker 连续两案桩安装窗同相位)。网格竖线是合法
       * 图墨不是装饰墨 —— 候选列逐个取首个有透明带的列即可, 探针语义(装饰行程之外的
       * 未落墨点)不变; 预览期轴冻结, 选中列整窗有效。候选全部在装饰行程之外: center
       * 0.35-0.55W(距右缘装饰带 >= 0.45W), right R-130..R-170(距回声行程至少 30px)。 */
      const probe = await page.evaluate(`(() => {
        const vm = ${INST};
        const u = vm._qbCharts && vm._qbCharts.torrent;
        if (!u || !u.ctx || !u.bbox) return { error: 'unbuilt' };
        const px = (typeof uPlot !== 'undefined' && uPlot.pxRatio) || 1;
        const L = u.bbox.left / px;
        const T = u.bbox.top / px;
        const W = u.bbox.width / px;
        const H = u.bbox.height / px;
        const R = L + W;
        const devH = u.ctx.canvas.height;
        const pick = (xs, tag) => {
          const miss = [];
          for (const x of xs) {
            const col = u.ctx.getImageData(Math.round(x * px), 0, 1, devH).data;
            const lo = Math.round((T + 24) * px);
            const hi = Math.round((T + H - 24) * px);
            let best = null;
            let run = 0;
            let runStart = -1;
            for (let dy = lo; dy <= hi; dy++) {
              if (col[dy * 4 + 3] === 0) {
                if (run === 0) runStart = dy;
                run++;
                if (!best || run > best.run) best = { run, start: runStart };
              } else {
                run = 0;
              }
            }
            if (best && best.run >= 8) return { x, y: (best.start + Math.floor(best.run / 2)) / px };
            miss.push(Math.round(x) + ':' + (best ? best.run : 0) + 'px');
          }
          return tag + ' 各候选列都找不到 >= 8px 透明带(最长透明带 ' + miss.join(', ')
            + ' —— 扫描区被占满?)';
        };
        const p1 = pick([0.45, 0.40, 0.50, 0.35, 0.55].map((f) => L + W * f), 'center');
        if (typeof p1 === 'string') return { error: p1 };
        const p2 = pick([130, 140, 150, 160, 170].map((d) => R - d), 'right');
        if (typeof p2 === 'string') return { error: p2 };
        return { p1, p2, R };
      })()`);
      if (!probe || probe.error) {
        throw new Error('探针点扫描失败: ' + ((probe && probe.error) || 'evaluate 返回空'));
      }

      /* 装扫描器前取真值快照(预览前), 装完后点「预览一拍」 */
      const snap = await readSnapshot(page);
      await page.evaluate(`((p1, p2) => {
        const vm = ${INST};
        const u = vm._qbCharts.torrent;
        const px = (typeof uPlot !== 'undefined' && uPlot.pxRatio) || 1;
        const cks0 = () => {
          let s = 0;
          const xs = u.data[0];
          for (let i = 0; i < xs.length; i++) s += xs[i];
          return s;
        };
        window.__pf = { frames: [], done: false, sawAnim: false,
          snap: { min: u.scales.x.min, max: u.scales.x.max, xsCks: cks0() }, p1, p2, dpr: px };
        const tick = () => {
          const pf = window.__pf;
          if (pf.done) return;
          const u2 = vm._qbCharts && vm._qbCharts.torrent;
          if (u2 && u2.ctx && u2.data && u2.data.length) {
            const a = u2._qbBeat && u2._qbBeat.anim;
            let cks = 0;
            const xs = u2.data[0];
            for (let i = 0; i < xs.length; i++) cks += xs[i];
            const g1 = u2.ctx.getImageData(Math.round(pf.p1.x * pf.dpr), Math.round(pf.p1.y * pf.dpr), 1, 1).data;
            const g2 = u2.ctx.getImageData(Math.round(pf.p2.x * pf.dpr), Math.round(pf.p2.y * pf.dpr), 1, 1).data;
            const fx = a && a.fx ? a.fx : null;
            const parts = fx
              ? (fx.specs.up ? fx.specs.up.length : 0) + (fx.specs.dl ? fx.specs.dl.length : 0)
                + (fx.specs.merge ? fx.specs.merge.length : 0)
              : 0;
            pf.frames.push({
              anim: !!a,
              isPreview: !!(a && a.preview !== undefined),
              dx0: a ? (a.anchorTo - a.anchorFrom) : null,
              min: u2.scales.x.min,
              max: u2.scales.x.max,
              xsCks: cks,
              parts,
              g1: [g1[0], g1[1], g1[2], g1[3]],
              g2: [g2[0], g2[1], g2[2], g2[3]],
            });
            if (a && a.preview !== undefined) pf.sawAnim = true;
            if (pf.sawAnim && !a) pf.done = true;
          }
          requestAnimationFrame(tick);
        };
        requestAnimationFrame(tick);
      })(${JSON.stringify(probe.p1)}, ${JSON.stringify(probe.p2)})`);

      await panel.locator('button', { hasText: '预览一拍' }).click();
      await expect.poll(() => readInst(page, 'window.__pf === undefined ? false : window.__pf.done === true'), {
        message: '预览拍未在预算内收场(预览无 tail 相位, 窗 = animEnd 600ms 档; 超时=预览链路断了或假 Δ 零变化)',
        timeout: 15_000,
      }).toBe(true);
      const frames = await page.evaluate(() => window.__pf.frames);

      /* 帧数与预览在场(S4-b 评审 major2 重标): 预览拍**没有 tail 相位** —— _qbBeatFrame 在
       * clock >= tl.animEndMs 时对 preview 直走 _qbPreviewEnd 收口(tail 相位只属于真拍
       * _qbBeatConverge), 采样窗 = animEnd = max(shiftRatio,0.6) x beat = 600ms 档。
       * 下限按两侧实测帧距落数(2026-11-14 诊断跑实测: testbed anim 帧 38 / Windows 37-38,
       * 600ms 窗两侧都 ≈16ms/帧全速 —— 本量具是轻 canvas, 不是 41.7m/344 例那种重渲染面;
       * 容器慢是重负载 spec 的形态差异): anim 帧 >= 3 证明「预览真的跑了且被逐帧采样」,
       * 全帧 >= 3 再证采样器跨过了「动画在场 -> 归位」边界(done 条件的结构性结果);
       * 下限 3 只吃「预览在途 rAF 完全饿死」的病理形态, 常规负载余量一个量级。
       * 逐帧不变性断言(min/max/xsCks/背景两点)与帧数无关 —— 帧距变大只降低采样密度。 */
      expect(frames.length, '采样窗应有 >= 3 帧(采样器须跨过预览收场边界)').toBeGreaterThanOrEqual(3);
      /* F8/F6 后本桩(静态正值)开场 ~1.5s 处有一次首拍重试拉数 -> 真零变化拍(anim 在场但非
       * 预览)。预览语义断言只吃**预览帧**(isPreview 令牌过滤); 全帧不变量(min/max/xsCks/
       * 背景两点)仍吃全窗 —— 零变化拍零视口/数据提交, 装饰行程不达探针点, 两类帧同窗成立。 */
      const previewFrames = frames.filter((f) => f.isPreview);
      expect(previewFrames.length, '预览动画必须有采样帧(预览一拍真的跑了; 600ms 窗在慢机约 3-4 帧)')
        .toBeGreaterThanOrEqual(3);

      /* 全帧不变量: xs 列与 x 尺逐帧不变(§05.9: 预览不动数据面; 零变化真拍同不改写) */
      for (const f of frames) {
        expect(f.min, 'u.scales.x.min 逐帧不变(预览/零变化拍零 setScale x)').toBe(snap.min);
        expect(f.max, 'u.scales.x.max 逐帧不变').toBe(snap.max);
        expect(f.xsCks, 'u.data[0] 逐帧不变(窗口列零变化)').toBe(snap.xsCks);
      }
      /* 预览帧语义: preview 令牌在场 + dx ≡ 0 + 粒子预算 */
      for (const f of previewFrames) {
        expect(f.dx0, '预览锚位移 ≡ 0(不动窗口 —— anchorFrom === anchorTo)').toBe(0);
        expect(f.parts, '粒子 spawn 清单合计必须 <= 32(I9 两轨合计)').toBeLessThanOrEqual(32);
      }
      expect(previewFrames[0].parts, '预览假 Δ(Lv.2+)必须有装饰清单在场(零装饰=探针空转)').toBeGreaterThanOrEqual(2);

      /* G5 背景两点: 整窗每帧 alpha 恒 0(任何铺底/呼吸即红)且两点相等(均未落墨) */
      for (const f of frames) {
        expect(f.g1[3], '背景点 1(绘图区中央)alpha 恒 0').toBe(0);
        expect(f.g2[3], '背景点 2(右缘带, 装饰行程之外)alpha 恒 0').toBe(0);
        expect(f.g1, '两点像素相等(均未落墨 —— 「背景 RGB 恒定且两点相等」的画布采样面)').toEqual(f.g2);
      }

      /* 末帧还原真值(假值不留痕): 预览收场后 xs/尾值/x 尺与预览前快照逐值相等 */
      const endSnap = await readSnapshot(page);
      expect(endSnap.tailUp, '预览末帧必须还原上传真值').toBe(snap.tailUp);
      expect(endSnap.tailDl, '预览末帧必须还原下载真值').toBe(snap.tailDl);
      expect(endSnap.min).toBe(snap.min);
      expect(endSnap.max).toBe(snap.max);
      expect(endSnap.xsCks).toBe(snap.xsCks);
    });
  }
});

test.describe('节拍动效 · 裁剪面机制探针(F5+P6/A6, plan 26-11-14-1313 + 26-11-26-0227 §03.3; B5 渲染对齐记账)', () => {
  installRuntimeErrorGuard(test);

  for (const skin of SKINS) {
    test(`[${skin}] 预览拍 fx 段主 clip = P6 上下缘放宽到画布缘 + F5 右缘放宽, 束体自含 clip 只右缘放宽; 预览逐帧出装饰 @fast`, async ({ page, request }) => {
      /* B5 改版说明(量具面对齐本环境): 原版在 rAF 渲染间读右缘带像素 —— 本环境(Windows
       * 无 testbed, headless 软件光栅)实测渲染管线落定后的画布读不到装饰墨(B5 取证: 装饰
       * 墨只在渲染管线内可观测, rAF 渲染间读数恒 0 假阴性; 真滚窗拍/预览两条路径同样),
       * 像素探针在此不可落地。改为**渲染对齐记账**: 包住图的 drawAxes 钩子 + ctx.rect 记
       * 账(运行时包装, 只读不改生产逻辑 —— 与 vm 内部时序探针同类), 直接钉裁剪域口径本身
       * (P6 + F5): fx 段主 clip = rect(L, 0, max(W, canvasW-L), canvasH) —— 右缘放宽到画布右
       * 缘(F5)且上下缘放宽到画布上下缘(P6); 束体自含 clip 只右缘放宽(上下缘 = 绘图区)。
       * 与电池 G0 的 clip 实参记账同契约, 在真浏览器真渲染路径上复核。预览的假 Δ 让每帧都
       * 有提交重绘, 记账逐渲染可读; 环心钳制与粒子镜像已退役(P6), 由电池 G11/G12 反向钉。 */
      await pumpStop(request).catch(() => null);
      await stubFlags(page);
      await stubTrafficBottom(page);
      await openApp(page, skin);
      const drawer = await openTorrentTraffic(page);
      /* 同 B: 泵恰推一帧(si=30 = 组距, t0 锚墙钟 pumpT0)后自停, 真拍落地归位才开预览
       * (记账窗被抢占截断) */
      const tail0 = await readInst(page, LAST_TAIL_EXPR);
      await waitStreamLive(page);
      await pumpStart(request, { scope: await torrentStreamScope(page), si: 30, t0: pumpT0(30), steps: 1 });
      await waitForPumpBeatSettledAndPause(page, tail0);

      await drawer.locator('.qb-chart-host').click({ button: 'right' });
      const panel = page.locator('.fx-panel');
      await expect(panel).toBeVisible({ timeout: 5_000 });

      /* 渲染对齐记账器: 包 drawAxes 钩子, 记录每次渲染的 fx 段 clip 实参(_qbDrawFx 产
       * 主 clip + 束体自含 clip 恰 1-2 笔)与 anim 态; bbox/画布尺寸每帧现读。 */
      await page.evaluate(`(() => {
        const vm = ${INST};
        const u = vm._qbCharts && vm._qbCharts.torrent;
        if (!u || !u.ctx || !u.bbox) throw new Error('unbuilt');
        window.__cp = { frames: [], sawPreview: false, done: false };
        // drawAxes[0] 自 26-12-11 起是 _qbDrawYAxisResume(Y轴固定恢复), fx 装饰段顺移到 [1];
        // 按函数名定位真 fx 钩子, 避免钩子顺序再变时包错(包到 resume 会记不到 clip 恒空)。
        const fxIdx = u.hooks.drawAxes.findIndex((h) => String(h).includes("_qbDrawFx"));
        const oi = fxIdx >= 0 ? fxIdx : 0;
        const orig = u.hooks.drawAxes[oi];
        const kc = u.ctx;
        const oRect = kc.rect.bind(kc);
        kc.rect = function (x, y, w, h) {
          const st = u._qbBeat;
          if (st && st.anim && st.anim.fx && window.__cp.rects) {
            window.__cp.rects.push([x, y, w, h]);
          }
          return oRect(x, y, w, h);
        };
        u.hooks.drawAxes[oi] = function (uu) {
          window.__cp.rects = [];
          const r = orig.apply(this, arguments);
          try {
            const cp = window.__cp;
            if (cp.done) return r;
            const a = uu._qbBeat && uu._qbBeat.anim;
            const isPreview = !!(a && a.preview !== undefined);
            const px = (typeof uPlot !== 'undefined' && uPlot.pxRatio) || 1;
            cp.frames.push({
              isPreview,
              hasFx: !!(a && a.fx),
              lv: a && a.fx ? a.fx.lv : 0,
              clip: cp.rects.slice(),
              L: uu.bbox.left / px, T: uu.bbox.top / px,
              W: uu.bbox.width / px, H: uu.bbox.height / px,
              cw: uu.ctx.canvas.width / px, ch: uu.ctx.canvas.height / px,
            });
            if (isPreview) cp.sawPreview = true;
            if (cp.sawPreview && !a) cp.done = true;
          } catch (e) { /* 记账异常不干扰渲染 */ }
          return r;
        };
      })()`);
      if (await page.evaluate(() => !window.__cp)) {
        throw new Error('记账器未装上(画布/几何取不到)');
      }

      await panel.locator('button', { hasText: '预览一拍' }).click();
      await expect.poll(() => readInst(page, 'window.__cp === undefined ? false : window.__cp.done === true'), {
        message: '预览拍未在预算内收场(裁剪记账采样窗; 超时=预览链路断了或假 Δ 零变化)',
        timeout: 15_000,
      }).toBe(true);
      const frames = await page.evaluate(() => window.__cp.frames);
      const previewFrames = frames.filter((f) => f.isPreview && f.hasFx);
      expect(previewFrames.length, '预览渲染必须有带 fx 的采样帧(F5 记账要逐渲染核对 clip 实参)')
        .toBeGreaterThanOrEqual(3);

      /* F5+P6 机制钉: fx 段每个渲染的 clip 实参分两类 ——
       *   · 主 clip = rect(L, 0, max(W, canvasW-L), canvasH): width = max(W, canvasW-L) 且右沿
       *     = 画布右缘(F5 右缘放宽; 回潮 = width 恰 W / 右沿 = 绘图区右缘, 即红), 上/下缘 =
       *     画布顶/底缘(P6; 回潮 = 上沿 T / 高恰 H, 即红);
       *   · 束体自含 clip = rect(L, T, max(W, canvasW-L), H): 只右缘放宽, 上下缘保持绘图区。
       *   判别式: 上沿 = 0(画布顶缘)者为 P6 主 clip, 上沿 = T 者为束体自含 clip。 */
      /* 装饰段逐元素窗(模板保真二轮 S2 口径): 粒子 <=0.55xbeat / 环 0.6xbeat / 束 fade 与
       * 顶门 0.7xbeat / 切片 0.25xbeat —— 窗内绘制才落 clip; 逐元素窗的有界断言在电池面
       * (visual_engine/scan_band), 本探针只核每个 fx 渲染的 clip 实参机制; 窗后 fx 在场而零
       * rect 属正常帧, 不入断言域 */
      const clipped = previewFrames.filter((f) => f.clip.length > 0);
      expect(clipped.length, '冲击窗内的预览渲染必须 >= 3 帧(装饰路径真的在画)').toBeGreaterThanOrEqual(3);
      for (let i = 0; i < clipped.length; i++) {
        const f = clipped[i];
        expect(f.clip.length, `第 ${i} 渲染 clip 笔数必须 1-2(主 clip 恒有; 冲击窗内束体自含 clip 在场)`)
          .toBeLessThanOrEqual(2);
        for (const [x, y, w, h] of f.clip) {
          const isMain = Math.abs(y) <= 1;   // P6 主 clip 上缘 = 画布顶缘(束体自含 clip 上缘 = T > 0)
          expect(Math.abs(x - f.L), `第 ${i} 渲染 clip 左沿 ${x} 必须 = 绘图区左沿 ${f.L}`).toBeLessThanOrEqual(1);
          expect(w, `第 ${i} 渲染 clip 宽 ${w} 必须 = max(W=${f.W}, canvasW-L=${f.cw - f.L})`
            + '(F5 右缘放宽到画布右缘)').toBeGreaterThanOrEqual(f.W - 1);
          expect(Math.abs(w - Math.max(f.W, f.cw - f.L)), `第 ${i} 渲染 clip 宽 ${w} 必须恰 = `
            + `max(W, canvasW-L) = ${Math.max(f.W, f.cw - f.L)}`).toBeLessThanOrEqual(1);
          expect(Math.abs(x + w - f.cw), `第 ${i} 渲染 clip 右沿 ${x + w} 必须 = 画布右缘 ${f.cw}`
            + '(右缘留白是装饰可见域 —— F5)').toBeLessThanOrEqual(1);
          if (isMain) {
            expect(Math.abs(h - f.ch), `第 ${i} 渲染主 clip 高 ${h} 必须 = 画布高 ${f.ch}`
              + '(P6: 上下缘放宽到画布缘 —— 退回绘图区上下沿即红)').toBeLessThanOrEqual(1);
          } else {
            expect(Math.abs(y - f.T), `第 ${i} 渲染束体 clip 上沿 ${y} 必须 = 绘图区上沿 ${f.T}`).toBeLessThanOrEqual(1);
            expect(Math.abs(h - f.H), `第 ${i} 渲染束体 clip 高 ${h} 必须 = 绘图区高 ${f.H}`
              + '(束体只右缘放宽 —— P6 不动束体上下缘)').toBeLessThanOrEqual(1);
          }
        }
      }
    });
  }
});

test.describe('节拍动效 · A1 稳态流每拍 Lv.1 反馈(F1 等级门的调度器观测面, plan 26-11-14-1313)', () => {
  installRuntimeErrorGuard(test);

  for (const skin of SKINS) {
    test(`[${skin}] 恒定正值稳态流: 每个滚窗拍 anim.fx 恒在场(lv>=1), 真值零改写 @fast`, async ({ page, request }) => {
      /* A1 量法口径(计划 §01: 「拍窗内右缘装饰带像素量显著高于拍间基线」)在本环境的落点
       * 说明: 真滚窗拍的渲染管线落定后, 画布在渲染间读不到装饰墨(B5 取证 —— headless
       * 软件光栅), 像素强度面不可落地; 现落点 = 本用例的调度器在场断言(稳态流(delta≈0
       * 且值>0)下每个滚窗拍 anim.fx 恒在场且 lv>=1 —— S7b 电池口径的真机面, 等级门回潮
       * 即 fx 整段缺席)+ 电池 spawn/clip 面(F1e2/S7b/G0), 与计划量法「像素量 >> 基线」
       * 的偏差记 S3b 回写。另钉尾点零改写(装饰不触碰真值面)。拍源 = 事件泵(26-11-18-0037
       * 阶段 3 改写): 每 2s 一帧, 恒定值下 L1 零提交, 拍 = L0 位移 + Lv.1 装饰 spawn。 */
      await pumpStop(request).catch(() => null);
      await stubFlags(page);
      await stubTrafficColumn(page, 2);
      await openApp(page, skin);
      const drawer = await openTorrentTraffic(page);
      await waitStreamLive(page);

      /* 页面侧 rAF 采样器(A 同款拍段计数; 先于泵安装 —— 泵首帧立即落): 每帧记 anim 相位/
       * fx 在场与等级/尾值。恒定值下 L1 零提交(needsTail=false), 拍 = L0 位移 + Lv.1
       * 装饰 spawn(S7b 口径)。零变化拍段(对账 GET 落同列)fx 也照常在场 lv>=1 —— 本体
       * 断言「每拍 lv>=1」对两类拍段同真, 无需过滤(评审 T4b #2 核对结论)。 */
      await page.evaluate(`(() => {
        const vm = ${INST};
        const u = vm._qbCharts && vm._qbCharts.torrent;
        if (!u || !u.ctx || !u.bbox) throw new Error('unbuilt');
        const px = (typeof uPlot !== 'undefined' && uPlot.pxRatio) || 1;
        window.__a1 = { frames: [], starts: 0, prevImpact: false, done: false };
        const tick = () => {
          const s1 = window.__a1;
          if (s1.done) return;
          const u2 = vm._qbCharts && vm._qbCharts.torrent;
          if (u2 && u2.ctx && u2.data && u2.data.length) {
            const a = u2._qbBeat && u2._qbBeat.anim;
            const xs = u2.data[0];
            const n = xs.length;
            s1.frames.push({
              anim: !!a,
              phase: a ? a.phase : null,
              fxLv: a && a.fx ? a.fx.lv : 0,
              tailUp: u2.data[1] ? u2.data[1][n - 1] : null,
              tailDl: u2.data[2] ? u2.data[2][n - 1] : null,
            });
            const inImpact = !!(a && a.phase !== 'tail');
            if (inImpact && !s1.prevImpact) s1.starts++;
            s1.prevImpact = inImpact;
            if (s1.starts >= 3 && !inImpact) s1.done = true;
          }
          requestAnimationFrame(tick);
        };
        requestAnimationFrame(tick);
      })()`);
      await pumpStart(request, { scope: await torrentStreamScope(page), si: 2, t0: pumpT0(2) });
      await expect.poll(() => readInst(page, 'window.__a1 === undefined ? false : window.__a1.done === true'), {
        message: '三个拍段未在预算内采满(事件泵 2s 一帧, 三拍约 7s; 超时=SSE/节拍链路断了)',
        timeout: 30_000,
      }).toBe(true);
      const frames = await page.evaluate(() => window.__a1.frames);
      const runs = beatRuns(frames);
      expect(runs.length, '采样窗内应记录到 >= 3 个拍段(滚窗拍)').toBeGreaterThanOrEqual(3);

      /* A1 本体(调度器面): 每个滚窗拍至少一帧 anim.fx 在场且 lv>=1 —— 稳态流(delta≈0 且
       * 值>0)每拍出 Lv.1 反馈(F1 下限); 等级门回潮(恒 Lv.0 -> spawn null)即整段缺席。 */
      for (let i = 0; i < runs.length; i++) {
        const lvMax = Math.max(...runs[i].map((f) => f.fxLv));
        expect(lvMax, `第 ${i + 1} 拍 anim.fx 最大等级 ${lvMax} 必须 >= 1(A1: 稳态流每拍出 Lv.1`
          + '反馈 —— F1 等级门回潮整段静默即缺席)').toBeGreaterThanOrEqual(1);
      }

      /* 真值面零污染(I4): 恒定数据零收敛, 尾值逐帧恒真值(装饰/插值不写尾桶) */
      const f0 = frames[0];
      for (const f of frames) {
        expect(f.tailUp, '上传尾值逐帧恒定(装饰不触碰真值面)').toBe(f0.tailUp);
        expect(f.tailDl, '下载尾值逐帧恒定').toBe(f0.tailDl);
      }
      expect(f0.tailUp, '稳态流尾值应为正值(值>0 前提)').toBeGreaterThan(0);
    });
  }
});

test.describe('节拍动效 · A3 零流量(F1 真 0 静默 + 环境层不静默, plan 26-11-14-1313)', () => {
  installRuntimeErrorGuard(test);

  for (const skin of SKINS) {
    test(`[${skin}] 值恒 0 滚窗: L0 视觉锚平滑滑入照常 + anim.fx 恒 null(扫描/粒子静默)+ 菱形旋转仍在 @fast`, async ({ page, request }) => {
      await pumpStop(request).catch(() => null);
      await stubFlags(page);
      await stubTrafficColumn(page, 2, { up: 0, dl: 0 });
      await openApp(page, skin);
      const drawer = await openTorrentTraffic(page);
      await waitStreamLive(page);

      /* 页面侧 rAF 采样器(A/锚 spec 量具合体, 全部只读; 先于泵安装 —— 泵首帧立即落):
       * 每帧记 anim 相位/dx0/dxN/fx 在场/x 尺/菱形 transform。零流量滚窗拍: L0 照常起拍
       * (末样本每拍推进一格 —— max 缘滑), 但真 0 轨 level 0 -> _qbFxLead null -> spawn
       * null -> 零装饰(§05.6/D2 口径, S4-a 电池「双轨真 0 零装饰」的真机面); DOM 常驻菱形
       * 是 CSS 合成器动画, 不吃 canvas 装饰门 —— 旋转照走(A3: 环境层不静默, B4 电池真 0
       * 轨仍显形的 e2e 面)。 */
      await page.evaluate(`(() => {
        const vm = ${INST};
        const u = vm._qbCharts && vm._qbCharts.torrent;
        if (!u || !u.ctx || !u.bbox) throw new Error('unbuilt');
        window.__z3 = { frames: [], mats: new Set(), starts: 0, prevAnim: false, done: false };
        const tick = () => {
          const s = window.__z3;
          if (s.done) return;
          const u2 = vm._qbCharts && vm._qbCharts.torrent;
          if (u2 && u2.ctx && u2.data && u2.data.length) {
            const a = u2._qbBeat && u2._qbBeat.anim;
            const xs = u2.data[0];
            const el = u2._qbFxAnchors && u2._qbFxAnchors.up;
            if (el && el.isConnected) s.mats.add(getComputedStyle(el).transform);
            s.frames.push({
              anim: !!a,
              phase: a ? a.phase : null,
              fx: !!(a && a.fx),
              dx0: a ? (a.anchorTo - a.anchorFrom) : null,
              dxN: a ? (a.anchorTo - a.anchorFrom) : null,
              shift: a ? a.needsShift : null,
              min: u2.scales.x.min,
              max: u2.scales.x.max,
              span: u2._qbBeat.span,
              step: u2._qbBeat.step,
              dispAnchor: u2._qbBeat.dispAnchor,
              afrom: a ? a.anchorFrom : null,
              ato: a ? a.anchorTo : null,
              w: u2.bbox.width,
              dpr: (typeof uPlot !== 'undefined' && uPlot.pxRatio) || 1,
              xsLen: xs.length,
            });
            if (a && !s.prevAnim) s.starts++;
            s.prevAnim = !!a;
            if (s.starts >= 2 && !a) s.done = true;
          }
          requestAnimationFrame(tick);
        };
        requestAnimationFrame(tick);
      })()`);
      /* 事件泵零流量(采样器已先装): 每 2s 一帧、t +2、两轨恒 0(真 0 稳态流 —— A3 的
       * 「零流量但采样活跃」形态, 26-11-18-0037 阶段 3 拍源改写; t0 锚墙钟 pumpT0)。
       * 零变化拍段(对账 GET 落同列)在真 0 下 spawn null 无 anim —— 不进拍段采样,
       * 本体断言域天然只含数据推进拍, 无需过滤(评审 T4b #2 核对结论)。 */
      await pumpStart(request, { scope: await torrentStreamScope(page), si: 2, t0: pumpT0(2), up: 0, dl: 0 });
      await expect.poll(() => readInst(page, 'window.__z3 === undefined ? false : window.__z3.done === true'), {
        message: '两个零流量拍段未在预算内采满(事件泵 2s 一帧; 超时=SSE/节拍链路断了)',
        timeout: 30_000,
      }).toBe(true);
      const frames = await page.evaluate(() => window.__z3.frames);
      const runs = beatRuns(frames);
      expect(runs.length, '采样窗内应记录到 >= 2 个拍段(零流量滚窗拍照常起)').toBeGreaterThanOrEqual(2);

      /* A3 本体 1: L0 视觉锚 dispAnchor 平滑滑入照常 —— 每拍 dxN > 0(尾锚显式视口两缘同步平移)
       * 且 dispAnchor 平滑推进约一格、逐帧单调不回跳(A 用例同款判据的轻量版: 零流量不改数据刷新语义) */
      for (let i = 0; i < runs.length; i++) {
        const run = runs[i];
        /* 首拍前帧可被泵抢跑($nextTick 先于采样器首个 rAF)—— 本体 1 不读前帧, 免 idx0 断言 */
        const pxPerUnit = (run[0].w / run[0].dpr) / (run[0].max - run[0].min);
        const cellPx = pxPerUnit * run[0].step;
        const glidePx = (run[run.length - 1].dispAnchor - run[0].dispAnchor) * pxPerUnit;
        expect(run[0].dx0, `第 ${i + 1} 拍锚位移必须 >= 0(单调锚)`).toBeGreaterThanOrEqual(0);
        expect(run[0].dxN, `第 ${i + 1} 拍 dxN 必须为正(零流量也步进 —— 末样本推进)`).toBeGreaterThan(0);
        expect(glidePx, `第 ${i + 1} 拍视觉锚行程 ${glidePx.toFixed(2)}px 应约一格(>= ${(cellPx * 0.5).toFixed(2)}px)`
          + ' —— 零流量下 L0 instant 化即红').toBeGreaterThanOrEqual(cellPx * 0.5);
        expect(run.length, `第 ${i + 1} 拍应有 >= 3 个采样帧(平滑过渡经多帧推进)`).toBeGreaterThanOrEqual(3);
        for (let j = 1; j < run.length; j++) {
          expect(run[j].dispAnchor, `第 ${i + 1} 拍第 ${j} 帧视觉锚单调(不回跳)`)
            .toBeGreaterThanOrEqual(run[j - 1].dispAnchor - 1e-6);
          expect(run[j].min, `第 ${i + 1} 拍第 ${j} 帧视口 min 单调(不回跳)`).toBeGreaterThanOrEqual(run[j - 1].min - 1e-6);
          expect(run[j].max, `第 ${i + 1} 拍第 ${j} 帧视口 max 单调(不回跳)`).toBeGreaterThanOrEqual(run[j - 1].max - 1e-6);
        }
      }

      /* A3 本体 2: 扫描/粒子静默(F1 真 0 面) —— 每个滚窗拍 anim.fx 恒 null(真 0 -> level 0
       * -> _qbFxLead null -> spawn null; 与 A1 的「值>0 恒在场」成对) */
      for (const f of runs.flat()) {
        expect(f.fx, '零流量滚窗拍 anim.fx 必须恒 null(真 0 静默 —— 装饰回潮即红)').toBe(false);
      }

      /* (B5 评审: 原本体 3「右缘带墨量恒 0」像素断言删除 —— 同量具按本批取证在渲染间
       * 恒读 0, 属死断言; 真 0 静默的真正语义由本体 2 的 anim.fx 恒 null 承载, 像素局限
       * 记 S3b 回写。) */

      /* A3 本体 4: 菱形旋转仍在(环境层不静默) —— 采样窗内 transform >= 2 个不同值
       * (锚 spec 同款判据; DOM 层不吃真 0 静默门) */
      const matCount = await page.evaluate(() => window.__z3.mats.size);
      expect(matCount, `采样窗内菱形 transform 应 >= 2 个不同值(实测 ${matCount}) —— `
        + '零流量下常驻菱形停转即红(A3: 菱形旋转仍在)').toBeGreaterThanOrEqual(2);
    });
  }
});

test.describe('节拍动效 · A5 终点贴判定线 + 冻结期终点=末样本不动(26-11-18-0037 阶段 3 改写, E5)', () => {
  installRuntimeErrorGuard(test);

  for (const skin of SKINS) {
    test(`[${skin}] 活跃态: 两轨曲线墨达判定线 x≈R; 冻结期(泵停推): 终点像素锁定末样本位不再随拍平移 @fast`, async ({ page, request }) => {
      test.setTimeout(90_000);
      /* 计划 E5/阶段 3 验收改写(见文件头改写注): 旧「停滞态真缺口断线」像素面归
       * traffic-gap-zones R5; 新判据 = 活跃态墨达判定线(窗口右沿锚末样本) + 冻结期终点
       * = 末样本不动(泵停推后无新点无视口平移 —— 持有克隆回潮/幻影终点推进即红)。 */
      await pumpStop(request).catch(() => null);
      await stubFlags(page);
      await stubTrafficColumn(page, 2);
      await openApp(page, skin);
      const drawer = await openTorrentTraffic(page);
      await waitStreamLive(page);

      /* 冻结期泵: 恰 3 帧(首帧立即 + 每 2s 一帧, t 每帧 +2, t0 锚墙钟 pumpT0)后自停 ——
       * 前 3 拍活跃态(末样本逐拍推进), 之后无任何数据源(SSE 停推 + GET 列静态), 冻结窗
       * 开始。 */
      await pumpStart(request, { scope: await torrentStreamScope(page), si: 2, t0: pumpT0(2), steps: 3 });

      /* 数据落袋(列末点读数 = 泵尾值 1000)。本断言只证「显示列有数据且列末值正确」——
       * 不证事件尾点已追加(初始 GET 列的列末值同为 1000, 评审 T4b #6 如实改注); 推进
       * 证据由下方冻结窗采样器的本体 1(xsN >= 2 个不同值)承担。定长下标寻址([59])随
       * 变长点列退役, 改列末寻址(26-11-18-0037 契约: 点列变长, 每点必带 t)。 */
      await expect.poll(() => readInst(page,
        '(vm._qbCharts && vm._qbCharts.torrent && vm._qbCharts.torrent.data && vm._qbCharts.torrent.data[1])'
        + ' ? vm._qbCharts.torrent.data[1][vm._qbCharts.torrent.data[1].length - 1] : null'), {
        message: '活跃态数据未落袋(列末点读不到)', timeout: 15_000,
      }).toBe(1000);

      const tokens = await readTokenColors(page);

      /* 曲线墨探针: 逐列右->左扫语义色墨(x ∈ [L, R], y ∈ [T, T+H]), 记最右含墨列。判据只用
       * 「最右墨柱位置」, 不预设尺度亚像素; 只认曲线描边色(--today-up/down 实测 rgb, 容差
       * 40 全通道合计) —— 语义色墨 = 曲线本体, 网格/轴标灰阶不计数。 */
      const scan = async () => page.evaluate(`((rawCols) => {
        const parse = (s) => s.match(/\\d+/g).slice(0, 3).map(Number);
        const cols = { up: parse(rawCols.up), dl: parse(rawCols.down) };
        const vm = ${INST};
        const u = vm._qbCharts && vm._qbCharts.torrent;
        if (!u || !u.ctx || !u.bbox) return { error: 'unbuilt' };
        const px = (typeof uPlot !== 'undefined' && uPlot.pxRatio) || 1;
        const L = u.bbox.left / px;
        const T = u.bbox.top / px;
        const W = u.bbox.width / px;
        const H = u.bbox.height / px;
        const R = L + W;
        const xs = u.data[0];
        const n = xs.length;
        const cellPx = W / (n - 1);
        const x0d = Math.round(L * px);
        const x1d = Math.round(R * px);
        const y0d = Math.round(T * px);
        const y1d = Math.round((T + H) * px);
        const img = u.ctx.getImageData(x0d, y0d, x1d - x0d, y1d - y0d).data;
        const wPx = x1d - x0d;
        const out = {};
        for (const k of ['up', 'dl']) {
          const c = cols[k];
          let maxInkDx = -1;
          for (let dx2 = wPx - 1; dx2 >= 0 && maxInkDx < 0; dx2--) {
            for (let dy = 0; dy < y1d - y0d; dy++) {
              const o = (dy * wPx + dx2) * 4;
              if (img[o + 3] > 0
                && Math.abs(img[o] - c[0]) + Math.abs(img[o + 1] - c[1]) + Math.abs(img[o + 2] - c[2]) <= 40) {
                maxInkDx = dx2;
                break;
              }
            }
          }
          let last = -1;
          const col = u.data[k === 'up' ? 1 : 2];
          for (let i = n - 1; i >= 0; i--) {
            if (col[i] != null) { last = i; break; }
          }
          out[k] = { last, edgeGapPx: maxInkDx < 0 ? null : (R - (x0d + maxInkDx) / px) };
        }
        return { up: out.up, dl: out.dl, cellPx, n };
      })(${JSON.stringify(tokens)})`);
      /* 活跃态墨达判定线(收敛态采样): 拍动画期(impact/converge)视口 max 缘尚在滑动,
       * 终点暂离判定线 —— expect.poll 反复扫描, 直到采样到收敛帧(拍尾相位/拍间, 视口
       * max = 末样本 t, 终点贴判定线)。拍尾相位窗 1.2s 宽, 扫描单次 ~10ms, 命中概率高;
       * 超时 10s = 至少 4 个收敛窗, 不中即真红。 */
      await expect.poll(async () => {
        const s = await scan();
        if (s.error) return null;
        return s.up.edgeGapPx != null && s.up.edgeGapPx <= 3
          && s.dl.edgeGapPx != null && s.dl.edgeGapPx <= 3;
      }, {
        message: '活跃态曲线墨未达判定线(10s 内没采到任何收敛帧或墨真断在终点前 —— 窗口右沿'
          + '锚末样本回潮/尾点断线即红)', timeout: 10_000,
      }).toBe(true);
      const active = await scan();
      if (active.error) throw new Error('活跃态探针失败: ' + active.error);

      /* A5 活跃态: 尾点有观测(last = n-1)且两轨曲线墨达判定线(edgeGap <= 3px: 曲线宽 2
       * + 抗锯齿余量) —— D1 全步进(轴/曲线/判定线一体钉末样本)的显示面; 终点提前断线
       * (尾点 null / spanGaps 误桥接)时 edgeGap 变一格宽(cellPx 级), 必红。 */
      for (const k of ['up', 'dl']) {
        expect(active[k].last, `${k} 轨尾点必须有观测(活跃态前提)`).toBe(active.n - 1);
        expect(active[k].edgeGapPx, `${k} 轨最右曲线墨距判定线 ${active[k].edgeGapPx.toFixed(2)}px 必须 <= 3px`
          + '(A5 活跃态: 采样器活跃时曲线终点恒落判定线)').toBeLessThanOrEqual(3);
      }

      /* 冻结期(本用例本体): rAF 采样器记录 xsLen/xsN/min/max 逐帧值; 收口条件 =
       * (a) 见过推进(xsN >= 2 个不同值 —— 泵 3 拍真推进过); (b) 此后 xsLen/xsN/min/max
       * 全部 >= FREEZE_MS 无任何变化(冻结窗)。停推后任何幻影推进(持有克隆回潮: 终点按
       * 墙钟外推/视口按拍平移/空点补值)都会改写这四个量并把冻结窗清零重计 -> 收口超时红。 */
      const FREEZE_MS = 3000;   // >= 1.5 个拍周期(本桩 2s)—— 真有拍推进会在此窗内暴露
      await page.evaluate(`(() => {
        const vm = ${INST};
        window.__fz = { frames: [], done: false, lastChangeAt: 0, lastSig: null };
        const tick = () => {
          const s = window.__fz;
          if (s.done) return;
          const u = vm._qbCharts && vm._qbCharts.torrent;
          if (u && u.data && u.data.length) {
            const xs = u.data[0];
            const n = xs.length;
            const sig = JSON.stringify([n, xs[n - 1], u.scales.x.min, u.scales.x.max]);
            const now = performance.now();
            s.frames.push({ ts: now, xsLen: n, xsN: xs[n - 1],
              min: u.scales.x.min, max: u.scales.x.max });
            if (sig !== s.lastSig) {
              s.lastSig = sig;
              s.lastChangeAt = now;
            }
            const xsNs = new Set(s.frames.map((f) => f.xsN));
            if (xsNs.size >= 2 && now - s.lastChangeAt >= ${FREEZE_MS}) s.done = true;
          }
          requestAnimationFrame(tick);
        };
        requestAnimationFrame(tick);
      })()`);
      await expect.poll(() => readInst(page, 'window.__fz === undefined ? false : window.__fz.done === true'), {
        message: `冻结窗(${FREEZE_MS}ms)未收口: 停推后 ${FREEZE_MS}ms 内画面仍在变(持有克隆/幻影`
          + '终点/视口平移回潮)或泵推进面断了(xsN 恒一个值)', timeout: 30_000,
      }).toBe(true);
      const frames = await page.evaluate(() => window.__fz.frames);

      /* 冻结窗本体 1: 泵确实推进过(xsN >= 2 个不同值 —— 无推进则「不动」断言空转) */
      const xsNs = [...new Set(frames.map((f) => f.xsN))];
      expect(xsNs.length, `采样窗内 xsN 应有 >= 2 个不同值(泵 3 拍推进的证据; 实测 ${xsNs.length} 个)`)
        .toBeGreaterThanOrEqual(2);
      expect(xsNs, 'xsN 必须单调不减(末样本只前进不回退)').toEqual([...xsNs].sort((a, b) => a - b));

      /* 冻结窗本体 2: 终点像素锁定 —— 末次变化(末拍收敛)之后的所有帧四量逐帧恒等:
       * 无新点(xsLen/xsN 不变)、无视口平移(min/max 不变)、max 恒 = xsN(终点钉判定线
       * —— 收敛帧 auto range 精确 = [xs0, xsN], 冻结期无动画恒在收敛态)。 */
      const lastSigChange = (() => {
        let idx = frames.length - 1;
        for (let i = frames.length - 1; i > 0; i--) {
          const a = frames[i];
          const b = frames[i - 1];
          if (a.xsLen !== b.xsLen || a.xsN !== b.xsN || a.min !== b.min || a.max !== b.max) {
            idx = i;
            break;
          }
        }
        return idx;
      })();
      const frozen = frames.slice(lastSigChange);
      const frozenDur = frozen[frozen.length - 1].ts - frozen[0].ts;
      expect(frozenDur, `冻结窗实测时长 ${Math.round(frozenDur)}ms 应 >= 2500ms(${FREEZE_MS}ms 判据`
        + '的量具余量 —— 低于它说明采样窗没覆盖到完整冻结期)').toBeGreaterThanOrEqual(2500);
      const f0 = frozen[0];
      for (const f of frozen) {
        expect(f.xsLen, '冻结期显示列点数恒定(停推后不得新增点)').toBe(f0.xsLen);
        expect(f.xsN, '冻结期 xsN 恒定(终点=末样本不动 —— 持有克隆按墙钟外推回潮即红)')
          .toBe(f0.xsN);
        expect(f.min, '冻结期视口 min 恒定(无幻影拍平移)').toBe(f0.min);
        expect(f.max, '冻结期视口 max 恒定').toBe(f0.max);
        expect(f.max, '冻结期视口 max 恒 = xsN(终点像素钉判定线)').toBe(f.xsN);
      }
    });
  }
});

test.describe('A2 三窗帧采样 · 左端像素连续 + 24h 非整倍窗相位翻动(F5, plan 26-11-15-1104; 26-11-18-0037 阶段 3 改拍源)', () => {
  /* 失败路径组不装公共运行期错误守阵(settings-backup 失败路径组同款先例): 24h 案的降级拍源
   * = 票据 503 桩, 触发 Chromium 网络层 console.error("Failed to load resource: ... 503") ——
   * 测试注入的已知噪音而非页面运行期错误。组内用例改用用例尾手工断言: pageerror 为零 +
   * console.error 只许 503 噪音(24h 案)/全零(泵案), 比全量静默更强。 */

  /* A2(plan §01 验收表 + S3 行): 帧采样覆盖 1m/5m/24h 三窗(24h = 非整倍窗)。
   * 判据面(每窗同构):
   *   · 全帧曲线左端像素位 <= 1px(贴住/滑出左缘 —— G-B 判定帧左端跳进一格即红);
   *   · 滚动拍健康: 边界视觉锚位移 <= 1px(rewin 允许前跳 <= 一格)/ dx0 >= 0 / 拍内视觉锚
   *     dispAnchor 平滑滑入一格(>= 半格)/ 视口跨度恒等于 span / 双缘与视觉锚单调不回跳 /
   *     拍内数据冻结 / 墙钟 <= animEnd+余量;
   *   · 显示列点数有界 = 真窗口点数 + 余量 2 组距(修剪线 span+margin)。
   * 24h 案(非整倍窗)额外钉相位翻动拍(R5 两类 +1 来源的帧级面, 评审轮1 finding4: 两类签名
   * 都必须真实采到 —— 脚本双 flip 对前置 + minRuns=6 覆盖):
   *   · 翻动拍一(flipA: 窗起点 +1 格、末点不动): 零位移瞬时拍(shift=false && dx0=0 ——
   *     尾点不动 = 锚零位移), 签名拍段在场(签名缺席 = 判据回潮);
   *   · 翻动拍二(flipB: 窗起点不动、末点 +1 格): 位移一格滑动(shift=true, 两缘同步平移,
   *     签名 = 本拍帧数较前一静止帧 +1), 缺席即红。
   * 桩口径(26-11-18-0037 阶段 3 改写, 见文件头): 1m/5m 案拍源 = 事件泵(si=2 尾组推进拍);
   * 24h 案翻动帧只能来自 GET 列几何(SSE 事件只追加尾点, 造不出翻动)—— 改走**降级路径**:
   * 票据 503 x3 -> GET 轮询接管, stubTrafficScripted 每请求恰推进一格(与旧墙钟解耦同款),
   * 每 si 一发真拍。三窗桶数 41/201/498(F1 桶宽表), cellPx 三档量级都过同一判据。 */
  const CASES = [
    { label: '1m', n: 41, script: null, minRuns: 3 },
    { label: '5m', n: 201, script: null, minRuns: 3 },
    {
      label: '24h', n: 498, minRuns: 6,
      script: ['roll', 'flipA', 'roll', 'flipB', 'roll', 'flipA', 'roll', 'flipB', 'roll', 'roll', 'roll', 'roll'],
    },
  ];
  /* 泵 t0 锚墙钟 pumpT0(评审 T4b #1, lib 单点): 1m/5m 泵案事件尾点 t 恒 > 脚本桩首帧列末
   * (colEnd <= 桩安装时刻 <= now < t0, 追加分支成立), 且 lastT 跟住墙钟 —— watchdog 不误
   * 触发。 */
  const skin = SKINS[0];

  for (const c of CASES) {
    test(`[${skin}] ${c.label} 窗(${c.n} 桶): 全帧左端贴左缘 + 滚动拍边界连续`
      + `${c.script ? ' + 相位翻动拍语义换代' : ''} @fast`, async ({ page, request }) => {
      const runtimeErrors = collectRuntimeErrors(page);   // goto 前挂监听(手工错误把关 —— 见组头注)
      test.setTimeout(120_000);
      await pumpStop(request).catch(() => null);
      await stubFlags(page);
      if (c.script) {
        /* 降级路径拍源(见上注): 票据恒 503(开图前挂好 —— 首次换票就失败, 不留活流) ->
         * 连续 3 轮建流失败 -> degraded, GET 轮询接管(每 2s 一发脚本帧)。 */
        await stubTicket503(page);
      }
      await stubTrafficScripted(page, c.n, 2, c.label, c.script);
      await openApp(page, skin);
      const drawer = await openTorrentTraffic(page);
      /* 页面侧 rAF 采样器(A 同款, 拍段按拍身份断段(见 beatRunsById); 先于拍源安装 —— 泵首帧/降级首拍
       * 都可能先于采样器起跑): minRuns 个**数据推进**拍段出现且离开 impact 即停(零变化
       * 拍段不计 —— 见采样后 judgedRuns 过滤注)。慢 rAF 连续打断时 impact 边沿可能永不再现,
       * 第 minRuns+1 个数据拍起拍即兜底停, 上一段打 cut 标记(与步进案同款, 防 60s 超时假红)。
       * 24h 案 minRuns=6: 脚本双 flip 对前置(评审轮1 finding4 —— 请求序偏移 1-4 的任何形态下
       * 6 个推进拍段都同时覆盖两类翻动拍; 翻动拍一不计数但照常采样入 runs, 签名判据吃全部 runs)。 */
      await page.evaluate(`(() => {
        const vm = ${INST};
        window.__fs3 = { frames: [], starts: 0, done: false, minRuns: ${c.minRuns},
          bid: 0, lastA: null, lastAnchor: null };
        const tick = () => {
          const s = window.__fs3;
          if (s.done) return;
          const u = vm._qbCharts && vm._qbCharts.torrent;
          if (u && u._qbBeat && u.data && u.data.length) {
            const a = u._qbBeat.anim;
            const xs = u.data[0];
            const n = xs.length;
            /* 拍身份: anim 换新 = 新拍(可能被下一判定帧打断而两拍之间无 tail 帧, 只按相位
             * 切会并段, 让「拍内 xs[0] 冻结」假红); 起拍边沿也改用 bid —— 连续打断时相位
             * 恒在 impact, 旧相位边沿不再触发 starts/done(60s 超时假红)。 */
            const newBeat = !!(a && a !== s.lastA);
            if (newBeat) s.bid++;
            s.lastA = a || null;
            const prevAnchor = s.lastAnchor;
            const tailT = xs[n - 1];
            s.lastAnchor = u._qbBeat.anchor;
            const fr = {
              t: performance.now(),
              anim: !!a,
              phase: a ? a.phase : null,
              dx0: a ? (a.anchorTo - a.anchorFrom) : null,
              dxN: a ? (a.anchorTo - a.anchorFrom) : null,
              shift: a ? a.needsShift : null,
              animEnd: a && a.tl ? a.tl.animEndMs : null,
              min: u.scales.x.min,
              max: u.scales.x.max,
              span: u._qbBeat.span,
              dispAnchor: u._qbBeat.dispAnchor,
              afrom: a ? a.anchorFrom : null,
              w: u.bbox.width,
              dpr: (typeof uPlot !== 'undefined' && uPlot.pxRatio) || 1,
              xsLen: n, xs0: xs[0], xsN: tailT,
              tailUp: u.data[1] ? u.data[1][n - 1] : null,
              tailDl: u.data[2] ? u.data[2][n - 1] : null,
              bid: s.bid,                  // 拍身份(切段用)
              anchor: u._qbBeat.anchor,    // 记账锚
              step: u._qbBeat.step,        // 组距标称(行程下限按 dxN/step 折算)
              rewin: (() => {
                const step = u._qbBeat.step > 0 ? u._qbBeat.step : 0;
                return step > 0 && prevAnchor > 0 && Math.ceil(Math.max(0, tailT - prevAnchor) / step) >= 2;
              })(),
            };
            const inImpact = !!(a && a.phase !== 'tail');
            /* 拍段计数只吃数据推进拍(评审 T4b #2): 零变化拍(dxN=0, 对账 GET 落同列 —— 泵
             * 案)不计; 24h 案翻动拍一(shift=false, dxN=0)也不计, 照常采样入 runs 由 flipA
             * 签名钉。bid 边沿替代 prevImpact, 与采样后 judgedRuns(dxN>0 && shift)同口径。 */
            const dataStart = inImpact && newBeat && fr.dxN > 0 && fr.shift;
            if (dataStart && s.starts >= s.minRuns) {
              if (s.frames.length) s.frames[s.frames.length - 1].cut = true;
              s.done = true;
              return;
            }
            s.frames.push(fr);
            if (dataStart) s.starts++;
            if (s.starts >= s.minRuns && !inImpact) s.done = true;
          }
          requestAnimationFrame(tick);
        };
        requestAnimationFrame(tick);
      })()`);
      if (c.script) {
        await expect.poll(() => readInst(page,
          'vm._qbStreams && vm._qbStreams.torrent ? vm._qbStreams.torrent.degraded : null'), {
          message: '24h 案未进降级态(票据 503 x3 -> E7 降级链路断了)', timeout: 20_000,
        }).toBe(true);
      } else {
        await waitStreamLive(page);
        await pumpStart(request, { scope: await torrentStreamScope(page), si: 2, t0: pumpT0(2) });
      }
      await expect.poll(() => readInst(page, 'window.__fs3 === undefined ? false : window.__fs3.done === true'), {
        message: `${c.label} 窗 ${c.minRuns} 个拍段未在预算内采满(${c.script ? '降级轮询' : '事件泵'} `
          + `2s 一拍; 超时=${c.script ? '降级/轮询' : 'SSE/节拍'}链路断了)`,
        timeout: 60_000,
      }).toBe(true);
      const frames = await page.evaluate(() => window.__fs3.frames);
      const runs = beatRunsById(frames);
      /* 数据推进拍口径与采样器 dataStart 同源(dxN>0 && shift): 泵案零变化拍(dxN=0)与 24h
       * 翻动拍一(dxN=0/shift=false)都排除, 翻动拍二/滚窗拍照常保留; 不再按窗型分两套过滤,
       * 计数与 judgedRuns 同口径。 */
      const judgedRuns = runs.filter((r) => r[0].dxN > 0 && r[0].shift);
      expect(judgedRuns.length, `采样窗内应记录到 >= ${c.minRuns} 个拍段(滚动拍)`
        + (c.script ? '' : `; 全部拍段 ${runs.length} 个, 其中零变化拍段 ${runs.length - judgedRuns.length} 个不计`))
        .toBeGreaterThanOrEqual(c.minRuns);
      /* 防放水: cut 段免验行程/帧数/墙钟, 若全部数据拍都被打断或兜底截断, instant 化会整窗
       * 漏检; 至少一段完整拍照验这三项(六节口径), 与步进案 gap=1/2 的同类底线同款。 */
      const cutFlags = judgedRuns.map((r) => isCutRun(frames, r));
      expect(cutFlags.some((c) => !c), `${c.label} 窗数据拍不能全部段末未采到(全部 cut 时`
        + '行程/帧数/墙钟断言全跳过, instant 化即漏检)').toBe(true);

      for (let i = 0; i < judgedRuns.length; i++) {
        const run = judgedRuns[i];
        const idx0 = frames.indexOf(run[0]);
        /* 首拍前帧可能被拍源抢跑(泵帧/降级轮询的 $nextTick 先于采样器首个 rAF)—— 有前帧
         * 才验边界(i=0 无前帧时跳过, 判据由后续拍承接); 其余断言照验。 */
        const prev = idx0 >= 1 ? frames[idx0 - 1] : null;
        const pxPerUnit = (run[0].w / run[0].dpr) / (run[0].max - run[0].min);

        /* 边界连续性(尾锚显式视口 S5): u.scales.x 一拍一次钉最终锚 [anchor - span, anchor],
         * 视觉连续性由 dispAnchor 承载 —— 拍首视觉锚 afrom 与上一帧 dispAnchor 差 <= 1px
         * (rewin 一次落地允许前跳 <= 一格、不得回退), 视口跨度恒等于 span。 */
        const cellPx = pxPerUnit * run[0].step;
        expect(Math.abs((run[0].max - run[0].min) - run[0].span),
          `${c.label} 第 ${i + 1} 拍视口跨度须恒等于 span=${run[0].span}`).toBeLessThanOrEqual(1e-6);
        if (prev) {
          const prevVis = prev.dispAnchor != null ? prev.dispAnchor : prev.max;
          const firstVis = run[0].afrom != null ? run[0].afrom : run[0].max;
          const dpxVis = (firstVis - prevVis) * pxPerUnit;
          const maxJumpPx = run[0].rewin
            ? Math.max(0, (run[0].anchor - prevVis - run[0].step) * pxPerUnit) + 2
            : 1;
          expect(dpxVis, `${c.label} 第 ${i + 1} 拍边界视觉锚位移 ${dpxVis.toFixed(3)}px 不得回退`
            + ` [prev.dispAnchor=${prevVis} -> first.afrom=${firstVis}]`).toBeGreaterThanOrEqual(-1);
          expect(dpxVis, `${c.label} 第 ${i + 1} 拍边界视觉锚位移 ${dpxVis.toFixed(3)}px 须 <= `
            + `${maxJumpPx.toFixed(2)}px(${run[0].rewin ? 'rewin 钳位于 anchorTo - step' : '无跳变'})`)
            .toBeLessThanOrEqual(maxJumpPx);
        }

        /* 拍内平滑: 锚位移 >= 0 + 视觉锚 dispAnchor 行程按本拍位移折算(dxN/step 个半格)
         * + 逐帧单调不回跳 + 多帧推进。cut 段(被下一拍打断 / 兜底截断)末帧不是一拍的量,
         * 免验行程/帧数/墙钟; 起点边界、单调、数据冻结照验, 完整拍仍验三项(防放水)。 */
        const glidePx = (run[run.length - 1].dispAnchor - run[0].dispAnchor) * pxPerUnit;
        const glideMinPx = cellPx * 0.5 * (run[0].dxN / run[0].step);
        expect(run[0].dx0, `${c.label} 第 ${i + 1} 拍锚位移必须 >= 0(单调锚)`)
          .toBeGreaterThanOrEqual(0);
        if (!cutFlags[i]) {
          expect(glidePx, `${c.label} 第 ${i + 1} 拍视觉锚行程 ${glidePx.toFixed(2)}px 应约本拍位移的一半`
            + `(本拍位移 ${(run[0].dxN / run[0].step).toFixed(3)} 格, >= ${glideMinPx.toFixed(2)}px)`
            + ' —— instant 化即红').toBeGreaterThanOrEqual(glideMinPx);
          expect(run.length, `${c.label} 第 ${i + 1} 拍应有 >= 3 个采样帧`).toBeGreaterThanOrEqual(3);
        }
        for (let j = 1; j < run.length; j++) {
          expect(run[j].dispAnchor, `${c.label} 第 ${i + 1} 拍第 ${j} 帧视觉锚单调(不回跳)`)
            .toBeGreaterThanOrEqual(run[j - 1].dispAnchor - 1e-6);
          expect(run[j].min, `${c.label} 第 ${i + 1} 拍第 ${j} 帧视口单调(不回跳)`)
            .toBeGreaterThanOrEqual(run[j - 1].min - 1e-6);
          expect(run[j].max, `${c.label} 第 ${i + 1} 拍第 ${j} 帧 max 缘单调(不回跳)`)
            .toBeGreaterThanOrEqual(run[j - 1].max - 1e-6);
        }
        if (!cutFlags[i]) {
          const dur = run[run.length - 1].t - run[0].t;
          expect(dur, `${c.label} 第 ${i + 1} 拍墙钟 ${Math.round(dur)}ms 必须 <= animEnd(${run[0].animEnd}ms)+900ms`)
            .toBeLessThanOrEqual(run[0].animEnd + 900);
        }

        /* 拍内数据冻结 */
        for (const f of run) {
          expect(f.xs0, '拍内 xs[0] 冻结(L0 不动 data)').toBe(run[0].xs0);
          expect(f.xsN, '拍内 xs 末值冻结').toBe(run[0].xsN);
        }
      }

      /* 全帧左端连续性(A2 本体): 见文件头 A 用例同款判据 —— 三窗各钉一遍 */
      for (let i = 0; i < frames.length; i++) {
        const f = frames[i];
        const pxPerUnit = (f.w / f.dpr) / (f.max - f.min);
        const leftEndPx = (f.xs0 - f.min) * pxPerUnit;
        expect(leftEndPx, `${c.label} 第 ${i} 帧曲线左端像素位 ${leftEndPx.toFixed(2)}px 必须 <= 1px`
          + `(格宽 ${((f.w / f.dpr) / f.xsLen).toFixed(2)}px)`).toBeLessThanOrEqual(1);
      }

      /* 全帧点数不变量(26-11-18-0037 阶段 3 变长点列口径): 降级案(脚本 GET 列) = 真窗口
       * 点数有界(窗内 + 余量 2 组距), 翻动拍一收敛后点数 -1 -> 下界 n - 1;
       * 泵案(SSE 尾点追加) = 初始列起逐拍 +1, 上界 = 事件尾点预算 564(_QB_RAW_POINTS_MAX
       * + headroom)。 */
      const nLo = c.script ? c.n - 1 : c.n;
      const nHi = c.script ? c.n + 2 : 564;   // 尾锚显式视口: 余量列 = 窗内 + 2 组距点(修剪线
      for (const f of frames) {                // span+margin), 上界放宽到窗内 + 2
        expect(f.xsLen >= nLo && f.xsLen <= nHi, `${c.label} 帧点数 ${f.xsLen} 必须在`
          + ` [${nLo}, ${nHi}](${c.script ? '真窗口; 余量列窗内 + 2 组距(修剪线 span+margin)' : '初始列起事件尾点逐拍 +1, 预算 564'})`)
          .toBe(true);
      }

      if (c.script) {
        /* 翻动拍签名(R5 帧级钉, 评审轮1 finding4: 两类都必须真实采到并逐帧断言):
         *   · 翻动拍一(498->497 形): 拍段帧 497 真桶 + 1 补点 = 498 点 且 前一静止帧 498 点
         *     —— 零位移瞬时落地, 签名缺席即红;
         *   · 翻动拍二(497->498 形): 拍段帧数较前一静止帧 +1 且两缘同步平移各滑约一格
         *     (尾锚显式视口: 尾点 +1 格 = 锚平移 si —— 旧 min 缘零滑动/max 缘滑过的分离记账
         *     随双锚退役), 签名缺席即红。截断段(被下一拍打断 / 兜底截断)末帧不是一拍的量,
         *     与 A2 主判据同款按 isCutRun 免验行程; 完整拍仍保留两缘半格底线防放水。 */
        const runInfo = runs.map((run) => {
          const idx0 = frames.indexOf(run[0]);
          const prev = idx0 >= 1 ? frames[idx0 - 1] : null;
          const pxPerUnit = (run[0].w / run[0].dpr) / (run[0].max - run[0].min);
          return {
            idx0, prev, run, cut: isCutRun(frames, run),
            dispGlidePx: (run[run.length - 1].dispAnchor - run[0].dispAnchor) * pxPerUnit,
            cellPx: pxPerUnit * run[0].step,
          };
        });
        const flipARun = runInfo.some((r) => r.run[0].shift === false && r.run[0].dx0 === 0);
        const flipBRun = runInfo.some((r) => r.run[0].shift === true && r.run[0].dx0 > 0
          && (r.cut || r.dispGlidePx >= r.cellPx * 0.5));
        const runSig = runInfo.map((r) => `[run@${r.idx0} xsLen=${r.run[0].xsLen}`
          + ` prevXsLen=${r.prev ? r.prev.xsLen : 'n/a'} dx0=${r.run[0].dx0} cut=${r.cut ? 1 : 0}`
          + ` dispGlide=${r.dispGlidePx.toFixed(3)}px]`).join(' ');
        expect(flipARun, '翻动拍一(498->497 形)零位移瞬时落地(签名拍段在场: shift=false + dx0=0'
          + ' —— 尾锚显式视口: 尾点不动 = 锚零位移(旧滑动语义随两缘平移退役); '
          + '「翻动拍后紧跟的滚动拍」签名不同: 其前静止帧是 497 点)'
          + ` 实测拍段签名(翻动拍点数 ±1 被余量列修剪线吸收, 行为语义 = flipA 零位移瞬时 / flipB 位移一格滑动): ${runSig}`).toBe(true);
        expect(flipBRun, '翻动拍二(497->498 形)位移一格滑动(签名拍段在场: shift=true + 两缘同步平移各滑约一格 —— 旧「min 缘恒驻/max 缘滑」双锚语义随双锚退役'
          + '一格 —— 旧点数判据误判换档或 roll 门未放宽致该拍瞬跳/缺席即红)'
          + ` 实测拍段签名(翻动拍点数 ±1 被余量列修剪线吸收, 行为语义 = flipA 零位移瞬时 / flipB 位移一格滑动): ${runSig}`).toBe(true);
      }

      /* 手工运行期错误把关: pageerror 为零; console.error 只许 503 桩噪音(降级案)/全零(泵案) */
      const pageErrors = runtimeErrors.filter((t) => t.startsWith('pageerror:'));
      expect(pageErrors, '无页面运行期错误: ' + pageErrors.join(' | ')).toEqual([]);
      const noise = runtimeErrors.filter((t) => t.startsWith('console.error: Failed to load resource')
        && (c.script ? t.includes('503') : false));
      expect(runtimeErrors.length, '除已知网络噪音外零 console.error/pageerror: '
        + runtimeErrors.filter((t) => !noise.includes(t)).join(' | ')).toBe(noise.length);
    });
  }
});

test.describe('节拍动效 · A3 零变化拍环境层解绑(F6/D3, plan 26-11-15-1104; 26-11-18-0037 阶段 3 改走降级路径)', () => {
  /* 失败路径组不装公共运行期错误守阵(settings-backup 失败路径组同款先例): 票据 503 桩
   * 触发 Chromium 网络层 console.error("Failed to load resource: ... 503") —— 那是测试
   * 注入的已知噪音而非页面运行期错误; 本组改用用例尾手工断言(pageerror 为零 +
   * console.error 只许 503 噪音), 比全量静默更强。 */

  for (const skin of SKINS) {
    test(`[${skin}] 零变化拍: 每拍 anim.fx 恒在场 lv>=1(环境层与早退门解绑)+ 数据/视口面零动画 @fast`, async ({ page }) => {
      const runtimeErrors = collectRuntimeErrors(page);   // goto 前挂监听(手工错误把关 —— 见组头注)
      /* 案程 = 降级建流 3 轮(~6-9s) + 3 个零变化拍(~7s) + 断言面, 最坏 ~35s —— 默认 30s
       * 上限不够(同批姊妹案 A2 抬 120s 时本案漏抬, 评审 T4b #3)。取 90s(A5 案同档):
       * 与 A5 同为「固定短序列 + 一次性降级/冻结垫窗」形态, 90s 对最坏案程 2.5x 余量;
       * 120s 档留给 A2 的脚本化翻动长序列。 */
      test.setTimeout(90_000);
      /* A3(计划 §04 S3 行 / §06 D3): 稳态流量(尾桶值恒定且 >0)在零变化拍(needsShift/
       * needsTail 双 false)每拍出环境层(扫描/粒子/环, Lv.1 下限)—— G-C「粒子时有无」
       * 的根治面: 旧 spawn 判定帧在早退门之后, 稳态零变化拍整拍被挡。数据面零动画保留面
       * 同步钉(anim 不带 shift/tail, 视口/尾值逐帧恒真值)。真 0 对照面(值恒 0 -> spawn
       * null 整拍静默)归既有 A3 零流量用例。
       * 拍源(26-11-18-0037 阶段 3 改写, 见文件头): SSE 主路径上同 t 同值帧 = 零变化信号,
       * 前端不重画(_qbStreamAppend 同值返回 false)—— 事件驱动的 build 恒带真变化, 零变化
       * 拍在主路径不可达; 唯一可达载体 = GET 落同列。本用例走**降级路径**: 票据 503 x3 ->
       * degraded -> GET 轮询接管, 静态列每 2s 落一帧同列 -> dx0=0/dxN=0 -> roll=false ->
       * needsShift/needsTail 双 false -> 零变化拍(语义与旧「base 固定桩」完全同构)。 */
      await stubFlags(page);
      await stubTicket503(page);
      await stubTrafficColumn(page, 2);
      await openApp(page, skin);
      const drawer = await openTorrentTraffic(page);
      await expect.poll(() => readInst(page,
        'vm._qbStreams && vm._qbStreams.torrent ? vm._qbStreams.torrent.degraded : null'), {
        message: '未进降级态(票据 503 x3 -> E7 降级链路断了 —— 零变化拍取数源不成立)', timeout: 20_000,
      }).toBe(true);

      /* 页面侧 rAF 采样器(A1 同款拍段计数): 每帧记 anim 相位/fx 等级/needsShift/needsTail/
       * x 尺/尾值。零变化拍签名 = anim 在场但 needsShift/needsTail 双 false(与 L0 拍区分)。 */
      await page.evaluate(`(() => {
        const vm = ${INST};
        const u = vm._qbCharts && vm._qbCharts.torrent;
        if (!u || !u.ctx || !u.bbox) throw new Error('unbuilt');
        window.__a3z = { frames: [], starts: 0, prevImpact: false, done: false };
        const tick = () => {
          const s1 = window.__a3z;
          if (s1.done) return;
          const u2 = vm._qbCharts && vm._qbCharts.torrent;
          if (u2 && u2.ctx && u2.data && u2.data.length) {
            const a = u2._qbBeat && u2._qbBeat.anim;
            const xs = u2.data[0];
            const n = xs.length;
            s1.frames.push({
              anim: !!a,
              phase: a ? a.phase : null,
              fxLv: a && a.fx ? a.fx.lv : 0,
              shift: a ? !!a.needsShift : null,
              tail: a ? !!a.needsTail : null,
              min: u2.scales.x.min,
              max: u2.scales.x.max,
              tailUp: u2.data[1] ? u2.data[1][n - 1] : null,
              tailDl: u2.data[2] ? u2.data[2][n - 1] : null,
            });
            const inImpact = !!(a && a.phase !== 'tail');
            if (inImpact && !s1.prevImpact) s1.starts++;
            s1.prevImpact = inImpact;
            if (s1.starts >= 3 && !inImpact) s1.done = true;
          }
          requestAnimationFrame(tick);
        };
        requestAnimationFrame(tick);
      })()`);
      await expect.poll(() => readInst(page, 'window.__a3z === undefined ? false : window.__a3z.done === true'), {
        message: '三个零变化拍段未在预算内采满(降级轮询 2s 一拍, 三拍约 7s; 超时=降级/轮询链路断了)',
        timeout: 30_000,
      }).toBe(true);
      const frames = await page.evaluate(() => window.__a3z.frames);
      const runs = beatRuns(frames);
      expect(runs.length, '采样窗内应记录到 >= 3 个零变化拍段').toBeGreaterThanOrEqual(3);

      /* A3 本体: 每个零变化拍 anim.fx 在场且 lv>=1(F6/D3 —— spawn 与早退门解绑), 且该拍
       * anim 不带 shift/tail(数据面零动画保留面)。needsShift=false 的签名与 L0 拍(A1)区分
       * —— 旧判据下这类拍 anim 整段缺席(整拍静默), anim 在场即解绑生效。 */
      for (let i = 0; i < runs.length; i++) {
        const lvMax = Math.max(...runs[i].map((f) => f.fxLv));
        expect(lvMax, `第 ${i + 1} 拍 anim.fx 最大等级 ${lvMax} 必须 >= 1(A3/F6: 零变化拍环境层`
          + '每拍在场 —— 旧判据整拍静默即缺席)').toBeGreaterThanOrEqual(1);
        expect(runs[i].every((f) => f.shift === false),
          `第 ${i + 1} 拍 needsShift 恒 false(零变化拍签名 —— GET 落同列, dx0/dxN 双 0)`).toBe(true);
        expect(runs[i].every((f) => f.tail === false),
          `第 ${i + 1} 拍 needsTail 恒 false(数据面零动画保留面)`).toBe(true);
      }

      /* 数据/视口面零改写(I4/L0 零 rAF 保留): 尾值与 x 尺全程恒定(无 L0 摆回、无 L1 收敛) */
      const f0 = frames[0];
      for (const f of frames) {
        expect(f.tailUp, '上传尾值逐帧恒定(数据面零改写)').toBe(f0.tailUp);
        expect(f.tailDl, '下载尾值逐帧恒定').toBe(f0.tailDl);
        expect(f.min, 'x 尺 min 逐帧恒定(零变化拍零视口提交)').toBe(f0.min);
        expect(f.max, 'x 尺 max 逐帧恒定').toBe(f0.max);
      }
      expect(f0.tailUp, '稳态流尾值应为正值(值>0 前提)').toBeGreaterThan(0);
      /* 手工运行期错误把关: pageerror 为零; console.error 只许票据 503 桩的网络层噪音 */
      const pageErrors = runtimeErrors.filter((t) => t.startsWith('pageerror:'));
      expect(pageErrors, '无页面运行期错误: ' + pageErrors.join(' | ')).toEqual([]);
      const noise = runtimeErrors.filter((t) => t.startsWith('console.error: Failed to load resource')
        && t.includes('503'));
      expect(runtimeErrors.length, '除 503 桩噪音外零 console.error/pageerror: '
        + runtimeErrors.filter((t) => !noise.includes(t)).join(' | ')).toBe(noise.length);
    });
  }
});

test.describe('节拍动效 · 流量图三症状像素/指令级钉(L0 变换作用域 / L1 尾线唯一 / rewin 一格滑入)', () => {
  installRuntimeErrorGuard(test);

  /**
   * 直接调渲染入口造「积压 10 格 rewin + 尾值 L1 变化」一拍 —— 自然拍源有节拍守卫, 探针拿不到
   * 指定帧(见文件头经验)。画布局部包装只读记账: ctx.translate/fillText/stroke/moveTo/lineTo +
   * Path2D.prototype.moveTo/lineTo + draw hook 首函数(标 _qbDrawTail 相位), 调用完逐项复原。
   */
  async function probeTrafficFixes(page) {
    return page.evaluate(`(async () => {
      const vm = ${INST};
      const u = vm._qbCharts && vm._qbCharts.torrent;
      if (!u || !u.ctx || !u.data || !u.data[0] || !u._qbBeat) return { error: 'unbuilt' };
      if (u._qbBeat.raf) { cancelAnimationFrame(u._qbBeat.raf); u._qbBeat.raf = 0; }
      const xs0 = u.data[0];
      const n = xs0.length;
      const step = xs0[1] - xs0[0];
      const anchor0 = u._qbBeat.anchor;
      // 10 格积压: 数据一次落最终快照, 尾值改 116.52 触发 L1 叠描
      const pts = new Array(n);
      for (let i = 0; i < n; i++) {
        const t = anchor0 + 10 * step + (i - (n - 1)) * step;
        pts[i] = { t: t, up: 1000, dl: 2000 };
      }
      pts[n - 1].up = 116.52;
      pts[n - 1].dl = 116.52;
      // 首帧 GET 落袋会留下 swap 标记, _qbBeatStart 会据此把 shown 重基到 target -> L1 静默;
      // 这里只清该单柄, 让 L1 从旧 shown=1000 向 116.52 收敛(探针要叠描实料)
      const stQ = vm._qbStreams && vm._qbStreams.torrent;
      if (stQ) stQ.swap = false;
      if (!vm._qbChartBuild('torrent', pts)) return { error: 'craft build failed' };
      const u2 = vm._qbCharts.torrent;
      const st = u2._qbBeat;
      if (st.raf) { cancelAnimationFrame(st.raf); st.raf = 0; }
      const a = st.anim;
      if (!a) return { error: 'no anim after craft' };
      const n2 = u2.data[0].length;
      const ctx = u2.ctx;
      const pxRatio = (typeof uPlot !== 'undefined' && uPlot.pxRatio) || 1;
      const rec = { translate: [], fillText: [], stroke: [], tailMoves: [], tailLines: [],
        glowLines: [], paths: [], saves: 0, restores: 0 };
      let phase = '';
      let axis = '';
      const eOf = () => { const m = ctx.getTransform ? ctx.getTransform() : null; return m ? m.e : 0; };
      const tr0 = ctx.translate, ft0 = ctx.fillText, sk0 = ctx.stroke;
      const mv0 = ctx.moveTo, lt0 = ctx.lineTo, sv0 = ctx.save, rs0 = ctx.restore;
      ctx.translate = function (x, y) { rec.translate.push({ x: x, e: eOf() }); return tr0.call(this, x, y); };
      ctx.fillText = function () {
        rec.fillText.push({ e: eOf(), s: String(arguments[0]), axis: axis });
        return ft0.apply(this, arguments);
      };
      // 轴归属: uPlot 每轴绘制开头调 axis.stroke(u,i); i===1 是 Y 轴(26-12-11 Y轴固定回调同一时机)。
      // 包一层标记 axis, 后面 fillText 据此判 X/Y, 不用猜文本格式。
      const ax0 = u2.axes && u2.axes[1] && u2.axes[1].stroke;
      const ax1 = u2.axes && u2.axes[0] && u2.axes[0].stroke;
      if (ax1) u2.axes[0].stroke = function () { axis = 'x'; return ax1.apply(this, arguments); };
      if (ax0) u2.axes[1].stroke = function () { axis = 'y'; return ax0.apply(this, arguments); };
      ctx.stroke = function () { rec.stroke.push({ e: eOf() }); return sk0.apply(this, arguments); };
      ctx.save = function () { rec.saves++; return sv0.apply(this, arguments); };
      ctx.restore = function () { rec.restores++; return rs0.apply(this, arguments); };
      ctx.moveTo = function (x, y) {
        if (phase === 'tail') rec.tailMoves.push({ x: x, y: y, e: eOf() });
        return mv0.call(this, x, y);
      };
      ctx.lineTo = function (x, y) {
        if (phase === 'tail') rec.tailLines.push({ x: x, y: y, e: eOf() });
        // 辉光独立于 tail 相位门采集(plan 26-12-10-1049 S3 评审 F1);
        // review r1 F1: _qbDrawFxCurveGlow 的 ctx.lineTo 传 CSS 像素(L=bbox.left/px + valToPos),
        // 而 xN2/xN1 由设备像素 bbox 算, dpr>1 须乘 pxRatio 统一口径(dpr=1 时等价不变)
        else if (phase === 'glow') rec.glowLines.push({ x: x * pxRatio, y: y, e: eOf() });
        return lt0.call(this, x, y);
      };
      // draw hook 首函数 = _qbDrawTail(标 tail 相位); 第三函数 = _qbDrawFxCurveGlow
      // (标 glow 相位), 两路记账互不干扰。
      const hooks = u2.hooks && u2.hooks.draw;
      const h0 = hooks && hooks[0];
      const hg = hooks && hooks[2];
      if (h0) {
        hooks[0] = function (uu) {
          phase = 'tail';
          try { return h0(uu); } finally { phase = ''; }
        };
      }
      if (hg) {
        hooks[2] = function (uu) {
          phase = 'glow';
          try { return hg(uu); } finally { phase = ''; }
        };
      }
      // Path2D 指令 = uPlot 原生 series 路径(叠描走 ctx.moveTo/lineTo, 不在此列)
      const PP = window.Path2D && Path2D.prototype;
      const pm0 = PP && PP.moveTo, pl0 = PP && PP.lineTo;
      if (PP) {
        PP.moveTo = function (x, y) { rec.paths.push({ x: x, y: y }); return pm0.call(this, x, y); };
        PP.lineTo = function (x, y) { rec.paths.push({ x: x, y: y }); return pl0.call(this, x, y); };
      }
      // 逼 uPlot 重算原生路径(_paths 缓存命中就不会走 paths builder)
      const ser1 = u2.series[1], ser2 = u2.series[2];
      const p1 = ser1._paths, p2 = ser2._paths;
      ser1._paths = null;
      ser2._paths = null;
      // uPlot 1.6.32 的 redraw() 走 queueMicrotask 才真正绘制 —— 记账须跨过该微任务再复原
      u2.redraw();
      await new Promise((resolve) => queueMicrotask(resolve));
      const redrawError = null;
      ctx.translate = tr0; ctx.fillText = ft0; ctx.stroke = sk0;
      ctx.moveTo = mv0; ctx.lineTo = lt0; ctx.save = sv0; ctx.restore = rs0;
      if (ax1) u2.axes[0].stroke = ax1;
      if (ax0) u2.axes[1].stroke = ax0;
      if (h0) hooks[0] = h0;
      if (hg) hooks[2] = hg;
      if (PP) { PP.moveTo = pm0; PP.lineTo = pl0; }
      ser1._paths = p1; ser2._paths = p2;
      const sx = u2.scales.x, sy = u2.scales.y;
      const px = (v) => u2.bbox.left + (v - sx.min) / (sx.max - sx.min) * u2.bbox.width;
      const py = (v) => u2.bbox.top + u2.bbox.height - (v - sy.min) / (sy.max - sy.min) * u2.bbox.height;
      return {
        error: null, redrawError: redrawError,
        n: n2, step: step, cellPx: u2.bbox.width / Math.max(1, Math.round(a.span / st.step)),
        anchorFrom: a.anchorFrom, anchorTo: a.anchorTo, needsShift: a.needsShift, needsTail: a.needsTail,
        tailDataT: u2.data[0][n2 - 1],
        shownUp: st.tracks.up.shown, targetUp: st.tracks.up.target,
        shownDl: st.tracks.dl.shown, targetDl: st.tracks.dl.target,
        xN2: px(u2.data[0][n2 - 2]), xN1: px(u2.data[0][n2 - 1]),
        yUp: py(st.tracks.up.shown), yDl: py(st.tracks.dl.shown),
        rec: rec,
      };
    })()`);
  }

  /** 同一拍 anim 上逐帧钉 >2px 中间帧: 直接推进 _qbBeatFrame 的时钟, ctx.translate 记账 */
  async function probeSlideFrames(page) {
    return page.evaluate(`(async () => {
      const vm = ${INST};
      const u = vm._qbCharts && vm._qbCharts.torrent;
      const st = u && u._qbBeat;
      const a = st && st.anim;
      if (!u || !st || !a || !a.needsShift) return { error: 'no sliding anim' };
      const ctx = u.ctx;
      const tr0 = ctx.translate;
      const frames = [];
      let cur = null;
      ctx.translate = function (x, y) { if (cur) cur.px.push(x); return tr0.call(this, x, y); };
      const from = a.anchorFrom, to = a.anchorTo, disp0 = st.dispAnchor;
      const clocks = [0, 60, 120, 180, 240, 300];
      try {
        for (const c of clocks) {
          if (st.raf) { cancelAnimationFrame(st.raf); st.raf = 0; }
          cur = { clock: c, px: [] };
          frames.push(cur);
          a.clock = c;
          a.lastT = 0;
          a.lastAnchor = null;
          vm._qbBeatFrame('torrent');
          await new Promise((resolve) => queueMicrotask(resolve));
        }
      } finally {
        ctx.translate = tr0;
        cur = null;
      }
      return { frames: frames, from: from, to: to, disp0: disp0,
        dispEnd: st.dispAnchor, animEndMs: a.tl && a.tl.animEndMs };
    })()`);
  }

  /**
   * S5 回场判据(plan 26-12-10-1049 S5): 在受控半帧上合成 hidden -> visible,
   * 记 renderSeq / snap.seq / u.redraw 次数 / 在途 rAF / 末帧像素指纹。
   */
  async function probeVisibilityReturn(page) {
    return page.evaluate(`(async () => {
      const vm = ${INST};
      const u = vm._qbCharts && vm._qbCharts.torrent;
      const sq = vm._qbStreams && vm._qbStreams.torrent;
      if (!u || !u.ctx || !u._qbBeat || !sq || !sq.store) return { error: 'unbuilt' };
      const ctx = u.ctx;
      const st = u._qbBeat;
      const snap = sq.store.getSnapshot();
      if (!snap) return { error: 'no snapshot' };
      sq.renderSeq = snap.seq;  // 钉住同 seq 场景: 回场早退门不得靠新数据绕过
      for (const i of [1, 2]) if (u.series[i]) u.series[i]._paths = null;
      const rd0 = u.redraw;
      let redraws = 0;
      u.redraw = function () { redraws++; return rd0.apply(this, arguments); };
      st.raf = requestAnimationFrame(() => vm._qbBeatFrame('torrent'));
      const rafBefore = !!st.raf;
      const checksum = () => {
        // ctx.canvas 的 width/height 恒为整数设备像素; u.over 在测试桩里可能缺席
        const cw = ctx.canvas.width, ch = ctx.canvas.height;
        const d = ctx.getImageData(0, 0, cw, ch).data;
        let h = 2166136261;
        for (let i = 0; i < d.length; i += 4) {
          h = Math.imul(h ^ d[i], 16777619);
          h = Math.imul(h ^ d[i + 1], 16777619);
          h = Math.imul(h ^ d[i + 2], 16777619);
          h = Math.imul(h ^ d[i + 3], 16777619);
        }
        return h >>> 0;
      };
      const tick = () => new Promise((r) => queueMicrotask(r));
      const hadOwn = Object.prototype.hasOwnProperty.call(document, 'hidden');
      const ownDesc = Object.getOwnPropertyDescriptor(document, 'hidden');
      let hiddenVal = false;
      const out = { error: null };
      try {
        Object.defineProperty(document, 'hidden', { configurable: true, get: () => hiddenVal });
        out.pixelHalf = checksum();
        out.seqBefore = { render: sq.renderSeq, snap: snap.seq, redraws: redraws };
        hiddenVal = true;
        document.dispatchEvent(new Event('visibilitychange'));
        await tick();
        out.rafBefore = rafBefore;
        out.rafHidden = st.raf;
        out.animHidden = st.anim === null;
        out.hiddenPhaseHidden = st.hiddenPhase;
        out.shownHidden = { up: st.tracks.up.shown, dl: st.tracks.dl.shown };
        out.targetHidden = { up: st.tracks.up.target, dl: st.tracks.dl.target };
        out.redrawsHidden = redraws;
        out.pixelHidden = checksum();
        out.seqHidden = { render: sq.renderSeq, snap: sq.store.getSnapshot().seq };
        // 参考真值帧: 静止态再画一次, 隐藏收口帧须逐像素等同
        vm._qbBeatCancel(u);
        st.tracks.up.shown = st.tracks.up.target;
        st.tracks.dl.shown = st.tracks.dl.target;
        u.redraw();
        await tick();
        out.redrawsRef = redraws;
        out.pixelTruth = checksum();
        hiddenVal = false;
        document.dispatchEvent(new Event('visibilitychange'));
        await tick();
        out.redrawsVisible = redraws;
        out.pixelVisible = checksum();
        out.seqVisible = { render: sq.renderSeq, snap: sq.store.getSnapshot().seq };
        out.hiddenPhaseVisible = st.hiddenPhase;
        out.rafVisible = st.raf;
      } catch (e) {
        out.error = String(e && e.message ? e.message : e);
      } finally {
        if (hadOwn && ownDesc) Object.defineProperty(document, 'hidden', ownDesc);
        else if (Object.prototype.hasOwnProperty.call(document, 'hidden')) delete document.hidden;
        u.redraw = rd0;
        if (st.raf) { cancelAnimationFrame(st.raf); st.raf = 0; }
      }
      return out;
    })()`);
  }

  const near = (a, b, tol) => Math.abs(a - b) <= tol;

  for (const skin of SKINS) {
    test(`[${skin}] X轴刻度随内容滑移/Y轴速度刻度固定 + 每轨尾线唯一 + rewin 一格滑入有中间帧 @fast`, async ({ page, request }) => {
      test.setTimeout(90_000);
      await pumpStop(request).catch(() => null);
      await stubFlags(page);
      await stubTrafficColumn(page, 2);
      await openApp(page, skin);
      await openTorrentTraffic(page);

      const p = await probeTrafficFixes(page);
      expect(p.error, '构造 rewin 帧失败: ' + p.error).toBe(null);
      expect(p.redrawError, '受控 redraw 抛错: ' + p.redrawError).toBe(null);
      expect(p.needsShift, 'rewin 拍应播 L0 一格滑入(needsShift=true)').toBe(true);
      expect(near(p.anchorTo - p.anchorFrom, p.step, 1e-6),
        'rewin 行程须钳一格: 实测 ' + (p.anchorTo - p.anchorFrom) + ', step=' + p.step).toBe(true);
      expect(near(p.tailDataT, p.anchorTo, 1e-6),
        '数据必须一次落最终快照(列尾 t = 目标锚)').toBe(true);
      expect(p.cellPx, '一格像素须 > 2px(判据有效前提)').toBeGreaterThan(2);

      /* 钉 1: L0 单域贯穿 + Y 轴固定(26-12-11) —— begin 起 +px, Y 轴 stroke 期间临时
       * -px(速度刻度钉左缘), drawAxes 段首 +px 恢复; 曲线/装饰/X 轴刻度全程在滑移域,
       * save/restore 仍逐帧一对。 */
      const pxMoves = p.rec.translate.filter((t) => Math.abs(t.x) > 2);
      expect(pxMoves.length, '一帧须 +px/-px/+px 三段 translate(begin/Y轴抵消/恢复), 实测 '
        + pxMoves.length + ' 段=' + JSON.stringify(pxMoves.map((t) => Math.round(t.x)))).toBe(3);
      expect(pxMoves[0].x > 2 && pxMoves[1].x < -2 && pxMoves[2].x > 2,
        'translate 序列须为正/负/正(净 +px 供曲线滑, Y 轴段临时归零)').toBe(true);
      expect(p.rec.saves, 'save/restore 须逐帧配平: save=' + p.rec.saves
        + ' restore=' + p.rec.restores).toBe(p.rec.restores);
      expect(p.rec.fillText.length, '本帧须画出 x/y 轴标签(fillText 判据非空)').toBeGreaterThan(0);
      // 轴归属由探针包 axis.stroke 标记(非文本猜测)。drawAxes 装饰段(_qbDrawFx 的 Lv 角标)在
      // Y 轴 stroke 之后、resume 之前执行, 会继承 axis='y' 标记 —— 用 Lv 前缀排除(装饰本就该滑)。
      const axisLabels = p.rec.fillText.filter((t) => (t.axis === 'x' || t.axis === 'y')
        && !/^Lv\./.test(t.s));
      const xLabels = axisLabels.filter((t) => t.axis === 'x');
      const yLabels = axisLabels.filter((t) => t.axis === 'y');
      expect(xLabels.length > 0 && yLabels.length > 0,
        '须同时采到 X/Y 轴刻度 (x=' + xLabels.length + ' y=' + yLabels.length + ')').toBe(true);
      expect(xLabels.filter((t) => t.e > 2).length,
        'X 轴时间刻度须随 L0 平移(CTM.e > 2)').toBe(xLabels.length);
      expect(yLabels.filter((t) => Math.abs(t.e) < 1).length,
        'Y 轴速度刻度须固定(CTM.e ~ 0, 样本=' + JSON.stringify(yLabels.slice(0, 3)) + ')')
        .toBe(yLabels.length);
      const labelE = xLabels.reduce((sum, t) => sum + t.e, 0) / xLabels.length;
      const strokes = p.rec.stroke.filter((s) => s.e > 2);
      expect(strokes.length, '斜纹/曲线/装饰仍须在平移域内(stroke CTM.e > 2)').toBeGreaterThan(0);
      const strokeE = strokes.reduce((sum, s) => sum + s.e, 0) / strokes.length;
      expect(near(labelE, strokeE, 1), 'X 轴标签与曲线 stroke 须共用同一 translate 量: '
        + labelE.toFixed(2) + ' vs ' + strokeE.toFixed(2)).toBe(true);

      /* 钉 2: 每轨尾线唯一 —— 原生 Path2D 止于 n-2, ctx 叠描每轨恰一段到 n-1 */
      expect(p.shownUp !== p.targetUp && p.shownDl !== p.targetDl,
        '两轨 shown != target(L1 叠描前提): up=' + p.shownUp + '/' + p.targetUp
        + ' dl=' + p.shownDl + '/' + p.targetDl + ' needsTail=' + p.needsTail).toBe(true);
      const nativeLastX = Math.max(...p.rec.paths.map((q) => q.x));
      expect(nativeLastX, '原生 series 路径末点须止于 n-2 的 x=' + p.xN2.toFixed(2)
        + ', 实测 ' + nativeLastX.toFixed(2)).toBeLessThanOrEqual(p.xN2 + 1);
      expect(nativeLastX, '原生 series 不得描到 n-1 的 x=' + p.xN1.toFixed(2)).toBeLessThan(p.xN1 - 2);
      expect(p.rec.tailLines.length, '两轨叠描尾段须恰 2 条 ctx.lineTo, 实测 ' + p.rec.tailLines.length)
        .toBe(2);
      for (const y of [p.yUp, p.yDl]) {
        expect(p.rec.tailLines.filter((q) => near(q.x, p.xN1, 1) && near(q.y, y, 1)).length,
          '尾段终点须落在 x(n-1)=' + p.xN1.toFixed(2) + ' / y(shown)=' + y.toFixed(2)
          + ' 上恰一条').toBe(1);
      }
      for (const q of p.rec.tailMoves) {
        expect(near(q.x, p.xN2, 1), '叠描须从 n-2 起笔(实测 ' + q.x.toFixed(2) + ')').toBe(true);
      }
      // 辉光脱离 tail 相位门独立采集(2026-12-11 尾段并入辉光): L1 动画拍 cutTail 为真时,
      // _qbDrawFxCurveGlow 在 n-2 之后用与 _qbDrawTail 同一 shown 值把末段接进同一笔辉光到
      // x(n-1) —— 故辉光末点须达 xN1(而非旧口径 xN2), 逐轨与叠描尾段同终点, 且不越过 n-1。
      const glowLastX = p.rec.glowLines.length ? Math.max(...p.rec.glowLines.map((q) => q.x)) : -1;
      expect(glowLastX, '辉光末点须止于 n-1 的 x=' + p.xN1.toFixed(2)
        + ', 实测 ' + glowLastX.toFixed(2)).toBeLessThanOrEqual(p.xN1 + 1);
      expect(glowLastX, '辉光末点须达 n-1 的 x=' + p.xN1.toFixed(2)
        + '(尾段并入辉光 —— 实测 ' + glowLastX.toFixed(2) + ')').toBeGreaterThanOrEqual(p.xN1 - 1);
      for (const y of [p.yUp, p.yDl]) {
        expect(p.rec.glowLines.filter((q) => near(q.x, p.xN1, 1) && near(q.y, y, 1)).length,
          'up/dl 两轨辉光末点须各落在 x(n-1)=' + p.xN1.toFixed(2) + ' / y(shown)=' + y.toFixed(2))
          .toBe(1);
      }

      /* 钉 3: rewin 中间帧 —— 同一拍时钟推进出 >2px 平移, 显示锚朝目标收敛 */
      const f = await probeSlideFrames(page);
      expect(Array.isArray(f.frames), '滑入帧探针失败: ' + (f.error || '无帧序列')).toBe(true);
      const mids = f.frames.filter((fr) => fr.clock > 0 && fr.clock < (f.animEndMs || 600));
      const maxPx = Math.max(...mids.flatMap((fr) => fr.px.map(Math.abs)));
      expect(maxPx, 'rewin 中间帧须有 >2px 平移(实测 ' + maxPx.toFixed(2) + ')').toBeGreaterThan(2);
      const pxSeq = mids.map((fr) => Math.max(0, ...fr.px)).filter((v) => v > 0);
      expect(pxSeq[0] > pxSeq[pxSeq.length - 1],
        '平移须单调收敛: ' + JSON.stringify(pxSeq)).toBe(true);
      expect(f.dispEnd > f.disp0 && f.dispEnd <= f.to,
        '显示锚须从起点滑向目标: ' + f.disp0 + ' -> ' + f.dispEnd + ' (to=' + f.to + ')').toBe(true);
    });

    /**
     * 静止态回归钉(2026-12-10 blocker): 原生 series 的 n-2 收窄必须与 _qbDrawTail 落笔条件同门。
     * 收敛后 st.anim=null / tail 相位 needsTail=false / reduce 与零变化拍 shown=target —— 叠描门
     * 全关, 此时原生必须画回 n-1, 否则曲线最后一段永久消失。指令级取证: Path2D 末点 x 到达 n-1
     * 且 _qbDrawTail 零 lineTo。
     */
    test(`[${skin}] 静止态曲线末段不缺(原生画到 n-1, 叠描零落笔) @fast`, async ({ page, request }) => {
      test.setTimeout(90_000);
      await pumpStop(request).catch(() => null);
      await stubFlags(page);
      await stubTrafficColumn(page, 2);
      await openApp(page, skin);
      await openTorrentTraffic(page);
      const res = await page.evaluate(`(async () => {
        const vm = ${INST};
        const u = vm._qbCharts && vm._qbCharts.torrent;
        if (!u || !u.ctx || !u.data || !u.data[0]) return { error: 'unbuilt' };
        if (u._qbBeat.raf) { cancelAnimationFrame(u._qbBeat.raf); u._qbBeat.raf = 0; }
        // 造静止态: anim 清空 + 两轨 shown 收口到 target(_qbDrawTail 两道门全关)
        u._qbBeat.anim = null;
        u._qbBeat.tracks.up.shown = u._qbBeat.tracks.up.target;
        u._qbBeat.tracks.dl.shown = u._qbBeat.tracks.dl.target;
        const ctx = u.ctx;
        const pxRatio = (typeof uPlot !== 'undefined' && uPlot.pxRatio) || 1;
        const rec = { pathX: [], tailLines: 0, glowX: [] };
        let phase = '';
        const PP = window.Path2D && Path2D.prototype;
        const pm0 = PP && PP.moveTo, pl0 = PP && PP.lineTo;
        if (PP) {
          PP.moveTo = function (x, y) { if (!phase) rec.pathX.push(x); return pm0.call(this, x, y); };
          PP.lineTo = function (x, y) { if (!phase) rec.pathX.push(x); return pl0.call(this, x, y); };
        }
        const lt0 = ctx.lineTo;
        ctx.lineTo = function (x, y) {
          if (phase === 'tail') rec.tailLines++;
          // review r1 F2: lineTo 传 CSS 像素, xn1 由设备像素 bbox 算, dpr>1 乘 pxRatio 统一口径
          else if (phase === 'glow') rec.glowX.push(x * pxRatio);
          return lt0.call(this, x, y);
        };
        const hooks = u.hooks && u.hooks.draw;
        const h0 = hooks && hooks[0], hg = hooks && hooks[2];
        if (h0) hooks[0] = function (uu) { phase = 'tail'; try { return h0(uu); } finally { phase = ''; } };
        if (hg) hooks[2] = function (uu) { phase = 'glow'; try { return hg(uu); } finally { phase = ''; } };
        for (const i of [1, 2]) if (u.series[i]) u.series[i]._paths = null;
        u.redraw();
        await new Promise((r) => queueMicrotask(r));
        if (PP) { PP.moveTo = pm0; PP.lineTo = pl0; }
        ctx.lineTo = lt0;
        if (h0) hooks[0] = h0;
        if (hg) hooks[2] = hg;
        const xs = u.data[0], sx = u.scales.x;
        const xn1 = u.bbox.left + (xs[xs.length - 1] - sx.min) / (sx.max - sx.min) * u.bbox.width;
        return { error: null, xn1: xn1,
          maxPathX: rec.pathX.length ? Math.max(...rec.pathX) : -1,
          maxGlowX: rec.glowX.length ? Math.max(...rec.glowX) : -1,
          tailLines: rec.tailLines, n: xs.length };
      })()`);
      expect(res.error, '静止态探针失败: ' + res.error).toBe(null);
      expect(res.tailLines, '静止态 _qbDrawTail 须零落笔, 实测 ' + res.tailLines).toBe(0);
      expect(res.maxPathX, '静止态原生末点须到 n-1 x=' + res.xn1.toFixed(1)
        + ', 实测 ' + res.maxPathX.toFixed(1) + ' (缺尾段!)').toBeGreaterThanOrEqual(res.xn1 - 2);
      expect(res.maxGlowX, '静止态辉光末点须回到 n-1 x=' + res.xn1.toFixed(1)
        + ', 实测 ' + res.maxGlowX.toFixed(1) + ' (缺尾段回归钉)')
        .toBeGreaterThanOrEqual(res.xn1 - 2);
    });


    /**
     * 偶发 4 曲线(整条重影, 26-12-11)回归钉: 截图实证每轨两条形态完全相同、上下偏移的实线。
     * 根因 = _qbDrawFxCurveGlow 用 a.yMax 映射整条曲线, uPlot 原生 series 用 u.scales.y.max;
     * setData 后 auto-y 与 anim 钉档"两把尺"分叉时, 同一列被画到两个 y -> 整条重影(calm 档
     * blurCap=0 退化为清晰实线, 视觉即 4 条)。本用例强制 a.yMax = scale.max×3 制造分叉,
     * 逐点比辉光 lineTo 的 y 与原生 Path2D 同列点 y: 修复前错开数十 px, 修复后 < 1px。
     */
    test(`[${skin}] 辉光 y 与原生 series 同源(强制 anim/scale 分叉, 整条重影不回归) @fast`, async ({ page, request }) => {
      test.setTimeout(90_000);
      await pumpStop(request).catch(() => null);
      await stubFlags(page);
      await stubTrafficColumn(page, 2);
      await openApp(page, skin);
      await openTorrentTraffic(page);
      const r = await page.evaluate(`(async () => {
        const vm = ${INST};
        const base = vm._qbCharts && vm._qbCharts.torrent;
        if (!base || !base.data || !base.data[0]) return { error: 'unbuilt' };
        const xs0 = base.data[0], n = xs0.length, step = xs0[1] - xs0[0], anchor0 = base._qbBeat.anchor;
        const pts = new Array(n);
        for (let i = 0; i < n; i++) pts[i] = { t: anchor0 + step + (i - (n - 1)) * step, up: 1000, dl: 2000 };
        pts[n - 1].up = 116.52; pts[n - 1].dl = 116.52;
        const stQ = vm._qbStreams && vm._qbStreams.torrent; if (stQ) stQ.swap = false;
        if (!vm._qbChartBuild('torrent', pts)) return { error: 'craft build failed' };
        const u = vm._qbCharts.torrent, st = u._qbBeat;
        if (st.raf) { cancelAnimationFrame(st.raf); st.raf = 0; }
        const a = st.anim;
        if (!a || !(a.yMax > 0)) return { error: 'no anim yMax' };
        const scaleMax = u.scales.y.max, animMax = a.yMax;
        a.yMax = animMax * 3;   // 制造 anim 钉档与 scale 可视档分叉(重影触发条件)
        const ctx = u.ctx;
        const pxRatio = (typeof uPlot !== 'undefined' && uPlot.pxRatio) || 1;
        const rec = { pathY: [], glowY: [] };
        let phase = '';
        const PP = window.Path2D && Path2D.prototype;
        const pm0 = PP && PP.moveTo, pl0 = PP && PP.lineTo;
        if (PP) {
          PP.moveTo = function (x, y) { rec.pathY.push(y); return pm0.call(this, x, y); };
          PP.lineTo = function (x, y) { rec.pathY.push(y); return pl0.call(this, x, y); };
        }
        const lt0 = ctx.lineTo;
        ctx.lineTo = function (x, y) { if (phase === 'glow') rec.glowY.push(y); return lt0.call(this, x, y); };
        const hooks = u.hooks && u.hooks.draw, hg = hooks && hooks[2];
        if (hg) hooks[2] = function (uu) { phase = 'glow'; try { return hg(uu); } finally { phase = ''; } };
        for (const i of [1, 2]) if (u.series[i]) u.series[i]._paths = null;
        u.redraw();
        await new Promise((r) => queueMicrotask(r));
        if (PP) { PP.moveTo = pm0; PP.lineTo = pl0; }
        ctx.lineTo = lt0; if (hg) hooks[2] = hg;
        a.yMax = animMax;
        return { error: null, scaleMax, animMax, fakeAnim: animMax * 3,
          pathN: rec.pathY.length, glowN: rec.glowY.length,
          // 取中段同列点(避开裁掉的末段): 同一 v=1000/2000 在两层的 y 必须一致
          pathMidY: rec.pathY.length ? rec.pathY[Math.floor(rec.pathY.length * 0.3)] : -1,
          glowMidY: rec.glowY.length ? rec.glowY[Math.floor(rec.glowY.length * 0.3)] : -1 };
      })()`);
      expect(r.error, '重影探针失败: ' + r.error).toBe(null);
      expect(r.glowN, '辉光须有 lineTo 实料').toBeGreaterThan(0);
      expect(Math.abs(r.pathMidY - r.glowMidY), '强制 anim/scale 分叉后辉光 y 仍须贴合原生 series: '
        + 'pathMidY=' + r.pathMidY.toFixed(2) + ' glowMidY=' + r.glowMidY.toFixed(2)
        + ' (修复前错开数十 px = 整条重影 4 曲线)').toBeLessThan(1);
    });

    test(`[${skin}] hidden->visible 同 seq 回场: 收口必重绘 + 无残留 rAF @fast`, async ({ page, request }) => {
      test.setTimeout(90_000);
      await pumpStop(request).catch(() => null);
      await stubFlags(page);
      await stubTrafficColumn(page, 2);
      await openApp(page, skin);
      await openTorrentTraffic(page);
      // 先造带 L0 位移 + L1 尾差的半帧(probeTrafficFixes 自身会摘 rAF, 本用例再挂真 rAF)
      const half = await probeTrafficFixes(page);
      expect(half.error, '构造半帧失败: ' + half.error).toBe(null);
      expect(half.needsShift && half.shownUp !== half.targetUp,
        '半帧前提: L0 在途且 L1 未收口').toBe(true);
      const r = await probeVisibilityReturn(page);
      expect(r.error, '回场探针失败: ' + r.error).toBe(null);
      expect(r.rafBefore, '回场前提: 隐藏前须有在途 rAF').toBe(true);
      expect(r.seqBefore.render, '回场前提: renderSeq 须等于 snap.seq').toBe(r.seqBefore.snap);
      expect(r.rafHidden, '隐藏收口须摘掉在途 rAF, 零残留动画').toBe(0);
      expect(r.animHidden, '隐藏收口 anim 须清空').toBe(true);
      expect(r.hiddenPhaseHidden, 'hiddenPhase 须在隐藏期置位').toBe(true);
      expect(r.shownHidden.up, '隐藏收口 up.shown 须 = target').toBe(r.targetHidden.up);
      expect(r.shownHidden.dl, '隐藏收口 dl.shown 须 = target').toBe(r.targetHidden.dl);
      expect(r.redrawsHidden, '同 seq 隐藏收口必须补一次 redraw, 实测 ' + r.redrawsHidden).toBe(1);
      expect(r.redrawsRef, '参考真值帧须恰好一次额外 redraw').toBe(2);
      expect(r.redrawsVisible, 'seq 未变回场不得额外建图/重绘(由隐藏收口真值帧兜底), 实测 '
        + r.redrawsVisible).toBe(2);
      expect(r.seqHidden.render, '隐藏期 renderSeq 不得前进').toBe(r.seqBefore.render);
      expect(r.seqVisible.render, '回场同 seq 早退门须保持, renderSeq 不变').toBe(r.seqBefore.render);
      expect(r.seqVisible.snap, '观察窗 snap.seq 须保持同 seq').toBe(r.seqBefore.snap);
      expect(r.hiddenPhaseVisible, '回场 hiddenPhase 须翻转归位').toBe(false);
      expect(r.rafVisible, '同 seq 回场不得残留 rAF').toBe(0);
      expect(r.pixelHidden === r.pixelTruth, '隐藏收口末帧像素须为收敛真值帧: '
        + r.pixelHidden + ' vs ' + r.pixelTruth).toBe(true);
      expect(r.pixelVisible === r.pixelTruth, '回场末帧像素须保持收敛真值帧: '
        + r.pixelVisible + ' vs ' + r.pixelTruth).toBe(true);
    });
  }
});
