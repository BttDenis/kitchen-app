from datetime import date

import pytest

from app import domain as d


def qty(conn, name):
    return d.current_qty(conn, d.product_by_name(conn, name)["id"])


def stock_row(conn, name):
    pid = d.product_by_name(conn, name)["id"]
    return conn.execute("SELECT * FROM stock WHERE product_id=?", (pid,)).fetchone()


@pytest.fixture
def kitchen(conn):
    d.add_purchase(conn, "rewe", "2026-12-20", [
        {"name": "Яйца", "qty": 10, "unit": "шт"},
        {"name": "Спагетти", "qty": 0.5, "unit": "кг"},
        {"name": "Бекон", "qty": 100, "unit": "г"},
        {"name": "Соль", "qty": 1, "unit": "пачка"},
    ])
    d.upsert_recipe(conn, "Карбонара", 2, [
        {"name": "Спагетти", "qty": 200, "unit": "г"},
        {"name": "Яйца", "qty": "2–4", "unit": "шт"},
        {"name": "Бекон", "qty": "150–200", "unit": "г"},
        {"name": "Соль", "qty": "щепотка", "unit": ""},
        {"name": "Пармезан", "qty": "пара горстей", "unit": ""},
    ], ["Свари пасту"], {"kcal": 900, "p": 40, "f": 50, "c": 70})
    return conn


def test_purchase_creates_products_and_stock(kitchen):
    c = kitchen
    assert qty(c, "Спагетти") == 500
    assert qty(c, "Яйца") == 10
    assert stock_row(c, "Яйца")["confidence"] == "check"  # новый продукт → проверить
    assert d.product_by_name(c, "Яйца")["track_mode"] == "count"
    assert d.product_by_name(c, "Соль")["track_mode"] == "presence"


def test_second_purchase_adds_up(kitchen):
    d.add_purchase(kitchen, "netto", "2026-12-21", [{"name": "яйца", "qty": 6, "unit": "шт"}])
    assert qty(kitchen, "Яйца") == 16


def test_mark_cooked_deducts_and_clamps(kitchen):
    c = kitchen
    pid = d.set_plan(c, "2026-12-21", "Карбонара", servings=2)["plan_id"]
    res = d.mark_cooked(c, pid)
    assert qty(c, "Спагетти") == 300
    assert qty(c, "Яйца") == 7           # 2–4 → 3
    assert qty(c, "Бекон") == 0          # нужно 175, было 100 → не ниже 0
    assert stock_row(c, "Бекон")["confidence"] == "check"
    assert qty(c, "Соль") == 1           # presence не списывается
    names = {x["name"] for x in res["not_deducted"]}
    assert {"Бекон", "Пармезан"} <= names
    assert c.execute("SELECT status FROM plan WHERE id=?", (pid,)).fetchone()[0] == "cooked"
    with pytest.raises(ValueError):
        d.mark_cooked(c, pid)


def test_servings_scale_deduction(kitchen):
    pid = d.set_plan(kitchen, "2026-12-22", "Карбонара", servings=1)["plan_id"]
    d.mark_cooked(kitchen, pid)
    assert qty(kitchen, "Спагетти") == 400


def test_undo_event_restores_stock_and_plan(kitchen):
    c = kitchen
    pid = d.set_plan(c, "2026-12-21", "Карбонара")["plan_id"]
    eid = d.mark_cooked(c, pid)["event_id"]
    d.undo_event(c, eid)
    assert qty(c, "Спагетти") == 500
    assert qty(c, "Бекон") == 100
    assert c.execute("SELECT status FROM plan WHERE id=?", (pid,)).fetchone()[0] == "planned"
    with pytest.raises(ValueError):
        d.undo_event(c, eid)


def test_adjust_and_waste(kitchen):
    c = kitchen
    d.adjust_stock(c, "Спагетти", qty=250, reason="пересчитал")
    assert qty(c, "Спагетти") == 250
    assert stock_row(c, "Спагетти")["confidence"] == "exact"
    d.adjust_stock(c, "Яйца", delta=2, kind="waste", reason="разбились")
    assert qty(c, "Яйца") == 8
    with pytest.raises(ValueError):
        d.adjust_stock(c, "Яйца", qty=1, delta=1)


