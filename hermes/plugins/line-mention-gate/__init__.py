"""LINE 群組只在被 @ 時回應。

Hermes v0.22.5 的 LINE adapter 會回應允許群組裡的每一則訊息，沒有 require_mention。
這個 plugin 掛在 pre_gateway_dispatch：群組／聊天室訊息沒 @ 到小鳥就 skip（不呼叫模型），
有 @ 就把開頭的 @小鳥 拿掉再放行，讓「@小鳥啾啾 /approve」這類指令也能被辨識。

另外兩條放行規則（2026-10-29）：
- 訊息開頭是「小鳥」「啾啾」「小鳥啾啾」（新版 LINE PC 不能 @ 官方帳號）
- 整句是 /approve、/approve session、/approve always、/deny

群組圖片先靜默保留最近一張的記憶體索引 10 分鐘；同一群組同一位授權者
叫小鳥並要求看圖時才附上圖片。實際圖片由 LINE adapter 的快取管理。

判斷依據是 LINE webhook 原始事件的 message.mention.mentionees[].isSelf，
adapter 會把原始事件放在 event.raw_message。
"""

import datetime
import json
import logging
import os
import pathlib
import re
import time

logger = logging.getLogger(__name__)

GROUP_CHAT_TYPES = {"group", "room"}

# 文字開頭觸發：小鳥啾啾 / 小鳥 / 啾啾（前面可有 @，後面可接空白或標點）
KEYWORD_RE = re.compile(r"^[@＠]?(小鳥啾啾|小鳥|啾啾)[\s,，:：、!！]*")

# 核准指令：/approve、/approve session、/approve always、/deny
APPROVAL_RE = re.compile(r"^/(approve|deny)(\s+(session|always))?\s*$", re.IGNORECASE)

# Retain only an in-memory reference; the adapter manages its own media cache.
IMAGE_TTL_SECONDS = 600
IMAGE_MAX_ENTRIES = 100
_pending_images = {}
IMAGE_REQUEST_RE = re.compile(r"(?:圖|照片|相片|圖片|影像|image|photo)", re.IGNORECASE)
IMAGE_ACTION_RE = re.compile(r"(?:看|讀|辨識|分析|描述|解讀|認|是什麼|內容|查看|inspect|read|analy[sz]e)", re.IGNORECASE)


def _image_key(event, source, gateway):
    raw = getattr(event, "raw_message", None)
    raw_source = raw.get("source", {}) if isinstance(raw, dict) else {}
    user_id = raw_source.get("userId")
    chat_id = getattr(source, "chat_id", None)
    if not user_id or user_id != getattr(source, "user_id", None) or not chat_id:
        return None
    if not gateway or not gateway._is_user_authorized_for_source(source):
        return None
    return (chat_id, user_id)


def _cache_image(event, source, gateway):
    now = time.monotonic()
    for key, value in list(_pending_images.items()):
        if now - value[0] > IMAGE_TTL_SECONDS:
            _pending_images.pop(key, None)
    key = _image_key(event, source, gateway)
    if not key:
        return
    _pending_images.pop(key, None)
    paths = getattr(event, "media_urls", None) or []
    types = getattr(event, "media_types", None) or []
    if paths and types and types[0].startswith("image/") and pathlib.Path(paths[0]).is_file():
        if len(_pending_images) >= IMAGE_MAX_ENTRIES:
            _pending_images.pop(next(iter(_pending_images)))
        _pending_images[key] = (now, paths[0], types[0])


def _attach_requested_image(event, source, gateway, text):
    if not IMAGE_REQUEST_RE.search(text) or not IMAGE_ACTION_RE.search(text):
        return
    key = _image_key(event, source, gateway)
    if not key:
        return
    cached = _pending_images.pop(key, None)
    if cached and time.monotonic() - cached[0] <= IMAGE_TTL_SECONDS and pathlib.Path(cached[1]).is_file():
        event.media_urls = [cached[1]]
        event.media_types = [cached[2]]


