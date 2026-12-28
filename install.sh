#!/bin/bash
# Run: sudo bash install.sh
set -e
cd "$(dirname "$0")"
mkdir -p /opt/apkbot/jobs /var/lib/telegram-bot-api
if [ ! -f /opt/apkbot/.env ]; then
  printf 'BOT_TOKEN=\nOWNER_ID=\nTELEGRAM_API_ID=\nTELEGRAM_API_HASH=\n' > /opt/apkbot/.env
  chmod 600 /opt/apkbot/.env
  echo "Isi /opt/apkbot/.env dulu, lepas tu run semula."; exit 0
fi
command -v python3 >/dev/null && command -v git >/dev/null || { apt-get update; apt-get install -y python3 git; }
command -v docker >/dev/null || { echo "Docker tak ada"; exit 1; }
cp bot.py Dockerfile /opt/apkbot/
docker build -t apk-builder /opt/apkbot
docker rm -f tg-api 2>/dev/null || true
docker run -d --name tg-api --restart unless-stopped -p 127.0.0.1:8081:8081 \
  --env-file /opt/apkbot/.env -e TELEGRAM_LOCAL=1 \
  -v /var/lib/telegram-bot-api:/var/lib/telegram-bot-api aiogram/telegram-bot-api:latest
cat > /etc/systemd/system/apkbot.service <<'UNIT'
[Unit]
After=docker.service
Requires=docker.service
[Service]
EnvironmentFile=/opt/apkbot/.env
ExecStart=/usr/bin/python3 -u /opt/apkbot/bot.py
Restart=always
RestartSec=5
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable apkbot
systemctl restart apkbot
echo "Siap. Log: journalctl -u apkbot -f"
