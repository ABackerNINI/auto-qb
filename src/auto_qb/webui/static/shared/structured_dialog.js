/* 结构化弹窗骨架(S1a 静态占位, 计划 26-12-13-1656 §3.6)。
 * S1b 在此注入 window.AQB_DLG = { methods, computed }: _dlgOpen / 视图重算 / 选项与锁 /
 * 补全 / 即时校验 / 回车; 本轮只占住全局名与偏好键, 不接 _openModal、不接任何消费方。 */
(function () {
  "use strict";
  var g = window;
  if (!g.AQB_DLG) g.AQB_DLG = { methods: {}, computed: {} };
  /* 首选项锁的键单点(S1b 的 dlgToggleLock 消费); 同时给 ui_prefs 双清单守阵提供用法面。 */
  g.AQB_DLG.LOCK_PREF = "autoqb.ui.transferKeepSource";
})();
