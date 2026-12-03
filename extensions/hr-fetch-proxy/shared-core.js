// auto-qb HR 取数代理 · 共享纯函数(站点权限匹配 + 连接态判据)
//
// 从 background-support.js 与 options.js 抽出的**同一份**纯函数: 扩展页与 service worker 不共享
// 作用域, 此前两份实现只靠注释互指, 改一侧忘改另一侧就会出现「徽标报警但页面说正常」这类漂移。
// 这里做成单点, 与 normalize.js / site-caps.js / discovery.js 同一套纪律:
//   后台用 importScripts('shared-core.js') 载入, 选项页用 <script src="shared-core.js"> 载入,
//   pytest 侧用 node 直接 eval 它跑用例(见 tests/unit/test_extension_proxy_*.py)。
//
// 本文件不引用 document / chrome, 是纯函数。判据函数依赖 discovery.js 的 servedInstancesOf /
// isManualEntry(按服务集算 anyOk), 故 discovery.js 必须先于本文件载入。

/** 把匹配模式拆成 {scheme, host}; 非法返回 null(裸域名 / 缺 scheme 的一律不认) */
function splitPattern(pat) {
  const m = /^(\*|https?|file|ftp):\/\/([^/]+)/i.exec(String(pat || '').trim());
  if (!m) return null;
  return { scheme: m[1].toLowerCase(), host: m[2].toLowerCase() };
}

/**
 * 该 origin 是否已被授予(纯函数, 守阵直测)
 *
 * 不要用 chrome.permissions.contains({origins:[a,b]}) 判多个: 它只在**全部**都授予时返回 true,
 * 于是「一个站没授权」会被读成「全都授权了」(或反过来), 整个逐站展示就失去意义。
 * 这里改成「拿全量已授予模式 + 逐个匹配」。
 */
function originGranted(origin, patterns) {
  const target = splitPattern(`${String(origin || '').replace(/\/+$/, '')}/*`);
  if (!target) return false;
  for (const pat of patterns || []) {
    const got = splitPattern(pat);
    if (!got) continue;
    if (got.scheme !== '*' && got.scheme !== target.scheme) continue;
    if (got.host === '*' || got.host === target.host) return true;
    // `*.example.com` 覆盖子域, 但不覆盖 example.com 本身
    if (got.host.indexOf('*.') === 0 && target.host.slice(-(got.host.length - 1)) === got.host.slice(1)) return true;
  }
  return false;
}

/**
 * 五态判据的**唯一真值源**(徽标与选项页顶部总览共用):
 * 未配置(无实例且无发现地址) / 连接正常(服务集至少一个实例成功) /
 * 发现失败(候选全无应答且无可用实例, C4) / 重连中(其余) /
 * 站点未授权(有实例成功但已判定的站点里有未授权的 —— 排在 ok 之前, 否则「连接正常」是假话)。
 *
 * anyOk 按服务集算: 停服条目(如 needsSelection 后的原 clone)的健康台账是冻结的, 按全量算
 * anyOk 恒真 = 持续亮「连接正常」, 与「显性失败」的设计冲突。servedVerdict 缺失(升级瞬态)
 * 退化全量, 行为不变。
 */
function sharedStateOf(cfg) {
  const instances = Array.isArray(cfg.instances) ? cfg.instances : [];
  const hasDiscovery = Boolean(String(cfg.discoveryAddress || '').trim());
  if (!instances.length && !hasDiscovery) return 'unconfigured';
  const served = servedInstancesOf(instances, cfg.servedVerdict);
  const health = cfg.instanceHealth && typeof cfg.instanceHealth === 'object' ? cfg.instanceHealth : {};
  const anyOk = served.some((e) => {
    const h = health[String((e && e.endpoint) || '')];
    return Boolean(h && h.ok);
  });
  const perms = cfg.sitePerms && typeof cfg.sitePerms === 'object' ? cfg.sitePerms : {};
  const anyDenied = Object.keys(perms).some((k) => perms[k] && perms[k].granted === false);
  // anyOk 是前置条件: 端点本身连不上时, 「站点未授权」会盖掉更严重的连接故障 —— 那才是撒谎
  if (anyOk && anyDenied) return 'noSitePermission';
  if (anyOk) return 'ok';
  const last = cfg.lastDiscovery;
  if (hasDiscovery && last && last.ok === false && last.answered === false) return 'discoveryFailed';
  return 'reconnecting';
}

/** 工具栏徽标态(语义 = 上面那条判据; 名字保留供后台与服务集守阵直测) */
function badgeStateOf(cfg) {
  return sharedStateOf(cfg);
}

/** 选项页顶部「连接状态」总览态(与徽标同源, 两处名字保留以便逐层核对) */
function connStateOf(cfg) {
  return sharedStateOf(cfg);
}
