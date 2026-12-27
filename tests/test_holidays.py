"""Праздники: меню по разделам, подготовка по дням, КБЖУ на человека; в покупки и запасы не идут."""
from datetime import date

import pytest

from app import domain as d, holidays as h


@pytest.fixture
def k(conn):
    d.upsert_recipe(conn, "Бутерброды с икрой", 2, [{"name": "Красная икра", "qty": 100, "unit": "г"},
                                                    {"name": "Багет", "qty": 0.5, "unit": "шт"}],
                    nutrition={"kcal": 420, "p": 19, "f": 20, "c": 40, "fiber": 2}, type_="Закуска")
    d.upsert_recipe(conn, "Курица целиком", 2, [{"name": "Курица целая", "qty": 1, "unit": "шт"}],
                    ["Запечь"], {"kcal": 1150, "p": 80, "f": 60, "c": 70, "fiber": 7})
    d.upsert_recipe(conn, "Тосты со шпротами", 2, [{"name": "Шпроты", "qty": 1, "unit": "банка"}])
    return conn


def rid(conn, name):
    return d.recipe_by_name(conn, name)["id"]


def test_holiday_menu_not_in_shopping(k):
    ev = h.create_holiday(k, "Новый год 2026–2027", "2026-12-31", 2)
    assert ev["dish_count"] == 0 and [s["section"] for s in ev["sections"]][:2] == ["Закуски", "Горячее"]
    h.add_holiday_dish(k, ev["id"], rid(k, "Бутерброды с икрой"), "Закуски", status="approved")
    h.add_holiday_dish(k, "Новый год", rid(k, "Курица целиком"), "горячее", status="утверждено",
                       prep=["30.12 вечером — натереть солью и маслом", "29.12 утром — переложить в холодильник"])
    g = h.get_holiday(k, ev["id"])
    hot = g["sections"][1]["dishes"][0]
    assert hot["recipe"] == "Курица целиком" and hot["status_text"] == "утверждено" and hot["steps"] == ["Запечь"]
    assert [p["day"] for p in g["prep"]] == ["2026-12-29", "2026-12-30"] and g["prep"][0]["dish"] == "Курица целиком"
    assert g["per_person"] == {"kcal": 1570, "p": 99, "f": 80, "c": 110, "fiber": 9}
    # праздник не влияет на покупки, запасы и план
    assert d.shopping_list(k, 14, date(2026, 12, 28))["items"] == []
    assert d.get_plan(k, "2026-12-31", "2026-12-31") == []
    with pytest.raises(ValueError):
        h.add_holiday_dish(k, ev["id"], rid(k, "Курица целиком"), "Горячее")       # повтор
    with pytest.raises(ValueError):
        h.add_holiday_dish(k, ev["id"], rid(k, "Тосты со шпротами"), "Супы")      # нет раздела
    with pytest.raises(ValueError):
        h.add_holiday_dish(k, ev["id"], rid(k, "Тосты со шпротами"), "Закуски", prep=["когда-нибудь"])


def test_order_update_remove(k):
    ev = h.create_holiday(k, "НГ", "2027-01-02", 3)
    a = h.add_holiday_dish(k, ev["id"], rid(k, "Бутерброды с икрой"), "Закуски")["dish_id"]
    b = h.add_holiday_dish(k, ev["id"], rid(k, "Тосты со шпротами"), "Закуски")["dish_id"]
    c = h.add_holiday_dish(k, ev["id"], rid(k, "Курица целиком"), "Закуски", position=1)["dish_id"]
    names = lambda s=0: [x["dish_id"] for x in h.get_holiday(k, ev["id"])["sections"][s]["dishes"]]
    assert names() == [c, a, b]
    h.move_holiday_dish(k, b, -1)
    assert names() == [c, b, a]
    r = h.update_holiday_dish(k, c, section="Горячее", note="  без чеснока ", prep=["30.12 — разморозить"])
    assert (r["note"], r["prep"]) == ("без чеснока", [{"day": "2026-12-30", "text": "разморозить"}])  # год назад
    assert names() == [b, a] and names(1) == [c]
    assert h.update_holiday_dish(k, c, note="", prep=[])["note"] is None
    assert h.update_holiday_dish(k, c, status="approved")["status"] == "утверждено"
    assert h.remove_holiday_dish(k, b)["recipe"] == "Тосты со шпротами"
    assert names() == [a]
    assert h.update_holiday(k, ev["id"], guests=4)["guests"] == 4
    assert h.list_holidays(k)[0]["dishes"] == 2


def test_remove_plan_keeps_cooked(k):
    p = d.set_plan(k, "2026-12-31", "Курица целиком")["plan_id"]
    assert d.remove_plan(k, p)["recipe"] == "Курица целиком"
    p = d.set_plan(k, "2026-12-31", "Тосты со шпротами")["plan_id"]
    d.mark_cooked(k, p)
    with pytest.raises(ValueError):
        d.remove_plan(k, p)
    with pytest.raises(d.NotFound):
        d.remove_plan(k, 999)
