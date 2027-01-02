"""MCP-сервер кухни (официальный SDK `mcp`, streamable HTTP, stateless, JSON-ответы).

Доступ: секретный сегмент пути /mcp/<TOKEN>/ (для коннекторов Claude) или заголовок
Authorization: Bearer <TOKEN> на /mcp (для Codex и др.). Токен — переменная окружения KITCHEN_MCP_TOKEN.
"""
from __future__ import annotations

import hmac
import os
from datetime import date
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from . import cocktails, consumption, db, dogs, domain, holidays, notifications, staples, telegram

INSTRUCTIONS = (
    "Кухня Дениса: запасы продуктов, рецепты, план меню, список покупок, КБЖУ двух человек. "
    "Остатки считаются из событий (покупка, готовка, ревизия, корректировка, выброс); любое событие можно отменить "
    "через undo_event. confidence: exact — точно, approx — примерно, check — надо проверить глазами. "
    "Продукты в режиме presence (специи, масла, соусы) не списываются при готовке. Даты — YYYY-MM-DD. "
    "Составляя меню, сначала вызови suggest_from_stock и строй блюда в первую очередь из того, что есть дома "
    "(скоро испортится → заморожено → остальное); рецепты могут включать и продукты, которых нет — они уйдут в покупки. "
    "Если дома есть хлеб — предлагай завтраки с хлебом (тосты, бутерброды, гренки, сэндвичи). "
    "Ингредиент-часть продукта (сок/цедра лайма) — это сам продукт (Лайм); лимонный сок в бутылке — отдельный продукт. "
    "Хозтовары — не еда: только запасы и покупки. "
    "Корм собак (get_dog_food) списывается сам каждый вечер по норме: не списывай его вручную и не спрашивай о кормлениях; "
    "вноси только покупки (add_purchase) и сверку остатка (adjust_stock qty). "
    "Рецепты составляй под технику из списка kitchen_equipment (get_settings, есть и в suggest_from_stock). "
    "times_cooked/last_cooked у рецептов — сколько раз и когда последний раз готовили. "
    "Очередь (get_queue) — блюда в порядке, в котором их хотят готовить, без дат; это не план. "
    "Если в get_settings stock_deduction=false, mark_cooked не списывает остатки (только статус и КБЖУ): списание "
    "на паузе до фото-ревизии, не списывай продукты вручную. Включай set_stock_deduction только по просьбе хозяев. "
    "Праздничное меню (Новый год и т.п.) — list_events/get_event: блюда по разделам, статус утверждено/обсуждаем, "
    "подготовка по дням. Рецепты добавлять (upsert_recipe, add_event_dish) только после одобрения Дениса. "
    "Блюда праздника не идут в покупки и не списываются — это не план; не ставь их ещё и в план. "
    "list_events — праздники; recent_events/undo_event — журнал запасов, это другое. "
    "Коктейли (list_cocktails, cocktail_availability) — из напитков в запасах; в покупки и списание не идут. "
    "Коктейли обновляй сам, без согласования: появился новый напиток — добавь коктейли с ним (upsert_cocktail); "
    "напиток закончился — добавь замены из того, что есть, и скажи, что изменилось. "
    "Рецепты блюд — только после подробного обсуждения и одобрения Дениса."
)

mcp = MCPServer(name="kitchen", instructions=INSTRUCTIONS, version="0.2.0")


def _run(fn, *args, **kwargs) -> Any:
    try:
        with db.transaction() as conn:
            res = fn(conn, *args, **kwargs)
        # список оборачиваем в объект: иначе SDK разбивает его на много текстовых блоков
        return {"items": res, "count": len(res)} if isinstance(res, list) else res
    except domain.NotFound as e:
        return {"error": str(e)}
    except ValueError as e:
        return {"error": str(e)}


def _today() -> str:
    return date.today().isoformat()


