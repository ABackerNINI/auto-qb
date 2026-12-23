"""宿主转发 S5 安装与运维单测: host_install(安装/升级/卸载/状态) + host_cli install/uninstall/status。

测试纪律: 全部使用临时目录; schtasks / UAC 提权 / daemon 互斥体探测 / 启动停止 / ACL 加固 均打桩,
绝不实际改动本机计划任务或真实 %LOCALAPPDATA%\\commands-host。提权分支用「假 _run_elevated 把载荷
交回 hi.main 在子进程等价环境里跑一遍」的方式覆盖, 因此 payload 编解码与提权侧 apply 都真实执行。

## 测试计划
- test_default_install_dir_and_effective_data_dir      安装根/数据目录: 环境覆盖与 Windows/POSIX 默认
- test_source_manifest_excludes_tests_and_is_stable    源清单仅收正式 .py(排除 test_*/__pycache__), digest 稳定且随内容变化
- test_task_xml_logon_highest_restart_and_signature    任务 XML: 登录自启/最高权限/崩溃重启/防多实例/隐藏; 签名随参数变化且 XML 转义
- test_interpreter_warning_flags_unstable_paths        .venv/uv/python/uv/cache 易变路径告警; 受保护绝对路径不告警(F3)
- test_interpreter_warning_flags_user_writable         当前用户可写目录下的解释器告警, 与易变路径告警叠加互不吞(F1)
- test_task_python_returns_absolute_path               _task_python 返回 base_prefix 绝对路径(Windows pythonw/python.exe 回退, POSIX base_prefix/bin/python3 含版本化候选)
- test_task_python_posix_prefers_base_prefix_bin        POSIX 优先 base_prefix/bin/python3(含版本化候选), 找不到才回退 sys.executable, 不取 clone venv(F2)
- test_task_definition_command_is_absolute_base_prefix  _task_definition command 为 base_prefix 绝对路径, 不含 .venv/clone, XML <Command> 一致
- test_task_python_windows_prefers_pythonw_not_venv_executable  _task_python Windows 取 base_prefix/pythonw.exe(回退 python.exe), 不等于 venv 的 sys.executable
- test_payload_roundtrip_and_rejects_garbage           提权载荷 base64+JSON 往返; 非法/超长/未知 schema/action 全拒(F1/F2)
- test_apply_install_validates_payload_paths           提权侧 apply 校验安装根/暂存目录/文件名, 越界一律 bad_payload
- test_apply_install_rejects_missing_layout           提权侧安装载荷缺少合法 layout(非 adopt/versioned): bad_payload 且不动磁盘
- test_apply_install_hardens_acl_before_register       提权侧顺序: 部署 -> 加固 ACL -> 注册任务; ACL 失败即停手不注册
- test_install_fresh_deploys_via_apply_marker_and_task 首次安装: 运行时落地、写版本标识、注册任务并启动、清理暂存
- test_install_repeat_is_idempotent_no_rewrite_no_uac  重复安装幂等: 不重写版本标识/不重注册/零提权
- test_install_idempotent_starts_stopped_daemon        无变更但 daemon 已停: 仍尝试 schtasks /Run 拉起(F5)
- test_install_upgrade_replaces_runtime_keeps_task     源内容变化升级: 替换运行时、保留 installed_at、任务签名不变不重注册
- test_install_version_upgrade_from_older_marker       已装版本较低: 版本校验后替换运行时并记录 previous_version
- test_install_task_signature_change_reregisters       python/数据目录变化导致任务签名变化: 重注册并更新标记
- test_install_refuses_downgrade_and_force_overrides   降级默认拒绝且不动运行时; --force 允许覆盖
- test_install_corrupt_or_unversioned_runtime_refused  无标记运行时/损坏 JSON/schema 过高都拒绝且保留现有文件
- test_install_daemon_running_guard_stops_or_blocks    旧进程守卫: 有任务时先停止再升级; 停不掉则拒绝且不覆盖运行时
- test_install_blocks_foreign_daemon_without_task      无任务承载的旧进程: 新装直接拒绝且不创建运行时
- test_install_uac_declined_keeps_nothing_for_retry    UAC 取消: 不改动运行时, 重试可继续
- test_install_elevated_uses_absolute_python_command   提权子进程 args[0] 为 base_prefix 绝对路径, 不含 .venv/clone
- test_install_elevated_timeout_reports_and_not_registered  提权等待超时(124): 明确报错且不写 task_signature(F3)
- test_install_task_query_failure_stops_install        计划任务查询失败: 报 task_query_failed 而不是当未注册(F6)
- test_install_task_absent_after_register_raises       注册后复核仍缺失: 抛 task_register_failed 且标记签名留空(F3)
- test_install_marker_update_accepts_unknown_after_register 注册后任务状态 unknown 仍回写 marker task/task_signature
- test_install_marker_update_failure_rolls_back_and_restarts_old_daemon 注册确认后回写 marker 失败: 回切指针/重启旧 daemon/旧 marker 不变
- test_install_non_windows_skips_task                  非 Windows: 复制运行时+标记, 跳过计划任务/启动并标明
- test_install_lock_timeout_maps_error                 安装文件锁被占用: 映射 lock_timeout 错误
- test_uninstall_removes_task_runtime_preserves_data   卸载: 删任务+运行时+标记, 默认保留数据; 重复卸载幂等
- test_uninstall_keeps_lock_file                       卸载不清除安装锁文件(与 install 对称, F4)
- test_uninstall_purge_data_only_known_subdirs         --purge-data 只删 sessions/jobs/logs, 保留其它文件; 根外无法确认拒绝清理
- test_uninstall_daemon_guard_stops_or_blocks          卸载旧进程守卫: 有任务先停止再删; 停不掉/无任务在跑均拒绝且保留运行时
- test_uninstall_task_query_failure_stops_uninstall    计划任务查询失败: 报错而不是跳过删任务留孤儿(F6)
- test_uninstall_non_windows_skips_task                非 Windows 卸载: 跳过计划任务, 仍移除运行时
- test_inspect_install_states                          inspect: 缺失/当前/过期/损坏/任务 present/unknown 与解释器字段
- test_inspect_signature_pinned_to_recorded_task_interpreter  inspect: 签名复核按 marker 记录的安装期解释器口径, 换解释器运行 status 不误报
- test_inspect_signature_still_flags_non_interpreter_drift  inspect: data_dir 等非解释器字段漂移仍判签名不一致
- test_inspect_bare_command_matches_when_task_python_raises  inspect: 旧裸命令名在 _task_python 抛 InstallError 时仍判 matches=True(F4)
- test_write_file_exclusive_refuses_existing_target    独占写: 目标已存在(硬链接占位)直接失败且原内容不变(F15)
- test_write_error_file_never_overwrites               错误文件占位时提权写入不覆盖, 正常路径写 JSON(F15)
- test_install_acl_failure_keeps_old_runtime_and_skips_task   升级加固失败: 旧运行时/标记不变且不注册任务(F16)
- test_update_version_marker_task_missing_marker_raises_corrupt_install 活动版本 marker 缺失: 回写任务信息报 corrupt_install
- test_update_version_marker_task_write_or_acl_failure_raises_marker_write_failed 回写 marker 写盘/ACL 失败统一归一 marker_write_failed
- test_update_version_marker_task_rejects_links_and_guard_failure 回写入口链接/身份守卫: versions/目标目录/marker 链接或固定句柄复核失败报 unsafe_path 且不写 marker
- test_uninstall_without_root_deletes_orphan_task      安装根缺失: 仍删除孤儿计划任务(F18)
- test_uninstall_without_root_marks_unknown_instead_of_absent  安装根缺失+查询失败: 报 unknown 并提示, 不合成 absent(F18)
- test_uninstall_without_root_delete_failure_raises    安装根缺失: 任务删不掉时报 task_delete_failed(F18)
- test_uninstall_without_root_purge_refused_outside_data_dir   安装根缺失: --purge-data 根外数据目录明确拒绝(F18)
- test_uninstall_without_root_non_windows              安装根缺失+非 Windows: 任务面 skipped(F18)
- test_harden_runtime_acl_really_applies_protected_admin_only_acl  真跑 ctypes 加固并读回: owner/保护性 DACL/递归/无 BU 写权限(F23)
- test_harden_runtime_acl_sets_administrators_owner_when_elevated  提权档: 产品 SDDL 下 owner=Administrators(F23, 未提权跳过)
- test_remove_tree_under_rejects_symlink_and_escape    删除守卫: 递归删除拒绝符号链接/越界路径(F12)
- test_register_task_xml_protected_temp_file           注册: XML 落先加固后写入的临时文件并在用后删除(F2)
- test_register_task_xml_error_codes                   注册失败码: UAC 取消/超时/失败分别映射(F3)
- test_wait_child_terminates_on_timeout                提权等待超时: TerminateProcess 并返回 124(F3)
- test_cli_install_uninstall_status_output            CLI install/uninstall/status 输出与失败口径(含离线 pipe=offline)
- test_cli_install_start_failure_warn                  启动失败才报 WARN, 无尝试不谎报(F5/F13)
- test_cli_status_hints_missing_task_interpreter       status: 任务解释器不存在时给重装指引(F8)
- test_cli_parser_install_uninstall_status             CLI 子命令解析 install/uninstall/status 参数
- test_service_status_reports_runtime_version         HostService status 响应带 runtime_version
- test_uninstall_corrupt_runtime_falls_back           根在但 runtime 脚本缺失/损坏时走现有卸载流程, 不静默成功
- test_install_no_scan_and_no_legacy_names            约定定位: 只按 COMMANDS_HOST_INSTALL_DIR/默认根, 不扫描公共目录; 源码零旧名
- test_install_result_carries_backup_residual         残留告警回传: install 结果带 runtime_backup_residual 且 CLI 显示 [WARN]
- test_cli_uninstall_delegated_output_passthrough     CLI 委托路径: 安装目录那份卸载输出原样透传, 不重复本地摘要
- test_cli_uninstall_delegated_empty_output_falls_back  委托输出为空/None: CLI 回落本地摘要, 不打印空原文
- test_install_backup_residual_warns_on_stderr         残留告警: redirect_stderr 捕获 [WARN] 与残留路径
- test_write_warning_file_and_read_warning_file       告警文件: 占位不覆盖, 畸形 JSON/非 list 返回 []
- test_install_task_absent_daemon_self_heals          旧半卸载态自愈: task=absent + daemon 在线仍可定点结束并安装
- test_uninstall_rename_locked_rolls_back_and_restarts_daemon  卸载删运行时遇 WinError 32: 回滚并恢复任务运行态, 不留半卸载态
- test_uninstall_task_delete_failure_rolls_back_runtime_and_marker  删任务失败: 回滚已退役的运行时/版本标识
- test_uninstall_delete_task_still_present_rolls_back  删任务后复核仍 present: 回滚并报 task_delete_failed
- test_uninstall_locked_trash_cleanup_deferred_to_reboot  退役目录清理遇占用: 登记重启删除, 规范路径已清空
- test_uninstall_cleanup_residual_reported_without_half_state  延迟删除不可用: 显式回传残留且不留半卸载态
- test_uninstall_task_absent_daemon_self_heals        旧半卸载态自愈: task=absent + daemon 在线仍可卸载
- test_uninstall_apply_stops_daemon_restarted_during_uac  提权侧改文件前再停一次 daemon(UAC 窗口重启竞态)
- test_uninstall_sweeps_stale_uninstalling_trash      卸载提交后清理上次中断遗留的 uninstalling 退役物
- test_install_parent_prestop_failure_delegates_stop_to_elevated  父进程停不掉 High IL daemon 时由提权侧再停后安装成功
- test_uninstall_parent_prestop_failure_delegates_stop_to_elevated  父进程停不掉 High IL daemon 时由提权侧再停后卸载成功
- test_uninstall_delete_task_error_but_absent_commits  删除任务报错但复核 absent: 按已删提交并告警
- test_uninstall_delete_task_error_unknown_rolls_back  删除任务报错且复核 unknown: 回滚运行时/标识
- test_uninstall_delete_task_unknown_without_error_rolls_back  删除无报错但复核 unknown: 回滚并报 task_query_failed
- test_uninstall_marker_rename_failure_rolls_back_runtime  运行时已退役后标识 rename 失败: 回滚运行时
- test_apply_uninstall_rejects_symlink_before_stopping_daemon  运行时是符号链接/联接: 先拒 unsafe_path 且不停 daemon
- test_apply_uninstall_sweep_runs_before_renames      陈旧退役物清理先于本次 rename, 不重复处理本次退役物
- test_install_payload_stop_daemon_flag_when_daemon_running  升级时 daemon 在线: 载荷 stop_daemon/task_exists 如实传递
- test_rename_with_retry_busy_then_success            占用类 WinError 重试期间再停 daemon 后成功
- test_rename_with_retry_non_busy_error_raises_immediately  非占用类 WinError 不重试直接抛
- test_rename_with_retry_timeout_raises               持续占用到超时后抛 OSError
- test_pipe_pid_and_terminate_guards                  管道 PID 反查/定点结束的平台与空参数守卫
- test_rename_with_retry_swallows_stop_error_and_retries  重试期间再停 daemon 抛错被吞不中断重试
- test_daemon_pipe_pid_image_and_failure_paths        管道反查: 非 python 镜像名拒绝, 各 WinAPI 失败返回 None
- test_terminate_pid_failure_wait_timeout_and_success 定点结束: OpenProcess 失败/Wait 超时/成功与句柄关闭
- test_schedule_delete_on_reboot_branches             MoveFileExW 延迟删除: 平台守卫/入参/返回值/异常映射
- test_uninstall_locked_rejects_symlink_before_stopping_daemon  父进程侧符号链接检查先于停 daemon
- test_apply_uninstall_rollback_restarts_daemon_stopped_by_elevated  回滚恢复提权侧停掉的 daemon(父快照为 False)
- test_uninstall_rollback_failure_warns_and_keeps_original_error  回滚自身失败: 打 WARN 且保留原错误
- test_uninstall_rollback_start_failure_does_not_mask_original_error  回滚里启动任务抛错被吞, 原错正常传播
- test_apply_uninstall_purge_failure_after_commit_annotates  提交后 purge 失败: 原错误码 + 仅数据清理未完成标注
- test_version_dir_name_and_current_pointer_atomic            版本目录名 <ver>-<digest8> 与 current 单行指针原子写/非法输入拒绝(layout-pointer)
- test_resolve_active_version_valid_and_full_branches         resolver 全分支: 正常/缺失/格式非法/目录不存在/符号链接/marker 损坏与篡改(layout-pointer)
- test_launcher_deploy_and_verify_integrity                   固定薄启动器原子部署与 sha256 固定校验项, 缺失/改写即 corrupt_install(layout-pointer)
- test_launcher_execv_no_resident_intermediary               启动器经版本清单复核后 os.execv 无常驻中间进程(POSIX 原地替换/Windows spawn+exit), Windows 分支实测 _daemon_running 互斥体 + fail-fast(layout-pointer)
- test_launcher_verify_marker_full_branches                  启动器独立复核 schema/protocol_version 与 source_digest↔files 自洽及各类损坏分支(F14/F16)
- test_harden_tree_acl_rejects_links                         _harden_tree_acl 拒绝符号链接/联接不跟随到树外(F12)
- test_harden_layout_acl_links_and_failure_rollback          harden_layout_acl 拒绝 current/versions 符号链接且布局加固失败保留旧启动器无半加固态(F17/F18)
- test_task_definition_script_and_signature_zero_drift        任务 XML script 路径仍指向固定启动器且 task_signature 对旧值零变化(layout-pointer)
- test_upgrade_commit_and_cleanup_keeps_current_plus_one      升级事务 ①~⑤ 通过=提交点, 清理更早版本目录保留当前+前1版, 顺序严格遵循 §03(install-tx)
- test_deploy_failure_keeps_old_pointer_dir_task_daemon_intact ① 部署失败旧指针/旧版本目录/任务/daemon 全完好(26-12-21-0108 核心不变量, install-tx)
- test_pointer_switch_failure_leaves_old_daemon_untouched     ② 切指针失败旧 daemon 毫发无损不触发停/启(install-tx)
- test_stop_daemon_failure_rolls_back_pointer_and_restarts_old ③ 停旧 daemon 失败回切指针+重启旧 daemon+保留新版本目录(install-tx)
- test_start_task_failure_rolls_back                          ④ 启新任务失败回切指针+重启旧 daemon(install-tx)
- test_health_version_mismatch_rolls_back                     ⑤ 健康握手版本不符拒绝提交并回切(install-tx)
- test_health_window_crash_restart_rolls_back                 ⑤ 健康窗口内 PID 抖动(崩溃重启)拒绝提交并回切(install-tx)
- test_cleanup_failure_deferred_delete_on_reboot              提交点后清理失败复用 MoveFileExW 延迟删除(install-tx)
- test_cleanup_failure_without_deferred_reports_residual      延迟删除不可用时显式回传清理残留(install-tx)
- test_idempotent_reinstall_no_pointer_switch                 同版本同 digest 幂等重装不切指针/不部署/零健康握手(install-tx)
- test_downgrade_guard_and_force                              降级守卫拒绝未 force 降级, --force 允许(install-tx)
- test_verify_launcher_wired_in_install_and_status            固定启动器被改写 install 与 status 均报 corrupt_install(install-tx)
- test_health_window_params_env_override                     健康窗口常量可由环境变量覆写且保持正值(install-tx)
- test_apply_uninstall_validates_purge_targets                   F10: 非法 purge 载荷在任何文件/任务改动之前就报 bad_payload。
- test_await_health_pid_reuse_identity_detected                  F10: 同 PID 但创建时间变化(PID 复用/崩溃重启)时健康窗口重置并拒绝提交。
- test_cli_install_info_fallback                                 回归用例
- test_cli_install_user_writable_interpreter_warn                回归用例
- test_delete_task_paths                                         回归用例
- test_deploy_hardens_versions_container_acl                     F15: install-tx 部署对 versions 容器自身加固 ACL, 与 harden_layout_acl 一致。
- test_elevated_stop_uses_live_task_state                        F16: 提权侧停 daemon 以实时 _task_state() 为准, 不用 UAC 弹窗前父进程快照。
- test_fresh_install_failure_removes_current_pointer             F21: 全新安装(old_name 空)提交点前失败回退删除 current, 不留半安装态。
- test_harden_tree_acl_platform_guard                            回归用例
- test_health_probe_creates_probes_session_without_active_sessions F3: 无活跃会话时安装期 ensure_session 建立专用探针 token。
- test_health_probe_rejects_medium_il_peer_and_pid_mismatch      F13/F10: 健康探测核验服务端 High IL 与 status PID 一致, 并附带进程创建时间。
- test_inspect_corrupt_runtime                                   回归用例
- test_inspect_flags_missing_task_interpreter                    回归用例
- test_install_payload_carries_hashes_and_xml_to_child           回归用例
- test_install_posix_home_python_no_elevation_warning            回归用例
- test_install_register_failure_propagates_and_marker_unwritten  回归用例
- test_internal_deploy_failure_keeps_baseline_intact             F20: 部署内部真实 sha256 校验失败时旧版本目录/指针/内容逐字节不变(issue 26-12-21-0108)。
- test_issue_26_12_21_0108_deploy_failure_keeps_old_and_recovers  issue 26-12-21-0108 回归: 公共 install() 升级真实 sha256 失败全不变量+修源重试可恢复闭环(tests)
- test_main_reports_usage_and_errors                             回归用例
- test_main_writes_error_file                                    回归用例
- test_pinned_versions_guard_rejects_replaced_versions           F12/F14: versions 被替换为联接/符号链接时固定句柄复核抛 unsafe_path。
- test_register_task_failure_rolls_back_pointer_and_restarts_old F18: ③ _register_task_xml 失败时回切指针 + 重启旧 daemon, 无 cleanup。
- test_rollback_write_current_failure_keeps_original_error       F9: 回切写指针失败不顶替原始异常, 且仍尽力执行 _start_task 重启旧 daemon。
- test_start_stop_and_query_failure                              回归用例
- test_symlink_in_versions_reported_residual_not_followed        F25: versions/ 下符号链接/联接条目记 residual 不跟随删除, 新指针保持有效。
- test_task_only_change_failure_keeps_current_pointer            F2/F21: 仅任务变更失败回退不误删仍有效的 current 指针, 并重启旧 daemon。
- test_task_only_change_registers_without_deploy                 F1: 仅任务变更(files 空)走注册+启动, 不部署/不切指针/不健康握手。
- test_apply_install_tx_missing_or_invalid_task_payload_does_not_write_marker 载荷缺 task 或 task 非 dict: 不回写 marker 且结构不损坏
- test_apply_install_tx_empty_task_signature_does_not_write_marker 载荷带合法 task 但 task_signature 为空: 不回写 marker 且签名保持为空
- test_task_state_mapping                                        回归用例
- test_uninstall_blocks_foreign_daemon                           回归用例
- test_uninstall_purge_refused_outside_data_dir                  回归用例
- test_launcher_rejects_junction_version_dir                     F17: 固定启动器 _verify_version_dir 拒绝 Windows junction 与符号链接。
- test_check_versions_blocks_deploy_privileged_ops               F37/F26: 运行期注入 check_versions 抛 unsafe_path 阻断提权写/重命名, 指针不切。
- test_deferred_delete_uses_physical_path_and_guard              F28/F37: 延迟删除登记 FinalPath 物理路径; 物理路径越界时不调用 _schedule_delete_on_reboot。
- test_deploy_backup_restore_failure_reports_backup_path         F36: os.rename(backup, target) 恢复失败时异常消息含 backup 绝对路径。
- test_deploy_reuses_selfconsistent_target_without_stage         F36: 同名目标自洽时直接复用, 不建 stage/不 rename。
- test_deploy_reuse_normalizes_marker_task_and_signature 同名自洽版本目录复用时对齐遗留 marker 的 task/task_signature
- test_except_cleanup_stage_guarded_by_check_versions            F27: 部署异常清理删 stage 前复核 versions 身份并经 _remove_tree_under 约束。
- test_first_versions_acl_guarded_by_check_versions              F26/F32: 首个 versions 容器 ACL 加固紧邻前先 check_versions()。
- test_health_status_token_failure_and_bad_response              F37: 探针会话失败显式上抛并归一为 pipe_unavailable; 非 dict 响应归一为 bad_response。
- test_health_window_budget_below_elevate_timeout                F30: 健康窗口最坏预算严格小于提权超时, 越界值回退默认。
- test_probe_session_root_rejects_junction                       F29: .install-health-probe 预置为符号链接/联接时拒绝, 不建 .commands。
- test_task_only_change_reports_daemon_stop_and_start            F35: 仅任务变更时父子口径一致, 如实回报 daemon_stopped/start_attempted/started。
- test_migration_success_adopts_flat_layout_and_idempotent_reinstall  F1/F4/F12: 提权 B1 收养落新布局, 返回摘要保留停启历史, 迁移后幂等重装零部署零改名(migration)
- test_migration_elevated_stops_daemon_when_parent_prestop_fails     F2: 非提权父进程预停失败不中止, 提权侧按实时任务面停 daemon 后收养成功(migration)
- test_migration_then_upgrade_uses_version_transaction               收养基线后源变更走 §03 版本目录事务, 保留基线供回滚(migration)
- test_migration_validation_rejects_corrupt_flat_layout              F5: 磁盘清单不符与 REQUIRED_SOURCE_FILES 守卫都真命中, 旧布局逐字节不变(migration)
- test_migration_downgrade_guard_before_rename                      降级守卫先于 rename, 未 force 拒绝且零改名零停 daemon(migration)
- test_migration_rejects_links_on_layout_paths                      关键路径符号链接/联接拒绝收养, 不跟随到树外(migration)
- test_migration_rejects_missing_marker_runtime_and_existing_target  F11: 缺根 marker/缺 runtime/目标版本目录已存在三类损坏分支各自拒绝且旧布局不变(migration)
- test_migration_stop_daemon_failure_keeps_flat_layout              停旧 daemon 失败即中止, 尚未 rename 且旧布局完好(migration)
- test_migration_rollback_on_versions_acl_failure                   versions 容器 ACL 失败回滚新建目录并重启 daemon(migration)
- test_migration_rollback_on_runtime_rename_failure                 runtime rename 失败回滚并重启 daemon(migration)
- test_migration_rollback_on_marker_move_failure                    根 version.json 搬入版本目录失败回滚 runtime rename(migration)
- test_migration_rollback_on_launcher_deploy_failure                固定启动器部署失败回滚 marker 与 runtime rename(migration)
- test_migration_rollback_on_write_current_failure                  写 current 失败回滚启动器目录/marker/runtime rename(migration)
- test_migration_rollback_on_verify_self_and_harden_failure         F9: 版本目录自校验与递归 ACL 加固失败均触发收养回滚并还原旧扁平布局(migration)
- test_migration_rollback_without_daemon_running_does_not_restart   F8: daemon 本未运行时收养回滚不误拉起 daemon, 旧布局仍恢复(migration)
- test_migration_rollback_incomplete_reports_and_warns             F3/F18: 回滚不完整时收集全部错误写 error/warning 并抛 adopt_rollback_failed, __cause__ 保留原异常(migration)
- test_fresh_install_via_tx_deploys_launcher_and_pointer            新鲜安装不委托, 直接走新版事务落地启动器/版本目录/current/任务(migration)
- test_install_tx_deploys_launcher_and_failure_keeps_old_launcher   F6: _apply_install_tx 部署固定启动器; deploy_launcher 抛错时旧启动器未被动、无半安装态(migration)
- test_no_delegation_symbols_in_production_paths                    F7: 10 个退役委托符号彻底退役, 生产 install/uninstall 不起子进程(migration)
- test_migration_rollback_manifest_verify_error_collected          F13: 回滚复核 _file_manifest 抛错收集进 rollback_errors, 不掩盖原异常且 daemon 仍恢复(r2)
- test_migration_rollback_orphan_daemon_reports_manual_restart     F16: 孤儿 daemon 回滚不 _start_task, 告警提示「无计划任务托管, 需人工重启」(r2)
- test_migration_rollback_start_task_failure_collected             F16: 回滚中 _start_task 抛错收集进 rollback_errors 并落告警(r2)
- test_migration_noop_when_root_marker_missing_and_only_launcher   F17: 缺根 marker 且 runtime 仅余有效固定启动器 no-op 交事务; 篡改/_sha256_file OSError 拒收(r2)
- test_migration_uac_window_daemon_promoted_to_running             F19/F15: UAC 窗口内 daemon 被任务拉起时提权侧停掉并如实回报摘要, 失败回滚重启(r2)
- test_migration_apply_adopt_payload_guards                        F20: 提权载荷前置守卫直接命中(adopted_name 不符/target 已存在/路径链接), 磁盘零改动(r2)
- test_inspect_versioned_keeps_legacy_fields_and_adds_new          契约兼容: 新布局旧字段照旧(runtime_dir=活动版本目录), 增量补 active_version/versions_kept/layout(contract-cleanup)
- test_inspect_versioned_ignores_corrupt_root_version_json         接缝闭合: 新布局 status 全走 resolver, 不读根 version.json(contract-cleanup)
- test_inspect_flat_layout_honest_contract                         旧扁平安装未收养: status/uninstall 诚实兼容不误判 corrupt(contract-cleanup)
- test_uninstall_versioned_clears_canonical_path_set               卸载规范路径全集(runtime/current/versions/任务)全清空, 复核 marker_removed 旧字段语义(contract-cleanup)
- test_uninstall_versioned_clears_canonical_and_reinstall_fresh    卸载后无 <root>/runtime 残留, 下次 install 走版本事务不误触 B1 收养(contract-cleanup)
- test_uninstall_versioned_purge_data_boundary                     purge_data 只清数据子目录, 版本目录删除不受其控制且数据边界守恒(contract-cleanup)
- test_uninstall_versioned_without_purge_keeps_data                默认卸载仍删规范路径全集并保留数据(contract-cleanup)
- test_uninstall_versioned_task_delete_failure_rolls_back_full_set 提权事务删任务失败逆序回滚规范路径全集并恢复 daemon(contract-cleanup)
- test_uninstall_versioned_deferred_delete_reports_and_clears_canonical 退役物占用登记 MoveFileExW 延迟删除, 规范路径仍全清空(contract-cleanup)
- test_uninstall_versioned_rejects_links_before_stopping_daemon    current/versions 符号链接先拒 unsafe_path 且不停 daemon(contract-cleanup)
- test_uninstall_versioned_corrupt_pointer_still_cleans_canonical 损坏指针诚实状态且正常卸载清空规范路径全集(contract-cleanup)
- test_apply_uninstall_payload_rejects_invalid_purge_before_renames 非法 purge 载荷先报 bad_payload, 规范路径与任务零改动(contract-cleanup)
- test_cli_status_and_uninstall_versioned_contract                 host.status/host.uninstall 输出旧字段兼容且增量补 active_version/versions_kept/current/versions(contract-cleanup)
- test_apply_uninstall_verification_failure_after_commit_no_rollback 提权侧提交点后复核失败抛 remove_failed, 登记延迟删除/告警且不回滚(F4/F7/F12)
- test_uninstall_parent_verification_failure_covers_recreated_canonical 父侧复核覆盖窗口内重建的规范路径 runtime, 抛 remove_failed(F8/F12)
- test_uninstall_versioned_rejects_links_inside_versions_tree       versions 树内链接条目父子两侧均拒 unsafe_path, 不先停 daemon 且 victim 完好(F3/F13)
- test_uninstall_versions_iterdir_oserror_maps_unsafe_path         versions.iterdir 的 OSError 归一为 unsafe_path(F9)
- test_discard_committed_path_deletes_child_links_without_following 退役物树内子项链接按链接本身删并剪枝, junction 用 os.rmdir(F1/F5/F6/F14)
- test_sweep_stale_uninstall_trash_does_not_follow_links           陈旧退役物同名链接只删链接本身不跟随(F2)
- test_cli_status_and_uninstall_incremental_branches               versions_kept 空兜底/active_version 缺省/layout 降级提示与 current/versions 组合(F10/F16)
- test_versions_kept_filters_invalid_names_links_and_oserror       _versions_kept 排除非法名/文件/链接与 OSError 兜底, inspect missing 默认值(F17)
- test_inspect_launcher_error_survives_combined_marker_and_pointer_faults 启动器损坏叠加指针与 marker 故障时 error 仍含「固定启动器」(F21)
- test_apply_uninstall_pinning_failure_on_versions_replacement 提权卸载 versions 在钉扎与 rename 间被换链接时 unsafe_path 零改名(F27/F3)
- test_apply_uninstall_post_rename_trash_link_rolls_back       rename 后 trash 为链接时 unsafe_path 并逆序回滚不删任务(F27)
- test_assert_tree_entries_safe_rejects_nested_links_and_link_base 递归预检拒树深层链接与链接根(F26/F28)
- test_link_is_dir_true_branch_disposes_via_rmdir             _link_is_dir junction 分支经 os.rmdir 即时删链接(F29/F6)
- test_apply_uninstall_verification_failure_residual_branch   提交点后复核失败且延迟删除不可用时落 cleanup_residual 与「未能删除」告警(F31)
- test_uninstall_warning_readback_on_postcommit_failure       提交点后失败父侧回读 warning_path 合并残留明细(F25)
- test_discard_committed_path_iterdir_oserror_fallback        _delete_tree iterdir OSError 走 _dispose_path 登记不裸抛(F32)
- test_discard_committed_path_physical_path_escape_blocked    退役物节点物理路径越界时记 residual 不删树外 victim(F22)
- test_dangling_junction_rejected_on_both_uninstall_sides     悬空 junction 父子两侧均报 unsafe_path 且不停 daemon(F23/F24)
- test_install_tx_rejects_current_and_versions_links          _install_tx_locked 拒 current/versions 链接 corrupt_install 零部署副作用(F33)
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import host_cli as cli  # noqa: E402
import host_install as hi  # noqa: E402
import host_protocol as proto  # noqa: E402
import host_service as hs  # noqa: E402
import host_state  # noqa: E402
from host_protocol import HostControlRequest  # noqa: E402

SCRIPTS_DIR = Path(__file__).resolve().parent


def _winerror_oserror(winerr: int, message: str) -> OSError:
    exc = OSError(message)
    exc.errno = winerr
    try:
        exc.winerror = winerr
    except Exception:  # noqa: BLE001
        pass
    return exc


class _FakeFunc:
    """ctypes 函数替身: 可设 argtypes/restype 并能被调用。"""

    def __init__(self, impl):
        self._impl = impl
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        return self._impl(*args)


def _assert_absolute_base_prefix_python(testcase, command):
    """D13: 任务用解释器必须是 base_prefix 下的绝对路径、真实存在、不指向 clone venv。"""
    command = str(command)
    testcase.assertTrue(os.path.isabs(command), command)
    testcase.assertTrue(Path(command).is_relative_to(Path(sys.base_prefix)), command)
    testcase.assertTrue(os.path.isfile(command), command)
    testcase.assertNotIn(".venv", command)
    testcase.assertNotIn(str(SCRIPTS_DIR), command)


def _run_cli_uninstall(root, data_dir):
    """跑一次 cli.cmd_uninstall, 数据目录用临时目录覆盖, 返回 (rc, 输出)。"""
    out = io.StringIO()
    with mock.patch.dict(os.environ, {"COMMANDS_HOST_DATA_DIR": str(data_dir)}, clear=False), \
            contextlib.redirect_stdout(out):
        rc = cli.cmd_uninstall(str(root), purge_data=False)
    return rc, out.getvalue()


# ---------------------------------------------------------------- Windows ACL 读回(F23)
# 测试侧独立实现对 GetNamedSecurityInfoW/GetAce 的调用, 不复用产品代码, 避免自证。

_ACL_SIZE_INFORMATION_FIELDS = ("AceCount", "AclBytesInUse", "AclBytesFree")


def _acl_api():
    import ctypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    return advapi32, kernel32, ctypes


def _current_user_sid() -> str:
    advapi32, kernel32, ctypes = _acl_api()
    advapi32.OpenProcessToken.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
    advapi32.GetTokenInformation.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32),
    ]
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    token = ctypes.c_void_p()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        raise OSError(ctypes.get_last_error(), "OpenProcessToken 失败")
    try:
        buf = ctypes.create_string_buffer(64)
        need = ctypes.c_uint32(0)
        if not advapi32.GetTokenInformation(token, 1, buf, 64, ctypes.byref(need)):
            raise OSError(ctypes.get_last_error(), "GetTokenInformation 失败")
        return _sid_to_string(ctypes.c_void_p.from_buffer(buf).value)
    finally:
        kernel32.CloseHandle(token)


def _sid_to_string(pointer) -> str:
    advapi32, _kernel32, ctypes = _acl_api()
    advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
    out = ctypes.c_wchar_p()
    if not advapi32.ConvertSidToStringSidW(pointer, ctypes.byref(out)):
        raise OSError("ConvertSidToStringSidW 失败")
    return out.value


def _read_acl(path) -> tuple[str, list[tuple[int, int, int, str]]]:
    """读回 (owner SID, [(aceType, aceFlags, accessMask, sid)])。"""
    advapi32, kernel32, ctypes = _acl_api()

    class ACL_SIZE_INFORMATION(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint32) for name in _ACL_SIZE_INFORMATION_FIELDS]

    class ACE_HEADER(ctypes.Structure):
        _fields_ = [("AceType", ctypes.c_ubyte), ("AceFlags", ctypes.c_ubyte), ("AceSize", ctypes.c_uint16)]

    class ACCESS_ALLOWED_ACE(ctypes.Structure):
        _fields_ = [("Header", ACE_HEADER), ("Mask", ctypes.c_uint32), ("SidStart", ctypes.c_uint32)]

    advapi32.GetNamedSecurityInfoW.argtypes = [
        ctypes.c_wchar_p, ctypes.c_int, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.GetNamedSecurityInfoW.restype = ctypes.c_uint32
    security_descriptor = ctypes.c_void_p()
    owner = ctypes.c_void_p()
    dacl = ctypes.c_void_p()
    rc = advapi32.GetNamedSecurityInfoW(
        str(path), 1, 0x1 | 0x4, ctypes.byref(owner), None, ctypes.byref(dacl), None,
        ctypes.byref(security_descriptor),
    )
    if rc != 0:
        raise OSError(rc, f"GetNamedSecurityInfoW 失败: {path}")
    try:
        info = ACL_SIZE_INFORMATION()
        advapi32.GetAclInformation.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int]
        if not advapi32.GetAclInformation(dacl, ctypes.byref(info), ctypes.sizeof(info), 2):
            raise OSError("GetAclInformation 失败")
        advapi32.GetAce.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
        aces = []
        for index in range(info.AceCount):
            ace_pointer = ctypes.c_void_p()
            if not advapi32.GetAce(dacl, index, ctypes.byref(ace_pointer)):
                raise OSError("GetAce 失败")
            ace = ctypes.cast(ace_pointer, ctypes.POINTER(ACCESS_ALLOWED_ACE)).contents
            sid = _sid_to_string(ctypes.c_void_p(ctypes.addressof(ace) + 8))
            aces.append((ace.Header.AceType, ace.Header.AceFlags, ace.Mask, sid))
        return _sid_to_string(owner), aces
    finally:
        kernel32.LocalFree(security_descriptor)


def _make_source(base: Path) -> Path:
    src = base / "source"
    src.mkdir()
    (src / "host_daemon.py").write_text("print('daemon')\n", encoding="utf-8")
    (src / "host_service.py").write_text("print('service')\n", encoding="utf-8")
    (src / "host_protocol.py").write_text("print('protocol')\n", encoding="utf-8")
    (src / "host_cli.py").write_text("print('cli')\n", encoding="utf-8")
    (src / "test_should_not_copy.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
    cache = src / "__pycache__"
    cache.mkdir()
    (cache / "ignored.py").write_text("print('ignored')\n", encoding="utf-8")
    return src


class _FailingLock:
    """模拟另一个安装进程已持有安装目录锁。"""

    def __init__(self, *args, **kwargs):
        pass

    def locked(self):
        raise host_state.StateError("lock_timeout", "另一个安装进程持有锁")


class InstallFlowBase(unittest.TestCase):
    # 旧流程用例共用默认健康桩; 自带健康判据打桩/真实函数捕获的子类置 False
    STUB_HEALTH = True

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.src = _make_source(self.base)
        self.root = self.base / "install"
        self.data = self.base / "data"
        self.env = {"COMMANDS_HOST_DATA_DIR": str(self.data)}

        # 打桩状态机
        self.running = False
        self.task_state = "absent"
        self.elevated = True
        self.elevated_rc = None
        self.start_result = True
        self.stop_releases = True
        self.terminate_result = False
        self.acl_ok = True
        self.register_effect = True
        self.register_error = None
        self.acl_calls = 0
        self.start_calls = 0
        self.stop_calls = 0
        self.delete_calls = 0
        self.terminate_calls = 0
        self.elevated_calls = 0
        self.xmls: list[str] = []
        self.order: list[str] = []
        self.health_resp = {
            "ok": True, "code": "ok", "runtime_version": hi.RUNTIME_VERSION,
            "protocol_version": hi.PROTOCOL_VERSION, "daemon_pid": 4242,
        }

        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(mock.patch.object(hi, "IS_WINDOWS", True))
        self.stack.enter_context(mock.patch.object(hi, "STOP_WAIT_SECONDS", 0.05))
        self.stack.enter_context(mock.patch.object(hi, "STOP_POLL_SECONDS", 0.01))
        self.stack.enter_context(mock.patch.object(hi, "_daemon_running", side_effect=lambda: self.running))
        self.stack.enter_context(mock.patch.object(hi, "_task_state", side_effect=lambda: self.task_state))
        self.stack.enter_context(mock.patch.object(hi, "_is_elevated", side_effect=lambda: self.elevated))
        # 版本目录事务会在 versions/stage/marker/current/launcher 多处加固 ACL; 统一打桩避免真实 WinACL
        self.stack.enter_context(mock.patch.object(hi, "_apply_protected_acl", side_effect=self._fake_acl))
        if self.STUB_HEALTH:
            def _stub_health(*a, **k):
                resp = dict(self.health_resp)
                if resp.get("ok") and resp.get("code") == "ok":
                    resp["runtime_version"] = hi.RUNTIME_VERSION
                return resp
            self.stack.enter_context(mock.patch.object(hi, "_health_probe", side_effect=_stub_health))
            self.stack.enter_context(mock.patch.object(hi, "_health_window_params",
                                                       return_value=(0.02, 0.005, 0.3)))
        self.stack.enter_context(mock.patch.object(hi, "_register_task_xml", side_effect=self._fake_register_xml))
        self.stack.enter_context(mock.patch.object(hi, "_delete_task", side_effect=self._fake_delete))
        self.stack.enter_context(mock.patch.object(hi, "_start_task", side_effect=self._fake_start))
        self.stack.enter_context(mock.patch.object(hi, "_stop_task", side_effect=self._fake_stop))
        self.stack.enter_context(mock.patch.object(hi, "_terminate_daemon_process", side_effect=self._fake_terminate))
        self.stack.enter_context(mock.patch.object(hi, "_run_elevated", side_effect=self._fake_run_elevated))

    # ---------------------------------------------------------- 打桩实现

    def _fake_acl(self, path, *args, **kwargs):
        self.acl_calls += 1
        self.order.append("acl")
        if not self.acl_ok:
            raise hi.InstallError("acl_failed", "假 ACL 加固失败")
        return None

    def _fake_register_xml(self, xml_text):
        self.order.append("register")
        self.xmls.append(xml_text)
        if self.register_error is not None:
            raise self.register_error
        if self.register_effect:
            self.task_state = "present"
        return None

    def _fake_delete(self):
        self.delete_calls += 1
        self.task_state = "absent"
        return None

    def _fake_start(self):
        self.start_calls += 1
        if self.start_result:
            self.running = True
        return self.start_result

    def _fake_stop(self):
        self.stop_calls += 1
        self.order.append("stop")
        if self.stop_releases:
            self.running = False
        return self.stop_releases

    def _fake_terminate(self):
        self.terminate_calls += 1
        if self.terminate_result:
            self.running = False
        return self.terminate_result

    def _fake_run_elevated(self, args, **kwargs):
        """假提权: 把载荷交回 hi.main 在同等桩环境里执行一遍(等价于提权子进程)。"""
        self.elevated_calls += 1
        if self.elevated_rc is not None:
            return self.elevated_rc
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = hi.main([hi.ELEVATED_APPLY_FLAG, args[-1]])
        return rc, err.getvalue()

    # ---------------------------------------------------------- 便捷动作

    def install(self, **kwargs):
        kwargs.setdefault("source_dir", str(self.src))
        kwargs.setdefault("environ", self.env)
        return hi.install(str(self.root), **kwargs)

    def active_dir(self) -> Path:
        return hi.resolve_active_version(self.root)["version_dir"]

    def add_older_version(self, version="0.8.0", tag="older") -> Path:
        """在 versions/ 下放一个更早的自洽版本目录, 供提交点后清理判据使用。"""
        stage = self.base / f"older-src-{tag}"
        stage.mkdir(exist_ok=True)
        manifest = hi.build_source_manifest(str(self.src))
        for fname in manifest["files"]:
            (stage / fname).write_text(
                (self.src / fname).read_text(encoding="utf-8") + f"# {tag}\n", encoding="utf-8"
            )
        older_manifest = hi.build_source_manifest(str(stage))
        name = hi.version_dir_name(version, older_manifest["digest"])
        data_dir = hi.effective_data_dir(self.root, self.env)
        spec = hi._task_definition(self.root, data_dir)
        files = {n: meta["sha256"] for n, meta in older_manifest["files"].items()}
        now = hi._now_iso()
        with mock.patch.object(hi, "RUNTIME_VERSION", version):
            return hi._deploy_version_dir(
                self.root, stage, files, name, spec,
                now=now, installed_at=now, data_dir=data_dir, task_signature=spec["signature"],
            )

    def install_flat_fixture(self, *, source_dir=None, task_signature=None):
        """测试夹具: 直接落盘旧扁平布局(runtime + 根 version.json), 不调用生产安装实现。

        仅用于需要「尚未 B1 收养的旧扁平安装」作为前置状态的用例(迁移/兼容/卸载夹具);
        生产 install() 本身已不再写这种布局。
        """
        src = Path(source_dir) if source_dir is not None else self.src
        manifest = hi.build_source_manifest(str(src))
        runtime = hi.runtime_dir(self.root)
        runtime.mkdir(parents=True, exist_ok=True)
        for name in manifest["files"]:
            (runtime / name).write_bytes((src / name).read_bytes())
        data_dir = hi.effective_data_dir(self.root, self.env)
        spec = hi._task_definition(self.root, data_dir)
        now = hi._now_iso()
        signature = spec["signature"] if task_signature is None else task_signature
        hi._write_marker(
            self.root, manifest, spec,
            now=now, installed_at=now, data_dir=data_dir, task_signature=signature,
        )
        return self.marker()

    def marker_path(self) -> Path:
        if hi._is_versioned_layout(self.root) and hi.current_path(self.root).exists():
            try:
                return hi.resolve_active_version(self.root)["version_dir"] / hi.VERSION_FILENAME
            except hi.InstallError:
                pass
        return hi.version_path(self.root)

    def marker(self):
        if hi._is_versioned_layout(self.root) and hi.current_path(self.root).exists():
            try:
                return hi.read_active_version_marker(self.root)
            except hi.InstallError:
                pass
        return hi.read_version_marker(self.root)

    def uninstall(self, **kwargs):
        return hi.uninstall(str(self.root), environ=self.env, **kwargs)

    def inspect(self, **kwargs):
        real = hi.build_source_manifest
        with mock.patch.object(hi, "build_source_manifest", side_effect=lambda *a, **k: real(str(self.src))):
            return hi.inspect_install(str(self.root), environ=self.env, **kwargs)

    def bump_source(self, name="host_daemon.py", text="print('daemon v2')\n"):
        (self.src / name).write_text(text, encoding="utf-8")

    def place_data(self):
        for name, filename in (("sessions", "sessions.txt"), ("jobs", "jobs.txt"), ("logs", "logs.txt")):
            sub = self.data / name
            sub.mkdir(parents=True, exist_ok=True)
            (sub / filename).write_text("keep\n", encoding="utf-8")
        (self.data / "other.txt").write_text("keep\n", encoding="utf-8")


class DefaultsAndManifestTest(unittest.TestCase):
    def test_default_install_dir_and_effective_data_dir(self):
        win_env = {"LOCALAPPDATA": r"C:\Users\demo\AppData\Local"}
        with mock.patch.object(hi, "IS_WINDOWS", True):
            self.assertEqual(
                hi.default_install_dir(win_env), Path(r"C:\Users\demo\AppData\Local\commands-host")
            )
            self.assertEqual(
                hi.default_install_dir({"LOCALAPPDATA": "", "COMMANDS_HOST_INSTALL_DIR": r"D:\host"}),
                Path(r"D:\host"),
            )
        with tempfile.TemporaryDirectory() as tmp:
            xdg = Path(tmp) / "xdg"
            with mock.patch.object(hi, "IS_WINDOWS", False):
                self.assertEqual(
                    hi.default_install_dir({"XDG_DATA_HOME": str(xdg)}), xdg / "commands-host"
                )
            root = Path(tmp) / "inst"
            self.assertEqual(hi.effective_data_dir(root, {}), root)
            self.assertEqual(
                hi.effective_data_dir(root, {"COMMANDS_HOST_DATA_DIR": str(Path(tmp) / "data")}),
                Path(tmp) / "data",
            )
            self.assertEqual(hi.runtime_dir(root), root / "runtime")
            self.assertEqual(hi.version_path(root), root / "version.json")

    def test_source_manifest_excludes_tests_and_is_stable(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = _make_source(Path(tmp))
            manifest = hi.build_source_manifest(src)
            self.assertNotIn("test_should_not_copy.py", manifest["files"])
            self.assertNotIn("ignored.py", manifest["files"])
            self.assertEqual(
                sorted(manifest["files"]), ["host_cli.py", "host_daemon.py", "host_protocol.py", "host_service.py"]
            )
            self.assertEqual(manifest["runtime_version"], hi.RUNTIME_VERSION)
            self.assertEqual(manifest["protocol_version"], proto.PROTOCOL_VERSION)
            again = hi.build_source_manifest(src)
            self.assertEqual(manifest["digest"], again["digest"])
            (src / "host_cli.py").write_text("print('changed')\n", encoding="utf-8")
            changed = hi.build_source_manifest(src)
            self.assertNotEqual(manifest["digest"], changed["digest"])

            (src / "host_protocol.py").unlink()
            with self.assertRaises(hi.InstallError) as ctx:
                hi.build_source_manifest(src)
            self.assertEqual(ctx.exception.code, "source_incomplete")

    def test_task_xml_logon_highest_restart_and_signature(self):
        spec = {
            "name": hi.TASK_NAME,
            "user": "DOM\\user",
            "command": r"C:\Python\pythonw.exe",
            "arguments": 'C:\\rt\\host_daemon.py --data-dir "C:\\a&b"',
            "script": r"C:\rt\host_daemon.py",
            "data_dir": r"C:\data",
            "working_dir": r"C:\rt",
            "signature": "sig",
        }
        xml_text = hi.build_task_xml(spec)
        self.assertIn("<LogonTrigger>", xml_text)
        self.assertIn("<RunLevel>HighestAvailable</RunLevel>", xml_text)
        self.assertIn("<LogonType>InteractiveToken</LogonType>", xml_text)
        self.assertIn("<RestartOnFailure>", xml_text)
        self.assertIn("<MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>", xml_text)
        self.assertIn("<Hidden>true</Hidden>", xml_text)
        self.assertIn("<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>", xml_text)
        self.assertIn("C:\\a&amp;b", xml_text)
        self.assertIn(f"<WorkingDirectory>{hi.runtime_dir(Path('C:\\\\rt'))}</WorkingDirectory>".replace(
            str(hi.runtime_dir(Path("C:\\rt"))), "C:\\rt"), xml_text)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(hi, "_task_python", return_value=r"C:\Python\pythonw.exe"):
                spec_a = hi._task_definition(root, root / "data")
                spec_b = hi._task_definition(root, root / "other-data")
            self.assertNotEqual(spec_a["signature"], spec_b["signature"])
            self.assertEqual(spec_a["working_dir"], str(hi.runtime_dir(root)))
            self.assertTrue(spec_a["arguments"].startswith(hi.subprocess.list2cmdline([spec_a["script"]])))

    def test_interpreter_warning_flags_unstable_paths(self):
        # F3: 易变路径 .venv / uv/python / uv/cache 全部告警(含 Windows 与 POSIX 形态)
        self.assertTrue(hi.interpreter_warning(r"C:\repo\.venv\Scripts\pythonw.exe"))
        self.assertTrue(hi.interpreter_warning("/home/u/.venv/bin/python3"))
        self.assertIn("易被重建", hi.interpreter_warning(r"C:\Users\u\AppData\Roaming\uv\python\cpython-3.13\python.exe"))
        self.assertIn("易被重建", hi.interpreter_warning(r"C:\Users\u\AppData\Roaming\uv\cache\python-3.13\python.exe"))
        # 受保护的绝对路径不告警
        self.assertEqual(hi.interpreter_warning(r"C:\Program Files\Python313\pythonw.exe"), "")
        self.assertEqual(hi.interpreter_warning(""), "")

    def test_interpreter_warning_flags_user_writable(self):
        # F1: 当前用户可写根(只读 env 比较, 不扫描目录)下的解释器告警; 受保护根不告警。
        env = {
            "LOCALAPPDATA": r"C:\Users\u\AppData\Local",
            "APPDATA": r"C:\Users\u\AppData\Roaming",
            "USERPROFILE": r"C:\Users\u",
        }
        writable = hi.interpreter_warning(
            r"C:\Users\u\AppData\Local\Python\pythoncore-3.14\pythonw.exe", env
        )
        self.assertIn("当前用户可写", writable)
        self.assertIn("HighestAvailable", writable)
        self.assertIn("提权执行", writable)
        self.assertEqual(
            hi.interpreter_warning(r"C:\Program Files\Python313\pythonw.exe", env), ""
        )
        # 裸命令名无绝对路径, 不构成可写路径
        self.assertEqual(hi.interpreter_warning("pythonw.exe", env), "")
        # F1 与 F3 叠加: uv 路径既落在可写根又是易变路径, 两条告警并存、互不吞
        both = hi.interpreter_warning(r"C:\Users\u\AppData\Roaming\uv\python\cpython-3.13\python.exe", env)
        self.assertIn("易被重建", both)
        self.assertIn("当前用户可写", both)
        self.assertIn("HighestAvailable", both)
        # 不扫描/枚举: 用户可写根变量为空时同样前缀路径不告警
        self.assertEqual(
            hi.interpreter_warning(r"C:\Users\u\AppData\Local\Python\pythonw.exe", {}), ""
        )
        # F8: HOME 变量 + POSIX 形态路径(用户可写根)也要命中; 显式 elevated_task=True 才输出提权告警
        posix_env = {"HOME": "/home/u"}
        posix_writable = hi.interpreter_warning(
            "/home/u/.local/bin/python3", posix_env, elevated_task=True
        )
        self.assertIn("当前用户可写", posix_writable)
        self.assertIn("HighestAvailable", posix_writable)
        # 受保护的 /usr/bin/python3 不落在 HOME 根下, 不告警
        self.assertEqual(
            hi.interpreter_warning("/usr/bin/python3", posix_env, elevated_task=True), ""
        )

    def test_task_python_returns_absolute_path(self):
        with mock.patch.object(hi, "IS_WINDOWS", True):
            command = hi._task_python()
        _assert_absolute_base_prefix_python(self, command)
        # POSIX 优先 base_prefix/bin/python3, 校验绝对路径与 is_file
        with mock.patch.object(hi, "IS_WINDOWS", False):
            command = hi._task_python()
        self.assertTrue(os.path.isabs(command))
        self.assertTrue(os.path.isfile(command))

    def test_task_python_posix_prefers_base_prefix_bin(self):
        # F2: POSIX 优先 base_prefix/bin/python3(含版本化候选), sys.executable 指向 clone venv 也不取;
        # 全部找不到时才回退 sys.executable。
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "base"
            bindir = base / "bin"
            bindir.mkdir(parents=True)
            venv_executable = str(Path(tmp) / ".venv" / "bin" / "python3")

            # 版本化候选 pythonX.Y(如 python3.14)优先命中
            versioned = bindir / f"python{sys.version_info.major}.{sys.version_info.minor}"
            versioned.write_bytes(b"")
            with mock.patch.object(hi.sys, "base_prefix", str(base)), \
                    mock.patch.object(hi.sys, "executable", venv_executable), \
                    mock.patch.object(hi, "IS_WINDOWS", False):
                command = hi._task_python()
            self.assertEqual(command, str(versioned))
            self.assertNotEqual(command, venv_executable)

            # 无版本化时取 pythonX(major=3 即 python3), 再退 python3
            versioned.unlink()
            major = bindir / f"python{sys.version_info.major}"
            major.write_bytes(b"")
            with mock.patch.object(hi.sys, "base_prefix", str(base)), \
                    mock.patch.object(hi.sys, "executable", venv_executable), \
                    mock.patch.object(hi, "IS_WINDOWS", False):
                self.assertEqual(hi._task_python(), str(major))
            major.unlink()
            plain = bindir / "python3"
            plain.write_bytes(b"")
            with mock.patch.object(hi.sys, "base_prefix", str(base)), \
                    mock.patch.object(hi.sys, "executable", venv_executable), \
                    mock.patch.object(hi, "IS_WINDOWS", False):
                self.assertEqual(hi._task_python(), str(plain))

            # bin 下全无候选: 回退 sys.executable 绝对路径(此处造一个真实存在的文件)
            plain.unlink()
            fallback = Path(tmp) / "fallback-python3"
            fallback.write_bytes(b"")
            with mock.patch.object(hi.sys, "base_prefix", str(base)), \
                    mock.patch.object(hi.sys, "executable", str(fallback)), \
                    mock.patch.object(hi, "IS_WINDOWS", False):
                command = hi._task_python()
            self.assertEqual(command, str(fallback))

            # F7: bin 下全无候选且 sys.executable 指向不存在文件 -> 明确抛 interpreter_missing
            missing = Path(tmp) / "gone-python3"
            with mock.patch.object(hi.sys, "base_prefix", str(base)), \
                    mock.patch.object(hi.sys, "executable", str(missing)), \
                    mock.patch.object(hi, "IS_WINDOWS", False):
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._task_python()
            self.assertEqual(ctx.exception.code, "interpreter_missing")

    def test_task_definition_command_is_absolute_base_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(hi, "IS_WINDOWS", True):
                spec = hi._task_definition(root, root / "data")
            command = str(spec["command"])
            _assert_absolute_base_prefix_python(self, command)
            self.assertEqual(spec["working_dir"], str(hi.runtime_dir(root)))
            xml = hi.build_task_xml(spec)
            expected_command_xml = hi.xml_escape(hi.subprocess.list2cmdline([command]))
            self.assertIn(f"<Command>{expected_command_xml}</Command>", xml)

    def test_task_python_windows_prefers_pythonw_not_venv_executable(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "base"
            base.mkdir()
            (base / "pythonw.exe").write_bytes(b"")
            # 模拟从 clone venv 运行: sys.executable 指向 .venv, base_prefix 指向系统 Python
            venv_executable = str(Path(tmp) / ".venv" / "Scripts" / "python.exe")
            with mock.patch.object(hi.sys, "base_prefix", str(base)), \
                    mock.patch.object(hi.sys, "executable", venv_executable), \
                    mock.patch.object(hi, "IS_WINDOWS", True):
                command = hi._task_python()
            self.assertEqual(command, str(base / "pythonw.exe"))
            self.assertNotEqual(command, venv_executable)

            # 无 pythonw.exe 时回退 python.exe, 仍不等于 venv 的 sys.executable
            (base / "pythonw.exe").unlink()
            (base / "python.exe").write_bytes(b"")
            with mock.patch.object(hi.sys, "base_prefix", str(base)), \
                    mock.patch.object(hi.sys, "executable", venv_executable), \
                    mock.patch.object(hi, "IS_WINDOWS", True):
                command = hi._task_python()
            self.assertEqual(command, str(base / "python.exe"))
            self.assertNotEqual(command, venv_executable)

            # 两者都不存在: 明确 interpreter_missing
            (base / "python.exe").unlink()
            with mock.patch.object(hi.sys, "base_prefix", str(base)), \
                    mock.patch.object(hi, "IS_WINDOWS", True):
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._task_python()
            self.assertEqual(ctx.exception.code, "interpreter_missing")


class InstallFlowTest(InstallFlowBase):
    def test_install_fresh_deploys_via_apply_marker_and_task(self):
        result = self.install()
        launcher_dir = hi.runtime_dir(self.root)
        version_dir = self.active_dir()
        self.assertTrue(result["runtime_changed"])
        self.assertTrue(result["task_registered"])
        self.assertFalse(result["task_skipped"])
        self.assertEqual(result["daemon_start_attempted"], True)
        self.assertEqual(result["daemon_started"], True)
        self.assertEqual(result["daemon_running"], True)
        self.assertEqual(self.start_calls, 1)
        # 固定启动器目录只放薄启动器, 完整运行时落在活动版本目录
        self.assertEqual(sorted(p.name for p in launcher_dir.iterdir()), [hi.LAUNCHER_FILENAME])
        self.assertEqual(
            sorted(p.name for p in version_dir.glob("*.py")),
            ["host_cli.py", "host_daemon.py", "host_protocol.py", "host_service.py"],
        )
        self.assertEqual((version_dir / "host_daemon.py").read_text(encoding="utf-8"), "print('daemon')\n")
        marker = self.marker()
        self.assertEqual(marker["runtime_version"], hi.RUNTIME_VERSION)
        self.assertEqual(marker["data_dir"], str(self.data))
        self.assertTrue(marker["task_signature"])
        self.assertEqual(len(self.xmls), 1)
        self.assertIn("<RunLevel>HighestAvailable</RunLevel>", self.xmls[0])
        # 提权侧顺序: 版本目录 ACL 加固先于任务注册
        self.assertIn("register", self.order)
        self.assertGreater(self.acl_calls, 0)
        # 版本目录 ACL 加固先于任务注册(注册确认后回写 marker 的 ACL 加固可排在 register 之后)
        self.assertLess(self.order.index("acl"), self.order.index("register"))
        # 暂存目录与错误文件都已清理
        leftovers = [p.name for p in hi.versions_dir(self.root).iterdir() if p.name.startswith(hi.STAGE_PREFIX)]
        self.assertEqual(leftovers, [])
        self.assertEqual(list(self.root.glob(".install-error.*")), [])

    def test_install_repeat_is_idempotent_no_rewrite_no_uac(self):
        first = self.install()
        marker_before = self.marker()
        stamp_before = marker_before["updated_at"]
        self.acl_calls = 0
        self.xmls.clear()
        self.order.clear()
        self.elevated_calls = 0

        second = self.install()
        self.assertFalse(second["runtime_changed"])
        self.assertFalse(second["task_changed"])
        self.assertFalse(second["task_registered"])
        self.assertFalse(second["daemon_start_attempted"])
        self.assertEqual(self.acl_calls, 0)
        self.assertEqual(self.xmls, [])
        self.assertEqual(self.elevated_calls, 0)
        self.assertEqual(self.start_calls, 1)
        self.assertEqual(self.marker()["updated_at"], stamp_before)
        self.assertEqual(second["previous_version"], first["runtime_version"])

    def test_install_idempotent_starts_stopped_daemon(self):
        self.install()
        self.running = False
        self.start_calls = 0
        result = self.install()
        self.assertFalse(result["runtime_changed"])
        self.assertTrue(result["daemon_start_attempted"])
        self.assertTrue(result["daemon_started"])
        self.assertTrue(result["daemon_running"])
        self.assertEqual(self.start_calls, 1)

    def test_install_upgrade_replaces_runtime_keeps_task(self):
        first = self.install()
        installed_at = self.marker()["installed_at"]
        self.bump_source()
        self.xmls.clear()
        result = self.install()
        self.assertTrue(result["runtime_changed"])
        self.assertFalse(result["task_changed"])
        self.assertFalse(result["task_registered"])
        self.assertEqual(self.xmls, [])
        self.assertEqual(
            (self.active_dir() / "host_daemon.py").read_text(encoding="utf-8"), "print('daemon v2')\n"
        )
        marker = self.marker()
        self.assertEqual(marker["installed_at"], installed_at)
        self.assertEqual(marker["files"]["host_daemon.py"]["sha256"],
                         hi.build_source_manifest(self.src)["files"]["host_daemon.py"]["sha256"])
        self.assertEqual(first["runtime_version"], result["runtime_version"])

    def test_install_version_upgrade_from_older_marker(self):
        with mock.patch.object(hi, "RUNTIME_VERSION", "0.9.0"):
            self.install()
        result = self.install()
        self.assertEqual(result["previous_version"], "0.9.0")
        self.assertTrue(result["runtime_changed"])
        self.assertEqual(self.marker()["runtime_version"], hi.RUNTIME_VERSION)

    def test_install_task_signature_change_reregisters(self):
        self.install()
        self.xmls.clear()
        with mock.patch.object(hi, "_task_python", return_value=r"C:\other\pythonw.exe"):
            result = self.install()
        self.assertFalse(result["runtime_changed"])
        self.assertTrue(result["task_changed"])
        self.assertTrue(result["task_registered"])
        self.assertEqual(len(self.xmls), 1)
        marker = self.marker()
        self.assertEqual(marker["task"]["command"], r"C:\other\pythonw.exe")
        self.assertTrue(marker["task_signature"])

    def test_install_refuses_downgrade_and_force_overrides(self):
        with mock.patch.object(hi, "RUNTIME_VERSION", "9.9.9"):
            self.install()
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "downgrade_refused")
        self.assertEqual(self.marker()["runtime_version"], "9.9.9")
        forced = self.install(force=True)
        self.assertEqual(forced["previous_version"], "9.9.9")
        self.assertEqual(self.marker()["runtime_version"], hi.RUNTIME_VERSION)

    def test_install_corrupt_or_unversioned_runtime_refused(self):
        runtime = hi.runtime_dir(self.root)
        runtime.mkdir(parents=True)
        (runtime / "keep.py").write_text("keep\n", encoding="utf-8")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertTrue((runtime / "keep.py").is_file())

        hi.version_path(self.root).write_text("{not json", encoding="utf-8")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")

        hi.version_path(self.root).write_text(
            json.dumps({"schema": 2, "runtime_version": "1.0.0", "protocol_version": 1, "files": {}}),
            encoding="utf-8",
        )
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "unsupported_install_version")

    def test_install_daemon_running_guard_stops_or_blocks(self):
        self.install()
        self.bump_source()
        self.running = True
        self.stop_releases = False
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "daemon_running")
        # 版本目录事务只由提权侧停旧 daemon 一次; 停不掉即回切指针
        self.assertEqual(self.stop_calls, 1)
        self.assertEqual(self.terminate_calls, 1)
        self.assertEqual(
            (self.active_dir() / "host_daemon.py").read_text(encoding="utf-8"), "print('daemon')\n"
        )
        self.stop_releases = True
        self.running = True
        result = self.install()
        self.assertTrue(result["runtime_changed"])
        self.assertTrue(result["daemon_stopped"])
        self.assertEqual(
            (self.active_dir() / "host_daemon.py").read_text(encoding="utf-8"), "print('daemon v2')\n"
        )

    def test_install_parent_prestop_failure_delegates_stop_to_elevated(self):
        """F1: 非提权父进程停不掉 High IL daemon 时不直接失败, 由提权侧改文件前停掉后安装成功。"""
        self.install()
        self.bump_source()
        self.running = True
        self.stop_releases = True
        with mock.patch.object(hi, "_try_stop_daemon_for_change", return_value=False):
            result = self.install()
        self.assertTrue(result["runtime_changed"])
        self.assertEqual(result["task_state"], "present")
        # 仅提权侧停过一次; 装完重新拉起
        self.assertEqual(self.stop_calls, 1)
        self.assertTrue(self.running)
        self.assertEqual(
            (self.active_dir() / "host_daemon.py").read_text(encoding="utf-8"), "print('daemon v2')\n"
        )

    def test_install_blocks_foreign_daemon_without_task(self):
        self.running = True
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "daemon_running")
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertEqual(self.stop_calls, 0)

    def test_install_task_absent_daemon_self_heals(self):
        """复现旧版半卸载态(task=absent + runtime=outdated + daemon 在线): 不再自锁, 自愈重装。"""
        self.install()
        self.bump_source()
        self.task_state = "absent"
        self.running = True
        self.terminate_result = True
        result = self.install()
        self.assertTrue(result["runtime_changed"])
        self.assertTrue(result["task_registered"])
        self.assertTrue(result["daemon_stopped"])
        self.assertEqual(self.terminate_calls, 1)
        self.assertEqual(self.task_state, "present")
        self.assertTrue(self.running)
        self.assertEqual(
            (self.active_dir() / "host_daemon.py").read_text(encoding="utf-8"), "print('daemon v2')\n"
        )

    def test_install_uac_declined_keeps_nothing_for_retry(self):
        self.elevated = False
        self.elevated_rc = (1223, "UAC 提权被取消")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "uac_declined")
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertIsNone(self.marker())
        self.elevated_rc = None
        result = self.install()
        self.assertTrue(result["runtime_changed"])
        self.assertIsNotNone(self.marker())

    def test_install_payload_carries_hashes_and_xml_to_child(self):
        self.elevated = False
        seen: list[dict] = []
        real_main = hi.main

        def _spy(args, **kwargs):
            self.elevated_calls += 1
            seen.append(hi.decode_payload(args[-1]))
            with contextlib.redirect_stderr(io.StringIO()):
                rc = real_main([hi.ELEVATED_APPLY_FLAG, args[-1]])
            return rc, ""

        with mock.patch.object(hi, "_run_elevated", side_effect=_spy):
            self.install()
        self.assertEqual(len(seen), 1)
        payload = seen[0]
        self.assertEqual(payload["action"], "install")
        self.assertEqual(payload["root"], str(self.root))
        manifest = hi.build_source_manifest(self.src)
        self.assertEqual(payload["files"], {k: v["sha256"] for k, v in manifest["files"].items()})
        self.assertIn("<RunLevel>HighestAvailable</RunLevel>", payload["xml"])
        self.assertTrue(host_state.is_within_root(str(self.root), payload["staged_dir"]))
        # F13: Windows 下始终置 stop_daemon, 由提权侧自行探测(防 UAC 窗口内任务被拉起)
        self.assertTrue(payload["stop_daemon"])
        self.assertEqual(payload["layout"], "versioned")
        self.assertTrue(payload["version_name"])
        self.assertEqual(payload["previous_name"], "")
        spec = hi._task_definition(self.root, self.data)
        self.assertEqual(payload["task_signature"], spec["signature"])
        expected_task = {
            "name": spec["name"], "user": spec["user"], "command": spec["command"],
            "arguments": spec["arguments"], "script": spec["script"],
            "data_dir": spec["data_dir"], "working_dir": spec["working_dir"],
        }
        self.assertEqual(set(payload["task"]), set(expected_task))
        self.assertEqual(payload["task"], expected_task)

    def test_install_payload_stop_daemon_flag_when_daemon_running(self):
        """F8: 升级时 daemon 在线 -> 载荷 stop_daemon=true 且 task_exists 如实传递。"""
        self.install()
        self.bump_source()
        self.running = True
        self.stop_releases = True
        self.elevated = False
        seen: list[dict] = []
        real_main = hi.main

        def _spy(args, **kwargs):
            self.elevated_calls += 1
            seen.append(hi.decode_payload(args[-1]))
            with contextlib.redirect_stderr(io.StringIO()):
                rc = real_main([hi.ELEVATED_APPLY_FLAG, args[-1]])
            return rc, ""

        with mock.patch.object(hi, "_run_elevated", side_effect=_spy):
            self.install()
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0]["stop_daemon"])
        self.assertTrue(seen[0]["task_exists"])

    def test_install_elevated_uses_absolute_python_command(self):
        self.elevated = False
        seen: list[list[str]] = []
        real_main = hi.main

        def _spy(args, **kwargs):
            seen.append(list(args))
            with contextlib.redirect_stderr(io.StringIO()):
                rc = real_main([hi.ELEVATED_APPLY_FLAG, args[-1]])
            return rc, ""

        with mock.patch.object(hi, "_run_elevated", side_effect=_spy):
            self.install()
        self.assertEqual(len(seen), 1)
        _assert_absolute_base_prefix_python(self, seen[0][0])

    def test_install_elevated_timeout_reports_and_not_registered(self):
        self.elevated = False
        self.elevated_rc = (124, "提权命令等待超时")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "elevate_failed")
        self.assertIsNone(self.marker())

    def test_install_task_query_failure_stops_install(self):
        self.task_state = "unknown"
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "task_query_failed")
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertEqual(self.elevated_calls, 0)

    def test_install_task_absent_after_register_raises(self):
        self.register_effect = False
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "task_register_failed")
        self.assertFalse(hi.current_path(self.root).exists())
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertIsNone(self.marker())
        versions = [p for p in hi.versions_dir(self.root).iterdir() if hi._VERSION_DIR_RE.fullmatch(p.name)]
        self.assertEqual(len(versions), 1)
        marker = hi._parse_version_marker(versions[0] / hi.VERSION_FILENAME)
        self.assertEqual(marker["task_signature"], "")

    def test_install_register_failure_propagates_and_marker_unwritten(self):
        self.register_error = hi.InstallError("task_register_failed", "schtasks 拒绝")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "task_register_failed")
        self.assertIsNone(self.marker())

    def test_install_marker_update_accepts_unknown_after_register(self):
        """注册后任务状态 unknown 仍按旧契约回写 task 定义与签名。"""
        def _register_unknown(xml_text):
            self.order.append("register")
            self.xmls.append(xml_text)
            self.task_state = "unknown"

        with mock.patch.object(hi, "_register_task_xml", side_effect=_register_unknown):
            result = self.install()
        self.assertTrue(result["task_changed"])
        self.assertTrue(result["task_registered"])
        spec = hi._task_definition(self.root, self.data)
        marker = self.marker()
        expected_task = {
            "name": spec["name"], "user": spec["user"], "command": spec["command"],
            "arguments": spec["arguments"], "script": spec["script"],
            "data_dir": spec["data_dir"], "working_dir": spec["working_dir"],
        }
        self.assertEqual(set(marker["task"]), set(expected_task))
        self.assertEqual(marker["task"], expected_task)
        self.assertEqual(marker["task_signature"], spec["signature"])

    def test_install_marker_update_failure_rolls_back_and_restarts_old_daemon(self):
        """注册确认后回写 marker 失败: 事务回切指针并重启旧 daemon, 旧 marker 不变。"""
        self.install()
        old_name = hi.read_current(self.root)
        old_marker = self.marker()
        self.start_calls = 0
        self.bump_source()
        with mock.patch.object(hi, "_task_python", return_value=r"C:\other\pythonw.exe"):
            with mock.patch.object(
                hi, "_update_version_marker_task",
                side_effect=hi.InstallError("marker_write_failed", "假回写失败"),
            ):
                with self.assertRaises(hi.InstallError) as ctx:
                    self.install()
        self.assertEqual(ctx.exception.code, "marker_write_failed")
        self.assertEqual(hi.read_current(self.root), old_name)
        self.assertEqual(self.marker()["task_signature"], old_marker["task_signature"])
        self.assertEqual(self.marker()["task"], old_marker["task"])
        self.assertEqual(self.start_calls, 1)
        self.assertTrue(self.running)

    def test_update_version_marker_task_missing_marker_raises_corrupt_install(self):
        self.install()
        name = hi.read_current(self.root)
        (hi.version_dir(self.root, name) / hi.VERSION_FILENAME).unlink()
        spec = hi._task_definition(self.root, self.data)
        with self.assertRaises(hi.InstallError) as ctx:
            hi._update_version_marker_task(self.root, name, spec, spec["signature"])
        self.assertEqual(ctx.exception.code, "corrupt_install")

    def test_update_version_marker_task_write_or_acl_failure_raises_marker_write_failed(self):
        self.install()
        name = hi.read_current(self.root)
        spec = hi._task_definition(self.root, self.data)
        with mock.patch.object(hi.host_state, "atomic_write_json", side_effect=OSError("disk full")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._update_version_marker_task(self.root, name, spec, spec["signature"])
        self.assertEqual(ctx.exception.code, "marker_write_failed")
        with mock.patch.object(hi, "_apply_protected_acl", side_effect=hi.InstallError("acl_failed", "假失败")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._update_version_marker_task(self.root, name, spec, spec["signature"])
        self.assertEqual(ctx.exception.code, "marker_write_failed")

    def test_deploy_reuse_normalizes_marker_task_and_signature(self):
        """同名自洽版本目录复用时, 对齐上次失败遗留 marker 的 task/task_signature。"""
        self.install()
        name = hi.read_current(self.root)
        target = hi.version_dir(self.root, name)
        marker = hi.read_active_version_marker(self.root)
        marker["task"]["command"] = r"C:\stale\pythonw.exe"
        marker["task_signature"] = ""
        hi.host_state.atomic_write_json(target / hi.VERSION_FILENAME, marker)
        stage = self.base / "reuse-stage"
        stage.mkdir()
        manifest = hi.build_source_manifest(self.src)
        for fname in manifest["files"]:
            (stage / fname).write_bytes((self.src / fname).read_bytes())
        files = {fname: meta["sha256"] for fname, meta in manifest["files"].items()}
        spec = hi._task_definition(self.root, self.data)
        now = hi._now_iso()
        result = hi._deploy_version_dir(
            self.root, stage, files, name, spec,
            now=now, installed_at=now, data_dir=self.data, task_signature=spec["signature"],
        )
        self.assertEqual(result, target)
        updated = hi.read_active_version_marker(self.root)
        expected_task = {
            "name": spec["name"], "user": spec["user"], "command": spec["command"],
            "arguments": spec["arguments"], "script": spec["script"],
            "data_dir": spec["data_dir"], "working_dir": spec["working_dir"],
        }
        self.assertEqual(set(updated["task"]), set(expected_task))
        self.assertEqual(updated["task"], expected_task)
        self.assertEqual(updated["task_signature"], spec["signature"])
        self.assertEqual(updated["installed_at"], marker["installed_at"])

    def test_update_version_marker_task_rejects_links_and_guard_failure(self):
        """回写入口链接/身份守卫: versions/目标版本目录/marker 为链接或固定句柄复核失败均 unsafe_path。"""
        self.install()
        name = hi.read_current(self.root)
        versions = hi.versions_dir(self.root)
        target = hi.version_dir(self.root, name)
        marker_path = target / hi.VERSION_FILENAME
        before = marker_path.read_text(encoding="utf-8")
        spec = hi._task_definition(self.root, self.data)
        for label, link_path in (("versions", versions), ("target", target), ("marker", marker_path)):
            with self.subTest(case=label), \
                    mock.patch.object(
                        hi, "_is_link_or_junction",
                        side_effect=lambda p, link_path=link_path: Path(p) == link_path,
                    ):
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._update_version_marker_task(self.root, name, spec, "sig")
                self.assertEqual(ctx.exception.code, "unsafe_path")
                self.assertEqual(marker_path.read_text(encoding="utf-8"), before)
        with mock.patch.object(
            hi, "_pinned_versions_guard",
            side_effect=hi.InstallError("unsafe_path", "假固定句柄复核失败"),
        ):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._update_version_marker_task(self.root, name, spec, "sig")
            self.assertEqual(ctx.exception.code, "unsafe_path")
            self.assertEqual(marker_path.read_text(encoding="utf-8"), before)

    def test_install_non_windows_skips_task(self):
        with mock.patch.object(hi, "IS_WINDOWS", False):
            result = self.install()
        self.assertTrue(result["runtime_changed"])
        self.assertTrue(result["task_skipped"])
        self.assertEqual(result["task_skip_reason"], "unsupported_os")
        self.assertFalse(result["task_registered"])
        self.assertFalse(result["daemon_start_attempted"])
        self.assertEqual(self.xmls, [])
        self.assertEqual(self.start_calls, 0)
        self.assertTrue(hi.runtime_dir(self.root).is_dir())
        self.assertEqual(self.marker()["task_signature"], "")

    def test_install_posix_home_python_no_elevation_warning(self):
        # F6: POSIX 计划任务被跳过(task_skipped), HOME/pyenv 下解释器不得误报 HighestAvailable 提权;
        # 只有易变路径告警可保留, 且 env 必须真正传入才能参与用户可写判定。
        with mock.patch.object(hi, "IS_WINDOWS", False), \
                mock.patch.object(hi, "_task_python", return_value="/home/u/.local/bin/python3"), \
                mock.patch.dict(self.env, {"HOME": "/home/u"}):
            result = self.install()
        self.assertTrue(result["task_skipped"])
        warning = result["interpreter_warning"]
        self.assertNotIn("HighestAvailable", warning)
        self.assertNotIn("提权执行", warning)
        self.assertNotIn("当前用户可写", warning)
        # 同一路径在真实提权任务面(elevated_task=True)下仍会告警, 证明门禁而非判定逻辑被关掉
        self.assertIn("当前用户可写", hi.interpreter_warning(
            "/home/u/.local/bin/python3", {"HOME": "/home/u"}, elevated_task=True
        ))

    def test_install_lock_timeout_maps_error(self):
        with mock.patch.object(hi.host_state, "FileLock", _FailingLock):
            with self.assertRaises(hi.InstallError) as ctx:
                self.install()
        self.assertEqual(ctx.exception.code, "lock_timeout")

    def test_install_acl_failure_keeps_old_runtime_and_skips_task(self):
        """F16: 加固失败必须落在切换指针之前 —— 旧活动版本原样、不注册任务、标记不变。"""
        self.install()
        marker_before = self.marker()
        old_dir = self.active_dir()
        self.bump_source()
        self.acl_ok = False
        self.xmls.clear()
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "acl_failed")
        self.assertEqual(
            (old_dir / "host_daemon.py").read_text(encoding="utf-8"), "print('daemon')\n"
        )
        self.assertEqual(self.active_dir(), old_dir)
        self.assertEqual(self.xmls, [], "加固失败时不得注册最高权限任务")
        self.assertEqual(self.marker(), marker_before, "加固失败不得改写版本标识")
        leftovers = [p.name for p in hi.versions_dir(self.root).iterdir() if p.name.startswith(hi.STAGE_PREFIX)]
        self.assertEqual(leftovers, [])


class UninstallFlowTest(InstallFlowBase):
    def test_uninstall_removes_task_runtime_preserves_data(self):
        self.install()
        self.place_data()
        result = self.uninstall()
        self.assertTrue(result["task_removed"])
        self.assertTrue(result["runtime_removed"])
        self.assertTrue(result["marker_removed"])
        self.assertEqual(result["data_state"], "preserved")
        self.assertEqual(result["task_state"], "absent")
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertFalse(hi.version_path(self.root).exists())
        self.assertTrue((self.data / "sessions" / "sessions.txt").is_file())
        again = self.uninstall()
        self.assertFalse(again["task_removed"])
        self.assertFalse(again["runtime_removed"])

    def test_uninstall_keeps_lock_file(self):
        self.install()
        lock_file = self.root / hi.LOCK_FILENAME
        self.uninstall()
        self.assertTrue(lock_file.exists(), "卸载不得删除安装锁文件(会破坏并发互斥)")

    def test_uninstall_purge_data_only_known_subdirs(self):
        self.install()
        self.place_data()
        result = self.uninstall(purge_data=True)
        self.assertEqual(result["data_state"], "purged")
        self.assertEqual(len(result["purged_dirs"]), 3)
        for name in ("sessions", "jobs", "logs"):
            self.assertFalse((self.data / name).exists(), name)
        self.assertTrue((self.data / "other.txt").is_file())

    def test_uninstall_purge_refused_outside_data_dir(self):
        self.install()
        hi.current_path(self.root).write_text("bad-name\n", encoding="utf-8")
        outside = self.base / "outside-data"
        (outside / "sessions").mkdir(parents=True)
        with self.assertRaises(hi.InstallError) as ctx:
            hi.uninstall(str(self.root), environ={"COMMANDS_HOST_DATA_DIR": str(outside)}, purge_data=True)
        self.assertEqual(ctx.exception.code, "purge_refused")
        self.assertTrue((outside / "sessions").is_dir())
        self.assertTrue(hi.runtime_dir(self.root).is_dir())

    def test_uninstall_daemon_guard_stops_or_blocks(self):
        self.install()
        self.running = True
        self.stop_releases = False
        with self.assertRaises(hi.InstallError) as ctx:
            self.uninstall()
        self.assertEqual(ctx.exception.code, "daemon_running")
        self.assertTrue(hi.runtime_dir(self.root).is_dir())
        self.stop_releases = True
        result = self.uninstall()
        self.assertTrue(result["task_removed"])
        self.assertFalse(hi.runtime_dir(self.root).exists())

    def test_uninstall_blocks_foreign_daemon(self):
        self.install()
        self.delete_calls = 0
        self.task_state = "absent"
        self.running = True
        with self.assertRaises(hi.InstallError) as ctx:
            self.uninstall()
        self.assertEqual(ctx.exception.code, "daemon_running")
        self.assertTrue(hi.runtime_dir(self.root).is_dir())

    def test_uninstall_task_query_failure_stops_uninstall(self):
        self.install()
        self.task_state = "unknown"
        with self.assertRaises(hi.InstallError) as ctx:
            self.uninstall()
        self.assertEqual(ctx.exception.code, "task_query_failed")
        self.assertTrue(hi.runtime_dir(self.root).is_dir())
        self.assertEqual(self.delete_calls, 0)

    def test_uninstall_non_windows_skips_task(self):
        self.install()
        with mock.patch.object(hi, "IS_WINDOWS", False):
            result = self.uninstall()
        self.assertEqual(result["task_state"], "unsupported")
        self.assertFalse(result["task_removed"])
        self.assertTrue(result["runtime_removed"])
        self.assertFalse(hi.runtime_dir(self.root).exists())

    def test_uninstall_rename_locked_rolls_back_and_restarts_daemon(self):
        """删 runtime 遇 WinError 32(文件被占): 提交点之前失败 -> 回滚 + 恢复任务运行态, 无半卸载态。"""
        self.install()
        runtime = hi.runtime_dir(self.root)
        marker_before = self.marker()
        starts_before = self.start_calls
        self.running = True
        self.stop_releases = True
        real_rename = os.rename

        def _locked(src, dst, *args, **kwargs):
            if Path(src) == runtime:
                raise _winerror_oserror(32, "另一个程序正在使用此文件, 进程无法访问")
            return real_rename(src, dst, *args, **kwargs)

        with mock.patch.object(hi.os, "rename", side_effect=_locked):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "remove_failed")
        self.assertIn("删除失败", str(ctx.exception))
        self.assertTrue(runtime.is_dir())
        self.assertEqual(self.marker(), marker_before)
        self.assertEqual(self.task_state, "present")
        self.assertTrue(self.running, "回滚后应恢复任务运行态")
        self.assertEqual(self.start_calls, starts_before + 1)
        leftovers = [p.name for p in self.root.iterdir() if ".uninstalling." in p.name]
        self.assertEqual(leftovers, [])

    def test_uninstall_task_delete_failure_rolls_back_runtime_and_marker(self):
        self.install()
        runtime = hi.runtime_dir(self.root)
        marker_before = self.marker()
        with mock.patch.object(hi, "_delete_task", side_effect=hi.InstallError("task_delete_failed", "schtasks 拒绝")):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "task_delete_failed")
        self.assertTrue(runtime.is_dir())
        self.assertEqual(self.marker(), marker_before)
        self.assertEqual(self.task_state, "present")
        leftovers = [p.name for p in self.root.iterdir() if ".uninstalling." in p.name]
        self.assertEqual(leftovers, [])

    def test_uninstall_delete_task_still_present_rolls_back(self):
        self.install()
        with mock.patch.object(hi, "_delete_task", return_value=None):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "task_delete_failed")
        self.assertTrue(hi.runtime_dir(self.root).is_dir())
        self.assertTrue(self.marker_path().is_file())
        self.assertEqual(self.task_state, "present")

    def test_uninstall_locked_trash_cleanup_deferred_to_reboot(self):
        self.install()
        runtime = hi.runtime_dir(self.root)
        deferred_paths: list[str] = []
        real_remove = os.remove

        def _remove(path):
            if ".runtime.uninstalling." in str(path):
                raise _winerror_oserror(32, "文件仍被占用")
            return real_remove(path)

        def _schedule(path):
            deferred_paths.append(str(path))
            return True

        with mock.patch.object(hi.os, "remove", side_effect=_remove), \
                mock.patch.object(hi, "_schedule_delete_on_reboot", side_effect=_schedule):
            result = self.uninstall()
        self.assertTrue(result["runtime_removed"])
        self.assertTrue(result["marker_removed"])
        self.assertEqual(self.task_state, "absent")
        self.assertFalse(runtime.exists())
        self.assertFalse(hi.version_path(self.root).exists())
        self.assertTrue(result["cleanup_deferred"])
        self.assertEqual(result["cleanup_residual"], [])
        self.assertTrue(deferred_paths)

    def test_uninstall_cleanup_residual_reported_without_half_state(self):
        self.install()
        runtime = hi.runtime_dir(self.root)
        real_remove = os.remove

        def _remove(path):
            if ".runtime.uninstalling." in str(path):
                raise _winerror_oserror(32, "文件仍被占用")
            return real_remove(path)

        with mock.patch.object(hi.os, "remove", side_effect=_remove), \
                mock.patch.object(hi, "_schedule_delete_on_reboot", return_value=False):
            result = self.uninstall()
        self.assertTrue(result["runtime_removed"])
        self.assertTrue(result["marker_removed"])
        self.assertEqual(self.task_state, "absent")
        self.assertFalse(runtime.exists())
        self.assertFalse(hi.version_path(self.root).exists())
        self.assertEqual(result["cleanup_deferred"], [])
        self.assertTrue(result["cleanup_residual"])

    def test_uninstall_task_absent_daemon_self_heals(self):
        """复现旧版半卸载态(task=absent + runtime/marker 仍在 + daemon 在线): 卸载不再被守卫挡住。"""
        self.install()
        self.task_state = "absent"
        self.running = True
        self.terminate_result = True
        result = self.uninstall()
        self.assertFalse(result["task_removed"])
        self.assertTrue(result["runtime_removed"])
        self.assertTrue(result["marker_removed"])
        self.assertFalse(self.running)
        self.assertEqual(self.terminate_calls, 1)
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertFalse(hi.version_path(self.root).exists())

    def test_uninstall_sweeps_stale_uninstalling_trash(self):
        """F15: 全部 4 类 uninstalling 前缀(含 .current./.versions.)的陈旧退役物均被清扫无残留。"""
        self.install()
        # F30: 硬编码四类前缀字面量, 不依赖实现自身 _uninstall_trash_prefixes() 作 oracle
        stales = []
        for name in (
            ".runtime.uninstalling.old.1", ".current.uninstalling.old.1",
            ".versions.uninstalling.old.1", ".version.json.uninstalling.old.1",
        ):
            stale = self.root / name
            stale.mkdir()
            (stale / "leftover.py").write_text("old\n", encoding="utf-8")
            stales.append(stale)
        result = self.uninstall()
        self.assertTrue(result["runtime_removed"])
        for stale in stales:
            self.assertFalse(stale.exists(), f"陈旧退役物残留: {stale}")
        self.assertEqual([p.name for p in self.root.iterdir() if ".uninstalling." in p.name], [])

    def test_uninstall_apply_stops_daemon_restarted_during_uac(self):
        """UAC 等待窗口内任务被重新拉起: 提权侧改文件前再停一次(含 /End 失效回退定点结束)。"""
        self.install()
        self.running = True
        self.stop_releases = False
        self.terminate_result = True
        self.order.clear()
        payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "uninstall",
            "root": str(self.root),
            "delete_task": True,
            "remove_runtime": True,
            "remove_current": True,
            "remove_versions": True,
            "remove_marker": True,
            "stop_daemon": True,
            "daemon_was_running": True,
        }
        real_rename = os.rename

        def _rename(src, dst, *args, **kwargs):
            self.order.append("rename")
            return real_rename(src, dst, *args, **kwargs)

        with mock.patch.object(hi.os, "rename", side_effect=_rename):
            result = hi.apply_payload(payload)
        self.assertTrue(result["task_removed"])
        self.assertFalse(self.running)
        self.assertEqual(self.terminate_calls, 1)
        # F17: 停 daemon 必须发生在退役 rename 之前
        self.assertIn("stop", self.order)
        self.assertIn("rename", self.order)
        self.assertLess(self.order.index("stop"), self.order.index("rename"))
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertFalse(hi.current_path(self.root).exists())
        self.assertFalse(hi.versions_dir(self.root).exists())
        self.assertEqual(self.task_state, "absent")

    def test_uninstall_parent_prestop_failure_delegates_stop_to_elevated(self):
        """F1: 非提权父进程停不掉 High IL daemon 时不直接失败, 由提权侧改文件前停掉后卸载成功。"""
        self.install()
        self.running = True
        self.stop_releases = True
        with mock.patch.object(hi, "_try_stop_daemon_for_change", return_value=False):
            result = self.uninstall()
        self.assertTrue(result["task_removed"])
        self.assertTrue(result["runtime_removed"])
        self.assertEqual(self.stop_calls, 1)
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertFalse(hi.version_path(self.root).exists())

    def test_uninstall_delete_task_error_but_absent_commits(self):
        """F2: 删除命令报错但复核任务已 absent -> 按已删提交(不回滚出半卸载态)。"""
        self.install()
        runtime = hi.runtime_dir(self.root)

        def _delete_then_raise():
            self.delete_calls += 1
            self.task_state = "absent"
            raise hi.InstallError("task_delete_failed", "schtasks 返回非 0 但任务已不存在")

        err = io.StringIO()
        with mock.patch.object(hi, "_delete_task", side_effect=_delete_then_raise), \
                contextlib.redirect_stderr(err):
            result = self.uninstall()
        self.assertTrue(result["task_removed"])
        self.assertEqual(self.task_state, "absent")
        self.assertFalse(runtime.exists())
        self.assertFalse(hi.version_path(self.root).exists())
        self.assertIn("[WARN]", err.getvalue())

    def test_uninstall_delete_task_error_unknown_rolls_back(self):
        """F2: 删除报错且复核状态 unknown 不得当已删提交 -> 回滚运行时/标识。"""
        self.install()
        runtime = hi.runtime_dir(self.root)
        marker_before = self.marker()

        def _delete_then_unknown():
            self.delete_calls += 1
            self.task_state = "unknown"
            raise hi.InstallError("task_delete_failed", "schtasks 删除报错")

        with mock.patch.object(hi, "_delete_task", side_effect=_delete_then_unknown):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "task_delete_failed")
        self.assertTrue(runtime.is_dir())
        self.assertEqual(self.marker(), marker_before)
        self.assertEqual(self.task_state, "unknown")
        leftovers = [p.name for p in self.root.iterdir() if ".uninstalling." in p.name]
        self.assertEqual(leftovers, [])

    def test_uninstall_delete_task_unknown_without_error_rolls_back(self):
        """F2: 删除未报错但复核 unknown(查询失败) -> 回滚并报 task_query_failed。"""
        self.install()
        runtime = hi.runtime_dir(self.root)

        def _delete_then_unknown():
            self.delete_calls += 1
            self.task_state = "unknown"

        with mock.patch.object(hi, "_delete_task", side_effect=_delete_then_unknown):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "task_query_failed")
        self.assertTrue(runtime.is_dir())
        self.assertTrue(self.marker_path().is_file())
        leftovers = [p.name for p in self.root.iterdir() if ".uninstalling." in p.name]
        self.assertEqual(leftovers, [])

    def test_uninstall_marker_rename_failure_rolls_back_runtime(self):
        """F11: 运行时已退役后活动版本目录 rename 失败 -> 回滚运行时/指针, 保持已安装态完整。"""
        self.install()
        runtime = hi.runtime_dir(self.root)
        versions = hi.versions_dir(self.root)
        marker_before = self.marker()
        real_rename = os.rename

        def _locked(src, dst, *args, **kwargs):
            if Path(src) == versions:
                raise _winerror_oserror(32, "版本目录被占用")
            return real_rename(src, dst, *args, **kwargs)

        with mock.patch.object(hi.os, "rename", side_effect=_locked):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "remove_failed")
        self.assertTrue(runtime.is_dir())
        self.assertTrue(versions.is_dir())
        self.assertTrue(hi.current_path(self.root).is_file())
        self.assertEqual(self.marker(), marker_before)
        self.assertEqual(self.task_state, "present")
        leftovers = [p.name for p in self.root.iterdir() if ".uninstalling." in p.name]
        self.assertEqual(leftovers, [])

    def test_apply_uninstall_rejects_symlink_before_stopping_daemon(self):
        """F5: 运行时是符号链接/联接时先拒(unsafe_path), 不先把 daemon 停掉再失败。"""
        self.install()
        self.running = True
        payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "uninstall",
            "root": str(self.root),
            "delete_task": True,
            "remove_runtime": True,
            "remove_marker": True,
            "stop_daemon": True,
            "daemon_was_running": True,
        }
        with mock.patch.object(hi.Path, "is_symlink", return_value=True):
            with self.assertRaises(hi.InstallError) as ctx:
                hi.apply_payload(payload)
        self.assertEqual(ctx.exception.code, "unsafe_path")
        self.assertEqual(self.stop_calls, 0)
        self.assertTrue(self.running)
        self.assertEqual(self.task_state, "present")

    def test_apply_uninstall_sweep_runs_before_renames(self):
        """F3: 陈旧退役物清理发生在本次 rename 之前, 不会重复处理本次刚生成的退役物。"""
        self.install()
        stale = self.root / ".runtime.uninstalling.old.1"
        stale.mkdir()
        (stale / "leftover.py").write_text("old\n", encoding="utf-8")
        order: list[str] = []
        real_discard = hi._discard_committed_path

        def _spy(path):
            order.append(Path(path).name)
            return real_discard(path)

        with mock.patch.object(hi, "_discard_committed_path", side_effect=_spy):
            result = self.uninstall()
        self.assertTrue(result["runtime_removed"])
        self.assertFalse(stale.exists())
        # 规范路径全集 runtime/current/versions(3 个现存项)+ 陈旧退役物 = 4
        self.assertEqual(len(order), 4)
        self.assertEqual(order[0], stale.name)
        self.assertEqual(len(set(order[1:])), 3)

    def test_uninstall_locked_rejects_symlink_before_stopping_daemon(self):
        """F12: 父进程侧符号链接/联接检查先于停 daemon, 不留下「daemon 被停掉后失败」的中间态。"""
        self.install()
        self.running = True
        with mock.patch.object(hi.Path, "is_symlink", return_value=True):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "unsafe_path")
        self.assertEqual(self.stop_calls, 0)
        self.assertTrue(self.running)
        self.assertEqual(self.task_state, "present")

    def test_apply_uninstall_rollback_restarts_daemon_stopped_by_elevated(self):
        """F14: 父进程快照未运行但提权侧在 UAC 窗口停掉了 daemon, 回滚必须恢复任务运行态。"""
        self.install()
        runtime = hi.runtime_dir(self.root)
        self.running = True
        self.stop_releases = True
        starts_before = self.start_calls
        real_rename = os.rename

        def _locked(src, dst, *args, **kwargs):
            if Path(src) == runtime:
                raise _winerror_oserror(32, "占用")
            return real_rename(src, dst, *args, **kwargs)

        payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "uninstall",
            "root": str(self.root),
            "delete_task": True,
            "remove_runtime": True,
            "remove_marker": True,
            "stop_daemon": True,
            "daemon_was_running": False,
        }
        with mock.patch.object(hi.os, "rename", side_effect=_locked):
            with self.assertRaises(hi.InstallError) as ctx:
                hi.apply_payload(payload)
        self.assertEqual(ctx.exception.code, "remove_failed")
        self.assertTrue(runtime.is_dir())
        self.assertEqual(self.task_state, "present")
        self.assertTrue(self.running, "回滚应恢复提权侧停掉的 daemon")
        self.assertEqual(self.start_calls, starts_before + 1)

    def test_uninstall_rollback_failure_warns_and_keeps_original_error(self):
        """F16: 回滚自身 rename 也失败时只打 [WARN] 并保留原错误, 不吞成别的异常。"""
        self.install()
        runtime = hi.runtime_dir(self.root)
        versions = hi.versions_dir(self.root)
        real_rename = os.rename

        def _locked(src, dst, *args, **kwargs):
            if Path(src) == versions or ".runtime.uninstalling." in Path(src).name:
                raise _winerror_oserror(32, "占用")
            return real_rename(src, dst, *args, **kwargs)

        err = io.StringIO()
        with mock.patch.object(hi.os, "rename", side_effect=_locked), contextlib.redirect_stderr(err):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "remove_failed")
        self.assertIn("卸载回滚不完整", err.getvalue())
        self.assertFalse(runtime.exists())
        leftovers = [p.name for p in self.root.iterdir() if ".runtime.uninstalling." in p.name]
        self.assertEqual(len(leftovers), 1)

    def test_uninstall_rollback_start_failure_does_not_mask_original_error(self):
        """F16: 回滚里 _start_task 抛错被吞, 原 remove_failed 仍正常传播。"""
        self.install()
        runtime = hi.runtime_dir(self.root)
        self.running = True
        self.stop_releases = True
        real_rename = os.rename

        def _locked(src, dst, *args, **kwargs):
            if Path(src) == runtime:
                raise _winerror_oserror(32, "占用")
            return real_rename(src, dst, *args, **kwargs)

        with mock.patch.object(hi.os, "rename", side_effect=_locked), \
                mock.patch.object(hi, "_start_task", side_effect=RuntimeError("schtasks 启动失败")):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "remove_failed")
        self.assertTrue(runtime.is_dir())


class UninstallWithoutRootTest(InstallFlowBase):
    """F18: 安装根被手工删掉时仍要核查/删除计划任务, 不能合成 absent 留孤儿任务。"""

    def setUp(self):
        super().setUp()
        self.assertFalse(self.root.exists())

    def test_uninstall_without_root_deletes_orphan_task(self):
        self.task_state = "present"
        result = self.uninstall()
        self.assertTrue(result["root_missing"])
        self.assertTrue(result["task_removed"])
        self.assertEqual(result["task_state"], "absent")
        self.assertEqual(self.delete_calls, 1)
        self.assertFalse(result["runtime_removed"])
        self.assertFalse(result["marker_removed"])
        # F18/F21: 增量契约四字段在「安装根缺失」分支的默认值固定, CLI 抑制 current/versions 增量行
        self.assertFalse(result["current_removed"])
        self.assertFalse(result["versions_removed"])
        self.assertIsNone(result["active_version"])
        self.assertEqual(result["versions_kept"], [])
        rc, out = _run_cli_uninstall(self.root, self.data)
        self.assertEqual(rc, 0)
        self.assertNotIn("current=", out)
        self.assertNotIn("versions=", out)

    def test_uninstall_without_root_marks_unknown_instead_of_absent(self):
        self.task_state = "unknown"
        result = self.uninstall()
        self.assertEqual(result["task_state"], "unknown")
        self.assertFalse(result["task_removed"])
        self.assertEqual(self.delete_calls, 0)
        self.assertIn("状态未能确认", result["task_note"])

        rc, out = _run_cli_uninstall(self.root, self.data)
        self.assertIn("task=CommandsHostForward unknown", out)
        self.assertIn("[WARN]", out)
        self.assertIn("安装目录不存在", out)
        self.assertEqual(rc, 0)

    def test_uninstall_without_root_delete_failure_raises(self):
        self.task_state = "present"

        def _stuck():
            self.delete_calls += 1
            return None  # 任务删不掉, 复核仍 present

        with mock.patch.object(hi, "_delete_task", side_effect=_stuck):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "task_delete_failed")

    def test_uninstall_without_root_purge_refused_outside_data_dir(self):
        outside = self.base / "outside-data"
        (outside / "sessions").mkdir(parents=True)
        with self.assertRaises(hi.InstallError) as ctx:
            hi.uninstall(str(self.root), environ={"COMMANDS_HOST_DATA_DIR": str(outside)}, purge_data=True)
        self.assertEqual(ctx.exception.code, "purge_refused")
        self.assertTrue((outside / "sessions").is_dir())

        result = hi.uninstall(str(self.root), environ={}, purge_data=True)  # 数据目录就是安装根本身 → 无事可做
        self.assertEqual(result["data_state"], "missing")
        self.assertEqual(result["purged_dirs"], [])

    def test_uninstall_without_root_non_windows(self):
        with mock.patch.object(hi, "IS_WINDOWS", False):
            result = self.uninstall()
        self.assertEqual(result["task_state"], "unsupported")
        self.assertFalse(result["task_removed"])
        self.assertEqual(self.delete_calls, 0)


class InspectTest(InstallFlowBase):
    def test_inspect_install_states(self):
        fresh = self.inspect()
        self.assertFalse(fresh["installed"])
        self.assertEqual(fresh["runtime_state"], "missing")
        self.assertEqual(fresh["task_state"], "absent")
        self.assertFalse(fresh["task_current"])

        self.install()
        current = self.inspect()
        self.assertTrue(current["installed"])
        self.assertEqual(current["runtime_state"], "current")
        self.assertTrue(current["runtime_current"])
        self.assertEqual(current["version"], hi.RUNTIME_VERSION)
        self.assertEqual(current["task_state"], "present")
        self.assertTrue(current["task_current"])
        self.assertEqual(current["task_command"], hi._task_python())
        _assert_absolute_base_prefix_python(self, current["task_command"])
        self.assertTrue(current["task_python_exists"])
        self.assertTrue(current["task_python_matches"])

        self.bump_source()
        outdated = self.inspect()
        self.assertEqual(outdated["runtime_state"], "outdated")
        self.assertFalse(outdated["runtime_current"])

        self.task_state = "unknown"
        unknown = self.inspect()
        self.assertEqual(unknown["task_state"], "unknown")
        self.assertFalse(unknown["task_current"])

    def test_inspect_signature_pinned_to_recorded_task_interpreter(self):
        # 回归 26-12-22-2142: 安装用解释器 A 注册任务, 换解释器 B 运行 status 不得误报签名不一致。
        installed_python = self.base / "pyA" / "pythonw.exe"
        other_python = self.base / "pyB" / "pythonw.exe"
        for exe in (installed_python, other_python):
            exe.parent.mkdir(parents=True, exist_ok=True)
            exe.write_text("stub\n", encoding="utf-8")
        with mock.patch.object(hi, "_task_python", return_value=str(installed_python)):
            self.install()
            same = self.inspect()
        with mock.patch.object(hi, "_task_python", return_value=str(other_python)):
            other = self.inspect()
        self.assertEqual(same["task_command"], str(installed_python))
        self.assertTrue(same["task_signature_matches"])
        self.assertTrue(same["task_current"])
        self.assertTrue(other["task_python_exists"])
        self.assertFalse(other["task_python_matches"])
        self.assertTrue(other["task_signature_matches"])
        self.assertTrue(other["task_current"])

    def test_inspect_signature_still_flags_non_interpreter_drift(self):
        self.install()
        with mock.patch.dict(self.env, {"COMMANDS_HOST_DATA_DIR": str(self.base / "other-data")}):
            info = self.inspect()
        self.assertFalse(info["task_signature_matches"])
        self.assertFalse(info["task_current"])

    def test_inspect_flags_missing_task_interpreter(self):
        self.install()
        marker = self.marker()
        marker["task"]["command"] = str(self.base / "gone" / "pythonw.exe")
        hi.host_state.atomic_write_json(self.marker_path(), marker)
        info = self.inspect()
        self.assertFalse(info["task_python_exists"])
        self.assertFalse(info["task_python_matches"])

    def test_inspect_bare_command_matches_when_task_python_raises(self):
        # F4: 旧任务裸命令名靠 PATH; 即使 _task_python() 抛 InstallError(绝对路径侧不可用),
        # 裸名匹配这一侧仍须独立判 task_python_matches=True, 不连累旧任务。
        self.install()
        marker = self.marker()
        marker["task"]["command"] = hi._resolve_python()  # Windows 桩下为 "pythonw.exe"
        hi.host_state.atomic_write_json(self.marker_path(), marker)
        with mock.patch.object(hi, "_task_python", side_effect=hi.InstallError("interpreter_missing", "gone")):
            info = self.inspect()
        self.assertEqual(info["task_command"], hi._resolve_python())
        self.assertTrue(info["task_python_matches"])

    def test_inspect_corrupt_runtime(self):
        hi.runtime_dir(self.root).mkdir(parents=True)
        info = self.inspect(check_task=False)
        self.assertEqual(info["runtime_state"], "corrupt")
        self.assertIsNotNone(info["error"])
        self.assertFalse(info["installed"])


class RealAclTest(unittest.TestCase):
    """F23: 真跑 ctypes 加固路径, 再用 GetNamedSecurityInfoW 读回校验(非 Windows 跳过)。

    两档:
     - 必跑档: 用「owner 指向当前用户」的产品同构 SDDL 真跑 _harden_tree_acl, 验证 SDDL 解析、
       owner 设置、PROTECTED_DACL 切断父目录继承、递归覆盖子项、BUILTIN\\Users 只剩读+执行。
       其中「加固后新建文件」的 owner 取自令牌而非目录继承: 提权会话下允许是 Administrators。
     - 提权档: 只有当前会话已提权时才跑产品原样 SDDL, 断言 owner 变成 S-1-5-32-544(Administrators)。
    """

    WRITE_MASK = 0x2 | 0x4 | 0x10 | 0x40 | 0x10000 | 0x40000 | 0x80000 | 0x40000000 | 0x10000000
    BUILTIN_USERS = "S-1-5-32-545"
    EVERYONE = "S-1-1-0"
    ADMINISTRATORS = "S-1-5-32-544"
    FULL_CONTROL = 0x1F01FF

    def setUp(self):
        if not hi.IS_WINDOWS:
            self.skipTest("ACL 加固仅 Windows 有实现")
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.me = _current_user_sid()
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        self._restore(self.base)

    def _restore(self, root: Path):
        """把树恢复成当前用户完全控制, 让 TemporaryDirectory 能删掉(否则加固后自己也改不动)。"""
        for dirpath, dirnames, filenames in os.walk(root, topdown=False):
            for name in filenames:
                self._restore_one(Path(dirpath) / name, is_dir=False)
            for name in dirnames:
                self._restore_one(Path(dirpath) / name, is_dir=True)
        self._restore_one(root, is_dir=True)

    def _restore_one(self, path: Path, *, is_dir: bool):
        flags = "OICI" if is_dir else ""
        try:
            hi._apply_protected_acl(path, f"O:{self.me}G:SYD:P(A;{flags};FA;;;{self.me})")
        except (hi.InstallError, OSError):
            pass

    def _assert_no_write_for(self, aces, sid, where="-"):
        for ace_type, _flags, mask, ace_sid in aces:
            if ace_type == 0 and ace_sid == sid:
                self.assertEqual(mask & self.WRITE_MASK, 0, f"{where}: {sid} 仍带写权限 {hex(mask)}")

    def _assert_sid_absent(self, aces, sid, where="-"):
        found = [hex(mask) for _t, _f, mask, ace_sid in aces if ace_sid == sid]
        self.assertEqual(found, [], f"{where}: 不应出现 {sid} 的 ACE(继承未被切断)")

    def test_harden_runtime_acl_really_applies_protected_admin_only_acl(self):
        parent = self.base / "parent"
        parent.mkdir()
        # 父目录留一条 Everyone 可继承写权限: 加固过的子项必须切断它
        hi._apply_protected_acl(parent, f"O:{self.me}G:SYD:P(A;OICI;FA;;;{self.me})(A;OICI;0x2;;;WD)")
        tree = parent / "runtime"
        tree.mkdir()
        (tree / "host_daemon.py").write_text("print(1)\n", encoding="utf-8")
        sub = tree / "__pycache__"
        sub.mkdir()
        (sub / "cached.py").write_text("x\n", encoding="utf-8")

        sddl = (
            f"O:{self.me}G:SYD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;{self.me})(A;OICI;GRGX;;;BU)"
        )
        _pre_owner, pre_aces = _read_acl(sub)
        self.assertTrue(
            any(sid == self.EVERYONE for _t, _f, _m, sid in pre_aces),
            f"前置条件: 加固前子目录应继承父目录的 Everyone 写权限, 实际 {pre_aces}",
        )
        with mock.patch.object(hi, "_RUNTIME_ACL_SDDL", sddl):
            try:
                hi._harden_tree_acl(tree, hi._RUNTIME_ACL_SDDL)
            except hi.InstallError as exc:
                self.skipTest(f"当前会话无权设置 owner/DACL: {exc}")

        owner, aces = _read_acl(tree)
        self.assertEqual(owner, self.me)
        self._assert_no_write_for(aces, self.BUILTIN_USERS, "runtime")
        self._assert_sid_absent(aces, self.EVERYONE, "runtime")
        self.assertTrue(
            any(sid == self.me and mask & self.FULL_CONTROL for _t, _f, mask, sid in aces),
            f"owner 应保留完全控制: {aces}",
        )
        for path in (tree / "host_daemon.py", sub, sub / "cached.py"):
            child_owner, child_aces = _read_acl(path)
            self.assertEqual(child_owner, self.me, path)
            self._assert_no_write_for(child_aces, self.BUILTIN_USERS, str(path))
            self._assert_sid_absent(child_aces, self.EVERYONE, str(path))

        # 部署顺序是「先加固目录, 再写文件」: 加固后新建的文件也必须只读继承, 不带 Everyone 写
        # 注意 owner 不随目录继承: 新建对象的默认 owner 取自令牌, 提权会话(High IL)下是 Administrators
        expected_late_owner = self.ADMINISTRATORS if hi._is_elevated() else self.me
        late = tree / "written_after_harden.py"
        late.write_text("print(2)\n", encoding="utf-8")
        late_owner, late_aces = _read_acl(late)
        self.assertEqual(late_owner, expected_late_owner)
        self._assert_no_write_for(late_aces, self.BUILTIN_USERS, "written_after_harden.py")
        self._assert_sid_absent(late_aces, self.EVERYONE, "written_after_harden.py")

    def test_harden_runtime_acl_sets_administrators_owner_when_elevated(self):
        if not hi._is_elevated():
            self.skipTest("需要提权会话才能把 owner 设为 Administrators")
        tree = self.base / "runtime-real"
        tree.mkdir()
        (tree / "host_daemon.py").write_text("print(1)\n", encoding="utf-8")
        hi._harden_tree_acl(tree, hi._RUNTIME_ACL_SDDL)
        owner, aces = _read_acl(tree)
        self.assertEqual(owner, self.ADMINISTRATORS)
        self._assert_no_write_for(aces, self.BUILTIN_USERS, "runtime-real")
        file_owner, file_aces = _read_acl(tree / "host_daemon.py")
        self.assertEqual(file_owner, self.ADMINISTRATORS)
        self._assert_no_write_for(file_aces, self.BUILTIN_USERS, "host_daemon.py")


class FilesystemGuardTest(unittest.TestCase):
    """删除守卫与独占写/错误文件原语(原 _deploy_runtime 死路径用例已随死代码退役)。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.root = self.base / "install"
        self.root.mkdir()

    def test_remove_tree_under_rejects_symlink_and_escape(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_text("keep\n", encoding="utf-8")
        with self.assertRaises(hi.InstallError) as ctx:
            hi._remove_tree_under(self.root, outside)
        self.assertEqual(ctx.exception.code, "unsafe_path")
        self.assertTrue((outside / "secret.txt").is_file())

        inside = self.root / "data"
        inside.mkdir()
        (inside / "file.txt").write_text("x\n", encoding="utf-8")

        # 符号链接/联接拒绝分支: 用桩覆盖(不依赖本机建链接的权限)
        with mock.patch.object(hi.Path, "is_symlink", return_value=True):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._remove_tree_under(self.root, inside)
        self.assertEqual(ctx.exception.code, "unsafe_path")
        self.assertTrue((inside / "file.txt").is_file())
        with mock.patch.object(hi.Path, "is_junction", return_value=True, create=True):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._remove_tree_under(self.root, inside)
        self.assertEqual(ctx.exception.code, "unsafe_path")
        self.assertTrue((inside / "file.txt").is_file())

        # 有权限时额外跑一遍真实目录符号链接(无权限则跳过该子断言, 上面的桩已覆盖分支)
        link = self.root / "link"
        try:
            os.symlink(outside, link, target_is_directory=True)
        except (OSError, NotImplementedError, AttributeError):
            link = None
        if link is not None:
            with self.assertRaises(hi.InstallError) as ctx:
                hi._remove_tree_under(self.root, link)
            self.assertEqual(ctx.exception.code, "unsafe_path")
            self.assertTrue((outside / "secret.txt").is_file())
            self.assertTrue(link.exists())

        hi._remove_tree_under(self.root, inside)
        self.assertFalse(inside.exists())

    def test_write_file_exclusive_refuses_existing_target(self):
        target = self.base / "victim.txt"
        target.write_text("victim", encoding="utf-8")
        with self.assertRaises(hi.InstallError) as ctx:
            hi._write_file_exclusive(target, b"attack")
        self.assertEqual(ctx.exception.code, "stage_conflict")
        self.assertEqual(target.read_text(encoding="utf-8"), "victim")

        fresh = self.base / "fresh.bin"
        hi._write_file_exclusive(fresh, b"payload")
        self.assertEqual(fresh.read_bytes(), b"payload")
        with self.assertRaises(hi.InstallError):
            hi._write_file_exclusive(fresh, b"again")
        self.assertEqual(fresh.read_bytes(), b"payload")

    def test_write_error_file_never_overwrites(self):
        victim = self.base / "victim.json"
        victim.write_text("victim", encoding="utf-8")
        hi._write_error_file({"error_path": str(victim)}, "acl_failed", "boom")
        self.assertEqual(victim.read_text(encoding="utf-8"), "victim", "占位的错误文件不得被提权写入覆盖")

        target = self.base / "err.json"
        hi._write_error_file({"error_path": str(target)}, "acl_failed", "boom")
        data = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(data, {"code": "acl_failed", "message": "boom"})
        hi._write_error_file({"error_path": str(target)}, "other", "again")
        self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["code"], "acl_failed")
        hi._write_error_file({}, "x", "y")
        hi._write_error_file({"error_path": ""}, "x", "y")


