"""Центр уведомлений: общий список, отметка «прочитано» своя у каждого логина (denis / lana)."""
from __future__ import annotations

import json

USERS = ("denis", "lana")
LINKS = {"home", "plan", "book", "shop", "bar", "fest", "nutr", "dogs"}
PERSON_LOGIN = {"денис": "denis", "лана": "lana"}


def _user(user: str | None) -> str:
    u = (user or "").strip().lower()
    u = PERSON_LOGIN.get(u, u)
    if u not in USERS:
        raise ValueError("user: denis | lana")
    return u


def _row(r, read: bool | None = None) -> dict:
    out = {"id": r["id"], "title": r["title"], "text": r["text"], "kind": r["kind"], "link": r["link"],
           "created_at": r["created_at"]}
    if r["actions"]:
        out["actions"] = json.loads(r["actions"])
    if read is not None:
        out["read"] = read
    return out


def add_notification(conn, title: str, text: str | None = None, kind: str | None = None, link: str | None = None,
                     dedupe_key: str | None = None, created_by: str | None = None,
                     actions: list[dict] | None = None) -> dict:
    title = (title or "").strip()
    if not title:
        raise ValueError("Нужен заголовок")
    link = (link or "").strip().lstrip("#") or None
    if link and link not in LINKS:
        raise ValueError("link — вкладка: " + " | ".join(sorted(LINKS)))
    if dedupe_key:
        old = conn.execute("SELECT * FROM notifications WHERE dedupe_key=?", (dedupe_key,)).fetchone()
        if old:
            return {**_row(old), "duplicate": True}
    cur = conn.execute("INSERT INTO notifications(title, text, kind, link, dedupe_key, created_by, actions)"
                       " VALUES (?,?,?,?,?,?,?)", (title, text, (kind or "info").strip(), link, dedupe_key or None,
                                                   created_by, json.dumps(actions, ensure_ascii=False) if actions else None))
    from . import telegram          # привязанным — в Telegram (очередь; ошибки отправки уведомлению не мешают)
    sent_to = telegram.enqueue(conn, cur.lastrowid)
    return {**_row(conn.execute("SELECT * FROM notifications WHERE id=?", (cur.lastrowid,)).fetchone()),
            "duplicate": False, "telegram": sent_to}


def list_notifications(conn, user: str, unread_only: bool = False, limit: int = 50) -> dict:
    u = _user(user)
    rows = conn.execute(
        "SELECT n.*, r.read_at FROM notifications n LEFT JOIN notification_reads r ON r.notification_id=n.id AND r.user=?"
        " ORDER BY n.id DESC", (u,)).fetchall()
    unread = sum(1 for r in rows if not r["read_at"])
    items = [_row(r, bool(r["read_at"])) for r in rows if not (unread_only and r["read_at"])][:max(1, int(limit))]
    return {"user": u, "unread": unread, "items": items}


def mark_read(conn, user: str, ids: list[int] | None = None) -> dict:
    """ids — какие отметить прочитанными; без ids — все."""
    u = _user(user)
    if ids is None:
        ids = [r["id"] for r in conn.execute("SELECT id FROM notifications")]
    for i in ids:
        conn.execute("INSERT OR IGNORE INTO notification_reads(notification_id, user)"
                     " SELECT id, ? FROM notifications WHERE id=?", (u, int(i)))
    return {"user": u, "unread": list_notifications(conn, u, True)["unread"]}
