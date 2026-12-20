# Kitchen app

Своё приложение для кухни: запасы продуктов, меню, КБЖУ на двоих (у каждого свои цели), чеки из почты (REWE, Netto).

Сейчас — **этап 1**: каркас, схема БД, деплой на сервер, HTTPS. Веб-интерфейс, MCP-инструменты для Claude
и разбор чеков — этапы 2–4.

## Что где работает

- Сервер: DigitalOcean `46.101.183.73` (подробности и расписание картинга — [docs/server.md](docs/server.md)).
- Адрес: **https://46-101-183-73.sslip.io** (пароль basic auth — у Дениса, в git его нет).
- Цепочка: интернет → Caddy (:443, сертификат Let's Encrypt, basic auth) → uvicorn/FastAPI на `127.0.0.1:8100`
  (`kitchen.service`, пользователь `kitchen`, лимит памяти 200 MB) → SQLite `/home/kitchen/data/kitchen.db`.
- Бэкап: каждый день в 13:15 (`kitchen-backup.timer`), `sqlite3 .backup` → `/home/kitchen/backups`, хранятся 14 последних.
  Перед стартом ждёт, пока закончится скан картинга (`deploy/wait-karting.sh`).
- Остатки продуктов считаются из событий (покупка, готовка, фото-ревизия, корректировка, выброс):
  `events` + `event_lines`; таблица `stock` — кэш с пометками «точно/примерно/проверить» и «скоро испортится».

## Структура

```
app/            FastAPI (main.py — /health), db.py — SQLite и миграции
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
