# vps-relay

单机 VPS 专用的 `sing-box` 一键部署脚本与轻量网页管理面板（仅依赖 Python 3 标准库）。

核心定位：**本机直连 + SOCKS5 静态 ISP 智能分流**。默认全部主流 AI 及关联域名走 SOCKS5 静态住宅出口，**YouTube 与日常网站强制走本机直连**（已移除 B 机中转）。

---

## 一、节点与分流规则

| 节点 | 协议 | 出口策略 |
| --- | --- | --- |
| 节点 1 | Hysteria2 (UDP) | 本机直连 |
| 节点 2 | VLESS Reality (TCP) | 本机直连 |
| 节点 3 | VLESS Reality (TCP) | **智能分流（主力推荐）**：AI 全量域名走 SOCKS5 静态 ISP，YouTube 与其余本机直连 |
| 节点 4 | Hysteria2 (UDP) | **智能分流**（规则同节点 3，适合弱网加速） |

分流优先级（由高到低）：

1. **YouTube 强制本机直连**：内置 `youtube.com`、`youtu.be`、`googlevideo.com`、`ytimg.com`、`yt3.ggpht.com`、`yt4.ggpht.com`、`yt3.googleusercontent.com`、`youtubei.googleapis.com`、`youtube.googleapis.com` 等 16 个 YouTube 域名，优先级高于 AI 规则（即便 `google.com` / `googleapis.com` / `googleusercontent.com` 走静态 ISP，YouTube 仍 100% 走本机直连）。
2. **自动阻断分流域名 QUIC (UDP 443)**：避免 SOCKS5 不支持 UDP 导致 AI 网页卡加载，迫使浏览器秒切 TCP TLS 1.3。
3. **默认全量 AI 域名走 SOCKS5 静态 ISP**：不再区分 AI 分类，直接内置 Claude、ChatGPT、Gemini / Google AI / Antigravity / AI Studio / IDX、Meta AI、Grok / xAI、Perplexity、Cursor、Poe、Mistral、Copilot 及全部关联鉴权、验证盾牌、支付、IP 检测与美区 Apple ID 域名。
4. **兜底**：其余流量走本机直连；未配置 SOCKS5 时全部回退本机直连。

---

## 二、部署与升级

### 方式 1：GitHub 一键安装 / 升级（推荐）

```bash
DOMAIN=lighter.loifo.top bash <(curl -fsSL https://raw.githubusercontent.com/ryanlikaige/vps-relay/main/install.sh)
```

> 上传仓库时注意保持目录结构：根目录放 `install.sh`、`README.md`、`UPDATE_NOTES.md`、`.gitignore`，`panel/` 文件夹内放 `app.py` 和 `index.html`。

### 方式 2：压缩包本地安装 / 升级

将 `vps-relay-v4.zip` 上传至 VPS 的 `/root/` 后执行：

```bash
python3 -m zipfile -e /root/vps-relay-v4.zip /root/vps-relay \
  && cd /root/vps-relay \
  && DOMAIN=lighter.loifo.top bash install.sh
```

> 重复运行即原地平滑升级：保留节点密钥、面板密码、SOCKS5 参数与有效证书，并**自动将全量补齐后的 AI 域名合并生效**；脚本内置 `trap '' HUP` 且优先重启面板再重启 `sing-box`，防止代理 SSH 断连打断升级。

---

## 三、面板结构与使用

采用 **5 标签分页**（电脑端顶部导航、手机端底部 App 导航），涉及重启代理的操作均支持**自动等待重连并静默校验结果**：

* **概览**：4 项状态卡片 + 本机/SOCKS5 延迟 + SOCKS5 参数填写（支持 `IP:端口:用户:密码` 自动拆分、独立校验握手、停用代理）。
* **节点**：4 个节点 2×2 卡片，一键复制链接或显示二维码。
* **分流**：统一编辑全量 AI 分流域名与关键词，顶部支持实时域名去向查询与查看内置 YouTube 强制直连列表，保存几秒内热生效。
* **测速诊断**：出口实测（IP + Claude/ChatGPT/Gemini/YouTube）、分流诊断（带域名筛选）、运行日志。
* **系统**：Let's Encrypt 正式证书一键签发/续期与每日定时重启（带开机自检）。

---

## 四、常用命令

```bash
vps-relay info                                  # 查看面板地址、证书与节点链接
vps-relay reset-rules                           # 恢复默认全量 AI 域名
vps-relay set-upstream 'IP:端口:用户:密码'       # 设置 SOCKS5 静态 ISP
vps-relay clear-upstream                        # 停用 SOCKS5 静态 ISP
vps-relay set-domain lighter.loifo.top          # 申请/更新正式证书（--force 强制重签）
vps-relay reset-password                        # 重置面板密码
systemctl restart vps-relay-panel sb-relay      # 重启面板与 sing-box
bash install.sh uninstall                       # 卸载
```

配置文件：`/etc/vps-relay/`；程序目录：`/opt/vps-relay/`。
