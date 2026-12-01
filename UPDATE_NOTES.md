# vps-relay v6 更新说明（YouTube 权益/地区验证走静态 ISP，视频流强制本机直连）

## 一、核心改动

1. **YouTube 控制面与视频流量彻底分离**：
   - **走 SOCKS5 静态 ISP（极小流量，解决会员后台播放/免广告/地区权益失效）**：将 YouTube API、网页、账号、订阅与支付地区验证域名全部加入默认分流规则（`DEFAULT_SUFFIXES`），并且命中规则的 UDP 443（QUIC）会自动阻断，确保 YouTube App / 浏览器稳定回落到 TCP 走静态 ISP。
   - **强制走本机直连（最高路由优先级，节省 95%+ ISP 带宽）**：`YOUTUBE_DIRECT_DOMAINS` 收窄为纯视频与媒体 CDN 域名，保证 4K 视频流、封面缩略图与频道头像全部走本机直连并保留 QUIC 加速。
2. **升级自动迁移（`RULES_VERSION = 3`）**：老版本直接运行 `install.sh` 升级即可自动把新增的 YouTube 权益域名合并进 `rules.json`，同时更新 `config.json` 路由表，无需手动点恢复默认。

---

## 二、本次 YouTube 域名分流明细

### 1. 加入 SOCKS5 静态 ISP 默认代理的 YouTube 权益与地区验证域名

* **你提供的核心域名（已全部纳入）**：
  `youtubei.googleapis.com`、`youtube.com`（覆盖 `www`/`m`/`music`/`tv`/`studio`/`accounts.youtube.com`）、`youtu.be`、`accounts.google.com`、`oauth2.googleapis.com`、`myaccount.google.com`、`pay.google.com`
* **排查补齐的关联权益/订阅/计费/客户端控制面域名（均为小流量 API，不含视频流）**：
  - `youtube.googleapis.com`：YouTube Data API v3 与订阅/账号状态接口（此前在直连列表里，已移入代理）
  - `yt.be`：YouTube 官方短链跳转与地区判定
  - `youtube-nocookie.com`：嵌入式播放器控制与地区校验
  - `youtubekids.com`、`youtubeeducation.com`：YouTube Kids / Edu 控制面（视频流仍走 `googlevideo.com` 直连）
  - `withyoutube.com`：YouTube Premium 会员权益与资格页面
  - `payments.google.com`、`payments-pa.googleapis.com`：Google Payments 订阅状态与账单地区校验核心接口
  - `play.google.com`、`play-fe.googleapis.com`、`android.clients.google.com`：Android / Google TV（如电视盒子）端 YouTube & YouTube Music 会员权益与 Play 计费核验（大体积 APK 下载走 `gvt1.com`，不会经过代理）
  - *注：`jnn-pa.googleapis.com`（BotGuard / PoToken 播放防风控校验）此前已在默认列表中，继续保留走静态 ISP。*

### 2. 强制走本机直连的 YouTube 大流量媒体域名（不走 SOCKS5）

| 域名 | 流量类型 |
| --- | --- |
| `googlevideo.com` | **核心视频与音频流 CDN**（`rr*---sn-*.googlevideo.com` 等，占 95%+ 带宽） |
| `ytimg.com`、`ytimg.l.google.com` | 视频封面图、进度条预览图、静态媒体 |
| `yt3.ggpht.com`、`yt4.ggpht.com`、`yt3.googleusercontent.com` | 频道头像、横幅等图片 CDN（优先级高于 `googleusercontent.com`） |
| `ytstatic.l.google.com` | YouTube 静态资源 CDN（优先级高于 `google.com`） |

---

## 三、部署 / 升级

* **覆盖 GitHub 后一键升级**：
  ```bash
  DOMAIN=lighter.loifo.top bash <(curl -fsSL https://raw.githubusercontent.com/ryanlikaige/vps-relay/main/install.sh)
  ```
* **本地上传 `vps-relay-v6.zip` 到 `/root/` 后升级**：
  ```bash
  python3 -m zipfile -e /root/vps-relay-v6.zip /root/vps-relay && cd /root/vps-relay && DOMAIN=lighter.loifo.top bash install.sh
  ```

> **生效提示**：升级完成后，手机/电视端 YouTube App 建议彻底划掉后台重新打开一次，刷新本地缓存的会员权益与地区会话；在面板「测速诊断 → 分流诊断」开启诊断后，可实测看到 `youtubei.googleapis.com` 走 `静态ISP`、而 `rr*.googlevideo.com` 走 `本机直连`。

---

# vps-relay v5 更新说明

## v5 修复内容（手机端分流页适配）

1. **修复手机端顶部说明文字被挤压成竖条**：重构分流页顶部为响应式容器（`.rules-top` / `.match-box`），电脑端保持左右排版，手机端（≤768px）自动切换为上下堆叠，查询输入框占满整行宽度。
2. **修复长域名查询结果撑破屏幕**：允许 `#matchOut` 命中提示标签自动换行并限制最大宽度，同时为页面开启 `overflow-x: clip`（兼容顶部粘性导航），消除手机端横向溢出。
3. **优化手机端输入框高度与换行展示**：
   - 移除 `textarea` 内联 `min-height: 320px`，改为响应式高度（手机端域名后缀框 `220px`、关键词框 `110px`，减少手机端滑动距离）。
   - 为内置 YouTube 强制直连域名列表添加 `white-space: pre-line`，逐行清晰展示。
   - 同步优化分流页操作按钮区与诊断筛选框在手机端的换行排版。