@mcp.tool()
def get_stock(category: str | None = None) -> Any:
    """Текущие запасы. Закончившиеся (0) не показываются — недостающее для плана смотри в get_shopping_list.
    spoils_soon/spoils_on — скоро испортится (у хлеба срок считается сам); non_food — хозтовары.
    category — фильтр по категории (часть названия, напр. «Молочка»).
    Поля: qty/unit, conf (exact|approx|check), presence (есть/нет, не считается), spoils_soon, expires;
    frozen (all|part) и frozen_qty — сколько лежит в морозилке, defrost — как размораживать;
    minor — второстепенный (в приложении спрятан под «Ещё» в своей категории)."""
    return _run(domain.get_stock, category)


@mcp.tool()
def get_targets(person: str | None = None) -> Any:
    """Дневные цели КБЖУ (kcal, p — белки г, f — жиры г, c — углеводы г, fiber — клетчатка г); без person — у всех."""
    return _run(domain.get_targets, person)


@mcp.tool()
def set_targets(person: str, kcal: float | None = None, p: float | None = None, f: float | None = None,
                c: float | None = None, fiber: float | None = None) -> Any:
    """Поменять дневные цели КБЖУ человека («Денис» или «Лана»); не переданные поля не меняются."""
    return _run(domain.set_targets, person, kcal=kcal, p=p, f=f, c=c, fiber=fiber)


@mcp.tool()
def set_product_minor(product: str, minor: bool = True) -> Any:
    """Пометить продукт второстепенным (minor=true: желатин, красители, разрыхлитель, редкие специи — в «Дома»
    прячется под «▸ Ещё N» своей категории) или вернуть в основные (minor=false). На покупки и план не влияет."""
    return _run(domain.set_product_minor, product, minor)


@mcp.tool()
def search_products(q: str) -> Any:
    """Поиск продукта по названию или алиасу (часть слова). Возвращает остаток и единицу."""
    return _run(domain.search_products, q)


@mcp.tool()
def add_purchase(store: str, date: str, lines: list[dict], receipt_id: str | None = None) -> Any:
    """Записать покупку. lines: [{"name": "Яйца", "qty": 10, "unit": "шт", "category"?: "Молочка"}, ...];
    qty может быть "150–200". Неизвестные продукты создаются автоматически с confidence=check, категория
    угадывается по названию (или берётся из line.category). Покупки в «Заморозка и полуфабрикаты» сразу
    считаются замороженными. store: rewe|netto|kaufland|...
    receipt_id — номер/ID чека (из письма или с фото): если чек уже внесён, вернётся already=true и ничего
    не добавится. Передавай всегда, когда номер известен."""
    return _run(domain.add_purchase, store, date or _today(), lines, created_by="mcp", receipt_id=receipt_id)


@mcp.tool()
def add_found_stock(name: str, qty: float | None = None, unit: str | None = None, category: str | None = None,
                    confidence: str = "approx", note: str | None = None) -> Any:
    """Ревизия без покупки: продукт оказался дома (подарили, нашёлся в шкафу, виден на фото).
    Неизвестный продукт создаётся; qty прибавляется к остатку; confidence по умолчанию approx."""
    return _run(domain.add_found_stock, name, qty, unit, category, confidence, note, created_by="mcp")


@mcp.tool()
def adjust_stock(product: str, qty: float | None = None, delta: float | None = None, unit: str | None = None,
                 reason: str | None = None, kind: str = "adjust", confidence: str | None = None) -> Any:
    """Поправить остаток: qty — сколько есть сейчас ИЛИ delta — изменение (+/−).
    kind: adjust (по умолчанию) | waste (выбросили/испортилось) | photo_audit (ревизия по фото).
    confidence: exact | approx | check — насколько точен остаток (по умолчанию при qty — exact; на глаз по фото —
    approx)."""
    return _run(domain.adjust_stock, product, qty=qty, delta=delta, unit=unit, reason=reason, kind=kind,
                created_by="mcp", confidence=confidence)


