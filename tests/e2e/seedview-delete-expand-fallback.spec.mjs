// @ts-check
import { expect, test } from '@playwright/test';
import { SKINS } from './harness.mjs';
import { requireMode } from './lib/mode.mjs';
import { readInst, withVm } from './lib/vm.mjs';
import { tab, ctxItemById, clickRow, openApp } from './lib/gestures.mjs';

/**
 * 种子页删除框「整组一起删除(补入 N 个)」按钮的 occ_key 回退回归(方案 D, 计划 26-12-16-0041 §04 e2e-verify)。
 *
 * 用户四步复现: 刷新后停在种子页 → 按站点-路径筛选选中同组**部分**种子 → 右键删除勾「同时删除磁盘文件」
 * → 补入按钮不出现(修前)。修后: 按钮出现、补入数 = 选中组未选成员数之和、点按钮把未选成员并入提交哈希,
 * 后端 sel==total 放行(桩命令回执 ok)。另设两条对照: 同组**全选**时按钮不应出现(正反互证); 辅种页
 * 勾同组部分种子时按钮正常且补入数与种子页一致(三视图逐字段一致)。
 *
 * ── 为什么用桩驱动 e2e 而不是真机轨 ──
 * 依 memory-bank/testing/real-machine.md §00 准入判据(反膨胀): 能用桩/语料验的不进真机, 真机只收两类 ——
 * 1) qB 真执行才成立(命令回执/真状态变化/限速真下发); 2) 必须碰真文件系统/进程/注册表。本功能修的是
 * **纯前端判定逻辑**(`selection.js::_partialGroupsOf` / `_findGroup` 的 occ_key 惰性回退), 零网络/零端点/
 * 零载荷, 判定与补全集合由 node 电池(tests/unit/test_webui_seedview_partial_group_fallback.py)已覆盖;
 * 「按钮渲不渲染/点了删不删得掉」属观感交互, 归 e2e 轨(同 §00 表: 浏览器 = tests/e2e + 桩服务)。桩服务
 * FakeClient 对删除命令返回 ok 回执即足以验「后端 sel==total 放行」的前端出口(提交哈希含全组成员),
 * 不涉及真 qB 引擎行为或真磁盘文件, 故不进真机轨。
 *
 * ── D4 断言翻译守则 ──
 * · 交互全走真实手势: 切页签 tab / 右键行 clickRow(page.mouse) / 菜单项与框内按钮 locator.click;
 * · evaluate 仅两类: 1) 注入桩态 —— withVm 把 this.groups 置空模拟「刚刷新未切过辅种页」的组面缺席
 *   (decoratedGroups/filteredGroups 都是 groups 的 computed, 故钉数据源而非直接改 computed); 2) 读 vm 内部
 *   字段(canExpand/gap/selMembers/_delExtraHashes/toasts —— 无 DOM 之外取径)。删除框选项/按钮本身按真实 DOM
 *   可见性与文案断言(不借 vm 代替渲染)。
 */

/** bulk(action=delete) 投递计数 + 末条载荷(断言提交哈希含全组成员 = sel==total 的前端出口)。 */
const deleteTap = (/** @type {import('@playwright/test').Page} */ page) => {
  const hits = { n: 0, body: /** @type {string|null} */ (null) };
  const onReq = (/** @type {import('@playwright/test').Request} */ r) => {
    if (r.method() === 'POST' && r.url().includes('/api/torrents/bulk')) {
      hits.n++;
      hits.body = r.postData();
    }
  };
  page.on('request', onReq);
  return { hits, off: () => page.off('request', onReq) };
};

/**
 * 进「刚刷新未切过辅种页」的种子页: 切种子页后把 groups 数据源置空, 使 decoratedGroups/filteredGroups
 * 恒空(种子页按 VIEW_ARRAYS 本就不回 groups), 精确复现用户起点。重复注入是防 2s 轮询偶发回填。
 */
const openFreshSeedView = async (/** @type {import('@playwright/test').Page} */ page, /** @type {string} */ skin) => {
  await openApp(page, skin);
  await tab(page, 'torrents').click();
  await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
  await withVm(page, 'vm.groups = []; return vm.groups.length;');
  expect(await readInst(page, '(vm.groups || []).length'), '种子页组面缺席').toBe(0);
  expect(await readInst(page, '(vm.decoratedGroups || []).length'), 'decoratedGroups 恒空').toBe(0);
};

/**
 * 从首屏已渲染的 .torrent-row 里挑一对象同 occ_key 的组对(桩按组对设同一 save_path = occ_key)——
 * 「按站点-路径筛选」在本桩里等价于锁定这一对同 occ_key 行。返回整组成员 hashes + 只选一个后的未选/缺口。
 */
