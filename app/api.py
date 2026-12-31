"""REST JSON для веб-приложения. Вся логика — в domain.py; здесь только тонкие обёртки."""
from __future__ import annotations

import json
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel

from . import cocktails, consumption, db, dogs, domain, holidays, notifications, staples, telegram
from .units import fmt_qty, norm_name


def no_store(response: Response):
    """Данные всегда свежие: браузер не должен отдавать старый ответ."""
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/api", dependencies=[Depends(no_store)])


def call(fn, *args, **kwargs):
    try:
        with db.transaction() as conn:
            return fn(conn, *args, **kwargs)
    except domain.NotFound as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---------------------------------------------------------------- запасы

@router.get("/categories")
def categories():
    return call(lambda conn: [[c["name"], c["icon"]] for c in domain.list_categories(conn)])


class CategoryIn(BaseModel):
    name: str
    icon: str | None = None


@router.post("/categories")
def category_add(c: CategoryIn):
    return call(domain.add_category, c.name, c.icon)


class ProductCategory(BaseModel):
    product: str
    category: str


class Shelf(BaseModel):
    product: str
    days: int


@router.post("/products/shelf")
def product_shelf(sh: Shelf):
    return call(domain.set_shelf_days, sh.product, sh.days)


@router.get("/suggest")
def suggest(days: int = 7):
    return call(domain.suggest_from_stock, days)


class ProductMinor(BaseModel):
    product: str
    minor: bool = True


@router.post("/products/minor")
def product_minor(pm: ProductMinor):
    return call(domain.set_product_minor, pm.product, pm.minor)


@router.post("/products/category")
def product_category(pc: ProductCategory):
    return call(domain.set_product_category, pc.product, pc.category)


@router.get("/stock")
def stock(include_empty: bool = False):
    return call(domain.get_stock, None, None, include_empty)


class Adjust(BaseModel):
    product: str
    qty: float | None = None
    delta: float | None = None
    kind: str = "adjust"
    reason: str | None = None


@router.post("/stock/adjust")
def stock_adjust(a: Adjust):
    return call(domain.adjust_stock, a.product, qty=a.qty, delta=a.delta, reason=a.reason, kind=a.kind,
                created_by="web")


class Spoils(BaseModel):
    product: str
    value: bool


@router.post("/stock/spoils")
def stock_spoils(s: Spoils):
    def fn(conn):
        p = domain.product_by_name(conn, s.product)
        domain.recompute_stock(conn, p["id"], spoils_soon=s.value)
        if not s.value:
            conn.execute("UPDATE stock SET expires=NULL WHERE product_id=? AND expires<=?",
                         (p["id"], (date.today() + timedelta(days=domain.SPOILS_DAYS)).isoformat()))
        return {"name": p["name"], "spoils_soon": s.value}
    return call(fn)


class Freeze(BaseModel):
    product: str
    qty: float | None = None      # None — всё
    frozen: bool = True           # False — разморозить


@router.post("/stock/freeze")
def stock_freeze(f: Freeze):
    return call(domain.set_frozen, f.product, f.qty, f.frozen, created_by="web")


class DefrostMode(BaseModel):
    product: str
    mode: str | None = None       # fridge | room | none | None (по категории)
    days: int | None = None


@router.post("/products/defrost")
def product_defrost(d: DefrostMode):
    return call(domain.set_defrost_mode, d.product, d.mode, d.days)


class NewProduct(BaseModel):
    name: str
    category: str | None = None
    qty: float | None = None
    unit: str | None = None
    expires: str | None = None


@router.post("/products")
def add_product(n: NewProduct):
    def fn(conn):
        name = n.name.strip()
        if not name:
            raise ValueError("Пустое название")
        p = domain.find_product(conn, name)
        if p is None:
            pid = domain.create_product(conn, name, n.unit, n.category)
        else:
            pid = p["id"]
            if n.category:
                conn.execute("UPDATE products SET category=? WHERE id=?", (n.category, pid))
        prod = conn.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
        if n.qty is not None:
            domain.adjust_stock(conn, prod["name"], qty=n.qty, unit=n.unit or None, reason="добавлено вручную",
                                created_by="web")
        else:
            domain.recompute_stock(conn, pid)
        if n.expires:
            domain.recompute_stock(conn, pid, expires=n.expires)
        return {"name": prod["name"], "created": p is None}
    return call(fn)


