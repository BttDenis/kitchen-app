import pytest

from app import domain as d


def test_times_cooked_follows_cook_and_undo(conn):
    d.upsert_recipe(conn, "Омлет", 2, [{"name": "Яйца", "qty": 4, "unit": "шт"}])
    d.upsert_recipe(conn, "Суп", 2, [{"name": "Морковь", "qty": 1, "unit": "шт"}])
    ids = [d.set_plan(conn, day, "Омлет")["plan_id"] for day in ("2026-12-10", "2026-12-12", "2026-12-14")]
    d.mark_cooked(conn, ids[0])
    ev = d.mark_cooked(conn, ids[1])["event_id"]
    r = d.get_recipe(conn, "Омлет")
    assert (r["times_cooked"], r["last_cooked"]) == (2, "2026-12-12")      # запланированное не считается
    d.undo_event(conn, ev)
    rs = {x["name"]: x for x in d.list_recipes(conn)}
    assert (rs["Омлет"]["times_cooked"], rs["Омлет"]["last_cooked"]) == (1, "2026-12-10")
    assert (rs["Суп"]["times_cooked"], rs["Суп"]["last_cooked"]) == (0, None)


def test_kitchen_equipment(conn):
    assert {"аэрогриль", "духовка", "SodaStream"} <= set(d.get_settings(conn)["kitchen_equipment"])
    d.set_kitchen_equipment(conn, ["плита", " блендер ", "плита"])
    assert d.get_settings(conn)["kitchen_equipment"] == ["плита", "блендер"]
    assert d.suggest_from_stock(conn)["kitchen_equipment"] == ["плита", "блендер"]
    with pytest.raises(ValueError):
        d.set_kitchen_equipment(conn, [" "])


def test_stock_deduction_pause(conn):
    conn.execute("INSERT INTO people(name) VALUES ('Денис')")
    d.add_purchase(conn, None, "2026-12-20", [{"name": "Яйца", "qty": 10, "unit": "шт"}])
    d.upsert_recipe(conn, "Омлет", 2, [{"name": "Яйца", "qty": 4, "unit": "шт"}, {"name": "Бекон", "qty": 50, "unit": "г"}],
                    nutrition={"kcal": 400})
    a, b = (d.set_plan(conn, day, "Омлет")["plan_id"] for day in ("2026-12-20", "2026-12-21"))
    before = [tuple(r) for r in conn.execute("SELECT product_id, qty, confidence FROM stock")]
    d.set_stock_deduction(conn, False)
    r = d.mark_cooked(conn, a)
    assert r["stock_deduction"] is False and r["deducted"] == [] and r["not_deducted"] == []
    assert [tuple(x) for x in conn.execute("SELECT product_id, qty, confidence FROM stock")] == before
    assert len(r["intake"]) == 1 and d.get_recipe(conn, "Омлет")["times_cooked"] == 1
    d.undo_event(conn, r["event_id"])                           # отмена работает и без строк списания
    assert conn.execute("SELECT COUNT(*) FROM intake").fetchone()[0] == 0
    d.set_stock_deduction(conn, True)
    assert d.mark_cooked(conn, b)["deducted"] == [{"name": "Яйца", "qty": 4, "unit": "шт"}]
