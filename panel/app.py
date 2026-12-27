#!/usr/bin/env python3
"""vps-relay V10 管理面板与命令行工具（仅依赖 Python 3 标准库）。

用法:
  app.py init                  首次安装时生成节点密钥、端口、默认三大类域名和面板密码
  app.py serve                 运行管理面板
  app.py apply                 按 state.json 重新生成 sing-box 配置并重启
  app.py sync                  仅同步规则与校验生成 config.json（不重启服务）
  app.py info                  显示面板地址、证书状态、节点链接、出口开关与分流策略
  app.py reset-password        重置面板密码
  app.py update-domains [URL]  更新三大类域名清单并同步分流规则
  app.py reset-rules           将三大类域名重置为内置默认清单（策略保持不变）
  app.py set-quic <模式>       设置 QUIC (UDP 443) 拦截模式：all|smart|custom|off
  app.py set-upstream <SOCKS5> 设置 SOCKS5 静态 ISP 代理参数
  app.py set-vps-hy2 <hy2://>  设置另一台 VPS 的 Hysteria2 节点链接
  app.py set-vps-vless <vless://> 设置另一台 VPS 的 VLESS 节点链接
  app.py clear-upstream [isp|vps_hy2|vps_vless]  清除指定上游出口配置
  app.py set-domain <域名> [--force]  给面板和 Hysteria2 申请/续期正式证书
  app.py cert-status           查看当前 HTTPS 证书状态
"""
import base64
import hashlib
import hmac
import http.server
import io
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import zipfile

ETC = os.environ.get("VPS_RELAY_ETC", "/etc/vps-relay")
OPT = os.environ.get("VPS_RELAY_OPT", "/opt/vps-relay")
STATE = os.path.join(ETC, "state.json")
CONFIG = os.path.join(ETC, "config.json")
BACKUPS = os.path.join(ETC, "backups")
SINGBOX = os.path.join(OPT, "bin", "sing-box")
PANEL_DIR = os.path.dirname(os.path.abspath(__file__))
INDEX_HTML = os.path.join(PANEL_DIR, "index.html")
LOCAL_DOMAINS_FILE = os.path.join(PANEL_DIR, "domains.json")
SERVICE = "sb-relay"

PANEL_VERSION = "V10"
DOMAINS_VERSION = 9
SCHEMA_VERSION = 7
DEFAULT_REPO = "ryanlikaige/vps-relay"
DEFAULT_BRANCH = "main"
DEFAULT_DOMAINS_URL = "https://raw.githubusercontent.com/ryanlikaige/vps-relay/main/domains.json"
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_EXTRACT_BYTES = 30 * 1024 * 1024

CATEGORY_ORDER = ("youtube", "google_ai", "claude")
CATEGORY_META = {
    "youtube": {
        "name": "YouTube 全业务",
        "short": "① YouTube",
        "desc": "YouTube 地区会员校验、登录接口、网页/App、视频播放流、封面与频道头像等专属业务域名（不含 Google 共用风控域）",
    },
    "google_ai": {
        "name": "Google / GPT / Grok / Meta",
        "short": "② Google & AI",
        "desc": "除去 YouTube 外的所有 Google 域名（Gemini、Antigravity、Google Cloud、AI Studio 等），以及 GPT、Grok、Meta 全部相关域名",
    },
    "claude": {
        "name": "Claude AI",
        "short": "③ Claude AI",
        "desc": "Claude 网页、桌面端、App、Anthropic API、Artifacts 沙盒、验证盾牌与支付全部相关域名",
    },
}

UPSTREAM_KEYS = ("isp", "vps_hy2", "vps_vless")
VALID_MODES = ("direct", "isp", "vps_hy2", "vps_vless")
OUTBOUND_TAG = {
    "direct": "direct",
    "isp": "to-isp",
    "vps_hy2": "to-vps-hy2",
    "vps_vless": "to-vps-vless",
}
MODE_LABEL = {
    "direct": "本机直连",
    "isp": "SOCKS5 ISP",
    "vps_hy2": "VPS HY2",
    "vps_vless": "VPS VLESS",
}

VALID_QUIC_MODES = ("all", "smart", "custom", "off")
QUIC_MODE_LABEL = {
    "all": "全局拦截",
    "smart": "智能默认",
    "custom": "指定网站",
    "off": "不拦截",
}
DEFAULT_QUIC_BLOCK = {
    "mode": "all",
    "categories": ["google_ai", "claude"],
    "domains": [],
}

DEFAULT_CATEGORIES = {
    "youtube": {
        "name": "YouTube 全业务",
        "desc": "YouTube 地区会员校验、登录接口、网页/App、视频播放流、封面与频道头像等专属业务域名（不含 Google 共用风控域）",
        "domain_suffix": [
            "youtube.com",
            "youtu.be",
            "yt.be",
            "youtubei.googleapis.com",
            "youtube.googleapis.com",
            "googlevideo.com",
            "ytimg.com",
            "ytimg.l.google.com",
            "yt3.ggpht.com",
            "yt4.ggpht.com",
            "yt3.googleusercontent.com",
            "yt.googleusercontent.com",
            "ytstatic.l.google.com",
            "wide-youtube.l.google.com",
            "youtube-ui.l.google.com",
            "youtube-nocookie.com",
            "youtubekids.com",
            "youtubeeducation.com",
            "withyoutube.com"
        ],
        "domain_keyword": []
    },
    "google_ai": {
        "name": "Google / GPT / Grok / Meta",
        "desc": "除去 YouTube 外的所有 Google 域名（Gemini、Antigravity、Google Cloud、AI Studio 等），以及 GPT、Grok、Meta 全部相关域名",
        "domain_suffix": [
            "google.com",
            "googleapis.com",
            "gstatic.com",
            "googleusercontent.com",
            "withgoogle.com",
            "google.ai",
            "google.dev",
            "g.co",
            "goo.gl",
            "pki.goog",
            "usercontent.goog",
            "gvt1.com",
            "gvt2.com",
            "gcp.gvt2.com",
            "1e100.net",
            "gemini.google",
            "gemini.google.com",
            "bard.google.com",
            "aistudio.google.com",
            "makersuite.google.com",
            "ai.studio",
            "ai.google",
            "ai.google.dev",
            "antigravity.google",
            "codeassist.google",
            "notebooklm.google",
            "notebooklm.google.com",
            "labs.google",
            "labs.google.com",
            "deepmind.google",
            "deepmind.com",
            "jules.google",
            "jules.google.com",
            "opal.google",
            "opal.withgoogle.com",
            "stitch.withgoogle.com",
            "colab.google",
            "idx.google.com",
            "idx.dev",
            "firebase.studio",
            "firebase.google.com",
            "firebaseio.com",
            "firebaseapp.com",
            "web.app",
            "cloud.google.com",
            "cloudworkstations.dev",
            "run.app",
            "appspot.com",
            "googlesource.com",
            "googlecloud.com",
            "generativelanguage.googleapis.com",
            "proactivebackend-pa.googleapis.com",
            "robinfrontend-pa.googleapis.com",
            "alkalimakersuite-pa.clients6.google.com",
            "alkalicore-pa.clients6.google.com",
            "geller-pa.googleapis.com",
            "assistant-s3-pa.googleapis.com",
            "aisandbox-pa.googleapis.com",
            "tailwind-pa.googleapis.com",
            "waa-pa.googleapis.com",
            "waa-pa.clients6.google.com",
            "signaler-pa.clients6.google.com",
            "cloudaicompanion-pa.googleapis.com",
            "cloudcode-pa.googleapis.com",
            "daily-cloudcode-pa.googleapis.com",
            "clients6.google.com",
            "accounts.google.com",
            "oauth2.googleapis.com",
            "myaccount.google.com",
            "pay.google.com",
            "payments.google.com",
            "payments-pa.googleapis.com",
            "play.google.com",
            "play-fe.googleapis.com",
            "android.clients.google.com",
            "www.google.com",
            "ogs.google.com",
            "fonts.gstatic.com",
            "www.gstatic.com",
            "lh3.googleusercontent.com",
            "recaptcha.net",
            "gmail.com",
            "googlemail.com",
            "openai.com",
            "chatgpt.com",
            "chat.com",
            "ai.com",
            "oaistatic.com",
            "oaiusercontent.com",
            "sora.com",
            "openaiapi-site.azureedge.net",
            "openaicom.imgix.net",
            "openaicom-api-bdcpf8c6d2e9atf6.z01.azurefd.net",
            "openaicomproductionae4b.blob.core.windows.net",
            "production-openaicom-storage.azureedge.net",
            "auth0.com",
            "arkoselabs.com",
            "funcaptcha.com",
            "livekit.cloud",
            "identrust.com",
            "grok.com",
            "x.ai",
            "xai.com",
            "meta.ai",
            "meta.com",
            "ai.meta.com",
            "llama.com",
            "metademolab.com",
            "fbaipublicfiles.com",
            "static.xx.fbcdn.net",
            "facebook.com",
            "fb.com",
            "fb.me",
            "fb.watch",
            "fbcdn.net",
            "facebook.net",
            "fbsbx.com",
            "messenger.com",
            "m.me",
            "instagram.com",
            "cdninstagram.com",
            "ig.me",
            "threads.net",
            "threads.com",
            "whatsapp.com",
            "whatsapp.net",
            "wa.me",
            "oculus.com",
            "oculuscdn.com",
            "challenges.cloudflare.com",
            "stripe.com",
            "stripecdn.com",
            "stripe.network",
            "statsigapi.net",
            "statsig.com",
            "featuregates.org",
            "jnn-pa.googleapis.com",
            "ggpht.com",
            "assistant-s3.googleapis.com",
            "scone-pa.clients6.google.com",
            "people-pa.googleapis.com",
            "android.googleapis.com"
        ],
        "domain_keyword": []
    },
    "claude": {
        "name": "Claude AI",
        "desc": "Claude 网页、桌面端、App、Anthropic API、Artifacts 沙盒、验证盾牌与支付全部相关域名",
        "domain_suffix": [
            "claude.ai",
            "claude.com",
            "anthropic.com",
            "claudeusercontent.com",
            "clau.de",
            "claude.site",
            "servd-anthropic-website.b-cdn.net",
            "challenges.cloudflare.com",
            "hcaptcha.com",
            "stripe.com",
            "stripecdn.com",
            "stripe.network",
            "statsigapi.net",
            "statsig.com",
            "featuregates.org",
            "intercom.io",
            "intercomcdn.com"
        ],
        "domain_keyword": []
    }
}

MOVED_FROM_YOUTUBE = ("jnn-pa.googleapis.com", "ggpht.com")

lock = threading.Lock()


def rule_file(cat_id):
    return os.path.join(ETC, "rules-%s.json" % cat_id)


def _builtin_catalog():
    if os.path.exists(LOCAL_DOMAINS_FILE):
        try:
            with open(LOCAL_DOMAINS_FILE, encoding="utf-8") as f:
                data = json.load(f)
            cats = data.get("categories") or {}
            if all(k in cats for k in CATEGORY_ORDER):
                return {
                    k: {
                        "domain_suffix": list(dict.fromkeys(cats[k].get("domain_suffix") or [])),
                        "domain_keyword": list(dict.fromkeys(cats[k].get("domain_keyword") or [])),
                    }
                    for k in CATEGORY_ORDER
                }
        except Exception:  # noqa: BLE001
            pass
    return {
        k: {
            "domain_suffix": list(DEFAULT_CATEGORIES[k]["domain_suffix"]),
            "domain_keyword": list(DEFAULT_CATEGORIES[k]["domain_keyword"]),
        }
        for k in CATEGORY_ORDER
    }


# ---------------------------------------------------------------- 存储与迁移

def _used_ports(state):
    used = {state["panel"]["port"]}
    for n in state.get("inbounds", {}).values():
        if isinstance(n, dict) and n.get("port"):
            used.add(n["port"])
    for p in state.get("probe", {}).values():
        if isinstance(p, int):
            used.add(p)
    return used


