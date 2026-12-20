"""Импорт старого планера (seed/planner-export.json) в базу. Идемпотентный: повторный запуск ничего не дублирует.

Запуск на сервере:
  sudo -u kitchen KITCHEN_DB=/home/kitchen/data/kitchen.db /home/kitchen/app/venv/bin/python -m scripts.import_planner
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db, domain  # noqa: E402
from app.units import convert, norm_name, parse_qty  # noqa: E402

SOURCE = "import:planner"
DEFAULT_FILE = ROOT / "seed" / "planner-export.json"


def _lines(raw: list, section: str) -> list[dict]:
    out = []
    for item in raw or []:
        name, qty, unit = (list(item) + [None, None, None])[:3]
        out.append({"name": name, "qty": qty, "unit": unit or None, "section": section})
    return out


def run(conn, data: dict) -> dict:
    stats = {"products_before": conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]}
    m = re.search(r"planner\.html (\d{4}-\d{2}-\d{2})", data.get("_source", ""))
    inv_date = m.group(1) if m else "2026-12-19"

    # 1. продукты из запасов (без prefix-сопоставления: это «эталонные» имена)
    inv_rows = []
    for it in data.get("INVENTORY", []):
        p = domain.find_product(conn, it["name"])
        if p is None:
            pid = domain.create_product(conn, it["name"], it.get("unit"), it.get("cat"), note=it.get("note"))
        else:
            pid = p["id"]
            conn.execute("UPDATE products SET category=COALESCE(?, category), note=COALESCE(?, note) WHERE id=?",
                         (it.get("cat"), it.get("note"), pid))
        inv_rows.append((pid, it))

    # 2. стартовые остатки — одно событие photo_audit
    opening = conn.execute("SELECT id FROM events WHERE source=? AND type='photo_audit'",
                           (SOURCE + ":inventory",)).fetchone()
    if opening is None:
        lines = []
        for pid, it in inv_rows:
            unit = conn.execute("SELECT unit FROM products WHERE id=?", (pid,)).fetchone()["unit"]
            q, u = convert(parse_qty(it.get("qty")), it.get("unit"))
            if q is not None:
                lines.append((pid, q, u or unit))
        eid = domain.create_event(conn, "photo_audit", inv_date, lines, SOURCE + ":inventory", "import",
                                  note="Стартовые запасы из старого планера")
        stats["opening_event"] = eid
    else:
        stats["opening_event"] = opening["id"]
    for pid, it in inv_rows:
        domain.recompute_stock(conn, pid, confidence=None if opening else "approx", expires=it.get("expires"))

    # 3. рецепты
    recipes = {}
    for r in data.get("RECIPES", []):
        ings = _lines(r.get("ingredients"), "main") + _lines(r.get("sauce"), "sauce") + _lines(r.get("side"), "side")
        res = domain.upsert_recipe(conn, r["name"], r.get("portions") or 2, ings, r.get("steps"),
                                   r.get("nutrition"), r.get("type"), r.get("time"))
        recipes[norm_name(r["name"])] = res["recipe_id"]

    # 4. план
    plan_new = 0
    for mi in data.get("MENU", []):
        key = norm_name(mi["dish"])
        if key not in recipes:  # блюдо есть только в меню — создаём рецепт из его ингредиентов
            res = domain.upsert_recipe(conn, mi["dish"], 2, _lines(mi.get("ingredients"), "main"))
            recipes[key] = res["recipe_id"]
        flags = dict(mi.get("flags") or {})
        for ing in mi.get("ingredients") or []:
            if len(ing) > 3 and ing[3]:
                flags.setdefault(ing[0], ing[3])
        note = {k: v for k, v in (("flags", flags), ("note", mi.get("note"))) if v}
        note_json = json.dumps(note, ensure_ascii=False) if note else None
        existing = domain.find_plan(conn, mi["date"], recipes[key])
        if existing:
            conn.execute("UPDATE plan SET meal=?, note=? WHERE id=?", (mi.get("meal") or None, note_json, existing["id"]))
        else:
            servings = conn.execute("SELECT servings FROM recipes WHERE id=?", (recipes[key],)).fetchone()[0]
            conn.execute("INSERT INTO plan(date, meal, recipe_id, servings, note) VALUES (?,?,?,?,?)",
                         (mi["date"], mi.get("meal") or None, recipes[key], servings, note_json))
            plan_new += 1

    # 5. съеденное — статус cooked без списания (стартовых остатков на тот момент не было)
    eaten = 0
    for e in data.get("EATEN", []):
        rid = recipes.get(norm_name(e["dish"]))
        if rid and e.get("done"):
            eaten += conn.execute("UPDATE plan SET status='cooked' WHERE date=? AND recipe_id=? AND status='planned'",
                                  (e["date"], rid)).rowcount

    # 6. доп. покупки
    extra_new = 0
    for x in data.get("EXTRA", []):
        name, qty, unit = (list(x) + [None, None, None])[:3]
        if not conn.execute("SELECT 1 FROM shopping_extra WHERE name=? AND done=0", (name,)).fetchone():
            p = domain.find_product(conn, name)
            conn.execute("INSERT INTO shopping_extra(name, product_id, qty, qty_text, unit) VALUES (?,?,?,?,?)",
                         (name, p["id"] if p else None, parse_qty(qty), None if qty in (None, "") else str(qty),
                          unit or None))
            extra_new += 1

    # 7. люди: цели одинаковые-заглушки, Денис поправит
    t = data.get("TARGETS", {})
    for person in ("Денис", "Второй"):
        if not conn.execute("SELECT 1 FROM people WHERE name=?", (person,)).fetchone():
            conn.execute("INSERT INTO people(name, kcal_target, protein_target, fat_target, carbs_target, fiber_target)"
                         " VALUES (?,?,?,?,?,?)", (person, t.get("kcal"), t.get("p"), t.get("f"), t.get("c"), t.get("fiber")))

    # 8. «Прочее» → категории по правилам; заморозка — сразу в морозилку
    stats["recategorized"] = domain.recategorize(conn)

    q = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
    stats.update(
        products=q("SELECT COUNT(*) FROM products"),
        products_with_stock=q("SELECT COUNT(*) FROM stock WHERE qty>0"),
        recipes=q("SELECT COUNT(*) FROM recipes"),
        recipe_ingredients=q("SELECT COUNT(*) FROM recipe_ingredients"),
        plan=q("SELECT COUNT(*) FROM plan"), plan_new=plan_new, plan_cooked=q("SELECT COUNT(*) FROM plan WHERE status='cooked'"),
        eaten_marked=eaten, shopping_extra=q("SELECT COUNT(*) FROM shopping_extra"), extra_new=extra_new,
        people=q("SELECT COUNT(*) FROM people"),
        aliases=[(r["name"], json.loads(r["aliases"])) for r in conn.execute("SELECT name, aliases FROM products WHERE aliases<>'[]'")],
    )
    return stats


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("file", nargs="?", default=str(DEFAULT_FILE))
    args = ap.parse_args(argv)
    data = json.loads(Path(args.file).read_text(encoding="utf-8"))
    db.migrate()
    with db.transaction() as conn:
        stats = run(conn, data)
    print(json.dumps(stats, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
