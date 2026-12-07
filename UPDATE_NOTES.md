# vps-relay V9 更新说明

## 一、本次修复与优化（解决 Android / 小米平板 Gemini App 无法访问）

1. **修复跨分类优先级干扰（核心问题）**：
   - 将原先误放在高优先级 **① YouTube** 分类下的 Google 全系共用 BotGuard 风控校验域 `jnn-pa.googleapis.com` 与泛头像域 `ggpht.com` 移出 YouTube（YouTube 内继续保留专属的 `yt3.ggpht.com`、`yt4.ggpht.com`）。
   - 当 ① YouTube 设为直连且直连出口不支持 Gemini 时，Android 端 Gemini / Google App 的风控校验请求不再被拦截到直连出口。
2. **补齐移动端 Gemini / Google App 接口域名**：
   - 在 **② Google & AI** 分类中补全 `jnn-pa.googleapis.com`、`ggpht.com`、`assistant-s3.googleapis.com`、`scone-pa.clients6.google.com`、`people-pa.googleapis.com`、`android.googleapis.com`。
3. **升级自动迁移，无需手动改规则**：
   - 新增 `DOMAINS_VERSION = 9` 自动迁移机制：升级至 V9 后首次同步会自动将 `jnn-pa.googleapis.com` 与 `ggpht.com` 从现有 YouTube 规则中清理并合并至 Google & AI（保留你的自定义域名与代理策略不变）。
   - 同时优化「更新域名清单」的合并逻辑，后续点击一键更新时也不会再将已迁出的域名带回 YouTube。
4. **全代理模式阻断 AI 分类 UDP 443 (QUIC)**：
   - 当 **② Google & AI** 或 **③ Claude AI** 启用任意代理（SOCKS5 ISP / VPS HY2 / VPS VLESS）时，均自动在 `sing-box` 路由层阻断对应分类的 UDP 443，迫使 Android Cronet 稳定回落至 TCP TLS 1.3，避免双跳代理下 QUIC 漏流或握手超时；① YouTube 在直连与 HY2/VLESS 模式下依然完整保留 QUIC。

## 二、升级方法

* **方式 1（V8 面板直接传包，最快捷）**：打开面板 **系统 → 面板更新 → 上传 ZIP 压缩包更新**，选择 `vps-relay-v9.zip` 点击「上传 ZIP 并更新」，等待自动重连刷新即可。
* **方式 2（GitHub 同步）**：将压缩包内全部文件覆盖推送到 `ryanlikaige/vps-relay` 的 `main` 分支后，在面板点击 **从 GitHub 一键更新**（或 SSH 执行一键安装命令）。

> **平板端生效提示**：升级完成后，在小米平板 8 的 **设置 → 应用设置 → 应用管理** 中对 **Google** 和 **Gemini** 执行「强行停止 → 清除全部数据」，再重新打开 Gemini App 即可刷新本地锁区缓存。

---

# vps-relay V8 更新说明

## 本次新增（面板内双通道一键更新）

1. **从 GitHub 一键更新（`POST /api/panel/update-github`）**：
   - 面板「系统」页顶部新增 **「面板更新」** 卡片，支持配置 GitHub 仓库与分支（默认 `ryanlikaige/vps-relay@main`）。
   - 公开仓库留空令牌直接拉取；私有仓库支持填入带 `Contents: Read-only` 权限的 Fine-grained Token，令牌仅落盘于本机 `/etc/vps-relay/state.json`（`0600` 权限），接口绝不回传明文，并支持一键清除令牌。
2. **上传 ZIP 压缩包一键更新（`POST /api/panel/update-zip`）**：
   - 支持电脑与手机浏览器直接选取 `vps-relay-*.zip` 上传更新，免去操作 GitHub 与登录 SSH 的步骤。
   - 后端兼容顶层 `panel/` 结构与单层嵌套目录结构，内置 Zip Slip / 路径穿越防护与体积上限（上传 20 MB / 解压 30 MB）。
3. **零变砖校验与无感平滑重启**：
   - 替换前自动校验 `app.py` Python 语法、`index.html` 完整性与 `domains.json` 结构，自动备份当前面板到 `/etc/vps-relay/backups/panel-prev/`。
   - 替换后自动运行新版 `app.py sync` 完成状态迁移与 `sing-box check` 校验，任何环节失败立即自动回滚旧版面板。
   - 若 `config.json` 未变更，仅非阻塞重启 `vps-relay-panel`（不中断 `sb-relay` 代理连接）；前端自动等待重连并带时间戳强制刷新加载新版 UI。

## 升级方式

本次先通过原方式升级到 V8（二选一），以后即可直接在面板「系统」页一键更新：

* **GitHub 升级**（确保仓库根目录有 `install.sh`、`domains.json`，`panel/` 内有 `app.py`、`index.html`）：
  ```bash
  DOMAIN=lighter.loifo.top bash <(curl -fsSL https://raw.githubusercontent.com/ryanlikaige/vps-relay/main/install.sh)
  ```
* **本地上传 `vps-relay-v8.zip` 到 `/root/` 升级**：
  ```bash
  python3 -m zipfile -e /root/vps-relay-v8.zip /root/vps-relay && cd /root/vps-relay && DOMAIN=lighter.loifo.top bash install.sh
  ```