# ---------------------------------------------------------------- план

def _plan_details(conn, from_: str, to: str) -> list[dict]:
    items = domain.get_plan(conn, from_, to)
    for it in items:
        rid = conn.execute("SELECT recipe_id FROM plan WHERE id=?", (it["plan_id"],)).fetchone()[0]
        r = conn.execute("SELECT * FROM recipes WHERE id=?", (rid,)).fetchone()
        flags = {}
        if isinstance(it.get("note"), dict):
            flags = {norm_name(k): v for k, v in it["note"].get("flags", {}).items()}
            it["note"] = it["note"].get("note")
        ings = []
        for i in conn.execute(
            "SELECT ri.*, p.track_mode FROM recipe_ingredients ri JOIN products p ON p.id=ri.product_id"
            " WHERE recipe_id=? ORDER BY position", (rid,)):
            flag = flags.get(norm_name(i["name_raw"]))
            have = flag == "есть" or (flag != "купить" and domain.current_qty(conn, i["product_id"]) > 0)
            ings.append({"name": i["name_raw"], "qty": i["qty_text"], "unit": i["unit"], "section": i["section"],
                         "have": have, "buy": flag == "купить"})
        it["ingredients"] = ings
        it["type"] = r["type"]
        it["steps"] = json.loads(r["steps"] or "[]")
        it["kcal"] = r["kcal_portion"]
        it["portions"] = fmt_qty(r["servings"])
        if it["status"] == "cooked":
            it["event_id"] = domain.cooked_event_for_plan(conn, it["plan_id"])
    return items


@router.get("/plan")
def plan(from_: str | None = Query(None, alias="from"), to: str | None = None, days_back: int = 7, days_ahead: int = 30):
    t = date.today()
    f = from_ or (t - timedelta(days=days_back)).isoformat()
    e = to or (t + timedelta(days=days_ahead)).isoformat()
    return call(_plan_details, f, e)


class PlanIn(BaseModel):
    date: str
    recipe: str
    servings: float | None = None
    meal: str | None = None


@router.post("/plan")
def plan_add(p: PlanIn):
    return call(domain.set_plan, p.date, p.recipe, p.servings, p.meal or None)


class Cook(BaseModel):
    split: dict[str, float] | None = None
    servings: float | None = None


@router.post("/plan/{plan_id}/cook")
def plan_cook(plan_id: int, c: Cook | None = None):
    def fn(conn):
        if c and c.servings:
            conn.execute("UPDATE plan SET servings=? WHERE id=?", (c.servings, plan_id))
        return domain.mark_cooked(conn, plan_id, "web", split=c.split if c else None)
    return call(fn)


class Skip(BaseModel):
    skipped: bool = True


@router.post("/plan/{plan_id}/skip")
def plan_skip(plan_id: int, s: Skip | None = None):
    return call(domain.skip_plan, plan_id, s.skipped if s else True)


class Move(BaseModel):
    date: str


@router.post("/plan/{plan_id}/move")
def plan_move(plan_id: int, m: Move):
    return call(domain.move_plan, plan_id, m.date)


@router.delete("/plan/{plan_id}")
def plan_delete(plan_id: int):
    return call(domain.remove_plan, plan_id)


@router.post("/events/{event_id}/undo")
def event_undo(event_id: int):
    return call(domain.undo_event, event_id)


@router.get("/events")
def events(limit: int = 30):
    return call(domain.recent_events, limit)


# ---------------------------------------------------------------- рецепты

@router.get("/recipes")
def recipes():
    def fn(conn):
        out = []
        for r in domain.list_recipes(conn):
            out.append(domain.get_recipe(conn, r["name"]))
        return out
    return call(fn)


# ---------------------------------------------------------------- праздники (в покупки не идут)

@router.get("/holidays")
def holidays_list():
    return call(holidays.list_holidays)


class HolidayIn(BaseModel):
    name: str | None = None
    date: str | None = None
    guests: float | None = None
    note: str | None = None


@router.post("/holidays")
def holiday_create(h: HolidayIn):
    return call(holidays.create_holiday, h.name or "", h.date or "", h.guests or 2, h.note)


@router.get("/holidays/{event_id}")
def holiday_get(event_id: int):
    return call(holidays.get_holiday, event_id)


@router.put("/holidays/{event_id}")
def holiday_update(event_id: int, h: HolidayIn):
    return call(holidays.update_holiday, event_id, h.name, h.date, h.guests, h.note)