def _platform_name(source):
    platform = getattr(source, "platform", None)
    return str(getattr(platform, "value", platform) or "").lower()


def _log_group_message(event, source):
    """群組每則文字訊息都存檔（不呼叫模型），給每晚的異動掃描用。失敗不影響放行判斷。

    存到 $HERMES_HOME/group-logs/<chat_id>/<YYYY-MM-DD>.jsonl。
    """
    try:
        text = (getattr(event, "text", "") or "").strip()
        if not text:
            return
        home = pathlib.Path(os.environ.get("HERMES_HOME") or pathlib.Path.home() / ".hermes")
        chat_id = str(getattr(source, "chat_id", "") or "unknown")
        now = datetime.datetime.now()
        folder = home / "group-logs" / chat_id
        folder.mkdir(parents=True, exist_ok=True)
        record = {
            "ts": now.isoformat(timespec="seconds"),
            "user_id": getattr(source, "user_id", None),
            "user_name": getattr(source, "user_name", None),
            "text": text,
        }
        with open(folder / f"{now:%Y-%m-%d}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as exc:  # noqa: BLE001
        logger.warning("line-mention-gate: group log failed: %s", exc)


def _self_mentions(raw):
    message = (raw or {}).get("message") or {}
    mentionees = ((message.get("mention") or {}).get("mentionees")) or []
    return [m for m in mentionees if m.get("isSelf")]


def _strip_mention(text, mention):
    """拿掉 @小鳥 那一段；位置對不上時退回「去掉開頭的 @xxx」。"""
    start, length = mention.get("index"), mention.get("length")
    if isinstance(start, int) and isinstance(length, int) and text[start:start + 1] == "@":
        return (text[:start] + text[start + length:]).strip()
    return re.sub(r"^@\S+\s*", "", text).strip()


def gate(event, **kwargs):
    source = getattr(event, "source", None)
    if source is None or _platform_name(source) != "line":
        return None
    if getattr(source, "chat_type", "dm") not in GROUP_CHAT_TYPES:
        return None  # 私訊照常

    _log_group_message(event, source)

    raw = getattr(event, "raw_message", None)
    message = raw.get("message", {}) if isinstance(raw, dict) else {}
    if message.get("type") == "image":
        try:
            _cache_image(event, source, kwargs.get("gateway"))
        except Exception:
            logger.exception("line-mention-gate: image cache failed")
        return {"action": "skip", "reason": "line-group-image-awaiting-request"}
    mentions = _self_mentions(raw if isinstance(raw, dict) else None)
    if not mentions:
        text = (getattr(event, "text", "") or "").strip()
        # /approve、/deny 不用叫小鳥也放行（授權檢查仍由 gateway 做）
        if APPROVAL_RE.match(text):
            logger.info("line-mention-gate: approval command in %s, passing through", source.chat_type)
            return None
        # 新版 LINE PC 不能 @ 官方帳號：開頭打「小鳥」「啾啾」（可加 @）也算叫到
        m = KEYWORD_RE.match(text)
        if m:
            rest = text[m.end():].strip()
            _attach_requested_image(event, source, kwargs.get("gateway"), rest)
            logger.info("line-mention-gate: keyword trigger in %s, passing through", source.chat_type)
            return {"action": "rewrite", "text": rest or "（叫了小鳥，但沒有說話）"}
        return {"action": "skip", "reason": "line-group-not-mentioned"}

    text = _strip_mention(getattr(event, "text", "") or "", mentions[0])
    _attach_requested_image(event, source, kwargs.get("gateway"), text)
    logger.info("line-mention-gate: mentioned in %s, passing through", source.chat_type)
    return {"action": "rewrite", "text": text or "（被 @ 了，但沒有說話）"}


def register(ctx):
    ctx.register_hook("pre_gateway_dispatch", gate)
