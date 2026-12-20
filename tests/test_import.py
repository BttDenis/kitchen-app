import json
from pathlib import Path

from app import domain as d
from scripts import import_planner

SEED = Path(__file__).resolve().parent.parent / "seed" / "planner-export.json"


def test_import_is_idempotent(conn):
    data = json.loads(SEED.read_text(encoding="utf-8"))
    s1 = import_planner.run(conn, data)
    s2 = import_planner.run(conn, data)
    for k in ("products", "recipes", "recipe_ingredients", "plan", "shopping_extra", "people"):
        assert s1[k] == s2[k], k
    assert s1["recipes"] == len(data["RECIPES"])
    assert s1["plan"] == len(data["MENU"])
    assert s1["products_with_stock"] == len(data["INVENTORY"])
    assert s2["plan_new"] == 0 and s2["extra_new"] == 0
    assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1   # одно стартовое событие
    # гречка: 2 пачки по 800 г
    assert d.current_qty(conn, d.product_by_name(conn, "Гречка «Житница»")["id"]) == 1600
    # EATEN → cooked без списания
    plan = d.get_plan(conn, "2026-12-18", "2026-12-18")
    assert plan[0]["status"] == "cooked"
    assert {p["name"] for p in conn.execute("SELECT name FROM people")} == {"Денис", "Второй"}
    # диапазон сохранён текстом и числом
    row = conn.execute("SELECT qty, qty_text FROM recipe_ingredients WHERE name_raw='Бекон кубиками'").fetchone()
    assert row["qty_text"] == "150–200" and row["qty"] == 175
