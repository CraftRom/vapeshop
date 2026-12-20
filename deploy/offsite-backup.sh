#!/usr/bin/env bash
# Копія бекапів бази й медіа за межі сервера, зашифрована до відправки.
#
#   ./offsite-backup.sh            — відправити свіже (запускає vapora-offsite-backup.timer)
#   ./offsite-backup.sh --list     — показати, що лежить у сховищі
#   ./offsite-backup.sh --fetch DIR — завантажити й розшифрувати найновіший дамп у DIR
#   ./offsite-backup.sh --fetch-media — повернути фото з копії в data/media (новий сервер)
#
# Сховище — будь-яке S3-сумісне (Cloudflare R2, Backblaze B2, Wasabi…). rclone
# запускається в контейнері, на хост нічого не ставиться. Шифрує rclone crypt:
# у сховищі лежать зашифровані файли з зашифрованими іменами; без
# OFFSITE_PASSWORD їх не прочитає ні провайдер, ні той, хто вкраде ключі S3.
# Пароль ОБОВʼЯЗКОВО зберігайте ще й поза сервером (менеджер паролів):
# якщо сервер зник разом з .env, без пароля копії марні.
#
# .env:
#   OFFSITE_S3_PROVIDER=Cloudflare           (Cloudflare | Backblaze | Wasabi | Other)
#   OFFSITE_S3_ENDPOINT=https://<id>.r2.cloudflarestorage.com
#   OFFSITE_S3_BUCKET=vapora-backups
#   OFFSITE_S3_ACCESS_KEY_ID=...
#   OFFSITE_S3_SECRET_ACCESS_KEY=...
#   OFFSITE_PASSWORD=<довгий випадковий пароль>
#   OFFSITE_KEEP_DAYS=30                     (скільки днів тримати дампи у сховищі)
set -euo pipefail
cd "$(dirname "$0")"
. ./ops-lib.sh

RCLONE_IMAGE="${RCLONE_IMAGE:-rclone/rclone:1.68.2}"
DATA="${OFFSITE_DATA_DIR:-$PWD/data}"
MODE="${1:-push}"

bucket=$(env_value OFFSITE_S3_BUCKET)
password=$(env_value OFFSITE_PASSWORD)
keep_days=$(env_value OFFSITE_KEEP_DAYS); keep_days=${keep_days:-30}
backend=$(env_value OFFSITE_BACKEND); backend=${backend:-s3}   # local — лише для перевірок
if [[ -z $bucket || -z $password ]]; then
    log "Копія за межі сервера не налаштована (OFFSITE_S3_BUCKET / OFFSITE_PASSWORD у .env) — пропускаю"
    [[ $MODE == push ]] && exit 0 || exit 1
fi
[[ $keep_days =~ ^[0-9]+$ ]] || { echo "OFFSITE_KEEP_DAYS має бути числом" >&2; exit 1; }

# Конфігурація rclone лише через змінні оточення контейнера: нічого не пишеться
# на диск, і секрети не потрапляють у командний рядок (видимий у ps).
RCLONE_ENV=$(mktemp)
trap 'rm -f "$RCLONE_ENV"' EXIT
chmod 600 "$RCLONE_ENV"
obscured=$(docker run --rm -i --network none --entrypoint sh "$RCLONE_IMAGE" -c 'read -r p; rclone obscure "$p"' <<<"$password")
{
    if [[ $backend == local ]]; then
        echo "RCLONE_CONFIG_STORE_TYPE=local"
    else
        echo "RCLONE_CONFIG_STORE_TYPE=s3"
        echo "RCLONE_CONFIG_STORE_PROVIDER=$(env_value OFFSITE_S3_PROVIDER || true)"
        echo "RCLONE_CONFIG_STORE_ENDPOINT=$(env_value OFFSITE_S3_ENDPOINT)"
        echo "RCLONE_CONFIG_STORE_ACCESS_KEY_ID=$(env_value OFFSITE_S3_ACCESS_KEY_ID)"
        echo "RCLONE_CONFIG_STORE_SECRET_ACCESS_KEY=$(env_value OFFSITE_S3_SECRET_ACCESS_KEY)"
        echo "RCLONE_CONFIG_STORE_NO_CHECK_BUCKET=true"
    fi
    echo "RCLONE_CONFIG=/dev/null"   # уся конфігурація — у змінних нижче
    echo "RCLONE_CONFIG_VAULT_TYPE=crypt"
    if [[ $backend == local ]]; then echo "RCLONE_CONFIG_VAULT_REMOTE=store:/store/${bucket}/vapora"
    else echo "RCLONE_CONFIG_VAULT_REMOTE=store:${bucket}/vapora"; fi
    echo "RCLONE_CONFIG_VAULT_PASSWORD=${obscured}"
} > "$RCLONE_ENV"

