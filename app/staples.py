"""Базовые продукты: расходуются без рецептов (мёд, масло, соль, чай, яйца…).

«Закончилось» — остаток 0 (точно); «Заканчивается» — флаг low; оба ставят продукт в «Покупки».
«Хватает примерно на N дней» от последней покупки/ревизии/«Есть»; срок прошёл → вопрос «Ещё есть?».
Напоминаем только про продукты, которые когда-то были дома (была покупка или ненулевой остаток) —
не внесённое/не сфотографированное не считается закончившимся.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from . import domain as d

DEFAULT_DAYS = [("мёд", 30), ("мед ", 30), ("масл", 30), ("кофе", 21), ("яйц", 10), ("молок", 5), ("сливк", 7),
                ("сахар", 60), ("соль", 90), ("перец", 90), ("соев", 45), ("чай", 30), ("чеснок", 14), ("хлеб", 4)]
CAT_DAYS = {"Молочка": 7, "Хлеб": 4, "Чай, кофе и какао": 30, "Специи и приправы": 90, "Масла и уксусы": 30,
            "Соусы": 30, "Овощи и зелень": 10, "Фрукты и ягоды": 7}


def default_days(name: str, category: str | None) -> int:
    n = (name or "").lower()
    for key, days in DEFAULT_DAYS:
        if key in n:
            return days
    return CAT_DAYS.get(category or "", 21)


def _restock(conn, pid: int) -> tuple[int | None, str | None]:
    """Последнее пополнение (покупка/ревизия/поправка вверх): id события и дата."""
    r = conn.execute("SELECT e.id, e.date FROM events e JOIN event_lines l ON l.event_id=e.id WHERE l.product_id=?"
                     " AND l.delta>0 AND e.undone_at IS NULL ORDER BY e.date DESC, e.id DESC LIMIT 1", (pid,)).fetchone()
    return (r["id"], r["date"]) if r else (None, None)


def _info(conn, p, today: date) -> dict:
    qty = d.current_qty(conn, p["id"])
    rid, rdate = _restock(conn, p["id"])
    days = p["lasts_days"] or default_days(p["name"], p["category"])
    refs = [x for x in (rdate, (p["confirmed_at"] or "")[:10]) if x]
    ref = max(refs) if refs else None
    due = None
    if ref:
        due = (date.fromisoformat(ref) + timedelta(days=days)).isoformat()
    return {"id": p["id"], "name": p["name"], "qty": qty, "unit": p["unit"], "low": bool(p["low"]), "days": days,
            "since": ref, "check_on": due, "known": rid is not None,
            "key": f"{rid}:{p['confirmed_at'] or ''}"}


def staples(conn, today: date | None = None) -> list[dict]:
    today = today or date.today()
    out = []
    for p in conn.execute("SELECT * FROM products WHERE staple=1 ORDER BY name").fetchall():
        i = _info(conn, p, today)
        state = "out" if i["qty"] <= 1e-9 else "low" if i["low"] else \
            "check" if i["check_on"] and i["check_on"] <= today.isoformat() else "ok"
        out.append({k: v for k, v in i.items() if k not in ("id", "key")} | {"state": state, "qty": d.fmt_qty(i["qty"])})
    return out


def set_staple(conn, product: str, staple: bool = True, lasts_days: int | None = None) -> dict:
    p = d.product_by_name(conn, product)
    if lasts_days is not None and not (1 <= int(lasts_days) <= 365):
        raise ValueError("lasts_days: 1–365")
    conn.execute("UPDATE products SET staple=?, lasts_days=COALESCE(?, lasts_days) WHERE id=?",
                 (int(bool(staple)), lasts_days, p["id"]))
    p = d.product_by_name(conn, p["name"])
    return {"name": p["name"], "staple": bool(p["staple"]),
            "lasts_days": p["lasts_days"] or default_days(p["name"], p["category"])}


def mark_out(conn, product: str, created_by: str | None = None) -> dict:
    """Закончилось: остаток 0 (точно). Базовый продукт попадёт в «Покупки»."""
    p = d.product_by_name(conn, product)
    r = d.adjust_stock(conn, p["name"], qty=0, reason="закончилось", created_by=created_by)
    conn.execute("UPDATE products SET low=0 WHERE id=?", (p["id"],))
    d.clear_shopping_check(conn, p["name"])        # снова нужен — старая галочка «куплено» не должна прятать
    return {**r, "in_shopping": bool(p["staple"])}


def mark_low(conn, product: str, low: bool = True) -> dict:
    """Заканчивается: продукт ещё есть, но пора купить — попадает в «Покупки»."""
    p = d.product_by_name(conn, product)
    conn.execute("UPDATE products SET low=? WHERE id=?", (int(bool(low)), p["id"]))
    if low:
        d.clear_shopping_check(conn, p["name"])
    return {"name": p["name"], "low": bool(low)}


def confirm_has(conn, product: str) -> dict:
    """«Есть»: продукт ещё дома — срок «хватает на N дней» считается заново с сегодняшнего дня."""
    p = d.product_by_name(conn, product)
    conn.execute("UPDATE products SET confirmed_at=datetime('now') WHERE id=?", (p["id"],))
    if d.current_qty(conn, p["id"]) <= 1e-9:     # отмечали «закончилось», а он есть
        d.add_found_stock(conn, p["name"], 1 if p["track_mode"] in ("count", "presence") else None, None,
                          confidence="approx", note="есть (ответ на напоминание)")
    return {"name": p["name"], "confirmed": True}


def _marked_out(conn, pid: int) -> bool:
    """Явно отмечено «закончилось» (кнопкой / в чате) после последнего пополнения — значит, было дома."""
    rid = _restock(conn, pid)[0] or 0
    return conn.execute("SELECT 1 FROM events e JOIN event_lines l ON l.event_id=e.id WHERE l.product_id=?"
                        " AND e.note='закончилось' AND e.undone_at IS NULL AND e.id>? LIMIT 1", (pid, rid)).fetchone() is not None


def shopping_items(conn) -> list[dict]:
    """Только базовые: закончились (и когда-то были дома или отмечены «закончилось») или «заканчивается».
    Небазовые (колбаса, радлер…) сами в «Покупки» не попадают — их каждый раз берут разные; если нужно
    купить — разовый пункт (add_shopping_item / «＋ В покупки»)."""
    out = []
    for p in conn.execute("SELECT * FROM products WHERE staple=1 AND never_buy=0").fetchall():
        q = d.current_qty(conn, p["id"])
        if p["low"] and q > 1e-9:
            out.append({"name": p["name"], "note": "заканчивается", "for": []})
        elif q <= 1e-9 and (_marked_out(conn, p["id"]) or _restock(conn, p["id"])[0] is not None):
            out.append({"name": p["name"], "note": "закончилось", "for": []})
    return out


def alerts(conn, today: date | None = None) -> dict:
    """Что сообщить сегодня (без повторов): out — закончились, check — «Ещё есть?»."""
    today = today or date.today()
    out, check = [], []
    for p in conn.execute("SELECT * FROM products WHERE staple=1 ORDER BY name").fetchall():
        i = _info(conn, p, today)
        if not i["known"]:
            continue                       # ни разу не было дома — не «закончилось», а просто не внесено
        kind = "out" if i["qty"] <= 1e-9 else ("check" if i["check_on"] and i["check_on"] <= today.isoformat()
                                               and not i["low"] else None)
        if not kind or conn.execute("SELECT 1 FROM staple_alerts WHERE product_id=? AND kind=? AND key=?",
                                    (p["id"], kind, i["key"])).fetchone():
            continue
        (out if kind == "out" else check).append({"product_id": p["id"], "name": p["name"], "key": i["key"]})
    return {"out": out, "check": check}


def send_alerts(conn, today: date | None = None) -> dict | None:
    from . import notifications
    today = today or date.today()
    a = alerts(conn, today)
    if not a["out"] and not a["check"]:
        return None
    lines = []
    if a["out"]:
        lines.append("❌ Закончилось (уже в «Покупках»): " + ", ".join(x["name"] for x in a["out"]))
    if a["check"]:
        lines.append("❓ Проверьте, ещё есть?: " + ", ".join(x["name"] for x in a["check"]))
    r = notifications.add_notification(conn, "Базовые продукты", "\n".join(lines), "staples",
                                       "shop" if a["out"] and not a["check"] else "home", f"staples-{today.isoformat()}",
                                       created_by="staples",
                                       actions=[{"product_id": x["product_id"], "name": x["name"]} for x in a["check"]])
    if not r.get("duplicate"):
        for kind in ("out", "check"):
            for x in a[kind]:
                conn.execute("INSERT OR IGNORE INTO staple_alerts(product_id, kind, key) VALUES (?,?,?)",
                             (x["product_id"], kind, x["key"]))
    return r


def answer(conn, action: str, product_id: int) -> str:
    """Кнопка в Telegram: has → «Есть», out → «Закончилось»."""
    p = conn.execute("SELECT name FROM products WHERE id=?", (int(product_id),)).fetchone()
    if not p:
        return "Продукт не найден"
    if action == "has":
        confirm_has(conn, p["name"])
        return f"✅ {p['name']}: есть"
    if action == "out":
        mark_out(conn, p["name"], created_by="telegram")
        return f"❌ {p['name']}: закончилось, добавлено в «Покупки»"
    return "?"
