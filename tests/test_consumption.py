from app import cocktails as ck, consumption as cs, domain as d

import pytest


@pytest.fixture
def home(conn):
    conn.executemany("INSERT INTO people(name, kcal_target) VALUES (?, 2000)", [("Денис",), ("Лана",)])
    d.create_product(conn, "Вермут Martini Bianco", "мл", "Напитки и жидкости")
    d.create_product(conn, "Тоник", "мл", "Напитки и жидкости")
    d.create_product(conn, "Лайм", "шт", "Фрукты и ягоды")
    d.create_product(conn, "Сыр", "г", "Молочка")
    d.add_purchase(conn, "rewe", "2026-12-27", [{"name": "Вермут Martini Bianco", "qty": 500, "unit": "мл"},
                                                {"name": "Тоник", "qty": 100, "unit": "мл"},
                                                {"name": "Лайм", "qty": 2, "unit": "шт"},
                                                {"name": "Сыр", "qty": 200, "unit": "г"}])
    conn.execute("UPDATE products SET kcal_100g=400, protein_100g=25 WHERE name='Сыр'")
    ck.upsert_cocktail(conn, "Бьянко-тоник", "Лёгкие со льдом",
                       [{"name": "Вермут Martini Bianco", "qty": 50, "unit": "мл"},
                        {"name": "Тоник", "qty": 120, "unit": "мл"},
                        {"name": "Лайм", "qty": 1, "unit": "шт", "optional": True}])
    return conn


def qty(conn, name):
    return d.current_qty(conn, d.product_by_name(conn, name)["id"])


def test_cocktail_deducts_without_going_negative_and_undo(home):
    r = cs.log_consumption(home, "cocktail", "Бьянко-тоник", "оба", 1, date_="2026-12-28")
    assert r["stock_deduction"] and qty(home, "Вермут Martini Bianco") == 450
    assert qty(home, "Тоник") == 0                                   # было 100 из 120 — в минус не уходит
    assert {i["name"] for i in d.get_stock(home, include_empty=True) if i["conf"] == "check"} >= {"Тоник"}
    assert qty(home, "Лайм") == 2                                    # добавку не отметили — не списана
    assert [i["person"] for i in r["intake"]] == ["Денис", "Лана"]
    d.undo_event(home, r["event_id"])
    assert qty(home, "Вермут Martini Bianco") == 500 and qty(home, "Тоник") == 100
    assert home.execute("SELECT count(*) FROM intake").fetchone()[0] == 0
    cs.log_consumption(home, "cocktail", "Бьянко-тоник", "Лана", 1, extras=["Лайм"])
    assert qty(home, "Лайм") == 1


def test_product_with_shares_and_kbju(home):
    r = cs.log_consumption(home, "product", "Сыр", {"Денис": 3, "Лана": 1}, 100, "г")
    assert qty(home, "Сыр") == 100
    k = {i["person"]: i["kcal"] for i in r["intake"]}
    assert k == {"Денис": 300.0, "Лана": 100.0}


def test_deduction_off_and_food(home):
    d.set_stock_deduction(home, False)
    r = cs.log_consumption(home, "product", "Сыр", "Денис", 50, "г")
    assert r["stock_deduction"] is False and qty(home, "Сыр") == 200 and r["intake"][0]["kcal"] == 200
    f = cs.log_consumption(home, "food", "Шаурма", "Денис", nutrition={"kcal": 700, "p": 35})
    assert f["intake"][0] == {"person": "Денис", "amount": 1, "unit": None, "kcal": 700.0, "protein": 35.0}
    with pytest.raises(ValueError):
        cs.log_consumption(home, "food", "Что-то", "Денис")
    with pytest.raises(d.NotFound):
        cs.log_consumption(home, "product", "Сыр", "Боб", 1)


def test_never_buy_hidden_from_shopping(conn):
    d.create_product(conn, "Вода", "мл", "Напитки и жидкости")
    r = d.upsert_recipe(conn, "Чай", 1, [{"name": "Вода", "qty": 300, "unit": "мл"}])
    d.set_plan(conn, "2099-01-01", "Чай")
    from datetime import date
    assert [i["name"] for i in d.shopping_list(conn, 30000, date(2026, 12, 28))["items"]] == ["Вода"]
    d.set_never_buy(conn, "Вода")
    assert d.shopping_list(conn, 30000, date(2026, 12, 28))["items"] == []


def test_recipe_portion_deducts_scaled(home):
    d.upsert_recipe(home, "Сырная тарелка", 2, [{"name": "Сыр", "qty": 100, "unit": "г"}])
    r = cs.log_consumption(home, "recipe", "Сырная тарелка", "Денис", 1)
    assert qty(home, "Сыр") == 150 and r["deducted"] == [{"name": "Сыр", "qty": 50, "unit": "г"}]


def test_intake_keeps_its_unit(home):
    cs.log_consumption(home, "product", "Сыр", "оба", 50, "г")
    cs.log_consumption(home, "cocktail", "Бьянко-тоник", "Денис", 2)
    cs.log_consumption(home, "food", "Чай с мёдом", "Денис", nutrition={"kcal": 38})
    cs.log_consumption(home, "food", "Пицца", "Денис", 2, nutrition={"kcal": 900})
    got = [tuple(r) for r in home.execute("SELECT what, servings, unit FROM intake WHERE person_id=1 ORDER BY id")]
    assert got == [("Сыр", 25, "г"), ("Бьянко-тоник", 2, "бокал"), ("Чай с мёдом", 1, None), ("Пицца", 2, "порц")]


def test_migration_fills_units_of_old_rows(home):
    from pathlib import Path
    cs.log_consumption(home, "product", "Сыр", "оба", 50, "г")
    cs.log_consumption(home, "product", "Сыр", "Денис", 0.05, "кг")      # списано 50 г, записано 0.05 — единица неизвестна
    cs.log_consumption(home, "cocktail", "Бьянко-тоник", "Денис", 1)
    cs.log_consumption(home, "food", "Чай", "Денис", nutrition={"kcal": 38})
    sql = (Path(__file__).parent.parent / "migrations/020_intake_unit.sql").read_text(encoding="utf-8")
    home.execute("ALTER TABLE intake DROP COLUMN unit")
    home.executescript(sql)
    assert [r[0] for r in home.execute("SELECT unit FROM intake ORDER BY id")] == ["г", "г", None, "бокал", None]
