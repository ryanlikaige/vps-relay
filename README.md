# vps-relay

单机 VPS 专用的 `sing-box` 一键部署脚本与轻量网页管理面板（仅依赖 Python 3 标准库）。

核心定位：**本机直连 + SOCKS5 静态 ISP 智能分流**。默认全部主流 AI 网站走 SOCKS5 静态住宅出口，**YouTube 与普通网站强制走本机直连**（已移除 B 机中转）。

---

## 一、节点与分流规则

部署后自动生成 4 个节点：

| 节点 | 协议 | 出口策略 |
| --- | --- | --- |
| 节点 1 | Hysteria2 (UDP) | 本机直连 |
| 节点 2 | VLESS Reality (TCP) | 本机直连 |
| 节点 3 | VLESS Reality (TCP) | **智能分流（主力推荐）**：AI 网站走 SOCKS5 静态 ISP，YouTube 与其余本机直连 |
| 节点 4 | Hysteria2 (UDP) | **智能分流**（规则同节点 3，适合弱网加速） |

分流优先级（由高到低）：

1. **YouTube 强制本机直连**：内置 `youtube.com`、`youtu.be`、`googlevideo.com`、`ytimg.com`、`yt3.ggpht.com`、`yt.be`、`youtube-nocookie.com`、`youtubei.googleapis.com`，永不走静态 ISP。
2. **自动阻断分流域名 QUIC (UDP 443)**：避免 SOCKS5 不支持 UDP 导致 AI 网页卡加载，迫使浏览器秒切 TCP TLS 1.3。
3. **默认全量 AI 走 SOCKS5 静态 ISP**：Claude + ChatGPT 完整套装（含登录鉴权、CF/hCaptcha、Stripe、IP 检测、美区 Apple ID）、Gemini / Google AI、Meta AI、Grok / xAI；Facebook/IG/WA 与 X 全站作为可选预设默认关闭。
4. **兜底**：其余流量走本机直连；未配置 SOCKS5 时智能节点自动回退本机直连。

---

## 二、部署与升级

### 前置条件

* Linux VPS（Ubuntu / Debian / CentOS / Rocky，root 权限，`systemd`）。
* 绑定域名申请证书时：域名 A 记录指向本机 IP（Cloudflare 需关小黄云选 **仅 DNS**），安全组放行 **TCP 80**。
* 安全组还需放行安装完成后打印的：面板端口 (TCP)、2 个 VLESS 端口 (TCP)、2 个 Hysteria2 端口 (UDP)。

### 方式 1：GitHub 一键安装 / 升级（推荐）

```bash
# 带域名安装并自动签发 Let's Encrypt 正式证书
DOMAIN=lighter.loifo.top bash <(curl -fsSL https://raw.githubusercontent.com/ryanlikaige/vps-relay/main/install.sh)

# 暂不配域名
bash <(curl -fsSL https://raw.githubusercontent.com/ryanlikaige/vps-relay/main/install.sh)
```

### 方式 2：压缩包本地安装 / 升级

将 `vps-relay-v3.zip` 上传至 VPS 的 `/root/` 目录后执行：

```bash
python3 -m zipfile -e /root/vps-relay-v3.zip /root/vps-relay \
  && cd /root/vps-relay \
  && DOMAIN=lighter.loifo.top bash install.sh
```

> **升级机制**：重复运行即原地升级，保留节点密钥、面板密码、SOCKS5 参数与有效证书。脚本内置 `trap '' HUP` 且优先重启面板再重启 `sing-box`，防止代理 SSH 断连导致升级中断。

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

## 三、面板界面与使用说明

面板采用 **5 标签分页 + 子标签折叠** 设计，电脑端顶部导航、手机端底部 App 式导航栏，免去长页面反复下滑；所有涉及重启代理的操作均支持 **自动等待重连并静默校验结果**，通过本机代理访问面板操作也不会弹出 `Failed to fetch`。

* **概览**：顶部 4 项状态卡片 + 本机/SOCKS5 状态与延迟 + SOCKS5 参数配置（在 IP 框粘贴 `IP:端口:用户:密码` 自动拆分，支持单独「校验握手」与「停用代理」）。
* **节点**：4 个节点 2×2 卡片网格，一键复制链接或展开二维码导入客户端。
* **分流**：顶部支持实时输入网址查询去向，内部切换「一键预设」与「自定义域名」子标签，修改几秒内热生效。
* **测速诊断**：切换「出口实测」（卡片式展示出口 IP 与 Claude/ChatGPT/Gemini/YouTube 状态）、「分流诊断」（支持域名筛选）与「运行日志」。
* **系统**：域名 HTTPS 证书一键签发/续期与每日定时重启配置（带开机自检）。

---

## 四、常用命令与排障

```bash
vps-relay info                                  # 查看面板地址、证书与节点链接
vps-relay reset-rules                           # 恢复默认全量 AI 规则
vps-relay set-upstream 'IP:端口:用户:密码'       # 命令行设置 SOCKS5 静态 ISP
vps-relay clear-upstream                        # 命令行停用 SOCKS5 静态 ISP
vps-relay set-domain lighter.loifo.top          # 申请/更新正式证书（--force 强制重签）
vps-relay cert-status                           # 查看证书信息
vps-relay reset-password                        # 重置面板密码
systemctl restart vps-relay-panel sb-relay      # 重启面板与 sing-box
bash install.sh uninstall                       # 卸载
```

| 常见问题 | 处理方式 |
| --- | --- |
| 握手提示 `Connection reset` / `EOF` | 填成了 HTTP 端口而非 SOCKS5 端口（如把 `50100` 改为 `50101`） |
| 证书申请失败 | 确认 Cloudflare 关闭小黄云（仅 DNS），且安全组放行、本机未占用 TCP 80 |
| 升级后旧页面样式未刷新 | 浏览器按 `Ctrl + F5`（手机端下拉强刷或清缓存） |

配置文件位置：`/etc/vps-relay/`（`state.json`、`config.json`、`rules.json`、证书与 `backups/`）；程序位置：`/opt/vps-relay/`。
