from datetime import date, timedelta

import pytest

from app import dogs, domain as d, notifications as n

DRY, WET = "Сухой корм для собак", "Паштет для собак, брусок"
D0 = date(2026, 12, 1)


def day(i):
    return D0 + timedelta(days=i)


def stock(conn, dry=6000, wet=10):
    d.add_purchase(conn, "zoo", D0.isoformat(), [{"name": DRY, "qty": dry, "unit": "г"}, {"name": WET, "qty": wet, "unit": "шт"}])


def food(conn, kind):
    return next(f for f in dogs.status(conn)["foods"] if f["kind"] == kind)


def test_nothing_entered_nothing_written_off(conn):
    assert dogs.feed(conn, D0) == []
    f = food(conn, "dry")
    assert f["known"] is False and f["per_day"] == 600 and "days_left" not in f
    dogs.set_feeding(conn, notify=True)
    assert dogs.send_alerts(conn) is None


def test_daily_norm_once_and_catch_up(conn):
    stock(conn)
    assert len(dogs.feed(conn, D0)) == 1 and dogs.feed(conn, D0) == []
    assert (food(conn, "dry")["qty"], food(conn, "wet")["qty"]) == (5400, 8)
    assert dogs.status(conn)["log"] == [{"date": D0.isoformat(), "dry": 600, "wet": 2}]
    assert len(dogs.feed(conn, day(3))) == 3                     # два дня сервер не работал
    f = food(conn, "dry")
    assert (f["qty"], f["days_left"], f["days_min"], f["days_max"]) == (3600, 6, 5, 7)
    w = food(conn, "wet")
    assert (w["qty"], w["days_left"], w["low"]) == (2, 1, True)
    assert next(i for i in d.get_stock(conn) if i["name"] == WET)["frozen_qty"] == 2


def test_undo_day_stays_undone_and_never_negative(conn):
    stock(conn, dry=700, wet=2)
    e = dogs.feed(conn, D0)[0]
    d.undo_event(conn, e)
    assert dogs.feed(conn, D0) == [] and food(conn, "dry")["qty"] == 700
    dogs.feed(conn, day(3))
    assert food(conn, "dry")["qty"] == 0 and food(conn, "wet")["qty"] == 0


def test_check_day_is_not_written_off(conn):
    stock(conn)
    dogs.feed(conn, D0)
    d.adjust_stock(conn, DRY, qty=5000, date_=day(2).isoformat())
    dogs.feed(conn, day(2))
    assert food(conn, "dry")["qty"] == 5000 and food(conn, "wet")["qty"] == 4   # паштет не сверяли
    dogs.feed(conn, day(3))
    assert food(conn, "dry")["qty"] == 4400


def test_paused_deduction_is_not_caught_up(conn):
    stock(conn)
    d.set_stock_deduction(conn, False)
    assert dogs.feed(conn, D0) == []
    d.set_stock_deduction(conn, True)
    dogs.feed(conn, day(1))
    assert food(conn, "dry")["qty"] == 5400


def test_alerts_off_by_default_then_once_per_restock(conn):
    stock(conn, dry=1200, wet=100)
    assert dogs.send_alerts(conn) is None
    dogs.set_feeding(conn, notify=True)
    r = dogs.send_alerts(conn)
    assert "Сухой корм: осталось ≈ 1200 г, примерно на 2 дн." in r["text"] and "Паштет" not in r["text"]
    assert dogs.send_alerts(conn) is None
    dogs.feed(conn, D0), dogs.feed(conn, day(1))
    assert "закончился" in dogs.send_alerts(conn)["text"]
    stock(conn, dry=600, wet=1)
    assert "осталось" in dogs.send_alerts(conn)["text"]          # новый приход — напоминаем снова
    assert n.list_notifications(conn, "denis")["unread"] == 3


def test_two_brands_norms_and_merge(conn):
    stock(conn, dry=100)
    d.add_purchase(conn, "zoo", D0.isoformat(), [{"name": "Корм Б", "qty": 5, "unit": "кг", "category": "Собаки"}])
    dogs.set_dog_food(conn, "Корм Б", "dry")
    dogs.set_feeding(conn, dry_g={"луна": 150}, wet_per_meal=0)
    dogs.feed(conn, D0)
    assert food(conn, "dry")["qty"] == 5100 - 640 and food(conn, "wet")["qty"] == 10
    d.merge_products(conn, DRY, "Корм Б")
    assert food(conn, "dry")["qty"] == 4460
    for bad in (lambda: dogs.set_dog_food(conn, WET, "dry"), lambda: dogs.set_feeding(conn, dry_g={"Рекс": 1}),
                lambda: dogs.set_feeding(conn, meals_per_day=0)):
        with pytest.raises(ValueError):
            bad()
