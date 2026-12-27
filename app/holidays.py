"""Праздники: меню на событие (Новый год и т.п.) по разделам, подготовка по дням, КБЖУ на человека.

Блюда праздника живут отдельно от плана: в «Покупки», «Дома» и списание они не попадают."""
from __future__ import annotations

import json
import re
from datetime import date

from .domain import NotFound, get_recipe
from .units import fmt_qty, norm_name

SECTIONS = ("Закуски", "Горячее", "Салаты", "Гарниры", "Десерты", "Напитки")
STATUSES = {"approved": "утверждено", "discuss": "обсуждаем"}
_STATUS_IN = {"approved": "approved", "утверждено": "approved", "discuss": "discuss", "обсуждаем": "discuss"}
_DAY_RE = re.compile(r"^\s*(\d{4}-\d{2}-\d{2}|\d{1,2}\.\d{1,2}(?:\.\d{2,4})?)\.?\s*[—–:-]?\s*(.*)$")
NUTR = (("kcal", "kcal_portion"), ("p", "protein_portion"), ("f", "fat_portion"), ("c", "carbs_portion"),
        ("fiber", "fiber_portion"))


def _event_row(conn, event):
    """event — id (число или строка с числом) или название."""
    if event is None or str(event).strip() == "":
        raise NotFound("Не указан праздник")
    s = str(event).strip()
    row = conn.execute("SELECT * FROM holiday_events WHERE id=?", (int(s),)).fetchone() if s.isdigit() else None
    if row is None:
        key = norm_name(s)
        rows = conn.execute("SELECT * FROM holiday_events ORDER BY date DESC, id DESC").fetchall()
        row = next((r for r in rows if norm_name(r["name"]) == key), None) or \
            next((r for r in rows if key in norm_name(r["name"])), None)
    if row is None:
        raise NotFound(f"Нет праздника: {event}")
    return row


def _section(section: str | None) -> str:
    s = (section or "").strip()
    for x in SECTIONS:
        if norm_name(x) == norm_name(s):
            return x
    raise ValueError("section: " + " | ".join(SECTIONS))


def _status(status: str | None) -> str:
    s = _STATUS_IN.get(norm_name(status or "discuss"))
    if not s:
        raise ValueError("status: approved (утверждено) | discuss (обсуждаем)")
    return s


def parse_prep(items, event_date: str) -> list[dict]:
    """Подготовка: [{"day": "2026-12-29", "text": "..."}] или строки «29.12 утром — курицу в холодильник».
    Год берётся из даты праздника (для 30.12 при празднике 2 января — прошлый год)."""
    ev = date.fromisoformat(event_date)
    out = []
    for it in items or []:
        if isinstance(it, dict):
            day, text = str(it.get("day") or "").strip(), str(it.get("text") or "").strip()
        else:
            m = _DAY_RE.match(str(it))
            if not m or not m.group(2).strip():
                raise ValueError(f"Подготовка: нужна дата и текст, например «29.12 утром — курицу в холодильник»: {it}")
            day, text = m.group(1), m.group(2).strip()
        if not text:
            continue
        if re.fullmatch(r"\d{1,2}\.\d{1,2}(?:\.\d{2,4})?", day):
            d, mth, *y = day.split(".")
            year = int(y[0]) + (2000 if y and len(y[0]) == 2 else 0) if y else ev.year - (int(mth) > ev.month)
            day = f"{year:04d}-{int(mth):02d}-{int(d):02d}"
        try:
            date.fromisoformat(day)
        except ValueError:
            raise ValueError(f"Подготовка: неверная дата {day}")
        out.append({"day": day, "text": text})
    return sorted(out, key=lambda x: x["day"])


def list_holidays(conn) -> list[dict]:
    return [{"id": r["id"], "name": r["name"], "date": r["date"], "guests": fmt_qty(r["guests"]),
             "dishes": r["n"]}
            for r in conn.execute("SELECT e.*, (SELECT COUNT(*) FROM holiday_dishes d WHERE d.event_id=e.id) AS n"
                                  " FROM holiday_events e ORDER BY e.date, e.id")]


