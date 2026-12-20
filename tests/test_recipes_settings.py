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