STORE_MOUNT=()
[[ $backend == local ]] && STORE_MOUNT=(-v "$(env_value OFFSITE_LOCAL_ROOT):/store")
MOUNTS=()

rclone() {
    docker run --rm --env-file "$RCLONE_ENV" --user "$(id -u):$(id -g)" -e HOME=/tmp \
        -v "$DATA/backups:/backups:ro" -v "$DATA/media:/media:ro" "${MOUNTS[@]}" "${STORE_MOUNT[@]}" \
        "$RCLONE_IMAGE" "$@"
}

case "$MODE" in
    --list)
        rclone lsl vault:db --max-depth 1 | sort -k2,3 | tail -n 40
        exit 0 ;;
    --fetch)
        target="${2:?Вкажіть каталог: ./offsite-backup.sh --fetch /tmp/restore}"
        mkdir -p "$target"
        # Найновіший за часом, а не за іменем: суфікси імен випадкові.
        latest=$(rclone lsf vault:db --files-only --include 'elfar-*.dump' --format tp --separator '|' | sort | tail -n 1 | cut -d'|' -f2)
        [[ -n $latest ]] || { echo "У сховищі немає дампів" >&2; exit 1; }
        MOUNTS=(-v "$(cd "$target" && pwd):/out")
        rclone copy "vault:db/$latest" /out
        echo "$target/$latest"
        exit 0 ;;
    --fetch-media)
        # Лише додає відсутні файли: наявні на сервері не перезаписуються й не видаляються.
        mkdir -p "$DATA/media"
        MOUNTS=(-v "$DATA/media:/restore")
        rclone copy vault:media /restore --ignore-existing --stats-one-line -v
        exit 0 ;;
    push) ;;
    *) echo "Невідома команда: $MODE" >&2; exit 2 ;;
esac

# 1. Дампи бази за останні 3 доби (автоматичні й ручні). Уже відправлені rclone
#    пропускає за розміром і часом; хеш перевіряється при завантаженні.
# 2. Медіа (фото товарів, блогу) — дзеркалом з кошиком: видалене з сервера
#    переїжджає в media-deleted/<дата> і зникає разом зі старими дампами.
# 3. Дампи, старші за OFFSITE_KEEP_DAYS, прибираємо.
started=$(date +%s)
if ! out=$(rclone copy /backups vault:db --include 'elfar-*.dump' --max-age 72h --immutable --stats-one-line -v 2>&1); then
    alert "Копія бекапу за межі сервера НЕ відправлена: $(tail -n 3 <<<"$out" | tr '\n' ' ' | cut -c1-300)"
    exit 1
fi
if ! out=$(rclone sync /media vault:media --backup-dir "vault:media-deleted/$(date +%F)" --stats-one-line -v 2>&1); then
    alert "Медіа за межі сервера НЕ скопійовано: $(tail -n 3 <<<"$out" | tr '\n' ' ' | cut -c1-300)"
    exit 1
fi
rclone delete vault:db --min-age "${keep_days}d" --include 'elfar-*.dump' >/dev/null 2>&1 || log "Не вдалося прибрати старі дампи у сховищі"
rclone delete vault:media-deleted --min-age "${keep_days}d" --rmdirs >/dev/null 2>&1 || true

# Свіжий дамп має бути у сховищі: інакше планувальник не зробив бекап, і про це
# краще дізнатись сьогодні, а не в день аварії.
newest=$(rclone lsf vault:db --files-only --include 'elfar-*.dump' --max-age 36h | wc -l)
if [[ $newest -eq 0 ]]; then
    alert "У сховищі немає дампу бази за останні 36 годин — перевірте розклад бекапів у панелі"
    exit 1
fi
log "Копію за межі сервера оновлено за $(( $(date +%s) - started )) с; дампів за 36 год: $newest"
