// @ts-check
/**
 * C++ 后端主流程 smoke(issue 26-12-30-1039) —— backend=cpp 门控, 真浏览器 + 原生 `auto-qb`
 * 二进制后端(桩由 tests/e2e/harness.mjs 的 cpp 档拉起 scripts/cpp_ui_harness.py)。
 *
 * 与 views.spec.mjs 的分工: views 全量跑在 Python 产品桩上; 本文件钉住 C++ 后端在真浏览器里
 * 的核心主流程(分组展开 → 种子页 → 设置页 schema 加载)与 /api/status 供数契约, 两条以内、稳定、
 * 无额外 sleep。所有标题带 @fast, 进 cpp 白名单的 grep 筛选; python 模式本文件被 testIgnore 排除。
 */
import { expect, test } from '@playwright/test';
import { baseUrl, TORRENTS } from './harness.mjs';
import { collectRuntimeErrors, installRuntimeErrorGuard } from './lib/errors.mjs';
import { readInst } from './lib/vm.mjs';
import { requireMode } from './lib/mode.mjs';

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
});