class PayloadAndApplyTest(InstallFlowBase):
    def test_payload_roundtrip_and_rejects_garbage(self):
        payload = {"schema": hi.PAYLOAD_SCHEMA, "action": "install", "root": str(self.root), "files": {}}
        token = hi.encode_payload(payload)
        self.assertEqual(hi.decode_payload(token), payload)
        cases = {
            "not base64": "!!!not-base64!!!",
            "empty": "",
            "oversize": "A" * (hi.MAX_PAYLOAD_CHARS + 8),
        }
        for name, raw in cases.items():
            with self.assertRaises(hi.InstallError, msg=name) as ctx:
                hi.decode_payload(raw)
            self.assertEqual(ctx.exception.code, "bad_payload")
        bad_schema = hi.encode_payload(dict(payload, schema=99))
        with self.assertRaises(hi.InstallError):
            hi.decode_payload(bad_schema)
        bad_action = hi.encode_payload(dict(payload, action="format"))
        with self.assertRaises(hi.InstallError) as ctx:
            hi.decode_payload(bad_action)
        self.assertEqual(ctx.exception.code, "bad_payload")
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(dict(payload, action="format"))
        self.assertEqual(ctx.exception.code, "bad_payload")

    def test_apply_install_validates_payload_paths(self):
        self.root.mkdir(parents=True, exist_ok=True)
        outside_stage = self.base / "outside-stage"
        outside_stage.mkdir()
        base_payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "install",
            "root": str(self.root),
            "files": {"host_daemon.py": "0" * 64},
            "staged_dir": str(outside_stage),
            "xml": "",
        }
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(base_payload)
        self.assertEqual(ctx.exception.code, "bad_payload")
        self.assertFalse(hi.runtime_dir(self.root).exists())

        bad_name = dict(base_payload, staged_dir=str(self.root), files={"../evil.py": "0" * 64})
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(bad_name)
        self.assertEqual(ctx.exception.code, "bad_payload")

        missing_root = dict(base_payload, root=str(self.base / "no-such-root"))
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(missing_root)
        self.assertEqual(ctx.exception.code, "bad_payload")

    def test_apply_install_hardens_acl_before_register(self):
        self.install()
        self.assertIn("register", self.order)
        self.assertGreater(self.acl_calls, 0)
        self.assertLess(self.order.index("acl"), self.order.index("register"))
        runtime = hi.runtime_dir(self.root)
        self.assertTrue(runtime.is_dir())

        # ACL 加固失败必须 fail-closed: 不注册最高权限任务
        second = self.base / "second"
        second.mkdir()
        self.acl_ok = False
        self.order.clear()
        self.xmls.clear()
        with self.assertRaises(hi.InstallError) as ctx:
            hi.install(str(second), source_dir=str(self.src), environ=self.env)
        self.assertEqual(ctx.exception.code, "acl_failed")
        self.assertEqual(self.xmls, [])
        self.assertFalse(hi.current_path(second).exists())

    def test_apply_install_rejects_missing_layout(self):
        """旧扁平安装载荷分支已退役: 缺少或非法 layout 的安装载荷一律 bad_payload 且不动磁盘。"""
        self.root.mkdir(parents=True, exist_ok=True)
        stage = self.base / "legacy-stage"
        stage.mkdir()
        base_payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "install",
            "root": str(self.root),
            "files": {"host_daemon.py": "0" * 64},
            "staged_dir": str(stage),
            "xml": "",
        }
        before = sorted(p.name for p in self.root.iterdir())
        cases = [None, "flat", 123]
        for layout in cases:
            payload = dict(base_payload)
            if layout is not None:
                payload["layout"] = layout
            with self.subTest(layout=layout):
                with self.assertRaises(hi.InstallError) as ctx:
                    hi.apply_payload(payload)
                self.assertEqual(ctx.exception.code, "bad_payload")
                self.assertEqual(sorted(p.name for p in self.root.iterdir()), before)

    def test_apply_uninstall_validates_purge_targets(self):
        """F10: 非法 purge 载荷在任何文件/任务改动之前就报 bad_payload。"""
        self.install()
        runtime = hi.runtime_dir(self.root)
        payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "uninstall",
            "root": str(self.root),
            "delete_task": True,
            "remove_runtime": True,
            "remove_current": True,
            "remove_versions": True,
            "remove_marker": True,
            "purge": True,
            "data_dir": str(self.data),
            "purge_targets": ["../escape"],
        }
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(payload)
        self.assertEqual(ctx.exception.code, "bad_payload")
        self.assertTrue(runtime.is_dir())
        self.assertTrue(hi.current_path(self.root).is_file())
        self.assertTrue(hi.versions_dir(self.root).is_dir())
        self.assertEqual(self.task_state, "present")
        self.assertEqual(self.delete_calls, 0)

        no_data_dir = dict(payload, purge_targets=[], data_dir="")
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(no_data_dir)
        self.assertEqual(ctx.exception.code, "bad_payload")
        self.assertTrue(runtime.is_dir())
        self.assertTrue(hi.current_path(self.root).is_file())
        self.assertTrue(hi.versions_dir(self.root).is_dir())

    def test_apply_uninstall_purge_failure_after_commit_annotates(self):
        """F18: 提交点之后 purge 失败: 保留原错误码并标注仅数据清理未完成, 规范路径保持已移除。"""
        self.install()
        self.place_data()
        payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "uninstall",
            "root": str(self.root),
            "delete_task": True,
            "remove_runtime": True,
            "remove_current": True,
            "remove_versions": True,
            "remove_marker": True,
            "purge": True,
            "data_dir": str(self.data),
            "purge_targets": ["sessions"],
            "stop_daemon": False,
        }
        with mock.patch.object(
            hi, "_remove_tree_under", side_effect=hi.InstallError("remove_failed", "删除失败 sessions")
        ):
            with self.assertRaises(hi.InstallError) as ctx:
                hi.apply_payload(payload)
        self.assertEqual(ctx.exception.code, "remove_failed")
        self.assertIn("仅数据清理未完成", str(ctx.exception))
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertFalse(hi.current_path(self.root).exists())
        self.assertFalse(hi.versions_dir(self.root).exists())
        self.assertEqual(self.task_state, "absent")
        self.assertTrue((self.data / "sessions").is_dir())

    def test_main_reports_usage_and_errors(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(hi.main([]), 2)
        self.assertIn("用法", err.getvalue())
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = hi.main([hi.ELEVATED_APPLY_FLAG, "!!!bad!!!"])
        self.assertEqual(rc, 1)
        self.assertIn("bad_payload", err.getvalue())

    def test_main_writes_error_file(self):
        self.root.mkdir(parents=True, exist_ok=True)
        error_path = self.root / "err.json"
        payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "install",
            "layout": "versioned",
            "root": str(self.root),
            "files": {"host_daemon.py": "0" * 64},
            "staged_dir": str(self.root),
            "version_name": "1.0.0-00000000",
            "previous_name": "",
            "xml": "",
            "error_path": str(error_path),
        }
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = hi.main([hi.ELEVATED_APPLY_FLAG, hi.encode_payload(payload)])
        self.assertEqual(rc, 1)
        data = json.loads(error_path.read_text(encoding="utf-8"))
        self.assertEqual(data["code"], "copy_read_failed")


