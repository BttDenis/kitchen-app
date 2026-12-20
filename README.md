# Kitchen app

Своё приложение для кухни: запасы продуктов, меню, КБЖУ на двоих (у каждого свои цели), чеки из почты (REWE, Netto).

Сделано: **этап 1** (каркас, схема БД, деплой, HTTPS) и **этап 2** (MCP-сервер для Claude/Codex, логика
остатков, импорт старого планера). Дальше: веб-интерфейс и разбор чеков.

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
- Инструменты (16): get_stock, search_products, add_purchase, adjust_stock, list_recipes, get_recipe,
  upsert_recipe, get_plan, set_plan, mark_cooked, undo_event, get_shopping_list, get_nutrition, add_intake,
  add_insight, recent_events. Транспорт — streamable HTTP, stateless, JSON-ответы.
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
5. Смена пароля: `ssh -t root@46.101.183.73 kitchen-set-password` (скрипт `deploy/kitchen-set-password.sh` → `/usr/local/sbin/kitchen-set-password`).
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
