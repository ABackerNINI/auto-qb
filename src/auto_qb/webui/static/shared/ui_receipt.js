/* 结构化回执 helper(S1a 静态占位, 计划 26-12-13-1656 §3.7)。
 * S1b/S1c 在此注入 window.AQB_RECEIPT 三档 helper 与通用文案常量; 本轮只占住全局名,
 * 不改投递层、不替任何调用点拼回执文案。 */
(function () {
  "use strict";
  if (!window.AQB_RECEIPT) window.AQB_RECEIPT = {};
})();
