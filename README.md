# vps-relay

单机 VPS 专用的 `sing-box` 一键部署脚本与网页管理面板（仅依赖 Python 3 标准库）。

核心能力：**本机直连 + SOCKS5 静态 ISP 智能分流**。默认全部主流 AI 网站走 SOCKS5 静态住宅出口，**YouTube 与普通网站走本机直连**（已移除 B 机中转）。

---

## 一、节点与分流规则

部署后自动生成 4 个节点：

| 节点 | 协议 | 出口策略 |
| --- | --- | --- |
| 节点 1 | Hysteria2 (UDP) | 本机直连 |
| 节点 2 | VLESS Reality (TCP) | 本机直连 |
| 节点 3 | VLESS Reality (TCP) | **智能分流（推荐主力）**：规则内 AI 走 SOCKS5 静态 ISP，YouTube 与其余走本机直连 |
| 节点 4 | Hysteria2 (UDP) | **智能分流**（规则同节点 3） |

分流优先级（由高到低）：

1. **YouTube 强制本机直连**：内置 `youtube.com`、`youtu.be`、`googlevideo.com`、`ytimg.com`、`yt3.ggpht.com`、`yt.be`、`youtube-nocookie.com`、`youtubei.googleapis.com` 强制直连，不消耗 ISP 流量。
2. **自动阻断分流域名 QUIC (UDP 443)**：避免 SOCKS5 不支持 UDP 导致 AI 网页卡加载，迫使浏览器秒切 TCP TLS 1.3。
3. **默认全量 AI 走 SOCKS5 静态 ISP**：Claude + ChatGPT 完整套装（含 Auth0/Arkose、CF/hCaptcha、Stripe、IP 检测、美区 Apple ID）、Gemini / Google AI、Meta AI、Grok / xAI。Facebook/IG/WA 与 X 全站作为可选预设默认关闭。
4. **兜底**：其余流量走本机直连；未配置 SOCKS5 时全部回退为本机直连。

---

## 二、部署与升级

### 前置条件

* Linux VPS（Ubuntu/Debian/CentOS/Rocky，root 权限，`systemd`）。
* 配域名证书时：域名 A 记录指向本机 IP（Cloudflare 需关闭小黄云，选 **仅 DNS**），安全组放行 **TCP 80**。
* 安全组还需放行安装完成后打印的：面板端口(TCP)、2 个 VLESS 端口(TCP)、2 个 Hysteria2 端口(UDP)。

### 方式 1：GitHub 一键安装 / 升级（推荐）

```bash
# 带域名安装并自动签发 Let's Encrypt 正式证书
DOMAIN=lighter.loifo.top bash <(curl -fsSL https://raw.githubusercontent.com/ryanlikaige/vps-relay/main/install.sh)

# 暂不配域名
bash <(curl -fsSL https://raw.githubusercontent.com/ryanlikaige/vps-relay/main/install.sh)
```

### 方式 2：压缩包本地安装 / 升级

将压缩包上传到 VPS 的 `/root/` 后执行：

```bash
python3 -m zipfile -e /root/vps-relay-v2.zip /root/vps-relay \
  && cd /root/vps-relay \
  && DOMAIN=lighter.loifo.top bash install.sh
```

> **升级说明**：重复运行即原地升级，自动保留节点密钥、密码、SOCKS5 参数和有效证书。脚本已内置 `trap '' HUP` 并优先重启面板再重启 `sing-box`，防止通过代理连 SSH 时断连导致升级中断；建议将本机 VPS IP 加入本地客户端直连绕过列表。

### 可选环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `DOMAIN` | 空 | 自动申请并绑定 Let's Encrypt 正式证书 |
| `ISP_PROXY` | 空 | 安装时直接写入 SOCKS5（`IP:端口:用户:密码` 或 `socks5://...`） |
| `NODE_NAME` | `vps-relay` | 节点名前缀 |
| `REALITY_SNI` | `www.microsoft.com` | Reality 伪装域名 |
| `VLESS_PORT` / `SMART_PORT` / `HY2_PORT` / `SMART_HY2_PORT` / `PANEL_PORT` | 随机 | 手动指定端口 |
| `ENABLE_BBR` | `1` | 设为 `0` 不开启 BBR |

---

## 三、功能与使用指南

1. **登录与改密**：访问终端打印的 `https://域名:端口/随机路径/`，用初始密码登录（连错 5 次锁 10 分钟），建议右上角立即改密。
2. **填写 SOCKS5 静态 ISP**：在「SOCKS5 静态 ISP 代理参数」的 IP 框直接粘贴 `IP:端口:用户:密码` 自动拆分填充（注意填 SOCKS5 端口，如 Proxy-Seller 通常为 `50101`），点「保存 SOCKS5 并生效」；保存后自动握手预检，留空密码可沿用原密码。
3. **验证出口**：在「出口测试」点「智能分流」，确认出口 IP 为静态 ISP、AI 站点返回 `HTTP 200/403`、YouTube 返回 `HTTP 204`。
4. **导入节点**：复制链接或扫码导入 v2rayN / 小火箭 / HomeProxy，日常主力选 **节点 3** 或 **节点 4**。
5. **自定义规则与诊断**：
   - 在「智能分流」支持一键开关预设、增删后缀/关键词、实时输入网址测试去向、一键恢复默认 AI 规则，保存几秒内热生效。
   - 底部支持查看 `sing-box` 日志、开启「分流诊断」查看每个域名的实际出口、设置每日定时重启与开机自检。

---

## 四、常用命令与排障

```bash
vps-relay info                                  # 查看面板地址、证书和节点链接
vps-relay reset-rules                           # 恢复默认全部 AI 走 SOCKS5 规则
vps-relay set-upstream 'IP:端口:用户:密码'       # 命令行设置 SOCKS5 静态 ISP
vps-relay clear-upstream                        # 停用 SOCKS5 静态 ISP
vps-relay set-domain lighter.loifo.top          # 申请/更新正式证书（--force 强制重签）
vps-relay cert-status                           # 查看证书状态
vps-relay reset-password                        # 重置面板密码
systemctl restart vps-relay-panel sb-relay      # 重启面板与 sing-box
bash install.sh uninstall                       # 卸载
```

| 常见问题 | 处理方式 |
| --- | --- |
| 握手提示 `Connection reset` / `EOF` | 填成了 HTTP 端口而非 SOCKS5 端口（如把 `50100` 改为 `50101`） |
| 证书申请失败 | 确认 Cloudflare 已关闭小黄云（仅 DNS），且安全组已放行、未占用 TCP 80 |
| 升级或 `apply` 时 SSH 断开 | SSH 走了本机代理，等 3～5 秒重连即可；建议把本机 IP 加入直连绕过 |

配置文件位置：`/etc/vps-relay/`（`state.json`、`config.json`、`rules.json`、证书及 `backups/`）；程序位置：`/opt/vps-relay/`。