class LowLevelTest(unittest.TestCase):
    def test_task_state_mapping(self):
        exe = r"C:\Windows\System32\schtasks.exe"
        cases = {
            (0, "TaskName  CommandsHostForward"): "present",
            (1, "ERROR: The system cannot find the file specified."): "absent",
            (1, "错误: 找不到文件"): "absent",
            (1, "ERROR: Access is denied."): "unknown",
            (127, "找不到可信的 schtasks.exe"): "unknown",
        }
        for (rc, out), expected in cases.items():
            with mock.patch.object(hi, "IS_WINDOWS", True), \
                    mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                    mock.patch.object(hi, "_run_schtasks", return_value=(rc, out)):
                self.assertEqual(hi._task_state(), expected, out)
        with mock.patch.object(hi, "IS_WINDOWS", False):
            self.assertEqual(hi._task_state(), "unsupported")

    def test_start_stop_and_query_failure(self):
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_run_schtasks", return_value=(0, "")) as run:
            self.assertTrue(hi._start_task())
            self.assertTrue(hi._stop_task())
        self.assertEqual(
            [c.args[0] for c in run.call_args_list],
            [["/Run", "/TN", hi.TASK_NAME], ["/End", "/TN", hi.TASK_NAME]],
        )
        with mock.patch.object(hi, "IS_WINDOWS", False):
            self.assertFalse(hi._start_task())
            self.assertFalse(hi._stop_task())

        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_task_state", return_value="unknown"):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._require_task_state("安装")
            self.assertEqual(ctx.exception.code, "task_query_failed")

        with mock.patch.object(hi, "_wait_daemon_stopped", return_value=True) as wait, \
                mock.patch.object(hi, "_stop_task") as stop, \
                mock.patch.object(hi, "_terminate_daemon_process") as terminate:
            self.assertIsNone(hi._stop_daemon_for_change(True))
            stop.assert_called_once_with()
            wait.assert_called_once_with()
            self.assertFalse(terminate.called)
        # 任务缺失(旧半卸载残留): 不拒装/拒卸, 改经管道 PID 定点结束 daemon
        with mock.patch.object(hi, "_wait_daemon_stopped", return_value=True) as wait, \
                mock.patch.object(hi, "_stop_task") as stop, \
                mock.patch.object(hi, "_terminate_daemon_process", return_value=True) as terminate:
            self.assertIsNone(hi._stop_daemon_for_change(False))
            self.assertFalse(stop.called)
            terminate.assert_called_once_with()
            wait.assert_called_once_with()
        # /End 未释放互斥体: 回退到定点结束
        with mock.patch.object(hi, "_wait_daemon_stopped", side_effect=[False, True]) as wait, \
                mock.patch.object(hi, "_stop_task") as stop, \
                mock.patch.object(hi, "_terminate_daemon_process", return_value=True) as terminate:
            self.assertIsNone(hi._stop_daemon_for_change(True))
            stop.assert_called_once_with()
            terminate.assert_called_once_with()
        # 仍停不掉: 明确 daemon_running
        with mock.patch.object(hi, "_wait_daemon_stopped", return_value=False), \
                mock.patch.object(hi, "_terminate_daemon_process", return_value=False):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._stop_daemon_for_change(False)
            self.assertEqual(ctx.exception.code, "daemon_running")

    def test_delete_task_paths(self):
        exe = r"C:\Windows\System32\schtasks.exe"
        tail = ["/Delete", "/TN", hi.TASK_NAME, "/F"]
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_is_elevated", return_value=True), \
                mock.patch.object(hi, "_run_schtasks", return_value=(0, "")) as run:
            self.assertIsNone(hi._delete_task())
            run.assert_called_once_with(tail)
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=None), \
                mock.patch.object(hi, "_is_elevated", return_value=False), \
                mock.patch.object(hi, "_run_schtasks", return_value=(1, "denied")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._delete_task()
            self.assertEqual(ctx.exception.code, "schtasks_missing")
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_is_elevated", return_value=True), \
                mock.patch.object(hi, "_run_schtasks", return_value=(1, "denied")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._delete_task()
            self.assertEqual(ctx.exception.code, "task_delete_failed")
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_is_elevated", return_value=False), \
                mock.patch.object(hi, "_run_schtasks", return_value=(1, "denied")), \
                mock.patch.object(hi, "_run_elevated", return_value=(0, "")) as elev:
            self.assertIsNone(hi._delete_task())
            elev.assert_called_once_with([exe, *tail])
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_is_elevated", return_value=False), \
                mock.patch.object(hi, "_run_schtasks", return_value=(1, "denied")), \
                mock.patch.object(hi, "_run_elevated", return_value=(1223, "cancel")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._delete_task()
            self.assertEqual(ctx.exception.code, "uac_declined")

    def test_register_task_xml_protected_temp_file(self):
        exe = r"C:\Windows\System32\schtasks.exe"
        seen: dict = {}

        def _harden(path):
            seen["path"] = Path(path)
            seen["content_at_harden"] = Path(path).read_text(encoding="utf-16")

        def _run(args):
            path = Path(args[-2])
            seen["exists_at_schtasks"] = path.is_file()
            seen["xml"] = path.read_text(encoding="utf-16")
            return 0, ""

        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_is_elevated", return_value=True), \
                mock.patch.object(hi, "_harden_task_xml_file", side_effect=_harden), \
                mock.patch.object(hi, "_run_schtasks", side_effect=_run):
            hi._register_task_xml("<Task/>")
        # 先加固(此时内容还是空) -> 再写入 -> 再交给 schtasks
        self.assertEqual(seen["content_at_harden"], "")
        self.assertTrue(seen["exists_at_schtasks"])
        self.assertEqual(seen["xml"], "<Task/>")
        self.assertFalse(seen["path"].exists(), "任务 XML 临时文件应使用后删除")

    def test_register_task_xml_error_codes(self):
        exe = r"C:\Windows\System32\schtasks.exe"
        base_patches = [
            mock.patch.object(hi, "IS_WINDOWS", True),
            mock.patch.object(hi, "_schtasks_exe", return_value=exe),
            mock.patch.object(hi, "_harden_task_xml_file"),
        ]
        with contextlib.ExitStack() as stack:
            for patch in base_patches:
                stack.enter_context(patch)
            stack.enter_context(mock.patch.object(hi, "_is_elevated", return_value=True))
            stack.enter_context(mock.patch.object(hi, "_run_schtasks", return_value=(0, "")))
            hi._register_task_xml("<Task/>")
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_harden_task_xml_file"), \
                mock.patch.object(hi, "_is_elevated", return_value=True), \
                mock.patch.object(hi, "_run_schtasks", return_value=(1223, "")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._register_task_xml("<Task/>")
            self.assertEqual(ctx.exception.code, "uac_declined")
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_harden_task_xml_file"), \
                mock.patch.object(hi, "_is_elevated", return_value=True), \
                mock.patch.object(hi, "_run_schtasks", return_value=(124, "timeout")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._register_task_xml("<Task/>")
            self.assertEqual(ctx.exception.code, "task_register_timeout")
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_harden_task_xml_file"), \
                mock.patch.object(hi, "_is_elevated", return_value=True), \
                mock.patch.object(hi, "_run_schtasks", return_value=(1, "bad xml")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._register_task_xml("<Task/>")
            self.assertEqual(ctx.exception.code, "task_register_failed")
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_harden_task_xml_file"), \
                mock.patch.object(hi, "_is_elevated", return_value=False), \
                mock.patch.object(hi, "_run_elevated", return_value=(1223, "cancel")) as elev:
            with self.assertRaises(hi.InstallError) as ctx:
                hi._register_task_xml("<Task/>")
            self.assertEqual(ctx.exception.code, "uac_declined")
            self.assertTrue(elev.called)

    def test_wait_child_terminates_on_timeout(self):
        class _Api:
            def __init__(self, waits, code=0):
                self.waits = list(waits)
                self.code = code
                self.terminated = []
                self.waited = []

            def wait(self, handle, ms):
                self.waited.append(ms)
                return self.waits.pop(0)

            def terminate(self, handle, code):
                self.terminated.append(code)
                return True

            def exit_code(self, handle):
                return self.code

        api = _Api([hi._WAIT_TIMEOUT, 0])
        rc, detail = hi._wait_child(object(), 0.5, api)
        self.assertEqual(rc, 124)
        self.assertEqual(api.terminated, [1])
        self.assertIn("超时", detail)

        api = _Api([0], code=7)
        self.assertEqual(hi._wait_child(object(), 0.5, api), (7, ""))

        api = _Api([0], code=None)
        rc, detail = hi._wait_child(object(), 0.5, api)
        self.assertEqual(rc, 127)
        self.assertIn("GetExitCodeProcess", detail)

    def test_harden_tree_acl_platform_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(hi, "IS_WINDOWS", False):
                hi._harden_tree_acl(Path(tmp) / "missing", hi._RUNTIME_ACL_SDDL)
            with mock.patch.object(hi, "IS_WINDOWS", True):
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._harden_tree_acl(Path(tmp) / "missing", hi._RUNTIME_ACL_SDDL)
                self.assertEqual(ctx.exception.code, "acl_failed")

    def test_rename_with_retry_busy_then_success(self):
        """F6: 占用类 WinError(32) 重试期间若 daemon 在跑则再停一次, 随后 rename 成功。"""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base / "src"
            src.mkdir()
            dst = base / "dst"
            real_rename = os.rename
            calls = {"n": 0}

            def _flaky(a, b):
                calls["n"] += 1
                if calls["n"] == 1:
                    raise _winerror_oserror(32, "另一个程序正在使用此文件")
                return real_rename(a, b)

            with mock.patch.object(hi, "STOP_WAIT_SECONDS", 0.2), \
                    mock.patch.object(hi, "STOP_POLL_SECONDS", 0.01), \
                    mock.patch.object(hi, "_daemon_running", return_value=True), \
                    mock.patch.object(hi, "_stop_daemon_for_change") as stop, \
                    mock.patch.object(hi.os, "rename", side_effect=_flaky):
                hi._rename_with_retry(src, dst, task_exists=True)
            self.assertTrue(dst.is_dir())
            self.assertEqual(calls["n"], 2)
            stop.assert_called_once_with(True)

    def test_rename_with_retry_non_busy_error_raises_immediately(self):
        """F6: 非占用类 WinError(2) 不重试直接抛出。"""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base / "src"
            src.mkdir()
            with mock.patch.object(hi, "STOP_WAIT_SECONDS", 5.0), \
                    mock.patch.object(hi.os, "rename", side_effect=_winerror_oserror(2, "找不到")) as rename:
                with self.assertRaises(OSError):
                    hi._rename_with_retry(src, base / "dst")
            self.assertEqual(rename.call_count, 1)

    def test_rename_with_retry_timeout_raises(self):
        """F6: 持续占用到超时后抛出 OSError(由调用方映射 remove_failed)。"""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base / "src"
            src.mkdir()
            with mock.patch.object(hi, "STOP_WAIT_SECONDS", 0.03), \
                    mock.patch.object(hi, "STOP_POLL_SECONDS", 0.01), \
                    mock.patch.object(hi, "_daemon_running", return_value=False), \
                    mock.patch.object(hi.os, "rename", side_effect=_winerror_oserror(32, "占用")) as rename:
                with self.assertRaises(OSError):
                    hi._rename_with_retry(src, base / "dst")
            self.assertGreaterEqual(rename.call_count, 2)

    def test_pipe_pid_and_terminate_guards(self):
        """F9: 平台/空 PID/无管道时守卫返回 None/False, 不发起系统调用。"""
        with mock.patch.object(hi, "IS_WINDOWS", False):
            self.assertIsNone(hi._daemon_pipe_pid())
            self.assertFalse(hi._terminate_pid(1234))
        with mock.patch.object(hi, "IS_WINDOWS", True):
            self.assertFalse(hi._terminate_pid(0))
        with mock.patch.object(hi, "_daemon_pipe_pid", return_value=None):
            self.assertFalse(hi._terminate_daemon_process())
        with mock.patch.object(hi, "_daemon_pipe_pid", return_value=4321), \
                mock.patch.object(hi, "_terminate_pid", return_value=True) as terminate:
            self.assertTrue(hi._terminate_daemon_process())
        terminate.assert_called_once_with(4321)

    def test_rename_with_retry_swallows_stop_error_and_retries(self):
        """F20: 重试期间 _stop_daemon_for_change 抛错被吞, 不中断重试(后续成功即返回)。"""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base / "src"
            src.mkdir()
            dst = base / "dst"
            real_rename = os.rename
            calls = {"n": 0}

            def _flaky(a, b):
                calls["n"] += 1
                if calls["n"] == 1:
                    raise _winerror_oserror(32, "占用")
                return real_rename(a, b)

            with mock.patch.object(hi, "STOP_WAIT_SECONDS", 0.2), \
                    mock.patch.object(hi, "STOP_POLL_SECONDS", 0.01), \
                    mock.patch.object(hi, "_daemon_running", return_value=True), \
                    mock.patch.object(
                        hi, "_stop_daemon_for_change",
                        side_effect=hi.InstallError("daemon_running", "停不掉"),
                    ), \
                    mock.patch.object(hi.os, "rename", side_effect=_flaky):
                hi._rename_with_retry(src, dst, task_exists=False)
            self.assertTrue(dst.is_dir())
            self.assertEqual(calls["n"], 2)

    def test_daemon_pipe_pid_image_and_failure_paths(self):
        """F15: 管道反查 PID 的镜像名拒绝与各 WinAPI 失败分支(防误杀)。"""

        def _k32(*, create=101, getpid=1, openproc=202, query=1, image=r"C:\Python\pythonw.exe"):
            k = type("K32", (), {})()
            closed: list = []
            k.CloseHandle = _FakeFunc(lambda h: closed.append(h) or 1)
            k.CreateFileW = _FakeFunc(lambda *a: create)

            def _getpid(handle, ptr):
                if getpid:
                    ptr._obj.value = 4321
                return getpid

            k.GetNamedPipeServerProcessId = _FakeFunc(_getpid)
            k.OpenProcess = _FakeFunc(lambda *a: openproc)

            def _query(proc, flags, buf, size_ptr):
                if query:
                    buf.value = image
                return query

            k.QueryFullProcessImageNameW = _FakeFunc(_query)
            k._closed = closed
            return k

        good = _k32()
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi.ctypes, "WinDLL", return_value=good):
            self.assertEqual(hi._daemon_pipe_pid(), 4321)
        self.assertEqual(good._closed, [101, 202])

        other = _k32(image=r"C:\Windows\System32\notepad.exe")
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi.ctypes, "WinDLL", return_value=other):
            self.assertIsNone(hi._daemon_pipe_pid())

        for kwargs in ({"create": 0}, {"getpid": 0}, {"openproc": 0}, {"query": 0}):
            fake = _k32(**kwargs)
            with mock.patch.object(hi, "IS_WINDOWS", True), \
                    mock.patch.object(hi.ctypes, "WinDLL", return_value=fake):
                self.assertIsNone(hi._daemon_pipe_pid(), kwargs)

        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi.ctypes, "WinDLL", side_effect=OSError("no dll")):
            self.assertIsNone(hi._daemon_pipe_pid())

    def test_terminate_pid_failure_wait_timeout_and_success(self):
        """F15: _terminate_pid 的 OpenProcess 失败/Wait 超时/成功/异常分支与句柄关闭。"""

        def _k32(*, openproc=1, wait_rc=0):
            k = type("K32", (), {})()
            calls = {"closed": [], "terminated": []}
            k.OpenProcess = _FakeFunc(lambda *a: openproc)
            k.TerminateProcess = _FakeFunc(lambda h, code: calls["terminated"].append((h, code)) or 1)
            k.WaitForSingleObject = _FakeFunc(lambda h, ms: wait_rc)
            k.CloseHandle = _FakeFunc(lambda h: calls["closed"].append(h) or 1)
            k._calls = calls
            return k

        with mock.patch.object(hi, "IS_WINDOWS", True):
            k = _k32(openproc=0)
            with mock.patch.object(hi.ctypes, "WinDLL", return_value=k):
                self.assertFalse(hi._terminate_pid(4321))
            self.assertEqual(k._calls["closed"], [])
            self.assertEqual(k._calls["terminated"], [])

            k = _k32(openproc=5, wait_rc=0x102)
            with mock.patch.object(hi.ctypes, "WinDLL", return_value=k):
                self.assertFalse(hi._terminate_pid(4321, timeout=0.01))
            self.assertEqual(k._calls["closed"], [5])
            self.assertEqual(len(k._calls["terminated"]), 1)

            k = _k32(openproc=5, wait_rc=0)
            with mock.patch.object(hi.ctypes, "WinDLL", return_value=k):
                self.assertTrue(hi._terminate_pid(4321))
            self.assertEqual(k._calls["closed"], [5])

            with mock.patch.object(hi.ctypes, "WinDLL", side_effect=OSError("no dll")):
                self.assertFalse(hi._terminate_pid(4321))

    def test_schedule_delete_on_reboot_branches(self):
        """F19: 非 Windows 返回 False; Windows 调用 MoveFileExW(path, None, 0x4) 并映射返回值/异常。"""
        with mock.patch.object(hi, "IS_WINDOWS", False):
            self.assertFalse(hi._schedule_delete_on_reboot(Path("C:/x")))

        calls: list = []
        k = type("K32", (), {})()
        k.MoveFileExW = _FakeFunc(lambda a, b, c: calls.append((a, b, c)) or 1)
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi.ctypes, "WinDLL", return_value=k):
            self.assertTrue(hi._schedule_delete_on_reboot(Path("C:/x/y")))
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], os.fspath(Path("C:/x/y")))
        self.assertIsNone(calls[0][1])
        self.assertEqual(calls[0][2], 0x4)

        k0 = type("K32", (), {})()
        k0.MoveFileExW = _FakeFunc(lambda a, b, c: 0)
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi.ctypes, "WinDLL", return_value=k0):
            self.assertFalse(hi._schedule_delete_on_reboot(Path("C:/x/y")))

        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi.ctypes, "WinDLL", side_effect=OSError("no dll")):
            self.assertFalse(hi._schedule_delete_on_reboot(Path("C:/x/y")))


