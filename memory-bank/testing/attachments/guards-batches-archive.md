# 守阵清单 — 批次守阵外迁存档

> 摘要: `testing/guards.md` 的批次守阵表格 (主循环/后端/S2-S6 批次/仿真语料/提交流水线包/流量聚合封口/种子状态 A 系) 原样外迁 —— 主档 24,174 撞 `evergreen` cap 20,000, 按「触顶外迁到 ≤ 50%」处置; 主档各节原位留一行指针, 知识库结构/前端/通用纪律 等节保持(知识库结构表已在主档改为 tests 指针)。; 2026-12-06 再增 taskqueue dry_run / flaky 治理 / mypy allowlist / infra AST / xdist 隔离五专题(见文末)。
> 触发: 守阵清单外迁, 主循环守阵, 后端守阵, S2 S3 S4 S5 S6 批次, 仿真语料守阵, 提交流水线包守阵, 流量聚合封口守阵, 种子状态 A 系守阵, taskqueue dry_run, mypy allowlist, infra import discipline, xdist pid

> 本文件是**外迁存档**: 主档该段原文, **一字未改**搬来 (仅相对链接整体上移一层 —— 本文件在 `testing/attachments/`)。
> 本目录在 `EXCLUDED_DIRS`, 不计 cap; 主档原位留指针。

## 主循环 / WEB 解耦 / 命令链路

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_qbmanager_source_has_no_web_state_fields` | `qbmanager.py` 不得再出现 19 个表现层字段名 | 注入 `self._group_view = []` |
| `test_web_state_alias_proxies_to_runtime` | 兼容代理**只转发不存值**(读写同一对象) | 改成赋值进实例字典 |
| `test_drain_web_commands_bumps_write_seq` | 写命令后 `_web_write_seq` 自增; **自投递命令不得自增** | 把自增挪走 |
| `test_drain_bumps_write_seq_before_writing_receipt` | 回执必须先失效缓存再宣布成功 | 换回旧顺序(报 "实际 0 vs 期望 1") |
| `test_new_client_sets_request_timeout` | 客户端必须带请求超时 | 去掉 timeout |
| `test_run_loop_layered_cadence` | 同步线按 `sync_interval` / 任务线按 `main_tick`, 两线次数不等 | 合成单拍 |
| `test_wake_drains_commands_without_extra_ticks` | 命令唤醒只走命令线, tick 次数不增加 | 让唤醒跑整轮 tick |
| `test_drain_web_commands_reports_resync_needed` | 只有**改种子状态**的命令置 `changed` | 放宽判据 |
| `test_command_batch_triggers_single_resync` | 一批命令后只补**一次**完整刷新 | 每条命令都补 |
| `test_api_enqueue_wakes_main_loop` | 投递用户命令唤醒主循环 + **自投递命令须登记**防自激 | 去掉登记 |
| `test_run_loop_throttles_without_stop_event` / `test_run_loop_managed_never_sleeps` | 节流按**真实经过时间**判定(非 mocked sleep) | 换成 `time.sleep(main_tick)` |

## 后端高风险动作 / 状态持久化

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_checking_skip_backup_precedes_delete_and_cleared_on_success` | .torrent 备份**先于** `torrents_delete` 落盘, 成功后清理 | 只在流程末尾断言即失效; 在客户端 `torrents_delete` 里快照 |
| `test_checking_skip_delete_unconfirmed_clears_backup` | 删除未生效也清备份(不留孤儿) | 只在成功分支清 |
| `test_checking_skip_backup_failure_aborts_before_delete` | 备份写不进 ⇒ **不删除** | 改成先删后备份 |
| `test_checking.py::make_mgr` | 未指定 `state_file` 时**自动发临时 state 文件**(否则写到 CWD=仓库根) | 留空 |
| `test_load_state_corrupt_falls_back_to_bak` | 主文件损坏 ⇒ 回退 `.bak` **并自愈写回主文件** | 打回旧实现 |
| `test_load_state_corrupt_without_backup_warns` | 备份也不可用 ⇒ 仍空状态但留两条 WARNING | 静默清空 |
| `test_load_state_missing_file_is_silent` | **首启不告警**(反向钉住"损坏 vs 首启"分开处置) | 把首启也告警 |
| `test_load_state_recovered_writeback_failure_is_nonfatal` | 自愈写回失败**只告警不抛** | 让异常外抛 |
| `test_cleanup_orphan_tmp_removes_only_state_leftovers` | 只删 `<state_file>.<随机>.tmp`; **`.bak` 是关键反例**; 二次调用幂等 | 放宽成"同目录所有 .tmp" |
| `test_cleanup_orphan_tmp_missing_dir_is_nonfatal` / `..._delete_failure_is_nonfatal` | 列不出目录 / 一个删不掉都只告警 | — |
| `test_cleanup_orphan_tmp_is_wired_after_lock` | **接线守阵**: 挂在 `self._lock.acquire()` **之后**且落在 `if not no_lock` 内 | 挪到持锁之前 |
| `test_utils.py::test_atomic_write_*` | 原子写三态 + `keep_backup` 路径按 `utils.BACKUP_SUFFIX` | — |
| `test_utils.py::test_atomic_write_rejects_empty_path` | 空路径必须 `raise`(否则往仓库外丢 `.tmp`) | 去掉校验 |
| `test_no_o_trunc_write.py::test_src_has_no_o_trunc_write` | src 下 .py **非注释 token 零 O_TRUNC**(NAME 拦 `os.O_TRUNC`, STRING 拦 `getattr(os, "O_TRUNC")` 绕行; 注释豁免) —— token/凭据写入只走 `utils.atomic_write` 唯一单点, 确需直写走 `_WHITELIST` 注明理由 | src 下放探针 `.py` 写 `os.O_TRUNC` 即红, 删探针回绿 |
| `test_grouping.py::test_group_key_of_is_single_source_of_truth` | 归组 key 纯函数 == 真实 mixin 输出 | 内联公式分叉 |

