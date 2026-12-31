"""Вечерний дайджест «Завтра на кухне» — собирается кодом, без LLM. Запуск: python -m app.digest (таймер)."""
from __future__ import annotations

import json
from datetime import date, timedelta

from . import db, domain as d, notifications

MONTH = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября",
         "ноября", "декабря"]


def _names(items: list[str], n: int = 4) -> str:
    items = list(dict.fromkeys(items))
    return ", ".join(items[:n]) + (f" и ещё {len(items) - n}" if len(items) > n else "")


def build(conn, today: date | None = None) -> list[str]:
    today = today or date.today()
    tom = (today + timedelta(days=1)).isoformat()
    lines = []
    plans = conn.execute("SELECT pl.id, pl.meal, r.name FROM plan pl JOIN recipes r ON r.id=pl.recipe_id"
                         " WHERE pl.date=? AND pl.status='planned' ORDER BY pl.id", (tom,)).fetchall()
    if plans:
        lines.append("🍽 Готовим: " + _names([p["name"] for p in plans]))
    # разморозка: всё, что надо достать сегодня вечером или завтра (для блюд в ближайшие дни)
    tonight, tomorrow = [], []
    for pl in conn.execute("SELECT id FROM plan WHERE status='planned' AND date BETWEEN ? AND ?",
                           (today.isoformat(), (today + timedelta(days=7)).isoformat())):
        for x in d.plan_defrost(conn, pl["id"]):
            if x["take_out"] <= today.isoformat():
                tonight.append(x["name"])
            elif x["take_out"] == tom:
                tomorrow.append(x["name"])
    if tonight or tomorrow:
        lines.append("❄️ Из морозилки: " + "; ".join(
            ([f"сегодня вечером — {_names(tonight)}"] if tonight else []) + ([f"завтра — {_names(tomorrow)}"] if tomorrow else [])))
    missing = [i["name"] for i in d.shopping_list(conn, 2, today)["items"]
               if any(str(f).startswith(tom) for f in i.get("for", []))]
    if missing:
        lines.append("🛒 Не хватает: " + _names(missing))
    spoil = [i["name"] for i in d.get_spoiling(conn, 2, today)]
    if spoil:
        lines.append("⏳ Скоро испортится: " + _names(spoil))
    prep = []
    for r in conn.execute("SELECT d.prep, r.name FROM holiday_dishes d JOIN recipes r ON r.id=d.recipe_id"):
        prep += [f"{p['text']} ({r['name']})" for p in json.loads(r["prep"] or "[]") if p.get("day") == tom]
    if prep:
        lines.append("🎄 К празднику: " + _names(prep, 3))
    return lines[:5]


def send(conn, today: date | None = None) -> dict | None:
    today = today or date.today()
    lines = build(conn, today)
    if not lines:
        return None
    tom = today + timedelta(days=1)
    return notifications.add_notification(conn, "Завтра на кухне", "\n".join(lines), "digest", "plan",
                                          f"evening-{tom.isoformat()}", created_by="digest")


if __name__ == "__main__":
    db.migrate()
    from . import dogs, staples
    with db.transaction() as c:
        r = send(c)
        s = staples.send_alerts(c)
    with db.transaction() as c:
        fed = dogs.feed(c)
        g = dogs.send_alerts(c)
    show = lambda x: "nothing to send" if x is None else ("duplicate" if x.get("duplicate") else f"sent #{x['id']}")  # noqa: E731
    print("digest:", show(r), "| staples:", show(s), "| dogs:", f"{len(fed)} day(s) written off,", show(g))
