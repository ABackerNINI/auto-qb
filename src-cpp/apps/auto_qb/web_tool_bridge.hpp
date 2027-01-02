#pragma once

#include <cstdint>
#include <functional>
#include <optional>
#include <string>

#include "auto_qb/contracts/http_types.hpp"
#include "auto_qb/contracts/web_ports.hpp"

namespace auto_qb::app {

// gtm 工具桥调用签名: 与 WebRouteDeps.tool_call 对齐。
using ToolBridgeCall = std::function<contracts::HttpResponse(
    const std::string& method, const std::string& path, const contracts::WebJson& payload)>;

// 发现指针端点(对齐 Python ToolEndpoint): 保留发现指针全字段, 供后续探活/状态投影批使用。
// token 为密钥明文(Bearer); token_path 为密钥文件路径(归属闸锚点)。
struct BridgeEndpoint {
    std::string base_url;
    std::string token;
    std::string token_path;
    std::string data_dir;
    std::string version;
    std::int64_t pid = 0;
    bool autostart_registered = false;
    std::string autostart_error;
};

// 按 provider 选取指针目录读端点:
//   global_traffic_monitor       -> python 指针目录 global-traffic-monitor
//   global_traffic_monitor_cpp   -> cpp 指针目录 global-traffic-monitor-cpp
//   traffic_monitor / 其余       -> 不走工具桥, 返回 nullopt。
// override_dir 仅测试夹具显式注入; 传入后绕过 provider 目录选取, 直读该目录。
// 任一既有闸门(schema/回环/端口/token_path 绝对+归属/密钥安全字符)失败返回 nullopt, 不猜字段、不发请求。
std::optional<BridgeEndpoint> discover_tool_endpoint(const std::string& provider,
                                                      const std::string& override_dir = {});

// 构造工具桥转发闭包: 每次调用现读发现指针 endpoint.json(工具起停会换随机端口),
// 过回环绑定闸与 token 归属闸后经平台 HttpClient 转发; 指针缺失/字段非法/密钥不可读
// 时该次调用回空响应(路由层收口 502 tool_unreachable), 不猜字段、不发请求。
// provider_of 返回当前生效来源(生产读 live config); 空函数视为 traffic_monitor(不走工具桥)。
//
// override_dir 仅测试夹具显式注入; 生产不传。桥不读取任何环境变量定位指针目录。
ToolBridgeCall make_tool_bridge_call(std::function<std::string()> provider_of,
                                     std::string override_dir = {});

// 出站工具响应体大小上限(字节): 超限拒绝转发(回 502 报文), 不在桥层静默截断。
constexpr std::size_t kMaxBridgeResponseBytes = 1 * 1024 * 1024;

// 严格回环 host 校验(测试可见): 仅放行 localhost / 127.0.0.0/8 / ::1 / ::ffff:127.x.x.x;
// 其余 DNS 名、含 @ \ / % 空格控制字符或杂质尾缀一律拒。
bool tool_bridge_is_loopback(const std::string& host);

// 读工具密钥文件(去空白); 缺失/读失败 -> 空串(对齐 tool_client.read_token, 调用方决定报错口径)。
std::string read_token_file(const std::string& path);

// 让位/被拒注记(只读, D7): 读 gtm 指针目录/deferred.json。缺失/损坏/顶层非对象/schema≠1
// -> nullopt(不猜字段, 不落空串); 注记整体随 schema 键一并返回。override_dir 仅测试注入。
std::optional<contracts::WebJson> read_deferred_note(const std::string& provider,
                                                     const std::string& override_dir = {});

}  // namespace auto_qb::app
