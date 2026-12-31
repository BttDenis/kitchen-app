"""REST API веб-приложения. TestClient без `with`: lifespan (MCP session manager) не запускается,
миграции делает фикстура conn."""
import json
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import api
from scripts import import_planner

SEED = Path(__file__).resolve().parent.parent / "seed" / "planner-export.json"
TODAY = date.today().isoformat()


@pytest.fixture
def c(conn):
    import_planner.run(conn, json.loads(SEED.read_text(encoding="utf-8")))
    conn.commit()
    return TestClient(api)


def test_static_and_pwa(c):
    r = c.get("/")
    assert r.status_code == 200 and "Кухня" in r.text and r.headers["cache-control"] == "no-cache"
    assert c.get("/manifest.webmanifest").json()["display"] == "standalone"
    sw = c.get("/sw.js")
    assert sw.status_code == 200 and "/api" in sw.text
    assert c.get("/static/app.js").status_code == 200
    assert c.get("/static/icons/icon-512.png").headers["content-type"] == "image/png"


def test_stock_adjust_spoils_and_undo(c):
    items = c.get("/api/stock").json()
    assert len([i for i in items if not i.get("missing")]) == 19
    assert all(i["needed_for"] for i in items if i.get("missing"))
    r = c.post("/api/stock/adjust", json={"product": "Гречка «Житница»", "delta": -100}).json()
    assert r["qty"] == 1500
    c.post(f"/api/events/{r['event_id']}/undo")
    g = next(i for i in c.get("/api/stock").json() if i["name"].startswith("Гречка"))
    assert g["qty"] == 1600
    c.post("/api/stock/spoils", json={"product": "Гречка «Житница»", "value": True})
    g = next(i for i in c.get("/api/stock").json() if i["name"].startswith("Гречка"))
    assert g["spoils_soon"] is True
    assert c.post("/api/stock/adjust", json={"product": "Нет такого", "qty": 1}).status_code == 404


def test_add_product(c):
    r = c.post("/api/products", json={"name": "Яблоки", "category": "Фрукты и ягоды", "qty": 6, "unit": "шт"})
    assert r.status_code == 200
    a = next(i for i in c.get("/api/stock").json() if i["name"] == "Яблоки")
    assert a["qty"] == 6 and a["unit"] == "шт" and a["cat"] == "Фрукты и ягоды" and a["conf"] == "exact"


def test_plan_cook_writes_intake_and_undo(c):
    c.put("/api/people/1", json={"name": "Денис", "kcal": 2200})
    p = c.post("/api/plan", json={"date": TODAY, "recipe": "Гречка с грибами"}).json()
    plan = c.get("/api/plan").json()
    item = next(x for x in plan if x["plan_id"] == p["plan_id"])
    assert item["ingredients"] and any(i["have"] for i in item["ingredients"])
    r = c.post(f"/api/plan/{p['plan_id']}/cook", json={"split": {"1": 1.5, "2": 0.5}}).json()
    assert {x["person"]: x["servings"] for x in r["intake"]} == {"Денис": 1.5, "Лана": 0.5}
    n = c.get(f"/api/nutrition/1?from={TODAY}&to={TODAY}").json()
    assert n[0]["kcal"] == 960 and n[0]["from_plan"] is True and n[0]["unit"] == "порц"     # 640 ккал × 1.5
    item = next(x for x in c.get("/api/plan").json() if x["plan_id"] == p["plan_id"])
    assert item["status"] == "cooked" and item["event_id"] == r["event_id"]
    c.post(f"/api/events/{r['event_id']}/undo")
    assert c.get(f"/api/nutrition/1?from={TODAY}&to={TODAY}").json() == []
    item = next(x for x in c.get("/api/plan").json() if x["plan_id"] == p["plan_id"])
    assert item["status"] == "planned"


def test_cook_default_split_equal(c):
    p = c.post("/api/plan", json={"date": TODAY, "recipe": "Карбонара с салатом", "servings": 2}).json()
    r = c.post(f"/api/plan/{p['plan_id']}/cook").json()
    assert [x["servings"] for x in r["intake"]] == [1, 1]


