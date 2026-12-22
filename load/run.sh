#!/usr/bin/env bash
# Навантажувальний тест вітрини (load/storefront.js) через k6.
#
#   bash load/run.sh smoke  https://staging.vapora.pp.ua
#   bash load/run.sh load   https://staging.vapora.pp.ua
#   sudo bash load/run.sh stress api        # з сервера: прямо в контейнер api, повз nginx
#
# Профілі: smoke (2 VU, 30 с), load (20 VU, 8 хв), stress (до 150 VU, 11 хв),
# spike (стрибок до 120 VU). Див. docs/LOAD_TESTING_UA.md.
#
# Production захищено: усе, крім smoke, на робочий домен — лише з
# ALLOW_PRODUCTION=yes, і краще вночі. nginx обмежує API до 30 запитів/с з
# однієї адреси, тож тест з одного комп'ютера впирається в ліміт (429) раніше,
# ніж у застосунок. Щоб виміряти сам застосунок, бийте в api напряму.
set -euo pipefail
cd "$(dirname "$0")"

PROFILE="${1:-smoke}"
TARGET="${2:-}"
PRODUCTION_HOSTS="${PRODUCTION_HOSTS:-vapora.pp.ua www.vapora.pp.ua elfar.pp.ua www.elfar.pp.ua}"
case $PROFILE in smoke|load|stress|spike) ;; *) echo "Профіль: smoke | load | stress | spike" >&2; exit 2;; esac
[[ -n $TARGET ]] || { echo "Вкажіть адресу: https://staging.example або api" >&2; exit 2; }

mkdir -p results
STAMP=$(date +%Y%m%d-%H%M%S)
EXTRA=()
if [[ $TARGET == api ]]; then
    # Усередині мережі compose: обходимо nginx і його ліміти, міряємо застосунок.
    ENV_FILE="${ENV_FILE:-../.env}"
    site=$(sed -n 's/^SITE_DOMAIN=//p' "$ENV_FILE" 2>/dev/null | head -1 | tr -d '"'"'"' ')
    [[ -n $site ]] || { echo "SITE_DOMAIN не знайдено в $ENV_FILE" >&2; exit 2; }
    network=$(docker network ls --format '{{.Name}}' | grep -E '^deploy_internal$|_internal$' | head -1)
    [[ -n $network ]] || { echo "Мережу compose не знайдено: запускайте на сервері з магазином" >&2; exit 2; }
    BASE_URL="http://api:8000"
    EXTRA=(-e SITE_HOST="$site" -e API_ONLY=1)
    HOST_CHECK="$site"
    DOCKER_NET=(--network "$network")
else
    BASE_URL="${TARGET%/}"
    HOST_CHECK=$(printf '%s' "$BASE_URL" | sed -E 's#^[a-z]+://##; s#[/:].*$##')
    DOCKER_NET=()
fi

for host in $PRODUCTION_HOSTS; do
    if [[ $HOST_CHECK == "$host" && $PROFILE != smoke && ${ALLOW_PRODUCTION:-} != yes ]]; then
        echo "Це робочий сайт ($host). Профіль $PROFILE тут — лише з ALLOW_PRODUCTION=yes, у тиху годину," >&2
        echo "і краще на staging. smoke можна будь-коли." >&2
        exit 3
    fi
done

# --no-usage-report: k6 інакше надсилає анонімну статистику запуску на stats.grafana.org.
ARGS=(run --no-usage-report -e BASE_URL="$BASE_URL" -e PROFILE="$PROFILE" -e NP="${NP:-1}" "${EXTRA[@]}"
      --summary-export "results/$PROFILE-$STAMP.json" storefront.js)
echo "==> k6 $PROFILE → $BASE_URL"
if command -v k6 >/dev/null && [[ ${#DOCKER_NET[@]} -eq 0 ]]; then
    k6 "${ARGS[@]}"
else
    docker run --rm -i "${DOCKER_NET[@]}" -u "$(id -u):$(id -g)" -v "$PWD:/load" -w /load \
        grafana/k6:latest "${ARGS[@]}"
fi
