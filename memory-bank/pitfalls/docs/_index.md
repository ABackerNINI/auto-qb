# docs — 文档与代码的一致性

> **本文件是生成物, 不要手改** —— 由 `commands run kb.index` 扫描本目录主题文件的三行头元数据生成; 新增 / 改名 / 改摘要后重跑即可, 冲突也只需重跑。
> 库内细路由见 [memory-bank/README.md](../../README.md)。
> **检索纪律**: 先读本索引定位, 再按需打开单个主题文件 —— **不要整读本目录**。
> **摘要**: 文档与代码冲突时的裁决顺序、`🚧` 标注的语义、哪些历史记录不必再查。
> **触发**: 文档漂移, 回写, 冲突裁决, 🚧 标注, 历史记录

## 主题

| 主题 | 一句话 | 触发词 |
|---|---|---|
| [access-url.md](access-url.md) | 启动日志 / README / dev 脚本里指向本程序 WEB UI 的地址**只能**写 `localhost`, 不能写 `127.0.0.1`(2026-09-25 落地, 起因: 两者在浏览器眼里是两个 origin, 且 `127.0.0.1` 那份 localStorage 更容易被浏览器清掉); 而**绑定地址** `config.web.host` 恰恰相反 —— 必须留 `127.0.0.1`, 两件事混在一个变量里写就是本坑的复发形态。 | 启动日志, WEB UI 已启动, 访问地址, 打开浏览器, 127.0.0.1, localhost, origin 隔离, localStorage 被清, 偏好回默认, 改文档里的地址, dev_webui, display_host |
| [anchor-quote.md](anchor-quote.md) | 文档指针写成 `memory-bank/conventions/webui.md`「HTML 文档一律 dark 主题」时, 引号里的串是**目标小节标题的原文**(锚点), 靠 `grep` 字面匹配一步跳到那一节; 做空格精简 / 措辞润色时把它一起压掉, 检索立刻 0 命中, 指针退化成"指向整个文件", 逼人整读 —— 与顶部「禁止整读」纪律正面冲突。 | 精简文档, 压空格, 改指针措辞, 引号里的内容, 小节标题, grep 不到, 锚点, 引文, verbatim |
| [drift.md](drift.md) | 文档与代码冲突时的裁决顺序、`🚧` 标注到底是什么意思、示例配置文件自己也会漂移, 以及哪些历史记录不必再查。 | 文档与代码不符, 看到 🚧 标注, 回写知识库, 想删"已实现"的标注, 示例配置过时, 抄示例当底子, examples/minimal.yml, 新示例 yml, 退役文件引用清理 |
| [html-edit.md](html-edit.md) | 用字符串替换改计划 / 报告 HTML 时容易吃掉 `</p>` 之类闭合标签, 也容易**残留整块旧内容** —— 浏览器与 IDE 预览都**静默容错**, 肉眼看不出。 | 改计划 HTML, 改 issue 报告, 编辑 HTML, 闭合标签, 标签不平衡, 旧块残留, 渲染不对但没报错 |
| [html-endtag-missing-gt.md](html-endtag-missing-gt.md) | HTML 闭合标签缺右尖括号静默吞正文 | 手编生成物 HTML(issue/report)时闭合标签漏 >; 或正文出现未转义 < |
| [md-edit.md](md-edit.md) | 在 Markdown 文档(尤其 `memory-bank/tasks/*.md` / `activeContext/*.md` 的头部元数据块)上做字符串替换时, 把**下一行的字段标签**一起卷进 `old` 会静默删掉它 —— md 没有闭合标签, 删了不报错, 渲染出来只是"少了一个字段"。 | 改任务档案, 改 activeContext 切片, 头部元数据, Status/Updated/Summary 字段, 字符串替换, 替换片段吞掉整行, Markdown 静默丢失 |
| [pack-readme-entry.md](pack-readme-entry.md) | 决策点文档(如 `AGENTS.md`)若把某条流程的"唯一去处"写成**包内 README 的链接**, 执行者只能整读它 —— 分层省下的 token 从另一头漏回来; 指针要写 task id, 细节外置到包内 `references/` 按需读。 | 提交流程要读文档, 包内 README, 整读 README, references, 深读指针, doc 键, 阅读预算, 命令漂移豁免 |
| [write-tool-crlf-char-cap.md](write-tool-crlf-char-cap.md) | Write工具落盘CRLF+read_text归一化: 字符自测口径漂移 | 字符数, 字符口径, doc.caps, cap, read_text, CRLF, Write工具, 行结束符, 归一化, 字节数 |
