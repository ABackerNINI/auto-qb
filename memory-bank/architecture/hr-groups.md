# HR 合规与辅种分组

> 摘要: HR 达标判定状态机(判定单点在 TorrentRecord)与打标分流、HR 在线核实运行时、跳检对 HR 的代价边界、辅种分组归组不变量与缺文件/冲突处置、整组迁移边界、外部旧路径种子处置(foreign 面)。
> 触发: HR, H&R, 达标, 放行, 管束, 考察中, 在线核实, hr_check, 打标, 跳检保护, 辅种分组, 分组, 缺文件, MISSING, 下载冲突, 迁移, relocate, 外部旧路径种子, foreign, IYUU, 辅种冲突

## HR 判定状态机 (单点 `torrents/record.py`)

判定入口族, 全部先过公共守卫(站点未配 hr 或命中排除表恒短路):

- `hr_judgement()`: 站点侧三态判定 —— 只有站点配了 `hr_check` 且总开关开才走站点侧语义(**零静默变更**: 未接入的站点行为一字不变); 未接入/被排除返回 None → 本地字段逻辑。
- `hr_managed()`: **管束语义单点**(打标分流/规则条件/表达式 `hr_condition_met` 的管理判据都消费它): 考察中恒管束(网站绝对权威, 含超额被动命中); 终态放行恒不管束(**本地未做够也不许推翻** —— 故不能写成 not satisfied); 无站点证据按本地判据兜底(未达标即管束, 含 downloaded=0 的转移种)。
- `check_hr_satisfied()`: 义务已了单点 —— 站点结论优先且**命中即停**(本地值不得越级推翻站点清单结论); 免罪/未列出/无证据才回落本地时长(要求+额外)或分享率; **无触发门**: 达标只看做种事实, 转移种做种满也算达标。
- `check_hr_condition()`: 本机下载触发, **纯展示辅助**(前端区分「本机下载 vs 疑似辅种」), 管理语义不得消费 —— 「不触发」不代表无义务。

判定表(站点数据是权威, 计划 plans/26-09-28-1932-plan-hr-verify-rebuild.html): 行 1 命中考察中 → 管束(绝对权威); 行 2/3 终态档与移出未列出 → 放行(**一经签发永续有效**, 反转必然伴随重新下载); 行 4 无有效站点证据 → 本地判据兜底(达标放行/未达标管束, 硬编码无配置)。「本机下载触发」与「管束」语义分离(plans/26-09-30-0559-plan-hr-trigger-semantics.html): 触发只是展示口径, 管束只看义务是否了结。**排除表优先**(hr.exclude_tags/exclude_categories, plans/26-09-28-1805-plan-hr-exclude-tag-category.html): 命中即排除, 压过一切管束; 在 qB 加/删排除标签下一轮即生效, 已打标记残留不回撤。

## HR 触发落地: 打标分流 (core/modules/maintenance_mod.py)

`add_hr_tag_or_category` 门禁三段: 放行短路(终态结论不受本地做种影响) → 超额跳过(做种 ≥ 3× 基准, 义务早已了结; 被动命中考察中仍打 HR 标签) → satisfied 分流(达标打 satisfied 标签/分类, 否则打 HR 标签/分类)。**全量纳入**: 达标前含 downloaded=0 的转移种/纯辅种都打 HR 标签。标签文本经 `replace_vars` 展开 `${required_seeding_time}`, WebUI 视图透出的展示字段与真写入 qB 的标签逐字相等。

## HR 在线核实 (hr/ 包, 波次引擎 v3)

浏览器扩展通道 + 取数线程抓站点清单, 判定账号在各站点的 H&R 状态:

- **账号级状态不进 state_file**(多实例/多客户端是常态): 一站点一个 JSON 文件 + 一把锁, 取数线程**持锁完成「读→判效→抓→写→释放」全程** —— 即使有 bug 也不可能两实例同抓同写; 拿不到锁直接等下一轮(不排队不轰炸)。
- **单波型**: 每波都从第 1 页开始、以覆盖全部对象为目标并**自证覆盖**(结论只来自本波抓到的页面) —— 清单是动的, 「断点续抓/凭上波跳过」在赌覆盖假设成立。波的大小随对账与转终态单调变浅。
- **档位独立**: 某档失败只影响该档新证据(截断式: 失效点之前数据全部有效), 处置 = 档位截断 + 下周期自然重试, **无熔断/停用/退避**; 证据无时效只有真伪。
- 模型主键 = (站点, tid), infohash 下载后回填; 三种运行口径: 正常 / dry-run(**零请求也零写入**) / `hr.once` 只读走查。
- **能力即角色**: `hr_check.enabled` 即建取数线程, 再满足 `channel.enabled` 才起端点 —— 没装扩展的实例只读共享站点文件照样发布视图(多实例分工: 谁有浏览器谁抓; 跨机实例经通道同样可驱动)。
- **发现通道按 clone 物理隔离**(plans/26-11-10-0515, 起 issue 26-11-03-0315): 登记簿每 clone 一份 `<sha1(data_dir)[:12]>.json`(entry_id 同源, runtime 算), 发现响应只含本 clone 实例; 旧用户级 `instances.json` 遗留不读不删不迁移。发现候选口 18788-18795 连号 8(`DISCOVERY_CANDIDATES`), 扩展并行探测; 展示名走 `hr_check.channel.name`(空回落 data_dir 目录名); 扩展六态显式裁决(auto/selected/ambiguous/needsSelection/selectedMissing/noAnswer, 快照键 `servedVerdict` + 选择集 `activeNames`, 三条外呼路径只打服务集 —— 手动添加恒在)。测试带 28788: 桩默认与 dev.run 注入(`--hr-discovery-port`)一律测试带, 显式豁免 `--hr-prod-discovery`; 生产默认 18788 一字不动。
- 事件四类按层单点(login 登录失效 / parse 页面改版 / silence 通道静默 / channel 通道不可用; plans/26-10-09-0821-plan-hr-fault-domain.html): 层是单点表, 「通道事件贴站点标签」在代码上不可表达。站点现状快照(`hr/status.py`)纯数据单层, `--hr-status` 报告/WebUI/运维脚本三消费者同一套数值口径。

## 跳检与 HR: 代价边界

跳检删种重加清零 qB 每种统计 → HR 锚点 seeding_time 倒退、超额线推迟(损失真实但数据不坏)。WEB 右键跳检对 HR 在管种子**只做警示文案**(硬闸涉及 HR 状态机语义, 另立单独裁决, plans/26-10-05-0314-plan-webui-danger-guards.html); 保护单点在 ops 层, 规则/WEB 同一入口按 source 区分(见 rule-engine.md checking 节)。

## 辅种分组 (core/modules/grouping_mod.py)

辅种 = 同一份数据在多站做种, 分组让组内共享物理文件的事实驱动保护动作。**设计不变量**:

- **归组键单点 `group_key_of`** = (规范化 save_path, 排序后的文件相对路径元组) —— 相同文件归组, 纯函数单一事实源; 组索引(groups/member_to_key/group_sizes)在 store, O(1) 定位, 增量维护。
- **组键首元走物理解析**(三层: 迁移 job 登记表 → 目录级链接 → 代表文件识别): 别名在场时仍指旧路径的成员与已搬走的 mover 并成同组不裂组; 文件级第三方链接只打标记不并组(语义表达不进组键形态)。
- 四相位订阅(transitions/torrents_added/removed_scan/post), 全部增量: 归组只对新种子拉文件列表, 冲突重算只对 `dirty_groups`(变化集驱动)。单条归组失败**逐条隔离**(消费点 `_try_assign` 包裹, issue 26-11-14-0745): 失败条入 `_pending_assign` 待归组补偿清单, post 相位每轮重试(种子已删出清单), 批内其余归组不中断; 清单纯内存不进 state_file —— rid 语义下失败轮种子下轮不再判 added, 产品进程重启(首轮全量重放)即最外层补偿路径, 与 by_hash/groups 内存态语义一致。
- **缺文件整组暂停**: 触发源(组内删除 / 上传转暂停 / 进入 errored / 保存路径变化)同组同轮只扫一次; 代表种允许 errored 成员(缺文件第一现场)—— 与跳检参考种「仅 is_complete」是**两口径**, 各自单点不混。命中 → **整组暂停 + MISSING 标签**(组内共享物理文件, 单点补救无意义)。安全边界: 存在性不可判定(UNDETERMINED)**跳过本组不判定**(配错映射宁可功能退化, 不能静默误暂停); qB 搬运过渡态(原名缺失 + `.!qB` 孪生)整轮放弃, 连续多次未消除才按真实缺失兜底; 搬迁在途的组让路。
- **下载冲突**: 同组 ≥2 同时下载, 或已完成与下载中并存 → 警告 + 整组暂停(两份下载写同一物理文件); 带 MISSING 标签的完成成员不计入「已完成」—— 用户重下是合法补救, 不被拦停。归组时文件大小不一致 → 警告 + 整组暂停。跨组交叉检测用物路径键(目录别名解析 + 大小写折叠)与归组键分层 —— 归组键保持词法形态。

