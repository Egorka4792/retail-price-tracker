#!/bin/bash
# Ежедневный сбор цен. Вызывается launchd в 9:00.
# Логи пишутся в knorr_scrape.log

HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE" || exit 1

# Путь к python3 с установленными playwright/flask.
# Если у вас другой — поправьте строку ниже (узнать: which python3).
PYTHON="/Library/Frameworks/Python.framework/Versions/3.11/bin/python3"
[ -x "$PYTHON" ] || PYTHON="$(command -v python3)"

echo "===== $(date) ====="
"$PYTHON" backup_dbs.py     # снапшот баз ДО сбора (backups/, 30 дней)
"$PYTHON" scrape_to_db.py

# Отправляем свежую базу на сервер (если настроен config_local.py)
if [ -f "$HERE/sync_to_server.sh" ] && [ -f "$HERE/config_local.py" ]; then
    echo "--- синхронизация с сервером ---"
    bash "$HERE/sync_to_server.sh"
fi
echo ""
