"""Telegram-уведомления: привязка по одноразовому коду, очередь отправки. Сетевой части здесь нет —
её делает app.telegram_bot (отдельный сервис с long polling)."""
from __future__ import annotations

import html
import json
import os
import secrets

USERS = ("denis", "lana")
NAMES = {"denis": "Денис", "lana": "Лана"}
CODE_TTL_MIN = 10
MAX_TRIES = 6
PUBLIC_URL = os.environ.get("KITCHEN_PUBLIC_URL", "https://46-101-183-73.sslip.io")


def bot_name(conn) -> str | None:
    r = conn.execute("SELECT value FROM settings WHERE key='telegram_bot'").fetchone()
    return json.loads(r["value"]) if r else None


def set_bot_name(conn, name: str) -> None:
    conn.execute("INSERT INTO settings(key, value) VALUES ('telegram_bot', ?) ON CONFLICT(key) DO UPDATE SET"
                 " value=excluded.value, updated_at=datetime('now')", (json.dumps(name),))


def _user(user: str) -> str:
    u = (user or "").strip().lower()
    if u not in USERS:
        raise ValueError("user: denis | lana")
    return u


def make_link_code(conn, user: str) -> dict:
    u = _user(user)
    bot = bot_name(conn)
    if not bot:
        raise ValueError("Telegram-бот ещё не настроен: нужен токен (kitchen-set-telegram-token)")
    conn.execute("DELETE FROM telegram_codes WHERE expires_at < datetime('now', '-1 day')")
    code = secrets.token_urlsafe(18)     # 24 символа [A-Za-z0-9_-] — годится для ?start=
    conn.execute("INSERT INTO telegram_codes(code, user, expires_at) VALUES (?, ?, datetime('now', ?))",
                 (code, u, f"+{CODE_TTL_MIN} minutes"))
    return {"url": f"https://t.me/{bot}?start={code}", "bot": bot, "expires_min": CODE_TTL_MIN}


def unlink(conn, user: str) -> dict:
    u = _user(user)
    n = conn.execute("DELETE FROM telegram_links WHERE user=?", (u,)).rowcount
    conn.execute("DELETE FROM telegram_outbox WHERE user=? AND sent_at IS NULL", (u,))
    return {"user": u, "unlinked": bool(n)}


def status(conn, user: str | None = None) -> dict:
    links = {r["user"]: r["linked_at"] for r in conn.execute("SELECT user, linked_at FROM telegram_links")}
    pending = conn.execute("SELECT count(*) FROM telegram_outbox WHERE sent_at IS NULL AND tries < ?",
                           (MAX_TRIES,)).fetchone()[0]
    failed = conn.execute("SELECT count(*) FROM telegram_outbox WHERE sent_at IS NULL AND tries >= ?",
                          (MAX_TRIES,)).fetchone()[0]
    out = {"bot": bot_name(conn), "users": [{"user": u, "name": NAMES[u], "linked": u in links,
                                             **({"since": links[u]} if u in links else {})} for u in USERS],
           "queue": pending, "failed": failed}
    if user:
        u = _user(user)
        out["me"] = {"user": u, "linked": u in links}
    return out


def enqueue(conn, notification_id: int) -> int:
    """Новое уведомление → в очередь каждому привязанному."""
    return conn.execute("INSERT OR IGNORE INTO telegram_outbox(notification_id, user)"
                        " SELECT ?, user FROM telegram_links", (notification_id,)).rowcount


def handle_message(conn, msg: dict) -> str | None:
    """Ответ бота на входящее сообщение или None (молчим). Только личные чаты и «/start КОД»."""
    chat = msg.get("chat") or {}
    if chat.get("type") != "private":
        return None
    text = (msg.get("text") or "").strip()
    if not text.startswith("/start"):
        return None
    parts = text.split(maxsplit=1)
    code = parts[1].strip() if len(parts) > 1 else ""
    row = conn.execute("SELECT * FROM telegram_codes WHERE code=? AND used_at IS NULL AND expires_at >= datetime('now')",
                       (code,)).fetchone() if code else None
    if not row:
        return "Бот приватный."
    conn.execute("UPDATE telegram_codes SET used_at=datetime('now') WHERE code=?", (code,))
    conn.execute("DELETE FROM telegram_links WHERE chat_id=?", (chat["id"],))
    conn.execute("INSERT INTO telegram_links(user, chat_id) VALUES (?, ?) ON CONFLICT(user) DO UPDATE SET"
                 " chat_id=excluded.chat_id, linked_at=datetime('now')", (row["user"], chat["id"]))
    return f"Подключено: {NAMES[row['user']]}. Сюда будут приходить уведомления кухни 🍳"


def due(conn, limit: int = 20) -> list[dict]:
    rows = conn.execute(
        "SELECT o.id, o.user, l.chat_id, n.title, n.text, n.link, n.actions FROM telegram_outbox o"
        " JOIN telegram_links l ON l.user=o.user JOIN notifications n ON n.id=o.notification_id"
        " WHERE o.sent_at IS NULL AND o.tries < ? AND o.next_try_at <= datetime('now') ORDER BY o.id LIMIT ?",
        (MAX_TRIES, limit)).fetchall()
    return [dict(r) for r in rows]


def render(item: dict) -> str:
    """HTML-текст сообщения: заголовок, текст, ссылка на вкладку."""
    out = f"<b>{html.escape(item['title'])}</b>"
    if item.get("text"):
        out += "\n" + html.escape(item["text"])
    url = PUBLIC_URL + "/" + (f"#{item['link']}" if item.get("link") else "")
    out += f'\n\n<a href="{html.escape(url)}">Открыть в приложении</a>'
    return out


def keyboard(item: dict) -> dict | None:
    """Кнопки «Есть» / «Закончилось» для каждого продукта из уведомления «Ещё есть?»."""
    acts = json.loads(item["actions"]) if item.get("actions") else []
    if not acts:
        return None
    return {"inline_keyboard": [[{"text": f"✅ {a['name'][:24]}: есть", "callback_data": f"has:{a['product_id']}"},
                                 {"text": "❌ Закончилось", "callback_data": f"out:{a['product_id']}"}] for a in acts[:10]]}


def handle_callback(conn, cq: dict) -> str | None:
    """Нажатие кнопки: только из привязанного личного чата."""
    chat = ((cq.get("message") or {}).get("chat") or {})
    if chat.get("type") != "private" or not conn.execute("SELECT 1 FROM telegram_links WHERE chat_id=?",
                                                         (chat.get("id"),)).fetchone():
        return None
    action, _, pid = (cq.get("data") or "").partition(":")
    if action not in ("has", "out") or not pid.isdigit():
        return None
    from . import staples
    return staples.answer(conn, action, int(pid))


def mark_sent(conn, outbox_id: int) -> None:
    conn.execute("UPDATE telegram_outbox SET sent_at=datetime('now'), error=NULL WHERE id=?", (outbox_id,))


def mark_failed(conn, outbox_id: int, error: str) -> None:
    # повтор через 1, 2, 4, 8… минут
    conn.execute("UPDATE telegram_outbox SET tries=tries+1, error=?,"
                 " next_try_at=datetime('now', '+' || (1 << tries) || ' minutes') WHERE id=?", (error[:200], outbox_id))
