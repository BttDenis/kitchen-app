#!/bin/bash
# Токен Telegram-бота уведомлений кухни (из @BotFather). Запуск с компьютера:
#   ssh -t root@46.101.183.73 kitchen-set-telegram-token
# Токен вводится скрыто, проверяется через getMe и хранится только в /etc/kitchen/telegram.env (600, root).
set -euo pipefail
ENV=/etc/kitchen/telegram.env
[ -t 0 ] || { echo "Нужен терминал: ssh -t root@46.101.183.73 kitchen-set-telegram-token" >&2; exit 2; }
read -rsp "Токен бота от @BotFather (ввод не отображается): " T; echo
[[ "$T" =~ ^[0-9]{5,}:[A-Za-z0-9_-]{30,}$ ]] || { echo "Не похоже на токен бота, ничего не изменено." >&2; exit 1; }
NAME=$(printf '%s' "$T" | python3 -c '
import json, sys, urllib.request
t = sys.stdin.read().strip()
try:
    r = json.load(urllib.request.urlopen("https://api.telegram.org/bot%s/getMe" % t, timeout=15))
    print(r["result"]["username"] if r.get("ok") else "")
except Exception:
    print("")') || true
[ -n "$NAME" ] || { echo "Telegram не принял токен, ничего не изменено." >&2; exit 1; }
umask 077
install -d -m 755 /etc/kitchen
tmp=$(mktemp "$ENV.XXXX")
printf 'KITCHEN_TELEGRAM_TOKEN=%s\n' "$T" > "$tmp"
unset T
chmod 600 "$tmp"; mv "$tmp" "$ENV"
if ! systemctl cat kitchen-telegram.service >/dev/null 2>&1; then
  echo "Готово: токен бота @$NAME сохранён. Бот запустится после ближайшего обновления приложения."
  exit 0
fi
systemctl enable --quiet kitchen-telegram.service
systemctl restart kitchen-telegram.service
sleep 3
if systemctl is-active --quiet kitchen-telegram.service; then
  echo "Готово: бот @$NAME подключён. В приложении: 🔔 → «Подключить Telegram»."
else
  echo "Токен сохранён, но сервис не запустился: journalctl -u kitchen-telegram -n 20" >&2; exit 1
fi
