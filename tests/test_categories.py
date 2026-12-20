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
    assert cat("Панко") == "Азиатское" and cat("Савоярди") == "Сладкое"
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


def test_parts_map_to_whole_and_merge(conn):
    assert d.whole_product_name("Сок лайма") == "Лайм"
    assert d.whole_product_name("Лимон (цедра)") == "Лимон"
    assert d.whole_product_name("сок половины лимона") == "Лимон"
    assert d.whole_product_name("Лимонный сок") is None
    d.add_purchase(conn, None, "2026-12-20", [{"name": "Лайм", "qty": 3, "unit": "шт"}])
    assert d.find_product(conn, "Сок лайма")["name"] == "Лайм"
    d.create_product(conn, "Яйцо", "шт")
    d.add_purchase(conn, None, "2026-12-20", [{"name": "Яйцо", "qty": 4, "unit": "шт"},
                                              {"name": "Яйца", "qty": 6, "unit": "шт"}])
    d.merge_products(conn, "Яйцо", "Яйца")
    assert {i["name"]: i for i in d.get_stock(conn)}["Яйца"]["qty"] == 10
    assert d.find_product(conn, "Яйцо")["name"] == "Яйца"


def test_bread_shelf_and_spoiling(conn):
    d.add_purchase(conn, None, "2026-12-20", [{"name": "Хлеб ржаной", "qty": 1, "unit": "шт"},
                                              {"name": "Тортильи пшеничные", "qty": 6, "unit": "шт"},
                                              {"name": "Фольга", "qty": 1, "unit": "шт"}])
    s = {i["name"]: i for i in d.get_stock(conn, today=d.date(2026, 12, 20))}
    assert s["Хлеб ржаной"]["cat"] == "Хлеб" and s["Хлеб ржаной"]["spoils_on"] == "2026-12-23"
    assert s["Тортильи пшеничные"]["spoils_on"] == "2026-12-27"
    assert s["Фольга"]["cat"] == "Хозтовары" and s["Фольга"]["non_food"]
    sp = d.get_spoiling(conn, 2, today=d.date(2026, 12, 21))
    assert [x["name"] for x in sp] == ["Хлеб ржаной"]
    d.set_shelf_days(conn, "Хлеб ржаной", 5)
    assert {i["name"]: i for i in d.get_stock(conn)}["Хлеб ржаной"]["spoils_on"] == "2026-12-25"
    sug = d.suggest_from_stock(conn, 7, today=d.date(2026, 12, 21))
    assert "Фольга" not in str(sug)


def test_zero_stock_hidden_even_if_planned(conn):
    d.upsert_recipe(conn, "Сырники", 2, [{"name": "Творог", "qty": 400, "unit": "г"}])
    d.create_product(conn, "Сметана", "г")
    d.set_plan(conn, "2099-01-01", "Сырники")
    s = {i["name"]: i for i in d.get_stock(conn)}
    assert "Творог" not in s and "Сметана" not in s


def test_cooked_converts_kitchen_measures(conn):
    """Баг 19.12: «1 стакан» гречки и «2 ст. л.» песто-кубиков не списывались (единицы «не сравнимы»)."""
    d.add_purchase(conn, None, "2026-12-19", [
        {"name": "Гречка", "qty": 1200, "unit": "г", "category": "Крупы, макароны, бобовые"},
        {"name": "Песто кубики", "qty": 19, "unit": "кубиков по ~1 ч. л.", "category": "Заморозка и полуфабрикаты"},
        {"name": "Йогурт", "qty": 500, "unit": "г"}])
    d.upsert_recipe(conn, "Гречка с песто", 2, [{"name": "Гречка", "qty": 1, "unit": "стакан"},
                                               {"name": "Песто кубики", "qty": 2, "unit": "ст. л."},
                                               {"name": "Йогурт", "qty": 3.5, "unit": "ст. л."}])
    pl = d.set_plan(conn, "2026-12-19", "Гречка с песто")
    pid = pl["plan_id"]
    r = d.mark_cooked(conn, pid)
    got = {x["name"]: x["qty"] for x in r["deducted"]}
    assert got == {"Гречка": 180, "Песто кубики": 6, "Йогурт": 52.5}
    assert r["not_deducted"] == []
    assert conn.execute("SELECT COUNT(*) FROM event_lines WHERE event_id=?", (r["event_id"],)).fetchone()[0] >= 3
