"""«Съели / выпили»: рецепт, коктейль, блюдо из «Праздника», продукт из запасов или незнакомая еда.

Одно событие (type='cooked', source='eat:<тип>:<id>') — списание из запасов (если включено) и строки КБЖУ
каждому человеку. Отмена события (undo_event) возвращает обе части.
Списание не уходит в минус: не хватило или остатка нет — берём сколько есть и помечаем «проверить».
"""
from __future__ import annotations

from datetime import date

from . import cocktails as ck
from .domain import (NotFound, create_event, current_qty, fmt_qty, norm_name, pack_convert, recompute_stock,
                     split_deduction, stock_deduction_enabled, _recipe_needs, product_by_name)
from .units import canon_unit, convert

TYPES = ("recipe", "cocktail", "holiday_dish", "product", "food")
NUTR = (("kcal", "kcal"), ("protein", "protein"), ("fat", "fat"), ("carbs", "carbs"), ("fiber", "fiber"))
_ALIASES = {"p": "protein", "f": "fat", "c": "carbs", "белки": "protein", "жиры": "fat", "углеводы": "carbs",
            "ккал": "kcal", "клетчатка": "fiber"}


def _people_shares(conn, persons) -> dict[int, float]:
    """«Денис» | «Лана» | «оба» | ["Денис", "Лана"] | {"Денис": 0.6, "Лана": 0.4} → {person_id: доля}."""
    people = conn.execute("SELECT id, name FROM people ORDER BY id").fetchall()
    if not people:
        raise ValueError("Нет людей в «Питании»")

    def pid(name) -> int:
        k = norm_name(str(name))
        k = {"denis": "денис", "lana": "лана"}.get(k, k)
        p = next((x for x in people if norm_name(x["name"]) == k or str(x["id"]) == k), None)
        if not p:
            raise NotFound(f"Нет человека «{name}». Есть: " + ", ".join(x["name"] for x in people))
        return p["id"]

    if persons is None or (isinstance(persons, str) and norm_name(persons) in ("оба", "both", "все", "мы", "")):
        w = {p["id"]: 1.0 for p in people}
    elif isinstance(persons, str):
        w = {pid(persons): 1.0}
    elif isinstance(persons, dict):
        w = {}
        for k, v in persons.items():
            if float(v or 0) > 0:
                w[pid(k)] = w.get(pid(k), 0) + float(v)
    else:
        w = {pid(x): 1.0 for x in persons}
    total = sum(w.values())
    if total <= 0:
        raise ValueError("Кто съел — доли должны быть больше 0")
    return {k: v / total for k, v in w.items()}


def _nutrition(nutrition: dict | None) -> dict | None:
    if not nutrition:
        return None
    out = {}
    for k, v in nutrition.items():
        k = _ALIASES.get(str(k).lower(), str(k).lower())
        if k in dict(NUTR) and v not in (None, ""):
            out[k] = float(v)
    return out or None


def _to_product_qty(p, qty: float, unit: str | None) -> float | None:
    """Количество в единице продукта; None — несравнимо."""
    q, u = convert(qty, unit or p["unit"])
    if canon_unit(u)[0] == canon_unit(p["unit"])[0]:
        return q
    if (packed := pack_convert(q, u, p["pack_qty"])) is not None:
        return packed
    per = ck._available(p, 1.0, q, u)    # сколько единиц ингредиента в 1 единице продукта
    return q / per if per else None


def _deduct(conn, needs: list[tuple]) -> tuple[list, list, list, set]:
    """needs: [(product_row, qty в единице продукта | None, текст)] → строки события, списано, пропущено, проверить."""
    lines, done, skipped, check = [], [], [], set()
    for p, q, text in needs:
        if p["track_mode"] == "presence":
            continue
        if q is None:
            skipped.append({"name": p["name"], "need": text, "why": "единицы не сравнимы"})
            check.add(p["id"])
            continue
        avail = max(current_qty(conn, p["id"]), 0.0)
        take = min(q, avail)
        if take > 0:
            lines.extend(split_deduction(conn, p["id"], take, p["unit"]))
            done.append({"name": p["name"], "qty": fmt_qty(take), "unit": p["unit"]})
        if q > avail + 1e-9:
            check.add(p["id"])
            skipped.append({"name": p["name"], "need": f"{fmt_qty(q)} {p['unit']}",
                            "why": f"не хватило, было {fmt_qty(avail)}"})
    return lines, done, skipped, check


def _product(conn, pid: int):
    return conn.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()