@mcp.tool()
def log_consumption(item_type: str, item: str, persons: Any = "оба", amount: float | None = None,
                    unit: str | None = None, date: str | None = None, nutrition: dict | None = None,
                    extras: list[str] | None = None) -> Any:
    """Съели / выпили. item_type: recipe (item — название или id) | cocktail | holiday_dish (id блюда праздника) |
    product (продукт из запасов) | food (незнакомая еда, напр. по фото — только КБЖУ, без списания).
    persons: "Денис" | "Лана" | "оба" | {"Денис": 2, "Лана": 1} (доли). amount: порции / бокалы / г, мл, шт продукта.
    nutrition: {kcal, p, f, c, fiber} на всё количество — обязательно для food, для остального переопределяет расчёт.
    extras (для коктейля): необязательные добавки, которые использовали, — только они списываются.
    Списание из запасов — только если settings.stock_deduction=true; в минус не уходит (не хватило → «проверить»).
    Отмена: undo_event(event_id) возвращает и запасы, и КБЖУ."""
    return _run(consumption.log_consumption, item_type, item, persons, amount, unit, date or _today(), nutrition,
                extras, created_by="mcp")


@mcp.tool()
def set_never_buy(product: str, value: bool = True) -> Any:
    """«Не покупать» (вода из-под крана и т. п.): продукт не попадает в «Покупки» и в «нет дома»."""
    return _run(domain.set_never_buy, product, value)


@mcp.tool()
def add_notification(title: str, text: str | None = None, kind: str | None = None, link: str | None = None,
                     dedupe_key: str | None = None) -> Any:
    """Уведомление в колокольчик приложения (видят оба, «прочитано» у каждого своё). kind: info | receipt |
    stock | plan | spoil …; link — вкладка: home | plan | book | shop | bar | fest | nutr | dogs.
    dedupe_key — если уведомление с таким ключом уже есть, новое не создаётся (duplicate=true),
    напр. "receipt:REWE-123" или "spoil:2026-12-28:молоко"."""
    return _run(notifications.add_notification, title, text, kind, link, dedupe_key, created_by="mcp")


@mcp.tool()
def list_aliases(product: str) -> Any:
    """Алиасы продукта (другие названия, по которым он находится: из чеков, рецептов)."""
    return _run(domain.list_aliases, product)


@mcp.tool()
def remove_alias(product: str, alias: str) -> Any:
    """Убрать ошибочный алиас у продукта. Остатки не меняются."""
    return _run(domain.remove_alias, product, alias)


@mcp.tool()
def add_alias(product: str, alias: str) -> Any:
    """Добавить продукту алиас (другое название). Если алиас у другого продукта — сначала remove_alias там."""
    return _run(domain.add_product_alias, product, alias)


@mcp.tool()
def rename_product(product: str, new_name: str, keep_alias: bool = False) -> Any:
    """Переименовать продукт (остатки, рецепты, история сохраняются — они по id).
    keep_alias — оставить старое название алиасом, чтобы чеки и рецепты со старым именем находили его."""
    return _run(domain.rename_product, product, new_name, keep_alias)


@mcp.tool()
def set_product_staple(product: str, staple: bool = True, lasts_days: int | None = None) -> Any:
    """Базовый продукт (мёд, масло, соль, чай, яйца…) — расходуется без рецептов. Закончившийся или
    «заканчивается» сам попадает в «Покупки»; lasts_days — «хватает примерно на N дней» (потом вопрос «Ещё есть?»)."""
    return _run(staples.set_staple, product, staple, lasts_days)


@mcp.tool()
def mark_out(product: str) -> Any:
    """Закончилось: остаток 0 (точно). В «Покупки» сам попадает только базовый (staple); небазовый
    (колбаса, радлер…) — нет: если его нужно купить, add_shopping_item. Отмена — undo_event(event_id)."""
    return _run(staples.mark_out, product, created_by="mcp")


@mcp.tool()
def mark_low(product: str, low: bool = True) -> Any:
    """Заканчивается (ещё есть, но пора купить). В «Покупки» сам попадает только базовый; небазовый — через
    add_shopping_item. Покупка снимает отметку."""
    return _run(staples.mark_low, product, low)


@mcp.tool()
def list_staples() -> Any:
    """Базовые продукты: остаток, state (ok | low | out | check — пора спросить «Ещё есть?»), хватает на N дней,
    с какого дня считается (since) и когда спросить (check_on)."""
    return _run(staples.staples)