def test_plan_skip_move_delete(c):
    p = c.post("/api/plan", json={"date": TODAY, "recipe": "Мисо-суп"}).json()
    pid = p["plan_id"]
    assert c.post(f"/api/plan/{pid}/skip", json={"skipped": True}).json()["status"] == "skipped"
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    c.post(f"/api/plan/{pid}/move", json={"date": tomorrow})
    item = next(x for x in c.get("/api/plan").json() if x["plan_id"] == pid)
    assert item["date"] == tomorrow and item["status"] == "planned"
    assert c.delete(f"/api/plan/{pid}").status_code == 200
    assert not any(x["plan_id"] == pid for x in c.get("/api/plan").json())


def test_shopping_bought_and_extra(c):
    c.post("/api/plan", json={"date": TODAY, "recipe": "Карбонара с салатом"})
    sl = c.get("/api/shopping?days=7").json()
    name = next(i["name"] for i in sl["items"] if i["name"].startswith("Бекон"))
    r = c.post("/api/shopping/bought", json={"name": name}).json()
    sl = c.get("/api/shopping?days=7").json()
    assert not any(i["name"] == name for i in sl["items"]) and sl["pending_bought"][0]["name"] == name
    c.post("/api/shopping/undo", json=r["undo"])
    assert any(i["name"] == name for i in c.get("/api/shopping?days=7").json()["items"])
    x = c.post("/api/shopping/extra", json={"name": "Салфетки", "qty": "2 пачки"}).json()
    ex = next(e for e in c.get("/api/shopping").json()["extra"] if e["id"] == x["id"])
    assert ex["qty"] == "2 пачки"
    r = c.post("/api/shopping/bought", json={"name": "салфетки"}).json()
    names = lambda: [e["name"] for e in c.get("/api/shopping").json()["extra"]]  # noqa: E731
    assert r["removed"] and "Салфетки" not in names()
    c.post("/api/shopping/undo", json=r["undo"])
    assert "Салфетки" in names()


def test_people_and_manual_intake(c):
    assert c.put("/api/people/2", json={"name": "Аня", "kcal": 1800, "p": 80}).status_code == 200
    people = c.get("/api/people").json()
    assert people[1]["name"] == "Аня" and people[1]["kcal"] == 1800
    r = c.post("/api/intake", json={"person_id": 2, "date": TODAY, "what": "Яблоко", "kcal": 80}).json()
    rows = c.get(f"/api/nutrition/2?from={TODAY}&to={TODAY}").json()
    assert rows[0]["what"] == "Яблоко" and rows[0]["from_plan"] is False
    c.delete(f"/api/intake/{r['intake_id']}")
    assert c.get(f"/api/nutrition/2?from={TODAY}&to={TODAY}").json() == []


def test_recipes(c):
    rs = c.get("/api/recipes").json()
    assert len(rs) == 11
    b = next(r for r in rs if r["name"].startswith("Буррито"))
    assert (b["times_cooked"], b["last_cooked"]) == (1, "2026-12-18") and any(i["section"] == "sauce" for i in b["ingredients"])


def test_freeze_endpoints(c):
    r = c.post("/api/stock/freeze", json={"product": "Гречка «Житница»", "qty": 800}).json()
    g = next(i for i in c.get("/api/stock").json() if i["name"].startswith("Гречка"))
    assert g["frozen"] == "part" and g["frozen_qty"] == 800
    assert c.post("/api/products/defrost", json={"product": "Гречка «Житница»", "mode": "none"}).json()["defrost"] == "none"
    c.post(f"/api/events/{r['event_id']}/undo")
    g = next(i for i in c.get("/api/stock").json() if i["name"].startswith("Гречка"))
    assert "frozen" not in g
    assert c.post("/api/stock/freeze", json={"product": "Гречка «Житница»", "frozen": False}).status_code == 400
    plan = c.get("/api/plan").json()
    assert all("steps" in p for p in plan)


