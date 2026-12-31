"""Кормление собак: сколько осталось сухого и влажного корма и на сколько дней хватит.

Руками кормления не отмечают: раз в день (вечерняя задача, app.digest) feed() списывает дневную норму обычным
событием (source='dogs:<дата>'), поэтому остаток в запасах верный, а undo_event отменяет день («не кормили дома»).
Пока корм не внесён в запасы, списывать нечего. В день ручной сверки остатка норма не списывается:
сверенное число и есть остаток этого дня. Если задача пропускала дни, они догоняются (не больше MAX_CATCH_UP).
"""
from __future__ import annotations

import json
from datetime import date, timedelta

from . import domain as d
from .units import fmt_qty

KINDS = {"dry": ("Сухой корм", "г"), "wet": ("Паштет", "шт")}
MAX_CATCH_UP = 14


def _save(conn, key: str, value) -> None:
    conn.execute("INSERT INTO settings(key, value) VALUES (?, ?)"
                 " ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=datetime('now')",
                 (key, json.dumps(value, ensure_ascii=False)))


def config(conn) -> dict:
    return d.get_settings(conn)["dog_feeding"]


def set_feeding(conn, dry_g: dict[str, float] | None = None, spread_g: float | None = None,
                meals_per_day: int | None = None, wet_per_meal: float | None = None,
                notify: bool | None = None, warn_days: int | None = None) -> dict:
    """Переданное меняется, остальное остаётся. dry_g — {"Эльза": 170}: граммы на одно кормление."""
    c = config(conn)
    for name, g in (dry_g or {}).items():
        dog = next((x for x in c["dogs"] if d.norm_name(x["name"]) == d.norm_name(name)), None)
        if not dog:
            raise d.NotFound(f"Нет собаки «{name}». Есть: " + ", ".join(x["name"] for x in c["dogs"]))
        if not 0 <= float(g) <= 2000:
            raise ValueError("dry_g: 0–2000 г на кормление")
        dog["dry_g"] = float(g)
    for key, val, lo, hi in (("spread_g", spread_g, 0, 500), ("meals_per_day", meals_per_day, 1, 6),
                             ("wet_per_meal", wet_per_meal, 0, 20), ("warn_days", warn_days, 1, 60)):
        if val is not None:
            if not lo <= val <= hi:
                raise ValueError(f"{key}: {lo}–{hi}")
            c[key] = val
    if notify is not None:
        c["notify"] = bool(notify)
    _save(conn, "dog_feeding", c)
    return c


def set_dog_food(conn, product: str, kind: str | None) -> dict:
    """Отметить продукт кормом: dry (учёт в граммах) | wet (учёт в брусках, шт) | None — снять."""
    p = d.product_by_name(conn, product)
    if kind is not None:
        if kind not in KINDS:
            raise ValueError("kind: dry | wet | null")
        if p["unit"] != KINDS[kind][1]:
            raise ValueError(f"«{p['name']}» учитывается в «{p['unit']}», а {KINDS[kind][0].lower()} нужен в «{KINDS[kind][1]}»")
    conn.execute("UPDATE products SET dog_food=? WHERE id=?", (kind, p["id"]))
    return {"name": p["name"], "dog_food": kind}


def _per_day(c: dict, kind: str) -> tuple[float, float]:
    """Дневной расход и его разброс ±."""
    if kind == "wet":
        return c["wet_per_meal"] * c["meals_per_day"], 0.0
    return (sum(x["dry_g"] for x in c["dogs"]) * c["meals_per_day"],
            c["spread_g"] * len(c["dogs"]) * c["meals_per_day"])


def _products(conn, kind: str) -> list[dict]:
    """Корма этого вида; первым — тот, который есть дома (с него и списываем)."""
    rows = [{"id": r["id"], "name": r["name"], "unit": r["unit"], "qty": max(d.current_qty(conn, r["id"]), 0.0)}
            for r in conn.execute("SELECT id, name, unit FROM products WHERE dog_food=? ORDER BY id", (kind,))]
    return sorted(rows, key=lambda r: r["qty"] <= 1e-9)


def _last_restock(conn, kind: str) -> int | None:
    """Последний приход (покупка / сверка вверх): None — корм ещё ни разу не вносили."""
    return conn.execute("SELECT MAX(e.id) FROM events e JOIN event_lines l ON l.event_id=e.id"
                        " JOIN products p ON p.id=l.product_id WHERE p.dog_food=? AND l.delta>0 AND e.undone_at IS NULL"
                        " AND COALESCE(e.source,'') NOT IN ('freeze','defrost')", (kind,)).fetchone()[0]