## S2 健壮性批次守阵 (26-10-06-0028 ×6, 红验 26-10-06 @工作区)

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_qbmanager.py::test_refresh_suppress_window_exception_closes_window_in_finally` (A-01) | suppress 窗内异常上抛后 live 旗标不残留(try/finally 关窗), 下一成功轮 full_round 相位照常广播不被吞(边沿驱动事件不可重放) | 还原 qbmanager 关窗点为裸 `set_suppressed(False)` |
| `test_hr_store.py::test_non_utf8_file_is_quarantined_and_recovered_from_backup` + `..._never_raise_on_unlocked_read_and_backup` (B2-01) | 非 UTF-8 字节(GBK 重存)归「坏文件」recoverable 类走 quarantine → .bak 自愈链; 无锁只读/备份路径「读坏不抛」如实带回错误(status.py 契约对 encoding 类成立) | `except (OSError, UnicodeDecodeError)` 还原为 `except OSError` |
| `test_traffic_sample.py::test_agg_trim_engages_for_runtime_created_series` (C-01) | 运行期新建系列(不经 _recover_series)earliest_hour 随 hour 行入账初始化/min 更新, 满窗后裁剪生效(agg.dat hour 行有界, v3 §04.5 契约落地) | 删掉 `_agg_ingest_hour` 里的 earliest_hour 维护 |
| `test_config.py::test_validate_checking_action_spec` (D-02, 扩展既有用例) | checking 动作子段(with_reference/without_reference)键面 fail-fast: enabeld/autostart 拼错报未知键, enabled 非布尔报错, 全键面合法不报 | 还原 `_validate_checking_action_spec` 为只查 mode |
| `test_notify.py::test_notify_icon_ico_points_to_real_file` (H-02) | ICON_ICO 两级 dirname 指向真实存在的 icon.ico(与 tray/app.py 同口径), AUMID IconUri 不再恒写不存在路径 | 还原为一级 dirname |
| `test_utils.py::test_convert_bool_in_dict_list_branch_keeps_decimal_strings` (H-03) | convert_bool_in_dict 列表分支与字典分支同口径: 列表内纯数字串保持原样不 True 化(导出模板回填类型不漂移) | 还原列表分支为无条件递归 |

## S3 竞态/回执批次守阵 (26-10-06-0028 ×4, 红验 26-10-06 @工作区)

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_webui_static_dom_page.py::test_web_store_iteration_snapshot_race_guard` (E-01) | Web 读侧迭代面(search_torrents / _build_* 系 / mark_local_present)取快照引用(tuple/list)后再遍历 —— 写线程高频原地增删 by_hash/groups/cross_group_conflict_warned 期间零 "dictionary changed size during iteration"(读侧快照对偶「主循环唯一写线程」, 口径同 build_search_index 原子交换) | 还原 views.py/hr.py/fs.py 的 tuple() 快照包装(实测 4s 内必抛 RuntimeError) |
| `test_webui_static_dom_panel.py::test_modal_identity_stamp_landing_guard` (F1-01) | 模态身份戳落袋守卫单点: ui_feedback._openModal 每框发自增 `mid` + `_modalIsCurrent`(visible+mid 双比对)单点 + drawer._skipPrecheck 落袋守卫 = seq 代际 + 身份戳且先于任何 this.modal 写 —— 取消跳检框后开无关 modal(seq 不递增)只有身份戳拦得住迟到回执 | 还原 drawer.js/ui_feedback.js 身份戳四处(实测红在「_openModal 未随框发 mid」) |
| `test_web_longtail.py::test_reannounce_group_empty_snapshot_error_receipt` (E-03) | _cmd_reannounce_group 空组(成员执行时刻全不在快照)显式 error 回执、不发指令不登记跟踪 —— 对齐单发 reannounce_torrent 回执口径, 前端 waitCmd 不再挂 40s 超时 | 还原 commands.py else 分支(实测红在 KeyError: 'r-gone', 即无回执) |
| `test_webui_static_dom_page.py::test_frontend_dir_browse_and_search_stale_guard` (F2-03) | 请求代际守卫与 drawer._drawerStale 同式收口: loadDir 发请求即记 `_dirReqPath` 戳(落袋/报错/finally 三处比对, 过期请求不动 loading 态) + doSearch 落袋/报错前比对当前 searchQuery 词 —— 慢响应不覆盖新状态 | 还原 add_torrent.js/view.js 守卫(实测红在「loadDir 未记 path 戳」) |