const pickSeedGroup = async (/** @type {import('@playwright/test').Page} */ page) => {
  const info = await readInst(page, `(() => {
    const groups = new Map();
    for (const m of vm.torrents || []) {
      if (!m || !m.occ_key) continue;
      if (!groups.has(m.occ_key)) groups.set(m.occ_key, []);
      groups.get(m.occ_key).push(m.hash);
    }
    const rendered = new Set([...document.querySelectorAll('.torrent-row')]
      .map((el) => el.getAttribute('data-hash')).filter(Boolean));
    for (const [key, hs] of groups) {
      if (hs.length < 2) continue;
      const inDom = hs.filter((h) => rendered.has(h));
      // 全选对照要逐个成员真实点击 ⇒ 必须整组成员都在首屏窗口内(行窗口化, 只渲染 ~26 行)
      if (inDom.length === hs.length) {
        const pick = inDom[0];
        return { key, hashes: hs, pick, unselected: hs.filter((h) => h !== pick), gap: hs.length - 1 };
      }
    }
    return null;
  })()`);
  expect(info, '首屏找到同 occ_key 的组对(至少一个成员已渲染)').toBeTruthy();
  return /** @type {{key: string, hashes: string[], pick: string, unselected: string[], gap: number}} */ (info);
};

/** 断言删除框已打开(三段式 .del-opts 两项在场)。 */
const openDeleteModal = async (/** @type {import('@playwright/test').Page} */ page) => {
  await expect(page.locator('.modal')).toBeVisible({ timeout: 5_000 });
  await expect(page.locator('.del-opts .del-opt')).toHaveCount(2);
};

/** 点「同时删除磁盘文件」选项(第二项)走真实手势。 */
const checkDeleteFiles = async (/** @type {import('@playwright/test').Page} */ page) => {
  await page.locator('.del-opts .del-opt').nth(1).locator('.del-opt-main').click();
};