@mcp.tool()
def get_dog_food() -> Any:
    """Кормление собак: сколько осталось сухого корма (dry, г) и брусков паштета (wet, шт), расход в день, на сколько
    дней хватит (days_left; days_min–days_max с учётом разброса порций). known=false — остаток ещё не вносили."""
    return _run(dogs.status)


@mcp.tool()
def set_dog_feeding(dry_g: dict[str, float] | None = None, spread_g: float | None = None,
                    meals_per_day: int | None = None, wet_per_meal: float | None = None,
                    notify: bool | None = None, warn_days: int | None = None) -> Any:
    """Нормы кормления: dry_g — граммы сухого на одно кормление по собакам ({"Эльза": 170}), spread_g — разброс ± на собаку,
    wet_per_meal — брусков паштета на всех за кормление. notify — присылать «корм заканчивается», когда осталось
    на warn_days дней или меньше; включай только по просьбе хозяев. Меняются только переданные поля."""
    return _run(dogs.set_feeding, dry_g, spread_g, meals_per_day, wet_per_meal, notify, warn_days)


@mcp.tool()
def set_dog_food(product: str, kind: str | None) -> Any:
    """Отметить продукт кормом собак: dry — сухой (единица г), wet — брусок паштета (единица шт), null — снять отметку.
    Нужен для корма другой марки; несколько кормов одного вида складываются."""
    return _run(dogs.set_dog_food, product, kind)


@mcp.tool()
def telegram_status() -> Any:
    """Telegram-бот уведомлений: имя бота, кто из denis/lana привязан (без chat_id), сколько в очереди и с ошибкой.
    Привязка — только самим человеком в приложении: 🔔 → «Подключить Telegram»."""
    return _run(telegram.status)


@mcp.tool()
def list_notifications(user: str = "denis", unread_only: bool = False, limit: int = 50) -> Any:
    """Уведомления для denis или lana (можно «Денис»/«Лана»): unread — сколько непрочитанных, items — новые сверху."""
    return _run(notifications.list_notifications, user, unread_only, limit)


@mcp.tool()
def freeze_product(name: str, qty: float | None = None, defrost_mode: str | None = None) -> Any:
    """Положить продукт (или его часть qty в единице продукта) в морозилку. Без qty — замораживается всё.
    defrost_mode (необязательно): fridge — размораживать накануне в холодильнике, room — за 1–2 ч при комнатной,
    none — использовать сразу из морозилки. По умолчанию зависит от категории (мясо/рыба — fridge, выпечка — room,
    овощи/ягоды/полуфабрикаты — none)."""
    def fn(conn):
        if defrost_mode:
            domain.set_defrost_mode(conn, name, defrost_mode)
        return domain.set_frozen(conn, name, qty, True, created_by="mcp")
    return _run(fn)


@mcp.tool()
def set_defrost(name: str, mode: str, days: int | None = None, buy_frozen: bool | None = None) -> Any:
    """Как размораживать продукт: mode — fridge | room | none; days — за сколько дней до блюда переложить в
    холодильник (1–4, по умолчанию 1; крупная птица — 2); buy_frozen=true — покупки сразу считаются замороженными."""
    return _run(domain.set_defrost_mode, name, mode, days, buy_frozen)


@mcp.tool()
def defrost_product(name: str, qty: float | None = None) -> Any:
    """Достать продукт (или его часть qty) из морозилки — он снова считается незамороженным."""
    return _run(domain.set_frozen, name, qty, False, created_by="mcp")


@mcp.tool()
def list_categories() -> Any:
    """Категории продуктов по порядку: название, иконка, сколько продуктов в наличии."""
    return _run(domain.list_categories)


@mcp.tool()
def add_category(name: str, icon: str | None = None, after: str | None = None) -> Any:
    """Добавить категорию продуктов. icon — эмодзи; after — после какой категории показывать."""
    return _run(domain.add_category, name, icon, after)


