#!/bin/bash
# Пароль входа в https://46-101-183-73.sslip.io для одного человека; остальные логины не меняются.
# Запуск с компьютера: ssh -t root@46.101.183.73 kitchen-set-password lana   (или denis)
# Пароль вводится скрыто дважды; на сервере хранится только bcrypt-хеш в /etc/caddy/kitchen-users.caddy.
set -euo pipefail
USERS=/etc/caddy/kitchen-users.caddy
USER_NAME=${1:-denis}
case "$USER_NAME" in denis|lana) ;; *) echo "Логин: denis или lana" >&2; exit 2 ;; esac
[ -t 0 ] || { echo "Нужен терминал: ssh -t root@46.101.183.73 kitchen-set-password $USER_NAME" >&2; exit 2; }

read -rsp "Новый пароль для '$USER_NAME' (ввод не отображается): " P1; echo
read -rsp "Ещё раз: " P2; echo
[ "$P1" = "$P2" ] || { echo "Пароли не совпали, ничего не изменено." >&2; exit 1; }
[ ${#P1} -ge 8 ] || { echo "Пароль короче 8 символов, ничего не изменено." >&2; exit 1; }
HASH=$(printf '%s' "$P1" | caddy hash-password 2>/dev/null | tail -n1)
unset P1 P2
case "$HASH" in '$2'*) ;; *) echo "Не удалось посчитать хеш, ничего не изменено." >&2; exit 1 ;; esac

umask 027
touch "$USERS"
cp -p "$USERS" "$USERS.prev"
tmp=$(mktemp "$USERS.XXXX")
{ grep -v "^$USER_NAME " "$USERS" || true; printf '%s %s\n' "$USER_NAME" "$HASH"; } > "$tmp"
chown root:caddy "$tmp"; chmod 640 "$tmp"
mv "$tmp" "$USERS"
if caddy validate --config /etc/caddy/Caddyfile >/dev/null 2>&1 && systemctl reload caddy; then
  echo "Готово: пароль для '$USER_NAME' сохранён, другие логины не тронуты."
else
  mv "$USERS.prev" "$USERS"; systemctl reload caddy || true
  echo "Ошибка в конфигурации Caddy — вернул как было." >&2; exit 1
fi
