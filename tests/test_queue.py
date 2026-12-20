import pytest
from fastapi.testclient import TestClient

from app import domain as d
from app.main import api


@pytest.fixture
def ids(conn):
    for n in ("А", "Б", "В"):
        d.upsert_recipe(conn, n, 2, [{"name": "Рис", "qty": 100, "unit": "г"}])
    conn.commit()
    return [r["id"] for r in d.list_recipes(conn)]


def names(q):
    return "".join(x["recipe"] for x in q)


def test_order_move_remove(conn, ids):
    for i in ids[:2]:
        d.add_to_queue(conn, i)
    q = d.add_to_queue(conn, ids[2], 1)
    assert names(q) == "ВАБ" and [x["position"] for x in q] == [1, 2, 3]
    assert names(d.move_in_queue(conn, q[0]["item_id"], 3)) == "АБВ"
    assert names(d.move_in_queue(conn, q[0]["item_id"], 2)) == "АВБ"
    assert names(d.remove_from_queue(conn, q[0]["item_id"])) == "АБ"
    with pytest.raises(ValueError):
        d.add_to_queue(conn, ids[0])
    with pytest.raises(d.NotFound):
        d.add_to_queue(conn, 999)
    with pytest.raises(d.NotFound):
        d.move_in_queue(conn, 999, 1)


def test_queue_to_plan(conn, ids):
    for i in ids:
        q = d.add_to_queue(conn, i)
    assert d.get_plan(conn, "2026-01-01", "2027-12-31") == []       # очередь не трогает план
    with pytest.raises(ValueError):
        d.queue_to_plan(conn, q[0]["item_id"], "завтра")
    assert names(d.get_queue(conn)) == "АБВ"
    assert d.queue_to_plan(conn, q[0]["item_id"], "2026-12-28")["recipe"] == "А"
    assert names(d.get_queue(conn)) == "БВ"
    assert len(d.get_plan(conn, "2026-12-28", "2026-12-28")) == 1


def test_queue_api(conn, ids):
    c = TestClient(api)
    for i in ids:
        assert c.post("/api/queue", json={"recipe_id": i}).status_code == 200
    q = c.get("/api/queue").json()
    assert c.post("/api/queue", json={"recipe_id": ids[0]}).status_code == 400
    assert names(c.post(f"/api/queue/{q[2]['item_id']}/move", json={"position": 1}).json()) == "ВАБ"
    assert c.post(f"/api/queue/{q[2]['item_id']}/plan", json={"date": "2026-12-28"}).status_code == 200
    assert names(c.delete(f"/api/queue/{q[0]['item_id']}").json()) == "Б"
    assert c.delete("/api/queue").json() == {"removed": 1}
    assert c.get("/api/queue").json() == []
