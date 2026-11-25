#!/bin/bash
# Заливает текущую версию бота на сервер и перезапускает его.
# Запуск на Mac из папки проекта:  ./deploy.sh
set -e
SERVER="root@45.80.229.64"
DIR="/opt/ndflex"

echo "→ Копирую файлы на сервер..."
# Данные с сервера (заявки, клиенты, роли, журнал) не перезаписываем
rsync -av \
  --exclude ".venv" --exclude "__pycache__" --exclude ".git" --exclude ".DS_Store" \
  --exclude "tickets.json" --exclude "clients.json" --exclude "roles.json" --exclude "log.jsonl" \
  ./ "$SERVER:$DIR/"

echo "→ Ставлю библиотеки и перезапускаю бота..."
ssh "$SERVER" "cd $DIR && .venv/bin/pip install -q -r requirements.txt && systemctl restart ndflex && sleep 2 && systemctl --no-pager status ndflex | head -5"
echo "✅ Готово"
