"""Доменная логика кухни. Все функции принимают sqlite3.Connection и не делают commit —
транзакцией управляет вызывающий (db.transaction()).

Остатки выводятся из событий: stock.qty = сумма event_lines.delta (в единице продукта)
по неотменённым событиям. stock — кэш с пометками confidence / spoils_soon / expires.
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, timedelta

from .units import MEASURED, canon_unit, kitchen_convert, convert, fmt_qty, norm_name, parse_qty

PRESENCE_CATEGORIES = {"Специи и приправы", "Масла и уксусы", "Соусы"}
PRESENCE_WORDS = ("соль", "специ", "приправ", "соус", "паприка", "куркума", "корица", "уксус",
                  "черный перец", "перец молотый", "масло для жарки", "оливковое масло",
                  "растительное масло", "подсолнечное масло", "кунжутное масло")
# слишком общие слова, чтобы угадывать по началу названия ("Масло" ≠ "Масло для жарки")
GENERIC_WORDS = {"масло", "паста", "соус", "сыр", "мясо", "рыба", "молоко", "мука", "сахар", "грибы", "зелень"}
SPOILS_DAYS = 3
DEFAULT_CATEGORY = "Прочее"


class NotFound(ValueError):
    pass


# ---------------------------------------------------------------- продукты

def guess_track_mode(name: str, category: str | None, unit: str | None) -> str:
    n = norm_name(name)
    if category == "Хозтовары":
        return "count"
    if category in PRESENCE_CATEGORIES or any(w in n for w in PRESENCE_WORDS):
        return "presence"
    if canon_unit(unit)[0] == "шт":
        return "count"
    return "weight"


def _strip_parens(name: str) -> str:
    """Убирает уточнение в скобках: "Чеснок (в маринад)" → "Чеснок".
    Скобки с вариантами («спагетти или любая длинная», «эноки, шиитаке») не убираются."""
    if any(" или " in p or "," in p for p in re.findall(r"\(([^)]*)\)", name)):
        return name
    out, depth = [], 0
    for ch in name:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif depth == 0:
            out.append(ch)
    return "".join(out)


def find_product(conn: sqlite3.Connection, name: str, prefix: bool = False) -> sqlite3.Row | None:
    """Ищет продукт: точное имя → алиас → имя без скобок → (prefix) единственный продукт В НАЛИЧИИ,
    чьё имя начинается с этого названия ("Рис" → "Рис для суши Taiyori")."""
    rows = conn.execute("SELECT * FROM products").fetchall()
    for key in (norm_name(name), norm_name(_strip_parens(name))):
        if not key:
            continue
        for r in rows:
            if norm_name(r["name"]) == key:
                return r
        for r in rows:
            if key in (norm_name(a) for a in json.loads(r["aliases"] or "[]")):
                return r
    whole = whole_product_name(name)
    if whole and norm_name(whole) != norm_name(name):
        r = find_product(conn, whole)
        if r:
            return r
    if prefix:
        key = norm_name(_strip_parens(name))
        if key in GENERIC_WORDS:
            return None
        in_stock = {r[0] for r in conn.execute("SELECT product_id FROM stock WHERE qty > 0")}
        hits = [r for r in rows if key and r["id"] in in_stock and norm_name(r["name"]).startswith(key + " ")]
        if len(hits) == 1:
            return hits[0]
    return None


def product_by_name(conn, name: str) -> sqlite3.Row:
    r = find_product(conn, name, prefix=True)
    if not r:
        raise NotFound(f"Продукт не найден: {name}")
    return r


def add_alias(conn, product_id: int, alias: str) -> None:
    row = conn.execute("SELECT name, aliases FROM products WHERE id=?", (product_id,)).fetchone()
    aliases = json.loads(row["aliases"] or "[]")
    if norm_name(alias) != norm_name(row["name"]) and norm_name(alias) not in map(norm_name, aliases):
        aliases.append(alias)
        conn.execute("UPDATE products SET aliases=? WHERE id=?", (json.dumps(aliases, ensure_ascii=False), product_id))


FREEZER_CATEGORY = "Заморозка и полуфабрикаты"

# Правила категорий по названию (по порядку, первое совпадение). Ключ — начало слова или фраза.
BREAD_CATEGORY = "Хлеб"
HOUSEHOLD_CATEGORY = "Хозтовары"
BREAD_LONG = ("тост", "тортиль", "лаваш", "пита", "wrap", "врап", "хлебц", "упаков", "нарезк", "бездрожж")

CATEGORY_RULES: list[tuple[str, tuple[str, ...]]] = [
    (HOUSEHOLD_CATEGORY, ("фольг", "пергамент", "бумага для выпеч", "бумажные полот", "губк", "пакет", "плёнк",
                          "пленк", "средство для", "моющ", "салфет", "мешки для", "таблетки для посуд", "fairy",
                          "туалетн", "перчатк")),
    (FREEZER_CATEGORY, ("заморож", "мороженое")),
    ("Азиатское", ("мисо", "даши", "вакамэ", "вакаме", "нори", "рисовая бумага", "рисовой бумаг", "рис для суши",
                   "гочуджан", "кочхуджан", "том-ям", "том ям", "терияки", "мирин", "саке", "панко", "васаби",
                   "соевый соус", "устричный", "рыбный соус", "шрирач", "кимчи", "рамен", "удон", "соба",
                   "лапша рисов", "рисовая лапш", "лапша удон", "фунчоз",
                   "кунжутное масло", "рисовый уксус")),
    ("Чай, кофе и какао", ("чай", "кофе", "какао", "цикори", "матча", "капучино")),
    ("Снеки", ("чипс", "крекер", "батончик", "попкорн", "снек", "сухарики", "начос", "кукурузные палоч", "соломк")),
    (BREAD_CATEGORY, ("хлеб", "тост", "булк", "булочк", "багет", "батон", "чиабат", "тортиль", "лаваш", "пита",
                      "круассан", "бриошь", "бублик", "бейгл", "лепешк", "лепёшк", "фокачч", "wrap", "врап")),
    ("Консервы", ("консерв", "кокосовое молоко", "кукуруза", "шпроты", "тунец в", "оливки", "маслины")),
    ("Фрукты и ягоды", ("сок лайма", "сок лимона", "цедра")),
    ("Напитки и жидкости", ("вода", "сироп", "лимонад", "сок", "лимончелло", "вино", "ликер", "пиво", "ром ",
                            "коньяк", "водка", "кола", "газиров", "морс", "компот", "чай", "кофе", "тоник")),
    ("Молочка", ("молоко", "йогурт", "сливки", "сметан", "маскарпоне", "творог", "кефир", "ряженк",
                 "сливочное масло", "масло сливочное", "яйц", "яйцо", "желток", "белок яичн")),
    ("Сыры", ("сыр", "пармезан", "моцарел", "рикотт", "фета", "брынз", "гауда", "чеддер")),
    ("Колбасы и деликатесы", ("бекон", "колбас", "ветчин", "сосиск", "сардельк", "салями", "хамон", "прошутто")),
    ("Птица", ("куриц", "курин", "индейк", "индюш", "утк", "утин", "цыпл")),
    ("Рыба и морепродукты", ("лосос", "рыб", "кревет", "тунец", "треск", "семг", "форел", "кальмар", "миди",
                             "икра", "краб")),
    ("Мясо", ("фарш", "мясо", "свин", "говяд", "говяж", "ребр", "телят", "баран", "стейк")),
    ("Сладкое", ("шоколад", "савоярди", "какао", "мед", "печенье", "конфет", "мармелад", "варенье", "нутелл")),
    ("Соусы", ("соус", "васаби", "кетчуп", "майонез", "горчиц", "том-ям", "том ям", "мисо", "песто", "терияки")),
    ("Специи и приправы", ("соль", "перец черн", "черный перец", "перец молот", "паприка", "ваниль", "куркума",
                           "корица", "специ", "приправ", "кориандр", "зира", "даши", "бульон")),
    ("Масла и уксусы", ("масло", "уксус")),
    ("Крупы, макароны, бобовые", ("паста", "спагетти", "макарон", "рис", "гречк", "булгур", "кускус", "чечевиц",
                                  "нут", "фасол", "овсян", "лапш", "киноа", "перловк", "пшен", "вакамэ")),
    ("Мука и выпечка", ("мука", "панко", "сухар", "хлеб", "булк", "лаваш", "сахар", "дрожж", "разрыхл", "крахмал",
                        "тесто")),
    ("Орехи и сухофрукты", ("орех", "миндал", "кешью", "фундук", "кунжут", "изюм", "курага", "чернослив", "семечк",
                            "кокосовая стружка")),
    ("Овощи и зелень", ("картоф", "морков", "огур", "помидор", "томат", "лук", "чеснок", "имбир", "зелень", "укроп",
                        "петрушк", "кинз", "базилик", "салат", "шпинат", "бок-чой", "капуст", "гриб", "шампиньон",
                        "шимеджи", "эноки", "шиитаке", "перец болгар", "кабач", "баклаж", "свекл", "редис",
                        "сельдер", "тыкв")),
    ("Фрукты и ягоды", ("авокадо", "груш", "яблок", "банан", "лайм", "лимон", "мандарин", "апельсин", "ананас",
                        "ягод", "клубник", "малин", "виноград", "киви", "манго", "черник", "голубик", "гранат")),
]


# Части целого продукта: «Сок лайма», «Лайм (цедра)» → «Лайм». Лимонный сок в бутылке — отдельный продукт.
WHOLE_STEMS = {"лайм": "Лайм", "лимон": "Лимон", "апельсин": "Апельсин", "грейпфрут": "Грейпфрут"}


def whole_product_name(name: str) -> str | None:
    n = norm_name(name)
    if "лимонный сок" in n or "сок лимонный" in n:
        return None
    m = re.match(r"^(?:сок|цедра|долька|дольки|кожура)\s+(?:\S+\s+)?(лайм|лимон|апельсин|грейпфрут)", n) \
        or re.match(r"^(лайм|лимон|апельсин|грейпфрут)\S*\s*\((?:цедра|сок)[^)]*\)", n) \
        or re.match(r"^(лайм|лимон|апельсин|грейпфрут)\S*\s*[,(]?\s*(?:сок|цедра)\b", n)
    return WHOLE_STEMS[m.group(1)] if m else None


def guess_shelf_days(name: str) -> int:
    n = norm_name(name)
    return 7 if any(k in n for k in BREAD_LONG) else 3


def guess_category(name: str) -> str | None:
    n = norm_name(name)
    for cat, kws in CATEGORY_RULES:
        for kw in kws:
            if re.search(r"(^|\s)" + re.escape(kw), n):
                return cat
    return None


def create_product(conn, name: str, unit: str | None = None, category: str | None = None,
                   track_mode: str | None = None, note: str | None = None) -> int:
    cu, _ = canon_unit(unit)
    if not category or category == DEFAULT_CATEGORY:
        category = guess_category(name) or DEFAULT_CATEGORY
    cur = conn.execute(
        "INSERT INTO products(name, category, unit, track_mode, note) VALUES (?,?,?,?,?)",
        (name.strip(), category, cu or "г",
         track_mode or guess_track_mode(name, category, unit), note),
    )
    return cur.lastrowid


def get_or_create_product(conn, name: str, unit=None, category=None, prefix=True) -> tuple[sqlite3.Row, bool]:
    r = find_product(conn, name, prefix=prefix)
    if r:
        if norm_name(r["name"]) != norm_name(name):
            add_alias(conn, r["id"], name)
        return r, False
    whole = whole_product_name(name)
    if whole:                       # «сок лайма» → создаём «Лайм» (шт) и запоминаем алиас
        pid = create_product(conn, whole, "шт", "Фрукты и ягоды")
        add_alias(conn, pid, name)
        return conn.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone(), True
    pid = create_product(conn, name, unit, category)
    return conn.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone(), True


def list_categories(conn) -> list[dict]:
    rows = conn.execute("SELECT c.name, c.icon, c.is_food, COUNT(s.product_id) AS n FROM categories c"
                        " LEFT JOIN products p ON p.category = c.name"
                        " LEFT JOIN stock s ON s.product_id = p.id AND s.qty > 0"
                        " GROUP BY c.name ORDER BY c.sort, c.name").fetchall()
    return [{"name": r["name"], "icon": r["icon"], "in_stock": r["n"], **({} if r["is_food"] else {"non_food": True})}
            for r in rows]


def add_category(conn, name: str, icon: str | None = None, after: str | None = None) -> dict:
    name = name.strip()
    if not name:
        raise ValueError("Пустое название категории")
    if any(norm_name(r[0]) == norm_name(name) for r in conn.execute("SELECT name FROM categories")):
        raise ValueError(f"Категория «{name}» уже есть")
    sort = 500
    if after:
        r = conn.execute("SELECT sort FROM categories WHERE name=?", (after,)).fetchone()
        if r:
            sort = r["sort"] + 1
    conn.execute("INSERT INTO categories(name, icon, sort) VALUES (?,?,?)", (name, icon or "📦", sort))
    return {"name": name, "icon": icon or "📦"}


def set_product_category(conn, product: str, category: str) -> dict:
    if not conn.execute("SELECT 1 FROM categories WHERE name=?", (category,)).fetchone():
        raise NotFound(f"Нет категории «{category}». Есть: " + ", ".join(c["name"] for c in list_categories(conn)))
    p = product_by_name(conn, product)
    conn.execute("UPDATE products SET category=? WHERE id=?", (category, p["id"]))
    if category == FREEZER_CATEGORY and current_qty(conn, p["id"]) - frozen_qty(conn, p["id"]) > 0:
        set_frozen(conn, p["name"], created_by="category")
    return {"name": p["name"], "category": category}


TARGET_COLS = {"kcal": "kcal_target", "p": "protein_target", "f": "fat_target", "c": "carbs_target",
               "fiber": "fiber_target"}


def _person(conn, person):
    key = str(person).strip().lower()   # lower() в SQLite не знает кириллицу
    row = next((r for r in conn.execute("SELECT * FROM people")
                if str(r["id"]) == key or r["name"].lower() == key), None)
    if not row:
        raise NotFound(f"Нет человека «{person}». Есть: " + ", ".join(r["name"] for r in conn.execute("SELECT name FROM people")))
    return row


def get_targets(conn, person: str | None = None) -> list[dict]:
    rows = [_person(conn, person)] if person else conn.execute("SELECT * FROM people ORDER BY id").fetchall()
    return [{"person": r["name"], **{k: r[c] for k, c in TARGET_COLS.items()}} for r in rows]


def set_targets(conn, person: str, **vals) -> dict:
    """Дневные цели КБЖУ человека; переданные поля меняются, остальные остаются."""
    p = _person(conn, person)
    upd = {TARGET_COLS[k]: float(v) for k, v in vals.items() if v is not None}
    if any(v < 0 for v in upd.values()):
        raise ValueError("цели не могут быть отрицательными")
    if upd:
        conn.execute(f"UPDATE people SET {', '.join(c + '=?' for c in upd)} WHERE id=?", (*upd.values(), p["id"]))
    return get_targets(conn, p["name"])[0]


def set_never_buy(conn, product: str, value: bool = True) -> dict:
    """Не покупать (вода из-под крана): не попадает в «Покупки» и «нет дома»; списание не нужно — presence."""
    p = product_by_name(conn, product)
    conn.execute("UPDATE products SET never_buy=?, track_mode=CASE WHEN ? THEN 'presence' ELSE track_mode END"
                 " WHERE id=?", (int(bool(value)), int(bool(value)), p["id"]))
    return {"name": p["name"], "never_buy": bool(value)}


def set_product_minor(conn, product: str, minor: bool = True) -> dict:
    """Второстепенный продукт (желатин, красители, редкие специи…) — в «Дома» под «Ещё N» своей категории."""
    p = product_by_name(conn, product)
    conn.execute("UPDATE products SET minor=? WHERE id=?", (1 if minor else 0, p["id"]))
    return {"name": p["name"], "minor": bool(minor)}


def rename_recipe(conn, recipe_id: int, new_name: str) -> dict:
    """Переименовать рецепт; id не меняется, поэтому план, очередь и праздничное меню остаются привязаны."""
    r = conn.execute("SELECT id, name FROM recipes WHERE id=?", (int(recipe_id),)).fetchone()
    if not r:
        raise NotFound(f"Нет рецепта с id {recipe_id}")
    new_name = (new_name or "").strip()
    if not new_name:
        raise ValueError("Пустое название")
    other = next((x for x in conn.execute("SELECT id, name FROM recipes WHERE id<>?", (r["id"],))
                  if norm_name(x["name"]) == norm_name(new_name)), None)
    if other:
        raise ValueError(f"Рецепт «{other['name']}» уже есть (id {other['id']})")
    conn.execute("UPDATE recipes SET name=? WHERE id=?", (new_name, r["id"]))
    return {"id": r["id"], "old_name": r["name"], "name": new_name}


def list_aliases(conn, product: str) -> dict:
    p = product_by_name(conn, product)
    return {"name": p["name"], "aliases": json.loads(p["aliases"] or "[]")}


def remove_alias(conn, product: str, alias: str) -> dict:
    """Убрать ошибочный алиас (продукт ищется по точному имени, не по этому алиасу)."""
    p = product_by_name(conn, product)
    aliases = json.loads(p["aliases"] or "[]")
    keep = [a for a in aliases if norm_name(a) != norm_name(alias)]
    if len(keep) == len(aliases):
        raise ValueError(f"У «{p['name']}» нет алиаса «{alias}»")
    conn.execute("UPDATE products SET aliases=? WHERE id=?", (json.dumps(keep, ensure_ascii=False), p["id"]))
    return {"name": p["name"], "aliases": keep}


def add_product_alias(conn, product: str, alias: str) -> dict:
    """Добавить алиас; если он уже числится у другого продукта — сначала убери его там (remove_alias)."""
    p = product_by_name(conn, product)
    alias = (alias or "").strip()
    if not alias:
        raise ValueError("Пустой алиас")
    for r in conn.execute("SELECT id, name, aliases FROM products WHERE id<>?", (p["id"],)).fetchall():
        if norm_name(r["name"]) == norm_name(alias) or norm_name(alias) in map(norm_name, json.loads(r["aliases"] or "[]")):
            raise ValueError(f"«{alias}» уже относится к «{r['name']}»")
    add_alias(conn, p["id"], alias)
    return list_aliases(conn, p["name"])


def rename_product(conn, product: str, new_name: str, keep_alias: bool = False) -> dict:
    p = product_by_name(conn, product)
    new_name = (new_name or "").strip()
    if not new_name:
        raise ValueError("Пустое название")
    for r in conn.execute("SELECT id, name FROM products WHERE id<>?", (p["id"],)).fetchall():
        if norm_name(r["name"]) == norm_name(new_name):
            raise ValueError(f"Продукт «{r['name']}» уже есть — объедини через merge_products")
    aliases = [a for a in json.loads(p["aliases"] or "[]") if norm_name(a) != norm_name(new_name)]
    if keep_alias and norm_name(p["name"]) != norm_name(new_name):
        aliases.append(p["name"])
    conn.execute("UPDATE products SET name=?, aliases=? WHERE id=?",
                 (new_name, json.dumps(aliases, ensure_ascii=False), p["id"]))
    return {"old_name": p["name"], "name": new_name, "aliases": aliases}


def merge_products(conn, src: str, dst: str) -> dict:
    """Сливает продукт src в dst: события, рецепты, покупки переходят на dst, имя src — в алиасы.
    Если dst нет — src просто переименовывается. История событий сохраняется (undo работает)."""
    s = find_product(conn, src)
    if not s:
        raise NotFound(f"Продукт не найден: {src}")
    d = find_product(conn, dst)
    if d is None or norm_name(d["name"]) == norm_name(dst) and d["id"] == s["id"]:
        if d is None:
            conn.execute("UPDATE products SET name=? WHERE id=?", (dst.strip(), s["id"]))
            add_alias(conn, s["id"], s["name"])
            return {"renamed": s["name"], "to": dst.strip()}
        return {"same": s["name"]}
    if d["id"] == s["id"]:
        return {"same": s["name"]}
    for t in ("event_lines", "recipe_ingredients", "shopping_extra", "cocktail_ingredients"):
        conn.execute(f"UPDATE {t} SET product_id=? WHERE product_id=?", (d["id"], s["id"]))
    aliases = set(json.loads(d["aliases"] or "[]")) | set(json.loads(s["aliases"] or "[]")) | {s["name"]}
    conn.execute("UPDATE products SET aliases=? WHERE id=?",
                 (json.dumps(sorted(aliases - {d["name"]}), ensure_ascii=False), d["id"]))
    conn.execute("UPDATE products SET dog_food=COALESCE(dog_food, ?) WHERE id=?", (s["dog_food"], d["id"]))
    conn.execute("DELETE FROM stock WHERE product_id=?", (s["id"],))
    conn.execute("DELETE FROM products WHERE id=?", (s["id"],))
    recompute_stock(conn, d["id"])
    return {"merged": s["name"], "into": d["name"]}


DUPLICATES = [("Яйцо", "Яйца"), ("Помидор", "Помидоры")]


def merge_parts_and_duplicates(conn) -> list[dict]:
    """«Сок лайма» → «Лайм», «Лимон (цедра)» → «Лимон», единственное/множественное число."""
    out = []
    for r in conn.execute("SELECT name FROM products").fetchall():
        whole = whole_product_name(r["name"])
        if whole and norm_name(whole) != norm_name(r["name"]):
            out.append(merge_products(conn, r["name"], whole))
            w = find_product(conn, whole)
            if w and w["category"] != "Фрукты и ягоды":
                conn.execute("UPDATE products SET category='Фрукты и ягоды' WHERE id=?", (w["id"],))
    for a, b in DUPLICATES:
        if find_product(conn, a) and find_product(conn, b) and find_product(conn, a)["id"] != find_product(conn, b)["id"]:
            out.append(merge_products(conn, a, b))
    return out


NEW_CATEGORIES = ("Хлеб", "Азиатское", "Чай, кофе и какао", "Снеки", "Хозтовары")


def recategorize(conn, all_products: bool = False) -> dict:
    """Разносит «Прочее» (или все продукты, если all_products и правило явно указывает новую категорию)
    по категориям по правилам и замораживает остатки в категории «Заморозка»."""
    merged = merge_parts_and_duplicates(conn)
    moved = {}
    q = "SELECT * FROM products" + ("" if all_products else " WHERE category=?")
    for r in conn.execute(q, () if all_products else (DEFAULT_CATEGORY,)).fetchall():
        cat = guess_category(r["name"])
        if all_products and r["category"] != DEFAULT_CATEGORY and cat not in NEW_CATEGORIES:
            continue
        if cat and cat != r["category"]:
            has_stock = conn.execute("SELECT 1 FROM event_lines WHERE product_id=?", (r["id"],)).fetchone()
            mode = r["track_mode"] if has_stock else guess_track_mode(r["name"], cat, r["unit"])
            conn.execute("UPDATE products SET category=?, track_mode=? WHERE id=?", (cat, mode, r["id"]))
            moved.setdefault(cat, []).append(r["name"])
    frozen = []
    for r in conn.execute("SELECT id, name FROM products WHERE category=?", (FREEZER_CATEGORY,)).fetchall():
        if current_qty(conn, r["id"]) - frozen_qty(conn, r["id"]) > 1e-9:
            set_frozen(conn, r["name"], created_by="category")
            frozen.append(r["name"])
    left = [r[0] for r in conn.execute("SELECT name FROM products WHERE category=?", (DEFAULT_CATEGORY,))]
    return {"merged": merged, "moved": moved, "frozen_now": frozen, "left_in_other": left}


# ---------------------------------------------------------------- остатки и события

def current_qty(conn, product_id: int) -> float:
    unit = conn.execute("SELECT unit FROM products WHERE id=?", (product_id,)).fetchone()["unit"]
    r = conn.execute(
        "SELECT qty FROM v_stock_from_events WHERE product_id=? AND unit=?", (product_id, unit)
    ).fetchone()
    return float(r["qty"]) if r and r["qty"] is not None else 0.0


def frozen_qty(conn, product_id: int) -> float:
    """Сколько из остатка лежит в морозилке (не больше всего остатка)."""
    unit = conn.execute("SELECT unit FROM products WHERE id=?", (product_id,)).fetchone()["unit"]
    r = conn.execute("SELECT qty, frozen_qty FROM v_stock_from_events WHERE product_id=? AND unit=?",
                     (product_id, unit)).fetchone()
    if not r or r["frozen_qty"] is None:
        return 0.0
    return max(0.0, min(float(r["frozen_qty"]), float(r["qty"] or 0)))


def split_deduction(conn, product_id: int, amount: float, unit: str) -> list[tuple]:
    """Строки списания amount (>0): сначала из незамороженной части, потом из морозилки."""
    fz = frozen_qty(conn, product_id)
    fresh = max(current_qty(conn, product_id) - fz, 0.0)
    take_fresh = min(amount, fresh)
    take_frozen = min(amount - take_fresh, fz)
    rest = amount - take_fresh - take_frozen  # остаток сверх запаса (например, ручная корректировка в минус)
    lines = []
    if take_fresh + rest > 0:
        lines.append((product_id, -(take_fresh + rest), unit, 0))
    if take_frozen > 0:
        lines.append((product_id, -take_frozen, unit, 1))
    return lines


DEFROST_TEXT = {
    "fridge": "переложить в холодильник накануне вечером (12–24 ч)",
    "room": "достать за 1–2 часа до готовки",
    "none": "можно сразу из морозилки",
}
_FRIDGE_CATS = {"Мясо", "Птица", "Рыба и морепродукты", "Колбасы и деликатесы"}
_ROOM_CATS = {"Мука и выпечка"}
_NONE_CATS = {"Овощи и зелень", "Фрукты и ягоды", "Заморозка и полуфабрикаты"}


def default_defrost(name: str, category: str | None) -> str:
    n = norm_name(name)
    if category in _FRIDGE_CATS or any(w in n for w in ("фарш", "мясо", "курин", "кури", "лосос", "рыб",
                                                           "кревет", "филе", "ребр", "свинин", "говяд", "индей")):
        return "fridge"
    if category in _ROOM_CATS or any(w in n for w in ("хлеб", "булк", "булоч", "выпечк", "лаваш", "тесто")):
        return "room"
    if category in _NONE_CATS or any(w in n for w in ("ягод", "зелень", "укроп", "петруш", "овощ", "картоф",
                                                         "песто", "горош", "кукуруз", "шпинат")):
        return "none"
    return "fridge"


def defrost_mode(product) -> str:
    return product["defrost"] or default_defrost(product["name"], product["category"])


def set_frozen(conn, product: str, qty: float | None = None, frozen: bool = True,
               created_by: str | None = None) -> dict:
    """Заморозить (frozen=True) или разморозить qty продукта; qty=None — всё, что можно."""
    p = product_by_name(conn, product)
    total, fz = current_qty(conn, p["id"]), frozen_qty(conn, p["id"])
    avail = (total - fz) if frozen else fz
    amount = avail if qty is None else min(float(qty), avail)
    if amount <= 0:
        raise ValueError("Нечего замораживать" if frozen else "В морозилке этого нет")
    sign = 1 if frozen else -1
    eid = create_event(conn, "adjust", date.today().isoformat(),
                       [(p["id"], -sign * amount, p["unit"], 0), (p["id"], sign * amount, p["unit"], 1)],
                       "freeze" if frozen else "defrost", created_by,
                       note=("Заморожено" if frozen else "Разморожено") + f" {fmt_qty(amount)} {p['unit']}")
    recompute_stock(conn, p["id"])
    return {"event_id": eid, "name": p["name"], "qty": fmt_qty(current_qty(conn, p["id"])),
            "frozen_qty": fmt_qty(frozen_qty(conn, p["id"])), "unit": p["unit"]}


def defrost_how(mode: str, days: int = 1) -> str:
    if mode == "fridge" and days > 1:
        return f"размораживать в холодильнике {days - 1},5–{days} дня, достать за {days} дня"
    return DEFROST_TEXT[mode]


def set_defrost_mode(conn, product: str, mode: str | None, days: int | None = None,
                     buy_frozen: bool | None = None) -> dict:
    """days — за сколько дней переложить в холодильник (1–4); buy_frozen — новые покупки сразу в морозилке.
    Не переданные days и buy_frozen не меняются."""
    if mode not in (None, "", "fridge", "room", "none"):
        raise ValueError("mode: fridge | room | none")
    if days is not None and not 1 <= days <= 4:
        raise ValueError("days: от 1 до 4")
    p = product_by_name(conn, product)
    conn.execute("UPDATE products SET defrost=?, defrost_days=COALESCE(?, defrost_days),"
                 " buy_frozen=COALESCE(?, buy_frozen) WHERE id=?",
                 (mode or None, days, None if buy_frozen is None else int(buy_frozen), p["id"]))
    p = conn.execute("SELECT * FROM products WHERE id=?", (p["id"],)).fetchone()
    return {"name": p["name"], "defrost": defrost_mode(p), "custom": bool(p["defrost"]),
            "defrost_days": p["defrost_days"] or 1, "buy_frozen": bool(p["buy_frozen"])}


def recompute_stock(conn, product_id: int, confidence: str | None = None,
                    expires: str | None = None, spoils_soon: bool | None = None) -> None:
    """Пересчитывает кэш stock для продукта из событий."""
    conn.execute("DELETE FROM shopping_checks WHERE name=(SELECT name FROM products WHERE id=?)", (product_id,))
    p = conn.execute("SELECT unit FROM products WHERE id=?", (product_id,)).fetchone()
    qty = current_qty(conn, product_id)
    other_units = conn.execute(
        "SELECT 1 FROM v_stock_from_events WHERE product_id=? AND unit<>? AND qty<>0", (product_id, p["unit"])
    ).fetchone()
    if other_units and confidence is None:
        confidence = "check"
    fz = frozen_qty(conn, product_id)
    existing = conn.execute("SELECT * FROM stock WHERE product_id=?", (product_id,)).fetchone()
    if existing is None:
        conn.execute(
            "INSERT INTO stock(product_id, qty, unit, confidence, spoils_soon, expires) VALUES (?,?,?,?,?,?)",
            (product_id, qty, p["unit"], confidence or "approx", int(bool(spoils_soon)), expires),
        )
    else:
        conn.execute(
            "UPDATE stock SET qty=?, unit=?, confidence=COALESCE(?, confidence),"
            " spoils_soon=COALESCE(?, spoils_soon), expires=COALESCE(?, expires),"
            " updated_at=datetime('now') WHERE product_id=?",
            (qty, p["unit"], confidence, None if spoils_soon is None else int(spoils_soon), expires, product_id),
        )
    conn.execute("UPDATE stock SET frozen_qty=? WHERE product_id=?", (fz, product_id))
    if expires is None and qty > 0:
        _bread_expiry(conn, product_id)
    if qty <= 0:
        # закончилось — срок годности больше не актуален
        conn.execute("UPDATE stock SET expires=NULL, spoils_soon=0 WHERE product_id=? AND qty<=0", (product_id,))


def _bread_expiry(conn, product_id: int) -> None:
    """Хлеб: срок = дата последнего прихода + shelf_days (по умолчанию 3 дня свежий, 7 — тосты/тортильи)."""
    p = conn.execute("SELECT name, category, shelf_days FROM products WHERE id=?", (product_id,)).fetchone()
    if not p or p["category"] != BREAD_CATEGORY:
        return
    r = conn.execute("SELECT MAX(e.date) FROM event_lines el JOIN events e ON e.id=el.event_id"
                     " WHERE el.product_id=? AND el.delta>0 AND e.undone_at IS NULL"
                     " AND COALESCE(e.source,'') NOT IN ('freeze','defrost')", (product_id,)).fetchone()
    if not r or not r[0]:
        return
    exp = (date.fromisoformat(r[0][:10]) + timedelta(days=p["shelf_days"] or guess_shelf_days(p["name"]))).isoformat()
    conn.execute("UPDATE stock SET expires=? WHERE product_id=?", (exp, product_id))


def set_shelf_days(conn, product: str, days: int) -> dict:
    p = product_by_name(conn, product)
    conn.execute("UPDATE products SET shelf_days=? WHERE id=?", (int(days), p["id"]))
    recompute_stock(conn, p["id"])
    return {"name": p["name"], "shelf_days": int(days)}


def create_event(conn, type_: str, date_: str, lines: list[tuple], source: str | None = None,
                 created_by: str | None = None, note: str | None = None, plan_id: int | None = None) -> int:
    cur = conn.execute(
        "INSERT INTO events(type, date, source, created_by, note, plan_id) VALUES (?,?,?,?,?,?)",
        (type_, date_, source, created_by, note, plan_id),
    )
    eid = cur.lastrowid
    freezer = {r[0] for r in conn.execute("SELECT id FROM products WHERE category=? OR buy_frozen=1", (FREEZER_CATEGORY,))}
    # приход в категорию «Заморозка» и продуктов, которые покупают замороженными, сразу в морозилке
    conn.executemany(
        "INSERT INTO event_lines(event_id, product_id, delta, unit, frozen) VALUES (?,?,?,?,?)",
        [(eid, l[0], l[1], l[2], int(l[3]) if len(l) > 3 else int(l[1] > 0 and l[0] in freezer)) for l in lines],
    )
    return eid


def add_purchase(conn, store: str | None, date_: str, lines: list[dict], source: str | None = None,
                 created_by: str | None = None, receipt_id: str | None = None) -> dict:
    """Покупка: lines = [{name, qty, unit}]. Неизвестные продукты создаются с confidence='check'.
    receipt_id — номер чека: тот же чек второй раз не вносится."""
    if receipt_id is not None and str(receipt_id).strip():
        source = f"receipt:{str(receipt_id).strip()}"
        old = conn.execute("SELECT id, date, note FROM events WHERE type='purchase' AND source=? AND undone_at IS NULL",
                           (source,)).fetchone()
        if old:
            return {"already": True, "event_id": old["id"], "date": old["date"], "store": old["note"],
                    "message": f"Чек {receipt_id} уже внесён ({old['date']}), ничего не добавлено."}
    ev_lines, result = [], []
    touched: dict[int, str | None] = {}
    for ln in lines:
        name = str(ln.get("name", "")).strip()
        if not name:
            continue
        qty = parse_qty(ln.get("qty"))
        p, created = get_or_create_product(conn, name, ln.get("unit"), ln.get("category"))
        q, u = convert(qty if qty is not None else 1.0, ln.get("unit") or p["unit"])
        if u != p["unit"] and (packed := pack_convert(q, u, p["pack_qty"])) is not None:
            q, u = packed, p["unit"]
        has_history = conn.execute("SELECT 1 FROM event_lines WHERE product_id=?", (p["id"],)).fetchone()
        if u and u != p["unit"] and not has_history:
            conn.execute("UPDATE products SET unit=? WHERE id=?", (u, p["id"]))
            conn.execute("UPDATE stock SET unit=? WHERE product_id=?", (u, p["id"]))
        elif not u:
            u = p["unit"]
        ev_lines.append((p["id"], q, u))
        # новый продукт или нет количества → проверить; пустой остаток + точная покупка → точно;
        # иначе уверенность в остатке не меняется
        conf = "check" if created or qty is None else ("exact" if current_qty(conn, p["id"]) <= 0 else None)
        if touched.get(p["id"]) != "check":
            touched[p["id"]] = conf
        result.append({"name": p["name"], "qty": fmt_qty(q), "unit": u, "new": created})
    if not ev_lines:
        raise ValueError("Пустая покупка")
    eid = create_event(conn, "purchase", date_, ev_lines, source or f"store:{store or '?'}", created_by,
                       note=store)
    for pid, conf in touched.items():
        recompute_stock(conn, pid, confidence=conf)
        conn.execute("UPDATE products SET low=0 WHERE id=?", (pid,))     # купили — уже не «заканчивается»
    return {"event_id": eid, "lines": result, **({"receipt_id": str(receipt_id).strip()} if receipt_id else {})}


CONFIDENCE = ("exact", "approx", "check")


def add_found_stock(conn, name: str, qty: float | None = None, unit: str | None = None, category: str | None = None,
                    confidence: str = "approx", note: str | None = None, created_by: str | None = None) -> dict:
    """Ревизия: продукт нашёлся дома без покупки (подарили, завалялся, увидели на фото).
    Неизвестный продукт создаётся; количество прибавляется к остатку; уверенность по умолчанию approx."""
    if confidence not in CONFIDENCE:
        raise ValueError("confidence: exact | approx | check")
    q = parse_qty(qty)
    p, created = get_or_create_product(conn, name, unit, category)
    q, u = convert(q if q is not None else 1.0, unit or p["unit"])
    if u != p["unit"] and (packed := pack_convert(q, u, p["pack_qty"])) is not None:
        q, u = packed, p["unit"]
    if created and u and u != p["unit"]:
        conn.execute("UPDATE products SET unit=? WHERE id=?", (u, p["id"]))
        p = conn.execute("SELECT * FROM products WHERE id=?", (p["id"],)).fetchone()
    if u and u != p["unit"]:
        raise ValueError(f"Единица {unit} не совпадает с единицей продукта {p['unit']}")
    if q <= 0:
        raise ValueError("Количество должно быть больше 0")
    eid = create_event(conn, "photo_audit", date.today().isoformat(), [(p["id"], q, p["unit"])], "audit:found",
                       created_by, note=note or "нашлось дома")
    recompute_stock(conn, p["id"], confidence=confidence)
    conn.execute("UPDATE products SET low=0 WHERE id=?", (p["id"],))
    return {"event_id": eid, "name": p["name"], "new": created, "added": fmt_qty(q),
            "qty": fmt_qty(current_qty(conn, p["id"])), "unit": p["unit"], "category": p["category"],
            "confidence": confidence}


def adjust_stock(conn, product: str, qty: float | None = None, delta: float | None = None,
                 unit: str | None = None, reason: str | None = None, kind: str = "adjust",
                 date_: str | None = None, created_by: str | None = None, confidence: str | None = None) -> dict:
    """Корректировка: qty — сколько есть теперь (точно), delta — изменение. kind: adjust | waste | photo_audit."""
    if kind not in ("adjust", "waste", "photo_audit"):
        raise ValueError("kind: adjust | waste | photo_audit")
    if (qty is None) == (delta is None):
        raise ValueError("Нужно указать ровно одно из qty или delta")
    p = product_by_name(conn, product)
    f = 1.0
    if unit:
        cu, f = canon_unit(unit)
        if cu and cu != p["unit"]:
            raise ValueError(f"Единица {unit} не совпадает с единицей продукта {p['unit']}")
    cur = current_qty(conn, p["id"])
    d = (qty * f - cur) if qty is not None else delta * f
    if kind == "waste" and d > 0:
        d = -d
    lines = split_deduction(conn, p["id"], -d, p["unit"]) if d < 0 else [(p["id"], d, p["unit"])]
    eid = create_event(conn, kind, date_ or date.today().isoformat(), lines, "manual", created_by, note=reason)
    if confidence is not None and confidence not in CONFIDENCE:
        raise ValueError("confidence: exact | approx | check")
    recompute_stock(conn, p["id"], confidence=confidence or ("exact" if qty is not None else None))
    return {"event_id": eid, "name": p["name"], "qty": fmt_qty(current_qty(conn, p["id"])), "unit": p["unit"],
            **({"confidence": confidence} if confidence else {})}


PACK_UNITS = {"банка", "пачка", "упаковка", "пакет", "бутылка"}


def pack_convert(qty: float | None, unit, pack_qty: float | None) -> float | None:
    """1 банка → pack_qty в единице продукта; None — если размер упаковки не задан или мера не упаковка."""
    if qty is None or not pack_qty or canon_unit(unit)[0] not in PACK_UNITS:
        return None
    return qty * pack_qty


def set_pack_qty(conn, product: str, qty: float | None) -> dict:
    """Сколько единиц продукта в одной банке/пачке/упаковке; None — убрать."""
    if qty is not None and qty <= 0:
        raise ValueError("qty должно быть больше 0")
    p = product_by_name(conn, product)
    conn.execute("UPDATE products SET pack_qty=? WHERE id=?", (qty, p["id"]))
    return {"name": p["name"], "pack_qty": fmt_qty(qty), "unit": p["unit"]}


def _recipe_needs(conn, recipe_id: int, factor: float) -> dict[int, dict]:
    """Потребность рецепта по продуктам: {product_id: {qty, unit, known, names, mismatch}}."""
    needs: dict[int, dict] = {}
    rows = conn.execute(
        "SELECT ri.*, p.name AS pname, p.unit AS punit, p.track_mode, p.category AS pcat, p.pack_qty FROM recipe_ingredients ri"
        " JOIN products p ON p.id = ri.product_id WHERE ri.recipe_id=? AND ri.optional=0 ORDER BY ri.position",
        (recipe_id,),
    ).fetchall()
    for r in rows:
        n = needs.setdefault(r["product_id"], {"name": r["pname"], "unit": r["punit"], "mode": r["track_mode"],
                                               "qty": 0.0, "known": True, "mismatch": False, "texts": []})
        q, u = convert(r["qty"], r["unit"])
        n["texts"].append(" ".join(str(x) for x in (r["qty_text"], r["unit"]) if x))
        if q is None:
            n["known"] = False
        elif u != r["punit"]:
            # кухонные меры: ст. л./ч. л./стакан → г, мл или «кубики по 1 ч. л.»
            k = kitchen_convert(r["qty"], r["unit"], r["punit"], grain="Круп" in (r["pcat"] or ""))
            if k is None:
                k = pack_convert(r["qty"], r["unit"], r["pack_qty"])
            if k is None:
                n["mismatch"] = True
            else:
                n["qty"] += k * factor
        else:
            n["qty"] += q * factor
    return needs


def mark_cooked(conn, plan_id: int, created_by: str | None = None, date_: str | None = None,
                split: dict | None = None) -> dict:
    """Отмечает план как приготовленный и списывает ингредиенты (count/weight; presence не списывается).
    Остаток не уходит ниже 0; если не хватило или единицы не сравнимы — confidence='check'.
    Если списание выключено (settings.stock_deduction=false), остатки не трогаем: только статус и КБЖУ."""
    plan = conn.execute("SELECT * FROM plan WHERE id=?", (plan_id,)).fetchone()
    if not plan:
        raise NotFound(f"Нет плана {plan_id}")
    if plan["status"] == "cooked":
        raise ValueError("Уже отмечено как приготовленное")
    recipe = conn.execute("SELECT * FROM recipes WHERE id=?", (plan["recipe_id"],)).fetchone()
    factor = (plan["servings"] or recipe["servings"]) / (recipe["servings"] or 1)
    deduct = stock_deduction_enabled(conn)
    needs = _recipe_needs(conn, recipe["id"], factor) if deduct else {}
    lines, deducted, skipped, to_check = [], [], [], set()
    for pid, n in needs.items():
        if n["mode"] == "presence":
            continue
        if n["mismatch"] or not n["known"]:
            skipped.append({"name": n["name"], "need": "; ".join(t for t in n["texts"] if t) or "?",
                            "why": "единицы не сравнимы" if n["mismatch"] else "нет количества"})
            to_check.add(pid)
            continue
        avail = max(current_qty(conn, pid), 0.0)
        take = min(n["qty"], avail)
        if take > 0:
            lines.extend(split_deduction(conn, pid, take, n["unit"]))
            deducted.append({"name": n["name"], "qty": fmt_qty(take), "unit": n["unit"]})
        if n["qty"] > avail + 1e-9:
            to_check.add(pid)
            if take < n["qty"]:
                skipped.append({"name": n["name"], "need": f"{fmt_qty(n['qty'])} {n['unit']}",
                                "why": f"не хватило, было {fmt_qty(avail)}"})
    eid = create_event(conn, "cooked", date_ or plan["date"], lines, f"plan:{plan_id}", created_by,
                       note=recipe["name"], plan_id=plan_id)
    for pid in {l[0] for l in lines} | to_check:
        recompute_stock(conn, pid, confidence="check" if pid in to_check else None)
    conn.execute("UPDATE plan SET status='cooked' WHERE id=?", (plan_id,))
    intake = _auto_intake(conn, plan, recipe, eid, split)
    return {"event_id": eid, "recipe": recipe["name"], "deducted": deducted, "not_deducted": skipped,
            "intake": intake, "stock_deduction": deduct}


def _auto_intake(conn, plan, recipe, event_id: int, split: dict | None) -> list[dict]:
    """Записывает съеденное каждому человеку. split = {person_id или имя: порций}; по умолчанию поровну."""
    people = conn.execute("SELECT * FROM people ORDER BY id").fetchall()
    if not people:
        return []
    total = plan["servings"] or recipe["servings"] or 1
    if split:
        by_key = {}
        for k, v in split.items():
            p = next((x for x in people if str(x["id"]) == str(k) or norm_name(x["name"]) == norm_name(str(k))), None)
            if p is None:
                raise NotFound(f"Нет человека: {k}")
            by_key[p["id"]] = float(v or 0)
    else:
        by_key = {p["id"]: total / len(people) for p in people}
    out = []
    names = {p["id"]: p["name"] for p in people}
    for pid, serv in by_key.items():
        if serv <= 0:
            continue
        k = lambda col: None if recipe[col] is None else round(recipe[col] * serv, 1)  # noqa: E731
        conn.execute(
            "INSERT INTO intake(person_id, date, what, plan_id, event_id, servings, unit, kcal, protein, fat, carbs, fiber)"
            " VALUES (?,?,?,?,?,?,'порц',?,?,?,?,?)",
            (pid, plan["date"], recipe["name"], plan["id"], event_id, serv, k("kcal_portion"), k("protein_portion"),
             k("fat_portion"), k("carbs_portion"), k("fiber_portion")))
        out.append({"person": names[pid], "servings": fmt_qty(serv), "kcal": k("kcal_portion")})
    return out


def undo_event(conn, event_id: int) -> dict:
    ev = conn.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
    if not ev:
        raise NotFound(f"Нет события {event_id}")
    if ev["undone_at"]:
        raise ValueError("Событие уже отменено")
    conn.execute("UPDATE events SET undone_at=datetime('now') WHERE id=?", (event_id,))
    conn.execute("DELETE FROM intake WHERE event_id=?", (event_id,))
    pids = [r["product_id"] for r in conn.execute("SELECT DISTINCT product_id FROM event_lines WHERE event_id=?", (event_id,))]
    for pid in pids:
        recompute_stock(conn, pid)
    if ev["type"] == "cooked" and ev["plan_id"]:
        conn.execute("UPDATE plan SET status='planned' WHERE id=? AND status='cooked'", (ev["plan_id"],))
    return {"undone": event_id, "type": ev["type"], "products": len(pids)}


def _spoils(row, today: date) -> bool:
    if row["spoils_soon"]:
        return True
    return bool(row["expires"]) and row["expires"] <= (today + timedelta(days=SPOILS_DAYS)).isoformat()


def get_stock(conn, category: str | None = None, today: date | None = None, include_empty: bool = False) -> list[dict]:
    today = today or date.today()
    rows = conn.execute(
        "SELECT p.name, p.category, p.track_mode, p.defrost, p.unit AS punit, p.id AS pid, p.shelf_days, p.defrost_days, p.minor,"
        " p.staple, p.low, p.lasts_days, p.dog_food,"
        " COALESCE(c.is_food, 1) AS is_food, s.qty, s.unit, s.confidence, s.spoils_soon, s.expires, s.frozen_qty"
        " FROM products p LEFT JOIN stock s ON s.product_id = p.id LEFT JOIN categories c ON c.name = p.category"
        " ORDER BY p.category, p.name"
    ).fetchall()
    needed = plan_needs_missing(conn, today) if include_empty == "plan" else {}
    out = []
    for r in rows:
        if category and norm_name(category) not in norm_name(r["category"] or ""):
            continue
        if (r["qty"] or 0) <= 1e-9:
            if r["pid"] in needed:      # нет дома, но нужно для запланированного блюда
                out.append({"name": r["name"], "qty": "0", "unit": r["punit"], "cat": r["category"],
                            "conf": r["confidence"] or "exact", "missing": True, "needed_for": needed[r["pid"]]})
                continue
            if not include_empty or r["qty"] is None:
                continue
        item = {"name": r["name"], "qty": fmt_qty(r["qty"]), "unit": r["unit"], "cat": r["category"],
                "conf": r["confidence"]}
        if r["track_mode"] == "presence":
            item["presence"] = True
        if r["minor"]:
            item["minor"] = True
        if r["staple"]:
            item["staple"] = True
            item["lasts_days"] = r["lasts_days"]
        if r["low"]:
            item["low"] = True
        if r["dog_food"]:
            item["dog_food"] = r["dog_food"]
        fz = max(0.0, min(r["frozen_qty"] or 0, r["qty"]))
        if fz > 0:
            item["frozen_qty"] = fmt_qty(fz)
            item["frozen"] = "all" if fz >= r["qty"] - 1e-9 else "part"
            item["defrost"] = defrost_mode(r)
            if item["defrost"] == "fridge" and (r["defrost_days"] or 1) > 1:
                item["defrost_days"] = r["defrost_days"]
        if r["category"] == BREAD_CATEGORY:
            item["shelf_days"] = r["shelf_days"] or guess_shelf_days(r["name"])
        if not r["is_food"]:
            item["non_food"] = True
        elif _spoils(r, today) and item.get("frozen") != "all":
            item["spoils_soon"] = True
        if r["expires"] and r["is_food"]:
            item["expires"] = item["spoils_on"] = r["expires"]
        out.append(item)
    return out


def plan_needs_missing(conn, today: date | None = None) -> dict[int, list[dict]]:
    """Продукты с нулевым остатком, нужные для запланированных (сегодня и дальше) блюд: {pid: [{dish, date}]}."""
    today = today or date.today()
    out: dict[int, list[dict]] = {}
    stock = {r[0]: r[1] for r in conn.execute("SELECT product_id, qty FROM stock")}
    never = {r[0] for r in conn.execute("SELECT id FROM products WHERE never_buy=1")}
    for pl in conn.execute("SELECT pl.*, r.name AS rname, r.servings AS rservings FROM plan pl"
                           " JOIN recipes r ON r.id=pl.recipe_id WHERE pl.status='planned' AND pl.date>=?"
                           " ORDER BY pl.date", (today.isoformat(),)).fetchall():
        factor = (pl["servings"] or pl["rservings"]) / (pl["rservings"] or 1)
        for pid in _recipe_needs(conn, pl["recipe_id"], factor):
            if (stock.get(pid) or 0) <= 1e-9 and pid not in never:
                lst = out.setdefault(pid, [])
                if not any(x["dish"] == pl["rname"] and x["date"] == pl["date"] for x in lst):
                    lst.append({"dish": pl["rname"], "date": pl["date"]})
    return out


def get_spoiling(conn, days: int = 2, today: date | None = None) -> list[dict]:
    """Что скоро испортится: отмеченное вручную + сроки (хлеб и т. п.) в пределах days дней."""
    today = today or date.today()
    lim = (today + timedelta(days=days)).isoformat()
    out = []
    for i in get_stock(conn, today=today):
        if i.get("missing") or i.get("non_food") or i.get("frozen") == "all":
            continue
        if i.get("spoils_on") and i["spoils_on"] <= lim or (i.get("spoils_soon") and not i.get("spoils_on")):
            out.append({k: i[k] for k in ("name", "qty", "unit", "cat") } | ({"spoils_on": i["spoils_on"]} if i.get("spoils_on") else {}))
    return sorted(out, key=lambda x: x.get("spoils_on", "0000"))


def suggest_from_stock(conn, days: int = 7, today: date | None = None) -> dict:
    """Что есть дома для составления меню, по приоритету: скоро испортится → заморожено → остальное.
    Специи/масла/соусы (presence) и не-еда — отдельной короткой строкой."""
    today = today or date.today()
    spoil = {i["name"] for i in get_spoiling(conn, max(days // 3, 2), today)}
    first, frozen, rest, basics = [], [], [], []
    for i in get_stock(conn, today=today):
        if i.get("missing") or i.get("non_food"):
            continue
        if i.get("presence"):
            basics.append(i["name"])
            continue
        e = {"name": i["name"], "qty": i["qty"], "unit": i["unit"], "cat": i["cat"]}
        if i.get("spoils_on"):
            e["spoils_on"] = i["spoils_on"]
        if i["name"] in spoil:
            first.append(e)
        elif i.get("frozen"):
            e["frozen"] = i["frozen"]
            frozen.append(e)
        else:
            rest.append(e)
    return {"use_first": first, "frozen": frozen, "other": rest, "basics": basics,
            "kitchen_equipment": get_settings(conn).get("kitchen_equipment", []),
            "hint": "Составляя меню, сначала используй use_first, потом frozen и other; недостающее — в покупки."
                    " Если дома есть хлеб — предложи завтраки с хлебом."}


def search_products(conn, q: str, limit: int = 20) -> list[dict]:
    key = norm_name(q)
    out = []
    for r in conn.execute(
        "SELECT p.*, s.qty, s.confidence FROM products p LEFT JOIN stock s ON s.product_id = p.id ORDER BY p.name"
    ):
        hay = " | ".join([norm_name(r["name"])] + [norm_name(a) for a in json.loads(r["aliases"] or "[]")])
        if key in hay:
            out.append({"name": r["name"], "cat": r["category"], "unit": r["unit"], "mode": r["track_mode"],
                        "qty": fmt_qty(r["qty"] or 0), "conf": r["confidence"],
                        "aliases": json.loads(r["aliases"] or "[]") or None})
            if len(out) >= limit:
                break
    return out


# ---------------------------------------------------------------- рецепты

def recipe_by_name(conn, name: str) -> sqlite3.Row:
    key = norm_name(name)
    rows = conn.execute("SELECT * FROM recipes").fetchall()
    for r in rows:
        if norm_name(r["name"]) == key:
            return r
    hits = [r for r in rows if key and key in norm_name(r["name"])]
    if len(hits) == 1:
        return hits[0]
    if hits:
        raise NotFound(f"Несколько рецептов подходят под «{name}»: " + "; ".join(h["name"] for h in hits))
    raise NotFound(f"Рецепт не найден: {name}")


def similar_products(conn, product_id: int) -> list[str]:
    """Возможные дубли: одно название — начало другого («Сахар» ~ «Сахар мелкий Diamant»).
    Сами не склеиваем: «Масло» и «Масло для жарки» — разные продукты, решает человек."""
    rows = conn.execute("SELECT id, name FROM products").fetchall()
    key = next(norm_name(r["name"]) for r in rows if r["id"] == product_id)
    return [r["name"] for r in rows if r["id"] != product_id and norm_name(r["name"])
            and (norm_name(r["name"]).startswith(key + " ") or key.startswith(norm_name(r["name"]) + " "))]


def upsert_recipe(conn, name: str, portions: float = 2, ingredients: list[dict] | None = None,
                  steps: list[str] | None = None, nutrition: dict | None = None,
                  type_: str | None = None, time: str | None = None) -> dict:
    """ingredients = [{name, qty, unit, section?: main|sauce|side, optional?}]; nutrition на порцию: {kcal,p,f,c,fiber}."""
    nutrition = nutrition or {}
    existing = None
    try:
        existing = recipe_by_name(conn, name)
        if norm_name(existing["name"]) != norm_name(name):
            existing = None
    except NotFound:
        pass
    vals = (name.strip(), portions or 1, nutrition.get("kcal"), nutrition.get("p"), nutrition.get("f"),
            nutrition.get("c"), nutrition.get("fiber"), type_, time,
            json.dumps(steps or [], ensure_ascii=False))
    if existing:
        rid = existing["id"]
        conn.execute(
            "UPDATE recipes SET name=?, servings=?, kcal_portion=?, protein_portion=?, fat_portion=?,"
            " carbs_portion=?, fiber_portion=?, type=?, time=?, steps=? WHERE id=?", vals + (rid,))
        conn.execute("DELETE FROM recipe_ingredients WHERE recipe_id=?", (rid,))
    else:
        rid = conn.execute(
            "INSERT INTO recipes(name, servings, kcal_portion, protein_portion, fat_portion, carbs_portion,"
            " fiber_portion, type, time, steps) VALUES (?,?,?,?,?,?,?,?,?,?)", vals).lastrowid
    new_products, similar = [], {}
    for i, ing in enumerate(ingredients or []):
        iname = str(ing.get("name", "")).strip()
        if not iname:
            continue
        p, created = get_or_create_product(conn, iname, ing.get("unit"), ing.get("category"))
        if created:
            new_products.append(p["name"])
            if sim := similar_products(conn, p["id"]):
                similar[p["name"]] = sim
        raw = ing.get("qty")
        conn.execute(
            "INSERT INTO recipe_ingredients(recipe_id, product_id, position, section, name_raw, qty, qty_text, unit,"
            " optional) VALUES (?,?,?,?,?,?,?,?,?)",
            (rid, p["id"], i, ing.get("section") or "main", iname, parse_qty(raw),
             None if raw in (None, "") else str(raw), ing.get("unit") or None, int(bool(ing.get("optional")))),
        )
    return {"recipe_id": rid, "name": name, "updated": bool(existing), "new_products": new_products,
            **({"possible_duplicates": similar} if similar else {})}


def cooked_stats(conn) -> dict[int, tuple[int, str]]:
    """{recipe_id: (сколько раз готовили, дата последнего)}. Считаем по плану со статусом cooked: отмена
    готовки возвращает planned, а у блюд, приготовленных до стартовых остатков, события списания нет."""
    return {r["recipe_id"]: (r["n"], r["last"]) for r in conn.execute(
        "SELECT recipe_id, COUNT(*) AS n, MAX(date) AS last FROM plan WHERE status='cooked' GROUP BY recipe_id")}


def get_recipe(conn, name: str) -> dict:
    r = recipe_by_name(conn, name)
    times, last = cooked_stats(conn).get(r["id"], (0, None))
    ings = conn.execute(
        "SELECT ri.*, p.name AS pname FROM recipe_ingredients ri JOIN products p ON p.id=ri.product_id"
        " WHERE recipe_id=? ORDER BY position", (r["id"],)).fetchall()
    return {
        "id": r["id"], "name": r["name"], "type": r["type"], "time": r["time"], "portions": fmt_qty(r["servings"]),
        "per_portion": {"kcal": r["kcal_portion"], "p": r["protein_portion"], "f": r["fat_portion"],
                        "c": r["carbs_portion"], "fiber": r["fiber_portion"]},
        "ingredients": [
            {"name": i["name_raw"], "qty": i["qty_text"], "unit": i["unit"], "section": i["section"],
             **({"product": i["pname"]} if i["pname"] != i["name_raw"] else {}),
             **({"optional": True} if i["optional"] else {})}
            for i in ings
        ],
        "steps": json.loads(r["steps"] or "[]"),
        "times_cooked": times, "last_cooked": last,
    }


def list_recipes(conn) -> list[dict]:
    stats = cooked_stats(conn)
    return [{"id": r["id"], "name": r["name"], "type": r["type"], "time": r["time"], "portions": fmt_qty(r["servings"]),
             "kcal": r["kcal_portion"], "times_cooked": stats.get(r["id"], (0, None))[0],
             "last_cooked": stats.get(r["id"], (0, None))[1]}
            for r in conn.execute("SELECT * FROM recipes ORDER BY type, name")]


# ---------------------------------------------------------------- очередь блюд (порядок без дат)

def get_queue(conn) -> list[dict]:
    rows = conn.execute("SELECT q.id, q.recipe_id, r.name, r.type, r.time, r.kcal_portion FROM recipe_queue q"
                        " JOIN recipes r ON r.id=q.recipe_id ORDER BY q.position, q.id").fetchall()
    return [{"item_id": r["id"], "position": n, "recipe_id": r["recipe_id"], "recipe": r["name"],
             "type": r["type"], "time": r["time"], "kcal": r["kcal_portion"]} for n, r in enumerate(rows, 1)]


def _queue_order(conn, ids: list[int]) -> None:
    conn.executemany("UPDATE recipe_queue SET position=? WHERE id=?", [(n, i) for n, i in enumerate(ids, 1)])


def _queue_ids(conn, item_id: int | None = None) -> list[int]:
    ids = [r[0] for r in conn.execute("SELECT id FROM recipe_queue ORDER BY position, id")]
    if item_id is not None and item_id not in ids:
        raise NotFound(f"В очереди нет позиции {item_id}")
    return ids


def add_to_queue(conn, recipe_id: int, position: int | None = None) -> list[dict]:
    """Добавляет рецепт в конец очереди или на место position (с 1)."""
    r = conn.execute("SELECT name FROM recipes WHERE id=?", (recipe_id,)).fetchone()
    if not r:
        raise NotFound(f"Нет рецепта с id {recipe_id}")
    if conn.execute("SELECT 1 FROM recipe_queue WHERE recipe_id=?", (recipe_id,)).fetchone():
        raise ValueError(f"«{r['name']}» уже в очереди")
    ids = _queue_ids(conn)
    new = conn.execute("INSERT INTO recipe_queue(recipe_id, position) VALUES (?, 0)", (recipe_id,)).lastrowid
    ids.insert(len(ids) if position is None else max(position - 1, 0), new)
    _queue_order(conn, ids)
    return get_queue(conn)


def remove_from_queue(conn, item_id: int) -> list[dict]:
    ids = _queue_ids(conn, item_id)
    conn.execute("DELETE FROM recipe_queue WHERE id=?", (item_id,))
    _queue_order(conn, [i for i in ids if i != item_id])
    return get_queue(conn)


def move_in_queue(conn, item_id: int, position: int) -> list[dict]:
    ids = [i for i in _queue_ids(conn, item_id) if i != item_id]
    ids.insert(max(position - 1, 0), item_id)
    _queue_order(conn, ids)
    return get_queue(conn)


def clear_queue(conn) -> dict:
    return {"removed": conn.execute("DELETE FROM recipe_queue").rowcount}


def queue_to_plan(conn, item_id: int, date_: str, servings: float | None = None, meal: str | None = None) -> dict:
    """Ставит блюдо из очереди в план на дату и убирает его из очереди."""
    _queue_ids(conn, item_id)
    try:
        date_ = date.fromisoformat(date_).isoformat()
    except (TypeError, ValueError):
        raise ValueError("Дата нужна в формате YYYY-MM-DD") from None
    r = conn.execute("SELECT r.name FROM recipe_queue q JOIN recipes r ON r.id=q.recipe_id WHERE q.id=?",
                     (item_id,)).fetchone()
    res = set_plan(conn, date_, r["name"], servings, meal)
    remove_from_queue(conn, item_id)
    return res


# ---------------------------------------------------------------- настройки

def get_settings(conn) -> dict:
    return {r["key"]: json.loads(r["value"]) for r in conn.execute("SELECT key, value FROM settings ORDER BY key")}


def stock_deduction_enabled(conn) -> bool:
    return get_settings(conn).get("stock_deduction", True) is not False


def set_stock_deduction(conn, enabled: bool) -> dict:
    """Включает или выключает списание остатков при «Приготовили»."""
    conn.execute("INSERT INTO settings(key, value) VALUES ('stock_deduction', ?)"
                 " ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=datetime('now')",
                 (json.dumps(bool(enabled)),))
    return {"stock_deduction": bool(enabled)}


def set_kitchen_equipment(conn, items: list[str]) -> dict:
    """Заменяет весь список кухонной техники."""
    clean = list(dict.fromkeys(x.strip() for x in items if x and x.strip()))
    if not clean:
        raise ValueError("Список техники пуст")
    conn.execute("INSERT INTO settings(key, value) VALUES ('kitchen_equipment', ?)"
                 " ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=datetime('now')",
                 (json.dumps(clean, ensure_ascii=False),))
    return {"kitchen_equipment": clean}


# ---------------------------------------------------------------- план

def plan_defrost(conn, plan_id: int) -> list[dict]:
    """Что разморозить к блюду из плана: продукты, у которых незамороженной части не хватает."""
    pl = conn.execute("SELECT pl.*, r.servings AS rservings FROM plan pl JOIN recipes r ON r.id=pl.recipe_id"
                      " WHERE pl.id=?", (plan_id,)).fetchone()
    if not pl or pl["status"] != "planned":
        return []
    out = []
    factor = (pl["servings"] or pl["rservings"]) / (pl["rservings"] or 1)
    for pid, n in _recipe_needs(conn, pl["recipe_id"], factor).items():
        fz = frozen_qty(conn, pid)
        if fz <= 0:
            continue
        p = conn.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
        mode = defrost_mode(p)
        if mode == "none":
            continue
        fresh = current_qty(conn, pid) - fz
        if n["known"] and not n["mismatch"]:
            if fresh >= n["qty"] - 1e-9:
                continue
            amount = min(n["qty"] - max(fresh, 0), fz)
        else:
            if fresh > 0:
                continue
            amount = None
        days = (p["defrost_days"] or 1) if mode == "fridge" else 0
        out.append({"name": p["name"], "mode": mode, "how": defrost_how(mode, days),
                    "take_out": (date.fromisoformat(pl["date"]) - timedelta(days=days)).isoformat(),
                    **({"qty": fmt_qty(amount), "unit": p["unit"]} if amount else {})})
    return out


def get_plan(conn, from_: str, to: str) -> list[dict]:
    rows = conn.execute(
        "SELECT pl.*, r.name AS recipe FROM plan pl JOIN recipes r ON r.id=pl.recipe_id"
        " WHERE pl.date BETWEEN ? AND ? ORDER BY pl.date, pl.id", (from_, to)).fetchall()
    out = []
    for r in rows:
        item = {"plan_id": r["id"], "date": r["date"], "recipe": r["recipe"], "servings": fmt_qty(r["servings"]),
                "status": r["status"]}
        if r["meal"]:
            item["meal"] = r["meal"]
        if r["note"]:
            item["note"] = json.loads(r["note"]) if r["note"].startswith("{") else r["note"]
        defrost = plan_defrost(conn, r["id"])
        if defrost:
            item["defrost"] = defrost
        out.append(item)
    return out


def find_plan(conn, date_: str, recipe_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM plan WHERE date=? AND recipe_id=? ORDER BY id LIMIT 1",
                        (date_, recipe_id)).fetchone()


def set_plan(conn, date_: str, recipe: str, servings: float | None = None, meal: str | None = None,
             note: str | None = None) -> dict:
    r = recipe_by_name(conn, recipe)
    servings = servings or r["servings"]
    existing = find_plan(conn, date_, r["id"])
    if existing:
        conn.execute("UPDATE plan SET servings=?, meal=COALESCE(?, meal), note=COALESCE(?, note) WHERE id=?",
                     (servings, meal, note, existing["id"]))
        pid = existing["id"]
    else:
        pid = conn.execute("INSERT INTO plan(date, meal, recipe_id, servings, note) VALUES (?,?,?,?,?)",
                           (date_, meal, r["id"], servings, note)).lastrowid
    return {"plan_id": pid, "date": date_, "recipe": r["name"], "servings": fmt_qty(servings),
            "updated": bool(existing)}


def remove_plan(conn, plan_id: int) -> dict:
    """Убрать блюдо из плана. Приготовленное убрать нельзя — сначала undo_event."""
    pl = conn.execute("SELECT pl.*, r.name AS recipe FROM plan pl JOIN recipes r ON r.id=pl.recipe_id WHERE pl.id=?",
                      (plan_id,)).fetchone()
    if not pl:
        raise NotFound("Нет такого плана")
    if pl["status"] == "cooked":
        raise ValueError("Приготовленное блюдо нельзя убрать — сначала отмени готовку")
    conn.execute("DELETE FROM plan WHERE id=?", (plan_id,))
    return {"removed": plan_id, "date": pl["date"], "recipe": pl["recipe"], "meal": pl["meal"]}


def cook_by_date(conn, date_: str, recipe: str, servings: float | None = None, created_by: str | None = None,
                 split: dict | None = None) -> dict:
    r = recipe_by_name(conn, recipe)
    p = conn.execute("SELECT * FROM plan WHERE date=? AND recipe_id=? AND status<>'cooked' ORDER BY id LIMIT 1",
                     (date_, r["id"])).fetchone()
    if p is None:
        pid = set_plan(conn, date_, r["name"], servings)["plan_id"]
    else:
        pid = p["id"]
        if servings:
            conn.execute("UPDATE plan SET servings=? WHERE id=?", (servings, pid))
    return mark_cooked(conn, pid, created_by, split=split)


def skip_plan(conn, plan_id: int, skipped: bool = True) -> dict:
    p = conn.execute("SELECT status FROM plan WHERE id=?", (plan_id,)).fetchone()
    if not p:
        raise NotFound(f"Нет плана {plan_id}")
    if p["status"] == "cooked":
        raise ValueError("Блюдо уже приготовлено — сначала отмени готовку")
    conn.execute("UPDATE plan SET status=? WHERE id=?", ("skipped" if skipped else "planned", plan_id))
    return {"plan_id": plan_id, "status": "skipped" if skipped else "planned"}


def move_plan(conn, plan_id: int, new_date: str) -> dict:
    p = conn.execute("SELECT status FROM plan WHERE id=?", (plan_id,)).fetchone()
    if not p:
        raise NotFound(f"Нет плана {plan_id}")
    if p["status"] == "cooked":
        raise ValueError("Приготовленное блюдо не переносится")
    date.fromisoformat(new_date)
    conn.execute("UPDATE plan SET date=?, status='planned' WHERE id=?", (new_date, plan_id))
    return {"plan_id": plan_id, "date": new_date}


def cooked_event_for_plan(conn, plan_id: int) -> int | None:
    r = conn.execute("SELECT id FROM events WHERE plan_id=? AND type='cooked' AND undone_at IS NULL"
                     " ORDER BY id DESC LIMIT 1", (plan_id,)).fetchone()
    return r["id"] if r else None


# ---------------------------------------------------------------- список покупок

def shopping_list(conn, days: int = 7, today: date | None = None) -> dict:
    """Ингредиенты плана на ближайшие days дней (статус planned) минус остатки + shopping_extra."""
    today = today or date.today()
    end = today + timedelta(days=max(days, 1) - 1)
    plans = conn.execute(
        "SELECT pl.*, r.servings AS rservings, r.name AS rname FROM plan pl JOIN recipes r ON r.id=pl.recipe_id"
        " WHERE pl.status='planned' AND pl.date BETWEEN ? AND ? ORDER BY pl.date",
        (today.isoformat(), end.isoformat())).fetchall()
    total: dict[int, dict] = {}
    for pl in plans:
        flags = {}
        if pl["note"] and pl["note"].startswith("{"):
            flags = {norm_name(k): v for k, v in json.loads(pl["note"]).get("flags", {}).items()}
        factor = (pl["servings"] or pl["rservings"]) / (pl["rservings"] or 1)
        for pid, n in _recipe_needs(conn, pl["recipe_id"], factor).items():
            flag = flags.get(norm_name(n["name"]))
            t = total.setdefault(pid, {**n, "qty": 0.0, "for": [], "flags": set()})
            t["qty"] += n["qty"]
            t["known"] = t["known"] and n["known"]
            t["mismatch"] = t["mismatch"] or n["mismatch"]
            if n is not t:
                t["texts"] = t.get("texts", []) + [x for x in n["texts"] if x not in t.get("texts", [])]
            t["for"].append(f"{pl['date']} {pl['rname']}")
            if flag:
                t["flags"].add(flag)
    items = []
    never = {r[0] for r in conn.execute("SELECT id FROM products WHERE never_buy=1")}
    for pid, t in total.items():
        if pid in never or ("есть" in t["flags"] and "купить" not in t["flags"]):
            continue
        have = current_qty(conn, pid)
        item = {"name": t["name"], "for": sorted(set(t["for"]))}
        if "купить" in t["flags"]:
            item["note"] = "отмечено «купить»"
        elif t["mode"] == "presence":
            if have > 0:
                continue
            item["note"] = "нет в запасах"
        elif t["known"] and not t["mismatch"]:
            missing = t["qty"] - max(have, 0)
            if missing <= 1e-9:
                continue
            item.update(qty=fmt_qty(missing), unit=t["unit"])
        else:
            if have > 0:
                continue
            item["need"] = "; ".join(x for x in t["texts"] if x) or None
        items.append(item)
    from . import staples           # базовые: закончились / «заканчивается» — в покупки и без плана
    have_names = {i["name"] for i in items}
    items += [s for s in staples.shopping_items(conn) if s["name"] not in have_names]
    extra = [{"id": r["id"], "name": r["name"],
              **({"qty": r["qty_text"] or fmt_qty(r["qty"])} if (r["qty_text"] or r["qty"]) else {}),
              **({"unit": r["unit"]} if r["unit"] else {}), **({"note": r["note"]} if r["note"] else {})}
             for r in conn.execute("SELECT * FROM shopping_extra WHERE done=0 ORDER BY id")]
    return {"from": today.isoformat(), "to": end.isoformat(), "items": sorted(items, key=lambda x: x["name"]),
            "extra": extra}


def clear_shopping_check(conn, *names: str) -> None:
    for n in names:
        if n:
            conn.execute("DELETE FROM shopping_checks WHERE name=?", (n,))


PENDING_PLAN_DAYS = 3   # «куплено» для блюда: прячем, пока чек не внесён, но не дольше 3 дней


def shopping_view(conn, days: int = 7, today: date | None = None) -> dict:
    """Ровно то, что во вкладке «Покупки»: что ещё купить. Отмеченное «куплено» в список не входит
    (pending_bought — для отладки: что спрятано и с какого момента). todo — сколько пунктов."""
    conn.execute("DELETE FROM shopping_checks WHERE kind='plan' AND checked_at < datetime('now', ?)",
                 (f"-{PENDING_PLAN_DAYS} days",))
    sl = shopping_list(conn, days, today)
    pend = {r["name"]: r for r in conn.execute("SELECT * FROM shopping_checks")}
    sl["pending_bought"] = [{"name": i["name"], "at": pend[i["name"]]["checked_at"], "kind": pend[i["name"]]["kind"]}
                            for i in sl["items"] if i["name"] in pend]
    sl["items"] = [i for i in sl["items"] if i["name"] not in pend]
    sl["todo"] = len(sl["items"]) + len(sl["extra"])
    return sl


def mark_bought(conn, name: str) -> dict:
    """Галочка «куплено»: пункт сразу уходит из «Покупок». Разовый — удаляется; базовый — снимается
    «заканчивается» и он ждёт чек (вернётся, только если снова отметят «закончилось/заканчивается»);
    для блюда — прячется до события запасов по продукту или на 3 дня. Запасы не меняет.
    Возвращает undo — передай в undo_bought, чтобы вернуть."""
    key = norm_name(name)
    sl = shopping_list(conn, 14)
    x = next((e for e in sl["extra"] if norm_name(e["name"]) == key), None)
    item = None if x else next((i for i in sl["items"] if norm_name(i["name"]) == key), None)
    if x:
        r = conn.execute("SELECT * FROM shopping_extra WHERE id=?", (x["id"],)).fetchone()
        conn.execute("DELETE FROM shopping_extra WHERE id=?", (x["id"],))
        return {"name": r["name"], "removed": True,
                "undo": {"extra": {"name": r["name"], "qty": r["qty_text"], "unit": r["unit"], "note": r["note"]}}}
    if not item:
        raise NotFound(f"В «Покупках» нет пункта: {name}")
    staple = not item.get("for") and bool(item.get("note"))
    p = find_product(conn, item["name"])
    was_low = bool(p and p["low"])
    if was_low:
        conn.execute("UPDATE products SET low=0 WHERE id=?", (p["id"],))
    conn.execute("INSERT OR REPLACE INTO shopping_checks(name, kind) VALUES (?,?)",
                 (item["name"], "staple" if staple else "plan"))
    return {"name": item["name"],
            "hidden_until": "чек/ревизия или снова «закончилось»" if staple else "чек/ревизия, максимум 3 дня",
            "undo": {"name": item["name"], "low": was_low}}


def undo_bought(conn, undo: dict) -> dict:
    """Вернуть пункт, отмеченный «куплено» по ошибке (undo из mark_bought)."""
    if undo.get("extra"):
        e = undo["extra"]
        return add_shopping_item(conn, e["name"], e.get("qty"), e.get("unit"), e.get("note"))
    clear_shopping_check(conn, undo["name"])
    if undo.get("low"):
        p = find_product(conn, undo["name"])
        if p:
            conn.execute("UPDATE products SET low=1 WHERE id=?", (p["id"],))
    return {"name": undo["name"], "restored": True}


def add_shopping_item(conn, name: str, qty=None, unit: str | None = None, note: str | None = None,
                      created_by: str | None = None) -> dict:
    """Разовый пункт в «Покупки» (без плана и без продукта-базового)."""
    name = (name or "").strip()
    if not name:
        raise ValueError("Пустое название")
    p = find_product(conn, name)
    qty_text = None if qty in (None, "") else str(qty).strip()
    eid = conn.execute("INSERT INTO shopping_extra(name, product_id, qty, qty_text, unit, note, created_by)"
                       " VALUES (?,?,?,?,?,?,?)", (name, p["id"] if p else None, parse_qty(qty_text), qty_text,
                                                   (unit or "").strip() or None, (note or "").strip() or None,
                                                   created_by)).lastrowid
    return {"id": eid, "name": name}


def remove_shopping_item(conn, item) -> dict:
    """Убрать разовый пункт (id или название)."""
    s = str(item).strip()
    r = conn.execute("SELECT * FROM shopping_extra WHERE id=?", (int(s),)).fetchone() if s.isdigit() else None
    if r is None:
        r = next((x for x in conn.execute("SELECT * FROM shopping_extra WHERE done=0 ORDER BY id DESC")
                  if norm_name(x["name"]) == norm_name(s)), None)
    if r is None:
        raise NotFound(f"Нет такого разового пункта: {item}")
    conn.execute("DELETE FROM shopping_extra WHERE id=?", (r["id"],))
    return {"removed": r["name"], "id": r["id"]}


# ---------------------------------------------------------------- питание

def person_by_name(conn, name: str) -> sqlite3.Row:
    key = norm_name(name)
    for r in conn.execute("SELECT * FROM people"):
        if norm_name(r["name"]) == key:
            return r
    raise NotFound(f"Нет человека: {name}")


def add_intake(conn, person: str, date_: str, what: str, kcal=None, protein=None, fat=None, carbs=None,
               fiber=None, plan_id: int | None = None) -> dict:
    p = person_by_name(conn, person)
    iid = conn.execute(
        "INSERT INTO intake(person_id, date, what, plan_id, kcal, protein, fat, carbs, fiber) VALUES (?,?,?,?,?,?,?,?,?)",
        (p["id"], date_, what, plan_id, kcal, protein, fat, carbs, fiber)).lastrowid
    return {"intake_id": iid, "person": p["name"], "date": date_}


def get_nutrition(conn, person: str, from_: str, to: str) -> dict:
    p = person_by_name(conn, person)
    days = [dict(r) for r in conn.execute(
        "SELECT date, ROUND(SUM(kcal)) AS kcal, ROUND(SUM(protein),1) AS p, ROUND(SUM(fat),1) AS f,"
        " ROUND(SUM(carbs),1) AS c, ROUND(SUM(fiber),1) AS fiber, COUNT(*) AS n FROM intake"
        " WHERE person_id=? AND date BETWEEN ? AND ? GROUP BY date ORDER BY date", (p["id"], from_, to))]
    return {"person": p["name"],
            "targets": {"kcal": p["kcal_target"], "p": p["protein_target"], "f": p["fat_target"],
                        "c": p["carbs_target"], "fiber": p["fiber_target"]},
            "days": days}


def add_insight(conn, text: str, kind: str | None = None) -> dict:
    return {"insight_id": conn.execute("INSERT INTO insights(kind, text) VALUES (?,?)", (kind, text)).lastrowid}


def recent_events(conn, limit: int = 20) -> list[dict]:
    evs = conn.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (max(1, min(limit, 200)),)).fetchall()
    out = []
    for e in evs:
        lines = conn.execute(
            "SELECT p.name, el.delta, el.unit FROM event_lines el JOIN products p ON p.id=el.product_id"
            " WHERE el.event_id=?", (e["id"],)).fetchall()
        item = {"id": e["id"], "type": e["type"], "date": e["date"], "source": e["source"],
                "lines": [[l["name"], fmt_qty(l["delta"]), l["unit"]] for l in lines]}
        if e["note"]:
            item["note"] = e["note"]
        if e["undone_at"]:
            item["undone"] = True
        out.append(item)
    return out
