# Развёртывание сайта Кнорр на сервере

**Схема:** Мак собирает цены и шлёт `prices.db` на сервер. Сервер крутит сайт 24/7,
коллеги заходят по ссылке. Парсинг остаётся на Маке (домашний IP + реальный Chrome).

Команды для сервера — под Ubuntu/Debian. `SERVER_IP` замените на адрес вашего сервера.

---

## 1. На сервере: установить и запустить сайт

Зайдите по SSH: `ssh root@SERVER_IP`

```bash
# Пакеты
sudo apt update && sudo apt install -y python3 python3-venv python3-pip rsync

# Папка сайта
sudo mkdir -p /opt/knorr && sudo chown $USER /opt/knorr
```

Скопируйте файлы сайта **с Мака** (выполнять НА МАКЕ, в новом окне терминала):
```bash
cd /Users/egor
scp app.py db.py requirements_server.txt root@SERVER_IP:/opt/knorr/
scp -r templates root@SERVER_IP:/opt/knorr/
scp prices.db root@SERVER_IP:/opt/knorr/          # первая выгрузка базы
```

Обратно на сервере — окружение и зависимости:
```bash
cd /opt/knorr
python3 -m venv venv
./venv/bin/pip install -r requirements_server.txt
```

## 2. Автозапуск (systemd) + пароль

Скопируйте `knorr-site.service` на сервер (с Мака):
```bash
scp /Users/egor/knorr-site.service root@SERVER_IP:/tmp/
```
На сервере:
```bash
sudo nano /tmp/knorr-site.service      # впишите свой KNORR_PASSWORD
sudo cp /tmp/knorr-site.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now knorr-site
sudo systemctl status knorr-site       # должно быть active (running)
```

## 3. Открыть порт

```bash
sudo ufw allow 8000/tcp     # если включён firewall
```

Готово! Сайт: **http://SERVER_IP:8000**
Логин: `knorr`, пароль: тот, что вписали в сервис.

---

## 4. На Маке: автоотправка базы после сбора

Откройте `sync_to_server.sh`, впишите `SERVER_HOST` (ваш IP) и `SERVER_USER`.
После этого `python3 update_all.py` будет сам слать свежую базу на сервер.

Проверить вручную: `bash sync_to_server.sh`

> Чтобы scp/rsync не спрашивал пароль каждый раз — настройте SSH-ключ:
> `ssh-copy-id root@SERVER_IP` (с Мака, один раз).

---

## (опционально) Домен + HTTPS

Если будет домен — поставим nginx + бесплатный сертификат Let's Encrypt,
и сайт откроется как `https://ваш-домен` без порта. Скажите — добавлю инструкцию.
