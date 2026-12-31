# Kitchen app

Своё приложение для кухни: запасы продуктов, меню, КБЖУ на двоих (у каждого свои цели), чеки из почты (REWE, Netto).

Сделано: **этап 1** (каркас, схема БД, деплой, HTTPS), **этап 2** (MCP-сервер для Claude/Codex, логика
остатков, импорт старого планера), **этап 3** (веб-приложение/PWA). Дальше — этап 4: чеки из почты через
Gmail-коннектор Claude и ежедневную задачу Claude, которая пишет покупки через MCP.

## Веб-приложение

https://46-101-183-73.sslip.io/ (basic auth). Статика без сборки: `app/static/` (index.html, app.css, app.js,
manifest, sw.js, иконки — `scripts/make_icons.py`). REST — `app/api.py` поверх `domain.py`.

- **Дома** — запасы по категориям: поиск, ＋/−, «⋯» → точное количество, «закончилось», «выбросили»,
  «скоро испортится»; метки «проверить» и сроки; добавить продукт.
- **План** — по дням, сегодня выделено; «Приготовили» (списание + запись КБЖУ каждому, порции правятся,
  отмена из тоста), «Пропустили», «Перенести», «Убрать»; добавить блюдо из рецептов.
- **Меню** — рецепты: ингредиенты (основное, соус, к подаче), шаги, КБЖУ на порцию, «В план».
- **Покупки** — план на 3/7/14 дней минус запасы + добавленное вручную; галочки хранятся на сервере.
- **Питание** — по человеку: день (КБЖУ + клетчатка против целей), список съеденного, добавить/удалить,
  сводка за месяц; имя и цели редактируются.
- **Заморозка**: ❄️ в строке продукта — заморозить/разморозить всё; в «⋯» — сколько из остатка в морозилке
  и как размораживать (накануне в холодильник / за 1–2 ч при комнатной / сразу из морозилки; по умолчанию по
  категории). В плане — «❄️ Разморозить» у блюда, напоминание «На завтра: достать из морозилки» накануне и
  шаг «Разморозка» перед рецептом. Готовка списывает сначала незамороженное, потом из морозилки.
- **Категории** — в таблице `categories` (название, иконка, порядок); добавить — MCP `add_category` или
  `POST /api/categories`. Новые продукты получают категорию по правилам `CATEGORY_RULES` в `domain.py`;
  «Прочее» разносится `scripts/recategorize.py` (`--all` — ещё и в новые категории + слияние частей/дублей:
  «Сок лайма» → «Лайм», «Яйцо» → «Яйца»). Всё, что попадает в «Заморозка и полуфабрикаты», сразу
  считается замороженным. В «Дома» продукты с нулём видны только если нужны для запланированного блюда.
  Хлеб получает срок «годен до» = покупка + shelf_days (3 дня, тосты/тортильи 7). Хозтовары — не еда.
- PWA: manifest + service worker (кэширует только статику, `/api` никогда). Тема — по системе.
  На телефоне вкладки внизу.

## Что где работает

