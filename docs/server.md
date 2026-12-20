# Сервер

DigitalOcean, Франкфурт. `ssh root@46.101.183.73` (по ключу). Ubuntu 24.04.4 LTS, 1 vCPU, 1 GB RAM + 2 GB swap,
диск 24 GB (занято 7.6 GB). Часовой пояс Europe/Berlin. Python 3.12.3.

Снимок на 2026-12-20 до установки kitchen: свободно/available ~613 MB RAM, swap использовано 36 MB;
слушал только 22/tcp (sshd) и локальный DNS systemd-resolved; ufw был выключен; unattended-upgrades уже включены.

## Картинг — расписание (не трогать)

| Таймер | OnCalendar | Длительность |
|---|---|---|
| `karting-scan.timer` | `*-*-* 09..22:00:00` — каждый час в :00, 09:00–22:00, RandomizedDelay 90 s | ~10 мин |
| `karting-scan-near.timer` | `*-*-* 09..23:00/20:00` — :00, :20, :40, 09:00–23:40, RandomizedDelay 60 s | ~2 мин по журналу |
| `karting-summary-daily.timer` → `karting-summary@daily.service` | `*-*-* 22:30:00`, Persistent | коротко |

Код: `/root/karting-parser`, браузер: `/root/.cache/ms-playwright`.

**Окна для наших задач (09:00–23:59):** `:12–:20`, `:32–:40`, `:52–:00` с запасом; в :10–:20 после часового скана
может ещё доживать `karting-scan`, поэтому любая наша периодическая задача сначала вызывает
`deploy/wait-karting.sh` (ждёт, пока нет активных `karting-*` юнитов). Ночью (00:00–09:00) картинга нет.

## Не трогать

- `/root/karting-parser`, `/root/.cache/ms-playwright`, таймеры/сервисы `karting-*`.
- Остановленные проекты: `/root/Stocksv2`, `/root/Stocksv2-state`, `/root/stoclsv3`, сервисы `stocksv2-live`,
  `stocksv2-telegram-bot`, `riot-forward`, `/root/disabled-cron`. Ничего не удалять. Docker не ставить.

## Что добавлено для kitchen

| Что | Где |
|---|---|
| Пользователь `kitchen` (без sudo) | `/home/kitchen` |
| Код (владелец root, только чтение для kitchen) | `/home/kitchen/app`, venv в `/home/kitchen/app/venv` |
| База SQLite | `/home/kitchen/data/kitchen.db` |
| Бэкапы (14 шт.) | `/home/kitchen/backups` |
| Сервис приложения | `kitchen.service` → 127.0.0.1:8100, MemoryMax=200M |
| Бэкап | `kitchen-backup.timer` 13:15 → `kitchen-backup.service` |
| Caddy (официальный apt-репозиторий) | `/etc/caddy/Caddyfile`, секреты в `/etc/caddy/kitchen.env`, drop-in `caddy.service.d/kitchen.conf` |
| HTTPS | https://46-101-183-73.sslip.io (Let's Encrypt, basic auth) |
| ufw | allow 22/tcp, 80/tcp, 443/tcp; остальное deny incoming |
| Пакеты | caddy, sqlite3, python3-venv |
| Секрет MCP | `/etc/kitchen/kitchen.env` (`KITCHEN_MCP_TOKEN`, chmod 600) |

## После установки (2026-12-20, 12:57)

- `kitchen.service` ~31 MB RAM (лимит 200 MB), Caddy ~17 MB; available ~600 MB, swap 34 MB.
- https://46-101-183-73.sslip.io/health → 401 без пароля, `{"status":"ok"}` с паролем; HTTP → 308 на HTTPS;
  порт 8100 снаружи закрыт.
- Таймеры картинга enabled/active, расписание не менялось.
- Пробный бэкап прошёл: `/home/kitchen/backups/kitchen-*.db.gz`.
- Исходный Caddyfile сохранён как `/etc/caddy/Caddyfile.dist`.

## Этап 2 (2026-12-20, 13:25)

- Caddy: `/mcp`, `/mcp/*` без basic auth (токен проверяет приложение), остальное под basic auth; токен в логах
  заменяется на `REDACTED`. Предыдущий Caddyfile — `/etc/caddy/Caddyfile.stage1`.
- `kitchen.service` с MCP: ~60 MB по cgroup (RSS ~80 MB), лимит 200 MB; available ~580 MB.
- Импорт планера выполнен: 79 продуктов (19 с остатками), 11 рецептов (131 строка ингредиентов), 11 записей плана
  (1 приготовлена), 1 доп. покупка, 2 человека.

## Этап 3 (2026-12-20, 13:30)

- Веб-приложение на том же `kitchen.service`; миграция 003 (intake.event_id/servings, shopping_checks).
- Память сервиса ~77 MB по cgroup (лимит 200 MB); available ~580 MB. Таймеры картинга активны.