def load_state():
    with open(STATE, encoding="utf-8") as f:
        state = json.load(f)
    changed = False
    rules_changed = False

    ib = state["inbounds"]
    if "smart_hy2" not in ib:
        ib["smart_hy2"] = {"port": pick_port("SMART_HY2_PORT", _used_ports(state)), "password": secrets.token_urlsafe(16)}
        changed = True

    probe = state.setdefault("probe", {})
    if "isp" not in probe:
        if "b" in probe:
            probe["isp"] = probe.pop("b")
        else:
            probe["isp"] = pick_port("", _used_ports(state))
        changed = True
    for pk in ("vps_hy2", "vps_vless", "smart"):
        if pk not in probe:
            probe[pk] = pick_port("", _used_ports(state))
            changed = True

    # 迁移到 V7 多出口 + 开关 + 三大类架构
    if state.get("schema_version", 0) < SCHEMA_VERSION or "upstreams" not in state or "categories" not in state:
        old_up = state.get("upstream")
        old_socks = None
        if isinstance(old_up, dict) and (old_up.get("outbound") or {}).get("type") == "socks":
            old_socks = old_up["outbound"]

        ups = state.get("upstreams") or {}
        if "isp" not in ups:
            # 默认关闭开关（保留已有 SOCKS5 参数不丢失），符合“每种代理模式都设置开关，默认直连”
            ups["isp"] = {"enabled": False, "outbound": old_socks}
        if "vps_hy2" not in ups:
            ups["vps_hy2"] = {"enabled": False, "link": "", "name": "", "outbound": None}
        if "vps_vless" not in ups:
            ups["vps_vless"] = {"enabled": False, "link": "", "name": "", "outbound": None}
        state["upstreams"] = ups

        state.setdefault("vps_sub", {"url": "", "updated_at": "", "hy2_nodes": [], "vless_nodes": []})

        catalog = _builtin_catalog()
        cats = state.get("categories") or {}
        for cid in CATEGORY_ORDER:
            if cid not in cats:
                cats[cid] = {
                    "mode": "direct",
                    "domain_suffix": list(catalog[cid]["domain_suffix"]),
                    "domain_keyword": list(catalog[cid]["domain_keyword"]),
                }
            else:
                if cats[cid].get("mode") not in VALID_MODES:
                    cats[cid]["mode"] = "direct"
                cats[cid].setdefault("domain_suffix", list(catalog[cid]["domain_suffix"]))
                cats[cid].setdefault("domain_keyword", [])
        state["categories"] = cats

        state.setdefault("domains_source", {
            "url": DEFAULT_DOMAINS_URL,
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "last_origin": "builtin",
        })
        state["schema_version"] = SCHEMA_VERSION
        changed = True
        rules_changed = True

    if "panel_update" not in state:
        state["panel_update"] = {
            "repo": DEFAULT_REPO,
            "branch": DEFAULT_BRANCH,
            "token": "",
            "updated_at": "",
            "last_source": "",
        }
        changed = True

    # V10 自动迁移：初始化可配置的 QUIC (UDP 443) 拦截规则，默认全局拦截
    if not isinstance(state.get("quic_block"), dict):
        state["quic_block"] = {
            "mode": DEFAULT_QUIC_BLOCK["mode"],
            "categories": list(DEFAULT_QUIC_BLOCK["categories"]),
            "domains": list(DEFAULT_QUIC_BLOCK["domains"]),
        }
        changed = True
    else:
        qb = state["quic_block"]
        if qb.get("mode") not in VALID_QUIC_MODES:
            qb["mode"] = DEFAULT_QUIC_BLOCK["mode"]
            changed = True
        if not isinstance(qb.get("categories"), list):
            qb["categories"] = list(DEFAULT_QUIC_BLOCK["categories"])
            changed = True
        else:
            norm_cats = [c for c in CATEGORY_ORDER if c in qb["categories"]]
            if norm_cats != qb["categories"]:
                qb["categories"] = norm_cats
                changed = True
        if not isinstance(qb.get("domains"), list):
            qb["domains"] = []
            changed = True

    # V9 自动迁移：将误放在 YouTube 的 Google 共用风控/头像域名移回 Google & AI，并补齐移动端 Gemini 接口
    if state.get("domains_version", 0) < DOMAINS_VERSION:
        catalog = _builtin_catalog()
        yt_cat = state["categories"]["youtube"]
        gg_cat = state["categories"]["google_ai"]
        yt_cat["domain_suffix"] = [
            d for d in (yt_cat.get("domain_suffix") or [])
            if d not in MOVED_FROM_YOUTUBE
        ]
        yt_set = set(yt_cat["domain_suffix"])
        gg_suf = [d for d in (gg_cat.get("domain_suffix") or []) if d not in yt_set]
        for d in catalog["google_ai"]["domain_suffix"]:
            if d not in gg_suf and d not in yt_set:
                gg_suf.append(d)
        gg_cat["domain_suffix"] = gg_suf
        state["domains_version"] = DOMAINS_VERSION
        changed = True
        rules_changed = True

    # 确保所有规则文件存在
    if not all(os.path.exists(rule_file(c)) for c in CATEGORY_ORDER):
        rules_changed = True

    if changed:
        save_state(state)
    if rules_changed:
        write_rules(state)
    return state


def write_json(path, data, mode=0o600):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def save_state(state):
    write_json(STATE, state)


def backup(path):
    if not os.path.exists(path):
        return
    os.makedirs(BACKUPS, exist_ok=True)
    name = "%s.%s" % (os.path.basename(path), time.strftime("%Y%m%d-%H%M%S"))
    shutil.copy2(path, os.path.join(BACKUPS, name))
    olds = sorted(f for f in os.listdir(BACKUPS) if f.startswith(os.path.basename(path) + "."))
    for f in olds[:-20]:
        os.remove(os.path.join(BACKUPS, f))


def run(cmd, timeout=30):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr).strip()


# ---------------------------------------------------------------- 代理协议解析（SOCKS5 / HY2 / VLESS / 订阅）

def _q(params, *names, default=""):
    for n in names:
        v = params.get(n)
        if v and v[0] != "":
            return v[0]
    return default


def _truthy(v):
    return str(v).lower() in ("1", "true", "yes")


def _transport(net, host, path, service_name):
    if net == "ws":
        t = {"type": "ws", "path": path or "/"}
        m = re.search(r"[?&]ed=(\d+)", path or "")
        if m:
            t["path"] = re.sub(r"[?&]ed=\d+", "", path) or "/"
            t["max_early_data"] = int(m.group(1))
            t["early_data_header_name"] = "Sec-WebSocket-Protocol"
        if host:
            t["headers"] = {"Host": host}
        return t
    if net == "grpc":
        return {"type": "grpc", "service_name": service_name or path or ""}
    if net in ("http", "h2"):
        t = {"type": "http", "path": path or "/"}
        if host:
            t["host"] = [host]
        return t
    if net == "httpupgrade":
        t = {"type": "httpupgrade", "path": path or "/"}
        if host:
            t["host"] = host
        return t
    return None


def _parse_bare_socks5(raw):
    """解析 IP:端口:用户名:密码 / IP:端口 / 用户名:密码@IP:端口 格式为 SOCKS5 出站。"""
    clean = raw.split("#", 1)[0].strip()
    if "@" in clean:
        return parse_socks5("socks5://" + clean)
    m6 = re.match(r"^\[([^\]]+)\]:(\d+)(?::([^:]*):(.*))?$", clean)
    if m6:
        host, port, user, pw = m6.group(1), int(m6.group(2)), m6.group(3), m6.group(4)
        if not (1 <= port <= 65535):
            raise ValueError("端口超出范围")
        ob = {"type": "socks", "server": host, "server_port": port, "version": "5"}
        if user:
            ob["username"] = user
        if pw is not None and pw != "":
            ob["password"] = pw
        return ob
    parts = clean.split(":", 3)
    if len(parts) == 2 and parts[1].isdigit():
        port = int(parts[1])
        if not parts[0] or not (1 <= port <= 65535):
            raise ValueError("地址或端口格式不对")
        return {"type": "socks", "server": parts[0].strip(), "server_port": port, "version": "5"}
    if len(parts) == 4 and parts[1].isdigit():
        port = int(parts[1])
        if not parts[0] or not (1 <= port <= 65535):
            raise ValueError("地址或端口格式不对")
        ob = {"type": "socks", "server": parts[0].strip(), "server_port": port, "version": "5"}
        if parts[2]:
            ob["username"] = parts[2]
        if parts[3]:
            ob["password"] = parts[3]
        return ob
    raise ValueError("无法识别的 SOCKS5 代理格式，请填写 IP:端口:用户名:密码 或 socks5:// 链接")


def parse_socks5(link):
    """仅解析 SOCKS5 静态 ISP 代理参数，转为 sing-box 出站配置。"""
    link = link.strip()
    if not link:
        raise ValueError("请输入 SOCKS5 静态 ISP 代理参数")
    if "://" not in link:
        return _parse_bare_socks5(link)

    scheme = link.split("://", 1)[0].lower()
    if scheme not in ("socks", "socks5", "socks5h"):
        raise ValueError("SOCKS5 模块仅支持 socks5:// 或 IP:端口:用户名:密码 格式")

    u = urllib.parse.urlsplit(link)
    host, port = u.hostname, u.port
    if not host or not port:
        raise ValueError("链接里缺少代理 IP 或端口")
    user = urllib.parse.unquote(u.username or "")
    pw = urllib.parse.unquote(u.password or "") if u.password is not None else None

    ob = {"type": "socks", "server": host, "server_port": port, "version": "5"}
    if user:
        ob["username"] = user
    if pw is not None and pw != "":
        ob["password"] = pw
    return ob


def parse_hy2_link(link):
    """解析 hysteria2:// 或 hy2:// 链接，返回 (outbound_dict, remark_name)。"""
    link = link.strip()
    if not link:
        raise ValueError("请输入 Hysteria2 节点链接")
    scheme = link.split("://", 1)[0].lower() if "://" in link else ""
    if scheme not in ("hysteria2", "hy2"):
        raise ValueError("Hysteria2 链接必须以 hysteria2:// 或 hy2:// 开头")
    u = urllib.parse.urlsplit(link)
    host, port = u.hostname, u.port
    if not host or not port:
        raise ValueError("Hysteria2 链接缺少服务器地址或端口")
    user = urllib.parse.unquote(u.username or "")
    pw = urllib.parse.unquote(u.password) if u.password is not None else None
    password = user if pw is None else "%s:%s" % (user, pw)
    if not password:
        raise ValueError("Hysteria2 链接缺少认证密码")
    p = urllib.parse.parse_qs(u.query)
    sni = _q(p, "sni", "peer", default=host)
    insecure = _truthy(_q(p, "insecure", "allowInsecure", "allow_insecure"))
    alpn_raw = _q(p, "alpn", default="h3")
    alpn = [x.strip() for x in alpn_raw.split(",") if x.strip()] or ["h3"]
    ob = {
        "type": "hysteria2",
        "server": host,
        "server_port": int(port),
        "password": password,
        "tls": {"enabled": True, "server_name": sni, "alpn": alpn},
    }
    if insecure:
        ob["tls"]["insecure"] = True
    obfs = _q(p, "obfs")
    if obfs and obfs.lower() != "none":
        ob["obfs"] = {"type": obfs, "password": _q(p, "obfs-password", "obfs_password")}
    up_mbps = _q(p, "upmbps", "up")
    down_mbps = _q(p, "downmbps", "down")
    if up_mbps.isdigit() and int(up_mbps) > 0:
        ob["up_mbps"] = int(up_mbps)
    if down_mbps.isdigit() and int(down_mbps) > 0:
        ob["down_mbps"] = int(down_mbps)
    name = urllib.parse.unquote(u.fragment or "").strip() or ("%s:%d" % (host, port))
    return ob, name


def parse_vless_link(link):
    """解析 vless:// 链接（支持 Reality / TLS / WS / gRPC / HTTPUpgrade），返回 (outbound_dict, remark_name)。"""
    link = link.strip()
    if not link:
        raise ValueError("请输入 VLESS 节点链接")
    scheme = link.split("://", 1)[0].lower() if "://" in link else ""
    if scheme != "vless":
        raise ValueError("VLESS 链接必须以 vless:// 开头")
    u = urllib.parse.urlsplit(link)
    host, port = u.hostname, u.port
    if not host or not port:
        raise ValueError("VLESS 链接缺少服务器地址或端口")
    uuid = urllib.parse.unquote(u.username or "").strip()
    if not uuid:
        raise ValueError("VLESS 链接缺少 UUID")
    p = urllib.parse.parse_qs(u.query)
    ob = {
        "type": "vless",
        "server": host,
        "server_port": int(port),
        "uuid": uuid,
        "packet_encoding": "xudp",
    }
    flow = _q(p, "flow")
    if flow:
        ob["flow"] = flow
    security = _q(p, "security", default="none").lower()
    sni = _q(p, "sni", "peer", default=host)
    insecure = _truthy(_q(p, "insecure", "allowInsecure", "allow_insecure"))
    if security in ("tls", "reality"):
        tls = {"enabled": True, "server_name": sni}
        if insecure and security != "reality":
            tls["insecure"] = True
        fp = _q(p, "fp")
        if fp or security == "reality":
            tls["utls"] = {"enabled": True, "fingerprint": fp or "chrome"}
        alpn_raw = _q(p, "alpn")
        if alpn_raw:
            alpn = [x.strip() for x in alpn_raw.split(",") if x.strip()]
            if alpn:
                tls["alpn"] = alpn
        if security == "reality":
            pbk = _q(p, "pbk")
            if not pbk:
                raise ValueError("VLESS Reality 链接缺少 pbk（公钥）")
            tls["reality"] = {
                "enabled": True,
                "public_key": pbk,
                "short_id": _q(p, "sid", default=""),
            }
        ob["tls"] = tls
    net = _q(p, "type", default="tcp").lower()
    t = _transport(net, _q(p, "host"), _q(p, "path"), _q(p, "serviceName", "service_name"))
    if t:
        ob["transport"] = t
    name = urllib.parse.unquote(u.fragment or "").strip() or ("%s:%d" % (host, port))
    return ob, name


def _outbound_to_link(ob):
    """当订阅返回 sing-box JSON 时，把 hysteria2 / vless outbound 还原为标准分享链接以便展示与编辑。"""
    t = ob.get("type")
    host = host_for_link(ob.get("server", ""))
    port = ob.get("server_port")
    tag = urllib.parse.quote(str(ob.get("tag") or ("%s:%s" % (ob.get("server", ""), port))))
    tls = ob.get("tls") or {}
    if t == "hysteria2" and host and port:
        q = []
        if tls.get("server_name"):
            q.append("sni=" + urllib.parse.quote(str(tls["server_name"])))
        if tls.get("alpn"):
            q.append("alpn=" + urllib.parse.quote(",".join(tls["alpn"])))
        if tls.get("insecure"):
            q.append("insecure=1")
        obfs = ob.get("obfs") or {}
        if obfs.get("type"):
            q.append("obfs=" + urllib.parse.quote(str(obfs["type"])))
            if obfs.get("password"):
                q.append("obfs-password=" + urllib.parse.quote(str(obfs["password"])))
        pw = urllib.parse.quote(str(ob.get("password", "")), safe=":")
        return "hysteria2://%s@%s:%d?%s#%s" % (pw, host, int(port), "&".join(q), tag)
    if t == "vless" and host and port and ob.get("uuid"):
        q = ["encryption=none"]
        if ob.get("flow"):
            q.append("flow=" + urllib.parse.quote(str(ob["flow"])))
        tr = ob.get("transport") or {}
        q.append("type=" + urllib.parse.quote(str(tr.get("type", "tcp"))))
        if tr.get("path"):
            q.append("path=" + urllib.parse.quote(str(tr["path"])))
        if tr.get("service_name"):
            q.append("serviceName=" + urllib.parse.quote(str(tr["service_name"])))
        if tls.get("enabled"):
            reality = tls.get("reality") or {}
            if reality.get("enabled"):
                q.append("security=reality")
                q.append("pbk=" + urllib.parse.quote(str(reality.get("public_key", ""))))
                if reality.get("short_id"):
                    q.append("sid=" + urllib.parse.quote(str(reality["short_id"])))
            else:
                q.append("security=tls")
                if tls.get("insecure"):
                    q.append("insecure=1")
            if tls.get("server_name"):
                q.append("sni=" + urllib.parse.quote(str(tls["server_name"])))
            utls = tls.get("utls") or {}
            if utls.get("fingerprint"):
                q.append("fp=" + urllib.parse.quote(str(utls["fingerprint"])))
            if tls.get("alpn"):
                q.append("alpn=" + urllib.parse.quote(",".join(tls["alpn"])))
        return "vless://%s@%s:%d?%s#%s" % (urllib.parse.quote(str(ob["uuid"])), host, int(port), "&".join(q), tag)
    return None


