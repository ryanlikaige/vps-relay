# vps-relay (V10)

单机 VPS 专用的 `sing-box` 一键部署脚本与轻量级 Web 管理面板（仅依赖 Python 3 标准库）。

核心能力：**三大代理出口（SOCKS5 静态 ISP + 另一台 VPS 的 HY2 / VLESS）各自独立开关 + 三大类业务域名独立路由 + 面板内一键在线更新（GitHub / 上传 ZIP）**。

---

## 一、三大代理模式与开关

| 代理出口 | 协议 | 默认开关 | 说明 |
| --- | --- | --- | --- |
| **本机直连** | Direct | 默认生效 | 未开启对应代理开关或分类选直连时走本机直连 |
| **SOCKS5 ISP** | SOCKS5 | 关闭 | 静态住宅 ISP 代理，支持 `IP:端口:用户:密码` 自动拆分 |
| **VPS HY2** | Hysteria2 | 关闭 | 连接另一台 sing-box VPS（UDP 加速，支持订阅导入或粘贴 `hysteria2://`） |
| **VPS VLESS** | VLESS (Reality/TLS) | 关闭 | 连接另一台 sing-box VPS（TCP 稳定，支持订阅导入或粘贴 `vless://`） |

---

## 二、三大类域名与路由优先级

每一大类均可独立选择 `直连` / `SOCKS5 ISP` / `VPS HY2` / `VPS VLESS`（默认全部 `直连`）：

1. **① YouTube 全业务**（最高优先级）：仅包含 YouTube 专属业务域名（地区会员校验、API、网页/App、视频播放流、封面与 `yt3/yt4.ggpht.com` 频道头像），不含 Google 全系共用风控域，避免 YouTube 直连时干扰 Gemini App。
2. **② Google / GPT / Grok / Meta**：包含 `jnn-pa.googleapis.com`（Google BotGuard 风控校验）、`assistant-s3.googleapis.com`、`scone-pa.clients6.google.com`、`ggpht.com` 等全部 Google / Gemini 移动端与网页端域名、Antigravity、Google Cloud，以及 ChatGPT/OpenAI、Grok/xAI、Meta 全部域名。
3. **③ Claude AI**：Claude 网页、桌面端、App、Anthropic API、Artifacts 沙盒、验证盾牌与支付全部相关域名。

> **QUIC (UDP 443) 拦截策略（V10 可配置）**：可在面板「分流」页自由切换 **全局拦截（默认推荐） / 智能默认 / 指定网站（按分类或自定义域名）/ 不拦截**，自动下发 `sing-box` 路由拒绝规则，彻底避免 Stripe 支付表单、住宅 ISP 代理或客户端 UDP 丢包导致的 `ERR_QUIC_PROTOCOL_ERROR`，且不影响 Hysteria2 隧道本身。

---

## 三、安装与升级

### 已有 V8 面板（推荐，免 SSH）

进入面板 **「系统」→「面板更新」**：
* **上传 ZIP 更新**：直接选择 `vps-relay-v10.zip` 点击「上传 ZIP 并更新」，自动迁移域名规则、校验重启并刷新页面。
* **从 GitHub 更新**：覆盖提交到 `ryanlikaige/vps-relay` 的 `main` 分支后，在面板点击「从 GitHub 一键更新」。

### 命令行全新安装或从旧版升级

```bash
# 方式 1：GitHub 一键安装 / 升级
DOMAIN=lighter.loifo.top bash <(curl -fsSL https://raw.githubusercontent.com/ryanlikaige/vps-relay/main/install.sh)

# 方式 2：上传 vps-relay-v10.zip 到 /root/ 本地升级
python3 -m zipfile -e /root/vps-relay-v10.zip /root/vps-relay && cd /root/vps-relay && DOMAIN=lighter.loifo.top bash install.sh
```

---

## 四、常用命令

```bash
vps-relay info                                  # 查看面板地址、节点、出口开关与三大类策略
vps-relay update-domains                        # 更新三大类域名清单并同步生效
vps-relay set-quic <all|smart|custom|off>       # 命令行切换 QUIC (UDP 443) 拦截模式
vps-relay sync                                  # 校验并同步规则与 sing-box 配置（不重启）
vps-relay set-domain lighter.loifo.top          # 申请/更新正式证书（--force 强制重签）
vps-relay reset-password                        # 重置面板密码
bash install.sh uninstall                       # 卸载
```
