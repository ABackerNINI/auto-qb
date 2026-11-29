---
name: gitmoji
description: 'Generates commit messages following the gitmoji convention (https://gitmoji.dev) — picks the right emoji for the intent of the change and writes a well-formed message. Use when asked to "write a gitmoji commit", "add an emoji to my commit message", "which gitmoji should I use", "gitmoji this change", or when a project uses gitmoji-style commit messages. Works from a git diff, staged changes, or a plain description of the change. Generates the message only — does not run git commands.'
license: MIT
user-invocable: true
---

# Gitmoji 提交信息

为提交挑 gitmoji 并按本项目口径成文。只产出消息文本,不执行任何 git 命令——消息由调用方写进`.git/COMMIT_MSG_AI.txt`,经`ship.commit`走闸门+提交+推送。提交信息格式单点=AGENTS.md「提交/PR」,本 skill 是挑 emoji 的单点。

## 挑 emoji

从改动意图挑恰好一个:先查下表常见意图,命中不了再查[全集](references/gitmoji-reference.md)(官方 75 个)——更贴切的常在全集里(笔误 ✏️、非紧急小修 🩹、文件搬移 🚚)。全集也没有贴切的,回最接近的泛化意图(✨/🐛/♻️)。

|Emoji|意图|
|---|---|
|✨|新功能|
|🐛|修 bug|
|🚑️|生产紧急热修|
|📝|文档增改|
|♻️|重构(行为不变)|
|✅|测试增改/通过|
|⚡️|性能提升|
|🎨|代码结构/格式|
|🔥|删代码或文件|
|🔒️|安全/隐私修复|
|⬆️|升级依赖|
|🔧|配置文件增改|
|💄|UI/样式文件|
|💥|破坏性变更|
|🚨|修编译/linter 警告|
|🌐|国际化/本地化|
|⏪️|回退改动|

细则:

- 具体压倒泛化:笔误 ✏️ 非 🐛,文件搬移 🚚 非 ♻️,非紧急小修 🩹 非 🐛。
- 安全/隐私问题 🔒️ 压过 🐛;生产紧急才 🚑️,日常 bug 用 🐛。
- 测试:✅ 增改/通过测试;🧪 仅故意失败的测试(如 TDD 红步)。
- 结构/格式 🎨;UI/样式文件才 💄。
- 回退 ⏪️ 概述点明被回退的提交;破坏性变更 💥 正文写明破坏面。
- 一次提交一个 emoji,不叠用;两个意图并重取主导意图,关注点无关建议拆成多笔提交。
- 意图真拿不准(同一改动可读作修复/重构/新功能)先问一句,不猜。
- 📈 只按官方语义(增改埋点/统计类代码)选型;项目语料曾把它用作「阶段增量」——历史提交不动,今后「阶段增量/立项/记录增长」类按官方语义另选,不得再用 📈。

## 消息格式(项目口径)

首行`<gitmoji> <中文一句话概述>`,空行后正文写动机/取舍/影响/实测数字(提交那一刻实测);小改只写首行。

- gitmoji 用 Unicode 字符,不用 `:shortcode:`——消息机检按 Unicode emoji 比对,shortcode 首行直接判红。
- gitmoji 与概述之间恰好一个半角空格(机检会归一,原样写对省一轮修正);正文与首行之间空一行。

## 示例

首行(本项目真实提交):

```
✨ 客户机无本地 docker 引擎时 testbed 自动回落远程宿主机
🔧 机检硬化:SKILL_CAPS 13 件入册锁值 + issue 1931 认领 Done
✅ 补 Web 鉴权分支契约守阵
```

带正文(动机/取舍/影响/实测;B1-b 提交正文节选改写):

```
📝 memory-bank skill 瘦身:11,093→9,993 字符,cap 15000→11500

动机: 每会话开工+收尾整读,加载税 T0,先瘦它。
影响: T0 加载税降 10.1%;cap 下调至瘦后实测+15.3%(取整到百,只紧不松)。
实测: doc.caps PASS 余量 1507;test_memory_bank_docs 47 passed。
```