def _try_decode_base64(text):
    compact = re.sub(r"\s+", "", text)
    if not compact or "://" in compact:
        return None
    if not re.match(r"^[A-Za-z0-9+/=_-]+$", compact):
        return None
    try:
        padded = compact + "=" * (-len(compact) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8", errors="ignore")
        if "://" in raw:
            return raw
    except Exception:  # noqa: BLE001
        return None
    return None


def fetch_and_parse_subscription(source):
    """拉取远程订阅链接（或解析直接粘贴的多行节点文本），提取全部 HY2 和 VLESS 节点。"""
    source = (source or "").strip()
    if not source:
        raise ValueError("请输入另一台 VPS 的订阅链接或粘贴节点链接")

    url_used = ""
    raw_text = source
    if re.match(r"^https?://\S+$", source) and "\n" not in source:
        url_used = source
        req = urllib.request.Request(
            source,
            headers={
                "User-Agent": "sing-box/1.14.4 v2rayN/6.0",
                "Accept": "*/*",
            },
        )
        ctx = ssl.create_default_context()
        try:
            with urllib.request.urlopen(req, timeout=15, context=ctx) as r:
                raw_text = r.read(2 * 1024 * 1024).decode("utf-8", errors="ignore")
        except ssl.SSLError:
            # 兼容另一台自签名证书面板/订阅
            ctx_insec = ssl._create_unverified_context()
            with urllib.request.urlopen(req, timeout=15, context=ctx_insec) as r:
                raw_text = r.read(2 * 1024 * 1024).decode("utf-8", errors="ignore")
        except Exception as e:  # noqa: BLE001
            raise ValueError("拉取订阅失败: %s" % e)

    hy2_nodes = []
    vless_nodes = []
    seen_links = set()

    def add_hy2(link):
        link = link.strip()
        if not link or link in seen_links:
            return
        try:
            ob, name = parse_hy2_link(link)
            seen_links.add(link)
            hy2_nodes.append({
                "name": name,
                "server": ob["server"],
                "port": ob["server_port"],
                "link": link,
            })
        except ValueError:
            pass

    def add_vless(link):
        link = link.strip()
        if not link or link in seen_links:
            return
        try:
            ob, name = parse_vless_link(link)
            seen_links.add(link)
            vless_nodes.append({
                "name": name,
                "server": ob["server"],
                "port": ob["server_port"],
                "link": link,
            })
        except ValueError:
            pass

    # 1. 尝试作为 sing-box JSON 解析
    stripped = raw_text.strip()
    if stripped.startswith("{") or stripped.startswith("["):
        try:
            j = json.loads(stripped)
            obs = j.get("outbounds", []) if isinstance(j, dict) else j
            if isinstance(obs, list):
                for ob in obs:
                    if not isinstance(ob, dict):
                        continue
                    lk = _outbound_to_link(ob)
                    if lk:
                        if ob.get("type") == "hysteria2":
                            add_hy2(lk)
                        elif ob.get("type") == "vless":
                            add_vless(lk)
        except ValueError:
            pass

    # 2. 尝试 Base64 解码或按行解析分享链接
    decoded = _try_decode_base64(raw_text)
    content = decoded if decoded is not None else raw_text
    for line in re.split(r"[\r\n]+", content):
        line = line.strip()
        if not line:
            continue
        low = line.lower()
        if low.startswith("hysteria2://") or low.startswith("hy2://"):
            add_hy2(line)
        elif low.startswith("vless://"):
            add_vless(line)

    if not hy2_nodes and not vless_nodes:
        raise ValueError("未在订阅内容中识别到有效的 hysteria2:// 或 vless:// 节点")

    return {
        "url": url_used,
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "hy2_nodes": hy2_nodes,
        "vless_nodes": vless_nodes,
    }


# ---------------------------------------------------------------- 域名清单更新与同步

def update_domain_lists(state, url=None, strategy="merge"):
    """更新三大类域名清单（优先远程 URL，不可达时降级使用本地内置清单）并实时同步到 sing-box 规则文件。"""
    src_cfg = state.setdefault("domains_source", {
        "url": DEFAULT_DOMAINS_URL,
        "updated_at": "",
        "last_origin": "builtin",
    })
    target_url = (url if url is not None else src_cfg.get("url") or DEFAULT_DOMAINS_URL).strip()
    if target_url:
        src_cfg["url"] = target_url

    catalog = None
    origin = "builtin"
    origin_note = "已使用内置最新域名清单同步"

    if target_url and re.match(r"^https?://", target_url):
        try:
            req = urllib.request.Request(target_url, headers={"User-Agent": "vps-relay/9"})
            with urllib.request.urlopen(req, timeout=8) as r:
                j = json.loads(r.read(2 * 1024 * 1024).decode("utf-8"))
            cats_in = j.get("categories") if isinstance(j, dict) else None
            if isinstance(cats_in, dict) and all(k in cats_in for k in CATEGORY_ORDER):
                catalog = {}
                for k in CATEGORY_ORDER:
                    catalog[k] = {
                        "domain_suffix": clean_list(cats_in[k].get("domain_suffix") or []),
                        "domain_keyword": clean_list(
                            cats_in[k].get("domain_keyword") or [],
                            re.compile(r"^[a-z0-9.-]+$"),
                        ),
                    }
                origin = "remote"
                origin_note = "已从远程清单同步最新三大类域名"
        except Exception as e:  # noqa: BLE001
            origin_note = "远程清单暂不可达（%s），已自动使用本地内置最新清单同步" % e

    if catalog is None:
        catalog = _builtin_catalog()
        origin = "builtin"

    yt_set = set(catalog["youtube"]["domain_suffix"])
    summary = {}
    for cid in CATEGORY_ORDER:
        cat = state["categories"][cid]
        old_suf = list(cat.get("domain_suffix") or [])
        old_kw = list(cat.get("domain_keyword") or [])
        if strategy == "replace":
            new_suf = list(catalog[cid]["domain_suffix"])
            new_kw = list(catalog[cid]["domain_keyword"])
        else:
            # merge: 保留用户自定义域名，补齐新清单中所有域名；清理历史跨类冲突域名
            base = [
                d for d in old_suf
                if not (cid == "google_ai" and d in yt_set)
                and not (cid == "youtube" and d in MOVED_FROM_YOUTUBE and d not in yt_set)
            ]
            new_suf = list(base)
            for d in catalog[cid]["domain_suffix"]:
                if d not in new_suf:
                    new_suf.append(d)
            new_kw = list(old_kw)
            for kw in catalog[cid]["domain_keyword"]:
                if kw not in new_kw:
                    new_kw.append(kw)
        added = len([d for d in new_suf if d not in set(old_suf)])
        cat["domain_suffix"] = new_suf
        cat["domain_keyword"] = new_kw
        summary[cid] = {"total": len(new_suf), "added": added}
        backup(rule_file(cid))

    src_cfg["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    src_cfg["last_origin"] = origin
    save_state(state)
    write_rules(state)
    return {
        "origin": origin,
        "message": origin_note,
        "updated_at": src_cfg["updated_at"],
        "summary": summary,
    }



# ---------------------------------------------------------------- 面板一键更新（GitHub / ZIP）

REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
BRANCH_RE = re.compile(r"^[A-Za-z0-9_./-]+$")


def _safe_extract_zip(raw_bytes, dest_dir):
    if not raw_bytes:
        raise ValueError("上传的 ZIP 文件为空")
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_bytes))
    except zipfile.BadZipFile:
        raise ValueError("不是有效的 ZIP 压缩包")
    dest_real = os.path.realpath(dest_dir)
    total = 0
    with zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename.replace("\\", "/").lstrip("/")
            if not name or name.startswith("__MACOSX/") or "/__MACOSX/" in name:
                continue
            parts = [p for p in name.split("/") if p not in ("", ".")]
            if not parts or any(p == ".." for p in parts):
                raise ValueError("压缩包包含非法路径: %s" % info.filename)
            total += info.file_size
            if total > MAX_EXTRACT_BYTES:
                raise ValueError("压缩包解压体积超过 30 MB 限制")
            target = os.path.realpath(os.path.join(dest_real, *parts))
            if not target.startswith(dest_real + os.sep):
                raise ValueError("压缩包路径越界: %s" % info.filename)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with zf.open(info, "r") as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)


def _safe_extract_tar(raw_bytes, dest_dir):
    if not raw_bytes:
        raise ValueError("下载的 GitHub 归档为空")
    try:
        tf = tarfile.open(fileobj=io.BytesIO(raw_bytes), mode="r:gz")
    except tarfile.TarError as e:
        raise ValueError("解析 GitHub 归档失败: %s" % e)
    dest_real = os.path.realpath(dest_dir)
    total = 0
    with tf:
        for m in tf.getmembers():
            if not m.isfile():
                continue
            name = m.name.replace("\\", "/").lstrip("/")
            parts = [p for p in name.split("/") if p not in ("", ".")]
            if not parts or any(p == ".." for p in parts):
                raise ValueError("归档包含非法路径: %s" % m.name)
            total += m.size
            if total > MAX_EXTRACT_BYTES:
                raise ValueError("归档解压体积超过 30 MB 限制")
            target = os.path.realpath(os.path.join(dest_real, *parts))
            if not target.startswith(dest_real + os.sep):
                raise ValueError("归档路径越界: %s" % m.name)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            src = tf.extractfile(m)
            if src is not None:
                with src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)


def _locate_bundle_files(root_dir):
    """查找 panel/app.py、panel/index.html 与可选 domains.json（支持顶层或单层嵌套目录）。"""
    candidates = [root_dir]
    try:
        entries = [os.path.join(root_dir, d) for d in os.listdir(root_dir)
                   if os.path.isdir(os.path.join(root_dir, d)) and not d.startswith(".")]
        candidates.extend(sorted(entries))
    except OSError:
        pass
    for base in candidates:
        app_f = os.path.join(base, "panel", "app.py")
        idx_f = os.path.join(base, "panel", "index.html")
        if os.path.isfile(app_f) and os.path.isfile(idx_f):
            dom_f = os.path.join(base, "domains.json")
            if not os.path.isfile(dom_f):
                dom_f = os.path.join(base, "panel", "domains.json")
            return app_f, idx_f, (dom_f if os.path.isfile(dom_f) else None)
    # 兜底：允许直接打包了 app.py + index.html
    for base in candidates:
        app_f = os.path.join(base, "app.py")
        idx_f = os.path.join(base, "index.html")
        if os.path.isfile(app_f) and os.path.isfile(idx_f):
            dom_f = os.path.join(base, "domains.json")
            return app_f, idx_f, (dom_f if os.path.isfile(dom_f) else None)
    raise ValueError("包内缺少 panel/app.py 或 panel/index.html，请确认上传的是完整的 vps-relay 压缩包")


def _atomic_copy(src, dst, mode=0o644):
    tmp = dst + ".upd.tmp"
    shutil.copy2(src, tmp)
    os.chmod(tmp, mode)
    os.replace(tmp, dst)


def _sync_config_only():
    """仅迁移状态、写入规则并校验生成 config.json（不重启服务），返回是否变更了 config.json。"""
    state = load_state()
    write_rules(state)
    cfg = build_config(state)
    ok, out = check_config(cfg)
    if not ok:
        raise ValueError("sing-box 配置检查失败: " + out)
    new_text = json.dumps(cfg, ensure_ascii=False, indent=2) + "\n"
    old_text = open(CONFIG, encoding="utf-8").read() if os.path.exists(CONFIG) else ""
    if new_text != old_text:
        backup(CONFIG)
        write_json(CONFIG, cfg)
        return True
    return False


def _deferred_panel_restart(sb_changed):
    if sb_changed:
        run(["systemctl", "restart", "--no-block", SERVICE])
    run(["systemctl", "restart", "--no-block", "vps-relay-panel"])


