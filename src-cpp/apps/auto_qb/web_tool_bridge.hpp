#pragma once

#include <functional>
#include <string>

#include "auto_qb/contracts/http_types.hpp"
#include "auto_qb/contracts/web_ports.hpp"

namespace auto_qb::app {

// gtm 工具桥调用签名: 与 WebRouteDeps.tool_call 对齐。
using ToolBridgeCall = std::function<contracts::HttpResponse(
    const std::string& method, const std::string& path, const contracts::WebJson& payload)>;

// 构造工具桥转发闭包: 每次调用现读发现指针 endpoint.json(工具起停会换随机端口),
// 过回环绑定闸与 token 归属闸后经平台 HttpClient 转发; 指针缺失/字段非法/密钥不可读
// 时该次调用回空响应(路由层收口 502 tool_unreachable), 不猜字段、不发请求。
// 发现指针目录: <平台数据根>/global-traffic-monitor-cpp/endpoint.json, 回落
// global-traffic-monitor/endpoint.json(对齐 Python agent.discover / discover_cpp)。
//
// override_dir 仅测试夹具显式注入; 生产不传。桥不读取任何环境变量定位指针目录。
ToolBridgeCall make_tool_bridge_call(std::string override_dir = {});

// 出站工具响应体大小上限(字节): 超限拒绝转发(回 502 报文), 不在桥层静默截断。
constexpr std::size_t kMaxBridgeResponseBytes = 1 * 1024 * 1024;

// 严格回环 host 校验(测试可见): 仅放行 localhost / 127.0.0.0/8 / ::1 / ::ffff:127.x.x.x;
// 其余 DNS 名、含 @ \ / % 空格控制字符或杂质尾缀一律拒。
bool tool_bridge_is_loopback(const std::string& host);

}  // namespace auto_qb::app