@mcp.tool()
def set_product_category(product: str, category: str) -> Any:
    """Перенести продукт в другую категорию (название категории — как в list_categories).
    Перенос в «Заморозка и полуфабрикаты» сразу кладёт остаток в морозилку."""
    return _run(domain.set_product_category, product, category)


@mcp.tool()
def suggest_from_stock(days: int = 7) -> Any:
    """Что есть дома для составления меню на days дней, по приоритету: use_first (скоро испортится),
    frozen, other; basics — специи/масла/соусы. Вызывай перед тем, как предлагать меню."""
    return _run(domain.suggest_from_stock, days)


@mcp.tool()
def get_spoiling(days: int = 2) -> Any:
    """Что испортится в ближайшие days дней: хлеб по сроку после покупки и отмеченное «скоро испортится»."""
    return _run(domain.get_spoiling, days)


@mcp.tool()
def set_shelf_days(product: str, days: int) -> Any:
    """Срок годности продукта после покупки, в днях (для хлеба по умолчанию 3, тосты/тортильи 7)."""
    return _run(domain.set_shelf_days, product, days)


@mcp.tool()
def merge_products(product: str, into: str) -> Any:
    """Слить дубль product в продукт into (события, рецепты и покупки переходят; имя станет алиасом).
    Если into нет — product просто переименуется."""
    return _run(domain.merge_products, product, into)


@mcp.tool()
def get_settings() -> Any:
    """Настройки кухни. stock_deduction — списываются ли остатки при готовке. kitchen_equipment — техника, которая есть дома: рецепты составляй под неё."""
    return _run(domain.get_settings)


@mcp.tool()
def set_stock_deduction(enabled: bool) -> Any:
    """Включить или выключить списание остатков при mark_cooked и «Приготовили». Статус блюда и КБЖУ пишутся
    всегда. Уже приготовленные блюда задним числом не списываются. Меняй только по просьбе хозяев."""
    return _run(domain.set_stock_deduction, enabled)


@mcp.tool()
def set_kitchen_equipment(items: list[str]) -> Any:
    """Заменить список кухонной техники целиком (сначала возьми текущий из get_settings)."""
    return _run(domain.set_kitchen_equipment, items)


@mcp.tool()
def list_recipes() -> Any:
    """Все рецепты: id, название, тип, время, порции, ккал на порцию, times_cooked и last_cooked (сколько раз
    и когда последний раз готовили)."""
    return _run(domain.list_recipes)


@mcp.tool()
def get_recipe(name: str) -> Any:
    """Рецепт целиком: ингредиенты (main/sauce/side), шаги, КБЖУ на порцию. name — название или его часть."""
    return _run(domain.get_recipe, name)


@mcp.tool()
def upsert_recipe(name: str, portions: float = 2, ingredients: list[dict] | None = None,
                  steps: list[str] | None = None, nutrition: dict | None = None,
                  type: str | None = None, time: str | None = None) -> Any:
    """Создать или заменить рецепт. ingredients: [{"name", "qty", "unit", "section": "main|sauce|side",
    "optional": false}]; qty может быть текстом ("1–2", "по вкусу"). nutrition — на ОДНУ порцию:
    {"kcal", "p", "f", "c", "fiber"}. type: Основное|Суп|Десерт|...
    possible_duplicates в ответе — новые продукты, похожие на уже существующие: если это то же самое,
    склей через merge_products(новый, существующий); если нет — оставь."""
    return _run(domain.upsert_recipe, name, portions, ingredients, steps, nutrition, type, time)


@mcp.tool()
def get_plan(from_date: str, to_date: str) -> Any:
    """План меню за период (включительно): дата, блюдо, порции, статус planned|cooked|skipped, заметки/флаги.
    defrost — что заранее достать из морозилки к этому блюду (продукт, сколько, как размораживать; take_out — в какой день достать):
    напоминай о нём накануне."""
    return _run(domain.get_plan, from_date, to_date)


@mcp.tool()
def rename_recipe(recipe_id: int, new_name: str) -> Any:
    """Переименовать рецепт (id тот же — план, очередь и праздничное меню остаются на нём)."""
    return _run(domain.rename_recipe, recipe_id, new_name)


