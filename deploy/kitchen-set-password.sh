#!/bin/bash
# Смена пароля basic auth для https://46-101-183-73.sslip.io.
# Запуск с компьютера: ssh -t root@46.101.183.73 kitchen-set-password
# Пароль вводится скрыто, на сервере сохраняется только bcrypt-хеш.
set -euo pipefail
USER_NAME=${1:-denis}
echo "Новый пароль для логина '$USER_NAME' (ввод не отображается):"
HASH=$(caddy hash-password)
umask 077
tmp=$(mktemp /etc/caddy/kitchen.env.XXXX)
printf 'KITCHEN_AUTH_USER=%s\nKITCHEN_AUTH_HASH=%s\n' "$USER_NAME" "$HASH" > "$tmp"
chmod 600 "$tmp"
mv "$tmp" /etc/caddy/kitchen.env
systemctl restart caddy
sleep 2
systemctl is-active --quiet caddy && echo "Готово: пароль сменён, старый больше не работает."
