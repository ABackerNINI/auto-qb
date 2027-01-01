// @ts-check
/**
 * C++ 后端主流程 smoke(issue 26-12-30-1039) —— backend=cpp 门控, 真浏览器 + 原生 `auto-qb`
 * 二进制后端(桩由 tests/e2e/harness.mjs 的 cpp 档拉起 scripts/cpp_ui_harness.py)。
 *
 * 与 views.spec.mjs 的分工: views 全量跑在 Python 产品桩上; 本文件钉住 C++ 后端在真浏览器里
 * 的核心主流程(分组展开 → 种子页 → 设置页 schema 加载)、/api/status 供数契约与两条写操作链,
 * 稳定、无额外 sleep。所有标题带 @fast, 进 cpp 白名单的 grep 筛选; python 模式本文件被 testIgnore 排除。
 */
import { expect, test } from '@playwright/test';
import { baseUrl, TORRENTS } from './harness.mjs';
import { collectRuntimeErrors, installRuntimeErrorGuard } from './lib/errors.mjs';
import { readInst } from './lib/vm.mjs';
import { requireMode } from './lib/mode.mjs';
import { clickRow, ctxItemById } from './lib/gestures.mjs';

test.describe('C++ 后端主流程 smoke(backend=cpp)', () => {
  requireMode(test, { backend: 'cpp' });
  installRuntimeErrorGuard(test);

  test('分组展开 / 种子页 / 设置页 schema 主流程 @fast', async ({ page }) => {
    const errors = collectRuntimeErrors(page);
    await page.goto(`${baseUrl()}/prism/`, { waitUntil: 'domcontentloaded' });

    /* #app 带 v-cloak ⇒ Vue 不 mount 整页隐藏; 属性摘除 = 挂载成功(同 views.spec 口径)。 */
    await expect(page.locator('#app')).not.toHaveAttribute('v-cloak', { timeout: 15_000 });

    /* 分组视图: 首屏数据回来后行可见; 点首个组行展开明细面板。 */
    const gRow = page.locator('.group-row[data-table="group"]').first();
    await expect(gRow).toBeVisible({ timeout: 30_000 });
    await gRow.click({ force: true });
    await expect(page.locator('.detail').first()).toBeVisible({ timeout: 5_000 });

    /* 切种子页: 种子行可见(视图分片不把上一轮抹空)。 */
    await page.locator('nav.tabs [data-view="torrents"]').click();
    await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });

    /* 设置页: 分区卡片渲染且配置 schema 按需加载(只看初值会停在「配置加载失败」)。 */
    await page.locator('nav.tabs-right button').first().click();
    await expect(page.locator('.hb-grid .hb-card').first()).toBeVisible({ timeout: 20_000 });
    await page.locator('.hb-grid .hb-card').first().click();
    await expect.poll(async () => readInst(page, '!!vm.cfg.schema'), {
      message: '设置页配置 schema 已加载',
      timeout: 15_000,
    }).toBe(true);

    expect(errors, `运行期错误:\n${errors.join('\n')}`).toEqual([]);
  });

  test('/api/status 种子数 / 组数与成对归组夹具一致 @fast', async ({ request }) => {
    const res = await request.get(`${baseUrl()}/api/status`);
    expect(res.ok(), `GET /api/status -> ${res.status()}`).toBeTruthy();
    const body = await res.json();
    expect(body.torrents).toBe(TORRENTS);
    expect(body.groups).toBe(Math.ceil(TORRENTS / 2));
    expect(body.paused).toBe(false);
  });

  test('夹具指纹: 000...002 行是 cpp 成对归组命名(GROUP1)而非 Python 桩(GROUP2) @fast', async ({ request }) => {
    /* 只认 cpp_ui_harness.py 的成对夹具: i=2 落 pair=1, 行名含 GROUP1; Python 桩 _make_torrents
     * 按种子索引命名, i=2 是 GROUP2。计数口径两桩都能满足, 名称指纹才能把「跑的是原生二进制
     * 而非回退到 ui_harness.py」钉死。 */
    const hash002 = '0'.repeat(39) + '2';
    const res = await request.get(`${baseUrl()}/api/state?rid=0`);
    expect(res.ok(), `GET /api/state?rid=0 -> ${res.status()}`).toBeTruthy();
    const body = await res.json();
    const row = (body.torrents || []).find((t) => t.hash === hash002);
    expect(row, `夹具行 ${hash002} 存在(cpp 成对归组夹具)`).toBeTruthy();
    expect(row.name).toContain('GROUP1');
    expect(row.name).not.toContain('GROUP2');
  });

  /**
   * 写操作链(Phase D): 真实浏览器手势 → 前端 → C++ 后端路由。夹具进程内 FakeQb 对写路由返回
   * 404,C++ 后端聚合为 502 回执,前端走失败回滚 + 错误 toast —— 本链不断言成功/失败终态,只钉:
   * ① 右键菜单真实出暂停项; ② 手势投递了写请求(bulk 带 hashes,或单目标/分组路径); ③ 后端回执
   * 弹出了 toast(UI 回执)。FakeQb 调用记录不在浏览器可见面,不做跨进程断言。
   *
   * 已知夹具语义放行: 上面这条 502 资源失败会被浏览器记成 console.error,属夹具 404→C++ 502
   * 回执,不是前端运行期缺陷; 两条用例在收尾只剥除该条 502 记录,其余 console.error / pageerror
   * 仍由 afterEach 零错误守卫把关。
   */

  test('真实 UI 单行暂停: 右键暂停项投递写请求并弹出回执 toast @fast', async ({ page }) => {
    const errors = collectRuntimeErrors(page);
    await page.goto(`${baseUrl()}/prism/`, { waitUntil: 'domcontentloaded' });
    await expect(page.locator('#app')).not.toHaveAttribute('v-cloak', { timeout: 15_000 });
    await page.locator('nav.tabs [data-view="torrents"]').click();
    const row = page.locator('.torrent-row').first();
    await expect(row).toBeVisible({ timeout: 15_000 });

    const writes = { bulk: 0, bulkBody: /** @type {string|null} */ (null), single: 0, singleHash: '', action: '' };
    const onReq = (/** @type {import('@playwright/test').Request} */ r) => {
      if (r.method() !== 'POST') return;
      const u = r.url();
      if (u.includes('/api/torrents/bulk')) { writes.bulk++; writes.bulkBody = r.postData(); }
      const m = /\/api\/torrents\/([^/?]+)\/(pause|resume|reannounce|recheck)(\?|$)/.exec(u);
      if (m) { writes.single++; writes.singleHash = m[1]; writes.action = m[2]; }
    };
    page.on('request', onReq);

    await clickRow(page, row, { button: 'right' });
    const item = ctxItemById(page, 'pause');
    await expect(item).toBeVisible({ timeout: 5_000 });
    await item.click();

    await expect.poll(() => writes.bulk + writes.single, {
      message: '右键暂停后投递了 bulk 或单目标写请求', timeout: 8_000,
    }).toBeGreaterThan(0);

    if (writes.bulk > 0) {
      const body = JSON.parse(writes.bulkBody || '{}');
      expect(body.action, 'bulk 动作 = pause').toBe('pause');
      expect((body.hashes || []).length, 'bulk 带非空 hashes').toBeGreaterThan(0);
    } else {
      expect(writes.action, '单目标动作 = pause').toBe('pause');
      expect(writes.singleHash, '单目标 hash 非空').toBeTruthy();
    }

    await expect.poll(async () => readInst(page, '(vm.toasts || []).length'), {
      message: '写命令后出现回执 toast', timeout: 8_000,
    }).toBeGreaterThan(0);

    // 放行夹具 404 → C++ 502 回执对应的浏览器网络错误(见 describe 头注), 其余运行期错误仍由守卫把关。
    for (let i = errors.length - 1; i >= 0; i--) if (/502 \(Bad Gateway\)/.test(errors[i])) errors.splice(i, 1);

    page.off('request', onReq);
    expect(errors, `运行期错误:\n${errors.join('\n')}`).toEqual([]);
  });

  test('真实 UI 整组暂停: 组右键暂停项投递分组写请求并弹出回执 toast @fast', async ({ page }) => {
    const errors = collectRuntimeErrors(page);
    await page.goto(`${baseUrl()}/prism/`, { waitUntil: 'domcontentloaded' });
    await expect(page.locator('#app')).not.toHaveAttribute('v-cloak', { timeout: 15_000 });
    const gRow = page.locator('.group-row[data-table="group"]').first();
    await expect(gRow).toBeVisible({ timeout: 30_000 });

    const writes = { bulk: 0, bulkBody: /** @type {string|null} */ (null), group: 0, key: '', action: '' };
    const onReq = (/** @type {import('@playwright/test').Request} */ r) => {
      if (r.method() !== 'POST') return;
      const u = r.url();
      if (u.includes('/api/torrents/bulk')) { writes.bulk++; writes.bulkBody = r.postData(); }
      const m = /\/api\/groups\/([^/?]+)\/(pause|resume)(\?|$)/.exec(u);
      if (m) { writes.group++; writes.key = decodeURIComponent(m[1]); writes.action = m[2]; }
    };
    page.on('request', onReq);

    await clickRow(page, gRow, { button: 'right' });
    const item = ctxItemById(page, 'pause');
    await expect(item).toBeVisible({ timeout: 5_000 });
    await item.click();

    await expect.poll(() => writes.bulk + writes.group, {
      message: '组右键暂停后投递了 bulk(keys) 或分组写请求', timeout: 8_000,
    }).toBeGreaterThan(0);

    if (writes.group > 0) {
      expect(writes.action, '分组动作 = pause').toBe('pause');
      expect(writes.key, '分组 key 非空').toBeTruthy();
    } else {
      const body = JSON.parse(writes.bulkBody || '{}');
      expect(body.action, 'bulk 动作 = pause').toBe('pause');
      expect(((body.hashes || []).length + (body.keys || []).length), 'bulk 带非空 hashes/keys').toBeGreaterThan(0);
    }

    await expect.poll(async () => readInst(page, '(vm.toasts || []).length'), {
      message: '组写命令后出现回执 toast', timeout: 8_000,
    }).toBeGreaterThan(0);

    // 放行夹具 404 → C++ 502 回执对应的浏览器网络错误(见 describe 头注), 其余运行期错误仍由守卫把关。
    for (let i = errors.length - 1; i >= 0; i--) if (/502 \(Bad Gateway\)/.test(errors[i])) errors.splice(i, 1);

    page.off('request', onReq);
    expect(errors, `运行期错误:\n${errors.join('\n')}`).toEqual([]);
  });
});
