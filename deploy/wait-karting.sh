#!/bin/bash
# Ждёт, пока не закончатся все karting-* сервисы (сканы Playwright).
# Использование: wait-karting.sh [макс_секунд=1800]
# Код выхода 0 — картинг не работает, можно стартовать; 1 — не дождались.
set -u
max=${1:-1800}
waited=0
while :; do
    busy=$(systemctl list-units --type=service --state=active,activating,deactivating \
           --no-legend --plain 'karting-*' 2>/dev/null | awk '{print $1}')
    if [ -z "$busy" ]; then
        exit 0
    fi
    if [ "$waited" -ge "$max" ]; then
        echo "karting still busy after ${max}s: $busy" >&2
        exit 1
    fi
    echo "waiting for: $busy"
    sleep 30
    waited=$((waited + 30))
done
