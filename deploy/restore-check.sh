#!/usr/bin/env bash
# Перевірка, що бекап справді відновлюється — без жодного дотику до робочої бази.
#
#   ./restore-check.sh                  — найновіший дамп із data/backups
#   ./restore-check.sh --offsite        — найновіший дамп зі сховища за межами сервера
#                                         (перевіряє ще й пароль шифрування та доступ)
#   ./restore-check.sh --auto           — зі сховища, якщо воно налаштоване, інакше локальний
#   ./restore-check.sh path/to/file.dump
#
# Дамп розгортається в тимчасовий контейнер postgres без мережі, який після
# перевірки знищується. Запускає щомісяця vapora-restore-check.timer; результат
# — у журналі (journalctl -u vapora-restore-check) і, якщо щось не так, у Telegram.
set -euo pipefail
cd "$(dirname "$0")"
. ./ops-lib.sh

PG_IMAGE="${PG_IMAGE:-postgres:16-alpine}"   # та сама версія, що в docker-compose.prod.yml
DATA="${OFFSITE_DATA_DIR:-$PWD/data}"
NAME="vapora-restore-check-$$"
WORK=$(mktemp -d)
cleanup() { docker rm -f "$NAME" >/dev/null 2>&1 || true; rm -rf "$WORK"; }
trap cleanup EXIT
fail() { alert "Перевірка відновлення бекапу НЕ пройшла: $1"; exit 1; }

mode="${1:-}"
if [[ $mode == --auto ]]; then
    [[ -n $(env_value OFFSITE_S3_BUCKET) && -n $(env_value OFFSITE_PASSWORD) ]] && mode=--offsite || mode=""
fi
case "$mode" in
    --offsite) dump=$(./offsite-backup.sh --fetch "$WORK" | tail -n 1) || fail "не вдалося завантажити дамп зі сховища" ;;
    "") dump=$(ls -1t "$DATA"/backups/elfar-*.dump 2>/dev/null | head -n 1 || true) ;;
    *) dump="$1" ;;
esac
[[ -n ${dump:-} && -f $dump ]] || fail "немає файлу дампу (${dump:-не знайдено})"
age_h=$(( ($(date +%s) - $(stat -c %Y "$dump")) / 3600 ))
log "Перевіряю $(basename "$dump") ($(du -h "$dump" | cut -f1), ${age_h} год тому)"
[[ $(head -c 5 "$dump") == PGDMP ]] || fail "$(basename "$dump") — не дамп pg_dump (custom)"

docker run -d --name "$NAME" --network none -e POSTGRES_PASSWORD=check -e POSTGRES_USER=check -e POSTGRES_DB=check \
    --tmpfs /var/lib/postgresql/data:size=4g "$PG_IMAGE" >/dev/null
for _ in $(seq 60); do docker exec "$NAME" pg_isready -U check -d check -q 2>/dev/null && break; sleep 1; done
docker exec "$NAME" pg_isready -U check -d check -q || fail "тимчасовий postgres не запустився"
# pg_isready відповідає ще під час initdb (тимчасовий сервер), тож чекаємо справжній.
sleep 2; for _ in $(seq 30); do docker exec "$NAME" psql -U check -d check -tAc 'select 1' >/dev/null 2>&1 && break; sleep 1; done

started=$(date +%s)
if ! errors=$(docker exec -i "$NAME" pg_restore --no-owner --no-acl --exit-on-error -U check -d check < "$dump" 2>&1); then
    fail "pg_restore: $(tail -n 2 <<<"$errors" | tr '\n' ' ' | cut -c1-300)"
fi
q() { docker exec "$NAME" psql -U check -d check -tAc "$1"; }
tables=$(q "select count(*) from information_schema.tables where table_schema='public'")
revision=$(q "select version_num from alembic_version limit 1" 2>/dev/null || true)
[[ $tables -ge 3 ]] || fail "у відновленій базі лише $tables таблиць"
[[ -n $revision ]] || fail "у відновленій базі немає ревізії міграцій (alembic_version)"
counts=""
for table in products orders users; do
    if [[ $(q "select to_regclass('public.$table') is not null") == t ]]; then
        counts+="$table=$(q "select count(*) from $table") "
    fi
done
[[ $(q "select to_regclass('public.products') is not null and exists(select 1 from products)") == t ]] \
    || fail "у відновленій базі немає товарів"
log "Відновлення працює: таблиць $tables, ревізія $revision, ${counts}за $(( $(date +%s) - started )) с"
(( age_h <= 36 )) || alert "Найновішому бекапу вже ${age_h} год — перевірте розклад бекапів у панелі"
