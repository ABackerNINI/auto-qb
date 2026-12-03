// @ts-check
import { expect, test } from '@playwright/test';
import { baseUrl, SKINS } from './harness.mjs';
import { collectRuntimeErrors, installRuntimeErrorGuard } from './lib/errors.mjs';
import { gestureHold } from './lib/gestures.mjs';

/**
 * 按住 label 的收层时序守阵(计划 26-12-04-0448 S3 / D4 / D9)。
 *
 * 唯一稳定复现过 combobox 收层闪烁的场景 = 对字段 label(for= 转发激活)做**人手长按**:
 * mousedown 的默认动作先把已聚焦的输入框 blur 掉, 40ms 合帧定时器在按住期间(人手 80~150ms)
 * 先收层; 松手后 label 的 click 默认动作把焦点转回输入框 -> 开层方法重开 = 关了又开(闪烁)。
 * 既有 spec 全是合成零延迟 click, 测不出这条竞态; move-dialog-fit 虽有 gestureHold(150),
 * 按的是输入框而不是 label。本 spec 补这一刀:
 *
 *   1. 打开添加种子对话框, 点 #ad-category 开候选面板并等候选/入场过渡就绪;
 *   2. 在面板上装 transitionrun 计数器(只认 .pop-menu.add-pop 本体, 不认候选行的 hover 过渡);
 *   3. 对 label[for="ad-category"] 做 mousedown -> 按住 150ms -> mouseup;
 *   4. 断言按住期间面板仍在、松手后面板仍在、transitionrun 计数为 0、输入框仍聚焦。
 *
 * 红验探针(计划 §04 S3): 必须**同时**撤掉两层才红 —— label 的 @mousedown.prevent(缺则焦点
 * 掉了、40ms 定时器武装)与 _popBlurShouldHold 的 mousedown 分支(缺则按住期定时器不被拦下)。
 * 只撤一层测不出来: 修饰符在时焦点不掉、定时器不武装; 守卫在时按住期收层被拦。
 */

for (const skin of SKINS) {
  test.describe(`按住 label 收层时序 ${skin}`, () => {
    installRuntimeErrorGuard(test);

    test(`label 按住 150ms 面板不闪 @fast (${skin})`, async ({ page }) => {
      collectRuntimeErrors(page);

      await page.goto(`${baseUrl()}/${skin}/`, { waitUntil: 'domcontentloaded' });
      await expect(page.locator('#app')).not.toHaveAttribute('v-cloak', { timeout: 15_000 });
      await expect(page.locator('.group-row').first()).toBeVisible({ timeout: 30_000 });

      // 顶栏「添加种子」入口(仅 groups 页) -> 开窗
      await page.click('button.add-btn');
      const catInput = page.locator('#ad-category');
      await expect(catInput).toBeVisible({ timeout: 5_000 });

      // 点输入框开候选面板(loadAddOptions 异步拉取, 等候选落袋)
      const catPop = page.locator('.add-dialog-field:has(#ad-category) .pop-menu.add-pop');
      await catInput.click();
      await expect(catPop.locator('.pop-item').first()).toBeVisible({ timeout: 10_000 });

      // 等入场过渡跑完再装计数器, 否则会把开层那一次的 transitionrun 记进去
      await catPop.evaluate((el) => Promise.all(
        el.getAnimations().map((a) => a.finished.catch(() => {})),
      ));

      // transitionrun 计数器: 只认面板本体(排除候选行 hover 等子元素过渡);
      // 面板被关掉重建时新节点也照记, 故监听挂在 document 而非某个节点。
      await page.evaluate(() => {
        (/** @type {any} */ (window)).__comboTransitionRuns = 0;
        document.addEventListener('transitionrun', (e) => {
          const t = e.target;
          if (!t || !t.matches || !t.matches('.pop-menu.add-pop')) return;
          const field = t.closest('.add-dialog-field');
          if (field && field.querySelector('#ad-category')) (/** @type {any} */ (window)).__comboTransitionRuns += 1;
        }, true);
      });

      // 对 label 做真人长按: 按下 -> 按住 150ms -> 抬起(合成零延迟 click 测不出按压时序竞态)
      const label = page.locator('label[for="ad-category"]');
      const box = await label.boundingBox();
      if (!box) throw new Error('label[for="ad-category"] 没有 boundingBox');
      const cx = Math.round(box.x + box.width / 2);
      const cy = Math.round(box.y + box.height / 2);
      await page.mouse.move(cx, cy);
      await page.mouse.down();
      await gestureHold(150);

      // 按住期间: 面板仍在(离散态 aria-expanded 不受离场过渡影响)、输入框仍聚焦
      await expect(catPop, '按住 label 期间面板不得收起(按住期收层 -> 松手重开 = 闪烁)').toBeVisible();
      await expect(catInput, '按住 label 期间面板状态必须仍为展开(aria-expanded=true)').toHaveAttribute('aria-expanded', 'true');
      await expect(catInput, '按住 label 期间输入框不得失焦(@mousedown.prevent 应拦住默认 blur)').toBeFocused();

      await page.mouse.up();

      // 松手后: 面板仍在、输入框仍聚焦(label 转发 click 应维持开层)
      await expect(catPop, '松手后面板不得收起(label 转发 click 应维持开层)').toBeVisible();
      await expect(catInput, '松手后输入框应仍聚焦').toBeFocused();

      // 全程不得有面板本体的过渡 = 没有"关了又开"
      const runs = await page.evaluate('window.__comboTransitionRuns || 0');
      expect(runs, '按住 label 全程面板本体的 transitionrun 计数必须为 0(非 0 = 面板关/开过)').toBe(0);
    });
  });
}