## 部署 / 升级

* **覆盖 GitHub 后一键升级**：
  ```bash
  DOMAIN=lighter.loifo.top bash <(curl -fsSL https://raw.githubusercontent.com/ryanlikaige/vps-relay/main/install.sh)
  ```
* **本地上传 `vps-relay-v5.zip` 到 `/root/` 后升级**：
  ```bash
  python3 -m zipfile -e /root/vps-relay-v5.zip /root/vps-relay && cd /root/vps-relay && DOMAIN=lighter.loifo.top bash install.sh
  ```

升级完成后，手机浏览器下拉强刷或清除当前站点缓存即可看到修复后的页面。

---

# vps-relay v4 更新说明

## 一、核心改动

1. **分流页面去分类化**：移除所有按 AI 区分的一键预设卡片与子标签，默认直接启用全量 AI 域名列表，进入「分流」页即可直接查看/增删域名、实时查询域名去向、查看内置 YouTube 强制直连列表。
2. **升级自动补全规则**：新增 `rules_version = 2` 自动迁移机制；老版本运行 `install.sh` 升级后会自动将本次补全的全部域名合并进现有配置（保留你的自定义域名，同时自动剔除误加的 YouTube 域名），无需手动点恢复默认。
3. **YouTube 强直连加固**：由于本次默认规则纳入了 `google.com`、`googleapis.com`、`gstatic.com`、`googleusercontent.com`，同步将 YouTube 强制直连规则扩充至 16 个域名（补齐 `yt3.googleusercontent.com`、`yt4.ggpht.com`、`youtube.googleapis.com`、`wide-youtube.l.google.com`、`youtube-ui.l.google.com`、`ytstatic.l.google.com`、`youtubekids.com`、`youtubeeducation.com`），且位于 `sing-box` 路由表最前，确保 YouTube 视频、封面、头像和 API 全部走本机直连不耗 ISP 流量。

---

## 二、在提供列表基础上补全的缺失域名

完整保留你提供的全部 89 个域名，并额外排查补齐了以下导致登录白屏、风控、语音/沙盒异常或支付失败的关键缺失域名：

| 类别 | 本次补齐的域名 | 作用说明 |
| --- | --- | --- |
| **Claude / Anthropic** | `claude.site` | Claude Artifacts 公开分享与预览沙盒 |
| **ChatGPT / OpenAI** | `funcaptcha.com`、`livekit.cloud`、`identrust.com`、`openaicom-api-bdcpf8c6d2e9atf6.z01.azurefd.net`、`openaicomproductionae4b.blob.core.windows.net`、`production-openaicom-storage.azureedge.net` | Arkose/FunCaptcha 人机验证、ChatGPT 语音模式 WebRTC、App 证书校验、OpenAI Azure 静态与上传资源 |
| **Google AI / Gemini / Antigravity / IDX** | `ai.studio`、`antigravity.google`、`codeassist.google`、`google.dev`、`google.ai`、`colab.google`、`g.co`、`recaptcha.net`、`cloudworkstations.dev`、`usercontent.goog`、`pki.goog` | AI Studio 短域、Antigravity / Code Assist / Colab、IDX & Firebase Studio 云端工作区与内容沙盒、reCAPTCHA 独立验证域 |
| **Meta AI** | `static.xx.fbcdn.net` | Meta AI 网页静态资源（不含高流量的 FB/IG 视频 CDN） |
| **美区 Apple ID** | `cdn-apple.com`、`apple-cloudkit.com`、`icloud-content.com`、`aaplimg.com` | Apple ID 登录验证页静态资源与 iCloud 同步，防止注册/登录白屏或风控 |
| **支付与 IP 纯净度检测** | `stripe.network`、`ipify.org`、`whoer.net`、`ipleak.net`、`ping0.cc` | Stripe 支付风控与 3DS 校验核心域、常用 IP/DNS 泄漏与纯净度检测站点 |
| **其他主流轻量 AI** | `perplexity.ai`、`pplx.ai`、`poe.com`、`cursor.sh`、`cursor.com`、`cursorapi.com`、`copilot.microsoft.com`、`mistral.ai` | Perplexity、Poe、Cursor、Microsoft Copilot、Mistral（未纳入 HuggingFace 等大模型下载站以节省 ISP 流量） |

---

## 三、部署 / 升级命令

* **覆盖 GitHub 后一键升级**：
  ```bash
  DOMAIN=lighter.loifo.top bash <(curl -fsSL https://raw.githubusercontent.com/ryanlikaige/vps-relay/main/install.sh)
  ```
* **本地上传 `vps-relay-v4.zip` 到 `/root/` 后升级**：
  ```bash
  python3 -m zipfile -e /root/vps-relay-v4.zip /root/vps-relay && cd /root/vps-relay && DOMAIN=lighter.loifo.top bash install.sh
  ```

升级后浏览器按 `Ctrl + F5`（手机端下拉刷新）即可加载新版界面。
