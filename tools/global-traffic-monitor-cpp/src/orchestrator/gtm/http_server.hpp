// HTTP 控制面(cpp-httplib): 127.0.0.1 随机端口 + Bearer 令牌, 401 前排空请求体。
#pragma once

#include <cstdint>
#include <memory>
#include <string>

#include "gtm/orchestrator.hpp"

namespace gtm::orch {

class ControlServer {
public:
    ControlServer(ControlApi& api, std::string token, std::string host, int port);
    ~ControlServer();

    // 令牌在 initialize 阶段已原子生成并先于监听; 绑定失败即 fail-fast。
    bool start(std::string& error);
    void stop();
    [[nodiscard]] int port() const { return port_; }

private:
    class Impl;
    std::unique_ptr<Impl> impl_;
    std::string token_;
    std::string host_;
    int port_ = 0;
};

}  // namespace gtm::orch
