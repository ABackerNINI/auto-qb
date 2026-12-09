# release.step 七步说明

`release.step` 是发版七步一族命令，子命令写在 `--` 之后第一位：
`commands run release.step -- <子命令> <args>`。

本文件承接七步的「何时用」与「注意」原文，与
`.commands/release/scripts/release_step.py` 的 `STEPS` 表逐字同源（改任一步的说明，两处必须同步）。
每步的展开命令与超时只读入口：

    uv run python .commands/release/scripts/release_step.py --list-steps

## suggest

- 何时用：发版轮起点：机器按 gitmoji 决策表算提案（相对最近 v<数字> tag 的 delta）
- 注意：`<args>` 可加 --json / --emit-changelog / --from-ref / --major（major 仅人工拍板放行）；提案≠拍板：agent 可改判但必须留痕（CHANGELOG 注记 + commit body 一句原因）

## bump

- 何时用：拍板定档后执行（agent 追加 patch|minor|major）
- 注意：bump-my-version 配置 commit/tag=false（守阵钉死）；只改文件，提交走 ship.commit 闸门

## build

- 何时用：tag 前或建 Release 页前构建发布件
- 注意：!不要用全量 `uv build`——它是 sdist→wheel 两段式，wheel 从解压 tarball 构建（无 .git），BUILD_ID 静默缺失

## merge

- 何时用：发版提交推上 gitee develop 之后
- 注意：agent 追加远端名：先 gitee（主线）后 github（发版轮必须成功非静默，SKILL 第 5 步 两跑）；分叉即停手要人（拍板 §09-10）；发布分支与工作分支同 commit，hash 溯源不分叉

## ci-gate

- 何时用：release.step -- merge 之后、release.step -- tag 之前（拍板 §09-12）
- 注意：红 -> 停 tag 前，修复后重走（管线可重入）；无鉴权 API 60 req/h 限额；gh CLI 缺席不阻塞

## tag

- 何时用：ci-gate 全绿后（agent 追加 --tag v<major>.<minor>.<patch>）
- 注意：tag 名不带 hash；幂等重入（已存在则校验指向而非重建）；--tag-note-prefix 是项目事实（tag 附注前缀, 计划 26-11-17-0010 S11 批9b 外置）—— 缺了脚本回落通用附注并打 WARN

## page

- 何时用：release.step -- tag 之后（agent 追加 --tag v.. 与 --notes-file <发行说明路径>）
- 注意：gitee token 未配置=降级过渡（WARN 不失败，配好后补建）；github 镜像失败只报告一次