for (const skin of SKINS) {
  test.describe(`种子页删除框补入按钮 occ_key 回退 ${skin}`, () => {
    test('刷新后首删: 部分组补入按钮出现 + 补入数正确 + 点按钮删除成功(后端 sel==total 放行)', async ({ page }) => {
      requireMode(test, { cmdResult: ['ok'] }); // 「已删除」成功 toast 只在 ok 回执档存在
      await openFreshSeedView(page, skin);
      const g = await pickSeedGroup(page);

      // 选中同组**部分**成员(非全选, 留至少一个未选)—— 真实 Ctrl+click 手势
      await clickRow(page, page.locator(`.torrent-row[data-hash="${g.pick}"]`), { modifiers: ['Control'] });
      expect(await readInst(page, '(vm.selMembers || []).slice()'), '部分成员入选').toContain(g.pick);
      const sel = await readInst(page, 'vm.selMembers.slice()');
      expect(g.hashes.filter((h) => !sel.includes(h)).length, `每组留至少一个未选(gap=${g.gap})`).toBe(g.gap);

      // 右键选中行 → 删除 → 打开删除框
      await withVm(page, 'vm.groups = [];'); // 开框前再钉一次组面缺席(防 2s 轮询回填)
      await clickRow(page, page.locator(`.torrent-row[data-hash="${g.pick}"]`), { button: 'right' });
      await ctxItemById(page, 'delete').click();
      await openDeleteModal(page);

      // 未勾「删除文件」时补入按钮不渲染(canExpand = expanded || (hasPartial && deleteFiles))
      expect(await readInst(page, 'vm.modal.delView.canExpand'), '未勾文件不应出补入按钮').toBe(false);
      await expect(page.locator('.modal-actions .bt.del-more')).toHaveCount(0);

      // 勾选删除文件 → refreshDelView 重算 → 补入按钮出现
      await checkDeleteFiles(page);
      await expect.poll(() => readInst(page, 'vm.modal.delView.canExpand'), {
        message: '种子页组面缺席 + 部分组 + 勾文件 ⇒ 补入按钮应出现', timeout: 3_000,
      }).toBe(true);
      await expect(page.locator('.modal-actions .bt.del-more')).toBeVisible();
      // 补入数 = 选中组未选成员数之和(= gap; 桩两两归组, 本组留 1 个未选)
      expect(await readInst(page, 'vm.modal.delView.gap'), `补入数 = 未选成员数(${g.gap})`).toBe(g.gap);
      expect(await readInst(page, 'vm.delExpandBtnText'), '按钮文案带补入数').toContain(`补入 ${g.gap} 个`);
      await expect(page.locator('.modal-actions .bt.del-more')).toContainText(`补入 ${g.gap} 个`);

      // 点补入按钮 → 补集并入实例字段(提交时并入 hashes)
      await page.locator('.modal-actions .bt.del-more').click();
      expect(await readInst(page, 'vm.modal.delExpanded'), '左钮切到补全态').toBe(true);
      const extra = await readInst(page, '(vm._delExtraHashes || []).slice()');
      expect([...extra].sort(), '补集 = 同组未选成员(去重/排除已选)').toEqual([...g.unselected].sort());
      await expect(page.locator('.modal-actions .bt.danger-solid'), '补全后删除钮解禁').toBeEnabled();

      // 提交 → 后端 sel==total 放行(桩回执 ok), 断言提交哈希含整组成员
      const del = deleteTap(page);
      await page.locator('.modal-actions .bt.danger-solid').click();
      await expect.poll(() => del.hits.n, { message: '删除应发 1 条 bulk 投递', timeout: 8_000 }).toBe(1);
      const posted = JSON.parse(/** @type {string} */ (del.hits.body));
      expect(posted.action, '载荷 action=delete').toBe('delete');
      expect([...posted.hashes].sort(), '提交哈希覆盖整组(sel==total 的前端出口)').toEqual([...g.hashes].sort());
      del.off();
      await expect.poll(async () => {
        const ts = await readInst(page, "(vm.toasts || []).map((t) => t.kind + '|' + t.title)");
        return (ts || []).some((x) => x.startsWith('ok|已删除'));
      }, { message: '后端放行 → 删除成功 toast「已删除」', timeout: 8_000 }).toBe(true);
    });

    /** 同组全选(对照组): 补入按钮不应出现, 与部分组正反互证。 */
    test('种子页刷新: 同组全选时补入按钮不出现(全选反例对照)', async ({ page }) => {
      await openFreshSeedView(page, skin);
      const g = await pickSeedGroup(page);
      expect(g.hashes.length, '组对至少 2 个成员').toBeGreaterThanOrEqual(2);
      // 同组全选: 每个成员 Ctrl+click(两行都在首屏窗口内)
      for (const h of g.hashes) {
        await clickRow(page, page.locator(`.torrent-row[data-hash="${h}"]`), { modifiers: ['Control'] });
      }
      const sel = await readInst(page, 'vm.selMembers.slice()');
      expect(g.hashes.every((h) => sel.includes(h)), '整组成员都已选中').toBe(true);

      await withVm(page, 'vm.groups = [];');
      await clickRow(page, page.locator(`.torrent-row[data-hash="${g.hashes[0]}"]`), { button: 'right' });
      await ctxItemById(page, 'delete').click();
      await openDeleteModal(page);
      await checkDeleteFiles(page);
      // 全选(组键晋升或 sel==total)不触发部分组 ⇒ canExpand=false, 补入按钮不渲染
      await expect.poll(() => readInst(page, 'vm.modal.delView.canExpand'), { timeout: 3_000 }).toBe(false);
      await expect(page.locator('.modal-actions .bt.del-more')).toHaveCount(0);
      expect(await readInst(page, 'vm.modal.delView.gap'), '全选无缺口').toBe(0);
      await page.keyboard.press('Escape');
      await expect(page.locator('.modal')).toHaveCount(0);
    });

    /** 辅种页对照组: 组面权威态下部分组判定仍成立, 补入数与种子页一致。 */
    test('辅种页对照组: 同组部分种子补入按钮出现且数与种子页一致(跨视图一致)', async ({ page }) => {
      await openApp(page, skin); // 默认辅种页, decoratedGroups 权威面在场
      await expect(page.locator('.group-row[data-table="group"]').first()).toBeVisible({ timeout: 30_000 });
      const firstKey = await page.locator('.group-row[data-table="group"]').first().getAttribute('data-key');
      expect(firstKey, '首组行带 data-key').toBeTruthy();
      await page.locator(`.group-row[data-key="${firstKey}"] .g-name`).click({ force: true });
      const members = page.locator('.member-row');
      await expect(members.first()).toBeVisible({ timeout: 10_000 });
      const total = await members.count();
      expect(total, '桩组对 = 2 个成员').toBe(2);

      // 右键其中一个成员行 = 单目标删除(部分组口径: 1/N)。成员行首格 .m-site(@click.stop 走筛选),
      // 右键不触发 click 但 clickRow 落点验证仍要避开 ⇒ point.x 取第二格偏移。
      await clickRow(page, members.first(), { button: 'right', point: { x: 140, y: 0 } });
      await ctxItemById(page, 'delete').click();
      await openDeleteModal(page);
      await checkDeleteFiles(page);
      expect(await readInst(page, 'vm.modal.delView.canExpand'), '辅种页部分组补入按钮应出现').toBe(true);
      // 与种子页一致: 同组留 1 个未选 ⇒ gap=1(种子页 pickSeedGroup 的 gap 也 = 组大小-1)
      expect(await readInst(page, 'vm.modal.delView.gap'), `补入数与种子页一致(总 ${total} 选 1 ⇒ gap 1)`).toBe(total - 1);
      await expect(page.locator('.modal-actions .bt.del-more')).toContainText(`补入 ${total - 1} 个`);
      await page.keyboard.press('Escape');
      await expect(page.locator('.modal')).toHaveCount(0);
    });
  });
}