class DishIn(BaseModel):
    recipe_id: int | None = None
    section: str | None = None
    note: str | None = None
    status: str | None = None
    prep: list[str | dict] | None = None
    position: int | None = None


@router.post("/holidays/{event_id}/dishes")
def holiday_dish_add(event_id: int, d: DishIn):
    if d.recipe_id is None:
        raise HTTPException(400, "Нужен recipe_id")
    return call(holidays.add_holiday_dish, event_id, d.recipe_id, d.section, d.note, d.status, d.prep, d.position)


@router.put("/holidays/dishes/{dish_id}")
def holiday_dish_update(dish_id: int, d: DishIn):
    return call(holidays.update_holiday_dish, dish_id, d.section, d.note, d.status, d.prep, d.position)


class DishMove(BaseModel):
    delta: int


@router.post("/holidays/dishes/{dish_id}/move")
def holiday_dish_move(dish_id: int, m: DishMove):
    return call(holidays.move_holiday_dish, dish_id, m.delta)


@router.delete("/holidays/dishes/{dish_id}")
def holiday_dish_delete(dish_id: int):
    return call(holidays.remove_holiday_dish, dish_id)


# ---------------------------------------------------------------- коктейли (в покупки и списание не идут)

@router.get("/cocktails")
def cocktails_list():
    def fn(conn):
        return {"items": cocktails.list_cocktails(conn, search=True), "summary": cocktails.cocktail_availability(conn)}
    return call(fn)


class CocktailIn(BaseModel):
    id: int | None = None
    name: str = ""
    group: str = ""
    ingredients: list[dict] = []
    steps: list[str] | None = None
    garnish: str | None = None
    servings: float = 1
    note: str | None = None
    ice: bool | None = None


@router.post("/cocktails")
def cocktail_save(c: CocktailIn):
    return call(cocktails.upsert_cocktail, c.name, c.group, c.ingredients, c.steps, c.garnish, c.servings, c.note,
                c.ice, c.id)


@router.delete("/cocktails/{cocktail_id}")
def cocktail_delete(cocktail_id: int):
    return call(cocktails.remove_cocktail, cocktail_id)


@router.get("/settings")
def settings():
    return call(domain.get_settings)


# ---------------------------------------------------------------- очередь блюд

class QueueAdd(BaseModel):
    recipe_id: int
    position: int | None = None


class QueueMove(BaseModel):
    position: int


class QueuePlan(BaseModel):
    date: str
    servings: float | None = None
    meal: str | None = None


@router.get("/queue")
def queue():
    return call(domain.get_queue)


@router.post("/queue")
def queue_add(q: QueueAdd):
    return call(domain.add_to_queue, q.recipe_id, q.position)


@router.delete("/queue")
def queue_clear():
    return call(domain.clear_queue)


@router.delete("/queue/{item_id}")
def queue_remove(item_id: int):
    return call(domain.remove_from_queue, item_id)


@router.post("/queue/{item_id}/move")
def queue_move(item_id: int, q: QueueMove):
    return call(domain.move_in_queue, item_id, q.position)


@router.post("/queue/{item_id}/plan")
def queue_plan(item_id: int, q: QueuePlan):
    return call(domain.queue_to_plan, item_id, q.date, q.servings, q.meal or None)


# ---------------------------------------------------------------- покупки

@router.get("/shopping")
def shopping(days: int = 7):
    def fn(conn):
        conn.execute("DELETE FROM shopping_checks WHERE checked_at < datetime('now', '-30 days')")
        sl = domain.shopping_list(conn, days)
        checked = {r[0] for r in conn.execute("SELECT name FROM shopping_checks")}
        for it in sl["items"]:
            it["checked"] = it["name"] in checked
        sl["extra"] = [{"id": r["id"], "name": r["name"], "qty": r["qty_text"] or fmt_qty(r["qty"]),
                        "unit": r["unit"], "checked": bool(r["done"])}
                       for r in conn.execute("SELECT * FROM shopping_extra WHERE done=0 OR"
                                             " created_at > datetime('now','-7 days') ORDER BY done, id")]
        return sl
    return call(fn)


class Check(BaseModel):
    name: str
    checked: bool