class CliTest(InstallFlowBase):
    def setUp(self):
        super().setUp()
        self.env_patch = mock.patch.dict(os.environ, {"COMMANDS_HOST_DATA_DIR": str(self.data)}, clear=False)
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)

    def run_capture(self, func, *args, **kwargs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = func(*args, **kwargs)
        return rc, out.getvalue()

    def test_cli_install_uninstall_status_output(self):
        rc, out = self.run_capture(cli.cmd_install, str(self.root))
        self.assertEqual(rc, 0, out)
        self.assertIn(f"install_root={self.root}", out)
        self.assertIn("runtime=updated", out)
        self.assertIn(f"version={hi.RUNTIME_VERSION}", out)
        self.assertIn(f"task={hi.TASK_NAME} registered", out)
        self.assertIn("daemon=started", out)

        self.start_calls = 0
        rc, out = self.run_capture(cli.cmd_install, str(self.root), force=False)
        self.assertEqual(rc, 0, out)
        self.assertIn("runtime=unchanged", out)
        self.assertIn(f"task={hi.TASK_NAME} unchanged", out)
        self.assertIn("daemon=running", out)
        self.assertEqual(self.start_calls, 0)

        with mock.patch.object(hi, "install", side_effect=hi.InstallError("uac_declined", "cancel")):
            rc, out = self.run_capture(cli.cmd_install, str(self.root))
        self.assertEqual(rc, 1)
        self.assertIn("[STOP] host.install", out)
        self.assertIn("uac_declined", out)

        self.running = False
        self.place_data()
        rc, out = self.run_capture(cli.cmd_uninstall, str(self.root), purge_data=False)
        self.assertEqual(rc, 0, out)
        self.assertIn("runtime=removed", out)
        self.assertIn(f"task={hi.TASK_NAME} removed", out)
        self.assertIn("data=preserved", out)
        self.assertTrue((self.data / "sessions" / "sessions.txt").is_file())

        with mock.patch.object(hi, "uninstall", side_effect=hi.InstallError("daemon_running", "busy")):
            rc, out = self.run_capture(cli.cmd_uninstall, str(self.root))
        self.assertEqual(rc, 1)
        self.assertIn("[STOP] host.uninstall", out)
        self.assertIn("daemon_running", out)

        status_resp = {
            "ok": True, "code": "ok", "status": "ok", "protocol_version": 1,
            "runtime_version": hi.RUNTIME_VERSION, "daemon_pid": 88,
            "data_dir": str(self.data), "job_max_seconds": 7200,
            "queue": {"concurrency": 1, "running": ["AAAA-BBBB"], "queued": []},
            "active_jobs": [{}], "jobs_total": 1, "sessions_active": 1,
        }
        info = {
            "install_root": str(self.root), "data_dir": str(self.data),
            "installed": True, "version": hi.RUNTIME_VERSION,
            "source_version": hi.RUNTIME_VERSION, "runtime_state": "current",
            "task_state": "present", "task_current": True, "error": None,
        }
        with mock.patch.object(cli, "_install_info", return_value=info), \
                mock.patch.object(cli, "_require_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value=status_resp):
            rc, out = self.run_capture(cli.cmd_status)
        self.assertEqual(rc, 0, out)
        self.assertIn(f"install_root={self.root}", out)
        self.assertIn(f"installed=yes version={hi.RUNTIME_VERSION}", out)
        self.assertIn("runtime=current", out)
        self.assertIn("task=present", out)
        self.assertIn("pipe=", out)
        self.assertIn("state=online", out)
        self.assertIn("daemon=online protocol=1", out)
        self.assertIn(f"runtime_version={hi.RUNTIME_VERSION}", out)
        self.assertIn("running=AAAA-BBBB", out)
        self.assertIn("concurrency=1", out)

        with mock.patch.object(cli, "_install_info", return_value=info), \
                mock.patch.object(cli, "_require_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value={
                    "ok": False, "code": "pipe_unavailable", "message": "无法连接",
                }):
            rc, out = self.run_capture(cli.cmd_status)
        self.assertEqual(rc, 1)
        self.assertIn("installed=yes", out)
        self.assertIn("state=offline", out)
        self.assertIn("[STOP] host.status", out)
        self.assertIn("host.install", out)

    def test_cli_install_start_failure_warn(self):
        self.start_result = False
        # 本用例只验「启动失败」错误口径; 把解释器钉到受保护路径, 避免本机 base_prefix 落在
        # uv/python + 用户可写根时 F1/F3 产生与启动失败无关的 [WARN](见独立告警用例)。
        with mock.patch.object(hi, "_task_python", return_value=r"C:\Program Files\Python313\pythonw.exe"):
            rc, out = self.run_capture(cli.cmd_install, str(self.root))
        # 版本目录事务把启新失败视为提交点前失败: 回切指针并报 daemon_start_failed
        self.assertEqual(rc, 1, out)
        self.assertIn("[STOP] host.install", out)
        self.assertIn("daemon_start_failed", out)
        self.assertNotIn("计划任务解释器位于易被重建/清理的路径", out)
        self.assertNotIn("当前用户可写", out)

        # 无变更且未尝试启动时不得谎报「启动失败」(非 Windows 降级即无启动尝试)
        with mock.patch.object(hi, "_task_python", return_value=r"C:\Program Files\Python313\pythonw.exe"), \
                mock.patch.object(hi, "IS_WINDOWS", False):
            rc, out = self.run_capture(cli.cmd_install, str(self.root))
        self.assertEqual(rc, 0, out)
        self.assertIn("daemon=offline", out)
        self.assertNotIn("立即启动失败", out)
        self.assertIn("本次未尝试启动", out)

    def test_cli_install_user_writable_interpreter_warn(self):
        # F9: 正向集成 —— 用户可写/uv 解释器从 install() 的 interpreter_warning 一路输出到 CLI [WARN]
        local = r"C:\Users\u\AppData\Local"
        writable_python = local + r"\uv\python\cpython-3.13\pythonw.exe"
        # install() 侧: env 注入 LOCALAPPDATA, 断言结果中告警非空且含「当前用户可写」
        with mock.patch.object(hi, "_task_python", return_value=writable_python), \
                mock.patch.dict(self.env, {"LOCALAPPDATA": local}):
            result = self.install()
        self.assertIn("当前用户可写", result["interpreter_warning"])
        self.assertIn("HighestAvailable", result["interpreter_warning"])
        self.assertIn("易被重建", result["interpreter_warning"])
        # cmd_install 侧: os.environ 注入 HOME/LOCALAPPDATA, stdout 必须含 [WARN] 与「当前用户可写」
        with mock.patch.object(hi, "_task_python", return_value=writable_python), \
                mock.patch.dict(os.environ, {"LOCALAPPDATA": local}, clear=False):
            rc, out = self.run_capture(cli.cmd_install, str(self.root))
        self.assertEqual(rc, 0, out)
        self.assertIn("[WARN]", out)
        self.assertIn("当前用户可写", out)

    def test_cli_status_hints_missing_task_interpreter(self):
        info = {
            "install_root": str(self.root), "data_dir": str(self.data),
            "installed": True, "version": hi.RUNTIME_VERSION,
            "source_version": hi.RUNTIME_VERSION, "runtime_state": "current",
            "task_state": "present", "task_current": False,
            "task_command": r"C:\gone\pythonw.exe", "task_python_exists": False,
            "error": None,
        }
        with mock.patch.object(cli, "_install_info", return_value=info), \
                mock.patch.object(cli, "_require_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value={"ok": True, "code": "ok", "queue": {}}):
            rc, out = self.run_capture(cli.cmd_status)
        self.assertEqual(rc, 0, out)
        self.assertIn("解释器已不存在", out)
        self.assertIn("host.install", out)

        info["task_python_exists"] = True
        with mock.patch.object(cli, "_install_info", return_value=info), \
                mock.patch.object(cli, "_require_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value={"ok": True, "code": "ok", "queue": {}}):
            rc, out = self.run_capture(cli.cmd_status)
        self.assertIn("计划任务签名与当前安装不一致", out)

    def test_cli_install_info_fallback(self):
        with mock.patch.object(hi, "inspect_install", side_effect=RuntimeError("boom")):
            info = cli._install_info(str(self.root))
        self.assertFalse(info["installed"])
        self.assertEqual(info["runtime_state"], "unknown")
        self.assertIn("boom", info["error"])

    def test_cli_parser_install_uninstall_status(self):
        with mock.patch.object(cli, "cmd_install", return_value=0) as install_cmd:
            self.assertEqual(cli.main(["install", "--install-dir", "D:\\host", "--force"]), 0)
            install_cmd.assert_called_once_with("D:\\host", force=True)
        with mock.patch.object(cli, "cmd_uninstall", return_value=0) as uninstall_cmd:
            self.assertEqual(cli.main(["uninstall", "--purge-data"]), 0)
            uninstall_cmd.assert_called_once_with(None, purge_data=True)
        with mock.patch.object(cli, "cmd_status", return_value=0) as status_cmd:
            self.assertEqual(cli.main(["status", "--install-dir", "D:\\host"]), 0)
            status_cmd.assert_called_once_with("D:\\host")


class ServiceStatusTest(InstallFlowBase):
    def test_service_status_reports_runtime_version(self):
        repo = self.base / "repo"
        (repo / ".commands").mkdir(parents=True)
        service = hs.HostService(self.data, job_max_seconds=60)
        self.addCleanup(service.close)
        token = service.sessions.ensure_session(repo, "sess-s5")["token"]
        resp = service.handle(HostControlRequest(op="status", token=token))
        self.assertTrue(resp["ok"], resp)
        self.assertEqual(resp["runtime_version"], hi.RUNTIME_VERSION)
        self.assertEqual(resp["runtime_version"], proto.RUNTIME_VERSION)


class LegacyContractTest(InstallFlowBase):
    """退役委托后仍须保留的旧扁平布局兼容契约(根 version.json 收口留待 contract-cleanup)。"""

    def run_capture(self, func, *args, **kwargs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = func(*args, **kwargs)
        return rc, out.getvalue()

    def test_install_no_scan_and_no_legacy_names(self):
        env = {
            "COMMANDS_HOST_INSTALL_DIR": str(self.root),
            "COMMANDS_HOST_DATA_DIR": str(self.data),
        }
        self.assertEqual(hi._resolve_root(None, env), self.root)
        self.assertEqual(hi._resolve_root(str(self.base / "explicit"), env), self.base / "explicit")
        for filename in ("host_install.py", "host_cli.py"):
            text = (SCRIPTS_DIR / filename).read_text(encoding="utf-8")
            for token in ("doubao-host", "DOUBAO_HOST", "DoubaoHost"):
                self.assertNotIn(token, text)

    def test_install_result_carries_backup_residual(self):
        self.install()
        older = self.add_older_version()
        self.bump_source("host_daemon.py", "print('daemon v3')\n")
        real_remove = hi._remove_tree_under

        def _flaky_remove(base, target):
            if Path(target) == older:
                raise hi.InstallError("remove_failed", "假占用")
            return real_remove(base, target)

        with mock.patch.object(hi, "_remove_tree_under", side_effect=_flaky_remove), \
                mock.patch.object(hi, "_schedule_delete_on_reboot", return_value=False):
            result = self.install()
        self.assertTrue(result["runtime_backup_residual"])
        self.assertIn(older.name, result["runtime_backup_residual"][0])

    def test_install_backup_residual_warns_on_stderr(self):
        self.install()
        older = self.add_older_version()
        self.bump_source("host_daemon.py", "print('daemon v5')\n")
        real_remove = hi._remove_tree_under

        def _flaky_remove(base, target):
            if Path(target) == older:
                raise hi.InstallError("remove_failed", "假占用")
            return real_remove(base, target)

        err = io.StringIO()
        with mock.patch.object(hi, "_remove_tree_under", side_effect=_flaky_remove), \
                mock.patch.object(hi, "_schedule_delete_on_reboot", return_value=False), \
                contextlib.redirect_stderr(err):
            result = self.install()
        residual = result["runtime_backup_residual"][0]
        self.assertIn(older.name, residual)
        self.assertIn("[WARN]", err.getvalue())
        self.assertIn(residual, err.getvalue())

    def test_write_warning_file_and_read_warning_file(self):
        victim = self.base / "warning-occupied.json"
        victim.write_text("占位", encoding="utf-8")
        hi._write_warning_file({"warning_path": str(victim)}, ["x"])
        self.assertEqual(victim.read_text(encoding="utf-8"), "占位")

        path = self.base / "warning.json"
        hi._write_warning_file({"warning_path": str(path)}, ["a", "b"])
        self.assertEqual(hi._read_warning_file({"warning_path": str(path)}), ["a", "b"])

        bad = self.base / "bad-warning.json"
        bad.write_text("{not json", encoding="utf-8")
        self.assertEqual(hi._read_warning_file({"warning_path": str(bad)}), [])
        nonlist = self.base / "nonlist-warning.json"
        nonlist.write_text(json.dumps({"warnings": "abc"}), encoding="utf-8")
        self.assertEqual(hi._read_warning_file({"warning_path": str(nonlist)}), [])
        self.assertEqual(hi._read_warning_file({}), [])

    def test_cli_uninstall_delegated_output_passthrough(self):
        self.install()
        delegated = {
            "delegated": True,
            "delegate_output": "  install_root=runtime-root runtime=removed marker=removed\n",
        }
        with mock.patch.object(hi, "uninstall", return_value=delegated):
            rc, out = self.run_capture(cli.cmd_uninstall, str(self.root))
        self.assertEqual(rc, 0)
        self.assertIn("install_root=runtime-root", out)
        self.assertNotIn("marker=absent", out)

    def test_cli_uninstall_delegated_empty_output_falls_back(self):
        base = {
            "delegated": True,
            "install_root": str(self.root),
            "runtime_dir": str(hi.runtime_dir(self.root)),
            "data_dir": str(self.data),
            "runtime_removed": True,
            "marker_removed": True,
            "task_name": hi.TASK_NAME,
            "task_state": "absent",
            "task_removed": True,
            "data_state": "preserved",
            "purged_dirs": [],
        }
        for output in ("", None, "  \n  "):
            with self.subTest(output=output):
                with mock.patch.object(hi, "uninstall", return_value=dict(base, delegate_output=output)):
                    rc, out = self.run_capture(cli.cmd_uninstall, str(self.root))
                self.assertEqual(rc, 0, out)
                self.assertIn(f"install_root={self.root}", out)
                self.assertIn("marker=removed", out)
                self.assertIn("runtime=removed", out)
                self.assertIn("data=preserved", out)
                self.assertNotIn("[STOP]", out)

    def test_uninstall_corrupt_runtime_falls_back(self):
        self.install()
        (self.root / "runtime" / "host_cli.py").write_text("print('x')\n", encoding="utf-8")
        with mock.patch.object(hi.subprocess, "run") as run:
            result = self.uninstall()
        run.assert_not_called()
        self.assertFalse(result.get("delegated"))
        self.assertTrue(result["runtime_removed"])
        self.assertFalse((self.root / "runtime").exists())


class MigrationTests(InstallFlowBase):
    """migration: B1 提权可逆 rename 收养 + 委托路径退役 + 迁移后幂等/降级守卫。"""

    STUB_HEALTH = False

    def setUp(self):
        super().setUp()
        self.health_resp = {
            "ok": True, "code": "ok", "runtime_version": hi.RUNTIME_VERSION,
            "protocol_version": hi.PROTOCOL_VERSION, "daemon_pid": 4242,
        }
        self.stack.enter_context(mock.patch.object(hi, "_health_probe",
                                                   side_effect=lambda *a, **k: self.health_resp))
        self.stack.enter_context(mock.patch.object(hi, "_health_window_params",
                                                   return_value=(0.02, 0.005, 0.3)))
        self.order = []
        self.acl_error = None
        self.harden_error = None
        self.verify_self_error = None
        self.rename_error = None
        self.rmdir_error = None
        self.launcher_error = None
        self.write_current_error = None
        self.stop_daemon_error = None
        self.deploy_error = None
        self.invoke_payloads = []
        self.ensure_stop_args = []
        self.harden_calls = 0
        self.rename_calls = 0
        self._real_deploy = hi._deploy_version_dir
        self._real_write_current = hi.write_current
        self._real_deploy_launcher = hi.deploy_launcher
        self._real_harden_tree_acl = hi._harden_tree_acl
        self._real_verify_self = hi._verify_version_dir_self
        self._real_invoke_apply = hi._invoke_apply
        self._real_ensure_daemon_stopped = hi._ensure_daemon_stopped
        self._real_rename = os.rename
        self._real_rmdir = os.rmdir
        self.stack.enter_context(mock.patch.object(hi, "_apply_protected_acl", side_effect=self._spy_acl))
        self.stack.enter_context(mock.patch.object(hi, "_harden_tree_acl", side_effect=self._spy_harden_tree_acl))
        self.stack.enter_context(mock.patch.object(hi, "_verify_version_dir_self", side_effect=self._spy_verify_self))
        self.stack.enter_context(mock.patch.object(hi, "deploy_launcher", side_effect=self._spy_deploy_launcher))
        self.stack.enter_context(mock.patch.object(hi, "write_current", side_effect=self._spy_write_current))
        self.stack.enter_context(mock.patch.object(hi, "_deploy_version_dir", side_effect=self._spy_deploy))
        self.stack.enter_context(mock.patch.object(hi, "_ensure_daemon_stopped",
                                                   side_effect=self._spy_ensure_daemon_stopped))
        self.stack.enter_context(mock.patch.object(hi, "_invoke_apply", side_effect=self._spy_invoke_apply))
        self.stack.enter_context(mock.patch.object(hi, "_stop_daemon_for_change",
                                                   side_effect=self._fake_stop_daemon_change))
        self.stack.enter_context(mock.patch.object(hi.os, "rename", side_effect=self._spy_rename))
        self.stack.enter_context(mock.patch.object(hi.os, "rmdir", side_effect=self._spy_rmdir))
        self.task_state = "present"
        self.running = True

    # ---------------------------------------------------------- 打桩/夹具

    def _spy_acl(self, *args, **kwargs):
        self.order.append("acl")
        if self.acl_error is not None:
            raise self.acl_error
        return None

    def _spy_harden_tree_acl(self, *args, **kwargs):
        self.harden_calls += 1
        self.order.append("harden")
        if self.harden_error is not None:
            raise self.harden_error
        return self._real_harden_tree_acl(*args, **kwargs)

    def _spy_verify_self(self, *args, **kwargs):
        self.order.append("verify_self")
        if self.verify_self_error is not None:
            raise self.verify_self_error
        return self._real_verify_self(*args, **kwargs)

    def _spy_ensure_daemon_stopped(self, task_exists):
        self.ensure_stop_args.append(task_exists)
        return self._real_ensure_daemon_stopped(task_exists)

    def _spy_invoke_apply(self, payload):
        self.invoke_payloads.append(payload)
        self.order.append("invoke")
        return self._real_invoke_apply(payload)

    def _spy_rename(self, src, dst):
        self.rename_calls += 1
        self.order.append("rename")
        if self.rename_error is not None and self.rename_calls == self.rename_error[0]:
            raise self.rename_error[1]
        return self._real_rename(src, dst)

    def _spy_rmdir(self, path, *args, **kwargs):
        if self.rmdir_error is not None and Path(path).name == hi.VERSIONS_SUBDIR:
            raise self.rmdir_error
        return self._real_rmdir(path, *args, **kwargs)

    def _spy_deploy_launcher(self, root):
        self.order.append("launcher")
        if self.launcher_error is not None:
            raise self.launcher_error
        return self._real_deploy_launcher(root)

    def _spy_write_current(self, root, name):
        self.order.append("pointer")
        if self.write_current_error is not None:
            raise self.write_current_error
        return self._real_write_current(root, name)

    def _spy_deploy(self, *args, **kwargs):
        self.order.append("deploy")
        if self.deploy_error is not None:
            raise self.deploy_error
        return self._real_deploy(*args, **kwargs)

    def _fake_stop_daemon_change(self, task_exists):
        self.order.append("stop")
        if self.stop_daemon_error is not None:
            raise self.stop_daemon_error
        self.running = False
        return True

    def install(self, **kwargs):
        kwargs.setdefault("source_dir", str(self.src))
        kwargs.setdefault("environ", self.env)
        return hi.install(str(self.root), **kwargs)

    def _setup_flat_layout(self, *, source_dir=None):
        """构造真实旧扁平安装(runtime + 根 version.json), 返回旧 marker。"""
        legacy = self.install_flat_fixture(source_dir=source_dir)
        self.assertTrue(hi.version_path(self.root).is_file())
        self.assertTrue(hi.runtime_dir(self.root).is_dir())
        self.assertFalse(hi.current_path(self.root).exists())
        self.assertFalse(hi.versions_dir(self.root).exists())
        self.task_state = "present"
        self.running = True
        self.order.clear()
        self.start_calls = 0
        self.rename_calls = 0
        self.invoke_payloads.clear()
        self.ensure_stop_args.clear()
        self.harden_calls = 0
        return self.marker()

    def _flat_snapshot(self):
        """旧扁平布局磁盘内容快照, 供回滚逐字节比对。"""
        snap = {}
        for path in sorted(hi.runtime_dir(self.root).rglob("*")):
            if path.is_file():
                snap[str(path.relative_to(self.root))] = path.read_bytes()
        marker_path = hi.version_path(self.root)
        if marker_path.is_file():
            snap[marker_path.name] = marker_path.read_bytes()
        return snap

    def _assert_flat_restored(self, snap):
        self.assertEqual(self._flat_snapshot(), snap)
        self.assertFalse(hi.current_path(self.root).exists())
        self.assertFalse(hi.versions_dir(self.root).exists())
        self.assertTrue(hi.version_path(self.root).is_file())
        self.assertTrue(hi.runtime_dir(self.root).is_dir())

    # ---------------------------------------------------------- 用例

    def test_migration_success_adopts_flat_layout_and_idempotent_reinstall(self):
        """F1/F4/F9/F12: 提权 B1 收养落新布局, 返回摘要保留停启历史, 迁移后幂等重装零部署零改名。"""
        marker = self._setup_flat_layout()
        adopted = hi.version_dir_name(marker["runtime_version"], marker["source_digest"])
        result = self.install()
        self.assertEqual(hi.read_current(self.root), adopted)
        self.assertEqual(hi.resolve_active_version(self.root)["name"], adopted)
        self.assertFalse(hi.version_path(self.root).exists())
        self.assertTrue((hi.versions_dir(self.root) / adopted / hi.VERSION_FILENAME).is_file())
        self.assertEqual(hi.verify_launcher(self.root), hi.LAUNCHER_SHA256)
        self.assertEqual(
            hi._file_manifest(hi.versions_dir(self.root) / adopted),
            hi.build_source_manifest(str(self.src))["files"],
        )
        # F12: 返回值事实与完整关键步骤序列
        self.assertEqual(result["adopted_name"], adopted)
        self.assertEqual(result["previous_version"], marker["runtime_version"])
        self.assertEqual(result["adopt_task_state"], "present")
        self.assertTrue(result["daemon_was_running"])
        self.assertTrue(result["daemon_stopped"])
        self.assertTrue(result["daemon_started"])
        self.assertFalse(result["runtime_changed"])
        key_steps = [x for x in self.order
                     if x in ("invoke", "stop", "rename", "verify_self", "launcher", "pointer", "deploy")]
        self.assertEqual(key_steps[:7], ["stop", "invoke", "rename", "rename", "verify_self", "launcher", "pointer"])
        self.assertEqual(set(key_steps[7:]), {"verify_self"})
        self.assertTrue(self.running)
        self.assertGreaterEqual(self.harden_calls, 1)
        # F1: ACL 加固/rename/部署/写指针全部在 invoke 之后(提权载荷内), 且载荷声明 adopt + stop_daemon
        self.assertLess(self.order.index("invoke"), self.order.index("acl"))
        self.assertEqual(self.invoke_payloads[0]["layout"], "adopt")
        self.assertTrue(self.invoke_payloads[0]["stop_daemon"])
        # 迁移后幂等重装: 无任何改名/部署/提权/停启(仅版本目录自校验复用)
        self.order.clear()
        self.elevated_calls = 0
        again = self.install()
        self.assertFalse(again["runtime_changed"])
        self.assertEqual(set(self.order), {"verify_self"})
        self.assertEqual(self.elevated_calls, 0)
        self.assertEqual(hi.read_current(self.root), adopted)

    def test_migration_elevated_stops_daemon_when_parent_prestop_fails(self):
        """F2: 非提权父进程预停失败不中止, 提权侧按实时任务面停 daemon 后收养成功。"""
        self._setup_flat_layout()
        with mock.patch.object(hi, "_try_stop_daemon_for_change", return_value=False):
            result = self.install()
        self.assertIn(True, self.ensure_stop_args)
        self.assertTrue(result["daemon_was_running"])
        self.assertTrue(self.running)
        self.assertEqual(hi.read_current(self.root), result["adopted_name"])

    def test_migration_then_upgrade_uses_version_transaction(self):
        """收养基线后源变更 → 走 §03 版本目录升级事务, 保留基线版本目录供回滚。"""
        marker = self._setup_flat_layout()
        adopted = hi.version_dir_name(marker["runtime_version"], marker["source_digest"])
        self.install()
        self.bump_source("host_daemon.py", "print('daemon v2')\n")
        self.order.clear()
        result = self.install()
        self.assertTrue(result["runtime_changed"])
        self.assertEqual(result["previous_version"], marker["runtime_version"])
        self.assertIn("deploy", self.order)
        self.assertLess(self.order.index("deploy"), self.order.index("pointer"))
        self.assertTrue((hi.versions_dir(self.root) / adopted).is_dir())
        self.assertEqual(hi.read_current(self.root), hi.version_dir_name(
            hi.RUNTIME_VERSION, hi.build_source_manifest(str(self.src))["digest"]))

    def test_migration_validation_rejects_corrupt_flat_layout(self):
        """F5: 磁盘清单不符与 REQUIRED_SOURCE_FILES 守卫都真命中, 旧布局逐字节不变。"""
        self._setup_flat_layout()
        original_daemon = (hi.runtime_dir(self.root) / "host_daemon.py").read_bytes()
        (hi.runtime_dir(self.root) / "host_daemon.py").write_text("tampered\n", encoding="utf-8")
        snap = self._flat_snapshot()
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertEqual(self._flat_snapshot(), snap)
        self.assertEqual(self.order, [])
        # 同步从 marker files 移除必需脚本并重算 source_digest, 使磁盘清单一致以真命中 REQUIRED_SOURCE_FILES 守卫
        (hi.runtime_dir(self.root) / "host_daemon.py").write_bytes(original_daemon)
        marker = self.marker()
        marker["files"].pop("host_protocol.py")
        marker["source_digest"] = hi._manifest_digest(marker["files"])
        hi.host_state.atomic_write_json(hi.version_path(self.root), marker)
        (hi.runtime_dir(self.root) / "host_protocol.py").unlink()
        self.assertEqual(hi._file_manifest(hi.runtime_dir(self.root)), marker["files"])
        snap = self._flat_snapshot()
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertEqual(self._flat_snapshot(), snap)
        self.assertEqual(self.order, [])

    def test_migration_downgrade_guard_before_rename(self):
        """F10: force=False 拒绝; force=True 高版本扁平布局收养并升级至当前源版本。"""
        self._setup_flat_layout()
        marker = self.marker()
        hi.host_state.atomic_write_json(hi.version_path(self.root), dict(
            marker, runtime_version="9.9.9"))
        snap = self._flat_snapshot()
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "downgrade_refused")
        self.assertEqual(self.order, [])
        self.assertEqual(self.start_calls, 0)
        self.assertEqual(self._flat_snapshot(), snap)
        # force=True: 先收养 9.9.9 基线, 再经版本事务升级至 RUNTIME_VERSION
        result = self.install(force=True)
        self.assertEqual(result["adopted_name"], hi.version_dir_name("9.9.9", marker["source_digest"]))
        self.assertEqual(hi.read_current(self.root), hi.version_dir_name(
            hi.RUNTIME_VERSION, hi.build_source_manifest(str(self.src))["digest"]))
        self.assertTrue((hi.versions_dir(self.root) / result["adopted_name"]).is_dir())
        self.assertFalse(hi.version_path(self.root).exists())
        self.assertTrue(self.running)

    def test_migration_rejects_links_on_layout_paths(self):
        """F11: current/versions/marker/runtime 符号链接与 Windows junction 全部拒绝。"""
        flat_marker = self._setup_flat_layout()
        try:
            os.symlink(self.base / "nonexistent-target", hi.current_path(self.root))
        except OSError as exc:
            self.skipTest(f"当前环境无创建符号链接权限: {exc}")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")
        hi.current_path(self.root).unlink()

        os.symlink(self.base / "nonexistent-versions", hi.versions_dir(self.root))
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")
        hi.versions_dir(self.root).unlink()

        hi.version_path(self.root).unlink()
        os.symlink(self.base / "nonexistent-marker", hi.version_path(self.root))
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")
        hi.version_path(self.root).unlink()
        # 恢复根 marker
        hi.host_state.atomic_write_json(hi.version_path(self.root), flat_marker)

        runtime = hi.runtime_dir(self.root)
        backup = self.base / "runtime-backup"
        os.rename(runtime, backup)
        os.symlink(backup, runtime)
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "unsafe_path")
        runtime.unlink()
        os.rename(backup, runtime)

        # Windows junction: 以 _is_link_or_junction 命中模拟, 不依赖环境变量权限
        for path in (hi.versions_dir(self.root), hi.runtime_dir(self.root), hi.version_path(self.root)):
            with self.subTest(junction=path.name), \
                    mock.patch.object(hi, "_is_link_or_junction",
                                      side_effect=lambda p, target=path: Path(p) == target):
                expected = "unsafe_path" if path == hi.runtime_dir(self.root) else "corrupt_install"
                with self.assertRaises(hi.InstallError) as ctx:
                    self.install()
                self.assertEqual(ctx.exception.code, expected)

    def test_migration_rejects_missing_marker_runtime_and_existing_target(self):
        """F11: marker 缺失(非纯启动器)、marker 在 runtime 缺失、目标版本目录已存在均 corrupt_install。"""
        self._setup_flat_layout()
        snap = self._flat_snapshot()
        # marker 存在但 runtime 缺失
        runtime = hi.runtime_dir(self.root)
        shutil.rmtree(runtime)
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")
        # 重建 flat 用于后续分支
        self._setup_flat_layout()
        # marker 缺失但 runtime 非纯启动器目录
        marker = self.marker()
        hi.version_path(self.root).unlink()
        (hi.runtime_dir(self.root) / "stray.py").write_text("stray\n", encoding="utf-8")
        snap = self._flat_snapshot()
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertEqual(self._flat_snapshot(), snap)
        # 目标版本目录已存在: 直调 _adopt_flat_layout_locked 命中目标存在守卫
        hi.host_state.atomic_write_json(hi.version_path(self.root), marker)
        target_name = hi.version_dir_name(marker["runtime_version"], marker["source_digest"])
        (hi.versions_dir(self.root) / target_name).mkdir(parents=True)
        snap = self._flat_snapshot()
        with self.assertRaises(hi.InstallError) as ctx:
            hi._adopt_flat_layout_locked(self.root, hi._version_tuple(hi.RUNTIME_VERSION), force=False)
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertEqual(self._flat_snapshot(), snap)

    def test_migration_stop_daemon_failure_keeps_flat_layout(self):
        """停旧 daemon 失败即中止, 尚未 rename, 旧扁平布局与 daemon 完好。"""
        self._setup_flat_layout()
        snap = self._flat_snapshot()
        self.stop_daemon_error = hi.InstallError("daemon_running", "假停不掉")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "daemon_running")
        self._assert_flat_restored(snap)
        self.assertTrue(self.running)
        self.assertEqual(self.start_calls, 0)

    def test_migration_rollback_on_versions_acl_failure(self):
        """versions 容器 ACL 加固失败: 回滚新建的 versions 目录, 旧扁平布局完好且重启 daemon。"""
        self._setup_flat_layout()
        snap = self._flat_snapshot()
        self.acl_error = hi.InstallError("acl_failed", "假 ACL 失败")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "acl_failed")
        self._assert_flat_restored(snap)
        self.assertEqual(self.start_calls, 1)
        self.assertTrue(self.running)

    def test_migration_rollback_on_runtime_rename_failure(self):
        """runtime → versions/<old> rename 失败: 旧扁平布局完好且重启 daemon。"""
        self._setup_flat_layout()
        snap = self._flat_snapshot()
        self.rename_error = (1, OSError("假 rename 失败"))
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "os_error")
        self._assert_flat_restored(snap)
        self.assertEqual(self.start_calls, 1)
        self.assertTrue(self.running)

    def test_migration_rollback_on_marker_move_failure(self):
        """根 version.json 搬入版本目录失败: 回滚 runtime rename, 旧扁平布局完好且重启 daemon。"""
        self._setup_flat_layout()
        snap = self._flat_snapshot()
        self.rename_error = (2, OSError("假 marker 移动失败"))
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "os_error")
        self._assert_flat_restored(snap)
        self.assertEqual(self.start_calls, 1)
        self.assertTrue(self.running)

    def test_migration_rollback_on_launcher_deploy_failure(self):
        """固定启动器部署失败: 回滚 marker 与 runtime rename, 旧扁平布局完好且重启 daemon。"""
        self._setup_flat_layout()
        snap = self._flat_snapshot()
        self.launcher_error = hi.InstallError("corrupt_install", "假启动器失败")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self._assert_flat_restored(snap)
        self.assertEqual(self.start_calls, 1)
        self.assertTrue(self.running)

    def test_migration_rollback_on_write_current_failure(self):
        """写 current 失败: 回滚启动器目录 + marker + runtime rename, 旧扁平布局完好且重启 daemon。"""
        self._setup_flat_layout()
        snap = self._flat_snapshot()
        self.write_current_error = hi.InstallError("corrupt_install", "假写指针失败")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self._assert_flat_restored(snap)
        self.assertEqual(self.start_calls, 1)
        self.assertTrue(self.running)

    def test_migration_rollback_on_verify_self_and_harden_failure(self):
        """F9: _verify_version_dir_self 与 _harden_tree_acl 两步失败均逆序回滚并重启 daemon。"""
        self._setup_flat_layout()
        for attr in ("verify_self_error", "harden_error"):
            with self.subTest(step=attr):
                self.start_calls = 0
                snap = self._flat_snapshot()
                setattr(self, attr, hi.InstallError("corrupt_install", f"假 {attr} 失败"))
                with self.assertRaises(hi.InstallError) as ctx:
                    self.install()
                self.assertEqual(ctx.exception.code, "corrupt_install")
                self._assert_flat_restored(snap)
                self.assertEqual(self.start_calls, 1)
                self.assertTrue(self.running)
                setattr(self, attr, None)

    def test_migration_rollback_without_daemon_running_does_not_restart(self):
        """F8: 收养前 daemon 未在线时回滚不重启 daemon, 旧扁平布局恢复。"""
        self._setup_flat_layout()
        snap = self._flat_snapshot()
        self.running = False
        self.start_calls = 0
        self.acl_error = hi.InstallError("acl_failed", "假 ACL 失败")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "acl_failed")
        self._assert_flat_restored(snap)
        self.assertEqual(self.start_calls, 0)
        self.assertFalse(self.running)

    def test_migration_rollback_incomplete_reports_and_warns(self):
        """F3/F18: 回滚 rmdir 失败留半迁移态时落告警/error 并抛 adopt_rollback_failed, __cause__ 保留原异常。"""
        self._setup_flat_layout()
        self.acl_error = hi.InstallError("acl_failed", "假 ACL 失败")
        self.rmdir_error = OSError("假 rmdir 失败")
        with mock.patch.object(hi, "_write_warning_file", wraps=hi._write_warning_file) as warn:
            with mock.patch.object(hi, "_write_error_file", wraps=hi._write_error_file) as err:
                with self.assertRaises(hi.InstallError) as ctx:
                    self.install()
        self.assertEqual(ctx.exception.code, "adopt_rollback_failed")
        self.assertIn("请手工核查", str(ctx.exception))
        self.assertIsInstance(ctx.exception.__cause__, hi.InstallError)
        self.assertEqual(ctx.exception.__cause__.code, "acl_failed")
        self.assertTrue(warn.called)
        self.assertIn("B1 收养回滚未完成", str(warn.call_args.args[1]))
        self.assertTrue(err.called)
        self.assertEqual(err.call_args.args[1], "adopt_rollback_failed")
        self.assertIn("请手工核查", str(err.call_args.args[2]))
        self.assertTrue(hi.versions_dir(self.root).exists())

    def test_fresh_install_via_tx_deploys_launcher_and_pointer(self):
        """新鲜安装不再委托: 直接走新版事务, 固定启动器/版本目录/current/任务全部落地。"""
        result = self.install()
        self.assertTrue(result["runtime_changed"])
        self.assertEqual(hi.read_current(self.root), hi.version_dir_name(
            hi.RUNTIME_VERSION, hi.build_source_manifest(str(self.src))["digest"]))
        self.assertEqual(hi.verify_launcher(self.root), hi.LAUNCHER_SHA256)
        self.assertEqual(hi.resolve_active_version(self.root)["marker"]["runtime_version"], hi.RUNTIME_VERSION)
        self.assertTrue(self.task_state == "present")

    def test_no_delegation_symbols_in_production_paths(self):
        """F7: 10 个退役委托符号全部消失防回潮, 生产路径不起子进程。"""
        for symbol in ("_delegate_uninstall", "_runtime_uninstall_entry", "_uninstall_should_delegate",
                       "_delegate_python", "_install_should_delegate", "DELEGATE_TIMEOUT_SECONDS",
                       "_guard_downgrade_before_delegation", "_is_current_installation",
                       "SELF_UNINSTALL_CLI", "SELF_UNINSTALL_INSTALLER"):
            self.assertFalse(hasattr(hi, symbol), symbol)
        with mock.patch.object(hi.subprocess, "run", side_effect=AssertionError("禁止委托子进程")) as run:
            self.install()
            self.uninstall()
        run.assert_not_called()

    # ---------------------------------------------------------- r2 复评 F13–F20

    def test_migration_rollback_manifest_verify_error_collected(self):
        """F13: 回滚复核 _file_manifest 抛错被收集进 rollback_errors, 不掩盖原异常且 daemon 仍恢复。"""
        self._setup_flat_layout()
        self.acl_error = hi.InstallError("acl_failed", "假 ACL 失败")
        real_manifest = hi._file_manifest
        calls = {"n": 0}

        def _flaky_manifest(path):
            calls["n"] += 1
            # 前 3 次: build_source_manifest / 父侧校验 / 提权侧校验; 第 4 次为回滚复核
            if calls["n"] >= 4:
                raise OSError("假清单读取失败")
            return real_manifest(path)

        with mock.patch.object(hi, "_file_manifest", side_effect=_flaky_manifest):
            with mock.patch.object(hi, "_write_warning_file", wraps=hi._write_warning_file) as warn:
                with self.assertRaises(hi.InstallError) as ctx:
                    self.install()
        self.assertGreaterEqual(calls["n"], 4)
        self.assertEqual(ctx.exception.code, "adopt_rollback_failed")
        self.assertEqual(ctx.exception.__cause__.code, "acl_failed")
        self.assertIn("复核旧运行时内容失败", str(warn.call_args.args[1]))
        self.assertTrue(self.running)

    def test_migration_rollback_orphan_daemon_reports_manual_restart(self):
        """F16: 孤儿 daemon(live_task_exists=False)回滚不 _start_task, 告警提示人工重启。"""
        self._setup_flat_layout()
        self.task_state = "absent"
        snap = self._flat_snapshot()
        self.acl_error = hi.InstallError("acl_failed", "假 ACL 失败")
        with mock.patch.object(hi, "_write_warning_file", wraps=hi._write_warning_file) as warn:
            with self.assertRaises(hi.InstallError) as ctx:
                self.install()
        self.assertEqual(ctx.exception.code, "adopt_rollback_failed")
        self.assertEqual(ctx.exception.__cause__.code, "acl_failed")
        self.assertIn("无计划任务托管, 需人工重启", str(warn.call_args.args[1]))
        self.assertEqual(self.start_calls, 0)
        self._assert_flat_restored(snap)

    def test_migration_rollback_start_task_failure_collected(self):
        """F16: 回滚中 _start_task 抛错被收集进 rollback_errors, 抛 adopt_rollback_failed 并告警。"""
        self._setup_flat_layout()
        self.acl_error = hi.InstallError("acl_failed", "假 ACL 失败")
        with mock.patch.object(hi, "_start_task",
                               side_effect=hi.InstallError("task_start_failed", "假启动任务失败")):
            with mock.patch.object(hi, "_write_warning_file", wraps=hi._write_warning_file) as warn:
                with self.assertRaises(hi.InstallError) as ctx:
                    self.install()
        self.assertEqual(ctx.exception.code, "adopt_rollback_failed")
        self.assertEqual(ctx.exception.__cause__.code, "acl_failed")
        self.assertIn("重启计划任务", str(warn.call_args.args[1]))
        self.assertIn("假启动任务失败", str(warn.call_args.args[1]))

    def test_migration_noop_when_root_marker_missing_and_only_launcher(self):
        """F17: 缺根 marker 且 runtime 仅余有效固定启动器 → no-op 交事务; 篡改/_sha256_file OSError 则 corrupt_install。"""
        self._setup_flat_layout()
        runtime = hi.runtime_dir(self.root)
        shutil.rmtree(runtime)
        hi.version_path(self.root).unlink()
        self._real_deploy_launcher(self.root)
        result = self.install()
        self.assertEqual([p["layout"] for p in self.invoke_payloads], ["versioned"])
        self.assertTrue(result["runtime_changed"])
        self.assertEqual(hi.read_current(self.root), hi.version_dir_name(
            hi.RUNTIME_VERSION, hi.build_source_manifest(str(self.src))["digest"]))

        # 篡改固定启动器内容 → sha256 不匹配
        shutil.rmtree(runtime)
        hi.current_path(self.root).unlink()
        shutil.rmtree(hi.versions_dir(self.root))
        runtime.mkdir()
        (runtime / hi.LAUNCHER_FILENAME).write_bytes(b"tampered\n")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")
        # _sha256_file 抛 OSError 子分支(仅对启动器注入, 避免影响 build_source_manifest)
        real_sha256 = hi._sha256_file

        def _flaky_sha256(path):
            p = Path(path)
            if p.name == hi.LAUNCHER_FILENAME and p.parent == runtime:
                raise OSError("假读取失败")
            return real_sha256(path)

        with mock.patch.object(hi, "_sha256_file", side_effect=_flaky_sha256):
            with self.assertRaises(hi.InstallError) as ctx:
                self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")

    def test_migration_uac_window_daemon_promoted_to_running(self):
        """F19/F15: 父进程未见 daemon 而提权侧 _daemon_running() 转 True → 提权停 daemon 且摘要如实回报; 失败回滚重启。"""
        self._setup_flat_layout()
        self.running = False
        real_invoke = hi._invoke_apply

        def _promote_then_invoke(payload):
            self.running = True  # UAC 等待窗口内被计划任务拉起
            return real_invoke(payload)

        with mock.patch.object(hi, "_invoke_apply", side_effect=_promote_then_invoke):
            result = self.install()
        self.assertFalse(self.invoke_payloads[0]["daemon_was_running"])
        self.assertIn(True, self.ensure_stop_args)
        self.assertTrue(result["daemon_was_running"])
        self.assertTrue(result["daemon_stopped"])
        self.assertTrue(self.running)
        self.assertEqual(hi.read_current(self.root), result["adopted_name"])

        # 同场景注入收养失败 → 回滚依 stopped_daemon 重启 daemon
        shutil.rmtree(self.root)
        self._setup_flat_layout()
        self.running = False
        self.start_calls = 0
        self.acl_error = hi.InstallError("acl_failed", "假 ACL 失败")
        with mock.patch.object(hi, "_invoke_apply", side_effect=_promote_then_invoke):
            with self.assertRaises(hi.InstallError) as ctx:
                self.install()
        self.assertEqual(ctx.exception.code, "acl_failed")
        self.assertIn(True, self.ensure_stop_args)
        self.assertEqual(self.start_calls, 1)
        self.assertTrue(self.running)

    def test_migration_apply_adopt_payload_guards(self):
        """F20: 提权载荷前置守卫直接命中(adopted_name 不符/target 已存在/路径为链接), 磁盘零改动。"""
        marker = self._setup_flat_layout()
        old_name = hi.version_dir_name(marker["runtime_version"], marker["source_digest"])
        base_payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "install",
            "layout": "adopt",
            "root": str(self.root),
            "adopted_name": old_name,
            "stop_daemon": False,
            "task_exists": True,
            "daemon_was_running": False,
        }
        snap = self._flat_snapshot()
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(dict(base_payload, adopted_name=hi.version_dir_name("1.0.0", "deadbeef")))
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertEqual(self._flat_snapshot(), snap)

        hi.versions_dir(self.root).mkdir()
        (hi.versions_dir(self.root) / old_name).mkdir()
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(base_payload)
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertEqual(self._flat_snapshot(), snap)
        (hi.versions_dir(self.root) / old_name).rmdir()
        hi.versions_dir(self.root).rmdir()

        try:
            os.symlink(self.base / "nonexistent-versions", hi.versions_dir(self.root))
        except OSError as exc:
            self.skipTest(f"当前环境无创建符号链接权限: {exc}")
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(base_payload)
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertEqual(self._flat_snapshot(), snap)