def _install_staged_panel(staged_dir, source_label, schedule_restart=True):
    """校验并原子替换面板代码；验证失败自动回滚。"""
    staged_app, staged_idx, staged_dom = _locate_bundle_files(staged_dir)

    # 1. 静态内容与语法校验
    with open(staged_idx, encoding="utf-8") as f:
        idx_text = f.read()
    if "</html>" not in idx_text.lower() or len(idx_text) < 200:
        raise ValueError("index.html 内容异常，已中止更新")

    code, out = run([sys.executable, "-m", "py_compile", staged_app], timeout=20)
    if code != 0:
        raise ValueError("新版 app.py 语法校验失败，已中止更新:\n" + out)

    if staged_dom:
        try:
            with open(staged_dom, encoding="utf-8") as f:
                dj = json.load(f)
            if not isinstance(dj, dict) or not isinstance(dj.get("categories"), dict):
                raise ValueError("domains.json 格式不对")
        except ValueError as e:
            raise ValueError("新版 domains.json 校验失败: %s" % e)

    # 提取新版本号（如有）
    with open(staged_app, encoding="utf-8") as f:
        app_src = f.read()
    m_ver = re.search(r'^PANEL_VERSION\s*=\s*["\']([^"\']+)["\']', app_src, re.M)
    new_ver = m_ver.group(1) if m_ver else "新版"

    # 2. 备份旧文件
    bak_dir = os.path.join(BACKUPS, "panel-prev")
    os.makedirs(bak_dir, exist_ok=True)
    managed = [("app.py", 0o755), ("index.html", 0o644), ("domains.json", 0o644)]
    backed = []
    for fname, mode in managed:
        cur_p = os.path.join(PANEL_DIR, fname)
        bak_p = os.path.join(bak_dir, fname)
        if os.path.isfile(cur_p):
            shutil.copy2(cur_p, bak_p)
            backed.append((cur_p, bak_p, mode))

    def rollback():
        for cur_p, bak_p, mode in backed:
            if os.path.isfile(bak_p):
                _atomic_copy(bak_p, cur_p, mode)

    # 3. 原子替换并运行新代码自检同步
    try:
        _atomic_copy(staged_app, os.path.join(PANEL_DIR, "app.py"), 0o755)
        _atomic_copy(staged_idx, os.path.join(PANEL_DIR, "index.html"), 0o644)
        if staged_dom:
            _atomic_copy(staged_dom, os.path.join(PANEL_DIR, "domains.json"), 0o644)

        # 用新版 app.py 校验配置与迁移（兼容不含 sync 子命令的旧版本）
        env = dict(os.environ)
        env["VPS_RELAY_ETC"] = ETC
        env["VPS_RELAY_OPT"] = OPT
        p = subprocess.run(
            [sys.executable, os.path.join(PANEL_DIR, "app.py"), "sync"],
            capture_output=True, text=True, timeout=30, env=env,
        )
        sb_changed = False
        if p.returncode == 0:
            sb_changed = "CHANGED" in p.stdout and "UNCHANGED" not in p.stdout
        else:
            # 兼容不带 sync 命令的版本，直接导入测试 load_state + check_config
            chk_code = (
                "import sys; sys.path.insert(0, sys.argv[1]); import app; "
                "st = app.load_state(); app.write_rules(st); cfg = app.build_config(st); "
                "ok, out = app.check_config(cfg); "
                "assert ok, out; print('OK')"
            )
            p2 = subprocess.run(
                [sys.executable, "-c", chk_code, PANEL_DIR],
                capture_output=True, text=True, timeout=30, env=env,
            )
            if p2.returncode != 0:
                raise ValueError("新版自检失败，已自动回滚:\n" + (p2.stderr or p2.stdout or p.stderr or p.stdout)[-1000:])
            sb_changed = True
    except Exception:
        rollback()
        raise

    # 4. 记录更新时间并计划重启
    state = load_state()
    pu = state.setdefault("panel_update", {
        "repo": DEFAULT_REPO, "branch": DEFAULT_BRANCH, "token": "", "updated_at": "", "last_source": "",
    })
    pu["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    pu["last_source"] = source_label
    save_state(state)

    if schedule_restart:
        threading.Timer(0.6, _deferred_panel_restart, args=(sb_changed,)).start()

    return {
        "ok": True,
        "restarting": True,
        "version": new_ver,
        "sb_changed": sb_changed,
        "updated_at": pu["updated_at"],
        "message": "面板已更新至 %s（%s），正在重启生效..." % (new_ver, source_label),
    }


def update_panel_from_github(repo, branch, token="", keep_token=True, clear_token=False, schedule_restart=True):
    repo = (repo or DEFAULT_REPO).strip()
    branch = (branch or DEFAULT_BRANCH).strip()
    if not REPO_RE.match(repo):
        raise ValueError("GitHub 仓库格式不对，应为 用户名/仓库名，例如 ryanlikaige/vps-relay")
    if not BRANCH_RE.match(branch) or ".." in branch:
        raise ValueError("分支名称格式不对")

    state = load_state()
    pu = state.setdefault("panel_update", {
        "repo": DEFAULT_REPO, "branch": DEFAULT_BRANCH, "token": "", "updated_at": "", "last_source": "",
    })
    pu["repo"] = repo
    pu["branch"] = branch
    if clear_token:
        effective_token = ""
        pu["token"] = ""
    elif token:
        effective_token = token.strip()
        pu["token"] = effective_token
    elif keep_token:
        effective_token = (pu.get("token") or "").strip()
    else:
        effective_token = ""
        pu["token"] = ""
    save_state(state)

    if effective_token:
        url = "https://api.github.com/repos/%s/tarball/%s" % (repo, urllib.parse.quote(branch, safe="/"))
        headers = {
            "User-Agent": "vps-relay/9",
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + effective_token,
        }
    else:
        url = "https://codeload.github.com/%s/tar.gz/refs/heads/%s" % (repo, urllib.parse.quote(branch, safe="/"))
        headers = {"User-Agent": "vps-relay/9"}

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read(MAX_UPLOAD_BYTES + 1)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404):
            raise ValueError(
                "拉取 GitHub 失败 (HTTP %d)：请检查仓库/分支名称；若为私有仓库，请填写带 Contents 只读权限的 GitHub 令牌" % e.code
            )
        raise ValueError("拉取 GitHub 失败: HTTP %d" % e.code)
    except Exception as e:  # noqa: BLE001
        raise ValueError("连接 GitHub 失败: %s" % e)

    if len(raw) > MAX_UPLOAD_BYTES:
        raise ValueError("下载的仓库压缩包超过 20 MB 限制")

    with tempfile.TemporaryDirectory() as td:
        _safe_extract_tar(raw, td)
        return _install_staged_panel(td, "GitHub %s@%s" % (repo, branch), schedule_restart=schedule_restart)


def update_panel_from_zip(raw_bytes, filename="upload.zip", schedule_restart=True):
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise ValueError("上传的 ZIP 文件不能超过 20 MB")
    with tempfile.TemporaryDirectory() as td:
        _safe_extract_zip(raw_bytes, td)
        label = "ZIP (%s)" % (os.path.basename(filename or "upload.zip")[:48])
        return _install_staged_panel(td, label, schedule_restart=schedule_restart)


# ---------------------------------------------------------------- 证书管理

def _valid_cert_pair(name):
    crt = os.path.join(ETC, name + ".crt")
    key = os.path.join(ETC, name + ".key")
    return (
        os.path.exists(crt) and os.path.getsize(crt) > 0
        and os.path.exists(key) and os.path.getsize(key) > 0
    )


def cert_paths(state, fallback):
    """有域名且正式证书文件有效时用 Let's Encrypt 证书，否则回退到自签名证书。"""
    name = "domain" if state.get("domain") and _valid_cert_pair("domain") else fallback
    return os.path.join(ETC, name + ".crt"), os.path.join(ETC, name + ".key")


def cert_info(state):
    crt, _ = cert_paths(state, "panel")
    domain = state.get("domain")
    using_domain_cert = bool(domain and _valid_cert_pair("domain"))
    info = {
        "domain": domain,
        "using_domain_cert": using_domain_cert,
        "panel_url": panel_url(state),
        "issuer": "",
        "subject": "",
        "not_after": "",
        "san": "",
        "self_signed": not using_domain_cert,
        "expired": False,
        "domain_match": False,
    }
    if not os.path.exists(crt) or os.path.getsize(crt) == 0:
        return info
    code, out = run(["openssl", "x509", "-in", crt, "-noout", "-subject", "-issuer", "-enddate", "-ext", "subjectAltName"])
    if code != 0:
        code, out = run(["openssl", "x509", "-in", crt, "-noout", "-subject", "-issuer", "-enddate"])
    if code == 0:
        for line in out.splitlines():
            s = line.strip()
            if s.startswith("subject="):
                info["subject"] = s[8:].strip()
            elif s.startswith("issuer="):
                info["issuer"] = s[7:].strip()
            elif s.startswith("notAfter="):
                info["not_after"] = s[9:].strip()
            elif "DNS:" in s or "IP Address:" in s:
                info["san"] = s
        if info["subject"] and info["issuer"] and info["subject"] == info["issuer"]:
            info["self_signed"] = True
    code_exp, _ = run(["openssl", "x509", "-in", crt, "-noout", "-checkend", "0"])
    info["expired"] = (code_exp != 0)
    if domain:
        code_m, _ = run(["openssl", "x509", "-in", crt, "-noout", "-checkhost", domain])
        info["domain_match"] = (code_m == 0)
    return info


def find_acme():
    for p in (os.path.expanduser("~/.acme.sh/acme.sh"), "/root/.acme.sh/acme.sh"):
        if os.path.exists(p):
            return p
    return os.path.expanduser("~/.acme.sh/acme.sh")


