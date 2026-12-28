from datetime import date

import pytest

from app import digest, domain as d, notifications as n, telegram as tg


def test_link_code_one_time_private_only_and_outbox(conn):
    with pytest.raises(ValueError):
        tg.make_link_code(conn, "denis")              # бот ещё не настроен
    tg.set_bot_name(conn, "kitchen_test_bot")
    link = tg.make_link_code(conn, "lana")
    code = link["url"].split("start=")[1]
    assert link["url"].startswith("https://t.me/kitchen_test_bot?start=")
    private = lambda text, cid=555: {"chat": {"id": cid, "type": "private"}, "text": text}  # noqa: E731
    assert tg.handle_message(conn, {"chat": {"id": 1, "type": "group"}, "text": f"/start {code}"}) is None
    assert tg.handle_message(conn, private("привет")) is None
    assert tg.handle_message(conn, private("/start")) == "Бот приватный."
    assert tg.handle_message(conn, private("/start wrong")) == "Бот приватный."
    assert tg.handle_message(conn, private(f"/start {code}")).startswith("Подключено: Лана")
    assert tg.handle_message(conn, private(f"/start {code}", 777)) == "Бот приватный."   # код одноразовый
    st = tg.status(conn, "lana")
    assert st["me"]["linked"] and "chat_id" not in str(st)
    r = n.add_notification(conn, "Чек внесён", "3 позиции <b>", "receipt", "home")
    assert r["telegram"] == 1
    item = tg.due(conn)[0]
    assert item["chat_id"] == 555 and "#home" in tg.render(item) and "&lt;b&gt;" in tg.render(item)
    tg.mark_failed(conn, item["id"], "HTTP 500")
    assert tg.due(conn) == []                        # повтор позже
    tg.unlink(conn, "lana")
    assert n.add_notification(conn, "Ещё")["telegram"] == 0


def test_expired_code_rejected(conn):
    tg.set_bot_name(conn, "b")
    code = tg.make_link_code(conn, "denis")["url"].split("start=")[1]
    conn.execute("UPDATE telegram_codes SET expires_at=datetime('now','-1 minute')")
    assert tg.handle_message(conn, {"chat": {"id": 5, "type": "private"}, "text": f"/start {code}"}) == "Бот приватный."


def test_digest_lines_and_dedupe(conn):
    today = date(2026, 12, 28)
    assert digest.build(conn, today) == [] and digest.send(conn, today) is None
    d.create_product(conn, "Утка", "шт", "Птица")
    d.add_purchase(conn, "k", "2026-12-27", [{"name": "Утка", "qty": 1, "unit": "шт"}])
    d.set_frozen(conn, "Утка")
    d.set_defrost_mode(conn, "Утка", "fridge", days=2)
    d.upsert_recipe(conn, "Утка с яблоками", 2, [{"name": "Утка", "qty": 1, "unit": "шт"},
                                                 {"name": "Яблоки", "qty": 3, "unit": "шт"}])
    d.upsert_recipe(conn, "Омлет", 1, [{"name": "Яйца", "qty": 2, "unit": "шт"}])
    d.set_plan(conn, "2026-12-29", "Омлет")
    d.set_plan(conn, "2026-12-30", "Утка с яблоками")
    lines = digest.build(conn, today)
    assert lines[0] == "🍽 Готовим: Омлет"
    assert lines[1] == "❄️ Из морозилки: сегодня вечером — Утка"
    assert lines[2] == "🛒 Не хватает: Яйца"
    r = digest.send(conn, today)
    assert r["title"] == "Завтра на кухне" and r["link"] == "plan" and r["kind"] == "digest"
    assert digest.send(conn, today)["duplicate"] is True
