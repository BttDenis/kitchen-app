from datetime import date

from app import domain as d, notifications as n, staples as st, telegram as tg


def setup(conn):
    d.create_product(conn, "Мёд", "шт", "Сладкое")
    d.create_product(conn, "Яйца", "шт", "Молочка")              # не внесены — про них молчим
    d.create_product(conn, "Оливковое масло", "мл", "Масла и уксусы")
    d.add_purchase(conn, "rewe", "2026-11-01", [{"name": "Мёд", "qty": 1, "unit": "шт"},
                                                {"name": "Оливковое масло", "qty": 500, "unit": "мл"}])
    for p in ("Мёд", "Яйца", "Оливковое масло"):
        st.set_staple(conn, p)


def names(items):
    return [i["name"] for i in items]


def test_out_low_go_to_shopping_and_purchase_resets(conn):
    setup(conn)
    sl = lambda: d.shopping_list(conn, 7, date(2026, 12, 28))["items"]  # noqa: E731
    assert sl() == []                                            # яйца не внесены — не «закончились»
    st.mark_low(conn, "Оливковое масло")
    assert [(i["name"], i["note"]) for i in sl()] == [("Оливковое масло", "заканчивается")]
    st.mark_out(conn, "Мёд")
    assert ("Мёд", "закончилось") in [(i["name"], i["note"]) for i in sl()]
    d.add_purchase(conn, "rewe", "2026-12-28", [{"name": "Оливковое масло", "qty": 500, "unit": "мл"}])
    assert names(sl()) == ["Мёд"]
    assert {i["name"]: i.get("low") for i in d.get_stock(conn)}["Оливковое масло"] is None


def test_daily_alerts_once_with_buttons_and_answers(conn):
    setup(conn)
    st.set_staple(conn, "Мёд", lasts_days=30)
    today = date(2026, 12, 28)
    a = st.alerts(conn, today)
    assert names(a["check"]) == ["Мёд", "Оливковое масло"] and a["out"] == []
    tg.set_bot_name(conn, "b")
    code = tg.make_link_code(conn, "denis")["url"].split("start=")[1]
    tg.handle_message(conn, {"chat": {"id": 9, "type": "private"}, "text": f"/start {code}"})
    r = st.send_alerts(conn, today)
    assert "ещё есть?: Мёд, Оливковое масло" in r["text"] and r["telegram"] == 1
    kb = tg.keyboard(tg.due(conn)[0])
    assert kb["inline_keyboard"][0][0]["callback_data"].startswith("has:")
    assert st.send_alerts(conn, date(2026, 12, 29)) is None        # не повторяем
    # кнопки: только из привязанного чата
    pid = d.product_by_name(conn, "Мёд")["id"]
    cq = lambda chat, data: {"data": data, "message": {"chat": {"id": chat, "type": "private"}}}  # noqa: E731
    assert tg.handle_callback(conn, cq(123, f"out:{pid}")) is None
    assert "есть" in tg.handle_callback(conn, cq(9, f"has:{pid}"))
    assert st.staples(conn, today)[0]["state"] == "ok"             # «Есть» — отсчёт заново
    oil = d.product_by_name(conn, "Оливковое масло")["id"]
    assert "закончилось" in tg.handle_callback(conn, cq(9, f"out:{oil}"))
    a = st.alerts(conn, date(2026, 12, 29))
    assert names(a["out"]) == ["Оливковое масло"]
    n.mark_read(conn, "denis")


def test_marked_out_without_history_goes_to_shopping(conn):
    setup(conn)
    st.mark_out(conn, "Яйца")                      # «испортились» — было дома, хоть и не вносили
    assert "Яйца" in names(d.shopping_list(conn, 7, date(2026, 12, 28))["items"])
    d.create_product(conn, "Сыр", "г", "Сыры")
    assert "Сыр" not in names(d.shopping_list(conn, 7, date(2026, 12, 28))["items"])
