"""Коктейли: рецепты из напитков в запасах. В план, покупки и списание не идут — только сверка с запасами.

Сверка: ✅ можно сделать / ⚠ заканчивается (остатка меньше чем на 2 порции) / ❌ нет.
Если количество не сравнить с остатком (мёд «ложка» при остатке «1 шт», «листик» базилика, режим presence),
проверяется только «есть / нет»."""
from __future__ import annotations

import json
import re

from .domain import NotFound, current_qty, find_product, get_or_create_product
from .units import canon_unit, fmt_qty, kitchen_convert, norm_name, parse_qty

GROUPS = ("Лёгкие со льдом", "Покрепче со льдом", "Горячие", "Без алкоголя")
LOW_PORTIONS = 2
_VOLUME_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(л|мл)\b", re.I)


def _group(grp: str | None) -> str:
    key = norm_name(grp or "")
    for g in GROUPS:
        if norm_name(g) == key or norm_name(g).startswith(key) and key:
            return g
    raise ValueError("group: " + " | ".join(GROUPS))


def _piece_volume(name: str) -> float | None:
    """Объём одной бутылки из названия: «Pepsi Zero вишня 1,25 л» → 1250 мл."""
    m = _VOLUME_RE.search(name or "")
    if not m:
        return None
    v = float(m.group(1).replace(",", "."))
    return v * 1000 if m.group(2).lower() == "л" else v


def _available(p, have: float, need: float | None, unit: str | None) -> float | None:
    """Сколько продукта есть в единице ингредиента; None — сравнить нельзя (только есть/нет)."""
    if need is None or p["track_mode"] == "presence":
        return None
    iu, pu = canon_unit(unit)[0], canon_unit(p["unit"])[0]
    if iu == pu:
        return have
    if {iu, pu} == {"мл", "г"}:                       # напитки: 1 мл ≈ 1 г
        return have
    if iu == "мл" and pu == "шт" and (vol := _piece_volume(p["name"])):
        return have * vol
    k = kitchen_convert(1, unit, p["unit"])            # ложки → г/мл продукта
    return have / k if k else None


def _status(conn, rows) -> dict:
    """Доступность коктейля по его ингредиентам."""
    missing, low, approx, lines = [], [], False, []
    for r in rows:
        p = conn.execute("SELECT p.*, s.confidence FROM products p LEFT JOIN stock s ON s.product_id=p.id"
                         " WHERE p.id=?", (r["product_id"],)).fetchone()
        have = current_qty(conn, p["id"])
        avail = _available(p, have, r["qty"], r["unit"])
        portions = None if avail is None or not r["qty"] else avail / r["qty"]
        state = "missing" if have <= 0 else "low" if portions is not None and portions < LOW_PORTIONS else "ok"
        if not r["optional"]:
            if state == "missing":
                missing.append(p["name"])
            elif state == "low":
                low.append(p["name"])
            approx = approx or (state != "missing" and p["confidence"] in ("approx", "check"))
        lines.append({"name": r["name_raw"], "product": p["name"], "qty": r["qty_text"], "unit": r["unit"],
                      **({"optional": True} if r["optional"] else {}),
                      "state": state, "have": fmt_qty(have), "have_unit": p["unit"],
                      **({"portions": int(portions + 1e-9)} if portions is not None else {}),
                      **({"confidence": p["confidence"]} if p["confidence"] else {})})
    status = "missing" if missing else "low" if low else "ok"
    words = []
    for r in rows:
        p = conn.execute("SELECT name, aliases FROM products WHERE id=?", (r["product_id"],)).fetchone()
        words += [r["name_raw"], p["name"], *json.loads(p["aliases"] or "[]")]
    text = {"ok": "✅ можно сделать", "low": "⚠ заканчивается: " + ", ".join(low),
            "missing": "❌ нет: " + ", ".join(missing)}[status]
    return {"status": status, "status_text": text, "missing": missing, "low": low,
            # остатки напитков примерные (по фото) — стоит проверить глазами
            "approx": approx, "ingredients": lines,
            "bases": bases_of([r for r in lines if not r.get("optional")]), "_words": words}