## 整组迁移 (core/modules/relocate_*, 缺省关闭)

`relocate.enabled=false` 行为零(路由 fail-closed + 模块自查双拦)。迁移 = **别名单元**(junction/symlink)而非搬数据: 建链后旧路径数据不动, `regroup_scope` 强制作用域内重归组让 mover 与留守成员同组。预检零副作用(`relocate_precheck` 三分流 ok/confirm/blocked, 不写 state 不调写 API); 迁移在途的种子让缺文件扫描让路(此刻判「缺失」必是误判, 而误暂停代价不可逆)。设计与分期见 plans/26-10-18-1604-plan-group-relocate-restart-free.html。

**已定案口径**(2026-11-08 拍板, 自 issues-26-11-08-batch-fix):

- **撤终态拒撤**: `relocate_cancel` 对终态 job(FAILED/DONE/CANCELLED)恒 blocked(gate=`cancel_terminal`), 失败账不被覆盖、已收尾数据不再被搬回; 回迁走反向再迁移。
- **撤销回搬 fire-and-forget 豁免**: 对放行相位(MOVED/ARMED)的回搬在 `setLocation(src)` 下发后立即落 CANCELLED 并 `_resume_members`, 回搬过程脱离 job 跟踪 —— 回搬中断则数据分居 src/dst 无账可对。残余风险**拍板接受**(B9 已在拒撤守卫注释注明不取对账轮询方案, 不为此引入对账状态机); 边界: 仅撤销回搬, 迁移本体不豁免。
- **建链幂等**: `_build_links` 对盘上已存在且恰指向目标的别名/链接跳过入账(崩溃窗口孤儿可续建), 失败回滚 `_rollback_links` 按 plan 全量清单清理孤儿; 真冲突(指向别处)保守报错不删。
- **作用域成员判据**(2026-12-05, issue 26-12-05-0530): 逐文件链接形态的 job 作用域只解析 hash 成员(`hashes ∪ plan.extra_members`)或声明文件恰是 `plan.files` 的种子(别名窗内新增的同内容辅种照旧并组), 目录别名形态不要求成员; 同 save_path、同内容根但文件不同的兄弟组不属于本 job —— 组键解析 / 归组 / 搬迁锚点(`_physical_anchor`)同一判据(`RelocateJob.covers`)。锚点 == 目标拒绝发起(`gate=anchor_collision`), 建链位 == 目标拒绝自链接。
- **裂组口径**: 终态(failed/done/cancelled)job 退出 `resolve_physical` 登记表(TERMINAL_PHASES)→ 组键物理解析第 1 层断供; file_links 形态不改目录 realpath(第 2/3 层不并组)→ 真失败期间组视图可能按 save_path 分行(设计内, 现场保留语义的一部分; 「qB 列目录不解析文件级 symlink」类假阴性已修, 见 plans/26-11-10-0230-plan-relocate-listing-false-negative.html)。运行时F自检对「qB 列目录返回链接对象元数据」判 skipped(2026-11-10, `relocate_proof._link_object_hit`), file_links+symlink 假阴性消除。
- **失败账对账重推**: 上条的「终态退出登记表」对 failed 账不是永久静止 —— 每次启动按物理现状对账重推一次(armed_at==0(重入配额未用)且 mover 已到 dst 且 dst 数据全量在位 → 翻案重入既有收尾链, 组随重入经第 1 层活跃 job 登记表归一; 真失败/配额已用保守保留), 见 plans/26-11-10-0721-plan-relocate-startup-reconcile.html。

### 外部旧路径种子处置 (core/modules/relocate_foreign.py ForeignMixin, 计划 plans/26-11-20-0434-plan-backend-relocate-foreign-torrent.html)

> 已外迁: 外部旧路径种子处置(ForeignMixin 场景 A 纳入 / 场景 B 通知全链路) → [attachments/relocate-foreign-torrent.md](attachments/relocate-foreign-torrent.md)