def log_consumption(conn, item_type: str, item, persons=None, amount: float | None = None, unit: str | None = None,
                    date_: str | None = None, nutrition: dict | None = None, extras: list[str] | None = None,
                    created_by: str | None = None) -> dict:
    """item_type: recipe | cocktail | holiday_dish | product | food.
    amount/unit: порции рецепта/блюда, бокалы коктейля, г/мл/шт продукта. Для food — только КБЖУ (nutrition).
    extras — для коктейля: какие необязательные добавки использовали (списываются только они)."""
    t = (item_type or "").strip().lower()
    if t not in TYPES:
        raise ValueError("item_type: " + " | ".join(TYPES))
    day = date_ or date.today().isoformat()
    shares = _people_shares(conn, persons)
    nut = _nutrition(nutrition)
    deduct = stock_deduction_enabled(conn) and t != "food"
    needs: list[tuple] = []
    per_unit: dict | None = None        # КБЖУ на 1 единицу amount
    amt = float(amount) if amount not in (None, "") else None

    if t in ("recipe", "holiday_dish"):
        if t == "holiday_dish":
            row = conn.execute("SELECT recipe_id FROM holiday_dishes WHERE id=?", (int(item),)).fetchone()
            if not row:
                raise NotFound(f"Нет блюда праздника {item}")
            rid = row["recipe_id"]
        else:
            rid = int(item) if str(item).isdigit() else None
        r = conn.execute("SELECT * FROM recipes WHERE id=?", (rid,)).fetchone() if rid else \
            next((x for x in conn.execute("SELECT * FROM recipes") if norm_name(x["name"]) == norm_name(str(item))), None)
        if not r:
            raise NotFound(f"Нет рецепта «{item}»")
        amt = amt or 1.0
        what, src, unit = r["name"], f"eat:{t}:{item if t == 'holiday_dish' else r['id']}", "порц"
        if deduct:
            for pid, n in _recipe_needs(conn, r["id"], amt / (r["servings"] or 1)).items():
                ok = n["known"] and not n["mismatch"]
                needs.append((_product(conn, pid), n["qty"] if ok else None, "; ".join(x for x in n["texts"] if x) or "?"))
        per_unit = {k: r[f"{k}_portion"] for k, _ in NUTR if r[f"{k}_portion"] is not None} or None
    elif t == "cocktail":
        c = ck.get_cocktail(conn, item)
        amt = amt or 1.0
        what, src, unit = c["name"], f"eat:cocktail:{c['id']}", "бокал"
        want = {norm_name(x) for x in (extras or [])}
        if deduct:
            for i in c["ingredients"]:
                if i.get("optional") and norm_name(i["product"]) not in want and norm_name(i["name"]) not in want:
                    continue
                p = product_by_name(conn, i["product"])
                try:
                    q = float(str(i["qty"]).replace(",", ".")) * amt / (float(c["servings"]) or 1)
                except (TypeError, ValueError):
                    q = None
                pq = _to_product_qty(p, q, i["unit"]) if q is not None else None
                if pq is None and i.get("optional"):
                    continue     # «10 мл сока», «долька» лайма — количество не сравнить, просто не списываем
                needs.append((p, pq, f"{i['qty'] or ''} {i['unit'] or ''}".strip() or "?"))
    elif t == "product":
        p = product_by_name(conn, str(item))
        amt = amt if amt is not None else 1.0
        unit = unit or p["unit"]
        what, src = p["name"], f"eat:product:{p['id']}"
        q = _to_product_qty(p, amt, unit)
        if deduct:
            needs.append((p, q, f"{fmt_qty(amt)} {unit}"))
        g, gu = convert(amt, unit)
        if p["kcal_100g"] is not None and canon_unit(gu)[0] in ("г", "мл"):
            k = g / 100
            total = {"kcal": p["kcal_100g"] * k, "protein": (p["protein_100g"] or 0) * k,
                     "fat": (p["fat_100g"] or 0) * k, "carbs": (p["carbs_100g"] or 0) * k}
            per_unit = {kk: v / amt for kk, v in total.items()} if amt else None
    else:   # food — незнакомая еда (по фото): только КБЖУ
        what, src = str(item).strip() or "Еда", "eat:food"
        if not nut:
            raise ValueError("Для незнакомой еды нужно КБЖУ (nutrition)")
        amt = amt or 1.0
        unit = unit or ("порц" if amt != 1 else None)    # «1 порц» ничего не добавляет к названию

    lines, done, skipped, check = _deduct(conn, needs)
    eid = create_event(conn, "cooked", day, lines, src, created_by, note=what)
    for pid in {l[0] for l in lines} | check:
        recompute_stock(conn, pid, confidence="check" if pid in check else None)

    names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM people")}
    intake = []
    for person, share in shares.items():
        part = amt * share
        if nut:      # КБЖУ на всё количество → делим по долям
            vals = {k: round(v * share, 1) for k, v in nut.items()}
        elif per_unit:
            vals = {k: round(v * part, 1) for k, v in per_unit.items()}
        else:
            vals = {}
        conn.execute(
            "INSERT INTO intake(person_id, date, what, event_id, servings, unit, kcal, protein, fat, carbs, fiber)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (person, day, what, eid, round(part, 3), unit, vals.get("kcal"), vals.get("protein"), vals.get("fat"),
             vals.get("carbs"), vals.get("fiber")))
        intake.append({"person": names[person], "amount": fmt_qty(part), "unit": unit, **vals})
    return {"event_id": eid, "what": what, "type": t, "date": day, "stock_deduction": deduct,
            "deducted": done, "not_deducted": skipped, "intake": intake}


def options(conn) -> dict:
    """Что можно выбрать в «Съели»: рецепты, коктейли (с добавками), блюда праздников, продукты в запасах."""
    return {
        "recipes": [{"id": r["id"], "name": r["name"], "servings": r["servings"]}
                    for r in conn.execute("SELECT id, name, servings FROM recipes ORDER BY name")],
        "cocktails": [{"id": c["id"], "name": c["name"],
                       "extras": [i["product"] for i in c["ingredients"] if i.get("optional")]}
                      for c in ck.list_cocktails(conn)],
        "holiday": [{"id": r["id"], "name": f"{r['ename']}: {r['rname']}"} for r in conn.execute(
            "SELECT d.id, e.name AS ename, r.name AS rname FROM holiday_dishes d JOIN holiday_events e ON e.id=d.event_id"
            " JOIN recipes r ON r.id=d.recipe_id ORDER BY e.date DESC, d.section, d.position")],
        "products": [{"name": r["name"], "unit": r["unit"]} for r in conn.execute(
            "SELECT p.name, p.unit FROM products p JOIN stock s ON s.product_id=p.id WHERE s.qty>0 AND p.dog_food IS NULL"
            " ORDER BY p.name")],
    }