- Сервер: DigitalOcean `46.101.183.73` (подробности и расписание картинга — [docs/server.md](docs/server.md)).
- Адрес: **https://46-101-183-73.sslip.io** (пароль basic auth — у Дениса, в git его нет).
- Цепочка: интернет → Caddy (:443, сертификат Let's Encrypt, basic auth) → uvicorn/FastAPI на `127.0.0.1:8100`
  (`kitchen.service`, пользователь `kitchen`, лимит памяти 200 MB) → SQLite `/home/kitchen/data/kitchen.db`.
- Бэкап: каждый день в 13:15 (`kitchen-backup.timer`), `sqlite3 .backup` → `/home/kitchen/backups`, хранятся 14 последних.
  Перед стартом ждёт, пока закончится скан картинга (`deploy/wait-karting.sh`).
- Остатки продуктов считаются из событий (покупка, готовка, фото-ревизия, корректировка, выброс):
  `events` + `event_lines`; таблица `stock` — кэш с пометками «точно/примерно/проверить» и «скоро испортится».

## MCP (Claude, Codex)

- Адрес для коннектора Claude: `https://46-101-183-73.sslip.io/mcp/<TOKEN>/` (токен в пути — коннекторы
  Claude не умеют свои заголовки). Для Codex можно `https://46-101-183-73.sslip.io/mcp` с
  `Authorization: Bearer <TOKEN>`.
- Токен лежит только на сервере в `/etc/kitchen/kitchen.env` (`KITCHEN_MCP_TOKEN`, chmod 600). В логах Caddy
  путь с токеном заменяется на `/mcp/REDACTED`, access-лог uvicorn выключен. Без токена `/mcp` отвечает 404.
- `/mcp` не закрыт basic auth (защищён токеном), всё остальное — под basic auth.
- Инструменты (71, add_shopping_item/remove_shopping_item/mark_bought/undo_bought, get_dog_food/set_dog_feeding/set_dog_food, list_aliases/add_alias/remove_alias/rename_product, set_product_staple/mark_out/mark_low/list_staples, telegram_status, log_consumption, set_never_buy, add_notification/list_notifications, add_found_stock, get_targets/set_targets, set_product_minor, включая list_cocktails/upsert_cocktail/cocktail_availability, list_events/get_event/add_event_dish, remove_from_plan, set_defrost, set_stock_deduction, get_queue, add_to_queue, remove_from_queue, move_in_queue, queue_to_plan, get_settings, set_kitchen_equipment, suggest_from_stock, get_spoiling, set_shelf_days, merge_products, freeze_product, defrost_product, list_categories, add_category, set_product_category): get_stock, search_products, add_purchase, adjust_stock, list_recipes, get_recipe,
  upsert_recipe, get_plan, set_plan, mark_cooked, undo_event, get_shopping_list, get_nutrition, add_intake,
  add_insight, recent_events. Транспорт — streamable HTTP, stateless, JSON-ответы.
- `products.pack_qty` — сколько единиц продукта в одной банке/пачке («1 банка» шпрот = 160 г).
- «🍸 Коктейли» (`app/cocktails.py`, таблицы `cocktails`, `cocktail_ingredients`): рецепты из напитков в запасах со сверкой ✅/⚠/❌; в покупки и списание не идут.
- «🎄 Праздник» (`app/holidays.py`, таблицы `holiday_events`, `holiday_dishes`): меню на событие по разделам, подготовка по дням, КБЖУ на человека. В покупки, запасы и план не идёт.
- Автообновление: открытая вкладка перечитывается при возврате в приложение и раз в 30 с; новая версия оболочки подхватывается сама (поднимать `?v=` и имя кэша в sw.js).
- Срок разморозки: `products.defrost_days` (по умолчанию накануне), `buy_frozen` — покупки сразу в морозилке.
- «🐶 Кормление собак» (`app/dogs.py`, отдельная вкладка; остаток и нормы правятся там или через Claude): вечерняя задача сама списывает дневную норму корма (событие
  `dogs:<дата>`), руками — только покупки и сверка остатка. Нормы и уведомления — `settings.dog_feeding`
  (`notify` выключен; включить — MCP `set_dog_feeding(notify=true)`), корм помечен `products.dog_food` (dry | wet).
- «Очередь» (таблица `recipe_queue`, блок в «Меню») — блюда по порядку без дат, с планом не связана.
- `settings.stock_deduction=false` — пауза списаний: «Приготовили» пишет статус и КБЖУ, остатки не трогает.
- Кухонная техника — `settings.kitchen_equipment`; у рецептов есть `times_cooked` / `last_cooked`.
- `mark_cooked` также записывает КБЖУ каждому человеку (поровну или `split`); `undo_event` убирает и это.
- Сменить токен: записать новый в `/etc/kitchen/kitchen.env`, `systemctl restart kitchen`, обновить коннекторы.

## Логика остатков

- Остаток = сумма строк неотменённых событий (`v_stock_from_events`), `stock` — кэш + пометки.
- `mark_cooked` списывает ингредиенты рецепта × (порции плана / порции рецепта) для продуктов count/weight,
  не уходит ниже 0; если не хватило или единицы несравнимы («1 стакан» риса при остатке в граммах) —
  продукт помечается `check`. Продукты presence (специи, масла, соусы) не списываются.
- `undo_event` отменяет любое событие и пересчитывает остатки; отменённая готовка возвращает план в planned.
- Список покупок = ингредиенты плана на N дней − остатки + `shopping_extra`; флаги «есть/купить» из старого
  планера учитываются.
- Количества из рецептов хранятся текстом (`qty_text`, «150–200», «пара горстей») и числом (`qty`, середина
  диапазона или NULL).

## Импорт старого планера

`seed/planner-export.json` → база, скрипт `scripts/import_planner.py` (повторный запуск ничего не дублирует):

```
sudo -u kitchen KITCHEN_DB=/home/kitchen/data/kitchen.db /home/kitchen/app/venv/bin/python -m scripts.import_planner
```

## Тесты

```
.venv\Scripts\pip install -r requirements.txt -r requirements-dev.txt
.venv\Scripts\python -m pytest -q
```

## Структура

```
app/            main.py — /health + маршрутизация /mcp; mcp_server.py — MCP-инструменты;
                domain.py — логика остатков/плана/покупок; units.py — количества и единицы; db.py — SQLite
scripts/        import_planner.py — импорт старого планера
seed/           planner-export.json — экспорт старого планера
tests/          pytest
migrations/     NNN_*.sql, применяются автоматически при старте
deploy/         systemd-юниты, Caddyfile, бэкап, deploy.sh
docs/server.md  сервер, что установлено, расписание картинга
```

## Деплой (обычный)

С этого компьютера в Git Bash, из папки репозитория:

```
bash deploy/deploy.sh
```

Скрипт заливает код в `/home/kitchen/app` (предыдущая версия остаётся в `/home/kitchen/app.prev`),
обновляет venv и юниты, перезапускает `kitchen.service` и проверяет `/health`.

## Первичная настройка сервера (уже сделана, для справки)

1. `useradd --create-home --shell /usr/sbin/nologin kitchen`
2. `apt install sqlite3 python3-venv` и Caddy из официального репозитория (`dl.cloudsmith.io/public/caddy/stable`).
3. `bash deploy/deploy.sh`
4. Пароль: `caddy hash-password` → `/etc/caddy/kitchen.env` (chmod 600, см. `deploy/kitchen.env.example`),
   `deploy/caddy-kitchen.conf` → `/etc/systemd/system/caddy.service.d/kitchen.conf`,
   `deploy/Caddyfile` → `/etc/caddy/Caddyfile`, `systemctl daemon-reload && systemctl restart caddy`.
5. Логины denis и lana: хеши в `/etc/caddy/kitchen-users.caddy` (root:caddy 640, импортируется в `basic_auth`). Смена пароля: `ssh -t root@46.101.183.73 kitchen-set-password lana` (или `denis`; скрипт `deploy/kitchen-set-password.sh` → `/usr/local/sbin/kitchen-set-password`). Caddy передаёт логин приложению в `X-Kitchen-User` («Питание» открывается на этом человеке).
6. ufw: `allow 22/tcp` **первым**, затем `80/tcp`, `443/tcp`, `ufw enable`.

## Правила для периодических задач

Картинг сканирует 09:00–23:40 (:00 — до ~10 мин, :20/:40 — ~2 мин). Любая наша задача по расписанию
ставится в окна между сканами и в начале вызывает `deploy/wait-karting.sh`.

## Локальный запуск

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\uvicorn app.main:app --port 8100
```
