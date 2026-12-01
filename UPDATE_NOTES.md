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