def _port_free_tcp(port):
    for fam, addr in ((socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")):
        if fam == socket.AF_INET6 and not socket.has_ipv6:
            continue
        s = socket.socket(fam, socket.SOCK_STREAM)
        try:
            if fam == socket.AF_INET6:
                s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            s.bind((addr, port))
        except OSError:
            return False
        finally:
            s.close()
    return True


def issue_domain_cert(domain, force=False):
    """申请/更新 Let's Encrypt ECC 正式证书并应用到面板和 Hysteria2。"""
    try:
        domain = clean_list([domain])[0]
    except (ValueError, IndexError):
        raise ValueError("域名格式不对: %s" % domain)

    state = load_state()
    crt_path = os.path.join(ETC, "domain.crt")
    key_path = os.path.join(ETC, "domain.key")

    if not force and state.get("domain") == domain and _valid_cert_pair("domain"):
        ci = cert_info(state)
        code_15d, _ = run(["openssl", "x509", "-in", crt_path, "-noout", "-checkend", "1296000"])
        if not ci["self_signed"] and ci["domain_match"] and not ci["expired"] and code_15d == 0:
            ok, msg = apply_config(state)
            if not ok:
                raise ValueError(msg)
            return state

    try:
        addrs = socket.getaddrinfo(domain, None, socket.AF_UNSPEC, socket.SOCK_STREAM)
        ips = {a[4][0] for a in addrs}
    except socket.gaierror:
        ips = set()

    if state["server_ip"] not in ips:
        raise ValueError(
            "%s 当前解析到 %s，不是本机 %s。"
            "请先把域名 A/AAAA 记录指向本机（Cloudflare 请关闭小黄云，改为「仅 DNS」），等几分钟再试。"
            % (domain, ", ".join(sorted(ips)) or "（无记录）", state["server_ip"])
        )

    if not _port_free_tcp(80):
        raise ValueError("本机 80 端口当前被其他程序占用，请先停止占用 80 端口的服务（如 nginx / caddy / apache）再申请证书")

    acme = find_acme()
    if not os.path.exists(acme):
        email = "admin@%s" % domain
        code, out = run(["sh", "-c", "curl -fsSL https://get.acme.sh | sh -s email=%s" % urllib.parse.quote(email)], timeout=300)
        if code != 0:
            raise ValueError("安装 acme.sh 失败:\n" + out[-1500:])
        acme = find_acme()

    code, out = run([acme, "--set-default-ca", "--server", "letsencrypt"], timeout=60)
    if code != 0:
        raise ValueError("设置 Let's Encrypt CA 失败:\n" + out[-1000:])

    issue_cmd = [acme, "--issue", "-d", domain, "--standalone", "--keylength", "ec-256"]
    try:
        if ipaddress.ip_address(state["server_ip"]).version == 6:
            issue_cmd.append("--listen-v6")
    except ValueError:
        pass
    if force:
        issue_cmd.append("--force")

    code, out = run(issue_cmd, timeout=300)
    if code not in (0, 2):
        raise ValueError("申请证书失败（请确认安全组/防火墙已放行 TCP 80 端口）:\n" + out[-1500:])

    code, out = run([
        acme, "--install-cert", "-d", domain, "--ecc",
        "--fullchain-file", crt_path,
        "--key-file", key_path,
        "--reloadcmd", "systemctl restart sb-relay vps-relay-panel",
    ], timeout=120)
    if code != 0:
        raise ValueError("安装证书失败:\n" + out[-1500:])

    os.chmod(key_path, 0o600)
    os.chmod(crt_path, 0o644)
    if not _valid_cert_pair("domain"):
        raise ValueError("证书文件生成异常（文件为空），请检查 acme.sh 输出")

    code_chk, out_chk = run(["openssl", "x509", "-in", crt_path, "-noout", "-checkhost", domain])
    if code_chk != 0:
        raise ValueError("已安装的证书与域名 %s 不匹配: %s" % (domain, out_chk))

    state["domain"] = domain
    ok, msg = apply_config(state)
    if not ok:
        raise ValueError(msg)
    save_state(state)
    return state


# ---------------------------------------------------------------- sing-box 配置生成

def link_name(state, suffix):
    return urllib.parse.quote("%s-%s" % (state.get("name", "vps"), suffix))


def host_for_link(ip):
    try:
        if ipaddress.ip_address(ip).version == 6:
            return "[%s]" % ip
    except ValueError:
        pass
    return ip


def node_links(state):
    ib = state["inbounds"]
    h = host_for_link(state["server_ip"])
    v = ib["vless"]
    vless = ("vless://%s@%s:%d?encryption=none&flow=xtls-rprx-vision&security=reality"
             "&sni=%s&fp=chrome&pbk=%s&sid=%s&type=tcp#%s") % (
        v["uuid"], h, v["port"], v["sni"], v["public_key"], v["short_id"], link_name(state, "reality"))

    def hy2_link(node, suffix):
        if state.get("domain") and _valid_cert_pair("domain"):
            return "hysteria2://%s@%s:%d?sni=%s&alpn=h3#%s" % (
                urllib.parse.quote(node["password"]), state["domain"], node["port"], state["domain"], link_name(state, suffix))
        return "hysteria2://%s@%s:%d?sni=%s&alpn=h3&insecure=1#%s" % (
            urllib.parse.quote(node["password"]), h, node["port"], ib["hy2"]["sni"], link_name(state, suffix))

    hy2 = hy2_link(ib["hy2"], "hy2")
    smart_hy2 = hy2_link(ib["smart_hy2"], "smart-hy2")
    m = ib["smart"]
    smart = ("vless://%s@%s:%d?encryption=none&flow=xtls-rprx-vision&security=reality"
             "&sni=%s&fp=chrome&pbk=%s&sid=%s&type=tcp#%s") % (
        m["uuid"], h, m["port"], v["sni"], v["public_key"], m["short_id"], link_name(state, "smart"))
    return {"vless": vless, "hy2": hy2, "smart": smart, "smart_hy2": smart_hy2}


def build_category_rule(cat):
    rule = {}
    if cat.get("domain_suffix"):
        rule["domain_suffix"] = cat["domain_suffix"]
    if cat.get("domain_keyword"):
        rule["domain_keyword"] = cat["domain_keyword"]
    if not rule:
        rule["domain"] = ["placeholder.invalid"]
    return {"version": 3, "rules": [rule]}


def write_rules(state):
    for cid in CATEGORY_ORDER:
        write_json(rule_file(cid), build_category_rule(state["categories"][cid]), 0o644)


def panel_url(state):
    host = state.get("domain") if (state.get("domain") and _valid_cert_pair("domain")) else host_for_link(state["server_ip"])
    return "https://%s:%d%s/" % (host, state["panel"]["port"], state["panel"]["path"])


def hy2_inbound(tag, state, node):
    return {
        "type": "hysteria2", "tag": tag, "listen": "::", "listen_port": node["port"],
        "users": [{"password": node["password"]}],
        "tls": {"enabled": True, "alpn": ["h3"],
                "certificate_path": cert_paths(state, "hy2")[0],
                "key_path": cert_paths(state, "hy2")[1]},
    }


def reality_inbound(tag, ib, node):
    return {
        "type": "vless", "tag": tag, "listen": "::", "listen_port": node["port"],
        "users": [{"uuid": node["uuid"], "flow": "xtls-rprx-vision"}],
        "tls": {
            "enabled": True, "server_name": ib["vless"]["sni"],
            "reality": {
                "enabled": True,
                "handshake": {"server": ib["vless"]["sni"], "server_port": 443},
                "private_key": ib["vless"]["private_key"],
                "short_id": [node["short_id"]],
            },
        },
    }


def upstream_ready(state, key):
    u = state["upstreams"].get(key) or {}
    return bool(u.get("enabled") and u.get("outbound"))


def effective_mode(state, cat_id):
    mode = state["categories"][cat_id].get("mode", "direct")
    if mode in UPSTREAM_KEYS and upstream_ready(state, mode):
        return mode
    return "direct"


def build_config(state):
    ib = state["inbounds"]
    ups = state["upstreams"]
    probe = state["probe"]

    outbounds = [{"type": "direct", "tag": "direct"}]
    for key in UPSTREAM_KEYS:
        ob = (ups.get(key) or {}).get("outbound")
        if ob:
            entry = dict(ob)
            entry["tag"] = OUTBOUND_TAG[key]
            outbounds.append(entry)
        else:
            outbounds.append({"type": "direct", "tag": OUTBOUND_TAG[key]})

    smart_inbounds = ["smart-in", "smart-hy2-in", "probe-smart"]
    client_inbounds = ["smart-in", "smart-hy2-in", "vless-in", "hy2-in", "probe-smart"]
    qb = state.get("quic_block") or DEFAULT_QUIC_BLOCK
    quic_mode = qb.get("mode", "all")
    if quic_mode not in VALID_QUIC_MODES:
        quic_mode = "all"
    quic_cats = [c for c in CATEGORY_ORDER if c in (qb.get("categories") or [])]
    quic_domains = [d for d in (qb.get("domains") or []) if isinstance(d, str) and d.strip()]

    route_rules = [
        {"inbound": ["probe-isp"], "outbound": "to-isp"},
        {"inbound": ["probe-vps-hy2"], "outbound": "to-vps-hy2"},
        {"inbound": ["probe-vps-vless"], "outbound": "to-vps-vless"},
    ]

    # 全局拦截模式：抢在 sniff 前直接拒绝客户端的 UDP 443，免去等待 QUIC 握手包，秒级迫使客户端降级走 TCP
    if quic_mode == "all":
        route_rules.append({
            "inbound": client_inbounds,
            "network": "udp",
            "port": 443,
            "action": "reject",
        })

    route_rules.append({"action": "sniff"})

    if quic_mode == "all":
        route_rules.append({
            "inbound": client_inbounds,
            "protocol": "quic",
            "action": "reject",
        })
    elif quic_mode == "custom":
        if quic_cats:
            rs = ["cat-%s" % cid for cid in quic_cats]
            route_rules.append({
                "inbound": client_inbounds,
                "rule_set": rs,
                "network": "udp",
                "port": 443,
                "action": "reject",
            })
            route_rules.append({
                "inbound": client_inbounds,
                "rule_set": rs,
                "protocol": "quic",
                "action": "reject",
            })
        if quic_domains:
            route_rules.append({
                "inbound": client_inbounds,
                "domain_suffix": quic_domains,
                "network": "udp",
                "port": 443,
                "action": "reject",
            })
            route_rules.append({
                "inbound": client_inbounds,
                "domain_suffix": quic_domains,
                "protocol": "quic",
                "action": "reject",
            })

    # 第一类 (youtube) 永远排在最前，即使为 direct 也显式命中，防止 YouTube 子域落入第二类 google.com/googleapis.com
    eff_yt = effective_mode(state, "youtube")
    if quic_mode == "smart" and eff_yt == "isp":
        route_rules.append({
            "inbound": smart_inbounds,
            "rule_set": ["cat-youtube"],
            "network": "udp",
            "port": 443,
            "action": "reject",
        })
    route_rules.append({
        "inbound": smart_inbounds,
        "rule_set": ["cat-youtube"],
        "outbound": OUTBOUND_TAG[eff_yt],
    })

    # 第三类 (claude) 开启代理时排在第二类之前，确保 Claude 的 CF/Stripe/Statsig 走 Claude 指定代理；
    # 若第三类为直连则跳过显式 direct 规则，避免截走第二类（GPT/Grok）共用的 CF/Stripe 域名
    eff_claude = effective_mode(state, "claude")
    if eff_claude != "direct":
        if quic_mode == "smart":
            route_rules.append({
                "inbound": smart_inbounds,
                "rule_set": ["cat-claude"],
                "network": "udp",
                "port": 443,
                "action": "reject",
            })
        route_rules.append({
            "inbound": smart_inbounds,
            "rule_set": ["cat-claude"],
            "outbound": OUTBOUND_TAG[eff_claude],
        })

    # 第二类 (google_ai)：在智能默认模式下，走任何代理时均阻断 UDP 443 (QUIC)，迫使 Android Gemini/Google App 回落 TCP TLS 1.3
    eff_google = effective_mode(state, "google_ai")
    if eff_google != "direct":
        if quic_mode == "smart":
            route_rules.append({
                "inbound": smart_inbounds,
                "rule_set": ["cat-google_ai"],
                "network": "udp",
                "port": 443,
                "action": "reject",
            })
        route_rules.append({
            "inbound": smart_inbounds,
            "rule_set": ["cat-google_ai"],
            "outbound": OUTBOUND_TAG[eff_google],
        })

    return {
        "log": {"level": "info" if state.get("debug_log") else "warn", "timestamp": True},
        "dns": {"servers": [{"type": "local", "tag": "local"}]},
        "inbounds": [
            hy2_inbound("hy2-in", state, ib["hy2"]),
            reality_inbound("vless-in", ib, ib["vless"]),
            reality_inbound("smart-in", ib, ib["smart"]),
            hy2_inbound("smart-hy2-in", state, ib["smart_hy2"]),
            {"type": "mixed", "tag": "probe-isp", "listen": "127.0.0.1", "listen_port": probe["isp"]},
            {"type": "mixed", "tag": "probe-vps-hy2", "listen": "127.0.0.1", "listen_port": probe["vps_hy2"]},
            {"type": "mixed", "tag": "probe-vps-vless", "listen": "127.0.0.1", "listen_port": probe["vps_vless"]},
            {"type": "mixed", "tag": "probe-smart", "listen": "127.0.0.1", "listen_port": probe["smart"]},
        ],
        "outbounds": outbounds,
        "route": {
            "rule_set": [
                {"type": "local", "tag": "cat-%s" % cid, "format": "source", "path": rule_file(cid)}
                for cid in CATEGORY_ORDER
            ],
            "rules": route_rules,
            "final": "direct",
            "default_domain_resolver": "local",
        },
    }


def check_config(cfg):
    tmp = CONFIG + ".check"
    write_json(tmp, cfg)
    code, out = run([SINGBOX, "check", "-c", tmp])
    os.remove(tmp)
    return code == 0, out


def apply_config(state):
    """检查并写入配置后重启 sing-box；失败时回滚到上一份配置。"""
    cfg = build_config(state)
    write_rules(state)
    ok, out = check_config(cfg)
    if not ok:
        return False, "配置检查失败: " + out
    backup(CONFIG)
    old = open(CONFIG, encoding="utf-8").read() if os.path.exists(CONFIG) else None
    write_json(CONFIG, cfg)
    code, out = run(["systemctl", "restart", SERVICE])
    time.sleep(1.5)
    if code != 0 or not service_active():
        if old is not None:
            with open(CONFIG, "w", encoding="utf-8") as f:
                f.write(old)
            run(["systemctl", "restart", SERVICE])
        return False, "重启失败，已回滚: " + (out or journal(20))
    return True, "已生效"


ROUTED_RE = re.compile(r"outbound/(\w+)\[([\w-]+)\]: outbound connection to (\S+)")
TAG_TO_VIA = {
    "to-isp": "SOCKS5 ISP",
    "to-vps-hy2": "VPS HY2",
    "to-vps-vless": "VPS VLESS",
}


def routed_domains(lines=5000):
    """统计日志里各目标域名走了哪个出口（需要先开启诊断日志）。"""
    code, out = run(["journalctl", "-u", SERVICE, "-n", str(lines), "--no-pager", "-o", "cat"])
    seen = {}
    for m in ROUTED_RE.finditer(re.sub(r"\x1b\[[0-9;]*m", "", out)):
        host = m.group(3).rsplit(":", 1)[0]
        via = TAG_TO_VIA.get(m.group(2), "本机直连")
        seen[(host, via)] = seen.get((host, via), 0) + 1
    rows = [{"host": h, "via": v, "count": c} for (h, v), c in seen.items()]
    rows.sort(key=lambda r: (r["via"] == "本机直连", -r["count"]))
    return rows[:300]


# ---------------------------------------------------------------- 定时重启与系统状态

SYSTEMD_DIR = os.environ.get("VPS_RELAY_SYSTEMD", "/etc/systemd/system")
REBOOT_TIMER = "vps-relay-reboot.timer"
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def reboot_units(hhmm):
    service = """[Unit]
Description=vps-relay 定时重启 VPS

[Service]
Type=oneshot
ExecStart=/bin/sh -c 'sync; exec /bin/systemctl reboot'
"""
    timer = """[Unit]
Description=vps-relay 每日定时重启

[Timer]
OnCalendar=*-*-* %s:00
Persistent=false
AccuracySec=1s

[Install]
WantedBy=timers.target
""" % hhmm
    return service, timer


def apply_reboot_schedule(cfg):
    if cfg.get("enabled"):
        if not TIME_RE.match(str(cfg.get("time", ""))):
            raise ValueError("时间格式应为 HH:MM，例如 04:30")
        service, timer = reboot_units(cfg["time"])
        with open(os.path.join(SYSTEMD_DIR, "vps-relay-reboot.service"), "w", encoding="utf-8") as f:
            f.write(service)
        with open(os.path.join(SYSTEMD_DIR, REBOOT_TIMER), "w", encoding="utf-8") as f:
            f.write(timer)
        run(["systemctl", "daemon-reload"])
        code, out = run(["systemctl", "enable", "--now", REBOOT_TIMER])
        if code != 0:
            raise ValueError("启用定时器失败: " + out)
        run(["systemctl", "restart", REBOOT_TIMER])
    else:
        run(["systemctl", "disable", "--now", REBOOT_TIMER])


def reboot_info(state):
    cfg = state.get("reboot") or {"enabled": False, "time": "04:00"}
    info = {"enabled": bool(cfg.get("enabled")), "time": cfg.get("time", "04:00")}
    info["now"] = time.strftime("%Y-%m-%d %H:%M:%S")
    info["tz"] = time.strftime("%Z %z")
    try:
        info["booted_at"] = time.strftime("%Y-%m-%d %H:%M:%S",
                                          time.localtime(time.time() - float(open("/proc/uptime").read().split()[0])))
    except OSError:
        pass
    if info["enabled"]:
        code, out = run(["systemctl", "show", REBOOT_TIMER, "-p", "NextElapseUSecRealtime", "--value"])
        info["next"] = out.strip() if code == 0 and out.strip() else None
        info["timer_active"] = run(["systemctl", "is-active", REBOOT_TIMER])[1].strip() == "active"
    info["boot_check"] = state.get("boot_check")
    return info


def tcp_listening(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2):
            return True
    except OSError:
        return False


def post_boot_check():
    try:
        if float(open("/proc/uptime").read().split()[0]) > 600:
            return
    except OSError:
        return
    time.sleep(25)
    for attempt in (1, 2):
        state = load_state()
        ib = state["inbounds"]
        ok = service_active() and all(tcp_listening(ib[k]["port"]) for k in ("vless", "smart"))
        if ok or attempt == 2:
            break
        run(["systemctl", "restart", SERVICE])
        time.sleep(10)
    with lock:
        state = load_state()
        state["boot_check"] = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "ok": ok, "restarted": attempt == 2 or (not ok)}
        save_state(state)


def service_active(name=SERVICE):
    code, out = run(["systemctl", "is-active", name])
    return out.strip() == "active"


def journal(lines=100):
    code, out = run(["journalctl", "-u", SERVICE, "-n", str(lines), "--no-pager", "-o", "short-iso"])
    return out


def system_status():
    st = {"service": service_active()}
    try:
        st["uptime"] = float(open("/proc/uptime").read().split()[0])
        st["load"] = open("/proc/loadavg").read().split()[:3]
        mem = {}
        for line in open("/proc/meminfo"):
            k, v = line.split(":", 1)
            mem[k] = int(v.split()[0])
        st["mem_total"] = mem["MemTotal"] // 1024
        st["mem_used"] = (mem["MemTotal"] - mem.get("MemAvailable", 0)) // 1024
    except OSError:
        pass
    return st


def tcp_latency(host, port, count=3):
    res = []
    for _ in range(count):
        t = time.time()
        try:
            with socket.create_connection((host, port), timeout=3):
                res.append(round((time.time() - t) * 1000, 1))
        except OSError:
            res.append(None)
    return res


def upstreams_status(state):
    ups = state["upstreams"]
    out = {}
    for key in UPSTREAM_KEYS:
        u = ups.get(key) or {}
        ob = u.get("outbound")
        if not ob:
            out[key] = {"configured": False, "enabled": bool(u.get("enabled")), "type": MODE_LABEL[key]}
            continue
        item = {
            "configured": True,
            "enabled": bool(u.get("enabled")),
            "type": MODE_LABEL[key],
            "server": ob["server"],
            "port": ob["server_port"],
            "name": u.get("name", ""),
        }
        if key == "isp":
            item["has_auth"] = bool(ob.get("username"))
            item["latency"] = tcp_latency(ob["server"], ob["server_port"])
        elif key == "vps_vless":
            item["latency"] = tcp_latency(ob["server"], ob["server_port"])
        else:
            item["latency"] = None
            item["note"] = "UDP 协议（请用出口测速或握手校验）"
        out[key] = item
    return out


# ---------------------------------------------------------------- 出口握手预检与实测

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


def _opener(proxy_port):
    if proxy_port:
        proxy = "http://127.0.0.1:%d" % proxy_port
        return urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _fetch(opener, url, timeout=12):
    t = time.time()
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
    try:
        with opener.open(req, timeout=timeout) as r:
            body = r.read(200000)
            return {"status": r.status, "url": r.geturl(), "ms": round((time.time() - t) * 1000), "body": body}
    except urllib.error.HTTPError as e:
        return {"status": e.code, "url": url, "ms": round((time.time() - t) * 1000), "body": b""}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e), "ms": round((time.time() - t) * 1000)}


