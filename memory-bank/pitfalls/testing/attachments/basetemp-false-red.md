# `--basetemp` 换目录导致的 4 条 sidefx 假红(历史)

> 摘要: basetemp 落在 `tempfile.gettempdir()` 之外时, `tmp_path` 内的删除/建链被判越界,
> 4 条 sidefx 用例 + 1 条会话夹具 ERROR —— 看着像真失败, 实为临时目录搬家造成的假红。
> 触发: basetemp, 跑全量假红, sidefx 越界, 临时目录搬家, is_temp_path

**Refs:** memory-bank/pitfalls/testing/tmpdir.md

> 现行口径见主档 [tmpdir.md](../tmpdir.md): 2026-12-04 起 basetemp 由
> `tests/unit/conftest.py::pytest_configure` 登记进 sidefx 临时根集, 任意落点都不再假红。
> 本文件只保留历史症状与复发流水。

## 原文(2026-09-22 ~ 2026-09-23)

### `--basetemp` 换了目录会让 4 条 sidefx 用例**假红**

- **触发**: 想换临时目录跑全量(2026-09-22)。
- **判别**: 换 basetemp 时**必须仍在 `tempfile.gettempdir()`(本机 `H:\Temp`)之下** ——
  `test_sidefx_is_temp_path` 断言 `sidefx.is_temp_path(tmp_path)`,
  挪到 `C:\Users\...\AppData\Local\Temp` 会挂 4 条
  (`is_temp_path` / `policy_allows_known_effects` / `recorder_installed_and_records` /
  `rmtree_dir_fd_entries_not_flagged`)+ 1 条 ERROR, **看着像真失败, 实为临时目录搬家的假红**。
- **处置**: 正确姿势 `uv run pytest tests -q --no-cov --basetemp "H:/Temp/<新目录>"` → 与基线一致。
- **复发**: 2 —— `--basetemp` 落在 TMPDIR **之外**(如 `R:/Temp/auto-qb/pa_bt`)跑全量再次同形假红
  (为什么没命中: 路由到了 [../../testing/run.md](../../../testing/run.md) 却没顺着点开本文件)。
  同日复核: basetemp 落在 `tempfile.gettempdir()` **之内**即不假红
  (`--basetemp=R:/Temp/auto-qb/tests/bt` 实测越界 0 条、守卫全绿)。
