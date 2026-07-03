#!/bin/bash
# Залить изменения сайта на сервер и перезапустить.
# Запускать с Мака после правок app.py / db.py / templates:
#     bash deploy_site.sh

# Данные сервера берутся из config_local.py (не публикуется).
HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE" || exit 1

SERVER_USER=$(python3 -c "from config_local import SERVER_USER; print(SERVER_USER)" 2>/dev/null)
SERVER_HOST=$(python3 -c "from config_local import SERVER_HOST; print(SERVER_HOST)" 2>/dev/null)
DIR=$(python3 -c "from config_local import SERVER_PATH; print(SERVER_PATH)" 2>/dev/null)
SITE_URL=$(python3 -c "from config_local import SITE_URL; print(SITE_URL)" 2>/dev/null)
if [ -z "$SERVER_HOST" ]; then
  echo " Нет config_local.py — скопируйте config_local.example.py и впишите данные сервера."
  exit 1
fi
SERVER="${SERVER_USER}@${SERVER_HOST}"

echo "Заливаю app.py, db.py и шаблоны на сервер..."
scp app.py db.py "$SERVER:$DIR/" \
  && scp -r templates "$SERVER:$DIR/" \
  && ssh "$SERVER" "chown -R knorr:knorr $DIR && systemctl restart knorr-site && sleep 1 && systemctl is-active knorr-site" \
  && echo " Сайт обновлён: $SITE_URL" \
  || echo " Что-то пошло не так — проверьте вывод выше"