def test_api_not_cached_and_shell_versions_match(c):
    """API не кэшируется; версия файлов в index.html и в service worker одна и та же."""
    import re
    assert c.get("/api/queue").headers["cache-control"] == "no-store"
    assert c.get("/").headers["cache-control"] == "no-cache" == c.get("/sw.js").headers["cache-control"]
    index, sw = c.get("/").text, c.get("/sw.js").text
    ver = set(re.findall(r"\?v=(\d+)", index + sw)) | set(re.findall(r"kitchen-static-v(\d+)", sw))
    assert len(ver) == 1


def test_holidays_api(c):
    ev = c.post("/api/holidays", json={"name": "Новый год", "date": "2026-12-31", "guests": 2}).json()
    rid = c.get("/api/recipes").json()[0]["id"]
    dish = c.post(f"/api/holidays/{ev['id']}/dishes", json={"recipe_id": rid, "section": "Закуски",
                                                             "prep": ["30.12 — купить"]}).json()
    assert c.post(f"/api/holidays/{ev['id']}/dishes", json={"recipe_id": rid, "section": "Закуски"}).status_code == 400
    assert c.put(f"/api/holidays/dishes/{dish['dish_id']}", json={"status": "approved"}).json()["status"] == "утверждено"
    assert c.post(f"/api/holidays/dishes/{dish['dish_id']}/move", json={"delta": 1}).status_code == 200
    g = c.get(f"/api/holidays/{ev['id']}").json()
    assert g["sections"][0]["dishes"][0]["recipe_id"] == rid and g["prep"][0]["day"] == "2026-12-30"
    assert c.get("/api/holidays").json()[0]["dishes"] == 1
    assert c.delete(f"/api/holidays/dishes/{dish['dish_id']}").status_code == 200
    assert c.get("/api/holidays/999").status_code == 404


def test_cocktails_api(c):
    r = c.post("/api/cocktails", json={"name": "Тест", "group": "Без алкоголя",
                                       "ingredients": [{"name": "Сок", "qty": "100", "unit": "мл"}]}).json()
    assert r["status"] == "missing" and r["new_products"] == ["Сок"]
    lst = c.get("/api/cocktails").json()
    assert lst["items"][0]["name"] == "Тест" and lst["summary"]["total"] == 1
    gone = c.delete(f"/api/cocktails/{r['id']}").json()
    assert c.post("/api/cocktails", json=gone["cocktail"]).status_code == 200
    assert c.post("/api/cocktails", json={"name": "Тест", "group": "Супы", "ingredients": [{"name": "Сок"}]}).status_code == 400


def test_whoami_from_caddy_header(c):
    assert c.get("/api/whoami", headers={"X-Kitchen-User": "lana"}).json()["login"] == "lana"
    assert c.get("/api/whoami").json() == {"login": None, "person_id": None, "person": None}


def test_notifications_api_per_login(c):
    from app import db, notifications as n
    with db.transaction() as conn:
        n.add_notification(conn, "Привет", link="bar")
    assert c.get("/api/notifications", headers={"X-Kitchen-User": "lana"}).json()["unread"] == 1
    c.post("/api/notifications/read", json={}, headers={"X-Kitchen-User": "lana"})
    assert c.get("/api/notifications", headers={"X-Kitchen-User": "lana"}).json()["unread"] == 0
    assert c.get("/api/notifications", headers={"X-Kitchen-User": "denis"}).json()["unread"] == 1


def test_dog_norm_edit(c):
    r = c.post("/api/dogs/norm", json={"dry_g": {"Эльза": 180, "Луна": 120}, "spread_g": 0, "meals_per_day": 3, "wet_per_meal": 0.5})
    assert r.status_code == 200
    s = c.get("/api/dogs").json()
    assert [f["per_day"] for f in s["foods"]] == [900, 1.5] and s["notify"] is False
    assert c.post("/api/dogs/norm", json={"meals_per_day": 0}).status_code == 400
    assert c.post("/api/dogs/norm", json={"dry_g": {"Рекс": 100}}).status_code == 404
    assert c.get("/api/dogs").json()["meals_per_day"] == 3