def status(conn) -> dict:
    c = config(conn)
    foods = []
    for kind, (label, unit) in KINDS.items():
        per_day, spread = _per_day(c, kind)
        products = _products(conn, kind)
        qty = sum(p["qty"] for p in products)
        item = {"kind": kind, "label": label, "unit": unit, "known": _last_restock(conn, kind) is not None,
                "qty": fmt_qty(qty), "per_day": fmt_qty(per_day),
                "products": [{"name": p["name"], "qty": fmt_qty(p["qty"])} for p in products]}
        if item["known"] and per_day > 0:
            item["days_left"] = int(qty / per_day + 1e-9)
            if 0 < spread < per_day:
                item["days_min"] = int(qty / (per_day + spread) + 1e-9)
                item["days_max"] = int(qty / (per_day - spread) + 1e-9)
            item["low"] = item["days_left"] <= c["warn_days"]
        foods.append(item)
    return {"dogs": c["dogs"], "spread_g": c["spread_g"], "meals_per_day": c["meals_per_day"],
            "wet_per_meal": c["wet_per_meal"], "notify": c["notify"], "warn_days": c["warn_days"], "foods": foods,
            "log": _log(conn)}


def _log(conn, limit: int = 7) -> list[dict]:
    """Последние дни списания: [{date, dry, wet}] — сколько списано."""
    out: dict[str, dict] = {}
    for r in conn.execute("SELECT e.date, p.dog_food AS kind, -SUM(l.delta) AS qty FROM events e"
                          " JOIN event_lines l ON l.event_id=e.id JOIN products p ON p.id=l.product_id"
                          " WHERE e.source LIKE 'dogs:%' AND e.undone_at IS NULL AND p.dog_food IS NOT NULL"
                          " GROUP BY e.date, p.dog_food ORDER BY e.date DESC LIMIT ?", (limit * len(KINDS),)):
        out.setdefault(r["date"], {"date": r["date"]})[r["kind"]] = fmt_qty(r["qty"])
    return list(out.values())[:limit]


def _checked_on(conn, product_id: int, day: str) -> bool:
    """В этот день или позже остаток сверяли руками."""
    return conn.execute("SELECT 1 FROM events e JOIN event_lines l ON l.event_id=e.id WHERE l.product_id=?"
                        " AND e.source='manual' AND e.type IN ('adjust','photo_audit') AND e.undone_at IS NULL"
                        " AND e.date>=? LIMIT 1", (product_id, day)).fetchone() is not None


def feed(conn, today: date | None = None) -> list[int]:
    """Списать дневную норму за сегодня и пропущенные дни. Повторный запуск в тот же день ничего не делает."""
    today = today or date.today()
    last = d.get_settings(conn).get("dog_feeding_last")
    day = date.fromisoformat(last) + timedelta(days=1) if last else today
    day = max(day, today - timedelta(days=MAX_CATCH_UP - 1))
    if day > today:
        return []
    _save(conn, "dog_feeding_last", today.isoformat())
    if not d.stock_deduction_enabled(conn):     # списание на паузе — дни задним числом не догоняем
        return []
    c, events = config(conn), []
    while day <= today:
        lines, touched = [], []
        for kind in KINDS:
            left = _per_day(c, kind)[0]
            products = _products(conn, kind)
            if any(_checked_on(conn, p["id"], day.isoformat()) for p in products):
                continue
            for p in products:
                take = min(left, p["qty"])
                if take > 1e-9:
                    lines += d.split_deduction(conn, p["id"], take, p["unit"])
                    touched.append(p["id"])
                    left -= take
        if lines:
            events.append(d.create_event(conn, "adjust", day.isoformat(), lines, f"dogs:{day.isoformat()}", "dogs",
                                         note="кормление собак (по норме)"))
            for pid in touched:
                d.recompute_stock(conn, pid, confidence="approx")
        day += timedelta(days=1)
    return events


def send_alerts(conn) -> dict | None:
    """«Корм заканчивается» / «закончился» — по одному разу на каждый приход корма. Выключено, пока notify=false."""
    from . import notifications
    s = status(conn)
    if not s["notify"]:
        return None
    lines, keys = [], []
    for f in s["foods"]:
        if not f.get("low"):
            continue
        state = "out" if float(f["qty"]) <= 0 else "low"
        key = f"{f['kind']}-{state}-{_last_restock(conn, f['kind'])}"
        if conn.execute("SELECT 1 FROM notifications WHERE kind='dogs' AND instr(dedupe_key, ?)", (key + ";",)).fetchone():
            continue
        keys.append(key + ";")
        lines.append(f"❌ {f['label']}: по расчёту закончился" if state == "out" else
                     f"⏳ {f['label']}: осталось ≈ {f['qty']} {f['unit']}, примерно на {f['days_left']} дн.")
    if not lines:
        return None
    return notifications.add_notification(conn, "Корм для собак", "\n".join(lines), "dogs", "dogs",
                                          "dogs:" + "".join(keys), created_by="dogs")
