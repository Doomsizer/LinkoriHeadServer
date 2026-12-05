#!/usr/bin/env bash
# Ежедневный бэкап PostgreSQL Linkori в Google Drive через rclone.
# На Drive хранятся KEEP_COPIES последних дампов, локально — LOCAL_KEEP_COPIES.
set -Eeuo pipefail

APP_DIR="${APP_DIR:-/opt/linkori}"
ENV_FILE="${ENV_FILE:-${APP_DIR}/backend/.env}"
LOCAL_DIR="${LOCAL_DIR:-${APP_DIR}/backups/db}"
RCLONE_REMOTE="${RCLONE_REMOTE:-gdrive}"
REMOTE_DIR="${REMOTE_DIR:-linkori-backups/db}"
KEEP_COPIES="${KEEP_COPIES:-5}"
LOCAL_KEEP_COPIES="${LOCAL_KEEP_COPIES:-2}"
PG_SERVICE="${PG_SERVICE:-postgres}"
MIN_DUMP_BYTES="${MIN_DUMP_BYTES:-1024}"
NOTIFY_SUCCESS="${NOTIFY_SUCCESS:-0}"
DUMP_PREFIX="linkori_db"

TELEGRAM_BOT_TOKEN=""
ADMIN_TELEGRAM_ID=""
TMP_FILE=""

log() {
  printf '[%s UTC] %s\n' "$(date -u '+%Y-%m-%d %H:%M:%S')" "$*"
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

notify_admin() {
  local text="$1"
  [[ -n "$TELEGRAM_BOT_TOKEN" && -n "$ADMIN_TELEGRAM_ID" ]] || return 0
  curl -fsS --max-time 15 \
    "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage" \
    --data-urlencode "chat_id=${ADMIN_TELEGRAM_ID}" \
    --data-urlencode "text=${text}" \
    --data-urlencode "disable_web_page_preview=true" >/dev/null || true
}

on_error() {
  local code=$?
  local line="${1:-?}"
  log "ERROR: бэкап не удался (строка ${line}, код ${code})"
  if [[ -n "$TMP_FILE" && -f "$TMP_FILE" ]]; then
    rm -f -- "$TMP_FILE"
  fi
  notify_admin "❌ Linkori: бэкап БД не удался $(date -u '+%d.%m.%Y %H:%M UTC'). Подробности: journalctl -u linkori-db-backup -n 50"
  exit "$code"
}
trap 'on_error $LINENO' ERR

[[ -f "$ENV_FILE" ]] || { log "ERROR: не найден ${ENV_FILE}"; exit 1; }
command -v rclone >/dev/null 2>&1 || { log "ERROR: rclone не установлен"; exit 1; }
command -v flock >/dev/null 2>&1 || { log "ERROR: flock не найден (пакет util-linux)"; exit 1; }

POSTGRES_DB="$(read_env POSTGRES_DB)"
POSTGRES_DB="${POSTGRES_DB:-linkori}"
POSTGRES_USER="$(read_env POSTGRES_USER)"
POSTGRES_USER="${POSTGRES_USER:-linkori}"
POSTGRES_PASSWORD="$(read_env POSTGRES_PASSWORD)"
TELEGRAM_BOT_TOKEN="$(read_env TELEGRAM_BOT_TOKEN)"
ADMIN_TELEGRAM_ID="$(read_env ADMIN_TELEGRAM_ID)"

mkdir -p "$LOCAL_DIR"

exec 9>"${LOCAL_DIR}/.backup.lock"
if ! flock -n 9; then
  log "Бэкап уже выполняется, выходим"
  exit 0
fi

cd "$APP_DIR"

if ! rclone lsd "${RCLONE_REMOTE}:" >/dev/null 2>&1; then
  log "ERROR: remote ${RCLONE_REMOTE}: недоступен. Проверьте rclone config и сеть"
  exit 1
fi

DUMP_NAME="${DUMP_PREFIX}_$(date -u '+%Y-%m-%d_%H%M%S').dump"
DUMP_PATH="${LOCAL_DIR}/${DUMP_NAME}"
TMP_FILE="${LOCAL_DIR}/.${DUMP_NAME}.part"

log "Создаю дамп базы ${POSTGRES_DB}"
docker compose exec -T -e PGPASSWORD="$POSTGRES_PASSWORD" "$PG_SERVICE" \
  pg_dump -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
  --format=custom --compress=9 --no-owner --no-privileges >"$TMP_FILE"

SIZE="$(stat -c %s "$TMP_FILE")"
if (( SIZE < MIN_DUMP_BYTES )); then
  log "ERROR: дамп слишком маленький (${SIZE} байт)"
  exit 1
fi

log "Проверяю дамп через pg_restore --list"
LIST_OUTPUT="$(docker compose exec -T "$PG_SERVICE" pg_restore --list <"$TMP_FILE")"
if ! grep -q 'TABLE DATA' <<<"$LIST_OUTPUT"; then
  log "ERROR: в дампе нет TABLE DATA"
  exit 1
fi

mv -- "$TMP_FILE" "$DUMP_PATH"
TMP_FILE=""
log "Дамп готов: ${DUMP_NAME} ($(du -h "$DUMP_PATH" | cut -f1))"

# Локальная ротация: оставляем только свежие копии.
local_files=()
while IFS= read -r name; do
  [[ -n "$name" ]] && local_files+=("$name")
done < <(find "$LOCAL_DIR" -maxdepth 1 -type f -name "${DUMP_PREFIX}_*.dump" -printf '%f\n' | sort -r)

for ((i = LOCAL_KEEP_COPIES; i < ${#local_files[@]}; i++)); do
  rm -f -- "${LOCAL_DIR}/${local_files[$i]}"
  log "Удален локальный ${local_files[$i]}"
done

log "Загружаю в ${RCLONE_REMOTE}:${REMOTE_DIR}/${DUMP_NAME}"
rclone copyto "$DUMP_PATH" "${RCLONE_REMOTE}:${REMOTE_DIR}/${DUMP_NAME}" --no-traverse

REMOTE_LIST="$(rclone lsf "${RCLONE_REMOTE}:${REMOTE_DIR}" --files-only)"
if ! grep -Fxq "$DUMP_NAME" <<<"$REMOTE_LIST"; then
  log "ERROR: файл не найден на Drive после загрузки"
  exit 1
fi

remote_files=()
while IFS= read -r name; do
  if [[ "$name" =~ ^${DUMP_PREFIX}_[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{6}\.dump$ ]]; then
    remote_files+=("$name")
  fi
done <<<"$REMOTE_LIST"

if (( ${#remote_files[@]} > KEEP_COPIES )); then
  mapfile -t remote_files < <(printf '%s\n' "${remote_files[@]}" | sort -r)
  for ((i = KEEP_COPIES; i < ${#remote_files[@]}; i++)); do
    log "Удаляю с Drive ${remote_files[$i]}"
    rclone deletefile "${RCLONE_REMOTE}:${REMOTE_DIR}/${remote_files[$i]}" --drive-use-trash=false
  done
fi

log "Готово: на Drive ${#remote_files[@]} копий (лимит ${KEEP_COPIES})"

if [[ "$NOTIFY_SUCCESS" == "1" ]]; then
  notify_admin "✅ Linkori: бэкап БД готов ($(du -h "$DUMP_PATH" | cut -f1)), копий на Drive: ${#remote_files[@]}"
fi