def create_holiday(conn, name: str, date_: str, guests: float = 2, note: str | None = None) -> dict:
    name = (name or "").strip()
    if not name:
        raise ValueError("Нужно название праздника")
    date.fromisoformat(date_)
    if not guests or guests <= 0:
        raise ValueError("guests: больше 0")
    hid = conn.execute("INSERT INTO holiday_events(name, date, guests, note) VALUES (?,?,?,?)",
                       (name, date_, guests, note or None)).lastrowid
    return get_holiday(conn, hid)


def update_holiday(conn, event, name: str | None = None, date_: str | None = None, guests: float | None = None,
                   note: str | None = None) -> dict:
    e = _event_row(conn, event)
    if date_:
        date.fromisoformat(date_)
    if guests is not None and guests <= 0:
        raise ValueError("guests: больше 0")
    conn.execute("UPDATE holiday_events SET name=COALESCE(?, name), date=COALESCE(?, date),"
                 " guests=COALESCE(?, guests), note=COALESCE(?, note) WHERE id=?",
                 ((name or "").strip() or None, date_ or None, guests, note, e["id"]))
    return get_holiday(conn, e["id"])


def get_holiday(conn, event) -> dict:
    """Праздник целиком: разделы с блюдами (рецепт раскрыт), подготовка по дням, КБЖУ на человека."""
    e = _event_row(conn, event)
    rows = conn.execute("SELECT d.*, r.name AS rname FROM holiday_dishes d JOIN recipes r ON r.id=d.recipe_id"
                        " WHERE d.event_id=? ORDER BY d.position, d.id", (e["id"],)).fetchall()
    sections = {s: [] for s in SECTIONS}
    total = {k: 0.0 for k, _ in NUTR}
    missing_nutr, prep = [], []
    for d in rows:
        r = get_recipe(conn, d["rname"])
        dish_prep = json.loads(d["prep"] or "[]")
        sections[d["section"]].append({
            "dish_id": d["id"], "recipe_id": d["recipe_id"], "recipe": r["name"], "section": d["section"],
            "status": d["status"], "status_text": STATUSES[d["status"]], "note": d["note"], "prep": dish_prep,
            "type": r["type"], "time": r["time"], "portions": r["portions"], "per_portion": r["per_portion"],
            "ingredients": r["ingredients"], "steps": r["steps"]})
        prep += [{**p, "dish": r["name"], "dish_id": d["id"]} for p in dish_prep]
        if r["per_portion"]["kcal"] is None:
            missing_nutr.append(r["name"])
        for k, _ in NUTR:
            total[k] += r["per_portion"][k] or 0
    return {
        "id": e["id"], "name": e["name"], "date": e["date"], "guests": fmt_qty(e["guests"]), "note": e["note"],
        "sections": [{"section": s, "dishes": sections[s]} for s in SECTIONS],
        "prep": sorted(prep, key=lambda x: x["day"]),
        # каждому гостю — по порции каждого блюда
        "per_person": {k: fmt_qty(round(v, 1)) for k, v in total.items()},
        **({"no_nutrition": missing_nutr} if missing_nutr else {}),
        "dish_count": len(rows),
    }


def _dish_row(conn, dish_id: int):
    d = conn.execute("SELECT * FROM holiday_dishes WHERE id=?", (dish_id,)).fetchone()
    if not d:
        raise NotFound(f"Нет блюда праздника {dish_id}")
    return d


def _renumber(conn, event_id: int, section: str, order: list[int]) -> None:
    conn.executemany("UPDATE holiday_dishes SET position=? WHERE id=?", [(n, i) for n, i in enumerate(order, 1)])


def _section_ids(conn, event_id: int, section: str, exclude: int | None = None) -> list[int]:
    return [r[0] for r in conn.execute("SELECT id FROM holiday_dishes WHERE event_id=? AND section=? AND id IS NOT ?"
                                       " ORDER BY position, id", (event_id, section, exclude))]