def test_shopping_list(kitchen):
    c = kitchen
    d.set_plan(c, "2026-12-21", "Карбонара", servings=4)     # нужно 400 г спагетти, 6 яиц, 350 г бекона
    d.set_plan(c, "2026-12-30", "Карбонара")                   # вне окна 3 дней
    c.execute("INSERT INTO shopping_extra(name, qty_text) VALUES ('Панко', '1 пачка')")
    sl = d.shopping_list(c, days=3, today=date(2026, 12, 20))
    items = {i["name"]: i for i in sl["items"]}
    assert "Спагетти" not in items                 # 500 ≥ 400
    assert "Яйца" not in items                     # 10 ≥ 6
    assert items["Бекон"]["qty"] == 250 and items["Бекон"]["unit"] == "г"
    assert "Соль" not in items                     # presence, есть
    assert items["Пармезан"]["need"] == "пара горстей"
    assert [{k: v for k, v in x.items() if k != "id"} for x in sl["extra"]] == [{"name": "Панко", "qty": "1 пачка"}]


def test_shopping_list_flags(kitchen):
    import json
    c = kitchen
    d.set_plan(c, "2026-12-21", "Карбонара", note=json.dumps({"flags": {"Пармезан": "есть", "Спагетти": "купить"}}))
    items = {i["name"] for i in d.shopping_list(c, 3, today=date(2026, 12, 20))["items"]}
    assert "Пармезан" not in items and "Спагетти" in items


def test_stock_derived_from_events(kitchen):
    c = kitchen
    c.execute("UPDATE stock SET qty=999")          # кэш испорчен
    pid = d.product_by_name(c, "Спагетти")["id"]
    d.recompute_stock(c, pid)
    assert qty(c, "Спагетти") == 500
    assert stock_row(c, "Спагетти")["qty"] == 500


def test_spoils_soon(conn):
    d.add_purchase(conn, "rewe", "2026-12-20", [{"name": "Грибы шимеджи", "qty": 150, "unit": "г"}])
    pid = d.product_by_name(conn, "Грибы шимеджи")["id"]
    d.recompute_stock(conn, pid, expires="2026-12-25")
    s = {x["name"]: x for x in d.get_stock(conn, today=date(2026, 12, 23))}
    assert s["Грибы шимеджи"]["spoils_soon"] is True
    s = {x["name"]: x for x in d.get_stock(conn, today=date(2026, 12, 20))}
    assert "spoils_soon" not in s["Грибы шимеджи"]


def test_prefix_match_only_in_stock_and_not_generic(conn):
    d.add_purchase(conn, None, "2026-12-20", [{"name": "Рис для суши Taiyori", "qty": 1, "unit": "кг"},
                                              {"name": "Масло для жарки Bertolli", "qty": 1, "unit": "шт"}])
    assert d.find_product(conn, "Рис", prefix=True)["name"] == "Рис для суши Taiyori"
    assert d.find_product(conn, "Масло", prefix=True) is None
    assert d.find_product(conn, "Картофель", prefix=True) is None


def test_nutrition(conn):
    conn.execute("INSERT INTO people(name, kcal_target) VALUES ('Денис', 2000)")
    d.add_intake(conn, "денис", "2026-12-20", "Карбонара", kcal=900, protein=40)
    d.add_intake(conn, "Денис", "2026-12-20", "Яблоко", kcal=80)
    n = d.get_nutrition(conn, "Денис", "2026-12-20", "2026-12-20")
    assert n["days"][0]["kcal"] == 980 and n["targets"]["kcal"] == 2000


def test_cook_by_date_creates_plan(kitchen):
    res = d.cook_by_date(kitchen, "2026-12-25", "карбонара")
    assert res["recipe"] == "Карбонара"
    assert d.get_plan(kitchen, "2026-12-25", "2026-12-25")[0]["status"] == "cooked"


def test_upsert_recipe_reports_possible_duplicates(conn):
    """«Сахар» в рецепте создавал дубль брендового «Сахар мелкий Diamant…» молча."""
    d.create_product(conn, "Сахар мелкий Diamant Feinster Zucker", "пачка")
    ings = [{"name": "Сахар", "qty": "щепотка"}, {"name": "Манго", "qty": 1, "unit": "шт"}]
    r = d.upsert_recipe(conn, "Боул", 2, ings)
    assert r["possible_duplicates"] == {"Сахар": ["Сахар мелкий Diamant Feinster Zucker"]}
    d.merge_products(conn, "Сахар", "Сахар мелкий Diamant Feinster Zucker")
    r = d.upsert_recipe(conn, "Боул", 2, ings)                 # после склейки имя — алиас
    assert r["new_products"] == [] and "possible_duplicates" not in r