@router.post("/shopping/check")
def shopping_check(c: Check):
    def fn(conn):
        if c.checked:
            conn.execute("INSERT OR REPLACE INTO shopping_checks(name) VALUES (?)", (c.name,))
        else:
            conn.execute("DELETE FROM shopping_checks WHERE name=?", (c.name,))
        return {"ok": True}
    return call(fn)


class Extra(BaseModel):
    name: str
    qty: str | None = None
    unit: str | None = None


@router.post("/shopping/extra")
def shopping_extra_add(x: Extra):
    def fn(conn):
        if not x.name.strip():
            raise ValueError("Пустое название")
        from .units import parse_qty
        p = domain.find_product(conn, x.name)
        eid = conn.execute("INSERT INTO shopping_extra(name, product_id, qty, qty_text, unit) VALUES (?,?,?,?,?)",
                           (x.name.strip(), p["id"] if p else None, parse_qty(x.qty), x.qty or None,
                            x.unit or None)).lastrowid
        return {"id": eid}
    return call(fn)


class ExtraDone(BaseModel):
    checked: bool


@router.post("/shopping/extra/{extra_id}")
def shopping_extra_done(extra_id: int, d: ExtraDone):
    def fn(conn):
        conn.execute("UPDATE shopping_extra SET done=? WHERE id=?", (int(d.checked), extra_id))
        return {"ok": True}
    return call(fn)


@router.delete("/shopping/extra/{extra_id}")
def shopping_extra_delete(extra_id: int):
    def fn(conn):
        conn.execute("DELETE FROM shopping_extra WHERE id=?", (extra_id,))
        return {"ok": True}
    return call(fn)


# ---------------------------------------------------------------- люди и питание

LOGIN_PERSON = {"denis": "Денис", "lana": "Лана"}


def _login(x_kitchen_user: str | None) -> str:
    u = (x_kitchen_user or "").strip().lower()
    return u if u in notifications.USERS else "denis"   # без Caddy (локально) — denis


@router.get("/notifications")
def notifications_list(unread_only: bool = False, x_kitchen_user: str | None = Header(None)):
    return call(notifications.list_notifications, _login(x_kitchen_user), unread_only)


class ReadIn(BaseModel):
    ids: list[int] | None = None


@router.post("/notifications/read")
def notifications_read(r: ReadIn, x_kitchen_user: str | None = Header(None)):
    return call(notifications.mark_read, _login(x_kitchen_user), r.ids)


@router.get("/whoami")
def whoami(x_kitchen_user: str | None = Header(None)):
    """Кто вошёл: логин из basic auth (заголовок ставит Caddy) → человек в «Питании»."""
    def fn(conn):
        login = (x_kitchen_user or "").strip().lower() or None
        name = LOGIN_PERSON.get(login or "")
        row = conn.execute("SELECT id, name FROM people WHERE name=?", (name,)).fetchone() if name else None
        return {"login": login, "person_id": row["id"] if row else None, "person": row["name"] if row else None}
    return call(fn)


@router.get("/people")
def people():
    def fn(conn):
        return [{"id": r["id"], "name": r["name"], "kcal": r["kcal_target"], "p": r["protein_target"],
                 "f": r["fat_target"], "c": r["carbs_target"], "fiber": r["fiber_target"]}
                for r in conn.execute("SELECT * FROM people ORDER BY id")]
    return call(fn)


class PersonIn(BaseModel):
    name: str
    kcal: float | None = None
    p: float | None = None
    f: float | None = None
    c: float | None = None
    fiber: float | None = None


@router.put("/people/{person_id}")
def person_update(person_id: int, x: PersonIn):
    def fn(conn):
        if not x.name.strip():
            raise ValueError("Пустое имя")
        n = conn.execute("UPDATE people SET name=?, kcal_target=?, protein_target=?, fat_target=?, carbs_target=?,"
                         " fiber_target=? WHERE id=?",
                         (x.name.strip(), x.kcal, x.p, x.f, x.c, x.fiber, person_id)).rowcount
        if not n:
            raise domain.NotFound("Нет такого человека")
        return {"ok": True}
    return call(fn)


@router.get("/nutrition/{person_id}")
def nutrition(person_id: int, from_: str = Query(..., alias="from"), to: str = Query(...)):
    def fn(conn):
        rows = conn.execute("SELECT * FROM intake WHERE person_id=? AND date BETWEEN ? AND ? ORDER BY date, id",
                            (person_id, from_, to)).fetchall()
        return [{"id": r["id"], "date": r["date"], "what": r["what"], "servings": fmt_qty(r["servings"]),
                 "kcal": r["kcal"], "p": r["protein"], "f": r["fat"], "c": r["carbs"], "fiber": r["fiber"],
                 "auto": r["event_id"] is not None} for r in rows]
    return call(fn)


