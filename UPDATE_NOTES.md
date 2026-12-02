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