def _friendly_proxy_error(err_str, via=None):
    if via == "direct":
        return err_str
    low = err_str.lower()
    if via == "isp":
        if "104" in low or "connection reset by peer" in low:
            return "%s（常见原因：填错了 HTTP 端口而非 SOCKS5 端口，如 Proxy-Seller 通常为 50101；或密码错误）" % err_str
        if "407" in low or "auth" in low:
            return "%s（常见原因：SOCKS5 用户名或密码错误）" % err_str
        if "eof" in low or "remote end closed" in low:
            return "%s（常见原因：目标端口不是 SOCKS5 端口，请核对端口与账密）" % err_str
    if "timed out" in low or "timeout" in low:
        return "%s（连接超时：请检查对端 IP、端口、防火墙放行或节点参数）" % err_str
    return err_str


def probe_upstream(state, key, timeout=5):
    """对指定上游出口发起轻量握手与 IP 探测。"""
    u = state["upstreams"].get(key) or {}
    if not u.get("outbound"):
        return {"ok": True, "configured": False, "warn": False, "message": "%s 尚未配置出口参数" % MODE_LABEL[key]}
    op = _opener(state["probe"][key])
    r = _fetch(op, "https://api.ipify.org", timeout=timeout)
    if "error" in r:
        return {
            "ok": True, "configured": True, "warn": True,
            "message": "%s 握手失败: %s" % (MODE_LABEL[key], _friendly_proxy_error(r["error"], key)),
        }
    status = r.get("status", 0)
    ip_txt = r.get("body", b"").decode("utf-8", errors="ignore").strip()
    if status == 200 and ip_txt:
        return {
            "ok": True, "configured": True, "warn": False, "ip": ip_txt, "ms": r.get("ms"),
            "message": "%s 握手正常 · 出口 IP %s (%s ms)" % (MODE_LABEL[key], ip_txt, r.get("ms")),
        }
    return {
        "ok": True, "configured": True, "warn": True,
        "message": "%s 握手返回 HTTP %s，请核对节点配置" % (MODE_LABEL[key], status),
    }


def exit_test(state, via):
    if via in UPSTREAM_KEYS and not (state["upstreams"].get(via) or {}).get("outbound"):
        raise ValueError("%s 尚未配置，请先在「概览」中填写参数" % MODE_LABEL[via])
    port = None if via == "direct" else state["probe"][via]
    op = _opener(port)
    out = {"via": via}
    r = _fetch(op, "https://ipinfo.io/json")
    if "error" in r:
        out["ip_error"] = _friendly_proxy_error(r["error"], via)
    else:
        try:
            j = json.loads(r["body"])
            out.update(
                ip=j.get("ip"),
                country=j.get("country"),
                region=j.get("region"),
                city=j.get("city"),
                org=j.get("org"),
                timezone=j.get("timezone"),
            )
        except ValueError:
            out["ip_error"] = "HTTP %s" % r.get("status")
    for key, test_url in (
        ("youtube", "https://www.youtube.com/generate_204"),
        ("gemini", "https://gemini.google.com/app"),
        ("chatgpt", "https://chatgpt.com"),
        ("claude", "https://claude.ai"),
    ):
        res = _fetch(op, test_url)
        res.pop("body", None)
        if "error" in res:
            res["error"] = _friendly_proxy_error(res["error"], via)
        out[key] = res
    return out


# ---------------------------------------------------------------- 认证与工具

def hash_password(pw, salt=None):
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200000).hex()
    return salt, h


def check_password(state, pw):
    salt, h = hash_password(pw, state["panel"]["salt"])
    return hmac.compare_digest(h, state["panel"]["password_hash"])


def remove_initial_password():
    try:
        os.remove(os.path.join(ETC, ".initial-password"))
    except FileNotFoundError:
        pass


def make_token(state, days=7):
    exp = str(int(time.time()) + days * 86400)
    sig = hmac.new(bytes.fromhex(state["panel"]["secret"]), exp.encode(), "sha256").hexdigest()
    return exp + "." + sig


def valid_token(state, token):
    try:
        exp, sig = token.split(".", 1)
        good = hmac.new(bytes.fromhex(state["panel"]["secret"]), exp.encode(), "sha256").hexdigest()
        return hmac.compare_digest(sig, good) and int(exp) > time.time()
    except (ValueError, AttributeError):
        return False


login_fails = {}


def login_blocked(ip):
    fails = [t for t in login_fails.get(ip, []) if t > time.time() - 600]
    login_fails[ip] = fails
    return len(fails) >= 5


DOMAIN_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$")


def clean_list(items, pattern=DOMAIN_RE):
    out = []
    for it in items:
        it = str(it).strip().lower()
        it = re.sub(r"^https?://", "", it).split("/", 1)[0].lstrip(".")
        if not it:
            continue
        if not pattern.match(it):
            raise ValueError("格式不对: %s" % it)
        if it not in out:
            out.append(it)
    return out


def state_payload(state):
    ups = state["upstreams"]
    isp_ob = (ups["isp"] or {}).get("outbound")
    hy2_ob = (ups["vps_hy2"] or {}).get("outbound")
    vl_ob = (ups["vps_vless"] or {}).get("outbound")
    cats_out = {}
    for cid in CATEGORY_ORDER:
        c = state["categories"][cid]
        cats_out[cid] = {
            "id": cid,
            "name": CATEGORY_META[cid]["name"],
            "short": CATEGORY_META[cid]["short"],
            "desc": CATEGORY_META[cid]["desc"],
            "mode": c.get("mode", "direct"),
            "effective": effective_mode(state, cid),
            "domain_suffix": c.get("domain_suffix") or [],
            "domain_keyword": c.get("domain_keyword") or [],
        }
    return {
        "name": state.get("name", "vps"),
        "server_ip": state["server_ip"],
        "domain": state.get("domain"),
        "cert": cert_info(state),
        "upstreams": {
            "isp": {
                "enabled": bool(ups["isp"].get("enabled")),
                "configured": bool(isp_ob),
                "server": isp_ob["server"] if isp_ob else "",
                "port": isp_ob["server_port"] if isp_ob else "",
                "username": isp_ob.get("username", "") if isp_ob else "",
                "has_password": bool(isp_ob.get("password")) if isp_ob else False,
            },
            "vps_hy2": {
                "enabled": bool(ups["vps_hy2"].get("enabled")),
                "configured": bool(hy2_ob),
                "server": hy2_ob["server"] if hy2_ob else "",
                "port": hy2_ob["server_port"] if hy2_ob else "",
                "name": ups["vps_hy2"].get("name", ""),
                "link": ups["vps_hy2"].get("link", ""),
            },
            "vps_vless": {
                "enabled": bool(ups["vps_vless"].get("enabled")),
                "configured": bool(vl_ob),
                "server": vl_ob["server"] if vl_ob else "",
                "port": vl_ob["server_port"] if vl_ob else "",
                "name": ups["vps_vless"].get("name", ""),
                "link": ups["vps_vless"].get("link", ""),
            },
        },
        "vps_sub": state.get("vps_sub") or {"url": "", "updated_at": "", "hy2_nodes": [], "vless_nodes": []},
        "categories": cats_out,
        "category_order": list(CATEGORY_ORDER),
        "quic_block": {
            "mode": (state.get("quic_block") or DEFAULT_QUIC_BLOCK).get("mode", "all"),
            "categories": list((state.get("quic_block") or DEFAULT_QUIC_BLOCK).get("categories") or []),
            "domains": list((state.get("quic_block") or DEFAULT_QUIC_BLOCK).get("domains") or []),
        },
        "domains_source": state.get("domains_source") or {"url": DEFAULT_DOMAINS_URL, "updated_at": "", "last_origin": "builtin"},
        "panel_version": PANEL_VERSION,
        "panel_update": {
            "repo": (state.get("panel_update") or {}).get("repo", DEFAULT_REPO),
            "branch": (state.get("panel_update") or {}).get("branch", DEFAULT_BRANCH),
            "has_token": bool((state.get("panel_update") or {}).get("token")),
            "updated_at": (state.get("panel_update") or {}).get("updated_at", ""),
            "last_source": (state.get("panel_update") or {}).get("last_source", ""),
        },
        "links": node_links(state),
        "debug_log": bool(state.get("debug_log")),
        "ports": {k: state["inbounds"][k]["port"] for k in ("vless", "hy2", "smart", "smart_hy2")},
    }


# ---------------------------------------------------------------- HTTP 服务

