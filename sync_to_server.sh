#!/bin/bash
# Копирует свежую базу prices.db на сервер (запускать с Мака после сбора).
# Данные сервера берутся из config_local.py (не публикуется).

HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE" || exit 1

SERVER_USER=$(python3 -c "from config_local import SERVER_USER; print(SERVER_USER)" 2>/dev/null)
SERVER_HOST=$(python3 -c "from config_local import SERVER_HOST; print(SERVER_HOST)" 2>/dev/null)
SERVER_PATH=$(python3 -c "from config_local import SERVER_PATH; print(SERVER_PATH)" 2>/dev/null)
if [ -z "$SERVER_HOST" ]; then
  echo " Нет config_local.py — скопируйте config_local.example.py и впишите данные сервера."
  exit 1
fi

echo "Отправляю базы брендов на сервер..."
ok=1
for f in prices.db prices_hellmanns.db prices_heinz.db prices_maggi.db; do
    [ -f "$f" ] || continue
    if rsync -az "$f" "${SERVER_USER}@${SERVER_HOST}:${SERVER_PATH}/$f"; then
        echo "  $f - ok"
    else
        echo "  $f - ОШИБКА"; ok=0
    fi
done
[ "$ok" = 1 ] && echo "Базы обновлены на сервере" \
             || echo "Часть баз не отправилась (проверьте SSH-доступ и config_local.py)"
