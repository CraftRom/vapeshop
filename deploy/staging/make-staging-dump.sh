#!/usr/bin/env bash
# Знеособлена копія production-бази для staging.
#
#   sudo ./make-staging-dump.sh                    — найновіший дамп (планувальника
#                                                    з ../data/backups або ручний з ../backups)
#   sudo ./make-staging-dump.sh path/to/file.dump  — конкретний дамп
#
# Робоча база не читається й не змінюється: дамп розгортається в тимчасовий
# контейнер postgres без мережі, там виконуються anonymize.sql і verify.sql,
# і лише після успішної перевірки знеособлена копія вивантажується у
# ../data/staging/vapora-staging-<дата>.dump. Контейнер знищується в будь-якому
# разі, дані в ньому живуть у tmpfs і на диск не потрапляють.
#
# Запускати від root (як і решту ops-скриптів): користувач shop не має
# доступу до docker — це еквівалент root-доступу.
set -euo pipefail
cd "$(dirname "$0")"

PG_IMAGE="${PG_IMAGE:-postgres:16-alpine}"   # та сама версія, що в docker-compose.prod.yml
DATA="${STAGING_DATA_DIR:-$PWD/../data}"
NAME="vapora-staging-dump-$$"
cleanup() { docker rm -f "$NAME" >/dev/null 2>&1 || true; }
trap cleanup EXIT
fail() { echo "ПОМИЛКА: $1" >&2; exit 1; }

case "${1:-}" in
    "") dump=$(ls -1t "$DATA"/backups/elfar-*.dump "$DATA"/../backups/elfar-manual-*.dump 2>/dev/null \
              | head -n 1 || true) ;;
    *) dump="$1" ;;
esac
[[ -n ${dump:-} && -f $dump ]] || fail "немає файлу дампу (${dump:-не знайдено})"
[[ $(head -c 5 "$dump") == PGDMP ]] || fail "$(basename "$dump") — не дамп pg_dump (custom)"
echo "Джерело: $(basename "$dump") ($(du -h "$dump" | cut -f1))"

docker run -d --name "$NAME" --network none -e POSTGRES_PASSWORD=staging -e POSTGRES_USER=staging \
    -e POSTGRES_DB=staging --tmpfs /var/lib/postgresql/data:size=4g "$PG_IMAGE" >/dev/null
# pg_isready відповідає ще під час initdb (тимчасовий сервер), тож чекаємо справжній запит.
for _ in $(seq 60); do
    docker exec "$NAME" psql -U staging -d staging -tAc 'select 1' >/dev/null 2>&1 && break
    sleep 1
done
sleep 2
docker exec "$NAME" psql -U staging -d staging -tAc 'select 1' >/dev/null || fail "тимчасовий postgres не запустився"

psql() { docker exec -i "$NAME" psql -U staging -d staging -v ON_ERROR_STOP=1 -q "$@"; }

docker exec -i "$NAME" pg_restore --no-owner --no-acl --exit-on-error -U staging -d staging < "$dump" \
    || fail "pg_restore не зміг розгорнути дамп"
psql < anonymize.sql || fail "anonymize.sql не виконався — копію не випущено"
psql < verify.sql || fail "перевірка знеособлення не пройшла — копію не випущено"

mkdir -p "$DATA/staging"
umask 077
target="$DATA/staging/vapora-staging-$(date +%F_%H%M).dump"
docker exec "$NAME" pg_dump -U staging -d staging -Fc > "$target.part"
mv "$target.part" "$target"
chmod 600 "$target"

counts=$(docker exec "$NAME" psql -U staging -d staging -tAc \
    "select format('товарів %s, замовлень %s, клієнтів %s',
        (select count(*) from products), (select count(*) from orders), (select count(*) from users))")
echo "Готово: $target ($(du -h "$target" | cut -f1); $counts)"

# Тримаємо три останні копії: старіші не потрібні, а місце — потрібне.
ls -1t "$DATA"/staging/vapora-staging-*.dump 2>/dev/null | tail -n +4 | xargs -r rm --
