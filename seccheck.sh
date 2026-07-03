#!/bin/bash
# --------------------------------------------------------------
# Быстрый чек компрометации сервера. ТОЛЬКО ЧИТАЕТ, ничего не меняет.
# Запуск на сервере:  bash /root/seccheck.sh
# Идея: глазами пробежать вывод — нет ли чужого/незнакомого.
# --------------------------------------------------------------
line(){ echo; echo "======== $1 ========"; }

line "ВРЕМЯ · АПТАЙМ · НАГРУЗКА (load > числа ядер = перегруз)"
uptime; echo "ядер: $(nproc)"

line "ПОСЛЕДНИЕ ВХОДЫ (нет ли чужих IP?)"
last -n 12

line "НЕУДАЧНЫЕ SSH-ПОПЫТКИ за 7 дней (топ атакующих IP)"
journalctl -u sshd --since "7 days ago" 2>/dev/null \
  | grep -iE "failed|invalid user" \
  | grep -oE "from [0-9a-f.:]+" | awk '{print $2}' \
  | sort | uniq -c | sort -rn | head

line "ПОЛЬЗОВАТЕЛИ С UID 0 (должен быть ТОЛЬКО root)"
awk -F: '$3==0{print $1}' /etc/passwd

line "ПОЛЬЗОВАТЕЛИ С ОБОЛОЧКОЙ (нет ли лишних?)"
grep -E "/(bash|sh|zsh)$" /etc/passwd

line "SSH-КЛЮЧИ — чьи ключи пускают на сервер (комментарий ключа)"
for f in /root/.ssh/authorized_keys /home/*/.ssh/authorized_keys; do
  [ -f "$f" ] && echo "--- $f : $(grep -c . "$f") ключ(а) ---" && awk '{print $NF}' "$f"
done

line "СЛУШАЮЩИЕ ПОРТЫ (ждём: 22 ssh, 80 nginx, 443 vpn, 8000 gunicorn, 8443 https)"
ss -tlnp

line "ТОП ПРОЦЕССОВ ПО CPU (внезапный 100% = возможен майнер)"
ps aux --sort=-%cpu | head -6

line "ИСХОДЯЩИЕ СОЕДИНЕНИЯ established (куда сервер сам стучится)"
ss -tnp state established 2>/dev/null | head -15

line "CRON задачи (нет ли чужих автозапусков?)"
crontab -l 2>/dev/null | grep -v '^#'
echo "--- /etc/cron.d /etc/cron.daily ---"; ls -1 /etc/cron.d/ /etc/cron.daily/ 2>/dev/null

line "НЕДАВНО ИЗМЕНЁННЫЕ ФАЙЛЫ в /opt/knorr и /tmp за 24ч (вебшелл?)"
find /opt/knorr /tmp -type f -mtime -1 2>/dev/null | head -20

line "FAIL2BAN — кого забанили"
fail2ban-client status sshd 2>/dev/null | grep -iE "banned"

line "ДИСК"
df -h /
echo; echo " Чек завершён. Если всё знакомо — сервер чист."
