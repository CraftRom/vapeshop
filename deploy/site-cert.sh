#!/usr/bin/env bash
# Сертифікат для домену сайту Vaporka (SITE_DOMAIN у ../.env).
#
#   ./site-cert.sh             Let's Encrypt: отримати / подовжити
#   ./site-cert.sh --staging   Let's Encrypt без витрати лімітів
#   ./site-cert.sh --origin    Cloudflare Origin CA з /etc/vapora/tls/origin.pem і origin.key
#   ./site-cert.sh --origin-cert ФАЙЛ --origin-key ФАЙЛ   те саме з іншого місця
#
# Origin CA — так само, як підключено ACCORD (connect_elfar_edge.py): сертифікат
# видає Cloudflare (SSL/TLS → Origin Server), йому довіряє лише Cloudflare, тож
# домен має бути за проксі (помаранчева хмарка) з режимом Full (strict).
# Перед встановленням перевіряється: ключ відповідає сертифікату, підпис
# Cloudflare Origin CA (корені в deploy/tls/), домен у SAN, строк дії.
# Подовжувати не треба (до 15 років); certbot renew його не чіпає.
#
# Окремий сертифікат, а не SAN у сертифікаті elfar.pp.ua: якщо з доменом
# сайту щось трапиться, головний сертифікат магазину не постраждає, а
# інсталятор ACCORD, який перевіряє незмінність сертифіката ELFAR, не побачить
# сторонніх змін.
set -euo pipefail
cd "$(dirname "$0")"
COMPOSE="docker compose --env-file ../.env -f docker-compose.prod.yml"

ACME_ARGS=()
ORIGIN=0
ORIGIN_CERT=""
ORIGIN_KEY=""
REPLACE_ORIGIN=0
while [[ $# -gt 0 ]]; do
    case "$1" in
        --staging|--test) ACME_ARGS+=(--staging) ;;
        --origin) ORIGIN=1 ;;
        --origin-cert) ORIGIN=1; ORIGIN_CERT="${2:-}"; shift ;;
        --origin-key) ORIGIN=1; ORIGIN_KEY="${2:-}"; shift ;;
        --replace-origin) REPLACE_ORIGIN=1 ;;
        *) echo "Невідомий аргумент: $1 (доступно: --staging, --origin, --origin-cert, --origin-key, --replace-origin)" >&2; exit 1 ;;
    esac
    shift
