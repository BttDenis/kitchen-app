"""Сервис kitchen-telegram: long polling Telegram + отправка очереди уведомлений.
Токен — только из окружения (KITCHEN_TELEGRAM_TOKEN, файл /etc/kitchen/telegram.env); в логи не пишется."""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

from . import db, telegram as tg

TOKEN = os.environ.get("KITCHEN_TELEGRAM_TOKEN", "").strip()
API = "https://api.telegram.org/bot{}/{}"


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def call(method: str, params: dict | None = None, timeout: float = 30):
    req = urllib.request.Request(API.format(TOKEN, method), json.dumps(params or {}).encode(),
                                 {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:      # в тексте ошибки нет адреса с токеном
        try:
            desc = json.load(e).get("description", "")
        except Exception:
            desc = ""
        raise RuntimeError(f"HTTP {e.code} {desc}".strip()) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise RuntimeError(f"network: {type(e).__name__}") from None
    if not data.get("ok"):
        raise RuntimeError(data.get("description", "not ok"))
    return data["result"]


def get_offset(conn) -> int:
    r = conn.execute("SELECT value FROM settings WHERE key='telegram_offset'").fetchone()
    return int(json.loads(r["value"])) if r else 0


def set_offset(conn, off: int) -> None:
    conn.execute("INSERT INTO settings(key, value) VALUES ('telegram_offset', ?) ON CONFLICT(key) DO UPDATE SET"
                 " value=excluded.value, updated_at=datetime('now')", (json.dumps(off),))


def flush() -> None:
    with db.transaction() as conn:
        items = tg.due(conn)
    for it in items:
        try:
            msg = {"chat_id": it["chat_id"], "text": tg.render(it), "parse_mode": "HTML",
                   "disable_web_page_preview": True}
            if kb := tg.keyboard(it):
                msg["reply_markup"] = kb
            call("sendMessage", msg, timeout=20)
            with db.transaction() as conn:
                tg.mark_sent(conn, it["id"])
        except RuntimeError as e:
            log("send failed:", e)
            with db.transaction() as conn:
                tg.mark_failed(conn, it["id"], str(e))


def main() -> None:
    if not TOKEN:
        log("KITCHEN_TELEGRAM_TOKEN is not set")
        sys.exit(1)
    db.migrate()
    me = call("getMe")
    with db.transaction() as conn:
        tg.set_bot_name(conn, me["username"])
    log("bot @%s started" % me["username"])
    while True:
        try:
            flush()
            with db.transaction() as conn:
                off = get_offset(conn)
            updates = call("getUpdates", {"offset": off, "timeout": 15,
                                          "allowed_updates": ["message", "callback_query"]}, timeout=30)
            for u in updates:
                if cq := u.get("callback_query"):
                    with db.transaction() as conn:
                        text = tg.handle_callback(conn, cq)
                        set_offset(conn, u["update_id"] + 1)
                    try:
                        call("answerCallbackQuery", {"callback_query_id": cq["id"], "text": text or ""}, timeout=20)
                    except RuntimeError as e:
                        log("callback answer failed:", e)
                    continue
                with db.transaction() as conn:
                    reply = tg.handle_message(conn, u.get("message") or {})
                    set_offset(conn, u["update_id"] + 1)
                if reply:
                    try:
                        call("sendMessage", {"chat_id": u["message"]["chat"]["id"], "text": reply}, timeout=20)
                    except RuntimeError as e:
                        log("reply failed:", e)
        except RuntimeError as e:
            log("poll error:", e)
            time.sleep(15)


if __name__ == "__main__":
    main()
