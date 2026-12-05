#!/usr/bin/env bash
# Восстановление PostgreSQL Linkori из дампа (локального или из Яндекс.Диска).
set -Eeuo pipefail

APP_DIR="${APP_DIR:-/opt/linkori}"
ENV_FILE="${ENV_FILE:-${APP_DIR}/backend/.env}"
LOCAL_DIR="${LOCAL_DIR:-${APP_DIR}/backups/db}"
RCLONE_REMOTE="${RCLONE_REMOTE:-yandex}"
REMOTE_DIR="${REMOTE_DIR:-linkori-backups/db}"
PG_SERVICE="${PG_SERVICE:-postgres}"
DUMP_PREFIX="linkori_db"

log() {
  printf '[%s UTC] %s\n' "$(date -u '+%Y-%m-%d %H:%M:%S')" "$*"
}

die() {
  log "ERROR: $*"
  exit 1
}

read_env() {
  local key="$1" value
  value="$(sed -n "s/^${key}=//p" "$ENV_FILE" | tail -n 1 | tr -d '\r')"
  value="${value%\"}"
  value="${value#\"}"
  value="${value%\'}"
  value="${value#\'}"
  printf '%s' "$value"
}

usage() {
  cat <<'EOF'
Использование:
  restore_db.sh <файл.dump>   восстановить из локального файла
  restore_db.sh --latest      скачать последний дамп из облака и восстановить
  restore_db.sh --yes ...     без интерактивного подтверждения

Скрипт останавливает django, celery_worker, celery_beat и bot, пересоздает
базу и запускает сервисы обратно. Во время восстановления сайт недоступен.
EOF
}

ASSUME_YES=0
USE_LATEST=0
DUMP_FILE=""

while (($#)); do
  case "$1" in
    --yes | -y) ASSUME_YES=1 ;;
    --latest) USE_LATEST=1 ;;
    -h | --help)
      usage
      exit 0
      ;;
    -*)
      usage
      die "неизвестный аргумент: $1"
      ;;
    *)
      [[ -z "$DUMP_FILE" ]] || die "можно указать только один файл"
      DUMP_FILE="$1"
      ;;
  esac
  shift
done

[[ -f "$ENV_FILE" ]] || die "не найден ${ENV_FILE}"
command -v rclone >/dev/null 2>&1 || die "rclone не установлен"
command -v flock >/dev/null 2>&1 || die "flock не найден (пакет util-linux)"

POSTGRES_DB="$(read_env POSTGRES_DB)"
POSTGRES_DB="${POSTGRES_DB:-linkori}"
POSTGRES_USER="$(read_env POSTGRES_USER)"
POSTGRES_USER="${POSTGRES_USER:-linkori}"
POSTGRES_PASSWORD="$(read_env POSTGRES_PASSWORD)"

[[ "$POSTGRES_DB" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || die "недопустимое имя базы: ${POSTGRES_DB}"
[[ "$POSTGRES_USER" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || die "недопустимое имя пользователя: ${POSTGRES_USER}"

mkdir -p "$LOCAL_DIR"

exec 8>"${LOCAL_DIR}/.backup.lock"
if ! flock -n 8; then
  die "бэкап или восстановление уже выполняется"
fi

cd "$APP_DIR"

if ((USE_LATEST)); then
  [[ -z "$DUMP_FILE" ]] || die "нельзя сочетать --latest и имя файла"
  listing="$(rclone lsf "${RCLONE_REMOTE}:${REMOTE_DIR}" --files-only)" || die "не удалось получить список дампов из облака"
  latest="$(printf '%s\n' "$listing" | grep -E "^${DUMP_PREFIX}_[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{6}\.dump$" | sort -r | head -n 1)" || true
  [[ -n "$latest" ]] || die "в облаке нет дампов в ${REMOTE_DIR}"
  DUMP_FILE="${LOCAL_DIR}/${latest}"
  log "Скачиваю ${latest} из облака"
  rclone copyto "${RCLONE_REMOTE}:${REMOTE_DIR}/${latest}" "$DUMP_FILE" --no-traverse
fi

[[ -n "$DUMP_FILE" ]] || { usage; die "не указан файл дампа"; }
[[ -f "$DUMP_FILE" ]] || die "файл не найден: ${DUMP_FILE}"

log "Проверяю дамп ${DUMP_FILE}"
LIST_OUTPUT="$(docker compose exec -T "$PG_SERVICE" pg_restore --list <"$DUMP_FILE")" || die "pg_restore не смог прочитать дамп"
grep -q 'TABLE DATA' <<<"$LIST_OUTPUT" || die "в дампе нет TABLE DATA"

if ((!ASSUME_YES)); then
  echo
  log "База ${POSTGRES_DB} будет полностью пересоздана из ${DUMP_FILE}."
  read -r -p 'Введите RESTORE для продолжения: ' answer || die "восстановление отменено"
  [[ "$answer" == "RESTORE" ]] || die "восстановление отменено"
fi

log "Останавливаю приложение"
docker compose stop django celery_worker celery_beat bot

log "Пересоздаю базу ${POSTGRES_DB}"
docker compose exec -T -e PGPASSWORD="$POSTGRES_PASSWORD" "$PG_SERVICE" \
  psql -h 127.0.0.1 -U "$POSTGRES_USER" -d postgres -v ON_ERROR_STOP=1 \
  -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '${POSTGRES_DB}' AND pid <> pg_backend_pid()" \
  -c "DROP DATABASE IF EXISTS \"${POSTGRES_DB}\"" \
  -c "CREATE DATABASE \"${POSTGRES_DB}\" OWNER \"${POSTGRES_USER}\""

log "Восстанавливаю данные"
if ! docker compose exec -T -e PGPASSWORD="$POSTGRES_PASSWORD" "$PG_SERVICE" \
  pg_restore -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
  --no-owner --no-privileges --exit-on-error <"$DUMP_FILE"; then
  log "ERROR: pg_restore завершился с ошибкой. Сервисы остановлены, база может быть неполной."
  log "Проверьте дамп и повторите запуск: docker compose start django celery_worker celery_beat bot"
  exit 1
fi

log "Запускаю приложение"
docker compose start django celery_worker celery_beat bot

log "Готово. Проверьте сайт и логи: docker compose logs --tail=80 django"