class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "nginx"
    sys_version = ""

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8", headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        try:
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ssl.SSLError, OSError):
            pass

    def _route(self):
        state = load_state()
        base = state["panel"]["path"]
        path = urllib.parse.urlsplit(self.path).path
        if path == base:
            self._send(301, "", headers={"Location": base + "/"})
            return None, None, None
        if not path.startswith(base + "/"):
            self._send(404, "404 Not Found", "text/plain")
            return None, None, None
        return state, path[len(base):], self._authed(state)

    def _authed(self, state):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "vr_session" and valid_token(state, v):
                return True
        return False

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 200000:
            raise ValueError("请求太大")
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        state, sub, authed = self._route()
        if state is None:
            return
        if sub == "/":
            with open(INDEX_HTML, "rb") as f:
                self._send(200, f.read(), "text/html; charset=utf-8")
            return
        if not authed:
            self._send(401, {"error": "未登录"})
            return
        if sub == "/api/state":
            self._send(200, state_payload(state))
        elif sub == "/api/status":
            self._send(200, {
                "a": system_status(),
                "upstreams": upstreams_status(state),
                "cert": cert_info(state),
            })
        elif sub == "/api/reboot":
            self._send(200, reboot_info(state))
        elif sub == "/api/logs":
            self._send(200, {"logs": journal(200)})
        elif sub == "/api/routed":
            self._send(200, {"rows": routed_domains(), "debug_log": bool(state.get("debug_log"))})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        state, sub, authed = self._route()
        if state is None:
            return
        if sub == "/api/panel/update-zip":
            if not authed:
                self._send(401, {"error": "未登录"})
                return
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n <= 0:
                    raise ValueError("请先选择 ZIP 压缩包")
                if n > MAX_UPLOAD_BYTES:
                    raise ValueError("ZIP 文件过大（上限 20 MB）")
                raw = self.rfile.read(n)
                fname = urllib.parse.unquote(self.headers.get("X-File-Name") or "upload.zip")
                with lock:
                    res = update_panel_from_zip(raw, filename=fname)
                self._send(200, res)
            except ValueError as e:
                self._send(400, {"error": str(e)})
            return
        try:
            data = self._body()
        except ValueError as e:
            self._send(400, {"error": str(e)})
            return
        ip = self.client_address[0]
        if sub == "/api/login":
            if login_blocked(ip):
                self._send(429, {"error": "失败次数太多，请 10 分钟后再试"})
            elif check_password(state, str(data.get("password", ""))):
                login_fails.pop(ip, None)
                self._send(200, {"ok": True}, headers={
                    "Set-Cookie": "vr_session=%s; Path=%s/; Max-Age=604800; HttpOnly; Secure; SameSite=Strict"
                                  % (make_token(state), state["panel"]["path"])})
            else:
                login_fails.setdefault(ip, []).append(time.time())
                self._send(403, {"error": "密码错误"})
            return
        if not authed:
            self._send(401, {"error": "未登录"})
            return

        try:
            if sub == "/api/logout":
                self._send(200, {"ok": True}, headers={
                    "Set-Cookie": "vr_session=; Path=%s/; Max-Age=0" % state["panel"]["path"]})

            elif sub == "/api/domain":
                domain = str(data.get("domain", "")).strip()
                force = bool(data.get("force", False))
                with lock:
                    new_state = issue_domain_cert(domain, force=force)
                self._send(200, {
                    "ok": True,
                    "message": "正式证书已申请并生效，请使用域名地址重新打开面板（并重新导入 Hysteria2 节点）",
                    "cert": cert_info(new_state),
                    "links": node_links(new_state),
                })

            elif sub == "/api/upstream/isp":
                with lock:
                    state = load_state()
                    old = dict(state["upstreams"]["isp"])
                    if data.get("clear"):
                        state["upstreams"]["isp"] = {"enabled": False, "outbound": None}
                        ok, msg = apply_config(state)
                        if ok:
                            save_state(state)
                            msg = "已清除 SOCKS5 静态 ISP 配置，对应分类已回退本机直连"
                        else:
                            state["upstreams"]["isp"] = old
                        self._send(200 if ok else 400, {"ok": ok, "message": msg, "warn": False, "state": state_payload(state)} if ok else {"error": msg})
                        return
                    outbound = parse_socks5(str(data.get("link", "")))
                    old_ob = old.get("outbound") or {}
                    if data.get("keep_password") and "password" not in outbound:
                        if (
                            old_ob.get("password")
                            and outbound.get("server") == old_ob.get("server")
                            and outbound.get("username") == old_ob.get("username")
                        ):
                            outbound["password"] = old_ob["password"]
                    enabled = bool(data.get("enabled", old.get("enabled", False)))
                    state["upstreams"]["isp"] = {"enabled": enabled, "outbound": outbound}
                    ok, msg = apply_config(state)
                    if ok:
                        save_state(state)
                    else:
                        state["upstreams"]["isp"] = old
                if not ok:
                    self._send(400, {"error": msg})
                    return
                chk = probe_upstream(state, "isp", timeout=5)
                self._send(200, {
                    "ok": True,
                    "warn": chk["warn"],
                    "message": chk["message"],
                    "state": state_payload(state),
                })

            elif sub == "/api/vps/sub":
                res = fetch_and_parse_subscription(str(data.get("source", "")))
                with lock:
                    state = load_state()
                    state["vps_sub"] = res
                    save_state(state)
                self._send(200, {
                    "ok": True,
                    "vps_sub": res,
                    "message": "识别成功：找到 %d 个 HY2 节点、%d 个 VLESS 节点" % (len(res["hy2_nodes"]), len(res["vless_nodes"])),
                })

            elif sub == "/api/vps/save":
                with lock:
                    state = load_state()
                    old_hy2 = dict(state["upstreams"]["vps_hy2"])
                    old_vl = dict(state["upstreams"]["vps_vless"])

                    hy2_link = str(data.get("hy2_link", "")).strip()
                    vl_link = str(data.get("vless_link", "")).strip()
                    hy2_en = bool(data.get("hy2_enabled", old_hy2.get("enabled", False)))
                    vl_en = bool(data.get("vless_enabled", old_vl.get("enabled", False)))

                    if hy2_link:
                        ob, name = parse_hy2_link(hy2_link)
                        state["upstreams"]["vps_hy2"] = {"enabled": hy2_en, "link": hy2_link, "name": name, "outbound": ob}
                    else:
                        state["upstreams"]["vps_hy2"] = {"enabled": False, "link": "", "name": "", "outbound": None}

                    if vl_link:
                        ob, name = parse_vless_link(vl_link)
                        state["upstreams"]["vps_vless"] = {"enabled": vl_en, "link": vl_link, "name": name, "outbound": ob}
                    else:
                        state["upstreams"]["vps_vless"] = {"enabled": False, "link": "", "name": "", "outbound": None}

                    ok, msg = apply_config(state)
                    if ok:
                        save_state(state)
                    else:
                        state["upstreams"]["vps_hy2"] = old_hy2
                        state["upstreams"]["vps_vless"] = old_vl
                if not ok:
                    self._send(400, {"error": msg})
                    return
                msgs = []
                warn = False
                for key in ("vps_hy2", "vps_vless"):
                    if (state["upstreams"][key] or {}).get("outbound"):
                        c = probe_upstream(state, key, timeout=5)
                        msgs.append(c["message"])
                        if c["warn"]:
                            warn = True
                self._send(200, {
                    "ok": True,
                    "warn": warn,
                    "message": "；".join(msgs) if msgs else "已清空另一台 VPS 节点配置",
                    "state": state_payload(state),
                })

            elif sub == "/api/upstream/toggle":
                key = str(data.get("target", ""))
                if key not in UPSTREAM_KEYS:
                    raise ValueError("未知代理模式: %s" % key)
                en = bool(data.get("enabled"))
                with lock:
                    state = load_state()
                    u = state["upstreams"][key]
                    if en and not u.get("outbound"):
                        raise ValueError("%s 尚未配置出口参数，请先填写并保存" % MODE_LABEL[key])
                    old_en = u.get("enabled", False)
                    u["enabled"] = en
                    ok, msg = apply_config(state)
                    if ok:
                        save_state(state)
                    else:
                        u["enabled"] = old_en
                if not ok:
                    self._send(400, {"error": msg})
                    return
                self._send(200, {
                    "ok": True,
                    "message": "%s 已%s" % (MODE_LABEL[key], "开启" if en else "关闭（对应分类已回退直连）"),
                    "state": state_payload(state),
                })

            elif sub == "/api/upstream/check":
                key = str(data.get("target", "isp"))
                if key not in UPSTREAM_KEYS:
                    raise ValueError("未知检测目标")
                self._send(200, probe_upstream(load_state(), key, timeout=6))

            elif sub == "/api/quic":
                mode = str(data.get("mode", "all")).strip().lower()
                if mode not in VALID_QUIC_MODES:
                    raise ValueError("不支持的 QUIC 拦截模式: %s" % mode)
                cats_in = data.get("categories")
                if cats_in is None:
                    cats = list((state.get("quic_block") or DEFAULT_QUIC_BLOCK).get("categories") or [])
                elif isinstance(cats_in, list):
                    cats = [c for c in CATEGORY_ORDER if c in cats_in]
                else:
                    raise ValueError("categories 参数格式不对")
                doms_in = data.get("domains")
                if doms_in is None:
                    doms = list((state.get("quic_block") or DEFAULT_QUIC_BLOCK).get("domains") or [])
                elif isinstance(doms_in, list):
                    doms = clean_list(doms_in)
                else:
                    raise ValueError("domains 参数格式不对")
                if mode == "custom" and not cats and not doms:
                    raise ValueError("指定网站模式下，请至少勾选一个业务分类或填写至少一个自定义域名")
                new_qb = {"mode": mode, "categories": cats, "domains": doms}
                with lock:
                    state = load_state()
                    old_qb = dict(state.get("quic_block") or DEFAULT_QUIC_BLOCK)
                    state["quic_block"] = new_qb
                    ok, msg = apply_config(state)
                    if ok:
                        save_state(state)
                    else:
                        state["quic_block"] = old_qb
                if not ok:
                    self._send(400, {"error": msg})
                    return
                self._send(200, {
                    "ok": True,
                    "message": "QUIC (UDP 443) 拦截规则已设为「%s」并生效" % QUIC_MODE_LABEL[mode],
                    "state": state_payload(state),
                })

            elif sub == "/api/routes":
                modes = data.get("modes") or {}
                with lock:
                    state = load_state()
                    old_modes = {cid: state["categories"][cid]["mode"] for cid in CATEGORY_ORDER}
                    for cid in CATEGORY_ORDER:
                        if cid in modes:
                            m = str(modes[cid])
                            if m not in VALID_MODES:
                                raise ValueError("不支持的代理模式: %s" % m)
                            state["categories"][cid]["mode"] = m
                    ok, msg = apply_config(state)
                    if ok:
                        save_state(state)
                    else:
                        for cid, m in old_modes.items():
                            state["categories"][cid]["mode"] = m
                if not ok:
                    self._send(400, {"error": msg})
                    return
                self._send(200, {"ok": True, "message": "三大类分流策略已保存并生效", "state": state_payload(state)})

            elif sub == "/api/category/domains":
                cid = str(data.get("category", ""))
                if cid not in CATEGORY_ORDER:
                    raise ValueError("未知域名分类")
                with lock:
                    state = load_state()
                    state["categories"][cid]["domain_suffix"] = clean_list(data.get("domain_suffix", []))
                    state["categories"][cid]["domain_keyword"] = clean_list(
                        data.get("domain_keyword", []),
                        re.compile(r"^[a-z0-9.-]+$"),
                    )
                    backup(rule_file(cid))
                    save_state(state)
                    write_rules(state)
                self._send(200, {
                    "ok": True,
                    "message": "%s 域名已保存，几秒内热生效" % CATEGORY_META[cid]["name"],
                    "state": state_payload(state),
                })

            elif sub == "/api/category/reset":
                cid = str(data.get("category", ""))
                if cid not in CATEGORY_ORDER:
                    raise ValueError("未知域名分类")
                catalog = _builtin_catalog()
                with lock:
                    state = load_state()
                    state["categories"][cid]["domain_suffix"] = list(catalog[cid]["domain_suffix"])
                    state["categories"][cid]["domain_keyword"] = list(catalog[cid]["domain_keyword"])
                    backup(rule_file(cid))
                    save_state(state)
                    write_rules(state)
                self._send(200, {
                    "ok": True,
                    "message": "%s 已恢复默认域名列表" % CATEGORY_META[cid]["name"],
                    "state": state_payload(state),
                })

            elif sub == "/api/domains/update":
                url = data.get("url")
                strategy = data.get("strategy", "merge")
                if strategy not in ("merge", "replace"):
                    raise ValueError("无效的更新策略")
                with lock:
                    state = load_state()
                    res = update_domain_lists(state, url=url, strategy=strategy)
                self._send(200, {"ok": True, **res, "state": state_payload(state)})

            elif sub == "/api/test":
                via = str(data.get("via", ""))
                if via not in ("direct", "isp", "vps_hy2", "vps_vless", "smart"):
                    raise ValueError("via 参数错误")
                self._send(200, exit_test(state, via))

            elif sub == "/api/debug":
                with lock:
                    state = load_state()
                    state["debug_log"] = bool(data.get("on"))
                    ok, msg = apply_config(state)
                    if ok:
                        save_state(state)
                self._send(200 if ok else 500, {"ok": ok, "message": msg, "debug_log": state["debug_log"]} if ok else {"error": msg})

            elif sub == "/api/reboot":
                cfg = {"enabled": bool(data.get("enabled")), "time": str(data.get("time", "04:00"))}
                with lock:
                    state = load_state()
                    apply_reboot_schedule(cfg)
                    state["reboot"] = cfg
                    save_state(state)
                self._send(200, reboot_info(state))

            elif sub == "/api/reboot-now":
                if data.get("confirm") != "reboot":
                    raise ValueError("缺少确认参数")
                threading.Timer(3, lambda: run(["systemctl", "reboot"])).start()
                self._send(200, {"ok": True, "message": "3 秒后重启，面板会暂时打不开，大约 1 到 2 分钟后恢复"})

            elif sub == "/api/panel/update-github":
                with lock:
                    res = update_panel_from_github(
                        repo=str(data.get("repo", "")),
                        branch=str(data.get("branch", "")),
                        token=str(data.get("token", "")),
                        keep_token=bool(data.get("keep_token", True)),
                        clear_token=bool(data.get("clear_token", False)),
                    )
                self._send(200, res)

            elif sub == "/api/panel/token-clear":
                with lock:
                    state = load_state()
                    pu = state.setdefault("panel_update", {
                        "repo": DEFAULT_REPO, "branch": DEFAULT_BRANCH, "token": "", "updated_at": "", "last_source": "",
                    })
                    pu["token"] = ""
                    save_state(state)
                self._send(200, {"ok": True, "message": "已清除保存的 GitHub 令牌", "state": state_payload(state)})

            elif sub == "/api/restart":
                with lock:
                    ok, msg = apply_config(load_state())
                self._send(200 if ok else 500, {"ok": ok, "message": msg} if ok else {"error": msg})

            elif sub == "/api/password":
                if not check_password(state, str(data.get("old", ""))):
                    raise ValueError("原密码错误")
                new = str(data.get("new", ""))
                if len(new) < 8:
                    raise ValueError("新密码至少 8 位")
                with lock:
                    state = load_state()
                    state["panel"]["salt"], state["panel"]["password_hash"] = hash_password(new)
                    state["panel"]["secret"] = secrets.token_hex(32)
                    save_state(state)
                    remove_initial_password()
                self._send(200, {"ok": True})

            else:
                self._send(404, {"error": "not found"})
        except (ValueError, KeyError) as e:
            self._send(400, {"error": str(e)})


class DynamicTLSServer(http.server.ThreadingHTTPServer):
    """支持证书热重载、按线程独立握手的 HTTPS 服务器。"""
    allow_reuse_address = True

    def __init__(self, server_address, handler_cls):
        self._ssl_lock = threading.Lock()
        self._ssl_ctx = None
        self._cert_sig = None
        super().__init__(server_address, handler_cls)
        self._get_ssl_context()

    def _get_ssl_context(self):
        state = load_state()
        crt, key = cert_paths(state, "panel")
        try:
            sig = (crt, key, os.path.getmtime(crt), os.path.getmtime(key))
        except OSError:
            sig = (crt, key, 0, 0)
        with self._ssl_lock:
            if self._ssl_ctx is None or self._cert_sig != sig:
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                ctx.minimum_version = ssl.TLSVersion.TLSv1_2
                ctx.load_cert_chain(crt, key)
                self._ssl_ctx = ctx
                self._cert_sig = sig
            return self._ssl_ctx

    def process_request_thread(self, request, client_address):
        try:
            ctx = self._get_ssl_context()
            request.settimeout(15)
            tls_sock = ctx.wrap_socket(request, server_side=True)
            tls_sock.settimeout(None)
        except (ssl.SSLError, OSError):
            self.shutdown_request(request)
            return
        super().process_request_thread(tls_sock, client_address)