class IntakeIn(BaseModel):
    person_id: int
    date: str
    what: str
    kcal: float | None = None
    p: float | None = None
    f: float | None = None
    c: float | None = None
    fiber: float | None = None


@router.post("/intake")
def intake_add(x: IntakeIn):
    def fn(conn):
        name = conn.execute("SELECT name FROM people WHERE id=?", (x.person_id,)).fetchone()
        if not name:
            raise domain.NotFound("Нет такого человека")
        return domain.add_intake(conn, name[0], x.date, x.what, x.kcal, x.p, x.f, x.c, x.fiber)
    return call(fn)


@router.delete("/intake/{intake_id}")
def intake_delete(intake_id: int):
    def fn(conn):
        row = conn.execute("SELECT i.event_id, e.source, e.undone_at FROM intake i LEFT JOIN events e ON e.id=i.event_id"
                           " WHERE i.id=?", (intake_id,)).fetchone()
        if row and row["source"] and row["source"].startswith("eat:") and not row["undone_at"]:
            # запись из «Съели»: отменяем целиком — КБЖУ у всех и списание из запасов
            return {"ok": True, "undone": domain.undo_event(conn, row["event_id"])}
        conn.execute("DELETE FROM intake WHERE id=?", (intake_id,))
        return {"ok": True}
    return call(fn)


class StapleIn(BaseModel):
    product: str
    staple: bool = True
    lasts_days: int | None = None


@router.post("/products/staple")
def product_staple(x: StapleIn):
    return call(staples.set_staple, x.product, x.staple, x.lasts_days)


class ProductFlag(BaseModel):
    product: str
    value: bool = True


@router.post("/products/low")
def product_low(x: ProductFlag):
    return call(staples.mark_low, x.product, x.value)


@router.post("/products/out")
def product_out(x: ProductFlag, x_kitchen_user: str | None = Header(None)):
    return call(staples.mark_out, x.product, created_by=_login(x_kitchen_user))


@router.get("/staples")
def staples_list():
    return call(staples.staples)


@router.get("/dogs")
def dogs_status():
    return call(dogs.status)


class DogNorm(BaseModel):
    dry_g: dict[str, float] | None = None
    spread_g: float | None = None
    meals_per_day: int | None = None
    wet_per_meal: float | None = None


@router.post("/dogs/norm")
def dogs_norm(x: DogNorm):
    return call(dogs.set_feeding, x.dry_g, x.spread_g, x.meals_per_day, x.wet_per_meal)


@router.get("/telegram")
def telegram_status(x_kitchen_user: str | None = Header(None)):
    return call(telegram.status, _login(x_kitchen_user))


@router.post("/telegram/link")
def telegram_link(x_kitchen_user: str | None = Header(None)):
    return call(telegram.make_link_code, _login(x_kitchen_user))


@router.delete("/telegram/link")
def telegram_unlink(x_kitchen_user: str | None = Header(None)):
    return call(telegram.unlink, _login(x_kitchen_user))


@router.get("/consume/options")
def consume_options():
    return call(consumption.options)


class ConsumeIn(BaseModel):
    item_type: str
    item: str
    persons: str | list[str] | dict[str, float] | None = None
    amount: float | None = None
    unit: str | None = None
    date: str | None = None
    nutrition: dict | None = None
    extras: list[str] | None = None


@router.post("/consume")
def consume(x: ConsumeIn, x_kitchen_user: str | None = Header(None)):
    return call(consumption.log_consumption, x.item_type, x.item, x.persons, x.amount, x.unit, x.date, x.nutrition,
                x.extras, created_by=_login(x_kitchen_user))


# для отладки фронтенда: всё одним запросом
@router.get("/summary")
def summary():
    def fn(conn):
        q = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
        return {"stock": q("SELECT COUNT(*) FROM stock WHERE qty>0"), "recipes": q("SELECT COUNT(*) FROM recipes"),
                "planned": q("SELECT COUNT(*) FROM plan WHERE status='planned' AND date>=date('now','localtime')")}
    return call(fn)