@mcp.tool()
def set_plan(date: str, recipe: str, servings: float | None = None, meal: str | None = None) -> Any:
    """Поставить блюдо в план на дату (или поменять порции, если уже стоит). servings по умолчанию — порции рецепта."""
    return _run(domain.set_plan, date, recipe, servings, meal)


@mcp.tool()
def remove_from_plan(plan_id: int) -> Any:
    """Убрать блюдо из плана (plan_id из get_plan). Приготовленное нельзя — сначала undo_event."""
    return _run(domain.remove_plan, plan_id)


@mcp.tool()
def list_events() -> Any:
    """Праздники (Новый год и т.п.): id, название, дата, гостей, сколько блюд. Это не журнал запасов."""
    return _run(holidays.list_holidays)


@mcp.tool()
def get_event(event: str) -> Any:
    """Праздничное меню целиком (event — id или название): разделы Закуски/Горячее/Салаты/Гарниры/Десерты/Напитки,
    в каждом блюда (dish_id, рецепт с ингредиентами и шагами, status approved|discuss, note, prep — подготовка
    по дням); prep — общий план подготовки по дням; per_person — КБЖУ на человека (по порции каждого блюда)."""
    return _run(holidays.get_holiday, event)


@mcp.tool()
def create_event(name: str, date: str, guests: float = 2, note: str | None = None) -> Any:
    """Создать праздник: название, дата (YYYY-MM-DD), число гостей."""
    return _run(holidays.create_holiday, name, date, guests, note)


@mcp.tool()
def update_event(event: str, name: str | None = None, date: str | None = None, guests: float | None = None,
                 note: str | None = None) -> Any:
    """Поменять название, дату, число гостей или заметку праздника (не переданное не меняется)."""
    return _run(holidays.update_holiday, event, name, date, guests, note)


@mcp.tool()
def add_event_dish(event: str, recipe_id: int, section: str, note: str | None = None, status: str = "discuss",
                   prep: list | None = None, position: int | None = None) -> Any:
    """Добавить рецепт (id из list_recipes) в меню праздника. section: Закуски|Горячее|Салаты|Гарниры|Десерты|Напитки;
    status: approved (утверждено) | discuss (обсуждаем); prep — подготовка по дням: ["29.12 утром — курицу в
    холодильник", ...] или [{"day": "2026-12-29", "text": "..."}]. В покупки и план не попадает.
    Только для рецептов, которые Денис одобрил."""
    return _run(holidays.add_holiday_dish, event, recipe_id, section, note, status, prep, position)


@mcp.tool()
def update_event_dish(dish_id: int, section: str | None = None, note: str | None = None, status: str | None = None,
                      prep: list | None = None, position: int | None = None) -> Any:
    """Изменить блюдо праздника (dish_id из get_event): раздел, заметку (""  — убрать), статус, подготовку
    (заменяет весь список; [] — убрать), место в разделе (с 1). Не переданное не меняется."""
    return _run(holidays.update_holiday_dish, dish_id, section, note, status, prep, position)


@mcp.tool()
def remove_event_dish(dish_id: int) -> Any:
    """Убрать блюдо из меню праздника. Рецепт остаётся в «Меню»."""
    return _run(holidays.remove_holiday_dish, dish_id)


@mcp.tool()
def list_cocktails(ingredient: str | list[str] | None = None, can_make_only: bool = False,
                   group: str | None = None) -> Any:
    """Коктейли с доступностью по запасам: group (Лёгкие со льдом | Покрепче со льдом | Горячие | Без алкоголя),
    status ok|low|missing и status_text («✅ можно сделать», «⚠ заканчивается: X» — меньше чем на 2 порции,
    «❌ нет: X»), approx — остатки примерные, ингредиенты с остатком и сколько порций хватит, bases — основы.
    Фильтры: ingredient — одно или список, нужны ВСЕ («текила», «lillet», «малин», основа «Виски»; регистр и ё не
    важны, алиасы продуктов учитываются); can_make_only — только то, что можно сделать сейчас; group."""
    return _run(cocktails.list_cocktails, ingredient, can_make_only, group)


