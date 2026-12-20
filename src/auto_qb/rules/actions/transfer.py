"""传输相关动作: move_to, reannounce, upload_speed_limit, download_speed_limit"""
from typing import Any

from ...infra import utils
from ...infra.clock import SYSTEM_CLOCK
from ..base import ActionResult, BaseAction, RuleContext
from ..registry import register_action


@register_action
class MoveToAction(BaseAction):
    """移动种子到新路径"""
    name = "move_to"

    def __init__(self, spec: Any) -> None:
        super().__init__(spec)
        self.path = str(spec.get("path", "")) if isinstance(spec, dict) else str(spec)

    def execute(self, ctx: RuleContext) -> ActionResult:
        """移动种子到新路径

        整组迁移开时(计划 26-10-18-1604 P5)改走迁移闸门: 字节仍由 qB 搬, 但先过闸门
        (目标冲突/空间/未收尾/第三方链接…) 并在共享组场景建别名接续, 避免第 2..N 个成员
        撞「目标已存在 ⇒ force_recheck」(进度清零 + 全量校验)。

        规则侧无交互, 故需用户点头的形态(目录别名)一律 skip 并自解释 —— 那不是失败,
        是「这条规则不该替用户做这个决定」; 走 WebUI「移动位置」可确认后执行。
        """
        if not self.path:
            return ActionResult.fail("move_to.path 为空")
        mod = getattr(getattr(ctx.manager, "ctx", None), "relocate", None)
        if mod is not None and not ctx.dry_run and getattr(getattr(ctx.config, "relocate", None), "enabled", False):
            items = mod.relocate_execute([ctx.hash], self.path, confirm=False, origin="rule")
            item = items[0] if items else {}
            cls = item.get("cls")
            if cls == "started":
                return ActionResult.ok(
                    f"整组迁移已发起(job {item.get('job_id')}, 形态 {item.get('form')}, {item.get('link_count', 0)} 条别名)"
                )
            if cls == "skip":
                return ActionResult.skip("已在目标位置(幂等)")
            if cls == "confirm":
                return ActionResult.skip("目录别名需显式确认(该目录以后新增的种子也会落到新位置): 请走 WebUI 移动位置")
            if cls == "accepted":
                # 混合组摘出的未开始成员(计划 26-12-01-0425 S4/F2): 回执时只是已受理,
                # 成功终态后才原生改目录。规则侧无交互/无两段回执绑定, 按「已受理」成功
                # 口径返回, 不误报「被闸门拒绝」也不冒充 started。
                return ActionResult.ok(f"未开始种子已受理/待执行({len(item.get('hashes') or ())} 个): "
                                       "其余成员搬迁成功后原生改目录(无搬迁)")
            reason = ""
            for r in item.get("reasons") or []:
                reason = r.get("text") or reason
                break
            return ActionResult.fail(f"整组迁移被闸门拒绝: {reason or '未通过预检'}")
        if not ctx.dry_run:
            ctx.api.torrents_set_location(torrent_hashes=ctx.hash, location=self.path)
        return ActionResult.ok(f"移动到 {self.path}")


@register_action
class ReannounceAction(BaseAction):
    """强制汇报 tracker(高风险): 运行时最小间隔保护, 独立于规则 execute_once/cooldown 兜底

    高频 announce 会被 tracker 判定异常封号, 因此动作自身强制限频, 不依赖用户配置去重。
    """
    name = "reannounce"
    MIN_INTERVAL = 600.0  # 同一种子两次 reannounce 的最小间隔(秒)

    def execute(self, ctx: RuleContext) -> ActionResult:
        if ctx.torrent.state_enum.is_stopped:
            return ActionResult.skip("种子已暂停, 无需汇报")
        history = ctx.manager.ctx.state.setdefault("reannounce_ts", {})  # 显式 API: 惰性建箱即标脏(期二)
        # 与 state_file 落盘的历史戳同侧相减: 挂钟语义走取时单点(S2 时钟注入收编)
        now = SYSTEM_CLOCK.now()
        if now - history.get(ctx.hash, 0) < self.MIN_INTERVAL:
            return ActionResult.skip(f"距上次 reannounce 不足 {int(self.MIN_INTERVAL)}s")
        if not ctx.dry_run:
            ctx.api.torrents_reannounce(torrent_hashes=ctx.hash)
            history[ctx.hash] = now
        return ActionResult.ok("强制汇报tracker")


class _SpeedLimitAction(BaseAction):
    """限速动作基类: 设置单种上传/下载限速"""
    api_method = ""  # torrents_set_upload_limit / torrents_set_download_limit
    direction = ""  # 上传 / 下载

    def __init__(self, spec: Any) -> None:
        super().__init__(spec)
        self.value = utils.parse_speed(str(spec))

    def execute(self, ctx: RuleContext) -> ActionResult:
        if not ctx.dry_run:
            if "upload" in self.api_method:
                current_limit = ctx.torrent.up_limit
            else:
                current_limit = ctx.torrent.dl_limit

            # 不覆盖单数值
            if utils.is_manual_speed_limit(current_limit):
                return ActionResult.skip("用户已设置")
            if current_limit == self.value:
                return ActionResult.skip("已设置")
            getattr(ctx.api, self.api_method)(torrent_hashes=ctx.hash, limit=self.value)
        return ActionResult.ok(f"设置{self.direction}限速: {utils.fmt_speed(self.value)}")


@register_action
class UploadSpeedLimitAction(_SpeedLimitAction):
    """单种上传限速, 如 '1000KiB/s'"""
    name = "upload_speed_limit"
    api_method = "torrents_set_upload_limit"
    direction = "上传"


@register_action
class DownloadSpeedLimitAction(_SpeedLimitAction):
    """单种下载限速, 如 '1000KiB/s'"""
    name = "download_speed_limit"
    api_method = "torrents_set_download_limit"
    direction = "下载"