# Основы для фильтра: метка → ключевые слова в названии продукта (нормализованном)
BASES = [("Текила", ("текил", "tequila")), ("Виски", ("виски", "whisk")), ("Ром", ("ром ", "rum")),
         ("Водка", ("водк", "vodka")), ("Джин", ("джин", "gin ")), ("Lillet", ("lillet",)),
         ("Martini", ("martini", "вермут")), ("Лимончелло", ("лимончелло", "limoncello")),
         ("Ликёр", ("ликер", "ликёр", "liqueur")), ("Игристое", ("игрист", "просекко", "prosecco", "шампан", "cava")),
         ("Вино", ("вино ", "wine")), ("Пиво", ("пиво", "beer")), ("Сироп", ("сироп",)),
         ("Schweppes", ("schweppes",)), ("Минеральная вода", ("минеральн", "borjomi")), ("Сок", ("сок ", "сок,")),
         ("Чай", ("чай",)), ("Кофе", ("кофе", "coffee")), ("Молоко", ("молок", "сливк"))]


def bases_of(lines: list[dict]) -> list[str]:
    hay = " | ".join(norm_name(x["product"]) + " " + norm_name(x["name"]) + " " for x in lines)
    return [label for label, keys in BASES if any(k in hay for k in keys)]


def _matches(c: dict, term: str) -> bool:
    key = norm_name(term)
    if not key:
        return True
    if any(norm_name(b) == key for b in c["bases"]):
        return True
    return any(key in norm_name(w) for w in [c["name"], *c["_words"]])


def _cocktail(conn, c) -> dict:
    rows = conn.execute("SELECT * FROM cocktail_ingredients WHERE cocktail_id=? ORDER BY position", (c["id"],)).fetchall()
    return {"id": c["id"], "name": c["name"], "group": c["grp"], "servings": fmt_qty(c["servings"]),
            "ice": bool(c["ice"]), "garnish": c["garnish"], "note": c["note"],
            "steps": json.loads(c["steps"] or "[]"), **_status(conn, rows)}


def _row(conn, cocktail):
    s = str(cocktail).strip()
    c = conn.execute("SELECT * FROM cocktails WHERE id=?", (int(s),)).fetchone() if s.isdigit() else None
    if c is None:
        key = norm_name(s)
        rows = conn.execute("SELECT * FROM cocktails").fetchall()
        c = next((r for r in rows if norm_name(r["name"]) == key), None) or \
            next((r for r in rows if key and key in norm_name(r["name"])), None)
    if c is None:
        raise NotFound(f"Нет коктейля: {cocktail}")
    return c


_ORDER = {"ok": 0, "low": 1, "missing": 2}


def list_cocktails(conn, ingredient: str | list[str] | None = None, can_make_only: bool = False,
                   group: str | None = None, search: bool = False) -> list[dict]:
    """Коктейли с доступностью: по группам, внутри группы сначала те, что можно сделать.
    ingredient — одно или список (содержит ВСЕ): по названию коктейля, ингредиенту, алиасу или основе («Текила»).
    search=True — оставить поле search (нормализованный текст для поиска в интерфейсе)."""
    items = [_cocktail(conn, c) for c in conn.execute("SELECT * FROM cocktails")]
    terms = [ingredient] if isinstance(ingredient, str) else list(ingredient or [])
    items = [c for c in items if all(_matches(c, t) for t in terms)
             and (not can_make_only or c["status"] == "ok") and (not group or c["group"] == _group(group))]
    for c in items:
        words = c.pop("_words")
        if search:
            c["search"] = " | ".join(norm_name(w) for w in [c["name"], *words, *c["bases"]])
    return sorted(items, key=lambda x: (GROUPS.index(x["group"]), _ORDER[x["status"]], x["name"]))


def get_cocktail(conn, cocktail) -> dict:
    c = _cocktail(conn, _row(conn, cocktail))
    c.pop("_words")
    return c