@mcp.tool()
def get_cocktail(cocktail: str) -> Any:
    """Коктейль целиком (id или название): ингредиенты с остатками, шаги, украшение, заметка."""
    return _run(cocktails.get_cocktail, cocktail)


@mcp.tool()
def upsert_cocktail(name: str, group: str, ingredients: list[dict], steps: list[str] | None = None,
                    garnish: str | None = None, servings: float = 1, note: str | None = None,
                    ice: bool | None = None) -> Any:
    """Добавить или заменить коктейль (по названию). ingredients: [{"name": "Вермут Martini Bianco", "qty": 50,
    "unit": "мл", "optional"?: true}] — название как у продукта в запасах (search_products); неизвестный продукт
    создаётся пустым (new_products). ice — со льдом (по умолчанию да, кроме «Горячие»).
    Добавляй сам, без согласования (это только коктейли, не рецепты блюд)."""
    return _run(cocktails.upsert_cocktail, name, group, ingredients, steps, garnish, servings, note, ice)


@mcp.tool()
def remove_cocktail(cocktail: str) -> Any:
    """Удалить коктейль (id или название). Возвращает его целиком — можно вернуть через upsert_cocktail."""
    return _run(cocktails.remove_cocktail, cocktail)


@mcp.tool()
def cocktail_availability() -> Any:
    """Сводка по бару: что можно сделать сейчас, какие напитки заканчиваются (running_low) или закончились (out)
    и в каких коктейлях они нужны. Используй, чтобы предложить замену или новый коктейль."""
    return _run(cocktails.cocktail_availability)


@mcp.tool()
def get_queue() -> Any:
    """Очередь блюд по порядку, без дат: item_id, position, recipe_id, recipe."""
    return _run(domain.get_queue)


@mcp.tool()
def add_to_queue(recipe_id: int, position: int | None = None) -> Any:
    """Добавить рецепт (id из list_recipes) в конец очереди или на место position (с 1)."""
    return _run(domain.add_to_queue, recipe_id, position)


@mcp.tool()
def remove_from_queue(item_id: int) -> Any:
    """Убрать позицию из очереди (item_id из get_queue). Рецепт и план не меняются."""
    return _run(domain.remove_from_queue, item_id)


@mcp.tool()
def move_in_queue(item_id: int, position: int) -> Any:
    """Переставить позицию очереди на место position (с 1)."""
    return _run(domain.move_in_queue, item_id, position)


@mcp.tool()
def queue_to_plan(item_id: int, date: str, servings: float | None = None, meal: str | None = None) -> Any:
    """Поставить блюдо из очереди в план на дату (YYYY-MM-DD); из очереди оно уходит."""
    return _run(domain.queue_to_plan, item_id, date, servings, meal)


@mcp.tool()
def mark_cooked(date: str, recipe: str, servings: float | None = None, split: dict | None = None) -> Any:
    """Отметить, что блюдо приготовлено: списывает ингредиенты из запасов (не ниже 0, presence не трогает;
    сначала незамороженную часть, потом из морозилки)
    и записывает КБЖУ в питание каждому человеку (по умолчанию порции делятся поровну;
    split = {"Денис": 1.5, "Лана": 0.5} — кто сколько порций съел). Что не удалось списать — в not_deducted,
    такие продукты помечаются check. Отмена (и списания, и записи питания) — undo_event(event_id)."""
    return _run(domain.cook_by_date, date, recipe, servings, created_by="mcp", split=split)


@mcp.tool()
def undo_event(event_id: int) -> Any:
    """Отменить событие (покупку, готовку, корректировку): остатки пересчитываются, план возвращается в planned."""
    return _run(domain.undo_event, event_id)


@mcp.tool()
def get_shopping_list(days: int = 7) -> Any:
    """Список покупок ровно как во вкладке «Покупки»: ингредиенты плана на ближайшие days дней минус запасы,
    базовые «закончилось/заканчивается» (note, for пустой) + разовые пункты (extra, с id). todo — сколько пунктов.
    Отмеченное «куплено» в список не входит (pending_bought — что спрятано до чека)."""
    return _run(domain.shopping_view, days)


