"""Коктейли: сверка с запасами, сортировка, «заканчивается»; в покупки и списание не идут."""
from datetime import date

import pytest

from app import cocktails as ck, domain as d


@pytest.fixture
def bar(conn):
    for name, unit, cat in (("Вермут Martini Bianco", "мл", None), ("Аперитив Lillet Rosé", "мл", None),
                            ("Pepsi Zero вишня 1,25 л", "шт", None), ("Лимончелло", "г", None),
                            ("Минеральная вода Borjomi", "шт", None), ("Мёд", "шт", "Сладкое"),
                            ("Базилик", "г", "Овощи и зелень"), ("Соль", "г", "Специи и приправы"), ("Молоко", "мл", "Молочка")):
        d.create_product(conn, name, unit, cat or "Напитки и жидкости")
    d.add_purchase(conn, "netto", "2026-12-27", [
        {"name": "Вермут Martini Bianco", "qty": 500, "unit": "мл"}, {"name": "Аперитив Lillet Rosé", "qty": 90, "unit": "мл"},
        {"name": "Pepsi Zero вишня 1,25 л", "qty": 1, "unit": "шт"}, {"name": "Лимончелло", "qty": 450, "unit": "г"},
        {"name": "Минеральная вода Borjomi", "qty": 1, "unit": "шт"}, {"name": "Мёд", "qty": 1, "unit": "шт"}])
    return conn


def ml(name, q, **kw):
    return {"name": name, "qty": q, "unit": "мл", **kw}


def test_availability_states_and_sorting(bar):
    ck.upsert_cocktail(bar, "Персиковый", "Лёгкие со льдом", [ml("Аперитив Lillet Rosé", 50), ml("Вермут Martini Bianco", 20)])
    ck.upsert_cocktail(bar, "Белый сад", "лёгкие", [ml("Вермут Martini Bianco", 50), ml("Минеральная вода Borjomi", 100),
                                                     {"name": "Базилик", "qty": 1, "unit": "листик"}])
    ck.upsert_cocktail(bar, "Вишнёвый", "Лёгкие со льдом", [ml("Вермут Martini Bianco", 50), ml("Pepsi Zero вишня 1,25 л", 120),
                                                            {"name": "Соль", "qty": "щепотка", "optional": True}])
    ck.upsert_cocktail(bar, "Лимонный", "Без алкоголя", [ml("Лимончелло", 50), ml("Молоко", 50)])
    r = ck.upsert_cocktail(bar, "Горячий", "Горячие", [{"name": "Мёд", "qty": 1, "unit": "ч. л."}, ml("Ром Bacardi", 30)])
    assert r["new_products"] == ["Ром Bacardi"] and r["ice"] is False
    items = {c["name"]: c for c in ck.list_cocktails(bar)}
    assert items["Вишнёвый"]["status"] == "ok"                       # 1,25 л из названия; соль по желанию
    assert items["Вишнёвый"]["ingredients"][1]["portions"] == 10
    assert items["Персиковый"]["status_text"] == "⚠ заканчивается: Аперитив Lillet Rosé"   # 90 мл < 2 × 50
    assert items["Белый сад"]["status_text"] == "❌ нет: Базилик"
    assert items["Лимонный"]["status_text"] == "❌ нет: Молоко"      # лимончелло в г = мл
    assert items["Горячий"]["missing"] == ["Ром Bacardi"]           # мёд «ложка» vs «шт» — только есть/нет
    assert [c["name"] for c in ck.list_cocktails(bar)][:3] == ["Вишнёвый", "Персиковый", "Белый сад"]
    s = ck.cocktail_availability(bar)
    assert s["can_make"] == ["Вишнёвый"] and [b["product"] for b in s["running_low"]] == ["Аперитив Lillet Rosé"]
    assert {b["product"] for b in s["out"]} == {"Базилик", "Молоко", "Ром Bacardi"}
    # не влияет на покупки и запасы
    assert d.shopping_list(bar, 14, date(2026, 12, 27))["items"] == []


def test_update_remove_restore_and_merge(bar):
    c = ck.upsert_cocktail(bar, "Мятный", "Покрепче со льдом", [ml("Вермут Martini Bianco", 50)], ["Смешать"], "мята")
    ck.upsert_cocktail(bar, "Мятный бьянко", "Покрепче", [ml("Вермут Martini Bianco", 60)], cocktail_id=c["id"])
    assert ck.get_cocktail(bar, c["id"])["name"] == "Мятный бьянко"
    with pytest.raises(ValueError):
        ck.upsert_cocktail(bar, "x", "Супы", [ml("Вермут Martini Bianco", 1)])
    r = ck.remove_cocktail(bar, "Мятный бьянко")
    with pytest.raises(d.NotFound):
        ck.get_cocktail(bar, c["id"])
    back = ck.upsert_cocktail(bar, **{k: v for k, v in r["cocktail"].items()})
    assert back["ingredients"][0]["qty"] == "60"
    d.create_product(bar, "Martini", "мл", "Напитки и жидкости")
    ck.upsert_cocktail(bar, "Дубль", "Без алкоголя", [ml("Martini", 10)])
    d.merge_products(bar, "Martini", "Вермут Martini Bianco")
    assert ck.get_cocktail(bar, "Дубль")["ingredients"][0]["product"] == "Вермут Martini Bianco"


def test_filter_by_ingredient_and_can_make(conn):
    from app import cocktails as ck, domain as d
    d.create_product(conn, "Текила Don Diego Silver", "мл", "Алкоголь")
    d.create_product(conn, "Сироп малиновый", "мл", "Напитки и жидкости")
    d.create_product(conn, "Аперитив Lillet Blanc", "мл", "Алкоголь")
    d.add_alias(conn, d.product_by_name(conn, "Аперитив Lillet Blanc")["id"], "Лилле белый")
    d.add_purchase(conn, "x", "2026-12-28", [{"name": "Текила Don Diego Silver", "qty": 700, "unit": "мл"},
                                             {"name": "Сироп малиновый", "qty": 500, "unit": "мл"}])
    ck.upsert_cocktail(conn, "Маргарита малиновая", "Покрепче со льдом",
                       [{"name": "Текила Don Diego Silver", "qty": 40, "unit": "мл"}, {"name": "Сироп малиновый", "qty": 15, "unit": "мл"}])
    ck.upsert_cocktail(conn, "Белый шпритц", "Лёгкие со льдом", [{"name": "Аперитив Lillet Blanc", "qty": 50, "unit": "мл"}])
    names = lambda **k: [c["name"] for c in ck.list_cocktails(conn, **k)]  # noqa: E731
    assert names(ingredient="ТЕКИЛА") == ["Маргарита малиновая"]
    assert names(ingredient=["Текила", "малин"]) == ["Маргарита малиновая"]
    assert names(ingredient=["Текила", "Lillet"]) == []
    assert names(ingredient="лилле") == ["Белый шпритц"]            # по алиасу
    assert names(can_make_only=True) == ["Маргарита малиновая"]
    c = ck.list_cocktails(conn, search=True)
    assert {"Текила", "Сироп"} <= set(next(x for x in c if x["name"] == "Маргарита малиновая")["bases"])
    assert "lillet" in next(x for x in c if x["name"] == "Белый шпритц")["search"]
