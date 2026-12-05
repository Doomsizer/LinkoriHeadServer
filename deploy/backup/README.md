# Бэкап базы Linkori

Ежедневный дамп PostgreSQL в Яндекс.Диск через rclone.

- В облаке хранятся 5 последних копий, локально — 2.
- Дамп проверяется через `pg_restore --list` до загрузки.
- При ошибке приходит уведомление в Telegram (если заданы `TELEGRAM_BOT_TOKEN` и `ADMIN_TELEGRAM_ID` в `backend/.env`).
- Запуск — systemd-таймер каждый день в 04:00 по времени сервера (обычно UTC).

## Состав

- `backup_db.sh` — создает `pg_dump -Fc`, проверяет его, кладет в `/opt/linkori/backups/db`, загружает в `yandex:linkori-backups/db`, удаляет старые копии.
- `restore_db.sh` — восстановление из локального дампа или последней копии из облака.
- `systemd/linkori-db-backup.service` и `systemd/linkori-db-backup.timer` — расписание.

## 1. Установить rclone и настроить Яндекс.Диск

На сервере:

```bash
apt-get update
apt-get install -y rclone
rclone version
```

Авторизацию проще всего выполнить на компьютере с браузером (Windows), а готовый конфиг перенести на сервер.

На Windows:

1. Скачать rclone с https://rclone.org/downloads/ и распаковать.
2. В PowerShell из папки rclone выполнить `.\rclone.exe config`.
3. Ответы мастера:
   - `n` — новый remote;
   - имя: `yandex`;
   - тип: `yandex`;
   - `client_id` и `client_secret` — пусто (Enter);
   - advanced config: `n`;
   - авторизация в браузере: `y`.
4. Войти в Яндекс и разрешить доступ к Диску.
5. Открыть `%APPDATA%\rclone\rclone.conf` и скопировать секцию `[yandex]`.

На сервере:

```bash
mkdir -p /root/.config/rclone
nano /root/.config/rclone/rclone.conf
chmod 600 /root/.config/rclone/rclone.conf
rclone lsd yandex:
```

В `rclone.conf` должна быть секция `[yandex]` с токеном. Пароль на конфиг не ставьте, иначе таймер не сможет его прочитать.

Проверка папки (создастся при первой загрузке):

```bash
rclone lsf yandex:linkori-backups/db
```

Если OAuth в rclone не сработал, можно подключить Яндекс.Диск по WebDAV:

1. Яндекс ID → Безопасность → Пароли приложений → создать пароль для «Файлы».
2. На Windows: `.\rclone.exe config` → `n` → имя `yandex` → тип `webdav`.
3. URL: `https://webdav.yandex.ru`, vendor: `other`, user: полный логин Яндекса, password: пароль приложения.
4. Остальные вопросы — по умолчанию.

Имя remote в обоих случаях должно остаться `yandex` — на него настроен скрипт.

## 2. Первый бэкап вручную

```bash
cd /opt/linkori
chmod +x deploy/backup/*.sh
./deploy/backup/backup_db.sh
```

Ожидаемый результат: в логе размер дампа и строка `Готово: в облаке 1 копий`.

```bash
rclone lsf yandex:linkori-backups/db
ls -lh /opt/linkori/backups/db
```

Если Яндекс.Диск недоступен, дамп останется локально, а скрипт завершится с ошибкой и пришлет уведомление в Telegram.

## 3. Включить ежедневный запуск

```bash
cd /opt/linkori
systemctl link /opt/linkori/deploy/backup/systemd/linkori-db-backup.service
systemctl link /opt/linkori/deploy/backup/systemd/linkori-db-backup.timer
systemctl daemon-reload
systemctl enable --now linkori-db-backup.timer
systemctl list-timers linkori-db-backup.timer
```

Ручной запуск и логи:

```bash
systemctl start linkori-db-backup.service
journalctl -u linkori-db-backup -n 80 --no-pager
```

Время запуска задается в `deploy/backup/systemd/linkori-db-backup.timer` (`OnCalendar=*-*-* 04:00:00`). После правки:

```bash
systemctl daemon-reload
systemctl restart linkori-db-backup.timer
```

Таймер с `Persistent=true` выполнит пропущенный запуск после перезагрузки сервера.

Если systemd не используется, можно добавить cron (не вместе с таймером, иначе будет два бэкапа):

```bash
( crontab -l 2>/dev/null; echo '0 4 * * * /bin/bash /opt/linkori/deploy/backup/backup_db.sh >> /var/log/linkori-db-backup.log 2>&1' ) | crontab -
```

## 4. Восстановление

Из последнего дампа в облаке:

```bash
/opt/linkori/deploy/backup/restore_db.sh --latest
```

Из конкретного файла:

```bash
/opt/linkori/deploy/backup/restore_db.sh /opt/linkori/backups/db/linkori_db_2026-12-05_040000.dump
```

Скрипт проверяет дамп, просит ввести `RESTORE`, останавливает `django`, `celery_worker`, `celery_beat` и `bot`, пересоздает базу, восстанавливает данные и запускает сервисы. Сайт на это время недоступен.

Если восстановление упало, сервисы остаются остановленными. После разбора причины запустить:

```bash
cd /opt/linkori
docker compose start django celery_worker celery_beat bot
```

## 5. Настройки

Переменные скрипта (значения по умолчанию):

| Переменная | По умолчанию | Назначение |
| --- | --- | --- |
| `APP_DIR` | `/opt/linkori` | Каталог проекта |
| `RCLONE_REMOTE` | `yandex` | Имя remote в rclone |
| `REMOTE_DIR` | `linkori-backups/db` | Папка в облаке |
| `KEEP_COPIES` | `5` | Сколько копий хранить в облаке |
| `LOCAL_KEEP_COPIES` | `2` | Сколько копий хранить локально |
| `PG_SERVICE` | `postgres` | Имя сервиса PostgreSQL в compose |
| `NOTIFY_SUCCESS` | `0` | `1` — присылать сообщение и об успешном бэкапе |

Пример изменения лимита через systemd:

```bash
systemctl edit linkori-db-backup.service
```

```ini
[Service]
Environment=KEEP_COPIES=7
```

Скрипт не привязан к Яндекс.Диску: если позже понадобится S3 или другой rclone-remote, достаточно создать его и поменять `RCLONE_REMOTE`.

## 6. Ограничения и безопасность

- На бесплатном тарифе Яндекс.Диска доступно 5 ГБ. Пяти дампам базы Linkori этого хватает с большим запасом.
- Бэкапится только база данных. Файлы `backend/.env`, `bot.env`, `nginx/` и `rclone.conf` в дамп не входят — храните их отдельно.
- Дамп содержит персональные данные (email, `telegram_id`), поэтому доступ к Яндекс-аккаунту должен быть защищен.
- `rclone.conf` содержит токен доступа к Диску. Не коммитить и не пересылать его.
- Старые копии удаляются с `--yandex-hard-delete`, поэтому не копятся в корзине.
- Для восстановления используется PostgreSQL 16 из контейнера проекта.
- Ротация в облаке выполняется только после успешной загрузки новой копии.

## 7. Диагностика

```bash
rclone lsd yandex:                       # remote доступен
rclone lsf yandex:linkori-backups/db     # список копий
systemctl status linkori-db-backup.timer
journalctl -u linkori-db-backup -n 100 --no-pager
docker compose -f /opt/linkori/docker-compose.yml ps postgres
```

Если Яндекс отозвал доступ к приложению, повторите авторизацию rclone.
