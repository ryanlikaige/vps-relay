# vps-relay (V8)

单机 VPS 专用的 `sing-box` 一键部署脚本与轻量级 Web 管理面板（仅依赖 Python 3 标准库）。

核心能力：**三大代理出口（SOCKS5 静态 ISP + 另一台 VPS 的 HY2 / VLESS）各自独立开关 + 三大类业务域名独立路由 + 面板内一键在线更新（GitHub / 上传 ZIP）**。

---

## 一、三大代理模式与开关

| 代理出口 | 协议 | 默认开关 | 说明 |
| --- | --- | --- | --- |
| **本机直连** | Direct | 默认生效 | 未开启对应代理开关或分类选直连时走本机直连 |
| **SOCKS5 ISP** | SOCKS5 | 关闭 | 静态住宅 ISP 代理，支持 `IP:端口:用户:密码` 自动拆分；自动阻断命中分类的 UDP 443 (QUIC) |
| **VPS HY2** | Hysteria2 | 关闭 | 连接另一台 sing-box VPS（UDP 加速，支持订阅导入或粘贴 `hysteria2://`） |
| **VPS VLESS** | VLESS (Reality/TLS) | 关闭 | 连接另一台 sing-box VPS（TCP 稳定，支持订阅导入或粘贴 `vless://`） |

---

## 二、三大类域名与路由优先级

每一大类均可独立选择 `直连` / `SOCKS5 ISP` / `VPS HY2` / `VPS VLESS`（默认全部 `直连`）：

1. **① YouTube 全业务**（最高优先级）：YouTube 地区会员校验、API、网页/App、视频播放流、封面与头像等全部业务域名。显式前置匹配，绝不误落入第二类 Google 规则。
2. **② Google / GPT / Grok / Meta**：除去第一类 YouTube 外的全部 Google 域名（Gemini、Antigravity、Google Cloud、AI Studio、NotebookLM、IDX、账号与支付等），以及 ChatGPT/OpenAI、Grok/xAI、Meta 全部相关域名。
3. **③ Claude AI**：Claude 网页、桌面端、App、Anthropic API、Artifacts 沙盒、验证盾牌与支付全部相关域名。

分流页内置 **「更新域名清单」** 按钮：优先从远程 `domains.json` 拉取最新清单，不可达时自动用本地内置清单同步并热生效。

---

## 三、部署与后续更新

### 首次升级至 V8（二选一）

```bash
# 方式 1：覆盖 GitHub 仓库后一键升级
DOMAIN=lighter.loifo.top bash <(curl -fsSL https://raw.githubusercontent.com/ryanlikaige/vps-relay/main/install.sh)

# 方式 2：将 vps-relay-v8.zip 传至 VPS 的 /root/ 后本地升级
python3 -m zipfile -e /root/vps-relay-v8.zip /root/vps-relay && cd /root/vps-relay && DOMAIN=lighter.loifo.top bash install.sh
```

### 升级到 V8 之后的免 SSH 更新方式

进入面板 **「系统」→「面板更新」** 卡片即可直接操作（全程自动校验语法、备份旧版、失败自动回滚、平滑重启并自动重连刷新）：

* **从 GitHub 一键更新**：支持公开仓库直接拉取；若为私有仓库，填入仅具 `Contents: Read-only` 权限的 Fine-grained Token 即可（令牌仅保存在本机 `/etc/vps-relay/state.json`，前端不回显明文，支持一键清除）。
* **上传 ZIP 压缩包更新**：在电脑或手机上直接选择最新 `vps-relay-*.zip` 上传，无需经过 GitHub 与 SSH。

---

## 四、面板导航与常用命令

* **概览**：本机状态 + 三大代理开关 + SOCKS5 ISP / 另一台 VPS（含订阅导入）配置与握手校验。
* **分流**：一键更新域名清单 + 实时域名去向查询 + 三大类 4 选 1 策略卡片 + 域名编辑器。
* **节点**：4 个入站节点（2 直连 + 2 智能分流）一键复制与二维码。
* **测速诊断**：5 路出口独立实测、分流诊断与运行日志。
* **系统**：面板一键更新（GitHub / ZIP）、Let's Encrypt 正式证书、每日定时重启与开机自检。

```bash
vps-relay info                                  # 查看面板地址、节点、出口开关与三大类策略
vps-relay update-domains                        # 更新三大类域名清单并同步生效
vps-relay sync                                  # 校验并同步规则与 sing-box 配置（不重启）
vps-relay set-domain lighter.loifo.top          # 申请/更新正式证书（--force 强制重签）
vps-relay reset-password                        # 重置面板密码
bash install.sh uninstall                       # 卸载
```