## S4 死代码/杂项批次守阵 (26-10-06-0028 chore ×4, 红验 26-10-06 @工作区)

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_hr_service.py::test_store_prebuilt_per_site_confs` (B1-01) | HrRefreshService 站点存储构造期预建(site_confs 全键) —— 取数线程 × Web 线程并发首访拿到同一实例, 「每站点一把锁/单实例」契约不再依赖首访时序; conf 外点名仍走 store() 惰性分支兜底(CLI --hr-confirm-empty 手输) | 还原 `self._stores: Dict = {}` 惰性建(实测红在「构造期 _stores 非空」) |
| `test_config_writer.py::test_backup_atomic_write_no_partial_bak` (D-03) | writer._backup 保存前备份经 `utils.atomic_write`(与 backup_versioned 统一): 内容写到一半抛异常的干净路径上零半截 .bak, 已存在旧备份不被截断 —— 恢复资产完整性 | 还原 `_backup` 的 `open(backup_path, "w")` 直写(实测红在「备份未经 atomic_write」) |
| `test_qbmanager.py::test_export_torrents_info` (A-02) | export_torrents_info 编码恒 `utf-8` —— GBK 外字符种子名(语料 U+20000)如实落盘不崩(Windows 默认 cp936 会 UnicodeEncodeError 中途崩); **静态钉**(inspect.getsource 断言 encoding="utf-8") + 行为面双保险 | 还原 `open(path, "w")` 无编码(实测红在静态断言 —— 本机默认编码恰为 utf-8, 行为面红验不可达, 与 O_TRUNC 守阵同判) |
| `test_web_longtail.py::test_api_speed_mode_reads_client_with_alt_fields` (E-02) | /api/speed/mode 三读成败口径对齐: 任一失败(含首读成功后续读抛的**部分成功组合**)整组回 None + DEBUG 一行异常摘要 —— 前端浮层不出「一半真一半未知」, 排障有日志 | 还原 `except Exception: pass`(实测红在「部分成功 current 有值」) |

## S5 refactor/语义批次守阵 (26-10-06-0028 ×6, 红验 26-10-06 @工作区)

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_module_host.py::test_exec_history_prune_bounded_and_active_kept` (A-03) | exec_history 键面有界: 超保留期(30 天)日期淘汰 + 超存量上限(2000)淘汰最旧**非当日**记录; 当日活跃键(同日窗口 daily/hourly 去重依据)即便 ts 最旧也不被误清 | 还原 record_execution 无 _prune_exec_history(键面只增不减) |
| `test_speed_curve.py::test_curve_state_day_keys_pruned` (A-03) | speed_limit_curve 日键保 7 天: 写入时顺带淘汰保留期外旧日键(调试快照无正确性消费方), 保留期内与当日键不受影响 | 还原 _record_curve_state 直写不淘汰 |
| `test_actions.py::test_pause_resume_no_same_tick_writeback` (A-04, !26-10-13-0540 S1 反转) | **契约已翻面**: QbApi pause/resume **不再**写后同步 store 快照(state 只由 qB 同步驱动, 源无关语义) —— 同 tick 读到**旧值**(不新鲜), 且动作后快照逐字不变 | 还原 `_sync_paused_state` 合成回写(实测红在「同 tick state 已被写成 pausedDL」) |
| `test_qbmanager.py::test_a07_connect_non_api_error_transition_throttled` (A-07) | 非 API 类连接异常(凭据错 LoginError)与连接类同用 _last_conn_ok 转换节流: 失败态重复 connect 不重复 ERROR; 恢复后再失败重新报一次 | 还原 except Exception 无条件 logger.error |
| `test_qbmanager.py::test_a07_managed_first_connect_retry_warns_once` (A-07) | 托管模式首连重试循环的 WARNING 只说明白一次, 停止信号仍即时响应(不抛 QbConnectError 干净返回) | 还原逐拍 logger.warning |
| `test_hr_resolve.py::test_tie_*` 六条 (B2-02, P-04) | judge_record 双 hash 平局合并兑现 docstring: 同为放行取依据更强者(D 免罪>B>缺席), 同为管束取剩余时间更少(None 未知视为无穷大), 两态同为 SAFE 无判定翻转, 无证据平局保先到; C 终态未达标(failed 展示)恒保留不被洗成可删 | 还原 `_rank(res) > _rank(best)` 严格大于(平局恒取先到, 实测红在 D 免罪被缺席式放行压住) |
| `test_traffic_store.py::test_v4_bad_line_ratio_warning_once_throttled` (C-04, P-05) | 坏行占比超阈(>=2 行且 >5%, v2 口径; 撕裂尾豁免)读侧 WARNING 恰一次(按文件节流); 正常文件零告警 —— 真实损坏不再静默丢行 | 还原 read_day 不调 _warn_bad_lines |
| `test_web_seed_center.py` SEED_ITEM 契约测试(E-04, P-06) | /api/state 平铺 SEED_ITEM 载荷**不含** magnet_uri(按需取详情契约, 坑档 contract-api 正向口径); 磁力复制走 /api/torrents/{hash} 详情端点(该端点 to_dict 全字段含 magnet_uri) | 还原 _seed_view 的 `"magnet_uri": r.magnet_uri` 行 |