def add_holiday_dish(conn, event, recipe_id: int, section: str, note: str | None = None,
                     status: str | None = None, prep: list | None = None, position: int | None = None) -> dict:
    e = _event_row(conn, event)
    sec, st = _section(section), _status(status)
    r = conn.execute("SELECT name FROM recipes WHERE id=?", (recipe_id,)).fetchone()
    if not r:
        raise NotFound(f"Нет рецепта с id {recipe_id}")
    if conn.execute("SELECT 1 FROM holiday_dishes WHERE event_id=? AND recipe_id=?", (e["id"], recipe_id)).fetchone():
        raise ValueError(f"«{r['name']}» уже в меню праздника")
    pr = json.dumps(parse_prep(prep, e["date"]), ensure_ascii=False)
    did = conn.execute("INSERT INTO holiday_dishes(event_id, recipe_id, section, position, note, status, prep)"
                       " VALUES (?,?,?,?,?,?,?)", (e["id"], recipe_id, sec, 10 ** 6, (note or "").strip() or None,
                                                    st, pr)).lastrowid
    ids = _section_ids(conn, e["id"], sec, did)
    ids.insert(len(ids) if position is None else max(0, min(position - 1, len(ids))), did)
    _renumber(conn, e["id"], sec, ids)
    return {"dish_id": did, "event": e["name"], "recipe": r["name"], "section": sec, "status": STATUSES[st]}


def update_holiday_dish(conn, dish_id: int, section: str | None = None, note: str | None = None,
                        status: str | None = None, prep: list | None = None, position: int | None = None) -> dict:
    """Не переданные поля не меняются; note="" — убрать заметку, prep=[] — убрать подготовку.
    position — место внутри раздела (с 1); при смене раздела без position блюдо встаёт в конец."""
    d = _dish_row(conn, dish_id)
    e = _event_row(conn, d["event_id"])
    sec = _section(section) if section else d["section"]
    sets, vals = [], []
    if note is not None:
        sets.append("note=?"); vals.append(note.strip() or None)
    if status is not None:
        sets.append("status=?"); vals.append(_status(status))
    if prep is not None:
        sets.append("prep=?"); vals.append(json.dumps(parse_prep(prep, e["date"]), ensure_ascii=False))
    if sec != d["section"]:
        sets.append("section=?"); vals.append(sec)
    if sets:
        conn.execute(f"UPDATE holiday_dishes SET {', '.join(sets)} WHERE id=?", (*vals, dish_id))
    if sec != d["section"] or position is not None:
        ids = _section_ids(conn, e["id"], sec, dish_id)
        ids.insert(len(ids) if position is None else max(0, min(position - 1, len(ids))), dish_id)
        _renumber(conn, e["id"], sec, ids)
        if sec != d["section"]:
            _renumber(conn, e["id"], d["section"], _section_ids(conn, e["id"], d["section"]))
    d = _dish_row(conn, dish_id)
    return {"dish_id": dish_id, "section": d["section"], "status": STATUSES[d["status"]], "note": d["note"],
            "prep": json.loads(d["prep"]), "position": d["position"]}


def move_holiday_dish(conn, dish_id: int, delta: int) -> dict:
    d = _dish_row(conn, dish_id)
    ids = _section_ids(conn, d["event_id"], d["section"])
    return update_holiday_dish(conn, dish_id, position=max(1, ids.index(dish_id) + 1 + delta))


def remove_holiday_dish(conn, dish_id: int) -> dict:
    d = _dish_row(conn, dish_id)
    r = conn.execute("SELECT name FROM recipes WHERE id=?", (d["recipe_id"],)).fetchone()
    conn.execute("DELETE FROM holiday_dishes WHERE id=?", (dish_id,))
    _renumber(conn, d["event_id"], d["section"], _section_ids(conn, d["event_id"], d["section"]))
    return {"removed": dish_id, "recipe": r["name"], "recipe_id": d["recipe_id"], "section": d["section"],
            "status": d["status"], "note": d["note"], "prep": json.loads(d["prep"]), "position": d["position"]}