def serve():
    state = load_state()
    if socket.has_ipv6:
        class Server6(DynamicTLSServer):
            address_family = socket.AF_INET6
        try:
            srv = Server6(("::", state["panel"]["port"]), Handler)
        except OSError:
            srv = DynamicTLSServer(("0.0.0.0", state["panel"]["port"]), Handler)
    else:
        srv = DynamicTLSServer(("0.0.0.0", state["panel"]["port"]), Handler)
    threading.Thread(target=post_boot_check, daemon=True).start()
    srv.serve_forever()


# ---------------------------------------------------------------- 命令行

def port_free(port):
    for fam, typ in ((socket.AF_INET, socket.SOCK_STREAM), (socket.AF_INET, socket.SOCK_DGRAM)):
        s = socket.socket(fam, typ)
        try:
            s.bind(("0.0.0.0", port))
        except OSError:
            return False
        finally:
            s.close()
    return True


def pick_port(env, used):
    if env and os.environ.get(env):
        return int(os.environ[env])
    while True:
        p = secrets.randbelow(40000) + 20000
        if p not in used and port_free(p):
            used.add(p)
            return p


def self_signed(name, cn):
    try:
        ipaddress.ip_address(cn)
        san = "IP:" + cn
    except ValueError:
        san = "DNS:" + cn
    crt = os.path.join(ETC, name + ".crt")
    key = os.path.join(ETC, name + ".key")
    cmd = [
        "openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
        "-nodes", "-days", "3650", "-subj", "/CN=" + cn,
        "-addext", "subjectAltName=" + san,
        "-keyout", key, "-out", crt,
    ]
    code, out = run(cmd)
    if code != 0:
        cmd_old = [
            "openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
            "-nodes", "-days", "3650", "-subj", "/CN=" + cn,
            "-keyout", key, "-out", crt,
        ]
        code, out = run(cmd_old)
        if code != 0:
            raise SystemExit("生成自签名证书失败: " + out)
    os.chmod(key, 0o600)


def detect_ip():
    for url in ("https://api.ipify.org", "https://ipv4.icanhazip.com", "https://ifconfig.me/ip"):
        try:
            with urllib.request.urlopen(url, timeout=5) as r:
                ip = r.read().decode().strip()
                ipaddress.ip_address(ip)
                return ip
        except Exception:  # noqa: BLE001
            continue
    raise SystemExit("无法检测公网 IP，请用 SERVER_IP=1.2.3.4 指定")


def cmd_init():
    if os.path.exists(STATE):
        print("已存在 %s，跳过初始化" % STATE)
        return
    os.makedirs(ETC, exist_ok=True)
    os.chmod(ETC, 0o700)
    code, out = run([SINGBOX, "generate", "reality-keypair"])
    keys = dict(re.findall(r"(PrivateKey|PublicKey):\s*(\S+)", out))
    used = set()
    password = secrets.token_urlsafe(9)
    salt, h = hash_password(password)
    catalog = _builtin_catalog()
    state = {
        "name": os.environ.get("NODE_NAME", "vps-relay"),
        "server_ip": os.environ.get("SERVER_IP") or detect_ip(),
        "panel": {"port": pick_port("PANEL_PORT", used), "path": "/" + secrets.token_urlsafe(9),
                  "salt": salt, "password_hash": h, "secret": secrets.token_hex(32)},
        "inbounds": {
            "vless": {"port": pick_port("VLESS_PORT", used), "uuid": run([SINGBOX, "generate", "uuid"])[1],
                      "sni": os.environ.get("REALITY_SNI", "www.microsoft.com"),
                      "private_key": keys["PrivateKey"], "public_key": keys["PublicKey"],
                      "short_id": secrets.token_hex(8)},
            "smart": {"port": pick_port("SMART_PORT", used), "uuid": run([SINGBOX, "generate", "uuid"])[1],
                      "short_id": secrets.token_hex(8)},
            "hy2": {"port": pick_port("HY2_PORT", used), "password": secrets.token_urlsafe(16), "sni": "www.bing.com"},
            "smart_hy2": {"port": pick_port("SMART_HY2_PORT", used), "password": secrets.token_urlsafe(16)},
        },
        "probe": {
            "isp": pick_port("", used),
            "vps_hy2": pick_port("", used),
            "vps_vless": pick_port("", used),
            "smart": pick_port("", used),
        },
        "upstreams": {
            "isp": {"enabled": False, "outbound": None},
            "vps_hy2": {"enabled": False, "link": "", "name": "", "outbound": None},
            "vps_vless": {"enabled": False, "link": "", "name": "", "outbound": None},
        },
        "vps_sub": {"url": "", "updated_at": "", "hy2_nodes": [], "vless_nodes": []},
        "categories": {
            cid: {
                "mode": "direct",
                "domain_suffix": list(catalog[cid]["domain_suffix"]),
                "domain_keyword": list(catalog[cid]["domain_keyword"]),
            }
            for cid in CATEGORY_ORDER
        },
        "domains_source": {
            "url": DEFAULT_DOMAINS_URL,
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "last_origin": "builtin",
        },
        "panel_update": {
            "repo": os.environ.get("REPO", DEFAULT_REPO),
            "branch": os.environ.get("BRANCH", DEFAULT_BRANCH),
            "token": "",
            "updated_at": "",
            "last_source": "",
        },
        "quic_block": {
            "mode": DEFAULT_QUIC_BLOCK["mode"],
            "categories": list(DEFAULT_QUIC_BLOCK["categories"]),
            "domains": list(DEFAULT_QUIC_BLOCK["domains"]),
        },
        "schema_version": SCHEMA_VERSION,
        "domains_version": DOMAINS_VERSION,
    }
    self_signed("hy2", "www.bing.com")
    self_signed("panel", state["server_ip"])
    if os.environ.get("ISP_PROXY"):
        state["upstreams"]["isp"]["outbound"] = parse_socks5(os.environ["ISP_PROXY"])
    save_state(state)
    write_rules(state)
    cfg = build_config(state)
    write_json(CONFIG, cfg)
    ok, out = check_config(cfg)
    if not ok:
        raise SystemExit("sing-box 配置检查失败:\n" + out)
    with open(os.path.join(ETC, ".initial-password"), "w", encoding="utf-8") as f:
        f.write(password)
    os.chmod(os.path.join(ETC, ".initial-password"), 0o600)


def cmd_info():
    state = load_state()
    links = node_links(state)
    ci = cert_info(state)
    print("管理面板: " + panel_url(state))
    if ci["using_domain_cert"] and not ci["self_signed"] and not ci["expired"]:
        print("HTTPS 证书: 正式证书 (%s，到期时间: %s)" % (ci["domain"], ci["not_after"] or "未知"))
    elif ci["expired"]:
        print("HTTPS 证书: 已过期！请运行 vps-relay set-domain %s --force 续期" % (ci["domain"] or "你的域名"))
    else:
        print("HTTPS 证书: 自签名证书（可运行 vps-relay set-domain 你的域名 申请正式证书）")
    pw_file = os.path.join(ETC, ".initial-password")
    if os.path.exists(pw_file):
        print("初始密码: %s  （改密码后自动删除）" % open(pw_file, encoding="utf-8").read().strip())
    print("\n节点 1  Hysteria2（本机直连）:\n%s" % links["hy2"])
    print("\n节点 2  VLESS-Reality（本机直连）:\n%s" % links["vless"])
    print("\n节点 3  智能分流 VLESS-Reality（按三大类分流规则路由）:\n%s" % links["smart"])
    print("\n节点 4  智能分流 Hysteria2（按三大类分流规则路由）:\n%s" % links["smart_hy2"])

    print("\n代理出口状态（默认直连，按开关控制）:")
    for key in UPSTREAM_KEYS:
        u = state["upstreams"][key]
        ob = u.get("outbound")
        sw = "开启" if u.get("enabled") else "关闭"
        addr = "%s:%s" % (ob["server"], ob["server_port"]) if ob else "未配置"
        print("  - %-10s [%s] %s" % (MODE_LABEL[key], sw, addr))

    qb = state.get("quic_block") or DEFAULT_QUIC_BLOCK
    qmode = qb.get("mode", "all")
    qdetail = QUIC_MODE_LABEL.get(qmode, qmode)
    if qmode == "custom":
        parts = [CATEGORY_META[c]["short"] for c in (qb.get("categories") or []) if c in CATEGORY_META]
        if qb.get("domains"):
            parts.append("自定义 %d 个域名" % len(qb["domains"]))
        qdetail += " (%s)" % ("、".join(parts) or "未指定")
    print("\nQUIC (UDP 443) 拦截: %s" % qdetail)

    print("\n三大类分流策略:")
    for cid in CATEGORY_ORDER:
        c = state["categories"][cid]
        eff = effective_mode(state, cid)
        mode = c["mode"]
        note = "" if eff == mode else "（开关未开或未配置，当前回退直连）"
        print("  - %s (%d 域名): 设定=%s -> 实际=%s%s" % (
            CATEGORY_META[cid]["name"], len(c["domain_suffix"]), MODE_LABEL[mode], MODE_LABEL[eff], note
        ))


def cmd_cert_status():
    print(json.dumps(cert_info(load_state()), ensure_ascii=False, indent=2))


def cmd_set_domain(domain, force=False):
    print("正在为 %s 申请/更新 Let's Encrypt 证书（需要本机 TCP 80 端口可从外网访问）..." % domain)
    try:
        state = issue_domain_cert(domain, force=force)
    except ValueError as e:
        raise SystemExit(str(e))
    run(["systemctl", "restart", "vps-relay-panel"])
    print("完成，证书已安装并自动续期。")
    print("管理面板: " + panel_url(state))
    links = node_links(state)
    print("两个 Hysteria2 节点链接已更新，请在客户端重新导入:\n%s\n%s" % (links["hy2"], links["smart_hy2"]))


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "info"
    if cmd == "serve":
        serve()
    elif cmd == "init":
        cmd_init()
    elif cmd == "apply":
        ok, msg = apply_config(load_state())
        print(msg)
        sys.exit(0 if ok else 1)
    elif cmd == "sync":
        try:
            changed = _sync_config_only()
            print("CHANGED" if changed else "UNCHANGED")
            sys.exit(0)
        except ValueError as e:
            print(str(e), file=sys.stderr)
            sys.exit(1)
    elif cmd == "info":
        cmd_info()
    elif cmd == "cert-status":
        cmd_cert_status()
    elif cmd == "reset-password":
        state = load_state()
        pw = secrets.token_urlsafe(9)
        state["panel"]["salt"], state["panel"]["password_hash"] = hash_password(pw)
        state["panel"]["secret"] = secrets.token_hex(32)
        save_state(state)
        remove_initial_password()
        print("新密码: " + pw)
    elif cmd == "update-domains":
        state = load_state()
        url = sys.argv[2] if len(sys.argv) > 2 else None
        res = update_domain_lists(state, url=url, strategy="merge")
        print("%s：%s" % (res["message"], json.dumps(res["summary"], ensure_ascii=False)))
    elif cmd == "set-quic" and len(sys.argv) > 2:
        mode = sys.argv[2].strip().lower()
        if mode not in VALID_QUIC_MODES:
            raise SystemExit("请指定模式: all | smart | custom | off")
        state = load_state()
        qb = dict(state.get("quic_block") or DEFAULT_QUIC_BLOCK)
        qb["mode"] = mode
        state["quic_block"] = qb
        ok, msg = apply_config(state)
        if ok:
            save_state(state)
        print("%s（QUIC 拦截: %s）" % (msg, QUIC_MODE_LABEL[mode]))
        sys.exit(0 if ok else 1)
    elif cmd == "reset-rules":
        state = load_state()
        res = update_domain_lists(state, url="", strategy="replace")
        print("已恢复内置默认三大类域名清单：%s" % json.dumps(res["summary"], ensure_ascii=False))
    elif cmd == "set-domain" and len(sys.argv) > 2:
        cmd_set_domain(sys.argv[2], force=("--force" in sys.argv[3:]))
    elif cmd == "set-upstream" and len(sys.argv) > 2:
        state = load_state()
        state["upstreams"]["isp"]["outbound"] = parse_socks5(sys.argv[2])
        ok, msg = apply_config(state)
        if ok:
            save_state(state)
        print(msg)
        sys.exit(0 if ok else 1)
    elif cmd == "set-vps-hy2" and len(sys.argv) > 2:
        state = load_state()
        ob, name = parse_hy2_link(sys.argv[2])
        state["upstreams"]["vps_hy2"].update(link=sys.argv[2].strip(), name=name, outbound=ob)
        ok, msg = apply_config(state)
        if ok:
            save_state(state)
        print(msg)
        sys.exit(0 if ok else 1)
    elif cmd == "set-vps-vless" and len(sys.argv) > 2:
        state = load_state()
        ob, name = parse_vless_link(sys.argv[2])
        state["upstreams"]["vps_vless"].update(link=sys.argv[2].strip(), name=name, outbound=ob)
        ok, msg = apply_config(state)
        if ok:
            save_state(state)
        print(msg)
        sys.exit(0 if ok else 1)
    elif cmd == "clear-upstream":
        target = sys.argv[2] if len(sys.argv) > 2 else "isp"
        if target not in UPSTREAM_KEYS:
            raise SystemExit("请指定 isp / vps_hy2 / vps_vless")
        state = load_state()
        if target == "isp":
            state["upstreams"]["isp"] = {"enabled": False, "outbound": None}
        else:
            state["upstreams"][target] = {"enabled": False, "link": "", "name": "", "outbound": None}
        ok, msg = apply_config(state)
        if ok:
            save_state(state)
        print(msg)
        sys.exit(0 if ok else 1)
    else:
        print(__doc__)
        sys.exit(1)


if __name__ == "__main__":
    main()