## S6 P3 小修批次守阵 (26-10-06-0028 ×3, 红验 26-10-06 @工作区)

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_hr_parse.py::test_parse_size_unknown_unit_returns_none` (B2-04) | parse_size 单元表外字母缩写("2.5T" / "800M" / "12 Bytes" / "3 ZB")返回 None —— 不再 `.get(unit, 1)` 当 1 字节静默算错(与 parse_duration「认不出不猜」同款) | 还原 `.get(m.group(2).upper(), 1)` 默认兜底(实测红在 2.5T 算成 2 字节) |
| `test_conditions.py::test_freespace_os_error` (G-03, P-07) | FreespaceCondition disk_usage 抛 OSError → ExprError("磁盘不可用"), 绝不降级成假值(与映射 miss / expr 形式 freespace() 同口径; 磁盘故障时规则显式停不静默失活) | 还原 `except OSError: return False`(实测红在 DID NOT RAISE) |
| `test_expr_eval.py::test_torrent_count_no_full_copy` (G-06) | sys.torrent_count 无谓词直接 len(by_hash) O(1), 不做每求值全库浅拷贝(by_hash 换 values() 即炸的哨兵 dict) | 还原 `list(by_hash.values())` 先拷贝再 len(实测红在哨兵 AssertionError) |

## 仿真 / 语料 / 平台语义

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_sim_is_within_host_semantics` | B2 逃逸判定在**宿主语义**下成立(win32 与 linux 各真跑一次) | — |
| `test_sim_is_within_linux_equivalent` | 把 `os` 换成 `posixpath` ⇒ 本机复现 Linux 语义 | — |
| `test_sim_is_within_red_on_fold_without_sep` | **红验**: 只换折叠不换分隔符 ⇒ 真子路径被误拒 | 换 `ntpath.normcase` |
| `test_safe_delete_rejects_path_outside_fs_root` | B2 拒绝时**文件没被真删** + **记进 `violations`** | `is_within` 恒 True |
| `test_safe_delete_rejects_bulk_over_declared` | B3 数量上限, **钉两侧**(超 declared×2 要拒、恰好 2 倍不拒) | 阈值改 `*99` |
| `test_delete_group_files_removes_them_from_disk` | D4 删组文件, ❗必须走**合成档** + 显式断言 `before > 0` | 改成"假装删了" |
| `test_fsmock_case_folding_does_not_follow_platform` | 归一**不得跟随平台**(运行时把模块的 `os` 换成 `posixpath`) | 还原 `os.path.normcase` |
| `test_fsmock_long_path_prefix_and_case` | 长路径前缀 + 大小写折叠(语料语料取自 NTFS) | — |
| `CORPUS.group_exact` + `group_exact_diff` 三道红验 | 语料真值分组 == auto-qb 实际分组(**成员串组 / 一组拆两组 / 真值组没被分出** 都要红) | 只比组数会放过串组 |
| `CORPUS.maindata_lag_modeled` | 两个滞后都为 0 时判据必须转红 | issue 26-09-20-2145 的验收凭据 |
| `test_write_corpus_end_to_end_minimal` (test_qb_capture.py) | **write_corpus 落盘全链**(T0 ⊕ 增量 ⊕ closure 最小 capture, sanitize_all → write_corpus): 落盘成功不 NameError; meta.sanitize_map.known_tags 经 `san._revs["tag"]` 伪名反查命中 auto-qb 自有标签(MISSING/zSkipChecked)、站点标签不入; 流内标签已伪名化; group_conservation 绿(H-01, issue 26-10-06-0027) | 还原 `_sanitize_mapping` 旧体(引用未定义 `seen`) ⇒ write_corpus 必 NameError、整场语料不落盘 |
| `CORPUS.fs_mock_coverage` | FS mock 的入口覆盖(把探测换成 pathlib 必须红) | 换 `pathlib` |
| `tests/test_sidefx.py`(10 项策略单测) | 记账 / 放行清单判定 + **临时目录判定必须剥 `\\?\` 前缀** | — |
| `test_notify_real_send_blocked_under_pytest` | 测试期不发真实系统通知 | 去掉会话夹具 |
| `test_config_schema.py`(20 项) | UI 元数据 vs 配置键 / 插件**一致** | 加配置键不改 `schema.py` |
| `test_impact.py` | 分级表直测(未列出默认 L2) | 加配置项不补表 |

## src 结构卫生(全 src 静态扫描)

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_no_ghost_pkg_dirs.py::test_src_has_no_ghost_pkg_dirs` | src 下不存在「只剩 `__pycache__` 而无任何 `.py`」的幽灵包目录 —— 历史退役源码的空壳会误导「包还在」的排障判断(issue 26-10-01-1946) | 在 src 下建一个只含 `__pycache__` 的目录 |

## 规则表达式内核 (test_expr_eval.py)

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_cross_container_list_equality` | `==`/`!=` 对 LIST 两侧做**容器形态归一化**(转 set 再比): `tor.tags`(frozenset)/`tracker.groups`(list)对列表字面量(tuple)精确匹配不再恒错(修复前 == 恒 False / != 恒 True, issue 26-10-06-0027); 标量比较不受归一化影响 | 还原 eval.py `_EQ` 的直接 `left == right`(P-01 拍板 = 求值侧归一化, 不做编译期拒绝) |

## 配置键面 / loader 消费 (test_config_key_surface.py)

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_loader_probe_table_covers_named_leaf_surface` | loader 消费探针表恰好覆盖键面命名叶键(扣动态段与 `_LOADER_PROBE_EXCLUDED` 豁免) —— 新增配置键不配「YAML 显式值」探针当场红, 键在面上但 loader 漏读(D-01 形态, issue 26-10-06-0027)被结构性堵住 | 删表里任一键条目 |
| `test_named_leaf_keys_round_trip_through_load_config` | 每个命名叶键的 YAML 显式值(≠字段默认, 空转自断言)经 load_config 真链路回读 == 期望解析值; 还原 D-01 缺陷实测红在 `grouping.cross_group_conflict_check: 期望 True, 实得 False` | 还原 loaders.py 漏读 fix |

