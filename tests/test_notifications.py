from app import domain as d, notifications as n


def test_notifications_dedupe_and_per_user_read(conn):
    a = n.add_notification(conn, "Чек REWE внесён", "12 позиций", "receipt", "#home", "receipt:R1")
    assert a["duplicate"] is False and a["link"] == "home"
    assert n.add_notification(conn, "x", dedupe_key="receipt:R1")["duplicate"] is True
    n.add_notification(conn, "Молоко скоро испортится", kind="spoil", link="shop")
    assert n.list_notifications(conn, "denis")["unread"] == 2
    n.mark_read(conn, "Денис", [a["id"]])
    assert n.list_notifications(conn, "denis", unread_only=True)["unread"] == 1
    assert n.list_notifications(conn, "lana")["unread"] == 2     # у Ланы своё «прочитано»
    n.mark_read(conn, "lana")
    assert n.list_notifications(conn, "lana")["unread"] == 0
    import pytest
    with pytest.raises(ValueError):
        n.add_notification(conn, "y", link="nowhere")


def test_receipt_once_found_stock_and_confidence(conn):
    r = d.add_purchase(conn, "rewe", "2026-12-28", [{"name": "Молоко", "qty": 1000, "unit": "мл"}], receipt_id="R-42")
    again = d.add_purchase(conn, "rewe", "2026-12-28", [{"name": "Молоко", "qty": 1000, "unit": "мл"}], receipt_id="R-42")
    assert again["already"] is True and again["event_id"] == r["event_id"]
    assert float(d.search_products(conn, "Молоко")[0]["qty"]) == 1000
    d.undo_event(conn, r["event_id"])     # отменённый чек можно внести заново
    assert "already" not in d.add_purchase(conn, "rewe", "2026-12-28", [{"name": "Молоко", "qty": 1, "unit": "л"}], receipt_id="R-42")
    f = d.add_found_stock(conn, "Мёд гречишный", 1, "банка", "Сладкое")
    assert f["new"] and f["confidence"] == "approx"
    st = {i["name"]: i for i in d.get_stock(conn)}
    assert st["Мёд гречишный"]["conf"] == "approx"
    d.adjust_stock(conn, "Молоко", qty=500, confidence="check")
    assert {i["name"]: i for i in d.get_stock(conn)}["Молоко"]["conf"] == "check"
