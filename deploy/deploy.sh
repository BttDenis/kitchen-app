#!/bin/bash
# Деплой с этого компьютера (Git Bash): копирует код на сервер, обновляет venv и юниты, перезапускает сервис.
# Использование: bash deploy/deploy.sh
# Первичная установка сервера (пользователь, caddy, ufw) описана в README — она делается один раз.
set -euo pipefail

HOST=${KITCHEN_HOST:-root@46.101.183.73}
cd "$(dirname "$0")/.."

echo "==> wait until karting is idle"
ssh "$HOST" 'bash -s' < deploy/wait-karting.sh

echo "==> upload code"
tar --exclude='__pycache__' --exclude='data' --exclude='.git' -czf - app migrations deploy scripts seed requirements.txt \
  | ssh "$HOST" 'set -e
      mkdir -p /home/kitchen/app.new
      tar -xzf - -C /home/kitchen/app.new
      if [ -d /home/kitchen/app/venv ]; then mv /home/kitchen/app/venv /home/kitchen/app.new/venv; fi
      rm -rf /home/kitchen/app.prev
      if [ -d /home/kitchen/app ]; then mv /home/kitchen/app /home/kitchen/app.prev; fi
      mv /home/kitchen/app.new /home/kitchen/app
      chown -R root:root /home/kitchen/app
      chmod -R a+rX /home/kitchen/app
      chmod 755 /home/kitchen/app/deploy/*.sh'

echo "==> venv + units"
ssh "$HOST" 'set -e
  cd /home/kitchen/app
  [ -x venv/bin/python ] || python3 -m venv venv
  venv/bin/pip install --quiet --upgrade pip
  venv/bin/pip install --quiet -r requirements.txt
  install -d -o kitchen -g kitchen -m 750 /home/kitchen/data /home/kitchen/backups
  install -m 644 deploy/kitchen.service deploy/kitchen-backup.service deploy/kitchen-backup.timer \
    deploy/kitchen-evening.service deploy/kitchen-evening.timer deploy/kitchen-telegram.service /etc/systemd/system/
  install -m 755 deploy/kitchen-set-password.sh /usr/local/sbin/kitchen-set-password
  install -m 755 deploy/kitchen-set-telegram-token.sh /usr/local/sbin/kitchen-set-telegram-token
  systemctl daemon-reload
  systemctl enable --now kitchen-backup.timer kitchen-evening.timer
  systemctl enable kitchen.service kitchen-telegram.service
  systemctl restart kitchen.service
  # бот запускается, только когда задан токен (ConditionPathExists)
  systemctl restart kitchen-telegram.service || true

  systemctl is-active kitchen.service
  curl -fsS --retry 20 --retry-connrefused --retry-delay 1 http://127.0.0.1:8100/health; echo'