## 提交流水线包 (`.commands/my-commit-flow`, 走 `commands run test.pkg`)

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_pipeline.py::PackageRefreshTest` | 包内模块热刷新: 源码变才 `importlib.reload`(保身份) / 源码没变**零动作**(不冲替身) / 摘要取不到则跳过 | 去掉摘要门控(改成"有摘要就重载") ⇒ `test_unchanged_source_never_touches_module` FAIL(替身 `VALUE 999` 被冲回 `1`) |
| `test_commit.py::test_push_path_refreshes_package_modules` + `test_no_push_never_refreshes` | 推送步前刷新本包模块, 顺序 = 同步 → 刷新 → 推送; `--no-push` 不刷新 | 注掉 `commit.py` 的 `refresh_package_modules()` ⇒ 顺序实收 `['sync','push']`, 缺 `refresh` |
| `test_pipeline.py::ReloadConfigTest` | 自我改写后重取配置: 交出**磁盘现版本** / 读不到即停 / 新配置有 STOP 级问题即停(不拿旧规则硬跑) | 去掉 STOP 复检(改成无条件交出 fresh) ⇒ `test_broken_new_config_reports_problem` FAIL |
| `test_commit.py::test_post_rebase_rerun_uses_reloaded_config` | 合流后闸门复跑用**重取的新配置**, 不是进程启动那份 —— 配置迁移窗口里的静默失效(闸门照跑、规则不对) | 把 `reload_config(cfg)` 换成 `cfg, None` ⇒ FAIL(第二轮闸门名仍是"旧闸门") |
| `test_commit.py::test_post_rebase_unchanged_config_stays_silent` | 配置没变 → 不留步骤行(没发生的不报) | — |
| `test_commit.py::test_post_rebase_broken_new_config_blocks_push` | 合流后新配置有 STOP 级问题 → 不拿旧规则硬跑, 按「推送未完成」停下(提交已落稳, 退出码 0) | 同上一格的红验①(该条一并 FAIL: `不该走到推送`) |
| `test_sync.py::test_reload_cfg_honours_disk_and_policy` | `sync._reload_cfg`: 交出磁盘现版本 / 读不到 / 有 STOP 级问题 / 新配置关掉 `auto_resolve_generated` → 放弃自动化解 | 去掉"关掉开关"那一档 ⇒ FAIL |
| `test_sync.py::test_behind_overlap_new_config_disables_autoresolve` | 快进合流后配置关掉自动化解 → 放弃并回滚(不拿旧政策丢本地内容) | 快进路径不重取(`fresh = cfg`) ⇒ FAIL |
| `test_sync.py::test_behind_overlap_new_regen_cmd_is_used` | 合流后配置换了重跑命令 → 重跑用**新**生成器(内容来自新生成器, 不是旧生成器自证自过) | 同上红验① ⇒ FAIL(内容停在旧生成器的 `generated:gen/a.md`) |
| `test_sync.py::test_diverged_conflict_new_config_narrowing_rolls_back` | 分叉: 新白名单不含冲突路径 → 放弃自动化解并回滚(新政策下这不算生成物冲突) | 分叉路径两处不重取 ⇒ FAIL(拿旧白名单把它"化解"掉了) |

> 同族根因 = **本包脚本住在被它自己操作的仓库里**, 进程启动时的快照在内部同步 rebase 之后过期。
> 两半: 模块缓存 → [../pitfalls/git/self-rewrite-imports.md](../../pitfalls/git/self-rewrite-imports.md);
> 配置快照 → [../pitfalls/git/self-rewrite-config.md](../../pitfalls/git/self-rewrite-config.md)。

## 流量聚合封口批次守阵 (26-10-13, 红验 26-10-13 @工作区)

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_traffic_store.py::test_v4_hour_agg_subsecond_coverage_floors_cov_to_one` | 小时行 cov_s 下限 1(行存在即有覆盖): `(0, 0.5]` 亚秒桶不再折 0 —— day/month 封口的 v4_rollup_agg 恒有 Σcov_s > 0 可上卷; 零覆盖仍 fail-fast; avg 仍按 float cov 加权 | 还原 `cov_s=int(round(cov))`(实测红在 `assert 0 == 1`) |
| `test_traffic_sample.py::test_agg_flush_subsecond_hour_rolls_up_without_raise` | 亚秒残余小时桶跨本地日封口时 hour + day 两行照常落盘(cov_s = 1) | 同上(实测红在 `ValueError: 逐级聚合无有效覆盖` —— 即真机报错原文) |
| `test_traffic_store.py::test_v4_merge_agg_same_epoch_reseal_keeps_coverage` | 同 epoch 重封合流: cov = 两段之和(非取残余) / avg 按 cov 加权 / totals 取后封行 / 桶宽截断 / 异 kind-epoch fail-fast | 让 `v4_merge_agg` 直接 `return row`(实测红在 `assert 1762 == 1838 + 1762`) |
| `test_traffic_sample.py::test_agg_reseal_merges_late_credit_keeps_full_coverage` | 已封小时被迟到补记重建再封时, 落批末行 = 合流行(cov 回到整小时), day 累计器同持合流行 —— 替换语义会让读侧末行只留残余 | 同上 + `_agg_merge_prev` 改 `return row`(实测红在 `assert 1762 == 3600`) |
| `test_traffic_sample.py::test_agg_flush_all_isolates_series_error_and_resets` | 逐系列隔离: 单系列封口抛错只告警该系列(节流一次)+ 重置其累计器, 其余系列照常落盘 | 去掉 `_agg_flush_all` 的 try/except(实测红在注入的 `ValueError` 直接上抛) |

