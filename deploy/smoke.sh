#!/usr/bin/env bash
# Smoke-тест магазину після деплою (лише читання, нічого не змінює).
#
#   sudo bash /opt/elfar/deploy/smoke.sh
#
# deploy.sh запускає його сам наприкінці. Дві частини:
#   1. smoke.py — з сервера: контейнери, сайт (каталог, товар, сторінки,
#      favicon), панель (вхід, API сесії), Mini App, вільне місце на диску;
#   2. shop.release_check у контейнері api — готовність релізу (база,
#      міграції, Redis, бот, планувальник і копії на новій збірці), довідник
#      Нової пошти, свіжі відповіді 5xx у журналі API.
#
# Код виходу 1 і сповіщення в адмінський канал Telegram, якщо щось FAIL.
# Відкату не робить: маршрути й API вже перевірив deploy.sh, а тут ловимо те,
# що лише псує роботу (бот не стартував, ключ Нової пошти відхилено тощо).
set -uo pipefail
cd "$(dirname "$0")"
. ./ops-lib.sh

COMPOSE=(docker compose --env-file "$ENV_FILE" -f docker-compose.prod.yml)
output=$(mktemp)
trap 'rm -f -- "$output"' EXIT

echo "==> Smoke-тест: сервер"
python3 ./smoke.py --env "$ENV_FILE" 2>&1 | tee -a "$output"
host_status=${PIPESTATUS[0]}

echo "==> Smoke-тест: застосунок (може чекати до ~2,5 хв, поки воркери відзвітують)"
"${COMPOSE[@]}" exec -T api python -m shop.release_check 2>&1 | tee -a "$output"
app_status=${PIPESTATUS[0]}

if [[ $host_status -eq 0 && $app_status -eq 0 ]]; then
    warnings=$(grep -c '^WARN' "$output" || true)
    if [[ ${warnings:-0} -gt 0 ]]; then
        log "Smoke-тест пройдено, попереджень: $warnings"
    else
        log "Smoke-тест пройдено"
    fi
    exit 0
fi

failed=$(grep '^FAIL' "$output" | head -8 | sed 's/^FAIL *//')
alert "Smoke-тест після деплою не пройдено:
${failed:-див. вивід smoke.sh на сервері}"
exit 1