@mcp.tool()
def add_shopping_item(name: str, qty: str | None = None, unit: str | None = None, note: str | None = None) -> Any:
    """Разовый пункт в «Покупки» (не нужен для плана и не базовый): «Свечи», «Мандарины 2–3 шт» и т.п."""
    return _run(domain.add_shopping_item, name, qty, unit, note, "mcp")


@mcp.tool()
def mark_bought(name: str) -> Any:
    """«Куплено» — то же, что галочка в приложении: пункт сразу уходит из «Покупок». Разовый удаляется;
    базовый ждёт чек (вернётся, если снова «закончилось/заканчивается»); для блюда — до чека/ревизии, максимум
    3 дня. Запасы НЕ меняет (их обновляет add_purchase из чека). Вернуть — undo_bought(undo)."""
    return _run(domain.mark_bought, name)


@mcp.tool()
def undo_bought(undo: dict) -> Any:
    """Вернуть пункт в «Покупки» после ошибочного mark_bought (передай его поле undo)."""
    return _run(domain.undo_bought, undo)


@mcp.tool()
def remove_shopping_item(item: str) -> Any:
    """Убрать разовый пункт из «Покупок» (id из get_shopping_list.extra или название)."""
    return _run(domain.remove_shopping_item, item)


@mcp.tool()
def get_nutrition(person: str, from_date: str, to_date: str) -> Any:
    """КБЖУ человека по дням за период и его цели. person: «Денис» или «Лана» (имя из people)."""
    return _run(domain.get_nutrition, person, from_date, to_date)


@mcp.tool()
def add_intake(person: str, date: str, what: str, kcal: float | None = None, protein: float | None = None,
               fat: float | None = None, carbs: float | None = None, fiber: float | None = None) -> Any:
    """Записать, что человек съел: блюдо/продукт и КБЖУ этой порции."""
    return _run(domain.add_intake, person, date, what, kcal, protein, fat, carbs, fiber)


@mcp.tool()
def add_insight(text: str, kind: str | None = None) -> Any:
    """Сохранить наблюдение/вывод (например, «шпинат часто портится — брать меньше»). kind: waste|nutrition|shopping|..."""
    return _run(domain.add_insight, text, kind)


@mcp.tool()
def recent_events(limit: int = 20) -> Any:
    """Последние события с их строками [продукт, изменение, единица]; id нужен для undo_event."""
    return _run(domain.recent_events, limit)


# ---------------------------------------------------------------- HTTP-приложение и авторизация

mcp_http_app = mcp.streamable_http_app(
    streamable_http_path="/",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["46-101-183-73.sslip.io", "127.0.0.1:*", "localhost:*", "testserver"],
        validate_origin=False,
    ),
)


def _token() -> str:
    return os.environ.get("KITCHEN_MCP_TOKEN", "")


async def _deny(send, status=404):
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json")]})
    await send({"type": "http.response.body", "body": b'{"error":"not found"}'})


async def mcp_gateway(scope, receive, send):
    """ASGI для путей /mcp...: проверяет токен, отрезает префикс и передаёт в MCP-приложение."""
    token = _token()
    path: str = scope["path"]
    rest = path[len("/mcp"):]
    ok = False
    if token and len(token) >= 32:
        seg = rest.lstrip("/").split("/", 1)
        if seg and hmac.compare_digest(seg[0].encode(), token.encode()):
            ok = True
            rest = "/" + (seg[1] if len(seg) > 1 else "")
        else:
            auth = dict(scope.get("headers") or []).get(b"authorization", b"").decode()
            if auth.startswith("Bearer ") and hmac.compare_digest(auth[7:].strip().encode(), token.encode()):
                ok = True
    if not ok:
        await _deny(send)
        return
    sub = dict(scope)
    sub["path"] = rest or "/"
    sub["raw_path"] = sub["path"].encode()
    sub["root_path"] = ""
    await mcp_http_app(sub, receive, send)