def upsert_cocktail(conn, name: str, group: str, ingredients: list[dict], steps: list[str] | None = None,
                    garnish: str | None = None, servings: float = 1, note: str | None = None, ice: bool | None = None,
                    cocktail_id: int | None = None) -> dict:
    """ingredients = [{name, qty, unit, optional?}]. Продукт ищется по названию или алиасу;
    если его нет — создаётся (вернётся в new_products, остатка у него нет)."""
    name = (name or "").strip()
    if not name:
        raise ValueError("Нужно название коктейля")
    grp = _group(group)
    if not ingredients:
        raise ValueError("Нужны ингредиенты")
    ice = (grp != "Горячие") if ice is None else bool(ice)
    if cocktail_id is not None:
        existing = _row(conn, cocktail_id)
    else:
        existing = conn.execute("SELECT * FROM cocktails WHERE lower(name)=lower(?)", (name,)).fetchone()
    other = conn.execute("SELECT id FROM cocktails WHERE lower(name)=lower(?) AND id<>?",
                         (name, existing["id"] if existing else -1)).fetchone()
    if other:
        raise ValueError(f"Коктейль «{name}» уже есть")
    vals = (name, grp, servings or 1, int(ice), (garnish or "").strip() or None, (note or "").strip() or None,
            json.dumps([s.strip() for s in steps or [] if s and s.strip()], ensure_ascii=False))
    if existing:
        cid = existing["id"]
        conn.execute("UPDATE cocktails SET name=?, grp=?, servings=?, ice=?, garnish=?, note=?, steps=? WHERE id=?",
                     vals + (cid,))
        conn.execute("DELETE FROM cocktail_ingredients WHERE cocktail_id=?", (cid,))
    else:
        cid = conn.execute("INSERT INTO cocktails(name, grp, servings, ice, garnish, note, steps) VALUES (?,?,?,?,?,?,?)",
                           vals).lastrowid
    new = []
    for i, ing in enumerate(ingredients):
        iname = str(ing.get("name", "")).strip()
        if not iname:
            continue
        p = find_product(conn, iname)
        if p is None:
            p, _ = get_or_create_product(conn, iname, ing.get("unit"), ing.get("category") or "Напитки и жидкости",
                                         prefix=False)
            new.append(p["name"])
        raw = ing.get("qty")
        conn.execute("INSERT INTO cocktail_ingredients(cocktail_id, product_id, position, name_raw, qty, qty_text, unit,"
                     " optional) VALUES (?,?,?,?,?,?,?,?)",
                     (cid, p["id"], i, iname, parse_qty(raw), None if raw in (None, "") else str(raw),
                      ing.get("unit") or None, int(bool(ing.get("optional")))))
    return {**get_cocktail(conn, cid), "updated": bool(existing), **({"new_products": new} if new else {})}


def remove_cocktail(conn, cocktail) -> dict:
    """Удаляет коктейль; возвращает его целиком, чтобы можно было вернуть через upsert_cocktail."""
    c = get_cocktail(conn, _row(conn, cocktail)["id"])
    conn.execute("DELETE FROM cocktails WHERE id=?", (c["id"],))
    return {"removed": c["name"], "cocktail": {
        "name": c["name"], "group": c["group"], "servings": c["servings"], "ice": c["ice"], "garnish": c["garnish"],
        "note": c["note"], "steps": c["steps"],
        "ingredients": [{"name": i["name"], "qty": i["qty"], "unit": i["unit"], "optional": i.get("optional", False)}
                        for i in c["ingredients"]]}}


def cocktail_availability(conn) -> dict:
    """Сводка: сколько можно сделать; напитки, которые заканчиваются (меньше чем на 2 порции в каком-то коктейле)
    или закончились, и в каких коктейлях они нужны."""
    items = list_cocktails(conn)
    by_product: dict[str, dict] = {}
    for c in items:
        for i in c["ingredients"]:
            if i.get("optional") or i["state"] == "ok":
                continue
            b = by_product.setdefault(i["product"], {"product": i["product"], "state": i["state"], "have": i["have"],
                                                     "unit": i["have_unit"], "cocktails": []})
            b["cocktails"].append(c["name"])
            if i["state"] == "missing":
                b["state"] = "missing"
    return {
        "total": len(items),
        "can_make": [c["name"] for c in items if c["status"] == "ok"],
        "low": [c["name"] for c in items if c["status"] == "low"],
        "missing": [c["name"] for c in items if c["status"] == "missing"],
        "running_low": sorted((b for b in by_product.values() if b["state"] == "low"), key=lambda b: b["product"]),
        "out": sorted((b for b in by_product.values() if b["state"] == "missing"), key=lambda b: b["product"]),
    }
