import json
from pathlib import Path

import pytest

from app import domain as d
from scripts import import_planner

SEED = Path(__file__).resolve().parent.parent / "seed" / "planner-export.json"


def test_import_leaves_nothing_in_other(conn):
    stats = import_planner.run(conn, json.loads(SEED.read_text(encoding="utf-8")))
    assert stats["recategorized"]["left_in_other"] == []
    cat = lambda n: conn.execute("SELECT category FROM products WHERE name=?", (n,)).fetchone()[0]  # noqa: E731
    assert cat("Маскарпоне") == "Молочка" and cat("Яйца") == "Молочка"
    assert cat("Лимончелло") == "Напитки и жидкости"
    assert cat("Укроп замороженный") == "Заморозка и полуфабрикаты"
    assert cat("Панко") == "Мука и выпечка" and cat("Савоярди") == "Сладкое"
    # песто-кубики из «Заморозки» сразу в морозилке
    pesto = next(i for i in d.get_stock(conn) if i["name"].startswith("Песто"))
    assert pesto["frozen"] == "all"


def test_categories_table_and_add(conn):
    names = [c["name"] for c in d.list_categories(conn)]
    assert names[0] == "Мясо" and names[-1] == "Прочее" and "Молочка" in names and "Напитки и жидкости" in names
    d.add_category(conn, "Бытовое", "🧽", after="Напитки и жидкости")
    names = [c["name"] for c in d.list_categories(conn)]
    assert names.index("Бытовое") == names.index("Напитки и жидкости") + 1
    with pytest.raises(ValueError):
        d.add_category(conn, "бытовое")


def test_new_product_category_guess_and_freezer(conn):
    d.add_purchase(conn, "rewe", "2026-12-20", [{"name": "Кефир 2,5%", "qty": 1, "unit": "л"},
                                                {"name": "Шпинат замороженный", "qty": 450, "unit": "г"}])
    s = {i["name"]: i for i in d.get_stock(conn)}
    assert s["Кефир 2,5%"]["cat"] == "Молочка" and "frozen" not in s["Кефир 2,5%"]
    assert s["Шпинат замороженный"]["frozen"] == "all"
    d.set_product_category(conn, "Кефир 2,5%", "Заморозка и полуфабрикаты")
    assert {i["name"]: i for i in d.get_stock(conn)}["Кефир 2,5%"]["frozen"] == "all"
    with pytest.raises(d.NotFound):
        d.set_product_category(conn, "Кефир 2,5%", "Нет такой")


def test_zero_stock_hidden(conn):
    d.add_purchase(conn, None, "2026-12-20", [{"name": "Молоко", "qty": 1, "unit": "л"}])
    d.adjust_stock(conn, "Молоко", qty=0)
    assert not any(i["name"] == "Молоко" for i in d.get_stock(conn))
    assert any(i["name"] == "Молоко" for i in d.get_stock(conn, include_empty=True))
    assert d.find_product(conn, "Молоко") is not None       # продукт не удалён
