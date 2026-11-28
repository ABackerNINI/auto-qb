# Write工具落盘CRLF+read_text归一化: 字符自测口径漂移

> 摘要: Write工具落盘CRLF+read_text归一化: 字符自测口径漂移
> 触发: 字符数, 字符口径, doc.caps, cap, read_text, CRLF, Write工具, 行结束符, 归一化, 字节数

## 本篇只回答

AI 写手落盘 CRLF 后, 为什么自测字符数与 doc.caps 机检读数差一个行数, 以及怎么把口径钉回单点。

### AI Write 工具落盘 CRLF, read_text 自测字符数比机检少一个行数

- **触发**: 用 AI 写手工具(整文件 Write)新建/改写 `.md` 后, 用 python `Path.read_text()` 或 `open().read()` 自测字符数报预算; 仓库机检(doc.caps / check_context_caps.py)用 `read_bytes().decode('utf-8')` 现算。2026-11-28 实测: AGENTS.md 整文件替换后自测 4568, 机检读 4654, 差 86 = 行数。
- **判别**: 两个读数之差恰好等于文件行数 → 落盘是 CRLF。`read_text`/`open()` 默认 `newline=None` 做 universal-newline 翻译, `\r\n` 在内存里折成 `\n`, `\r` 从计数里消失; 机检走 bytes 解码不翻译, `\r` 计入。`wc -m` 与二者都可能不一致(locale 口径), 不能当仲裁。
- **处置**: 口径单点 = 机检同款: `len(path.read_bytes().decode('utf-8'))`, 自测一律用它, 别用 `read_text`。仓库 `.md` 惯例是 LF(存量文件 0 CRLF), AI 写手落盘的 CRLF 入库前归一化: `path.write_bytes(data.replace(b'\r\n', b'\n'))`; 归一化后 raw len 与 `read_text` 口径自然重合, 两个数字都不再漂。
- **守阵**: doc.caps 是唯一仲裁(read_bytes 口径); 提交闸门跑 test.quick 时 `tests/unit/test_ascii_symbol_guard.py` 只拦符号不管行尾 —— 行尾靠本条 + 仓库惯例, 暂无独立机检(新增若再踩, 考虑给 check_context_caps 加 CRLF 告警)。
- **复发**: 0 (复踩时在此行追加「+N (日期): 为什么没命中」, 无复发可删本行)