def test_pack_qty_converts_can_to_grams(conn):
    """«1 банка» в рецепте и в чеке = pack_qty граммов продукта; в рецепте остаётся «1 банка»."""
    d.create_product(conn, "Шпроты в масле", "г", "Консервы")
    d.add_purchase(conn, "lidl", "2026-12-20", [{"name": "Шпроты в масле", "qty": 160, "unit": "г"}])
    d.upsert_recipe(conn, "Запеканка", 2, [{"name": "Шпроты в масле", "qty": 1, "unit": "банка"}])
    d.set_plan(conn, "2026-12-20", "Запеканка", 4)
    today = d.date(2026, 12, 20)
    need = lambda: [i for i in d.shopping_list(conn, 7, today)["items"] if i["name"] == "Шпроты в масле"]
    assert need() == []                                        # без размера банки единицы не сравнимы
    d.set_pack_qty(conn, "Шпроты в масле", 160)
    assert (need()[0]["qty"], need()[0]["unit"]) == (160, "г")  # 2 банки нужно, одна есть
    d.add_purchase(conn, "lidl", "2026-12-20", [{"name": "Шпроты в масле", "qty": 1, "unit": "банка"}])
    assert need() == []
    assert d.current_qty(conn, d.find_product(conn, "Шпроты в масле")["id"]) == 320
    ing = d.get_recipe(conn, "Запеканка")["ingredients"][0]
    assert (ing["qty"], ing["unit"]) == ("1", "банка")


def test_minor_flag_in_stock(conn):
    d.create_product(conn, "Желатин", "г", "Мука и выпечка")
    d.add_purchase(conn, "rewe", "2026-12-27", [{"name": "Желатин", "qty": 10, "unit": "г"}])
    assert "minor" not in d.get_stock(conn)[0]
    assert d.set_product_minor(conn, "желатин", True) == {"name": "Желатин", "minor": True}
    assert d.get_stock(conn)[0]["minor"] is True
    d.set_product_minor(conn, "Желатин", False)
    assert "minor" not in d.get_stock(conn)[0]


def test_set_targets_partial(conn):
    if not conn.execute("SELECT 1 FROM people").fetchone():
        conn.executemany("INSERT INTO people(name, kcal_target, protein_target, fat_target, carbs_target, fiber_target)"
                         " VALUES (?, 2000, 90, 70, 250, 28)", [("Денис",), ("Лана",)])
    before = d.get_targets(conn)
    r = d.set_targets(conn, "денис", kcal=2600, p=140, f=None)
    assert r["kcal"] == 2600 and r["p"] == 140 and r["f"] == before[0]["f"]
    assert d.get_targets(conn, "Лана")[0] == before[1]
    with pytest.raises(d.NotFound):
        d.set_targets(conn, "Боб", kcal=1)


def test_aliases_and_rename(conn):
    from app import domain as d
    d.create_product(conn, "Льняное семя", "г", "Орехи")
    d.create_product(conn, "Чиа", "г", "Орехи")
    flax = d.product_by_name(conn, "Льняное семя")["id"]
    d.add_alias(conn, flax, "Семена чиа")
    assert d.product_by_name(conn, "Семена чиа")["name"] == "Льняное семя"
    import pytest
    with pytest.raises(ValueError):
        d.add_product_alias(conn, "Чиа", "Семена чиа")
    d.remove_alias(conn, "Льняное семя", "семена чиа")
    d.add_product_alias(conn, "Чиа", "Семена чиа")
    assert d.product_by_name(conn, "Семена чиа")["name"] == "Чиа"
    r = d.rename_product(conn, "Чиа", "Семена чиа чёрные", keep_alias=True)
    assert set(r["aliases"]) == {"Семена чиа", "Чиа"}
    with pytest.raises(ValueError):
        d.rename_product(conn, "Льняное семя", "семена чиа чёрные")


def test_rename_recipe_keeps_plan(conn):
    from app import domain as d
    rid = conn.execute("SELECT id FROM recipes LIMIT 1").fetchone()
    if rid is None:
        conn.execute("INSERT INTO recipes(name) VALUES ('Суп')"); rid = conn.execute("SELECT id FROM recipes").fetchone()
    rid = rid[0]
    conn.execute("INSERT INTO plan(date, recipe_id) VALUES ('2027-01-17', ?)", (rid,))
    r = d.rename_recipe(conn, rid, "Новое имя")
    assert r["name"] == "Новое имя"
    assert conn.execute("SELECT r.name FROM plan p JOIN recipes r ON r.id=p.recipe_id").fetchone()[0] == "Новое имя"