done
if [[ $ORIGIN == 1 ]]; then
    [[ ${#ACME_ARGS[@]} == 0 ]] || { echo "--staging лише для Let's Encrypt" >&2; exit 1; }
    ORIGIN_CERT="${ORIGIN_CERT:-/etc/vapora/tls/origin.pem}"
    ORIGIN_KEY="${ORIGIN_KEY:-/etc/vapora/tls/origin.key}"
fi

SITE=$(python3 domain_config.py site)
[[ -n "$SITE" ]] || { echo "SITE_DOMAIN у ../.env порожній — сайт не налаштовано." >&2; exit 1; }
EMAIL="${CERTBOT_EMAIL:-$(grep -E '^CERTBOT_EMAIL=' ../.env | head -1 | cut -d= -f2- | tr -d '"' || true)}"
[[ -n "$EMAIL" || $ORIGIN == 1 ]] || read -rp "Email для сповіщень Let's Encrypt: " EMAIL

# Той самий замок, що в deploy.sh і connect_elfar_edge.py ACCORD: не
# перечитуємо спільний nginx паралельно з чужою операцією.
EDGE_LOCK="${ELFAR_ACCORD_EDGE_LOCK:-$([[ -d /run/lock ]] && echo /run/lock || echo /tmp)/elfar-accord-edge.lock}"
exec 9>"$EDGE_LOCK"
flock -w 900 9 || { echo "Інша операція зі спільним nginx триває понад 15 хв." >&2; exit 1; }

echo "==> Конфігурація nginx і тимчасовий сертифікат сайту"
bash ./render-nginx.sh
bash ./shared-edge.sh ensure
bash ./shared-edge.sh nginx-test
$COMPOSE exec -T nginx nginx -s reload

MARKER="/etc/letsencrypt/live/${SITE}/.cloudflare-origin-ca"

if [[ $ORIGIN == 1 ]]; then
    echo "==> Cloudflare Origin CA для ${SITE}"
    for f in "$ORIGIN_CERT" "$ORIGIN_KEY"; do
        [[ -f "$f" ]] || { echo "Немає файла $f" >&2; exit 1; }
    done
    key_mode=$(stat -c '%a' "$ORIGIN_KEY")
    [[ "$key_mode" == 600 || "$key_mode" == 400 ]] || { echo "Ключ $ORIGIN_KEY має права $key_mode — виконайте chmod 600" >&2; exit 1; }
    openssl x509 -in "$ORIGIN_CERT" -noout 2>/dev/null || { echo "$ORIGIN_CERT — не PEM-сертифікат" >&2; exit 1; }
    cert_pub=$(openssl x509 -in "$ORIGIN_CERT" -noout -pubkey | openssl sha256)
    key_pub=$(openssl pkey -in "$ORIGIN_KEY" -pubout 2>/dev/null | openssl sha256) || true
    [[ -n "$key_pub" && "$cert_pub" == "$key_pub" ]] || { echo "Ключ не відповідає сертифікату (скопіюйте обидва з одного вікна Cloudflare)" >&2; exit 1; }
    openssl verify -CAfile tls/cloudflare-origin-ca.pem "$ORIGIN_CERT" >/dev/null 2>&1 \
        || { echo "Сертифікат не підписаний Cloudflare Origin CA (потрібен SSL/TLS → Origin Server → Create Certificate)" >&2; exit 1; }
    openssl x509 -in "$ORIGIN_CERT" -noout -checkhost "$SITE" | grep -q 'does match' \
        || { echo "Сертифікат не покриває ${SITE} — додайте його в Hostnames під час створення" >&2; exit 1; }
    openssl x509 -in "$ORIGIN_CERT" -noout -checkend 604800 >/dev/null \
        || { echo "Сертифікат спливає менш ніж за 7 днів" >&2; exit 1; }
    echo "    перевірено: ключ, підпис Cloudflare Origin CA, домен, строк — до $(openssl x509 -in "$ORIGIN_CERT" -noout -enddate | cut -d= -f2)"

    # Попередній lineage Let's Encrypt прибираємо цілком: інакше certbot renew
    # повернув би його поверх Origin CA. Решту сертифікатів не чіпаємо.
    $COMPOSE run --rm --no-deps --entrypoint sh \
        -v "$(realpath "$ORIGIN_CERT"):/in/origin.pem:ro" -v "$(realpath "$ORIGIN_KEY"):/in/origin.key:ro" \
        certbot -c "set -e
            rm -rf /etc/letsencrypt/live/${SITE} /etc/letsencrypt/archive/${SITE} /etc/letsencrypt/renewal/${SITE}.conf
            mkdir -p /etc/letsencrypt/live/${SITE}
            umask 077
            cp /in/origin.pem /etc/letsencrypt/live/${SITE}/fullchain.pem.new
            cp /in/origin.key /etc/letsencrypt/live/${SITE}/privkey.pem.new
            chmod 644 /etc/letsencrypt/live/${SITE}/fullchain.pem.new
            chmod 600 /etc/letsencrypt/live/${SITE}/privkey.pem.new
            mv /etc/letsencrypt/live/${SITE}/fullchain.pem.new /etc/letsencrypt/live/${SITE}/fullchain.pem
            mv /etc/letsencrypt/live/${SITE}/privkey.pem.new /etc/letsencrypt/live/${SITE}/privkey.pem
            touch ${MARKER}" >/dev/null
    if ! $COMPOSE exec -T nginx nginx -t; then
        echo "nginx не прийняв сертифікат; ACCORD і головний домен працюють на старій конфігурації (reload не виконано)" >&2
        exit 1
    fi
    $COMPOSE exec -T nginx nginx -s reload
    echo "Готово: https://${SITE} через Cloudflare (проксі увімкнено, SSL/TLS → Full (strict))."
    echo "Перевірка: python3 check-public-routes.py --site --external"
    exit 0
fi

# Не замінюємо Origin CA на Let's Encrypt мовчки: прямий запуск без аргументів
# стер би робочий сертифікат.
if $COMPOSE run --rm --no-deps --entrypoint sh certbot -c "test -f ${MARKER}" 2>/dev/null && [[ $REPLACE_ORIGIN != 1 ]]; then
    echo "Для ${SITE} встановлено Cloudflare Origin CA. Оновити його: ./site-cert.sh --origin" >&2
    echo "Перейти на Let's Encrypt: ./site-cert.sh --replace-origin" >&2
    exit 1
fi

echo "==> Перевіряю, що ${SITE} веде на цей сервер (порт 80)"
token="probe-$(openssl rand -hex 6)"
$COMPOSE exec -T nginx sh -c "mkdir -p /var/www/certbot/.well-known/acme-challenge" 2>/dev/null || true
$COMPOSE run --rm --entrypoint sh certbot -c "mkdir -p /var/www/certbot/.well-known/acme-challenge && echo ${token} > /var/www/certbot/.well-known/acme-challenge/${token}" >/dev/null
got=$(curl -fsS --max-time 10 "http://${SITE}/.well-known/acme-challenge/${token}" 2>/dev/null || true)
$COMPOSE run --rm --entrypoint sh certbot -c "rm -f /var/www/certbot/.well-known/acme-challenge/${token}" >/dev/null || true
if [[ "$got" != "$token" ]]; then
    echo "http://${SITE}/.well-known/… не дійшов до цього nginx." >&2
    echo "  • A-запис ${SITE}: dig +short ${SITE}  і порівняйте з curl -4 -s ifconfig.me" >&2
    echo "  • Cloudflare: для першого випуску проксі можна лишити, але Always Use HTTPS має" >&2
    echo "    пропускати /.well-known/acme-challenge/ (або тимчасово DNS only)." >&2
    echo "Головний домен і ACCORD не змінювались; сайт працює з тимчасовим сертифікатом." >&2
    exit 1
fi

MANAGED=0
$COMPOSE run --rm --entrypoint sh certbot -c "test -f /etc/letsencrypt/renewal/${SITE}.conf" 2>/dev/null && MANAGED=1
if [[ $MANAGED == 0 ]]; then
    # Прибираємо лише заглушку САЙТУ; elfar.pp.ua і ACCORD не чіпаємо.
    $COMPOSE run --rm --entrypoint sh certbot -c "rm -rf /etc/letsencrypt/live/${SITE} /etc/letsencrypt/archive/${SITE}" >/dev/null 2>&1 || true
fi

echo "==> Замовляю сертифікат для ${SITE}"
if ! $COMPOSE run --rm --entrypoint certbot certbot certonly --webroot -w /var/www/certbot \
        --cert-name "$SITE" -d "$SITE" --email "$EMAIL" --agree-tos --no-eff-email \
        --keep-until-expiring --non-interactive "${ACME_ARGS[@]}"; then
    bash ./render-nginx.sh   # повертає тимчасовий, щоб nginx не лишився без файла
    $COMPOSE exec -T nginx nginx -t && $COMPOSE exec -T nginx nginx -s reload
    echo "Сертифікат сайту не отримано. Головний домен і ACCORD працюють як раніше." >&2
    exit 1
fi

$COMPOSE exec -T nginx nginx -t
$COMPOSE exec -T nginx nginx -s reload
echo "Готово: https://${SITE}  (перевірка: python3 check-public-routes.py --site --external)"