## 种子状态 A 系批次守阵 (26-10-13-0540 S1 值层 / S2 deferral / S3 收尾, 红验 26-10-13 @工作区)

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_sync.py::test_own_writes_evicted_on_state_sync` | 自有写登记在「同步应用到该 hash 新 state」时逐出; 状态未变**不**逐出(保守) | 去掉 `_apply` 的 `if "state" in changed` 分支里的 `own_writes.pop` ⇒ 断言红 |
| `test_sync.py::test_own_writes_ttl_bounded` (D2) | 下限保证: `own_writes` 永不逐出时由 TTL 兜底丢弃(判据恢复 False) —— 不依赖「qB 缓存一定会前进」 | 去掉 `own_write_pending` 里的 `_evict_expired_own_writes()` ⇒ 超期判据恒真即红 |
| `test_sync.py::test_own_writes_group_judgement` | deferral 判据含**组维度**: 同组任一成员在 `own_writes` 即让位(组级闸门 G6/决策链 1 读组状态) | 去掉 `own_write_pending` 的组分支 ⇒ `HC` 断言红 |
| `test_sync.py::test_own_writes_not_persisted` (S2 静态) | `own_writes` 纯内存、不落盘(state.json 顶层无相关键) | 把 `own_writes` 绑进 `state.data` ⇒ 断言红 |
| `test_taskqueue.py::test_run_due_defer_gate_defers_then_resumes` (D-1 机制) | `run_due(defer_gate=...)` 命中者本轮不执行、以 `next_run=now` 重入堆下一轮再判; 放行后执行(有界) | 去掉 `run_due` 的 defer_gate 分支 ⇒ 首次即执行, 断言红 |
| `test_qbmanager.py::test_own_write_defer_gate_targets_group_members` (D-1 判据) | 队列级闸门: 目标 hash 或其组任一成员 ∈ `own_writes` 才让位; 无 hash 全局任务不拦 | 去掉组维度 ⇒ `HC` 断言红 |
| `test_ops.py::test_skip_check_deferred_on_own_write` (D-2) | 跳检执行路径: 目标或其组刚被自有停/起(快照未回流) ⇒ 让位, 零副作用(WEB 路径不经 task 线, 靠此拦) | 去掉 `skip_check` 入口的 `own_write_pending` 闸门 ⇒ 走完四阶段, `calls == []` 红 |
| `test_checking.py::test_checking_action_deferred_on_own_write` (D-3) | 决策链入口让位: 目标或其组刚被自有停/起 ⇒ 本轮不出决策(用 skip 非 pending, 避免丢任务) | 去掉 `CheckAction.execute` 入口的 `own_write_pending` 闸门 ⇒ 直接提交 recheck 红 |
| `test_sync.py::test_no_synthetic_state_write_site` (S1 静态) | 全库无合成 state 写点: 剥注释扫描 `qbapi.py`/`store.py` —— ① `update_torrent_fields` 调用块内无 `state=` ② 无 `.state=` 直接赋值 ③ 无 `setattr(..., "state", ...)` | 还原任一一处合成回写 ⇒ ①或②红 |
| `test_sync.py::test_value_layer_truth_only_via_sync` (V1 值层) | 停/起动作后快照 state **逐字不变**; 下一轮同步后 == 替身真值(含 `checkingUP` 等非四值枚举) | 残留合成写回 ⇒ 「逐字不变」红 |
| `test_sync.py::test_state_domain_not_flattened` (V2 值域) | 值域未被压平: 快照可持有 `queued*/forced*/checking*/moving/missingFiles` 且 state_enum 可解析(非 UNKNOWN) | 注入四值压平逻辑 ⇒ 断言红 |
| `test_grouping.py::test_own_stop_triggers_scan_on_next_sync` (E1 发射) | 自有停种经**下一轮同步回流**触发转移扫描(源无关, 与外暂停对称), 且不重复触发 | 屏蔽发射(谓词加「非自有」过滤) ⇒ 触发轮无 stop 即红 |
| `test_grouping.py::test_pause_via_qb_webui_and_autoqb_webui_agree` (E2 一致性) | qB 自身 WebUI 暂停 与 auto-qb WebUI 暂停 行为**逐字一致**(都触发缺文件扫描) | 两条路径结果不同 ⇒ 断言红 |
| `test_ops.py::test_g6_stale_snapshot_window_recovered_by_deferral` (D1 G6 端到端) | 三段式: ①陈旧快照下 G6 放行(**窗口存在**) ②`own_writes` 登记 ⇒ 跳检让位、零副作用 ③回流后 G6 恢复拦截(证明 deferral 是「推迟到新鲜时」而非「放弃保护」) | 去掉 `skip_check` 入口 deferral 闸门 ⇒ ②不再让位(且 G6 因陈旧放行) 红 |
| `test_actions.py::test_start_stop_idempotent_within_same_tick` (I1 幂等, A2) | 同 tick 二次 stop/start 被 `own_writes` **意图标记**拦下, 且**不写任何假 state 值**(快照逐字不变) | 用假值实现幂等(如回写 `pausedUP`) ⇒ 「逐字不变」红; 去掉幂等门 ⇒ 第二次不 skip 红 |

> A 系两批的语义主线见 [../plans/26-10-13-0540-plan-seed-state-writeback-removal-local-deferral.html](../../plans/26-10-13-0540-plan-seed-state-writeback-removal-local-deferral.html);
> 口径漂移(「qB 自带 WebUI 1500ms」→ 服务端 `RefreshInterval` 节流)见 [../architecture/main-loop-queue.md](../../architecture/main-loop-queue.md)(原 systemPatterns/main-loop.md 已随 2026-11-08 重构蒸馏入此)。
> deferral 纪律(校验类不得对自写 hash 出决策 + 有界性双依据)见 [../pitfalls/backend/concurrency.md](../../pitfalls/backend/concurrency.md)。

## 知识库结构守卫(19 条)

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_index_is_regenerated` | `tasks/_index.md` == 生成器输出 | 手改 `_index.md` |
| `test_tasks_index_and_files_are_bijective` | 索引登记项 ↔ `tasks/*.md` 双向一致 | 建个不登记的档案 |
| `test_slug_is_unique_ignoring_date_prefix` | 忽略日期前缀后 slug 唯一 + 索引不重复登记 | 复制一份档案 |
| `test_task_file_naming_and_sections` | 命名 `YY-MM-DD-<slug>.md` + 五个必备章节 | 删一个章节 |
| `test_task_status_matches_index_section` | 档案 `Status` 与索引分区一致 | 改 `Status` 不重跑生成器 |
| `test_active_context_has_no_rolled_up_session_log` | `activeContext.md` 不出现 `^- 2026-` 纪要行 | 追加一行纪要 |
| `test_session_protocol_is_exposed_in_always_on_entries` | skill 载体存在 + `AGENTS.md` / `copilot-instructions.md` 都声明立档阈值并指向 skill | 删掉声明 |
| `test_kb_index_is_regenerated` | 各目录 `_index.md` == `gen_kb_index.py` 输出 | 手改任一 `_index.md` |
| `test_kb_index_and_files_are_bijective` | 索引 ↔ 目录双向一致(含类目录) | 删一个主题文件 |
| `test_kb_topic_files_have_metadata` | 主题文件与 `_about.md` 都有三行头 | 去掉 `> 触发:` 行 |
| `test_kb_files_respect_caps` | **硬规定** cap 必须绿(2026-09-30 后 `check_caps` 的 problems 只剩 `agents` = AGENTS.md) + 硬规定角色集不许被搬走 | 把 `AGENTS.md` 撑到 8,001 字符 / 把 `agents` 从 `HARD_CAP_ROLES` 里拿掉 |
| `test_kb_cap_debt_is_discoverable_not_blocking` | 尺寸超限必须报成 **warn(债务)** 而不是 problem —— 降级后"断言现行文档都不超"会退化成恒绿 | 把尺寸超限塞回 `problems` |
| `test_agents_md_cap_is_hard_not_debt` | AGENTS.md 超限仍是 problem, 且**不出现在债务清单里** | 把 `agents` 挪进债务组 |
| `test_kb_slice_cap_and_count_are_debt_not_blocking` | 切片尺寸 / 条数 → warns(债务); 命名 / 三行头 → problems | 把尺寸/条数塞回 `problems`, 或把命名塞进 warns |
| `test_context_caps_hard_and_debt_split` | `check_context_caps.py`: AGENTS.md 只在 `HARD_CAPS`, 不进任何债务组 | 把它挪进 `SKILL_CAPS` |
| `test_kb_class_names_and_topic_filenames` | 类名 ∈ 固定枚举 + 文件名 `^[a-z0-9]+(-[a-z0-9]+)*\.md$` | 建一个枚举外的类目录 |
| `test_kb_no_orphan_index_dirs` | 每个顶层 `_index.md` 都被 `memory-bank/README.md` 引用 | 新建目录不在 README 登记 |
| `test_kb_stubs_are_valid` | 被拆文档原路径是 ≤1 KB 存根(含「已迁至」、无 `##`/列表) | 往存根里写正文 |
| `test_kb_pitfall_entries_have_required_fields` | pitfalls 条目含 触发 / 判别 / 处置 | 删掉一个字段 |
| `test_kb_scripts_import_cleanly` | skill 的 4 个脚本都能 import | 引入模块级错误 |

