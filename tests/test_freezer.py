from datetime import date, timedelta

import pytest

from app import domain as d


def stock_item(conn, name):
    return next(i for i in d.get_stock(conn) if i["name"] == name)


@pytest.fixture
def k(conn):
    d.add_purchase(conn, "rewe", "2026-12-20", [
        {"name": "Куриное филе", "qty": 1000, "unit": "г", "category": "Птица"},
        {"name": "Хлеб", "qty": 1, "unit": "шт", "category": "Мука и выпечка"},
        {"name": "Ягоды", "qty": 300, "unit": "г", "category": "Фрукты и ягоды"},
    ])
    d.upsert_recipe(conn, "Курица с ягодами", 2, [
        {"name": "Куриное филе", "qty": 500, "unit": "г"},
        {"name": "Ягоды", "qty": 100, "unit": "г"},
    ], ["Обжарь курицу"])
    return conn


def pid(conn, name):
    return d.product_by_name(conn, name)["id"]


def test_freeze_part_and_undo(k):
    r = d.set_frozen(k, "Куриное филе", 600)
    item = stock_item(k, "Куриное филе")
    assert item["qty"] == 1000 and item["frozen_qty"] == 600 and item["frozen"] == "part"
    assert item["defrost"] == "fridge"
    d.undo_event(k, r["event_id"])
    assert "frozen" not in stock_item(k, "Куриное филе")


def test_freeze_all_defrost_part(k):
    d.set_frozen(k, "Куриное филе")
    assert stock_item(k, "Куриное филе")["frozen"] == "all"
    d.set_frozen(k, "Куриное филе", 200, frozen=False)
    assert stock_item(k, "Куриное филе")["frozen_qty"] == 800
    with pytest.raises(ValueError):
        d.set_frozen(k, "Ягоды", frozen=False)       # в морозилке нет


def test_default_defrost_modes(k):
    assert d.default_defrost("Хлеб", "Мука и выпечка") == "room"
    assert d.default_defrost("Ягоды", "Фрукты и ягоды") == "none"
    assert d.default_defrost("Фарш говяжий", "Прочее") == "fridge"
    assert d.default_defrost("Картофель для аэрогриля (замороженный)", "Прочее") == "none"
    d.set_defrost_mode(k, "Куриное филе", "room")
    d.set_frozen(k, "Куриное филе")
    assert stock_item(k, "Куриное филе")["defrost"] == "room"
    with pytest.raises(ValueError):
        d.set_defrost_mode(k, "Хлеб", "микроволновка")


def test_plan_defrost_only_when_fresh_not_enough(k):
    day = (date.today() + timedelta(days=2)).isoformat()
    plan_id = d.set_plan(k, day, "Курица с ягодами")["plan_id"]
    d.set_frozen(k, "Куриное филе", 400)               # незамороженных 600 ≥ 500 → не нужно
    assert d.plan_defrost(k, plan_id) == []
    d.set_frozen(k, "Куриное филе", 300)               # незамороженных 300 < 500
    df = d.plan_defrost(k, plan_id)
    assert df[0].pop("take_out") == (d.date.fromisoformat(day) - d.timedelta(days=1)).isoformat()
    assert df == [{"name": "Куриное филе", "mode": "fridge", "how": d.DEFROST_TEXT["fridge"], "qty": 200, "unit": "г"}]
    d.set_frozen(k, "Ягоды")                            # ягоды можно сразу — без шага разморозки
    assert [x["name"] for x in d.plan_defrost(k, plan_id)] == ["Куриное филе"]
    assert d.get_plan(k, day, day)[0]["defrost"][0]["name"] == "Куриное филе"


def test_cooking_takes_fresh_first_then_frozen(k):
    d.set_frozen(k, "Куриное филе", 700)               # 300 свежих + 700 ❄️
    plan_id = d.set_plan(k, date.today().isoformat(), "Курица с ягодами")["plan_id"]
    d.mark_cooked(k, plan_id)                           # нужно 500: 300 свежих + 200 из морозилки
    item = stock_item(k, "Куриное филе")
    assert item["qty"] == 500 and item["frozen_qty"] == 500 and item["frozen"] == "all"


def test_manual_minus_takes_fresh_first(k):
    d.set_frozen(k, "Куриное филе", 900)
    d.adjust_stock(k, "Куриное филе", delta=-300)       # 100 свежих + 200 из морозилки
    item = stock_item(k, "Куриное филе")
    assert item["qty"] == 700 and item["frozen_qty"] == 700
    d.adjust_stock(k, "Куриное филе", qty=0)
    assert d.frozen_qty(k, pid(k, "Куриное филе")) == 0


def test_frozen_all_hides_spoils(k):
    d.recompute_stock(k, pid(k, "Хлеб"), spoils_soon=True)
    assert stock_item(k, "Хлеб")["spoils_soon"] is True
    d.set_frozen(k, "Хлеб")
    assert "spoils_soon" not in stock_item(k, "Хлеб")


def test_defrost_days_and_buy_frozen(conn):
    """Утку целиком покупают замороженной и достают за 2 дня, остальное — накануне."""
    d.create_product(conn, "Утка целая", "шт", "Птица")
    r = d.set_defrost_mode(conn, "Утка целая", "fridge", 2, True)
    assert (r["defrost_days"], r["buy_frozen"]) == (2, True)
    d.add_purchase(conn, "kaufland", "2026-12-20", [{"name": "Утка целая", "qty": 1, "unit": "шт"},
                                                    {"name": "Лосось", "qty": 300, "unit": "г"}])
    s = {i["name"]: i for i in d.get_stock(conn)}
    assert s["Утка целая"]["frozen"] == "all" and s["Утка целая"]["defrost_days"] == 2
    assert "frozen" not in s["Лосось"]
    d.set_frozen(conn, "Лосось")
    d.upsert_recipe(conn, "Ужин", 4, [{"name": "Утка целая", "qty": 1, "unit": "шт"}, {"name": "Лосось", "qty": 300, "unit": "г"}])
    df = {x["name"]: x for x in d.plan_defrost(conn, d.set_plan(conn, "2027-01-01", "Ужин")["plan_id"])}
    assert df["Утка целая"]["take_out"] == "2026-12-30" and "1,5–2 дня" in df["Утка целая"]["how"]
    assert df["Лосось"]["take_out"] == "2026-12-31" and "накануне" in df["Лосось"]["how"]
    d.set_defrost_mode(conn, "Утка целая", "fridge")                    # без days срок не сбрасывается
    assert d.find_product(conn, "Утка целая")["defrost_days"] == 2
    with pytest.raises(ValueError):
        d.set_defrost_mode(conn, "Утка целая", "fridge", 9)
