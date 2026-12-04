#!/usr/bin/env bash
# Сертифікат Let's Encrypt для домену сайту Vapora (SITE_DOMAIN у ../.env).
#
#   ./site-cert.sh             отримати / подовжити
#   ./site-cert.sh --staging   перевірити ланцюжок без витрати лімітів
#
# Окремий lineage (--cert-name SITE_DOMAIN), а не SAN у сертифікаті
# elfar.pp.ua: якщо DNS сайту зламається, продовження головного сертифіката
# магазину не постраждає, а інсталятор ACCORD (connect_elfar_edge.py), який
# перевіряє незмінність сертифіката ELFAR, не побачить сторонніх змін.
# Подовження робить той самий `certbot renew` у promo-controller.
set -euo pipefail
cd "$(dirname "$0")"
COMPOSE="docker compose --env-file ../.env -f docker-compose.prod.yml"

ACME_ARGS=()
for arg in "$@"; do
    case "$arg" in
        --staging|--test) ACME_ARGS+=(--staging) ;;
        *) echo "Невідомий аргумент: $arg (доступно: --staging)" >&2; exit 1 ;;
    esac
done

SITE=$(python3 domain_config.py site)
[[ -n "$SITE" ]] || { echo "SITE_DOMAIN у ../.env порожній — сайт не налаштовано." >&2; exit 1; }
EMAIL="${CERTBOT_EMAIL:-$(grep -E '^CERTBOT_EMAIL=' ../.env | head -1 | cut -d= -f2- | tr -d '"' || true)}"
[[ -n "$EMAIL" ]] || read -rp "Email для сповіщень Let's Encrypt: " EMAIL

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