---

> 2026-12-06 从 `testing/guards.md` 外迁以下五节(原文照搬, 仅相对链接上移一层); 主档留合并指针。

## 任务队列 dry_run 契约 (26-11-03, 红验 26-11-03 @工作区)

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_taskqueue.py::test_run_due_passes_dry_run_to_handler` | `--dry-run` 的任务路径安全承诺压在三环实参链上: `run_due(dry_run=True)` → `_run_one(task, dry_run)` → `handler(task, dry_run)`; handler 第二实参必须是 dry_run 原值, 缺省 `False` 反向对照 | 运行时替换还原两种变异形态(`run_due` 传 None / `_run_one` 传 None)⇒ 两条实测全红(真值断言失败), 还原后绿; 同池 mutmut 复跑已转 KILLED(见切片 26-10-31-0518) |

> 本守阵由变异审计 core/ W1(R25 S5)补入, 对应 issue `26-10-31-0449-bug-taskqueue-dry-run-chain`。

## flaky 治理批次守阵 (26-11-06, S6 收口)

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_platform_tolerance_guards.py::test_repo_skipif_all_have_reason_and_owner` | tests/ 全部 `pytest.mark.skipif` 必须带 `reason=`(平台/环境语义依据)与 `# owner: <名>`(装饰器行范围内) —— 规范单点 `tests/unit/platform_tolerance.py` | 删任一 owner 注释 ⇒ 红(2026-11-06 实测: `test_grouping_relocate.py:116` 注入后红在「缺负责人」); 合成源红验内建(缺 reason/缺 owner/双全三形态) |
| `test_platform_tolerance_guards.py::test_platform_tolerance_constants_sane` | 容差常量自洽: 下界余量 >= 2 tick(31.2ms)且 >= 历史最小充分余量 20ms, 刻度常量 15.6ms 不被无意改小 | 改 `WIN_TIMER_TICK_S`/`SLEEP_LOWER_MARGIN_S` 破坏不等式 ⇒ 红 |

