"""WEBUI 视觉标识预置映射表(计划 26-12-16-0230 §03① / §04 S1, D7)

6 项系统预置 = 配置缺省值的数据源(「预置为缺省生成、可一键清空」):
- 优先级序 = 列表序(D12): 待删 -> 特殊 -> 在追 -> 珍藏 -> 暂缓 -> 看过;
- 色号槽位与 D7 颜色顺序一一对应: 待删(红)=1 / 特殊(橙)=2 / 在追(蓝)=3 / 珍藏(琥珀)=4 /
  暂缓(紫灰)=5 / 看过(灰绿)=6(逐主题原值表在 S4, 本表只给色号槽位);
- 只预置「tag -> 视觉映射」定义, 不预建 qB tag: 打第一个标时才由既有 tag 链创建(D7);
- 预置条目落 YAML 空间(标量全字符串), schema payload constants.visual_marker_presets 与本表同源。

落 config 层而不是 webui 包: config 是被依赖的下层(models/validation 都要读它), 反向 import 会成环
(与 site_presets.py 同款分层)。新增/调整预置只改本表一处。
"""
from typing import Dict, Tuple

#: 预置映射条目(有序; 每条键集 = KNOWN_VISUAL_MARKER_ENTRY_KEYS: source/value/name/color/effect)
VISUAL_MARKER_PRESETS: Tuple[Dict[str, str], ...] = (
    {
        "source": "tag",
        "value": "待删",
        "name": "待删",
        "color": "1",
        "effect": "background"
    },
    {
        "source": "tag",
        "value": "特殊",
        "name": "特殊",
        "color": "2",
        "effect": "background"
    },
    {
        "source": "tag",
        "value": "在追",
        "name": "在追",
        "color": "3",
        "effect": "background"
    },
    {
        "source": "tag",
        "value": "珍藏",
        "name": "珍藏",
        "color": "4",
        "effect": "background"
    },
    {
        "source": "tag",
        "value": "暂缓",
        "name": "暂缓",
        "color": "5",
        "effect": "background"
    },
    {
        "source": "tag",
        "value": "看过",
        "name": "看过",
        "color": "6",
        "effect": "background"
    },
)
