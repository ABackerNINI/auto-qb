// @ts-check
/**
 * C++ 后端 e2e 包装器(issue 26-12-30-1039) —— 置 `E2E_BACKEND=cpp` 后直调 Playwright CLI。
 *
 * 与 shard-run.mjs 同一条口径(少一层 npx cmd 包装, 避开 Windows spawnSync stdio/进程树坑):
 *  1. 置 `E2E_BACKEND=cpp` —— playwright.config.mjs 据此切 C++ 白名单(views.spec + cpp-backend.spec +
 *     traffic-fx-panel.spec + traffic-source-switch.spec, 只跑 @fast 或 @cpp 标注子集),
 *     harness.mjs 据此把桩命令换成 scripts/cpp_ui_harness.py;
 *  2. 直接调 `node node_modules/playwright/cli.js test`, 其余参数原样透传;
 *  3. CLI 缺席明确报错(不静默走 npx 自作主张装错包)。
 *
 * 用法:
 *   npm run test:e2e:cpp
 *   node tests/e2e/cpp-run.mjs --headed
 */
import { existsSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const CLI = path.join(ROOT, 'node_modules', 'playwright', 'cli.js');
if (!existsSync(CLI)) {
  console.error(
    `[e2e:cpp] playwright cli 不存在: ${CLI}\n` +
      '  NEXT: 先装依赖(npm i --no-save @playwright/test@1.63.0)'
  );
  process.exit(2);
}

const env = { ...process.env, E2E_BACKEND: 'cpp' };
const args = [CLI, 'test', ...process.argv.slice(2)];
console.log(`[e2e:cpp] E2E_BACKEND=cpp | ${args.slice(2).join(' ') || '(默认 @fast|@cpp 白名单)'}`);
const result = spawnSync(process.execPath, args, { stdio: 'inherit', env, cwd: ROOT });
process.exitCode = result.status ?? 1;
