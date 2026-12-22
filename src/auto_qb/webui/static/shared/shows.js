/* auto-qb WEB UI · 追剧视图(剧/季/集展开与集级命令)
 *
 * app.js 按域拆分出的片段(2026-09-20)。约定与 config_editor.js / config_rules.js 同一范式:
 * 挂到 window.AQB_SHOWS, 由 app.js 末尾 app.mixin(window.AQB_SHOWS) 注入同一个 Vue 实例 ——
 * 方法体里的 this 仍是那个组件实例, 跨模块互调与拆分前完全等价。
 *
 * !本文件在 HTML 里必须排在 app.js **之前**(app.js 末尾要读 window.AQB_SHOWS);
 *   用到的列模型常量(TABLE_COLUMNS / MIN_COL_PX / STATE_RANK …)仍单点定义在 app.js 顶部。
 */
window.AQB_SHOWS = {
  methods: {
    /* ---------------- 追剧视图(R10): 剧/集展开与整集操作 ---------------- */
    /* 剧头横滚同步自计划 26-10-11-1722 P4 起收敛为 columns.js::syncHeadScroll(ev, page) 单点
     * (三视图共用一份) —— 本文件不再持有 syncShowHeadScroll。 */
    toggleShow(key) {
      const i = this.expandedShows.indexOf(key);
      if (i >= 0) this.expandedShows.splice(i, 1);
      else this.expandedShows.push(key);
    },
    isShowExpanded(key) {
      return this.expandedShows.includes(key);
    },
    showEpRowId(showKey, season, epKeyStr) {
      return `${showKey}|${season === null || season === undefined ? "~" : season}|${epKeyStr}`;
    },
    toggleShowEp(showKey, season, epKeyStr) {
      const id = this.showEpRowId(showKey, season, epKeyStr);
      this.expandedShowEp = this.expandedShowEp === id ? null : id;
      this.menu.visible = false;
    },
    /* 集键 -> 展示文本(与后端 tvshows.ParsedRelease.episode_key 三形态对应) */
    epLabel(key) {
      if (!key || !key.length) return "—";
      if (key[0] === "ep") return "E" + String(key[1]).padStart(2, "0");
      if (key[0] === "range") return `E${String(key[1]).padStart(2, "0")}-E${String(key[2]).padStart(2, "0")}`;
      if (key[0] === "date") return key[1];
      return "整季包";
    },
    seasonLabel(season) {
      return season === null || season === undefined ? "日播 / 特别篇" : `第 ${season} 季`;
    },
    /* 集成员 -> hash 列表: 后端 shows 视图的 members 是 **hash 数组**, 而 decoratedShows 会把它们
     * 换成**成员对象**(带 hit 标记, 供行内渲染/筛选)。菜单与命令只认 hash —— 两种形态都要能取到,
     * 否则对象被字符串化后变成 "[object Object]": 后端查不到该 hash => 404「种子不存在」,
     * 整集/整剧的 开始/暂停/强制重新汇报/打开目标文件夹/删除 全线哑火(单种子菜单传的是 member.hash,
     * 不受影响 —— 这正是"种子右键能打开、剧/集右键打不开"的差异来源)。 */
    memberHashesOf(list) {
      return (list || []).map((m) => (typeof m === "string" ? m : (m && m.hash) || "")).filter(Boolean);
    },
    /* 整集右键菜单: 目标 = 该集全部成员(多版本), 操作走单种子命令(与批量同语义) */
    openShowEpMenu(event, show, ep) {
      event.preventDefault();
      event.stopPropagation();
      this._markCtxSource(event);
      const hashes = this.memberHashesOf(ep.members);
      this.menu = {
        visible: true,
        ...this._menuPos(event),
        key: null,
        hash: null,
        episode: { hashes, label: `${show.name} ${this.epLabel(ep.key)}`, scope: "ep" },
        // CTX-03: 该集属于选中集合且集合更大时升级为批量菜单(见 menu.js _ctxMulti)
        multi: this._ctxMulti({ kind: "episode", hashes }),
      };
    },
    /* FX-13: 整剧右键菜单。追剧页的"剧"这一层此前只有左键展开、没有 @contextmenu ——
     * 越级的整剧操作(开始/暂停/汇报/打开目录/删除)无处可做。目标 = 该剧全部集的全部成员(去重),
     * 与整集菜单共用同一分支与动作链, 仅用 scope 区分文案与确认框标题。 */
    openShowMenu(event, show) {
      event.preventDefault();
      event.stopPropagation();
      this._markCtxSource(event);
      const hashes = [];
      const seen = new Set();
      for (const sn of show.seasons || []) {
        for (const e of sn.episodes || []) {
          for (const h of this.memberHashesOf(e.members)) {
            if (!seen.has(h)) {
              seen.add(h);
              hashes.push(h);
            }
          }
        }
      }
      if (!hashes.length) return;
      this.menu = {
        visible: true,
        ...this._menuPos(event),
        key: null,
        hash: null,
        episode: { hashes, label: show.name, scope: "show" },
        // CTX-03: 该剧属于选中集合且集合更大时升级为批量菜单(见 menu.js _ctxMulti)
        multi: this._ctxMulti({ kind: "show", hashes }),
      };
    },
    async actEpisode(action) {
      this.menu.visible = false;
      const ep = this.menu.episode || {};
      const hashes = ep.hashes || [];
      if (!hashes.length) return;
      // 计划 26-09-28-0354 W3: 动作链收敛进 commands.js::_actCore(与整组/单种子/批量同一出口)
      // !2026-10-20(计划 26-10-20-0145): 不再按整集/整剧传 toast 文案 —— 回执统一成
      //   「已执行: 启动(N 个种子)」, N 与菜单灰色后缀同一计数单点(_seedCountOf)
      return this._actCore(action, { keys: [], hashes });
    },
    /* 删除整集/整剧(全部版本; FX-13 起两者共用): 目标名与种子数进 body, 详情行由 _deleteFlow 统一派生 */
    async delEpisode() {
      this.menu.visible = false;
      const ep = this.menu.episode;
      if (!ep || !ep.hashes.length) return;
      const members = ep.hashes.map((h) => this.memberByHash.get(h)).filter(Boolean);
      if (!members.length) return;
      const what = ep.scope === "show" ? "整剧" : "整集";
      // FX-16: 与右键/批量/该种子共用同一条删除链; R10-16: 详情行由 _deleteFlow 统一派生
      await this._deleteFlow({
        keys: [],
        hashes: ep.hashes.slice(),
        title: `删除${what}`,
        body: `将删除"${ep.label}"的全部 ${members.length} 个种子。建议删除前先向 tracker 汇报, 避免留下未汇报的 H&R 记录。`,
        countText: `${what}(${members.length} 个种子)`,
        label: ep.label,
      });
    },
  },
  computed: {
    /* 追剧视图(R10): 后端已按剧->季->集聚合并算好聚合层; 前端只做 筛选/搜索(任一成员命中
     * 保留整集) + 排序。搜索命中一律来自服务端 searchHits(与辅种/种子页同一套匹配裁决,
     * 见 views.py::search_torrents), 前端不持有文本匹配实现 —— 旧版此处还有一个剧名整句
     * includes 快捷命中, 已删: 剧名本就是成员种子名解析出的标题(tvshows.parse_release),
     * 服务端名字行命中天然覆盖。剧行高亮 hit = 搜索中该剧**全部集**都保留(≈ 整剧命中);
     * !26-10-07: 集行不再做行级高亮(集被保留即命中, 全亮无区分), 明细成员行仍只亮命中成员。 */
    decoratedShows() {
      const q = (this.searchQuery || "").trim();
      const hits = this.searchHits;
      const out = [];
      for (const s of this.shows.list) {
        let keptEps = 0;
        let keptMembers = 0;
        /* S6 视觉标识: 剧行聚合取全量成员全集(过滤前的 seasons/episodes), 不随搜索/筛选裁剪
         * 跳变; 按 hash 去重, 跳过已不在 memberByHash 的陈旧 hash。模板 vmkHits(s) 经
         * VMR_ENGINE.membersOf 优先消费 fullMembers(与组行恒按 g.members 聚合同口径)。 */
        const fullMembers = [];
        const seenFull = new Set();
        for (const sn0 of s.seasons) {
          for (const ep0 of sn0.episodes) {
            for (const h of ep0.members) {
              if (seenFull.has(h)) continue;
              seenFull.add(h);
              const m0 = this.memberByHash.get(h);
              if (m0) fullMembers.push({ ...m0 });
            }
          }
        }
        const seasons = [];
        for (const sn of s.seasons) {
          const eps = [];
          for (const e of sn.episodes) {
            const members = e.members
              .map((h) => {
                const m = this.memberByHash.get(h);
                return m ? { ...m, hit: hits.has(h) } : null;
              })
              .filter(Boolean);
            if (!members.length) continue;
            if (!members.some((m) => this._memberPass(m))) continue;
            const epHit = members.some((m) => m.hit);
            if (q && !epHit) continue;
            keptEps += 1;
            keptMembers += members.length;
            eps.push({ ...e, members, epKeyStr: e.key.join("-") });
          }
          if (eps.length) seasons.push({ ...sn, episodes: eps });
        }
        if (seasons.length) {
          out.push({ ...s, seasons, fullMembers, hit: !!(q && keptEps === s.episode_count), keptEps, keptMembers });
        }
      }
      const key = this.showSortKey;
      const dir = this.showSortDir;
      out.sort((a, b) => {
        let r;
        if (key === "name") r = dir * (a.name || "").localeCompare(b.name || "");
        else if (key === "episode_count") r = dir * (a.episode_count - b.episode_count);
        else r = dir * ((a.latest || 0) - (b.latest || 0));
        // 平局兜底按名升序且不随方向翻转(否则降序时同 latest 的剧会倒序排, 难以预期)
        if (r === 0) r = (a.name || "").localeCompare(b.name || "");
        return r;
      });
      return out;
    },
    /* 追剧视图统计(状态条计数): 剧/集/成员三层 */
    showStats() {
      let eps = 0;
      let members = 0;
      for (const s of this.decoratedShows) {
        eps += s.keptEps;
        members += s.keptMembers;
      }
      return { shows: this.decoratedShows.length, eps, members, unrecognized: this.unrecognizedTorrents.length };
    },
  },
};