> 规范正文: [file-conventions.md](../file-conventions.md)「跨平台断言规范」节; 计时余量的判别与实证
> 见 `kb.pit show timing-tolerance`。
> 随机序周巡检(pytest-randomly)不是守阵而是巡检入口: `commands run test.random-order`,
> 约定见 [flaky-ledger.md](../flaky-ledger.md)「巡检约定」节。

## 类型注解 / mypy allowlist (26-11-06, 计划 26-11-05-0635 §04 S4, 专题 type-annotations-mypy)

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_mypy_allowlist_guard.py`(11 例; 真仓对账面 = `test_repo_allowlist_matches_frozen`) | 钉住 `pyproject.toml` `[tool.mypy]` 三张清单: ignore_errors 整模块豁免面 / disable_error_code 的 (模块, 码) 豁免对 / 收紧面 disallow_untyped_defs 模块集合 —— 新增豁免红、递减不红, 但**递减须同步撤下冻结条目, 撤下后回加当场红**(递减不可逆) / 顶层 disable_error_code·ignore_errors 全局豁免一律红 / 收紧面回撤红、新增收紧不红 | 合成 TOML 回加已递减的 `auto_qb.core.qbclient[override]` 对(内建 `test_frozen_rejects_re_add_of_reduced_exemption`)⇒ 红; 2026-11-07 实测: 向真仓 pyproject 注入 `auto_qb.core.redprobe_tmp[union-attr]` ⇒ 红在「新增 disable_error_code 豁免对(守阵冻结外)」, 撤注入后 11 passed |

> 只做静态扫描, **不在 pytest 内跑 mypy** —— 豁免面外的类型正确性由 `commands run dev.typecheck` 验收(拍板 D3)。
> 登记来源: issue `26-11-06-0744-docs-guards-mypy-allowlist-unregistered`(守阵 2026-11-06 随 S4 落地但漏登记, 2026-11-07 补登记)。

## infra 依赖纪律 AST 守阵 (26-11-08, issue 26-11-08-0703)

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_infra_import_discipline.py::test_repo_infra_imports_follow_discipline` | `infra/` 全部 .py 的运行期 import 只允许 stdlib / 三方 / `auto_qb.infra*`; 解析到 `auto_qb` 根包或其余子包(config / core / webui / tray / ...)、爬出根包的相对导入一律红(白名单口径, 以后新增层自动罩住)。TYPE_CHECKING 块按 R4#18 放行, 但例外只许 `auto_qb.config*`, core / 表现层只做标注也不许上行; else 分支与函数内延迟导入照查 | 合成源 9 种上行形态逐条判红 + tmp 目录注入违例文件判红; 真仓 16 文件镜像注入 `from ..config import NotifyConfig` 实测恰好一条红(2026-11-08); **反空转**: 真仓断言文件数 >=10 且扫到 notify.py 的例外节点 |
| `test_infra_import_discipline.py` 其余 7 例 | 放行面(包内一层相对 / stdlib / 三方 / 绝对自引用) / config 例外不外扩 / TYPE_CHECKING 的 else 仍属运行期 / 延迟导入照查 | 合成源内建, 每条用例本身即红验样本 |

> 判据来源: [计划 26-09-22-2112 §04](../../plans/26-09-22-2112-src-layout-restructure-plan.html) 依赖方向表 + `infra/__init__.py:15` 纪律声明; R4#18 把 notify.py 的 config 引用收进 TYPE_CHECKING(运行期零依赖)。用 AST 而非文本: 纪律声明本身就写在 `__init__.py` 的 docstring 里, 文本扫描会假红。

## xdist 临时脚本隔离 (26-11-09, issue 26-11-08-1955)

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_webui_static_r4_static_batteries.py::test_bundle_file_is_process_private` | `bundle_file` 落点掺 `os.getpid()` 且内容 == `read_shared` | 摘 pid ⇒ 红(2026-11-09 实测) |
| `test_extension_proxy_page_fetch.py::test_background_bundle_is_process_private` | `background_bundle` 落点掺 pid 且非空 | 摘 pid ⇒ 红(2026-11-09 实测) |

> 根因: xdist worker 共用自举实例根, 固定文件名被并发 `open(..., "w")` 截断 → node 读到 0 字节。判据见 `kb.pit show parallel-run-n-0-my-commit-flow-2026-10-03`。