class LayoutPointerTests(unittest.TestCase):
    """layout-pointer: 版本目录布局 + current 原子指针 + 统一 resolver + 固定薄启动器。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.root = self.base / "install"
        self.data = self.base / "data"
        self.root.mkdir()
        # 临时目录不做真实 WinACL 加固(与 InstallTxTests.setUp 一致, 真 ACL 仅留给 RealAclTest),
        # 避免非提权会话调用 SetNamedSecurityInfoW 报 WinError 1307(F19)
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(mock.patch.object(hi, "_apply_protected_acl", return_value=None))

    def _setup_version_layout(self, version: str = "1.0.1", daemon_source: str | None = None):
        """建一份自洽的新布局: versions/<ver>-<digest8>/ 含 runtime .py + version.json, current 指向它。"""
        stage = hi.versions_dir(self.root) / "_stage"
        stage.mkdir(parents=True)
        for fname in ("host_daemon.py", "host_service.py", "host_protocol.py"):
            content = daemon_source if (daemon_source is not None and fname == "host_daemon.py") \
                else f"# {fname} {version}\n"
            (stage / fname).write_text(content, encoding="utf-8")
        manifest = hi.build_source_manifest(source_dir=stage)
        name = hi.version_dir_name(version, manifest["digest"])
        vdir = hi.version_dir(self.root, name)
        stage.rename(vdir)
        spec = hi._task_definition(self.root, self.data, python_exe="pythonw.exe")
        with mock.patch.object(hi, "RUNTIME_VERSION", version):
            hi._write_marker(
                vdir, manifest, spec,
                now="2026-12-23T00:00:00+00:00", installed_at="2026-12-23T00:00:00+00:00",
                data_dir=self.data, task_signature=spec["signature"],
            )
        hi.write_current(self.root, name)
        return name, vdir, manifest

    def test_version_dir_name_and_current_pointer_atomic(self):
        """版本目录名 <ver>-<digest8> 与 current 单行指针原子写/非法输入拒绝。"""
        self.assertEqual(hi.version_dir_name("1.0.1", "a" * 64), "1.0.1-aaaaaaaa")
        for bad in (("1.0", "a" * 64), ("bad", "a" * 64), ("1.0.1", "A" * 64),
                    ("1.0.1", "a1b2c3d4"), ("1.0.1", "g" * 64), ("1.0.1", None),
                    ("1.0.1", 123), ("١.٠.١", "a" * 64), (" 1.0.1", "a" * 64)):
            with self.subTest(bad=bad), self.assertRaises(hi.InstallError) as ctx:
                hi.version_dir_name(*bad)
            self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertNotIn(r"\d", hi._VERSION_DIR_RE.pattern)
        self.assertNotIn(r"\d", hi._VERSION_RE.pattern)
        self.assertNotIn(r"\d", hi.LAUNCHER_SOURCE)

        with mock.patch.object(hi.host_state, "atomic_write_bytes",
                               wraps=hi.host_state.atomic_write_bytes) as atomic:
            hi.write_current(self.root, "1.0.1-a1b2c3d4")
        atomic.assert_called_once()
        self.assertEqual(atomic.call_args.args, (hi.current_path(self.root), b"1.0.1-a1b2c3d4\n"))
        self.assertIn("before_replace", atomic.call_args.kwargs)
        self.assertEqual(hi.current_path(self.root).read_bytes(), b"1.0.1-a1b2c3d4\n")
        self.assertEqual(hi.read_current(self.root), "1.0.1-a1b2c3d4")

        # F6: 原子写失败不破坏原 current
        before = hi.current_path(self.root).read_bytes()
        with mock.patch.object(hi.host_state, "atomic_write_bytes", side_effect=OSError("disk full")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi.write_current(self.root, "1.0.1-b2c3d4e5")
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertEqual(hi.current_path(self.root).read_bytes(), before)

        for bad_name in ("1.0.1", "1.0.1-AAAAAAAA", "1.0.1-a1b2c3d", "1.0.1-a1b2c3d45",
                         "../1.0.1-a1b2c3d4", "1.0.1-a1b2c3d4\n2.0.0-00000000"):
            with self.subTest(bad_name=bad_name), self.assertRaises(hi.InstallError) as ctx:
                hi.write_current(self.root, bad_name)
            self.assertEqual(ctx.exception.code, "corrupt_install")
        hi.current_path(self.root).unlink()
        with self.assertRaises(hi.InstallError) as ctx:
            hi.read_current(self.root)
        self.assertEqual(ctx.exception.code, "corrupt_install")
        hi.current_path(self.root).write_bytes(b"\xff\xfe")
        with self.assertRaises(hi.InstallError) as ctx:
            hi.read_current(self.root)
        self.assertEqual(ctx.exception.code, "corrupt_install")

    def test_resolve_active_version_valid_and_full_branches(self):
        """resolver 全分支: 正常/缺失/格式非法/目录不存在/符号链接/marker 损坏与篡改一律 corrupt_install。"""
        name, vdir, manifest = self._setup_version_layout()
        resolved = hi.resolve_active_version(self.root)
        self.assertEqual(resolved["name"], name)
        self.assertEqual(resolved["version_dir"], vdir)
        self.assertEqual(resolved["marker"]["source_digest"], manifest["digest"])
        self.assertEqual(hi.read_active_version_marker(self.root), resolved["marker"])
        self.assertEqual(hi.current_path(self.root).read_text(encoding="utf-8"), f"{name}\n")

        def assert_corrupt(label):
            with self.subTest(label=label), self.assertRaises(hi.InstallError) as ctx:
                hi.resolve_active_version(self.root)
            self.assertEqual(ctx.exception.code, "corrupt_install")

        # 缺失 / 格式非法
        hi.current_path(self.root).unlink()
        assert_corrupt("missing current")
        bad_pointers = {
            "empty": b"",
            "no digest8": b"1.0.1\n",
            "uppercase": b"1.0.1-A1B2C3D4\n",
            "short digest8": b"1.0.1-a1b2c3d\n",
            "long digest8": b"1.0.1-a1b2c3d45\n",
            "two lines": b"1.0.1-a1b2c3d4\n2.0.0-00000000\n",
            "crlf": b"1.0.1-a1b2c3d4\r\n",
            "trailing space": b"1.0.1-a1b2c3d4 \n",
            "path traversal": b"../1.0.1-a1b2c3d4\n",
            "non utf8": b"\xff\xfe",
        }
        for label, raw in bad_pointers.items():
            hi.current_path(self.root).write_bytes(raw)
            assert_corrupt(label)

        # 目录不存在 / 符号链接
        hi.current_path(self.root).write_bytes(b"1.0.1-00000000\n")
        assert_corrupt("missing version dir")
        try:
            link = hi.versions_dir(self.root) / "1.0.1-00000000"
            link.symlink_to(vdir, target_is_directory=True)
        except (OSError, NotImplementedError):
            pass
        else:
            assert_corrupt("symlink version dir")
            link.unlink()
        hi.write_current(self.root, name)

        # marker 缺失 / 损坏 / 非 UTF-8 / digest 篡改
        marker_file = vdir / hi.VERSION_FILENAME
        marker_orig = marker_file.read_bytes()
        marker_file.unlink()
        assert_corrupt("missing marker")
        marker_file.write_text("{bad json", encoding="utf-8")
        assert_corrupt("corrupt json marker")
        marker_file.write_bytes(b"\xff\xfe")
        assert_corrupt("non utf8 marker")
        marker = json.loads(marker_orig.decode("utf-8"))
        marker["source_digest"] = "0" * 64
        hi.host_state.atomic_write_json(marker_file, marker)
        assert_corrupt("tampered source_digest")
        marker_file.write_bytes(marker_orig)

        # F9: _file_manifest 异常与 schema 过高折叠为 corrupt_install
        with mock.patch.object(hi, "_file_manifest", side_effect=hi.InstallError("read_failed", "boom")):
            assert_corrupt("file_manifest failure")
        marker = json.loads(marker_orig.decode("utf-8"))
        marker["schema"] = hi.MANIFEST_SCHEMA + 1
        hi.host_state.atomic_write_json(marker_file, marker)
        assert_corrupt("unsupported schema folded")
        marker_file.write_bytes(marker_orig)

        # F5: marker 为符号链接
        try:
            marker_file.unlink()
            marker_file.symlink_to(vdir / "host_daemon.py")
        except (OSError, NotImplementedError):
            marker_file.write_bytes(marker_orig)
        else:
            assert_corrupt("symlink marker")
            marker_file.unlink()
            marker_file.write_bytes(marker_orig)

        # 目录名与 marker 的 digest8 / runtime_version 不一致
        renamed = hi.versions_dir(self.root) / f"1.0.1-{'0' * 8}"
        vdir.rename(renamed)
        hi.write_current(self.root, renamed.name)
        assert_corrupt("digest8 mismatch with marker")
        renamed2 = hi.versions_dir(self.root) / f"9.9.9-{manifest['digest'][:8]}"
        renamed.rename(renamed2)
        hi.write_current(self.root, renamed2.name)
        assert_corrupt("runtime_version mismatch with marker")
        # 磁盘上 runtime 文件被改写(marker 未同步)
        vdir = renamed2
        hi.write_current(self.root, vdir.name)
        daemon = vdir / "host_daemon.py"
        daemon.write_text(daemon.read_text(encoding="utf-8") + "# tampered\n", encoding="utf-8")
        assert_corrupt("tampered runtime file")
        # F5: .py 为符号链接
        daemon_orig = daemon.read_bytes()
        try:
            daemon.unlink()
            daemon.symlink_to(vdir / "host_service.py")
        except (OSError, NotImplementedError):
            daemon.write_bytes(daemon_orig)
        else:
            assert_corrupt("symlink runtime py")
            daemon.unlink()
            daemon.write_bytes(daemon_orig)
        # F2: 部署期布局 ACL 固化(POSIX 降级跳过)
        hi.harden_layout_acl(self.root)

    def test_launcher_deploy_and_verify_integrity(self):
        """固定薄启动器原子部署与 sha256 固定校验项, 缺失/改写即 corrupt_install。"""
        self.assertEqual(hi.LAUNCHER_SHA256, hashlib.sha256(hi.LAUNCHER_SOURCE.encode("utf-8")).hexdigest())
        self.assertIn("os.execv", hi.LAUNCHER_SOURCE)
        self.assertNotIn("import host_", hi.LAUNCHER_SOURCE)
        with self.assertRaises(hi.InstallError) as ctx:
            hi.verify_launcher(self.root)
        self.assertEqual(ctx.exception.code, "corrupt_install")
        path = hi.launcher_path(self.root)

        # F7: 原子写失败 → corrupt_install 且无半部署 launcher 残留
        with mock.patch.object(hi.host_state, "atomic_write_bytes", side_effect=OSError("disk full")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi.deploy_launcher(self.root)
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertFalse(path.exists())

        path = hi.deploy_launcher(self.root)
        self.assertEqual(path, hi.launcher_path(self.root))
        self.assertEqual(hi.runtime_dir(self.root) / "host_daemon.py", path)
        self.assertEqual(path.read_text(encoding="utf-8"), hi.LAUNCHER_SOURCE)
        self.assertEqual(hi.verify_launcher(self.root), hi.LAUNCHER_SHA256)
        original = path.read_bytes()

        # F1/F7/F15: ACL 在 os.replace 前对临时文件应用; 失败则回滚, 保留旧启动器且错误码统一 corrupt_install
        with mock.patch.object(hi, "_apply_protected_acl",
                               wraps=hi._apply_protected_acl) as acl:
            hi.deploy_launcher(self.root)
        acl.assert_called_once()
        self.assertNotEqual(acl.call_args.args[0], path)
        new_source = hi.LAUNCHER_SOURCE + "# v2\n"
        replace_calls = []
        real_replace = os.replace

        def spy_replace(src, dst):
            replace_calls.append((Path(src).exists(), Path(dst).read_bytes() if Path(dst).exists() else None))
            return real_replace(src, dst)

        with mock.patch.object(hi, "LAUNCHER_SOURCE", new_source), \
                mock.patch.object(hi, "_apply_protected_acl",
                                  side_effect=hi.InstallError("acl_failed", "denied")), \
                mock.patch.object(os, "replace", side_effect=spy_replace):
            with self.assertRaises(hi.InstallError) as ctx:
                hi.deploy_launcher(self.root)
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertEqual(path.read_bytes(), original)
        self.assertNotEqual(path.read_bytes(), new_source.encode("utf-8"))
        self.assertEqual(replace_calls, [], "ACL 失败时不得执行 os.replace")
        self.assertEqual(sorted(p.name for p in hi.runtime_dir(self.root).iterdir()),
                         [hi.LAUNCHER_FILENAME])

        path.write_text(hi.LAUNCHER_SOURCE + "# tampered\n", encoding="utf-8")
        with self.assertRaises(hi.InstallError) as ctx:
            hi.verify_launcher(self.root)
        self.assertEqual(ctx.exception.code, "corrupt_install")
        # F4: 指向同内容副本的符号链接也拒绝
        twin = hi.runtime_dir(self.root) / "twin.py"
        twin.write_text(hi.LAUNCHER_SOURCE, encoding="utf-8")
        path.unlink()
        try:
            path.symlink_to(twin)
        except (OSError, NotImplementedError):
            path.write_bytes(hi.LAUNCHER_SOURCE.encode("utf-8"))
        else:
            with self.assertRaises(hi.InstallError) as ctx:
                hi.verify_launcher(self.root)
            self.assertEqual(ctx.exception.code, "corrupt_install")
            path.unlink()
        twin.unlink()
        path.write_bytes(hi.LAUNCHER_SOURCE.encode("utf-8"))
        self.assertEqual(hi.verify_launcher(self.root), hi.LAUNCHER_SHA256)
        path.unlink()
        with self.assertRaises(hi.InstallError) as ctx:
            hi.verify_launcher(self.root)
        self.assertEqual(ctx.exception.code, "corrupt_install")
        # F19: launcher_path 建为目录时 S_ISREG 拒绝
        path.mkdir()
        with self.assertRaises(hi.InstallError) as ctx:
            hi.verify_launcher(self.root)
        self.assertEqual(ctx.exception.code, "corrupt_install")
        path.rmdir()

    def test_launcher_execv_no_resident_intermediary(self):
        """拍板 A: 启动器复核版本清单后 os.execv 无常驻中间进程, PID 口径与 fail-fast。"""
        name, vdir, _manifest = self._setup_version_layout(
            daemon_source="import os, sys\nprint(os.getpid(), *sys.argv[1:])\n"
        )
        hi.deploy_launcher(self.root)
        launcher = hi.launcher_path(self.root)
        proc = subprocess.Popen(
            [sys.executable, str(launcher), "--data-dir", str(self.data)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
        )
        stdout, stderr = proc.communicate(timeout=30)
        self.assertEqual(proc.returncode, 0, stderr)
        parts = stdout.strip().split()
        self.assertEqual(parts[1:], ["--data-dir", str(self.data)])
        # 拍板 A: 启动器无常驻中间进程; POSIX 原地替换 PID 不变, Windows CPython 的
        # os.execv 为 spawn+exit(新 PID), 启动器已退出且不依赖启动器 PID。
        # _daemon_running(互斥体)此处用真实命名互斥体验证; _daemon_pipe_pid(管道反查)
        # 需真实 daemon 管道服务端, 由 test_daemon_pipe_pid_image_and_failure_paths 与真机自检覆盖,
        # 本用例只验证无常驻中间进程与 PID 关系, 不断言未搭建的管道反查。
        if os.name != "nt":
            self.assertEqual(parts[0], str(proc.pid), "POSIX 上 os.execv 必须保持 PID 不变")
        else:
            self.assertEqual(proc.returncode, 0)
            self.assertTrue(parts[0].isdigit())
            self.assertNotEqual(parts[0], str(proc.pid), "Windows spawn+exit 启动器 PID 与真实 daemon PID 不同")
            unique_mutex = f"Local\\commands-host-test-{os.getpid()}"
            guard = hi.host_daemon.SingleInstance(unique_mutex)
            self.assertTrue(guard.acquire())
            try:
                with mock.patch.object(hi.host_daemon, "default_mutex_name", return_value=unique_mutex):
                    self.assertTrue(hi._daemon_running(), "互斥体占用时 _daemon_running 必须为 True")
            finally:
                guard.release()
            with mock.patch.object(hi.host_daemon, "default_mutex_name", return_value=unique_mutex):
                self.assertFalse(hi._daemon_running())

        def assert_launcher_stop(label):
            with self.subTest(label=label):
                bad = subprocess.run([sys.executable, str(launcher)], capture_output=True, text=True,
                                     encoding="utf-8", timeout=30, check=False)
                self.assertEqual(bad.returncode, 2, bad.stderr)
                self.assertIn("corrupt_install", bad.stderr)

        # F8: current 格式非法 / 缺失 / 非 UTF-8
        hi.current_path(self.root).write_bytes(b"not-a-version-dir\n")
        assert_launcher_stop("bad current format")
        hi.current_path(self.root).unlink()
        assert_launcher_stop("missing current")
        hi.current_path(self.root).write_bytes(b"\xff\xfe")
        assert_launcher_stop("non utf8 current")
        hi.write_current(self.root, name)

        # F8: 目标 host_daemon.py 为符号链接
        daemon = vdir / "host_daemon.py"
        daemon_orig = daemon.read_bytes()
        try:
            daemon.unlink()
            daemon.symlink_to(vdir / "host_service.py")
        except (OSError, NotImplementedError):
            daemon.write_bytes(daemon_orig)
        else:
            assert_launcher_stop("symlink daemon")
            daemon.unlink()
            daemon.write_bytes(daemon_orig)

        # F2②: 目标 version.json source_digest 篡改 / 磁盘 .py 被改写
        marker_file = vdir / hi.VERSION_FILENAME
        marker_orig = marker_file.read_bytes()
        marker = json.loads(marker_orig.decode("utf-8"))
        marker["source_digest"] = "0" * 64
        hi.host_state.atomic_write_json(marker_file, marker)
        assert_launcher_stop("tampered source_digest")
        marker_file.write_bytes(marker_orig)
        daemon.write_bytes(daemon_orig + b"# tampered\n")
        assert_launcher_stop("tampered runtime file")
        daemon.write_bytes(daemon_orig)
        # 恢复后启动器恢复正常
        ok = subprocess.run([sys.executable, str(launcher)], capture_output=True, text=True,
                            encoding="utf-8", timeout=30, check=False)
        self.assertEqual(ok.returncode, 0, ok.stderr)

    def test_launcher_verify_marker_full_branches(self):
        """F14/F16: 启动器独立复核 schema/protocol_version 与 source_digest↔files 核心自洽及各类损坏。"""
        name, vdir, _manifest = self._setup_version_layout()
        hi.deploy_launcher(self.root)
        launcher = hi.launcher_path(self.root)
        marker_file = vdir / hi.VERSION_FILENAME
        marker_orig = marker_file.read_bytes()
        marker = json.loads(marker_orig.decode("utf-8"))

        def assert_stop(label):
            with self.subTest(label=label):
                res = subprocess.run([sys.executable, str(launcher)], capture_output=True,
                                     text=True, encoding="utf-8", timeout=30, check=False)
                self.assertEqual(res.returncode, 2, res.stderr)
                self.assertIn("corrupt_install", res.stderr)

        def restore():
            marker_file.write_bytes(marker_orig)

        # F14: schema / protocol_version
        for label, key, value in (
            ("schema too high", "schema", hi.MANIFEST_SCHEMA + 1),
            ("schema bool", "schema", True),
            ("schema str", "schema", "1"),
            ("protocol zero", "protocol_version", 0),
            ("protocol bool", "protocol_version", True),
            ("protocol str", "protocol_version", "1"),
        ):
            hi.host_state.atomic_write_json(marker_file, dict(marker, **{key: value}))
            assert_stop(label)
        restore()

        # F16: 核心自洽分支 —— 保持 source_digest 前 8 位与目录名一致而篡改 files
        tampered_files = {k: dict(v) for k, v in marker["files"].items()}
        first = next(iter(tampered_files))
        tampered_files[first]["size"] += 1
        bad = dict(marker, files=tampered_files)
        self.assertEqual(bad["source_digest"][:8], name.split("-")[1])
        hi.host_state.atomic_write_json(marker_file, bad)
        res = subprocess.run([sys.executable, str(launcher)], capture_output=True,
                             text=True, encoding="utf-8", timeout=30, check=False)
        self.assertEqual(res.returncode, 2, res.stderr)
        self.assertIn("corrupt_install", res.stderr)
        self.assertIn("source_digest 与 files 清单不一致", res.stderr)
        restore()

        # F16: files/meta schema 非法
        for label, bad_files in (
            ("files not dict", []),
            ("files empty", {}),
            ("bad filename", {"../evil.py": {"sha256": "a" * 64, "size": 1}}),
            ("bad meta sha256", {"host_daemon.py": {"sha256": "zz", "size": 1}}),
            ("bad meta size bool", {"host_daemon.py": {"sha256": "a" * 64, "size": True}}),
            ("bad meta size neg", {"host_daemon.py": {"sha256": "a" * 64, "size": -1}}),
        ):
            hi.host_state.atomic_write_json(marker_file, dict(marker, files=bad_files))
            assert_stop(label)
        restore()

        # F16: version.json 缺失 / 损坏 / 符号链接
        marker_file.unlink()
        assert_stop("missing version.json")
        marker_file.write_text("{bad json", encoding="utf-8")
        assert_stop("corrupt json version.json")
        marker_file.write_bytes(b"\xff\xfe")
        assert_stop("non utf8 version.json")
        marker_file.unlink()
        try:
            marker_file.symlink_to(vdir / "host_daemon.py")
        except (OSError, NotImplementedError):
            marker_file.write_bytes(marker_orig)
        else:
            assert_stop("symlink version.json")
            marker_file.unlink()
        restore()

        # F16: 目录内非 .py 条目为符号链接
        outside = self.base / "outside.txt"
        outside.write_text("# outside\n", encoding="utf-8")
        link = vdir / "notes.txt"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            pass
        else:
            assert_stop("symlink non-py entry")
            link.unlink()
        ok = subprocess.run([sys.executable, str(launcher)], capture_output=True,
                            text=True, encoding="utf-8", timeout=30, check=False)
        self.assertEqual(ok.returncode, 0, ok.stderr)

    def test_harden_tree_acl_rejects_links(self):
        """F12: _harden_tree_acl 遇符号链接/联接即报 corrupt_install, 不跟随到树外。"""
        outside = self.base / "outside"
        outside.mkdir()
        victim = outside / "victim.py"
        victim.write_text("# outside\n", encoding="utf-8")
        tree = self.root / "versions" / "1.0.1-a1b2c3d4"
        tree.mkdir(parents=True)
        (tree / "host_daemon.py").write_text("# inner\n", encoding="utf-8")
        (tree / "sub").mkdir()
        calls = []
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_apply_protected_acl",
                                  side_effect=lambda p, s: calls.append(Path(p))):
            link = tree / "link.py"
            try:
                link.symlink_to(victim)
            except (OSError, NotImplementedError):
                pass
            else:
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._harden_tree_acl(tree, hi._RUNTIME_ACL_SDDL)
                self.assertEqual(ctx.exception.code, "corrupt_install")
                self.assertEqual(calls, [])
                link.unlink()
            dirlink = tree / "dirlink"
            try:
                dirlink.symlink_to(outside, target_is_directory=True)
            except (OSError, NotImplementedError):
                pass
            else:
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._harden_tree_acl(tree, hi._RUNTIME_ACL_SDDL)
                self.assertEqual(ctx.exception.code, "corrupt_install")
                self.assertEqual(calls, [])
                dirlink.unlink()
            rootlink = self.root / "versions" / "rootlink"
            try:
                rootlink.symlink_to(tree, target_is_directory=True)
            except (OSError, NotImplementedError):
                pass
            else:
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._harden_tree_acl(rootlink, hi._RUNTIME_ACL_SDDL)
                self.assertEqual(ctx.exception.code, "corrupt_install")
                self.assertEqual(calls, [])
                rootlink.unlink()
            hi._harden_tree_acl(tree, hi._RUNTIME_ACL_SDDL)
            self.assertIn(tree / "host_daemon.py", calls)
            self.assertIn(tree / "sub", calls)
            self.assertIn(tree, calls)
            self.assertNotIn(victim, calls)

    def test_harden_layout_acl_links_and_failure_rollback(self):
        """F17/F18: harden_layout_acl 拒绝 current/versions 符号链接; 布局加固失败保留旧启动器无半加固态。"""
        name, _vdir, _manifest = self._setup_version_layout()
        path = hi.deploy_launcher(self.root)
        original = path.read_bytes()
        real_acl = hi._apply_protected_acl
        layout_calls = []

        def fail_layout_acl(p, sddl):
            pp = Path(p)
            if hi.RUNTIME_SUBDIR not in pp.parts:
                layout_calls.append(pp)
                raise hi.InstallError("acl_failed", "denied")
            return real_acl(p, sddl)

        with mock.patch.object(hi, "_apply_protected_acl", side_effect=fail_layout_acl):
            with self.assertRaises(hi.InstallError) as ctx:
                hi.deploy_launcher(self.root)
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(len(layout_calls), 1, "布局加固首步即失败, 不留半加固态")
        self.assertEqual(sorted(p.name for p in hi.runtime_dir(self.root).iterdir()),
                         [hi.LAUNCHER_FILENAME])

        # F18: current 符号链接
        cur_orig = hi.current_path(self.root).read_bytes()
        hi.current_path(self.root).unlink()
        try:
            hi.current_path(self.root).symlink_to(self.root / "versions" / name)
        except (OSError, NotImplementedError):
            hi.current_path(self.root).write_bytes(cur_orig)
        else:
            with self.assertRaises(hi.InstallError) as ctx:
                hi.harden_layout_acl(self.root)
            self.assertEqual(ctx.exception.code, "corrupt_install")
            hi.current_path(self.root).unlink()
            hi.current_path(self.root).write_bytes(cur_orig)

        # F18: versions 符号链接
        verdir = hi.versions_dir(self.root)
        verdir_renamed = self.root / "versions_real"
        verdir.rename(verdir_renamed)
        try:
            verdir.symlink_to(verdir_renamed, target_is_directory=True)
        except (OSError, NotImplementedError):
            verdir_renamed.rename(verdir)
        else:
            with self.assertRaises(hi.InstallError) as ctx:
                hi.harden_layout_acl(self.root)
            self.assertEqual(ctx.exception.code, "corrupt_install")
            verdir.unlink()
            verdir_renamed.rename(verdir)

    def test_task_definition_script_and_signature_zero_drift(self):
        """任务 XML script 路径仍指向固定启动器且 task_signature 对旧值零变化。"""
        python_exe = r"C:\Users\movef\AppData\Roaming\uv\python\cpython-3.13-windows-x86_64-none\pythonw.exe"
        demo_root = Path("C:/tmp/demo-root")
        with mock.patch.object(hi, "_current_user", return_value=r"WIN11ATE\movef"), \
                mock.patch.object(hi, "_task_python", return_value=python_exe):
            spec = hi._task_definition(demo_root, demo_root)
        self.assertEqual(spec["script"], str(demo_root / "runtime" / "host_daemon.py"))
        self.assertEqual(hi.launcher_path(demo_root), Path(spec["script"]))
        self.assertIn(str(demo_root / "runtime" / "host_daemon.py"), spec["arguments"])
        self.assertEqual(
            spec["signature"],
            "0aa6bf2eb45db982674336c940c78c65b75f64f204495af1ee26d9fe31682659",
        )


class InstallTxTests(InstallFlowBase):
    """install-tx: 版本目录升级事务(§03 时序 + 健康提交点 + 失败回切 + 提交点后清理)。"""

    STUB_HEALTH = False

    def setUp(self):
        super().setUp()
        self._real_deploy = hi._deploy_version_dir
        self._real_cleanup = hi._cleanup_old_versions
        self._real_write_current = hi.write_current
        self._real_remove_under = hi._remove_tree_under
        self._real_health_window_params = hi._health_window_params
        self._real_health_probe = hi._health_probe
        # 临时目录不做真实 WinACL 加固(避免非提权测试进程调用 SetNamedSecurityInfoW 失败)
        self.stack.enter_context(mock.patch.object(hi, "_apply_protected_acl", return_value=None))
        self.stack.enter_context(mock.patch.object(hi, "_harden_tree_acl", return_value=None))
        # 健康判据打桩 + 极短窗口, 保证单测不拖慢
        self.health_resp = {
            "ok": True, "code": "ok", "runtime_version": hi.RUNTIME_VERSION,
            "protocol_version": hi.PROTOCOL_VERSION, "daemon_pid": 4242,
        }
        self.health_calls = 0
        self.stack.enter_context(mock.patch.object(hi, "_health_probe",
                                                   side_effect=lambda *a, **k: self._fake_health()))
        self.stack.enter_context(mock.patch.object(hi, "_health_window_params",
                                                   return_value=(0.02, 0.005, 0.3)))
        self.order = []
        self.deploy_error = None
        self.stop_daemon_error = None
        self.write_current_error = None
        self.remove_error = None
        self.schedule_delete = False
        self.deferred_paths = []
        self.stop_task_exists_args = []
        self.stack.enter_context(mock.patch.object(hi, "_deploy_version_dir",
                                                   side_effect=self._spy_deploy))
        self.stack.enter_context(mock.patch.object(hi, "_cleanup_old_versions",
                                                   side_effect=self._spy_cleanup))
        self.stack.enter_context(mock.patch.object(hi, "write_current",
                                                   side_effect=self._spy_write_current))
        self.stack.enter_context(mock.patch.object(hi, "_stop_daemon_for_change",
                                                   side_effect=self._fake_stop_daemon_change))
        self.stack.enter_context(mock.patch.object(hi, "_remove_tree_under",
                                                   side_effect=self._spy_remove_tree))
        self.stack.enter_context(mock.patch.object(hi, "_schedule_delete_on_reboot",
                                                   side_effect=self._fake_schedule_delete))
        self.task_state = "present"
        self.running = True
        self.start_result = True
        self._setup_baseline()

    # ---------------------------------------------------------- 打桩/夹具

    def install(self, **kwargs):
        kwargs.setdefault("source_dir", str(self.src))
        kwargs.setdefault("environ", self.env)
        return hi.install(str(self.root), **kwargs)

    def _fake_health(self):
        self.health_calls += 1
        self.order.append("health")
        if callable(self.health_resp):
            return self.health_resp(self.health_calls)
        return self.health_resp

    def _fake_stop_daemon_change(self, task_exists):
        self.order.append("stop")
        self.stop_task_exists_args.append(task_exists)
        if self.stop_daemon_error is not None:
            raise self.stop_daemon_error
        self.running = False
        return True

    def _spy_deploy(self, *args, **kwargs):
        self.order.append("deploy")
        if self.deploy_error is not None:
            raise self.deploy_error
        return self._real_deploy(*args, **kwargs)

    def _spy_cleanup(self, root, keep):
        self.order.append("cleanup")
        return self._real_cleanup(root, keep)

    def _spy_write_current(self, root, name):
        self.order.append("pointer")
        if self.write_current_error is not None:
            raise self.write_current_error
        return self._real_write_current(root, name)

    def _spy_remove_tree(self, base, target):
        if self.remove_error is not None:
            raise self.remove_error
        return self._real_remove_under(base, target)

    def _fake_schedule_delete(self, path):
        self.deferred_paths.append(str(path))
        return self.schedule_delete

    def _tx_payload(self, source_dir, *, previous_name=None):
        """构造提权侧版本目录事务载荷(供内部失败/全新安装失败等直接注入用例)。"""
        manifest = hi.build_source_manifest(str(source_dir))
        stage = self.root / f".stage-test-{len(self.deferred_paths)}"
        stage.mkdir(parents=True, exist_ok=True)
        for fname in manifest["files"]:
            (stage / fname).write_bytes((Path(source_dir) / fname).read_bytes())
        return {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "install",
            "layout": "versioned",
            "root": str(self.root),
            "error_path": "",
            "warning_path": "",
            "files": {n: meta["sha256"] for n, meta in manifest["files"].items()},
            "staged_dir": str(stage),
            "version_name": hi.version_dir_name(hi.RUNTIME_VERSION, manifest["digest"]),
            "previous_name": self.baseline_name if previous_name is None else previous_name,
            "xml": "",
            "task_signature": "",
            "installed_at": hi._now_iso(),
            "data_dir": str(self.data),
            "stop_daemon": True,
            "task_exists": True,
        }

    def _setup_baseline(self, version="1.0.0"):
        with mock.patch.object(hi, "RUNTIME_VERSION", version):
            manifest = hi.build_source_manifest(str(self.src))
            name = hi.version_dir_name(version, manifest["digest"])
            spec = hi._task_definition(self.root, self.data)
            now = hi._now_iso()
            sha_files = {n: meta["sha256"] for n, meta in manifest["files"].items()}
            self.baseline_dir = self._real_deploy(
                self.root, self.src, sha_files, name, spec,
                now=now, installed_at=now, data_dir=self.data, task_signature=spec["signature"],
            )
        self._real_write_current(self.root, name)
        self.baseline_name = name
        hi.deploy_launcher(self.root)
        return name

    def _make_variant(self, tag="variant"):
        variant = self.base / tag
        variant.mkdir(exist_ok=True)
        for fname in ("host_daemon.py", "host_service.py", "host_protocol.py", "host_cli.py"):
            (variant / fname).write_text(
                (self.src / fname).read_text(encoding="utf-8") + f"# {tag}\n", encoding="utf-8"
            )
        return variant

    def _add_older_version_dir(self, version="0.9.9", tag="older"):
        """在 versions/ 下放一个更早的自洽版本目录, 供清理判据使用。"""
        spec = hi._task_definition(self.root, self.data)
        now = hi._now_iso()
        stage = self.base / f"older-{version}"
        stage.mkdir(parents=True)
        for fname in ("host_daemon.py", "host_service.py", "host_protocol.py", "host_cli.py"):
            (stage / fname).write_text(
                (self.src / fname).read_text(encoding="utf-8") + f"# {tag}\n", encoding="utf-8"
            )
        manifest = hi.build_source_manifest(str(stage))
        name = hi.version_dir_name(version, manifest["digest"])
        sha_files = {n: meta["sha256"] for n, meta in manifest["files"].items()}
        with mock.patch.object(hi, "RUNTIME_VERSION", version), \
                mock.patch.object(hi, "_apply_protected_acl", return_value=None), \
                mock.patch.object(hi, "_harden_tree_acl", return_value=None):
            return self._real_deploy(
                self.root, stage, sha_files, name, spec,
                now=now, installed_at=now, data_dir=self.data, task_signature=spec["signature"],
            )

    # ---------------------------------------------------------- 用例

    def test_upgrade_commit_and_cleanup_keeps_current_plus_one(self):
        """①~⑤ 全通过=提交点; 清理更早版本目录, 保留当前 + 前 1 版; 顺序严格遵循 §03。"""
        older = self._add_older_version_dir()
        variant = self._make_variant()
        result = self.install(source_dir=str(variant))
        new_name = hi.version_dir_name(hi.RUNTIME_VERSION, hi.build_source_manifest(str(variant))["digest"])
        self.assertTrue(result["runtime_changed"])
        self.assertEqual(result["previous_version"], "1.0.0")
        self.assertEqual(hi.read_current(self.root), new_name)
        self.assertEqual(hi.resolve_active_version(self.root)["name"], new_name)
        self.assertTrue((hi.versions_dir(self.root) / self.baseline_name).is_dir())
        self.assertFalse(older.exists())
        self.assertEqual(result["runtime_backup_residual"], [])
        self.assertLess(self.order.index("deploy"), self.order.index("pointer"))
        self.assertLess(self.order.index("pointer"), self.order.index("stop"))
        self.assertLess(self.order.index("stop"), self.order.index("health"))
        self.assertLess(self.order.index("health"), self.order.index("cleanup"))
        self.assertGreaterEqual(self.health_calls, 1)

    def test_deploy_failure_keeps_old_pointer_dir_task_daemon_intact(self):
        """核心不变量(issue 26-12-21-0108): ① 新版本部署失败时旧指针/旧版本目录/任务/daemon 全完好。"""
        self.deploy_error = hi.InstallError("copy_verify_failed", "假 sha256 校验失败")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install(source_dir=str(self._make_variant()))
        self.assertEqual(ctx.exception.code, "copy_verify_failed")
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertEqual(hi.resolve_active_version(self.root)["name"], self.baseline_name)
        self.assertEqual(hi._file_manifest(self.baseline_dir), hi.build_source_manifest(str(self.src))["files"])
        self.assertEqual(self.task_state, "present")
        self.assertTrue(self.running)
        self.assertNotIn("pointer", self.order)
        self.assertEqual(self.start_calls, 0)
        self.assertEqual(self.stop_calls, 0)

    def test_pointer_switch_failure_leaves_old_daemon_untouched(self):
        """② 切指针本身失败: 旧 daemon 毫发无损, 不触发停/启。"""
        self.write_current_error = hi.InstallError("corrupt_install", "假指针写入失败")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install(source_dir=str(self._make_variant()))
        self.assertEqual(ctx.exception.code, "pointer_switch_failed")
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertTrue(self.running)
        self.assertEqual(self.start_calls, 0)
        self.assertEqual(self.stop_calls, 0)

    def test_stop_daemon_failure_rolls_back_pointer_and_restarts_old(self):
        """③ 停旧 daemon 失败: 回切指针 + 重启旧 daemon, 保留新版本目录供排障。"""
        variant = self._make_variant()
        self.stop_daemon_error = hi.InstallError("daemon_running", "假停不掉")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install(source_dir=str(variant))
        self.assertEqual(ctx.exception.code, "daemon_running")
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertEqual(self.start_calls, 1)
        new_name = hi.version_dir_name(hi.RUNTIME_VERSION, hi.build_source_manifest(str(variant))["digest"])
        self.assertTrue(hi.version_dir(self.root, new_name).is_dir(), "新版本目录保留供排障")
        self.assertNotIn("cleanup", self.order)

    def test_start_task_failure_rolls_back(self):
        """④ 启新任务失败: 回切指针 + 重启旧 daemon。"""
        calls = []

        def _start_first_fails_then_rollback_succeeds():
            self.start_calls += 1
            calls.append(1)
            ok = len(calls) > 1
            if ok:
                self.running = True
            return ok

        self.stack.enter_context(mock.patch.object(hi, "_start_task",
                                                   side_effect=_start_first_fails_then_rollback_succeeds))
        with self.assertRaises(hi.InstallError) as ctx:
            self.install(source_dir=str(self._make_variant()))
        self.assertEqual(ctx.exception.code, "daemon_start_failed")
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertEqual(self.start_calls, 2)
        self.assertTrue(self.running)
        self.assertNotIn("cleanup", self.order)

    def test_health_version_mismatch_rolls_back(self):
        """⑤ 健康握手回读版本不符: 提交点未到, 回切指针 + 重启旧 daemon。"""
        self.health_resp = {"ok": True, "code": "ok", "runtime_version": "9.9.9",
                            "protocol_version": hi.PROTOCOL_VERSION, "daemon_pid": 4242}
        with self.assertRaises(hi.InstallError) as ctx:
            self.install(source_dir=str(self._make_variant()))
        self.assertEqual(ctx.exception.code, "health_check_failed")
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertEqual(self.start_calls, 2)
        self.assertTrue(self.running)
        self.assertGreaterEqual(self.health_calls, 1)
        self.assertIn("健康握手失败", str(ctx.exception))
        self.assertNotIn("cleanup", self.order)

    def test_health_window_crash_restart_rolls_back(self):
        """⑤ 有界健康窗口内 PID 抖动(崩溃重启): 拒绝提交并回切。"""
        self.health_resp = lambda n: {"ok": True, "code": "ok",
                                      "runtime_version": hi.RUNTIME_VERSION,
                                      "protocol_version": hi.PROTOCOL_VERSION,
                                      "daemon_pid": 4242 if n % 2 else 4243}
        with self.assertRaises(hi.InstallError) as ctx:
            self.install(source_dir=str(self._make_variant()))
        self.assertEqual(ctx.exception.code, "health_check_failed")
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertEqual(self.start_calls, 2)
        self.assertTrue(self.running)
        self.assertGreaterEqual(self.health_calls, 1)
        self.assertIn("崩溃重启", str(ctx.exception))
        self.assertNotIn("cleanup", self.order)

    def test_cleanup_failure_deferred_delete_on_reboot(self):
        """提交点后清理失败复用 MoveFileExW 延迟删除, 不影响提交结果(F24: 校验登记路径)。"""
        older = self._add_older_version_dir()
        self.remove_error = hi.InstallError("remove_failed", "假占用")
        self.schedule_delete = True
        result = self.install(source_dir=str(self._make_variant()))
        self.assertTrue(result["runtime_changed"])
        self.assertEqual(len(result["runtime_backup_residual"]), 1)
        self.assertIn(older.name, result["runtime_backup_residual"][0])
        # F28: 登记的是 FinalPath 固定物理路径(Windows 下 normcase 折叠大小写)
        self.assertIn(os.path.normcase(os.path.abspath(str(older))),
                      [os.path.normcase(p) for p in self.deferred_paths])

    def test_cleanup_failure_without_deferred_reports_residual(self):
        """延迟删除不可用时把清理失败显式回传为残留, 不静默吞掉。"""
        self._add_older_version_dir()
        self.remove_error = hi.InstallError("remove_failed", "假占用")
        self.schedule_delete = False
        result = self.install(source_dir=str(self._make_variant()))
        self.assertEqual(len(result["runtime_backup_residual"]), 1)

    def test_idempotent_reinstall_no_pointer_switch(self):
        """同版本同 digest 幂等重装: 不切指针、不部署、零健康握手(F22)。"""
        health_calls_before = self.health_calls
        result = self.install()
        self.assertFalse(result["runtime_changed"])
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertNotIn("pointer", self.order)
        self.assertNotIn("deploy", self.order)
        self.assertEqual(self.health_calls, health_calls_before)

    def test_downgrade_guard_and_force(self):
        """降级守卫: 已装版本更高未 force 拒绝, --force 允许。"""
        self._setup_baseline(version="9.9.9")
        with mock.patch.object(hi, "RUNTIME_VERSION", "1.0.0"):
            with self.assertRaises(hi.InstallError) as ctx:
                hi.install(str(self.root), source_dir=str(self.src), environ=self.env)
            self.assertEqual(ctx.exception.code, "downgrade_refused")
            result = hi.install(str(self.root), source_dir=str(self.src), environ=self.env, force=True)
            self.assertTrue(result["runtime_changed"])

    def test_verify_launcher_wired_in_install_and_status(self):
        """固定启动器被改写: install 与 status 都报 corrupt_install。"""
        hi.launcher_path(self.root).write_text("# tampered\n", encoding="utf-8")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install(source_dir=str(self._make_variant()))
        self.assertEqual(ctx.exception.code, "corrupt_install")
        info = hi.inspect_install(str(self.root), environ=self.env)
        self.assertEqual(info["runtime_state"], "corrupt")
        self.assertIn("固定启动器", info["error"])

    def test_health_window_params_env_override(self):
        """健康窗口常量可由环境变量覆写须有限且有界, 非法值回退默认(F7/F23)。"""
        with mock.patch.dict(os.environ, {hi.HEALTH_WINDOW_ENV: "12.5"}):
            window, poll, timeout = self._real_health_window_params()
        self.assertEqual(window, 12.5)
        self.assertEqual(poll, hi.HEALTH_POLL_SECONDS)
        self.assertGreaterEqual(timeout, window)
        for bad in ("abc", "-1", "0", "inf", "nan", str(hi.HEALTH_WINDOW_MAX_SECONDS + 1)):
            with self.subTest(bad=bad), mock.patch.dict(os.environ, {hi.HEALTH_WINDOW_ENV: bad}):
                window, poll, timeout = self._real_health_window_params()
                self.assertEqual(window, hi.HEALTH_WINDOW_SECONDS)
                self.assertTrue(math.isfinite(timeout))
                self.assertEqual(timeout, max(hi.HEALTH_WINDOW_SECONDS + hi.HEALTH_WINDOW_MARGIN_SECONDS,
                                              hi.HEALTH_START_TIMEOUT_SECONDS))

    # ---------------------------------------------------------- r1 25 条修复回归用例

    def test_register_task_failure_rolls_back_pointer_and_restarts_old(self):
        """F18: ③ _register_task_xml 失败时回切指针 + 重启旧 daemon, 无 cleanup。"""
        self.task_state = "absent"
        self.register_error = hi.InstallError("task_register_failed", "假注册失败")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install(source_dir=str(self._make_variant()))
        self.assertEqual(ctx.exception.code, "task_register_failed")
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertIn("register", self.order)
        self.assertEqual(self.start_calls, 1)
        self.assertTrue(self.running)
        self.assertNotIn("cleanup", self.order)

    def test_internal_deploy_failure_keeps_baseline_intact(self):
        """F20: 部署内部真实 sha256 校验失败时旧版本目录/指针/内容逐字节不变(issue 26-12-21-0108)。"""
        variant = self._make_variant()
        payload = self._tx_payload(variant)
        (Path(payload["staged_dir"]) / "host_daemon.py").write_text("# tampered\n", encoding="utf-8")
        before = {p.name: p.read_bytes() for p in self.baseline_dir.glob("*.py")}
        with self.assertRaises(hi.InstallError) as ctx:
            hi._apply_install_tx(payload)
        self.assertEqual(ctx.exception.code, "copy_verify_failed")
        self.assertTrue(self.baseline_dir.is_dir())
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertEqual(hi.resolve_active_version(self.root)["name"], self.baseline_name)
        self.assertEqual({p.name: p.read_bytes() for p in self.baseline_dir.glob("*.py")}, before)
        self.assertNotIn("pointer", self.order)
        self.assertEqual(self.start_calls, 0)

    def test_issue_26_12_21_0108_deploy_failure_keeps_old_and_recovers(self):
        """issue 26-12-21-0108 回归: 经公共 install() 升级时真实 sha256 部署失败不删旧安装,
        旧指针/旧版本目录/任务/daemon 全完好可回退; 修好源后重试可干净升到新版本(可恢复闭环)。"""
        cur = hi.current_path(self.root)
        cur_before = cur.read_bytes()
        old_ver_dir = self.baseline_dir
        old_files_before = {p.name: p.read_bytes() for p in old_ver_dir.iterdir() if p.is_file()}
        old_marker_before = (old_ver_dir / hi.VERSION_FILENAME).read_bytes()
        old_manifest_before = hi.build_source_manifest(str(old_ver_dir))
        spec = hi._task_definition(self.root, self.data)
        sig_before = spec["signature"]
        launcher_before = hi.launcher_path(self.root).read_bytes()
        self.assertEqual(self.xmls, [])
        self.assertTrue(self.running)
        self.task_state = "present"

        variant = self._make_variant("issue-0108-variant")
        real_stage = hi._stage_runtime_files
        tampered = {"count": 0}

        def _tamper_once(root, source_manifest):
            staged = real_stage(root, source_manifest)
            if tampered["count"] == 0:
                # 真实篡改暂存文件 -> 提权侧 _deploy_version_dir 的 sha256 校验失败(copy_verify_failed)
                (staged / "host_daemon.py").write_text("# staged tamper\n", encoding="utf-8")
                tampered["count"] += 1
            return staged

        with mock.patch.object(hi, "_stage_runtime_files", side_effect=_tamper_once):
            with self.assertRaises(hi.InstallError) as ctx:
                self.install(source_dir=str(variant))
        self.assertEqual(ctx.exception.code, "copy_verify_failed")
        self.assertEqual(tampered["count"], 1)

        # 全不变量: 旧安装毫发无损, 无「旧已卸、新未装」空档、无半安装态
        self.assertEqual(cur.read_bytes(), cur_before, "旧 current 指针逐字节不变")
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        active = hi.resolve_active_version(self.root)
        self.assertEqual(active["name"], self.baseline_name)
        self.assertEqual(active["version_dir"], old_ver_dir)
        self.assertEqual(active["marker"]["task_signature"], sig_before)
        self.assertEqual({p.name: p.read_bytes() for p in old_ver_dir.iterdir() if p.is_file()},
                         old_files_before, "旧版本目录逐文件不变")
        self.assertEqual((old_ver_dir / hi.VERSION_FILENAME).read_bytes(), old_marker_before)
        self.assertEqual(hi.build_source_manifest(str(old_ver_dir))["files"], old_manifest_before["files"])
        self.assertEqual(hi.build_source_manifest(str(old_ver_dir))["digest"], old_manifest_before["digest"])
        self.assertEqual(hi.launcher_path(self.root).read_bytes(), launcher_before)
        self.assertEqual(self.task_state, "present")
        self.assertEqual(self.xmls, [], "未重注册任务, task_signature 稳定")
        self.assertTrue(self.running, "daemon 运行态保持")
        self.assertEqual(self.start_calls, 0)
        self.assertEqual(self.stop_calls, 0)
        self.assertNotIn("pointer", self.order)
        self.assertNotIn("cleanup", self.order)
        # 新版本目录未落地/未提升为活动, versions/ 仍只含旧版本目录
        self.assertEqual(sorted(p.name for p in hi.versions_dir(self.root).iterdir()), [self.baseline_name])

        # 可恢复闭环: 修好源后重试 install() 走正常版本事务升到新版本, 旧版本目录保留供回退
        result = self.install(source_dir=str(variant))
        new_name = hi.version_dir_name(hi.RUNTIME_VERSION, hi.build_source_manifest(str(variant))["digest"])
        self.assertNotEqual(new_name, self.baseline_name)
        self.assertTrue(result["runtime_changed"])
        self.assertEqual(hi.read_current(self.root), new_name)
        self.assertEqual(hi.resolve_active_version(self.root)["name"], new_name)
        self.assertTrue(hi.version_dir(self.root, new_name).is_dir())
        self.assertTrue(old_ver_dir.is_dir(), "旧版本目录保留, 回退路径可用")
        self.assertEqual(hi.build_source_manifest(str(hi.version_dir(self.root, new_name)))["files"],
                         hi.build_source_manifest(str(variant))["files"])
        self.assertEqual(self.task_state, "present")
        self.assertTrue(self.running)
        self.assertIn("health", self.order)

    def test_fresh_install_failure_removes_current_pointer(self):
        """F21/F6: 全新安装(old_name 空)提交点前失败回退删除 current 与本次部署的启动器目录, 不留半安装态。"""
        payload = self._tx_payload(self._make_variant(), previous_name="")
        self.stop_daemon_error = hi.InstallError("daemon_running", "假停不掉")
        with self.assertRaises(hi.InstallError) as ctx:
            hi._apply_install_tx(payload)
        self.assertEqual(ctx.exception.code, "daemon_running")
        self.assertFalse(hi.current_path(self.root).exists())
        self.assertFalse((hi.runtime_dir(self.root) / hi.LAUNCHER_FILENAME).exists())
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertEqual(self.start_calls, 1)

    def test_install_tx_deploys_launcher_and_failure_keeps_old_launcher(self):
        """F6: _apply_install_tx 部署固定启动器; deploy_launcher 抛错时旧启动器未被动、无半安装态。"""
        variant = self._make_variant()
        self.install(source_dir=str(variant))
        self.assertEqual(hi.verify_launcher(self.root), hi.LAUNCHER_SHA256)
        old_launcher = hi.launcher_path(self.root).read_bytes()
        self.order.clear()
        self.start_calls = 0
        real_deploy_launcher = hi.deploy_launcher

        def _flaky_deploy_launcher(root):
            self.order.append("launcher_fail")
            raise hi.InstallError("corrupt_install", "假启动器部署失败")

        with mock.patch.object(hi, "deploy_launcher", side_effect=_flaky_deploy_launcher):
            with self.assertRaises(hi.InstallError) as ctx:
                self.install(source_dir=str(self._make_variant(tag="variant3")))
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertEqual(hi.launcher_path(self.root).read_bytes(), old_launcher)
        self.assertNotIn("pointer", self.order)
        self.assertNotIn("stop", self.order)
        self.assertEqual(self.start_calls, 0)

    def test_task_only_change_registers_without_deploy(self):
        """F1: 仅任务变更(files 空)走注册+启动, 不部署/不切指针/不健康握手。"""
        self.task_state = "absent"
        result = self.install()
        self.assertFalse(result["runtime_changed"])
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertNotIn("deploy", self.order)
        self.assertNotIn("pointer", self.order)
        self.assertNotIn("health", self.order)
        self.assertIn("register", self.order)
        self.assertTrue(self.running)

    def test_apply_install_tx_missing_or_invalid_task_payload_does_not_write_marker(self):
        """提权载荷缺 task 或 task 非 dict 时不回写 marker 任务字段, 也不破坏结构。"""
        variant = self._make_variant()
        base_payload = self._tx_payload(variant)
        base_payload["xml"] = "<Task/>"
        base_payload["task_signature"] = "sig"
        for bad_task in (None, "not-a-dict"):
            payload = dict(base_payload)
            if bad_task is None:
                payload.pop("task", None)
            else:
                payload["task"] = bad_task
            with self.subTest(task=bad_task):
                with mock.patch.object(
                    hi, "_update_version_marker_task",
                    side_effect=AssertionError("不应回写 marker"),
                ) as upd:
                    result = hi._apply_install_tx(payload)
                self.assertFalse(upd.called)
                self.assertTrue(result["version_changed"])

    def test_apply_install_tx_empty_task_signature_does_not_write_marker(self):
        """载荷带合法 task 但 task_signature 为空时: 不回写 marker, 新版本标识签名保持为空。"""
        variant = self._make_variant()
        payload = self._tx_payload(variant)
        payload["xml"] = "<Task/>"
        spec = hi._task_definition(self.root, self.data)
        payload["task"] = {
            "name": spec["name"], "user": spec["user"], "command": spec["command"],
            "arguments": spec["arguments"], "script": spec["script"],
            "data_dir": spec["data_dir"], "working_dir": spec["working_dir"],
        }
        payload["task_signature"] = ""
        with mock.patch.object(
            hi, "_update_version_marker_task",
            side_effect=AssertionError("不应回写 marker"),
        ) as upd:
            hi._apply_install_tx(payload)
        self.assertFalse(upd.called)
        self.assertEqual(hi.read_active_version_marker(self.root)["task_signature"], "")

    def test_task_only_change_failure_keeps_current_pointer(self):
        """F2/F21: 仅任务变更失败回退不误删仍有效的 current 指针, 并重启旧 daemon。"""
        self.task_state = "absent"
        self.register_error = hi.InstallError("task_register_failed", "假注册失败")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "task_register_failed")
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertEqual(hi.resolve_active_version(self.root)["name"], self.baseline_name)
        self.assertNotIn("deploy", self.order)
        self.assertNotIn("pointer", self.order)
        self.assertEqual(self.start_calls, 1)
        self.assertTrue(self.running)
        self.assertNotIn("cleanup", self.order)

    def test_rollback_write_current_failure_keeps_original_error(self):
        """F9: 回切写指针失败不顶替原始异常, 且仍尽力执行 _start_task 重启旧 daemon。"""
        real_write = self._real_write_current
        self.write_current_calls = 0

        def _flaky_write(root, name):
            self.write_current_calls += 1
            if self.write_current_calls == 2:
                raise hi.InstallError("corrupt_install", "假回切写指针失败")
            return real_write(root, name)

        self.stack.enter_context(mock.patch.object(hi, "write_current", side_effect=_flaky_write))
        self.stop_daemon_error = hi.InstallError("daemon_running", "原始停 daemon 失败")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install(source_dir=str(self._make_variant()))
        self.assertEqual(ctx.exception.code, "daemon_running", "原始异常未被回切失败顶替")
        self.assertEqual(self.write_current_calls, 2)
        self.assertEqual(self.start_calls, 1)

    def test_elevated_stop_uses_live_task_state(self):
        """F16: 提权侧停 daemon 以实时 _task_state() 为准, 不用 UAC 弹窗前父进程快照。"""
        self.task_state = "present"
        payload = self._tx_payload(self._make_variant())
        payload["task_exists"] = False
        hi._apply_install_tx(payload)
        self.assertEqual(self.stop_task_exists_args, [True], "传实时任务面 present 而非载荷快照 False")

    def test_deploy_hardens_versions_container_acl(self):
        """F15: install-tx 部署对 versions 容器自身加固 ACL, 与 harden_layout_acl 一致。"""
        acl_targets = []
        real_protected = lambda p, sddl: acl_targets.append(str(p))
        self.stack.enter_context(mock.patch.object(hi, "_apply_protected_acl", side_effect=real_protected))
        self.install(source_dir=str(self._make_variant()))
        self.assertIn(str(hi.versions_dir(self.root)), acl_targets)

    def test_launcher_rejects_junction_version_dir(self):
        """F17: 固定启动器 _verify_version_dir 拒绝 Windows junction 与符号链接。"""
        ns = {"__name__": "launcher_probe"}
        exec(compile(hi.LAUNCHER_SOURCE, "host_daemon_launcher", "exec"), ns)

        class _FakeJunction:
            def is_symlink(self):
                return False

            def is_junction(self):
                return True

            def is_dir(self):
                return True

        with self.assertRaises(RuntimeError) as ctx:
            ns["_verify_version_dir"](_FakeJunction(), hi.version_dir_name(hi.RUNTIME_VERSION, "a" * 64))
        self.assertIn("链接", str(ctx.exception))

    def test_pinned_versions_guard_rejects_replaced_versions(self):
        """F12/F14: versions 被替换为联接/符号链接时固定句柄复核抛 unsafe_path。"""
        versions = hi.versions_dir(self.root)
        check = hi._pinned_versions_guard(versions)
        check()
        outside = self.base / "outside-versions"
        outside.mkdir(exist_ok=True)
        backup = self.base / "versions-moved"
        versions.rename(backup)
        try:
            os.symlink(outside, versions, target_is_directory=True)
        except OSError:
            versions.rename(backup)
            self.skipTest("当前环境不允许创建目录符号链接")
        with self.assertRaises(hi.InstallError) as ctx:
            check()
        self.assertEqual(ctx.exception.code, "unsafe_path")

    def test_symlink_in_versions_reported_residual_not_followed(self):
        """F25: versions/ 下符号链接/联接条目记 residual 不跟随删除, 新指针保持有效。"""
        link = hi.versions_dir(self.root) / "1.2.3-abcdef12"
        outside = self.base / "outside-link"
        outside.mkdir(exist_ok=True)
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        try:
            os.symlink(outside, link, target_is_directory=True)
        except OSError:
            self.skipTest("当前环境不允许创建目录符号链接")
        result = self.install(source_dir=str(self._make_variant()))
        self.assertTrue((outside / "keep.txt").is_file())
        self.assertIn(str(link), result["runtime_backup_residual"])
        self.assertEqual(hi.read_current(self.root), hi.resolve_active_version(self.root)["name"])

    def test_health_probe_creates_probes_session_without_active_sessions(self):
        """F3/F31: 无活跃会话时以唯一 session_id 建立专用探针会话, finally 可吊销。"""
        self.assertEqual(host_state.SessionStore(self.data).list_sessions(), [])
        token, sid = hi._health_status_token(self.data)
        self.assertTrue(token)
        self.assertTrue(sid.startswith(hi._HEALTH_PROBE_SESSION_ID_PREFIX))
        sessions = host_state.SessionStore(self.data).list_sessions()
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0]["token"], token)
        hi._health_end_session(self.data, sid)
        self.assertEqual(host_state.SessionStore(self.data).list_sessions(), [])

    def test_health_probe_rejects_medium_il_peer_and_pid_mismatch(self):
        """F13/F10: 健康探测核验服务端 High IL 与 status PID 一致, 并附带进程创建时间。"""
        resp = {
            "ok": True, "code": "ok", "runtime_version": hi.RUNTIME_VERSION,
            "protocol_version": hi.PROTOCOL_VERSION, "daemon_pid": 4242,
        }
        identity = {"pid": 4242, "creation_time": 123456, "integrity_level": 0x3000}

        def _fake_control(op, *, allow_start=True, on_connect=None, **fields):
            self.assertEqual(op, "status")
            on_connect(object())
            return dict(resp)

        with mock.patch.object(hi, "_health_status_token", return_value=("probe-token", "")), \
                mock.patch.object(hi.host_client, "control", side_effect=_fake_control), \
                mock.patch.object(hi.host_protocol, "pipe_server_identity", side_effect=lambda c: identity):
            ok_resp = self._real_health_probe(self.root, self.data)
            self.assertTrue(ok_resp["ok"])
            self.assertEqual(ok_resp["daemon_created"], 123456)
            self.assertEqual(ok_resp["daemon_integrity_level"], 0x3000)
            identity["integrity_level"] = 0x2000  # Medium IL 伪造管道
            denied = self._real_health_probe(self.root, self.data)
            self.assertFalse(denied["ok"])
            self.assertIn("完整性级别不足", denied["message"])
            identity["integrity_level"] = 0x3000
            identity["pid"] = 9999  # status 回读 PID 与服务端不一致
            resp["daemon_pid"] = 4242
            mismatch = self._real_health_probe(self.root, self.data)
            self.assertFalse(mismatch["ok"])
            self.assertEqual(mismatch["code"], "pipe_peer_mismatch")

    def test_await_health_pid_reuse_identity_detected(self):
        """F10: 同 PID 但创建时间变化(PID 复用/崩溃重启)时健康窗口重置并拒绝提交。"""
        calls = []

        def _probe(*a, **k):
            calls.append(1)
            return {"ok": True, "code": "ok", "runtime_version": hi.RUNTIME_VERSION,
                    "protocol_version": hi.PROTOCOL_VERSION,                     "daemon_pid": 4242,
                    "daemon_created": 100 if len(calls) % 2 else 200}

        with mock.patch.object(hi, "_health_probe", side_effect=_probe):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._await_health(self.root, self.data, expected_version=hi.RUNTIME_VERSION,
                                 expected_protocol=hi.PROTOCOL_VERSION,
                                 window=0.02, poll=0.005, start_timeout=0.06)
        self.assertEqual(ctx.exception.code, "health_check_failed")
        self.assertIn("崩溃重启", str(ctx.exception))

    # ---------------------------------------------------------- r2 12 条修复回归用例

    def test_first_versions_acl_guarded_by_check_versions(self):
        """F26/F32: 首个 versions 容器 ACL 加固紧邻前先 check_versions()。"""
        events = []
        real_guard = hi._pinned_versions_guard

        def _spy_guard(versions):
            check = real_guard(versions)

            def _checked():
                events.append(("check", str(versions)))
                return check()

            return _checked

        versions_str = str(hi.versions_dir(self.root))
        with mock.patch.object(hi, "_pinned_versions_guard", side_effect=_spy_guard), \
                mock.patch.object(hi, "_apply_protected_acl",
                                  side_effect=lambda p, sddl: events.append(("acl", str(p)))):
            self.install(source_dir=str(self._make_variant()))
        first_acl = next(i for i, e in enumerate(events) if e == ("acl", versions_str))
        self.assertGreater(first_acl, 0)
        self.assertEqual(events[first_acl - 1], ("check", versions_str))

    def test_except_cleanup_stage_guarded_by_check_versions(self):
        """F27: 部署异常清理删 stage 前复核 versions 身份并经 _remove_tree_under 约束。"""
        events = []
        real_guard = hi._pinned_versions_guard
        real_remove = hi._remove_tree_under

        def _spy_guard(versions):
            check = real_guard(versions)

            def _checked():
                events.append("check")
                return check()

            return _checked

        def _spy_remove(base, target):
            events.append("remove")
            return real_remove(base, target)

        with mock.patch.object(hi, "_pinned_versions_guard", side_effect=_spy_guard), \
                mock.patch.object(hi, "_harden_tree_acl", side_effect=hi.InstallError("acl_failed", "假失败")), \
                mock.patch.object(hi, "_remove_tree_under", side_effect=_spy_remove):
            with self.assertRaises(hi.InstallError):
                hi._apply_install_tx(self._tx_payload(self._make_variant()))
        self.assertIn("remove", events)
        self.assertEqual(events[events.index("remove") - 1], "check")

    def test_check_versions_blocks_deploy_privileged_ops(self):
        """F37/F26: 运行期注入 check_versions 抛 unsafe_path 阻断提权写/重命名, 指针不切。"""
        calls = {"n": 0}
        real_guard = hi._pinned_versions_guard

        def _flaky_guard(versions):
            check = real_guard(versions)

            def _checked():
                calls["n"] += 1
                if calls["n"] >= 3:
                    raise hi.InstallError("unsafe_path", "假 versions 被替换")
                return check()

            return _checked

        with mock.patch.object(hi, "_pinned_versions_guard", side_effect=_flaky_guard):
            with self.assertRaises(hi.InstallError) as ctx:
                self.install(source_dir=str(self._make_variant()))
        self.assertEqual(ctx.exception.code, "unsafe_path")
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertNotIn("pointer", self.order)
        self.assertEqual(self.start_calls, 0)

    def test_deferred_delete_uses_physical_path_and_guard(self):
        """F28/F37: 延迟删除登记 FinalPath 物理路径; 物理路径越界时不调用 _schedule_delete_on_reboot。"""
        older = self._add_older_version_dir()
        self.remove_error = hi.InstallError("remove_failed", "假占用")
        self.schedule_delete = True
        result = self.install(source_dir=str(self._make_variant()))
        self.assertEqual(len(result["runtime_backup_residual"]), 1)
        self.assertEqual(len(self.deferred_paths), 1)
        self.assertEqual(os.path.normcase(self.deferred_paths[0]),
                         os.path.normcase(os.path.realpath(str(older))))

        self.deferred_paths.clear()
        older2 = self._add_older_version_dir(version="0.8.8", tag="older2")
        with mock.patch.object(hi, "_physical_path_under_versions",
                               side_effect=hi.InstallError("unsafe_path", "假越界")):
            result2 = self.install(source_dir=str(self._make_variant(tag="variant2")))
        self.assertEqual(self.deferred_paths, [])
        self.assertIn(older2.name, result2["runtime_backup_residual"][0])

    def test_probe_session_root_rejects_junction(self):
        """F29: .install-health-probe 预置为符号链接/联接时拒绝, 不建 .commands。"""
        probe = self.data / ".install-health-probe"
        outside = self.base / "outside-probe"
        outside.mkdir(exist_ok=True)
        try:
            os.symlink(outside, probe, target_is_directory=True)
        except OSError:
            self.skipTest("当前环境不允许创建目录符号链接")
        with self.assertRaises(hi.InstallError) as ctx:
            hi._probe_session_root(self.data)
        self.assertEqual(ctx.exception.code, "unsafe_path")
        self.assertFalse((outside / ".commands").exists())

    def test_health_window_budget_below_elevate_timeout(self):
        """F30: 健康窗口最坏预算严格小于提权超时, 越界值回退默认。"""
        self.assertLess(hi._health_worst_case(hi.HEALTH_WINDOW_MAX_SECONDS), hi.ELEVATE_TIMEOUT_SECONDS)
        with mock.patch.dict(os.environ, {hi.HEALTH_WINDOW_ENV: str(hi.HEALTH_WINDOW_MAX_SECONDS)}):
            window, poll, start = self._real_health_window_params()
        self.assertEqual(window, hi.HEALTH_WINDOW_MAX_SECONDS)
        self.assertLess(start + window + hi.HEALTH_WINDOW_MARGIN_SECONDS, hi.ELEVATE_TIMEOUT_SECONDS)
        with mock.patch.dict(os.environ, {hi.HEALTH_WINDOW_ENV: str(hi.HEALTH_WINDOW_MAX_SECONDS + 1)}):
            window, poll, start = self._real_health_window_params()
        self.assertEqual(window, hi.HEALTH_WINDOW_SECONDS)

    def test_health_status_token_failure_and_bad_response(self):
        """F37: 探针会话失败显式上抛并归一为 pipe_unavailable; 非 dict 响应归一为 bad_response。"""
        with mock.patch.object(hi.host_state.SessionStore, "ensure_session",
                               side_effect=RuntimeError("假会话故障")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._health_status_token(self.data)
            self.assertEqual(ctx.exception.code, "probe_session_failed")
            probe = self._real_health_probe(self.root, self.data)
            self.assertFalse(probe["ok"])
            self.assertEqual(probe["code"], "pipe_unavailable")
            self.assertIn("假会话故障", probe["message"])
        with mock.patch.object(hi, "_health_status_token", return_value=("tok", "sid")), \
                mock.patch.object(hi.host_client, "control", return_value=["not", "dict"]):
            self.assertEqual(self._real_health_probe(self.root, self.data)["code"], "bad_response")

    def test_task_only_change_reports_daemon_stop_and_start(self):
        """F35: 仅任务变更时父子口径一致, 如实回报 daemon_stopped/start_attempted/started。"""
        self.task_state = "absent"
        self.running = True
        result = self.install()
        self.assertFalse(result["runtime_changed"])
        self.assertTrue(result["task_changed"])
        self.assertTrue(result["daemon_stopped"])
        self.assertTrue(result["daemon_start_attempted"])
        self.assertTrue(result["daemon_started"])
        self.assertTrue(result["daemon_running"])

    def test_deploy_reuses_selfconsistent_target_without_stage(self):
        """F36: 同名目标自洽时直接复用, 不建 stage/不 rename。"""
        variant = self._make_variant()
        payload = self._tx_payload(variant)
        spec = hi._task_definition(self.root, self.data)
        staged = Path(payload["staged_dir"])
        with mock.patch.object(hi, "RUNTIME_VERSION", hi.RUNTIME_VERSION):
            self._real_deploy(self.root, staged, payload["files"], payload["version_name"], spec,
                              now=hi._now_iso(), installed_at=hi._now_iso(),
                              data_dir=self.data, task_signature="")
        with mock.patch.object(hi, "_write_file_exclusive",
                               side_effect=AssertionError("不应写 stage")), \
                mock.patch.object(hi.os, "rename",
                                  side_effect=AssertionError("不应 rename")):
            target = self._real_deploy(self.root, staged, payload["files"], payload["version_name"], spec,
                                       now=hi._now_iso(), installed_at=hi._now_iso(),
                                       data_dir=self.data, task_signature="")
        self.assertEqual(target, hi.version_dir(self.root, payload["version_name"]))

    def test_deploy_backup_restore_failure_reports_backup_path(self):
        """F36: os.rename(backup, target) 恢复失败时异常消息含 backup 绝对路径。"""
        variant = self._make_variant()
        payload = self._tx_payload(variant)
        target = hi.version_dir(self.root, payload["version_name"])
        target.mkdir(parents=True, exist_ok=True)
        (target / "stray.py").write_text("# stray\n", encoding="utf-8")  # 破坏自洽, 强制走 stage+rename
        real_rename = os.rename
        backups = []

        def _flaky_rename(src, dst):
            s = str(src)
            if ".version-old." in s:
                backups.append(s)
                raise OSError("假恢复失败")
            if ".stage.version." in s and ".version-old." not in s:
                raise OSError("假 stage->target 失败")
            return real_rename(src, dst)

        with mock.patch.object(hi.os, "rename", side_effect=_flaky_rename):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._apply_install_tx(payload)
        self.assertEqual(ctx.exception.code, "version_deploy_failed")
        self.assertEqual(len(backups), 1)
        self.assertIn(backups[0], str(ctx.exception))


class ContractCleanupTests(InstallTxTests):
    """contract-cleanup: 对外契约兼容(resolver 接缝闭合) + 卸载规范路径全集 + 旧扁平兼容。"""

    def run_capture(self, func, *args, **kwargs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = func(*args, **kwargs)
        return rc, out.getvalue()

    def _assert_canonical_cleared(self):
        for path in (hi.runtime_dir(self.root), hi.current_path(self.root),
                     hi.versions_dir(self.root), hi.version_path(self.root)):
            self.assertFalse(path.exists() or path.is_symlink(), f"规范路径残留: {path}")
        leftovers = [p.name for p in self.root.iterdir() if ".uninstalling." in p.name]
        self.assertEqual(leftovers, [], f"退役物残留: {leftovers}")

    def test_inspect_versioned_keeps_legacy_fields_and_adds_new(self):
        """新布局旧字段照旧(runtime_dir=活动版本目录的 runtime), 增量补 active_version/versions_kept/layout。"""
        info = self.inspect()
        for key in ("install_root", "runtime_dir", "data_dir", "version", "installed",
                    "runtime_state", "runtime_current", "task_state", "task_signature_matches",
                    "task_current", "task_command", "error"):
            self.assertIn(key, info)
        self.assertEqual(info["install_root"], str(self.root))
        self.assertEqual(info["runtime_dir"], str(hi.version_dir(self.root, self.baseline_name)))
        self.assertEqual(info["data_dir"], str(self.data))
        self.assertEqual(info["version"], hi.RUNTIME_VERSION)
        self.assertTrue(info["installed"])
        self.assertEqual(info["runtime_state"], "current")
        self.assertTrue(info["runtime_current"])
        self.assertEqual(info["task_state"], "present")
        self.assertTrue(info["task_signature_matches"])
        self.assertTrue(info["task_current"])
        self.assertIsNone(info["error"])
        self.assertEqual(info["active_version"], self.baseline_name)
        self.assertEqual(info["versions_kept"], [self.baseline_name])
        self.assertEqual(info["layout"], "versioned")

        older = self._add_older_version_dir().name
        info2 = self.inspect()
        self.assertEqual(info2["active_version"], self.baseline_name)
        self.assertEqual(info2["versions_kept"], sorted([self.baseline_name, older]))
        self.assertEqual(info2["runtime_dir"], str(hi.version_dir(self.root, self.baseline_name)))

    def test_inspect_versioned_ignores_corrupt_root_version_json(self):
        """migration 声明的接缝: 新布局 status/uninstall 全走 resolver, 不读根 version.json。"""
        (self.root / "version.json").write_text("{corrupt", encoding="utf-8")
        with mock.patch.object(hi, "read_version_marker", side_effect=AssertionError("新布局不应读根 version.json")):
            info = self.inspect()
        self.assertEqual(info["runtime_state"], "current")
        self.assertTrue(info["installed"])
        self.assertEqual(info["active_version"], self.baseline_name)
        self.assertIsNone(info["error"])
        with mock.patch.object(hi, "read_version_marker", side_effect=AssertionError("新布局不应读根 version.json")):
            result = self.uninstall()
        self.assertIsNone(result["marker_error"])
        self.assertTrue(result["versions_removed"])
        self.assertFalse((self.root / "version.json").exists())
        self._assert_canonical_cleared()

    def test_inspect_flat_layout_honest_contract(self):
        """旧扁平安装(尚未 B1 收养): status 诚实兼容、uninstall 正常卸载, 不误判 corrupt。"""
        self.uninstall()  # 清掉 setUp 的新布局基线, 还原为纯旧扁平安装
        self.install_flat_fixture()
        self.task_state = "present"
        info = self.inspect()
        self.assertEqual(info["layout"], "flat")
        self.assertIsNone(info["active_version"])
        self.assertEqual(info["versions_kept"], [])
        self.assertEqual(info["runtime_dir"], str(hi.runtime_dir(self.root)))
        self.assertEqual(info["version"], hi.RUNTIME_VERSION)
        self.assertTrue(info["installed"])
        self.assertEqual(info["runtime_state"], "current")
        self.assertTrue(info["task_signature_matches"])
        self.assertIsNone(info["error"])

        self.place_data()
        result = self.uninstall()
        self.assertTrue(result["runtime_removed"])
        self.assertTrue(result["marker_removed"])
        self.assertTrue(result["task_removed"])
        self.assertFalse(result["current_removed"])
        self.assertFalse(result["versions_removed"])
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertFalse(hi.version_path(self.root).exists())
        self.assertTrue((self.data / "sessions" / "sessions.txt").is_file())

    def test_uninstall_versioned_clears_canonical_path_set(self):
        """规范路径全集(runtime/current/versions/任务)由提权事务统一删除并复核清空。"""
        self.place_data()
        result = self.uninstall()
        self.assertTrue(result["runtime_removed"])
        self.assertTrue(result["current_removed"])
        self.assertTrue(result["versions_removed"])
        self.assertTrue(result["marker_removed"])
        self.assertTrue(result["task_removed"])
        self.assertEqual(result["task_state"], "absent")
        self.assertEqual(result["active_version"], self.baseline_name)
        self.assertEqual(result["versions_kept"], [self.baseline_name])
        self.assertEqual(result["data_state"], "preserved")
        self._assert_canonical_cleared()
        self.assertTrue((self.data / "sessions" / "sessions.txt").is_file())

    def test_uninstall_versioned_clears_canonical_and_reinstall_fresh(self):
        """卸载无 <root>/runtime 残留, 下次 install 走版本事务而非 B1 误判旧扁平布局。"""
        self.uninstall()
        self._assert_canonical_cleared()
        result = self.install()
        expected = hi.version_dir_name(hi.RUNTIME_VERSION, hi.build_source_manifest(str(self.src))["digest"])
        self.assertNotIn("adopted_name", result)
        self.assertEqual(hi.resolve_active_version(self.root)["name"], expected)
        self.assertTrue(hi.launcher_path(self.root).is_file())
        self.assertEqual(hi.read_current(self.root), expected)

    def test_uninstall_versioned_purge_data_boundary(self):
        """purge_data 仍只清 sessions/jobs/logs; 版本目录删除属常规动作不受其控制, 数据边界守恒。"""
        self.place_data()
        result = self.uninstall(purge_data=True)
        self.assertEqual(result["data_state"], "purged")
        self.assertEqual(len(result["purged_dirs"]), 3)
        for name in ("sessions", "jobs", "logs"):
            self.assertFalse((self.data / name).exists(), name)
        self.assertTrue((self.data / "other.txt").is_file())
        self.assertTrue(result["versions_removed"])
        self.assertTrue(result["current_removed"])
        self._assert_canonical_cleared()

    def test_uninstall_versioned_without_purge_keeps_data(self):
        """默认卸载不 purge 也删规范路径全集, 数据原样保留。"""
        self.place_data()
        result = self.uninstall(purge_data=False)
        self.assertEqual(result["data_state"], "preserved")
        self.assertEqual(result["purged_dirs"], [])
        self.assertTrue(result["versions_removed"])
        self._assert_canonical_cleared()
        for name in ("sessions", "jobs", "logs"):
            self.assertTrue((self.data / name / f"{name}.txt").is_file(), name)

    def test_uninstall_versioned_task_delete_failure_rolls_back_full_set(self):
        """提交点前失败: 规范路径全集逆序回滚 + 恢复 daemon, 不留半卸载态。"""
        self.running = True
        self.task_state = "present"
        launcher_before = hi.launcher_path(self.root).read_bytes()
        current_before = hi.read_current(self.root)
        probe_states = iter(["present", "unknown", "present"])

        def _delete_noop():
            self.delete_calls += 1

        with mock.patch.object(hi, "_task_state", side_effect=lambda: next(probe_states, "present")), \
                mock.patch.object(hi, "_delete_task", side_effect=_delete_noop):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "task_query_failed")
        self.assertEqual(hi.read_current(self.root), current_before)
        self.assertEqual(hi.launcher_path(self.root).read_bytes(), launcher_before)
        self.assertTrue(hi.version_dir(self.root, self.baseline_name).is_dir())
        self.assertEqual(hi.resolve_active_version(self.root)["name"], self.baseline_name)
        self.assertEqual(self.task_state, "present")
        leftovers = [p.name for p in self.root.iterdir() if ".uninstalling." in p.name]
        self.assertEqual(leftovers, [])

    def test_uninstall_versioned_deferred_delete_reports_and_clears_canonical(self):
        """F20: 占用 -> os.rmdir WinError 32 -> 真实 _discard_committed_path -> _schedule_delete_on_reboot
        -> deferred/warnings 落盘的真实集成链路, 规范路径全清空。"""
        self.schedule_delete = True
        real_rmdir = hi.os.rmdir
        real_write_warning = hi._write_warning_file
        warning_payloads: list[dict] = []

        def _rmdir(path):
            if ".versions.uninstalling." in str(path):
                raise _winerror_oserror(32, "目录仍被占用")
            return real_rmdir(path)

        def _spy_write_warning(payload, warnings, extra=None):
            real_write_warning(payload, warnings, extra=extra)
            warning_payloads.append(hi._read_warning_payload(payload))

        with mock.patch.object(hi.os, "rmdir", side_effect=_rmdir), \
                mock.patch.object(hi, "_write_warning_file", side_effect=_spy_write_warning):
            result = self.uninstall()
        self.assertTrue(result["versions_removed"])
        self.assertTrue(result["task_removed"])
        self.assertTrue(self.deferred_paths)
        self.assertTrue(any(".versions.uninstalling." in p for p in result["cleanup_deferred"]))
        self.assertEqual(result["cleanup_residual"], [])
        self.assertTrue(warning_payloads)
        self.assertTrue(any("重启后删除" in w for w in warning_payloads[0].get("warnings", [])))
        self.assertTrue(any(".versions.uninstalling." in p
                            for p in warning_payloads[0].get("cleanup_deferred", [])))
        self.assertEqual(self.task_state, "absent")
        for path in (hi.runtime_dir(self.root), hi.current_path(self.root),
                     hi.versions_dir(self.root), hi.version_path(self.root)):
            self.assertFalse(path.exists() or path.is_symlink(), f"规范路径残留: {path}")

    def test_uninstall_versioned_rejects_links_before_stopping_daemon(self):
        """current/versions 为符号链接时先拒 unsafe_path, 不先停 daemon。"""
        self.running = True
        outside = self.base / "outside"
        outside.mkdir()
        for target in (hi.current_path(self.root), hi.versions_dir(self.root)):
            with self.subTest(target=target.name):
                backup = self.base / f"backup-{target.name}"
                target.rename(backup)
                target.symlink_to(outside, target_is_directory=True)
                self.running = True
                self.stop_calls = 0
                try:
                    with self.assertRaises(hi.InstallError) as ctx:
                        self.uninstall()
                    self.assertEqual(ctx.exception.code, "unsafe_path")
                    self.assertEqual(self.stop_calls, 0)
                    self.assertTrue(self.running)
                finally:
                    target.unlink()
                    backup.rename(target)

    def test_uninstall_versioned_corrupt_pointer_still_cleans_canonical(self):
        """指针损坏时 status 诚实报 corrupt, 卸载仍清空规范路径全集。"""
        hi.current_path(self.root).write_text("bad-name\n", encoding="utf-8")
        info = self.inspect()
        self.assertEqual(info["runtime_state"], "corrupt")
        self.assertEqual(info["layout"], "versioned")
        self.assertIsNone(info["active_version"])
        self.assertEqual(info["versions_kept"], [self.baseline_name])
        self.assertIn("活动版本指针格式非法", info["error"] or "")
        result = self.uninstall()
        self.assertIsNotNone(result["marker_error"])
        self.assertTrue(result["runtime_removed"])
        self.assertTrue(result["current_removed"])
        self.assertTrue(result["versions_removed"])
        self._assert_canonical_cleared()
        # 损坏布局下 purge 根外数据目录仍须明确拒绝
        self._setup_baseline()
        hi.current_path(self.root).write_text("bad-name\n", encoding="utf-8")
        with self.assertRaises(hi.InstallError) as ctx:
            hi.uninstall(str(self.root), environ={"COMMANDS_HOST_DATA_DIR": str(self.base / "outside-data")},
                         purge_data=True)
        self.assertEqual(ctx.exception.code, "purge_refused")

    def test_apply_uninstall_payload_rejects_invalid_purge_before_renames(self):
        """非法 purge 载荷在任何规范路径/任务改动之前报 bad_payload。"""
        payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "uninstall",
            "root": str(self.root),
            "delete_task": True,
            "remove_runtime": True,
            "remove_current": True,
            "remove_versions": True,
            "purge": True,
            "data_dir": str(self.data),
            "purge_targets": ["../escape"],
        }
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(payload)
        self.assertEqual(ctx.exception.code, "bad_payload")
        self.assertTrue(hi.runtime_dir(self.root).is_dir())
        self.assertTrue(hi.current_path(self.root).is_file())
        self.assertTrue(hi.versions_dir(self.root).is_dir())
        self.assertEqual(self.task_state, "present")
        self.assertEqual(self.delete_calls, 0)

    def test_cli_status_and_uninstall_versioned_contract(self):
        """host.status/host.uninstall 输出旧字段兼容 + 增量补 active_version/versions_kept/current/versions。"""
        status_resp = {
            "ok": True, "code": "ok", "runtime_version": hi.RUNTIME_VERSION, "daemon_pid": 88,
            "queue": {"running": [], "queued": []}, "active_jobs": [],
        }
        real_manifest = hi.build_source_manifest
        with mock.patch.object(hi, "build_source_manifest", side_effect=lambda *a, **k: real_manifest(str(self.src))), \
                mock.patch.object(cli, "_require_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value=status_resp):
            rc, out = self.run_capture(cli.cmd_status, str(self.root))
        self.assertEqual(rc, 0, out)
        self.assertIn(f"install_root={self.root}", out)
        self.assertIn(f"installed=yes version={hi.RUNTIME_VERSION}", out)
        self.assertIn("runtime=current", out)
        self.assertIn("task=present", out)
        self.assertIn(f"active_version={self.baseline_name}", out)
        self.assertIn(f"versions_kept={self.baseline_name}", out)

        rc, out = self.run_capture(cli.cmd_uninstall, str(self.root))
        self.assertEqual(rc, 0, out)
        self.assertIn("runtime=removed", out)
        self.assertIn("marker=removed", out)
        self.assertIn(f"task={hi.TASK_NAME} removed", out)
        self.assertIn("data=preserved", out)
        self.assertIn("current=removed versions=removed", out)
        self._assert_canonical_cleared()

    def _elevated_uninstall_payload(self, **overrides):
        payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "uninstall",
            "root": str(self.root),
            "error_path": str(self.root / ".test-error.json"),
            "warning_path": str(self.root / ".test-warning.json"),
            "delete_task": True,
            "remove_runtime": True,
            "remove_current": True,
            "remove_versions": True,
            "remove_marker": True,
            "stop_daemon": False,
            "purge": False,
            "data_dir": str(self.data),
        }
        payload.update(overrides)
        return payload

    def test_apply_uninstall_verification_failure_after_commit_no_rollback(self):
        """F12/F4/F7: 提权侧提交点后规范路径复核失败抛 remove_failed, 登记延迟删除/告警且不回滚。"""
        self.running = True
        self.task_state = "present"
        payload = self._elevated_uninstall_payload()
        rename_calls = []
        real_rename_with_retry = hi._rename_with_retry
        deferred: list[str] = []

        def _spy_rename_with_retry(src, dst, **kwargs):
            rename_calls.append((str(src), str(dst)))
            return real_rename_with_retry(src, dst, **kwargs)

        with mock.patch.object(hi.os, "rename", return_value=None), \
                mock.patch.object(hi, "_rename_with_retry", side_effect=_spy_rename_with_retry), \
                mock.patch.object(hi, "_schedule_delete_on_reboot",
                                  side_effect=lambda p: (deferred.append(str(p)), True)[1]):
            with self.assertRaises(hi.InstallError) as ctx:
                hi.apply_payload(payload)
        self.assertEqual(ctx.exception.code, "remove_failed")
        self.assertIn("规范路径删除后仍存在", str(ctx.exception))
        self.assertEqual(len(rename_calls), 3, "提交后复核失败不得逆序回滚 rename")
        self.assertEqual(self.task_state, "absent")
        self.assertEqual(self.start_calls, 0, "提交后失败不得重启 daemon")
        self.assertEqual(len(deferred), 3, "规范路径全集的残留均应登记延迟删除")
        warning = hi._read_warning_payload(payload)
        self.assertEqual(len(warning.get("cleanup_deferred", [])), 3)

    def test_uninstall_parent_verification_failure_covers_recreated_canonical(self):
        """F12/F8: 父侧复核覆盖窗口内重建的规范路径(如 runtime), 抛 remove_failed 且不吞。"""
        self.running = True
        self.task_state = "present"

        def _fake_apply(_payload):
            for path in hi._canonical_uninstall_paths(self.root).values():
                if path.is_dir():
                    hi.shutil.rmtree(path)
                elif path.exists() or path.is_symlink():
                    path.unlink()
            hi.runtime_dir(self.root).mkdir()
            self.task_state = "absent"
            return {"task_removed": True}

        with mock.patch.object(hi, "_invoke_apply", side_effect=_fake_apply):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "remove_failed")
        self.assertIn("规范路径删除后仍存在(runtime)", str(ctx.exception))
        self.assertEqual(self.task_state, "absent")
        self.assertEqual(self.start_calls, 0)

    def test_uninstall_versioned_rejects_links_inside_versions_tree(self):
        """F13/F3: versions 树内链接条目在父子两侧均报 unsafe_path, 不先停 daemon 且 victim 完好。"""
        outside = self.base / "outside-victim"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        link = hi.versions_dir(self.root) / "escape"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("当前环境无创建符号链接权限")
        try:
            self.running = True
            self.stop_calls = 0
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
            self.assertEqual(ctx.exception.code, "unsafe_path")
            self.assertEqual(self.stop_calls, 0)
            self.assertEqual(self.task_state, "present")
            self.assertTrue((outside / "keep.txt").is_file())
            with self.assertRaises(hi.InstallError) as ctx2:
                hi.apply_payload(self._elevated_uninstall_payload())
            self.assertEqual(ctx2.exception.code, "unsafe_path")
            self.assertEqual(self.task_state, "present")
            self.assertTrue((outside / "keep.txt").is_file())
        finally:
            link.unlink()

    def test_uninstall_versions_iterdir_oserror_maps_unsafe_path(self):
        """F9: versions.iterdir() 的 OSError 在父子两侧归一为 unsafe_path, 不裸抛 OSError。"""
        with mock.patch.object(hi.Path, "iterdir", side_effect=OSError("denied")):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "unsafe_path")
        with mock.patch.object(hi.Path, "iterdir", side_effect=OSError("denied")):
            with self.assertRaises(hi.InstallError) as ctx2:
                hi.apply_payload(self._elevated_uninstall_payload())
        self.assertEqual(ctx2.exception.code, "unsafe_path")

    def test_discard_committed_path_deletes_child_links_without_following(self):
        """F14/F1/F5/F6: 退役物树内子项链接按链接本身删除并剪枝, victim 完好; junction 用 os.rmdir。"""
        outside = self.base / "victim-outside"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        trash = self.root / f".versions.uninstalling.test-{os.getpid()}"
        trash.mkdir()
        (trash / "real.txt").write_text("del", encoding="utf-8")
        sub = trash / "sub"
        sub.mkdir()
        (sub / "deep.txt").write_text("del", encoding="utf-8")
        symlink = trash / "escape"
        nested_link = sub / "nested-escape"
        try:
            symlink.symlink_to(outside, target_is_directory=True)
            nested_link.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("当前环境无创建符号链接权限")
        deferred, residual = hi._discard_committed_path(trash)
        self.assertEqual(deferred, [])
        self.assertEqual(residual, [])
        self.assertFalse(trash.exists())
        self.assertTrue((outside / "keep.txt").is_file())
        calls = {"rmdir": [], "remove": []}
        with mock.patch.object(hi.os, "rmdir", side_effect=lambda p: calls["rmdir"].append(str(p))), \
                mock.patch.object(hi.os, "remove", side_effect=lambda p: calls["remove"].append(str(p))):
            hi._dispose_path(Path("any-junction"), is_dir=True)
            hi._dispose_path(Path("any-symlink"), is_dir=False)
        self.assertEqual(calls["rmdir"], ["any-junction"])
        self.assertEqual(calls["remove"], ["any-symlink"])

    def test_sweep_stale_uninstall_trash_does_not_follow_links(self):
        """F2: 提权事务开头清扫同名 junction/符号链接只删链接本身, 不跟随到树外。"""
        outside = self.base / "outside-sweep"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        link = self.root / f".versions.uninstalling.planted-{os.getpid()}"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("当前环境无创建符号链接权限")
        deferred, residual = hi._sweep_stale_uninstall_trash(self.root)
        self.assertEqual(deferred, [])
        self.assertEqual(residual, [])
        self.assertFalse(link.exists() or link.is_symlink())
        self.assertTrue((outside / "keep.txt").is_file())

    def test_cli_status_and_uninstall_incremental_branches(self):
        """F16/F10: versions_kept 空兜底、active_version 缺省、layout 降级提示与 current/versions 组合。"""
        status_resp = {
            "ok": True, "code": "ok", "runtime_version": hi.RUNTIME_VERSION, "daemon_pid": 88,
            "queue": {"running": [], "queued": []}, "active_jobs": [],
        }
        cases = [
            ({"active_version": None, "versions_kept": [], "layout": "versioned"},
             "versions_kept=- layout=versioned", "install_note=活动版本指针不可用"),
            ({"active_version": None, "versions_kept": ["v1"], "layout": "versioned"},
             "versions_kept=v1 layout=versioned", "install_note=活动版本指针不可用"),
            ({"active_version": "v1", "versions_kept": [], "layout": "versioned"},
             "active_version=v1 versions_kept=- layout=versioned", None),
            ({"active_version": None, "versions_kept": [], "layout": "missing"},
             "versions_kept=- layout=missing", None),
        ]
        with mock.patch.object(cli, "_require_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value=status_resp):
            for info, expected, note in cases:
                with self.subTest(info=info):
                    with mock.patch.object(cli, "_install_info", return_value=info):
                        rc, out = self.run_capture(cli.cmd_status, str(self.root))
                    self.assertEqual(rc, 0, out)
                    self.assertIn(expected, out)
                    if note:
                        self.assertIn(note, out)
                    else:
                        self.assertNotIn("install_note=活动版本指针不可用", out)
                    if not info["active_version"]:
                        self.assertNotIn("active_version=", out)
        for cur, vers in ((True, False), (False, True), (False, False)):
            with self.subTest(current_removed=cur, versions_removed=vers):
                result = {
                    "install_root": str(self.root), "runtime_removed": False,
                    "marker_removed": False, "task_state": "absent", "task_removed": False,
                    "data_state": "preserved", "data_dir": str(self.data),
                    "current_removed": cur, "versions_removed": vers,
                }
                with mock.patch.object(hi, "uninstall", return_value=result):
                    rc, out = self.run_capture(cli.cmd_uninstall, str(self.root))
                self.assertEqual(rc, 0, out)
                if cur or vers:
                    self.assertIn(f"current={'removed' if cur else 'absent'} "
                                  f"versions={'removed' if vers else 'absent'}", out)
                else:
                    self.assertNotIn("current=", out)
                    self.assertNotIn("versions=", out)

    def test_versions_kept_filters_invalid_names_links_and_oserror(self):
        """F17: _versions_kept 排除非法命名/文件/链接, OSError 兜底 [] 且 inspect missing 默认值固定。"""
        versions = hi.versions_dir(self.root)
        (versions / "not-a-version").mkdir()
        (versions / "1.0.1-aaaaaaaa").write_text("file", encoding="utf-8")
        outside = self.base / "versions-outside"
        outside.mkdir()
        try:
            (versions / "2.0.0-bbbbbbbb").symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("当前环境无创建符号链接权限")
        self.assertEqual(hi._versions_kept(self.root), [self.baseline_name])
        self.assertEqual(self.inspect()["versions_kept"], [self.baseline_name])
        with mock.patch.object(hi.Path, "iterdir", side_effect=OSError("denied")):
            self.assertEqual(hi._versions_kept(self.root), [])
        info = hi.inspect_install(str(self.base / "missing-root"), environ=self.env, check_task=False)
        self.assertEqual(info["layout"], "missing")
        self.assertIsNone(info["active_version"])
        self.assertEqual(info["versions_kept"], [])

    def test_inspect_launcher_error_survives_combined_marker_and_pointer_faults(self):
        """F21: 启动器损坏叠加 current 指针损坏与活动版本 marker 篡改时 error 仍含「固定启动器」。"""
        hi.launcher_path(self.root).write_text("# tampered\n", encoding="utf-8")
        hi.current_path(self.root).write_text("bad-name\n", encoding="utf-8")
        (hi.version_dir(self.root, self.baseline_name) / hi.VERSION_FILENAME).write_text(
            "{corrupt", encoding="utf-8"
        )
        info = self.inspect()
        self.assertEqual(info["runtime_state"], "corrupt")
        self.assertIn("固定启动器", info["error"] or "")

    def test_apply_uninstall_pinning_failure_on_versions_replacement(self):
        """F27: versions 在 _pinned_versions_guard 与 rename 之间被换成树外链接, check 抛 unsafe_path 零改名。"""
        outside = self.base / "outside-pin"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        versions = hi.versions_dir(self.root)
        backup = self.base / "versions-backup"
        rename_calls = []

        def _plant_junction_on_sweep(root):
            versions.rename(backup)
            versions.symlink_to(outside, target_is_directory=True)
            return [], []

        real_rename = hi.os.rename

        def _spy_rename(src, dst, **kwargs):
            rename_calls.append((str(src), str(dst)))
            return real_rename(src, dst)

        try:
            with mock.patch.object(hi, "_sweep_stale_uninstall_trash", side_effect=_plant_junction_on_sweep), \
                    mock.patch.object(hi.os, "rename", side_effect=_spy_rename):
                with self.assertRaises(hi.InstallError) as ctx:
                    hi.apply_payload(self._elevated_uninstall_payload())
            self.assertEqual(ctx.exception.code, "unsafe_path")
            trash_renames = [call for call in rename_calls if ".uninstalling." in call[1]]
            self.assertEqual(trash_renames, [], "钉扎失败应零退役物 rename")
            self.assertEqual(self.delete_calls, 0)
            self.assertEqual(self.task_state, "present")
            self.assertTrue((outside / "keep.txt").is_file())
        finally:
            if versions.is_symlink():
                versions.unlink()
            if backup.exists():
                backup.rename(versions)

    def test_apply_uninstall_post_rename_trash_link_rolls_back(self):
        """F27: rename 后 trash[key] 为链接时复核抛 unsafe_path 并逆序回滚, 不删任务。"""
        outside = self.base / "outside-trash-link"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        real_rename = hi.os.rename
        planted = []

        def _rename_plant_link(src, dst):
            real_rename(src, dst)
            if "versions.uninstalling." in str(dst):
                hidden = self.base / "hidden-versions"
                real_rename(dst, hidden)
                os.symlink(outside, dst, target_is_directory=True)
                planted.append((Path(dst), hidden))

        try:
            with mock.patch.object(hi.os, "rename", side_effect=_rename_plant_link):
                with self.assertRaises(hi.InstallError) as ctx:
                    hi.apply_payload(self._elevated_uninstall_payload())
            self.assertEqual(ctx.exception.code, "unsafe_path")
            self.assertEqual(self.delete_calls, 0)
            self.assertEqual(self.task_state, "present")
            self.assertTrue((outside / "keep.txt").is_file())
        finally:
            for link, hidden in planted:
                if link.is_symlink():
                    link.unlink()
                if hidden.exists():
                    real_rename(hidden, link)
            # 回滚可能把 planted 符号链接 rename 回 versions, 复位为真实目录
            versions = hi.versions_dir(self.root)
            if versions.is_symlink():
                versions.unlink()
            backup = self.base / "versions-final-backup"
            if backup.exists():
                backup.rename(versions)

    def test_assert_tree_entries_safe_rejects_nested_links_and_link_base(self):
        """F28/F26: recursive=True 拒 versions/runtime 深层链接; base 本身为链接报 unsafe_path。"""
        outside = self.base / "outside-nested"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        self.running = True
        self.stop_calls = 0
        for label, link_path, payload in (
            ("versions-nested", hi.version_dir(self.root, self.baseline_name) / "sub" / "escape",
             self._elevated_uninstall_payload(stop_daemon=True, remove_runtime=False, remove_current=False,
                                              remove_marker=False, delete_task=False)),
            ("runtime", hi.runtime_dir(self.root) / "escape",
             self._elevated_uninstall_payload(stop_daemon=True, remove_versions=False, remove_current=False,
                                              remove_marker=False, delete_task=False)),
        ):
            with self.subTest(label=label):
                link_path.parent.mkdir(parents=True, exist_ok=True)
                try:
                    link_path.symlink_to(outside, target_is_directory=True)
                except (OSError, NotImplementedError):
                    self.skipTest("当前环境无创建符号链接权限")
                try:
                    with self.assertRaises(hi.InstallError) as ctx:
                        hi.apply_payload(payload)
                    self.assertEqual(ctx.exception.code, "unsafe_path")
                    self.assertEqual(self.stop_calls, 0)
                    self.assertEqual(self.task_state, "present")
                    self.assertTrue((outside / "keep.txt").is_file())
                finally:
                    link_path.unlink()
        with self.subTest(label="link-base"):
            link = self.root / "link-base"
            try:
                link.symlink_to(outside, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("当前环境无创建符号链接权限")
            try:
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._assert_tree_entries_safe(link, recursive=True)
                self.assertEqual(ctx.exception.code, "unsafe_path")
            finally:
                link.unlink()

    def test_link_is_dir_true_branch_disposes_via_rmdir(self):
        """F29: _link_is_dir 命中 junction(True) 时 _delete_tree 走 os.rmdir 即时删链接本身。"""
        outside = self.base / "outside-junction"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        trash = self.root / f".versions.uninstalling.junction-{os.getpid()}"
        trash.mkdir()
        junction = trash / "planted"
        try:
            junction.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("当前环境无创建符号链接权限")
        rmdir_calls = []
        real_rmdir = hi.os.rmdir

        def _spy_rmdir(p):
            rmdir_calls.append(str(p))
            return real_rmdir(p)

        try:
            with mock.patch.object(hi.Path, "is_junction", autospec=True,
                                   side_effect=lambda self: self == junction), \
                    mock.patch.object(hi.os, "rmdir", side_effect=_spy_rmdir):
                self.assertTrue(hi._link_is_dir(junction))
                deferred, residual = hi._discard_committed_path(trash)
            self.assertEqual(deferred, [])
            self.assertEqual(residual, [])
            self.assertIn(str(junction), rmdir_calls)
            self.assertFalse(trash.exists())
            self.assertTrue((outside / "keep.txt").is_file())
        finally:
            if junction.is_symlink():
                junction.unlink()

    def test_apply_uninstall_verification_failure_residual_branch(self):
        """F31: 提交点后复核失败且延迟删除不可用时并入 cleanup_residual 与「未能删除」告警, 不回滚。"""
        self.running = True
        self.task_state = "present"
        payload = self._elevated_uninstall_payload()
        rename_calls = []
        real_rename_with_retry = hi._rename_with_retry

        def _spy_rename_with_retry(src, dst, **kwargs):
            rename_calls.append((str(src), str(dst)))
            return real_rename_with_retry(src, dst, **kwargs)

        with mock.patch.object(hi.os, "rename", return_value=None), \
                mock.patch.object(hi, "_rename_with_retry", side_effect=_spy_rename_with_retry), \
                mock.patch.object(hi, "_schedule_delete_on_reboot", return_value=False):
            with self.assertRaises(hi.InstallError) as ctx:
                hi.apply_payload(payload)
        self.assertEqual(ctx.exception.code, "remove_failed")
        self.assertEqual(len(rename_calls), 3)
        self.assertEqual(self.task_state, "absent")
        self.assertEqual(self.start_calls, 0)
        warning = hi._read_warning_payload(payload)
        self.assertEqual(len(warning.get("cleanup_residual", [])), 3)
        self.assertTrue(any("未能删除" in w for w in warning.get("warnings", [])))

    def test_uninstall_warning_readback_on_postcommit_failure(self):
        """F25: 提交点后复核失败时父侧回读 warning_path 并把残留明细并入异常与告警。"""
        out = io.StringIO()
        with mock.patch.object(hi.os, "rename", return_value=None), \
                mock.patch.object(hi, "_schedule_delete_on_reboot", return_value=True), \
                contextlib.redirect_stdout(out):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "remove_failed")
        self.assertIn("重启后删除", str(ctx.exception))
        self.assertIn("卸载残留明细", out.getvalue())

    def test_discard_committed_path_iterdir_oserror_fallback(self):
        """F32: _delete_tree 的 iterdir OSError fallback 走 _dispose_path 登记而不裸抛。"""
        trash = self.root / f".versions.uninstalling.iterdir-{os.getpid()}"
        trash.mkdir()
        sub = trash / "sub"
        sub.mkdir()
        (sub / "f.txt").write_text("x", encoding="utf-8")
        real_iterdir = hi.Path.iterdir
        deferred: list[str] = []

        def _iterdir(self):
            if Path(self) == sub:
                raise OSError("access denied")
            return real_iterdir(self)

        with mock.patch.object(hi.Path, "iterdir", autospec=True, side_effect=_iterdir), \
                mock.patch.object(hi, "_schedule_delete_on_reboot",
                                  side_effect=lambda p: (deferred.append(str(p)), True)[1]):
            d, r = hi._discard_committed_path(trash)
        self.assertEqual(r, [])
        self.assertTrue(any(str(sub) == p or sub.name in p for p in deferred + d))

    def test_discard_committed_path_physical_path_escape_blocked(self):
        """F22: 退役物树内节点物理路径越界时记 residual 且绝不删除树外 victim。"""
        outside = self.base / "outside-physical"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        trash = self.root / f".versions.uninstalling.phys-{os.getpid()}"
        trash.mkdir()
        real_under = hi._physical_path_under
        with mock.patch.object(hi, "_physical_path_under",
                               side_effect=lambda base, node, **k: real_under(base, node, **k)
                               if Path(node) != trash else (_ for _ in ()).throw(
                                   hi.InstallError("unsafe_path", "假越界"))):
            d, r = hi._discard_committed_path(trash)
        self.assertEqual(d, [])
        self.assertIn(str(trash), r)
        self.assertTrue((outside / "keep.txt").is_file())

    def test_dangling_junction_rejected_on_both_uninstall_sides(self):
        """F23/F24: 悬空 junction(exists/is_symlink 均 False) 在父子两侧均报 unsafe_path 且不停 daemon。"""
        outside = self.base / "nonexistent-dangling"
        cur = hi.current_path(self.root)
        cur.unlink()
        cur.symlink_to(outside, target_is_directory=True)
        self.running = True
        self.stop_calls = 0
        real_is_symlink = hi.Path.is_symlink
        real_is_junction = hi.Path.is_junction
        try:
            with mock.patch.object(hi.Path, "is_symlink", autospec=True,
                                   side_effect=lambda self: False if self == cur else real_is_symlink(self)), \
                    mock.patch.object(hi.Path, "is_junction", autospec=True,
                                      side_effect=lambda self: True if self == cur else real_is_junction(self)):
                self.assertFalse(cur.exists())
                with self.assertRaises(hi.InstallError) as ctx:
                    self.uninstall()
                self.assertEqual(ctx.exception.code, "unsafe_path")
                self.assertEqual(self.stop_calls, 0)
                self.assertEqual(self.task_state, "present")
            with mock.patch.object(hi.Path, "is_symlink", autospec=True,
                                   side_effect=lambda self: False if self == cur else real_is_symlink(self)), \
                    mock.patch.object(hi.Path, "is_junction", autospec=True,
                                      side_effect=lambda self: True if self == cur else real_is_junction(self)):
                with self.assertRaises(hi.InstallError) as ctx2:
                    hi.apply_payload(self._elevated_uninstall_payload())
                self.assertEqual(ctx2.exception.code, "unsafe_path")
                self.assertEqual(self.task_state, "present")
        finally:
            cur.unlink()

    def test_install_tx_rejects_current_and_versions_links(self):
        """F33: _install_tx_locked 拒 current/versions 符号链接与联接, corrupt_install 且零部署副作用。"""
        outside = self.base / "outside-install-tx"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        for target in (hi.current_path(self.root), hi.versions_dir(self.root)):
            with self.subTest(target=target.name):
                backup = self.base / f"backup-tx-{target.name}"
                target.rename(backup)
                try:
                    target.symlink_to(outside, target_is_directory=True)
                    self.order.clear()
                    self.xmls.clear()
                    with self.assertRaises(hi.InstallError) as ctx:
                        self.install(source_dir=str(self.src))
                    self.assertEqual(ctx.exception.code, "corrupt_install")
                    self.assertEqual(self.order, [])
                    self.assertEqual(self.xmls, [])
                    self.assertTrue((outside / "keep.txt").is_file())
                finally:
                    target.unlink()
                    backup.rename(target)
        # Windows junction 模拟: _is_link_or_junction 命中即拒
        with self.subTest(label="junction"):
            cur = hi.current_path(self.root)
            with mock.patch.object(hi, "_is_link_or_junction",
                                   side_effect=lambda p: Path(p) == cur):
                with self.assertRaises(hi.InstallError) as ctx:
                    self.install(source_dir=str(self.src))
                self.assertEqual(ctx.exception.code, "corrupt_install")


if __name__ == "__main__":
    unittest.main()