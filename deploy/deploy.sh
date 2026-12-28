#!/usr/bin/env bash
# Повний production deploy. Запускати з deploy/ або з будь-якої теки.
set -euo pipefail

cd "$(dirname "$0")"
# Той самий замок, що й у ACCORD (/opt/accord-niche/scripts/connect_elfar_edge.py):
# обидва перестворюють один nginx, тож ніколи не працюють одночасно.
EDGE_LOCK="${ELFAR_ACCORD_EDGE_LOCK:-$([[ -d /run/lock ]] && echo /run/lock || echo /tmp)/elfar-accord-edge.lock}"
( umask 000; : >> "$EDGE_LOCK" ) 2>/dev/null || true
exec 9<"$EDGE_LOCK"
if ! flock -n 9; then
    echo "==> Спільний nginx зайнятий (ACCORD connect_elfar_edge.py або інший деплой ELFAR); чекаю до 15 хв…"
    flock -w 900 9 || { echo "ПОМИЛКА: спільний nginx зайнятий понад 15 хвилин" >&2; exit 1; }
fi
ENV_FILE="../.env"
COMPOSE_FILE="docker-compose.prod.yml"
COMPOSE=(docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE")
STAMP="$(date +%Y%m%d-%H%M%S)"
ROLLBACK_DIR="./data/deploy-rollback/$STAMP"
mkdir -p "$ROLLBACK_DIR"
# Durable backup jobs and worker heartbeats shared by api and the workers.
# Created here, by the deploy user, so Docker does not create the bind mounts
# as root-owned.
mkdir -p ./data/jobs ./data/heartbeats ./data/backups ./data/logs ./data/env ./data/cache
# ENV, змінені з панелі (секрети): лише власник.
chmod 700 ./data/env

fail() { echo "ПОМИЛКА: $*" >&2; exit 1; }

[[ -f "$ENV_FILE" ]] || fail "Немає $ENV_FILE — створіть його з .env.example."

# Не дозволяємо другому .env тихо підміняти значення compose.
# Відтепер єдине джерело підстановок — ../.env через --env-file.
if [[ -f .env && ! -L .env ]]; then
    mv .env "$ROLLBACK_DIR/deploy.env.stale"
    echo "==> Знайдено старий deploy/.env; перенесено в $ROLLBACK_DIR/deploy.env.stale"
elif [[ -L .env ]]; then
    rm -f .env
fi

# Перевіряємо сам .env і узгодженість connection URL ДО build/restart.
python3 - "$ENV_FILE" <<'PY'
import sys
from pathlib import Path
from urllib.parse import urlsplit, unquote

env_path = Path(sys.argv[1])
vals = {}
for raw in env_path.read_text(encoding='utf-8').splitlines():
    line = raw.strip()
    if not line or line.startswith('#') or '=' not in line:
        continue
    k, v = line.split('=', 1)
    k = k.strip(); v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1]
    vals[k] = v

required = [
    'BOT_TOKEN','JWT_SECRET','DATA_ENCRYPTION_KEY','DASHBOARD_PASSWORD',
    'POSTGRES_USER','POSTGRES_PASSWORD','POSTGRES_DB','REDIS_PASSWORD','REDIS_URL',
]
missing = [k for k in required if not vals.get(k)]
if missing:
    raise SystemExit('Не заповнені обов’язкові змінні: ' + ', '.join(missing))
sys.path.insert(0, str(env_path.resolve().parent / 'backend'))
from shop.production_security import validate_production_security
try:
    validate_production_security(vals.get('PUBLIC_URL', ''), vals['JWT_SECRET'], vals['DASHBOARD_PASSWORD'])
except RuntimeError as exc:
    raise SystemExit(str(exc)) from None
if vals['JWT_SECRET'] in {'change-me','change_this','change_this_to_a_long_random_string'}:
    raise SystemExit('JWT_SECRET має дефолтне/небезпечне значення')
if vals['DASHBOARD_PASSWORD'] in {'admin','change_this_password_too'}:
    raise SystemExit('DASHBOARD_PASSWORD має дефолтне значення')

# Якщо DATABASE_URL заданий, він мусить відповідати тим самим POSTGRES_*.
dburl = vals.get('DATABASE_URL','').strip()
if dburl:
    # urlsplit не знає dialect suffix, але коректно парсить після заміни scheme.
    parsed = urlsplit(dburl.replace('postgresql+asyncpg://','postgresql://',1))
    errors = []
    if parsed.hostname != 'db': errors.append(f'host={parsed.hostname!r}, очікується db')
    if unquote(parsed.username or '') != vals['POSTGRES_USER']: errors.append('POSTGRES_USER не збігається з DATABASE_URL')
    if unquote(parsed.password or '') != vals['POSTGRES_PASSWORD']: errors.append('POSTGRES_PASSWORD не збігається з DATABASE_URL')
    if (parsed.path or '').lstrip('/') != vals['POSTGRES_DB']: errors.append('POSTGRES_DB не збігається з DATABASE_URL')
    if errors: raise SystemExit('Некоректний DATABASE_URL: ' + '; '.join(errors))

rurl = vals['REDIS_URL']
rp = urlsplit(rurl)
errors = []
if rp.hostname != 'redis': errors.append(f'host={rp.hostname!r}, очікується redis')
if unquote(rp.password or '') != vals['REDIS_PASSWORD']: errors.append('REDIS_PASSWORD не збігається з REDIS_URL')
if errors: raise SystemExit('Некоректний REDIS_URL: ' + '; '.join(errors))
print('env preflight: OK')
PY

# ELFAR і ACCORD NICHE ділять сервер, Docker і публічний nginx (shared-edge.sh).
# До будь-яких змін: мережа й конфіг ACCORD на місці, чужий проєкт `deploy`
# або чужі контейнери з іменами сервісів ELFAR зупиняють деплой.
echo "==> Спільний edge з ACCORD NICHE"
bash ./shared-edge.sh ensure
bash ./shared-edge.sh guard

# Compose має повністю розгорнути конфіг із ЦЬОГО env без warning/порожніх required values.
echo "==> Preflight docker compose"
"${COMPOSE[@]}" config --quiet

# Старі image SHA/refs потрібні для автоматичного rollback, якщо новий API не підніметься.
for svc in api bot scheduler maintenance dashboard miniapp vapora-website promo-controller; do
    cid="$("${COMPOSE[@]}" ps -q "$svc" 2>/dev/null || true)"
    if [[ -n "$cid" ]]; then
        old_sha="$(docker inspect -f '{{.Image}}' "$cid" 2>/dev/null || true)"
        old_ref="$(docker inspect -f '{{.Config.Image}}' "$cid" 2>/dev/null || true)"
        if [[ -n "$old_sha" && -n "$old_ref" ]]; then
            printf '%s\t%s\t%s\n' "$svc" "$old_sha" "$old_ref" >> "$ROLLBACK_DIR/images.tsv"
            docker tag "$old_sha" "elfar-rollback:${STAMP}-${svc}" >/dev/null 2>&1 || true
        fi
    fi
done
[[ -f nginx/generated/app.conf ]] && cp nginx/generated/app.conf "$ROLLBACK_DIR/app.conf" || true

# Старі інсталяції: генеруємо внутрішній promo secret лише у канонічному ../.env.
promo_token=$(grep -E '^PROMO_CONTROLLER_TOKEN=' "$ENV_FILE" | head -1 | cut -d= -f2- || true)
if [[ -z "$promo_token" || "$promo_token" == change_this* ]]; then
    promo_token=$(openssl rand -hex 32)
    if grep -q '^PROMO_CONTROLLER_TOKEN=' "$ENV_FILE"; then
        sed -i "s|^PROMO_CONTROLLER_TOKEN=.*|PROMO_CONTROLLER_TOKEN=${promo_token}|" "$ENV_FILE"
    else
        printf '\nPROMO_CONTROLLER_TOKEN=%s\n' "$promo_token" >> "$ENV_FILE"
    fi
    echo "==> Згенеровано внутрішній секрет Promo Controller"
fi

echo "==> Бекап бази перед оновленням"
BACKUP_CREATED=0
if bash ./backup.sh; then
    BACKUP_CREATED=1
else
    echo "    Бекап не створено; для першого запуску це очікувано"
fi

echo "==> Конфігурація nginx"
bash ./render-nginx.sh

# Домен сайту Vaporka не має збігатися з промо-доменом: nginx про дубль
# server_name лише попереджає, і запити мовчки йдуть у перший блок.
# Перевіряємо ДО збірки й заміни контейнерів: робочий стан ще не змінено.
SITE_HOST="$(python3 ./domain_config.py site --env "$ENV_FILE")"
if [[ -n "$SITE_HOST" ]] && "${COMPOSE[@]}" run --rm --no-deps --pull never -T --entrypoint grep nginx \
        -rqswF "$SITE_HOST" /etc/nginx/promo.d 2>/dev/null; then
    echo "ПОМИЛКА: SITE_DOMAIN ${SITE_HOST} уже підключений як промо-домен. Відʼєднайте його в панелі або змініть SITE_DOMAIN." >&2
    [[ -f "$ROLLBACK_DIR/app.conf" ]] && cp "$ROLLBACK_DIR/app.conf" nginx/generated/app.conf
    exit 1
fi

echo "==> Збірка образів (поточні сервіси ще працюють)"
"${COMPOSE[@]}" build

# Smoke нового backend image ДО міграцій і ДО заміни контейнерів.
echo "==> Перевірка нового backend image"
"${COMPOSE[@]}" run --rm --no-deps -T api python -m shop.preflight
# Регресія PostgreSQL ENUM/VARCHAR має падати ДО зупинки старих API і worker.
echo "==> Перевірка SQL міграції завершених замовлень"
"${COMPOSE[@]}" run --rm --no-deps -T api python qa/qa_migration_enum_backfill.py

CATALOG_BREAKING_UPGRADE=0
BROADCAST_QUEUE_UPGRADE=0

rollback_core_runtime() {
    if [[ "$CATALOG_BREAKING_UPGRADE" == 1 || "$BROADCAST_QUEUE_UPGRADE" == 1 ]]; then
        echo "Каталог або черга розсилок уже перейшли на нову схему. Повернення старих образів потребує відновлення резервної копії БД; автоматичний runtime rollback пропущено." >&2
        return
    fi
    echo "==> Основний реліз не пройшов health gate. Rollback CORE runtime..." >&2
    if [[ -f "$ROLLBACK_DIR/images.tsv" ]]; then
        while IFS=$'\t' read -r svc sha ref; do
            # Promo має власну фазу і не бере участі в core rollback.
            [[ "$svc" == "promo-controller" ]] && continue
            [[ -n "$sha" && -n "$ref" ]] || continue
            docker tag "$sha" "$ref" >/dev/null 2>&1 || true
        done < "$ROLLBACK_DIR/images.tsv"
        "${COMPOSE[@]}" up -d --no-deps --force-recreate api bot scheduler maintenance dashboard miniapp vapora-website || true
        # nginx завжди пересоздаємо ПІСЛЯ повернення API, щоб він резолвив актуальну IP.
        "${COMPOSE[@]}" up -d --no-deps --force-recreate nginx || true
    fi
    if [[ -f "$ROLLBACK_DIR/app.conf" ]]; then
        cp "$ROLLBACK_DIR/app.conf" nginx/generated/app.conf
        "${COMPOSE[@]}" exec -T nginx nginx -t >/dev/null 2>&1 && "${COMPOSE[@]}" exec -T nginx nginx -s reload >/dev/null 2>&1 || true
    fi
    echo "Core rollback виконано наскільки можливо. Promo-система не перезапускалась. Бекап БД: deploy/data/backups; metadata: $ROLLBACK_DIR" >&2
}

echo "==> ФАЗА 1/6: базові сервіси (PostgreSQL + Redis)"
"${COMPOSE[@]}" up -d db redis

wait_service_healthy() {
    local svc="$1"; local attempts="${2:-45}"
    local cid status
    for _ in $(seq 1 "$attempts"); do
        cid="$("${COMPOSE[@]}" ps -q "$svc" 2>/dev/null || true)"
        if [[ -n "$cid" ]]; then
            status="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$cid" 2>/dev/null || true)"
            [[ "$status" == "healthy" || "$status" == "running" ]] && return 0
        fi
        sleep 2
    done
    echo "$svc не став healthy" >&2
    "${COMPOSE[@]}" logs --tail=100 "$svc" >&2 || true
    return 1
}

wait_service_healthy db 45 || exit 1
wait_service_healthy redis 45 || exit 1

echo "==> ФАЗА 2/6: міграції БД"
# Міграції йдуть тільки після healthy DB. Перехід категорій змінює старий API.
CATALOG_BREAKING_UPGRADE="$("${COMPOSE[@]}" run --rm --no-deps -T api python -m shop.catalog_upgrade)"
if [[ "$CATALOG_BREAKING_UPGRADE" == 1 ]]; then
    if [[ "$BACKUP_CREATED" != 1 ]]; then
        echo "Перехід каталогу зупинено: спочатку потрібен успішний бекап поточної БД." >&2
        exit 1
    fi
    echo "==> Перехід каталогу: зупиняємо старі API, бот і scheduler до міграції"
    "${COMPOSE[@]}" stop api bot scheduler
fi
# Old broadcast workers do not use leases: never overlap them with the new queue.
BROADCAST_QUEUE_UPGRADE="$("${COMPOSE[@]}" run --rm --no-deps -T api python -m shop.broadcast_upgrade)"
if [[ "$BROADCAST_QUEUE_UPGRADE" == 1 ]]; then
    if [[ "$BACKUP_CREATED" != 1 ]]; then
        echo "Перехід черги розсилок зупинено: спочатку потрібен успішний бекап БД." >&2
        exit 1
    fi
    echo "==> Перехід черги розсилок: зупиняємо старі API і scheduler до міграції"
    "${COMPOSE[@]}" stop api scheduler
fi
if ! "${COMPOSE[@]}" run --rm migrate; then
    echo "ПОМИЛКА: міграції БД не завершено — API / dashboard / promo НЕ оновлюємо." >&2
    echo "Не запускайте старі розсильники вручну: попередня міграція черги могла вже зафіксуватись у PostgreSQL." >&2
    echo "Виправте код міграції та повторіть bash deploy/deploy.sh; до цього перевірте ревізію БД." >&2
    "${COMPOSE[@]}" run --rm --no-deps -T api alembic current >&2 || true
    exit 1
fi

echo "==> ФАЗА 3/6: API"
# Каталоги даних — користувачу застосунку (APP_UID) до старту API і виконавців.
# Сервіси нижче стартують з --no-deps, тож залежність data-init у compose тут
# не спрацювала б: запускаємо крок явно. Без нього каталог, створений від root
# (deploy через sudo), лишав планувальник, бот і maintenance без heartbeat.
if ! "${COMPOSE[@]}" run --rm --no-deps data-init; then
    echo "data-init не зміг віддати каталоги даних користувачу застосунку" >&2
    exit 1
fi
# API запускаємо окремо. Якщо він не піднявся — деплой ЗУПИНЯЄТЬСЯ ДО nginx/promo.
"${COMPOSE[@]}" up -d --no-deps api

api_ok=0
for i in $(seq 1 60); do
    cid="$("${COMPOSE[@]}" ps -q api 2>/dev/null || true)"
    if [[ -n "$cid" ]] && docker inspect -f '{{.State.Running}}' "$cid" 2>/dev/null | grep -q true; then
        if "${COMPOSE[@]}" exec -T api python -c "import urllib.request; r=urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3); raise SystemExit(0 if r.status==200 else 1)" >/dev/null 2>&1; then
            api_ok=1
            break
        fi
    fi
    sleep 2
done

if [[ "$api_ok" != 1 ]]; then
    echo "API не пройшов health-check. Основні web/promo сервіси НЕ оновлювались." >&2
    "${COMPOSE[@]}" logs --tail=150 api >&2 || true
    rollback_core_runtime
    exit 1
fi

echo "    API health: OK"

echo "==> ФАЗА 4/6: основні застосунки"
# Ці сервіси запускаємо лише після здорового API.
"${COMPOSE[@]}" up -d --no-deps dashboard miniapp bot scheduler maintenance certbot
# Сайт Vaporka — статичний nginx. Його збій не відкочує магазин: перевіряється
# окремо в кінці (check-public-routes.py --site) і лише попереджає.
"${COMPOSE[@]}" up -d --no-deps vapora-website || echo "УВАГА: контейнер сайту Vaporka не запустився" >&2

# Bot/scheduler не мають HTTP health endpoint, тому тут перевіряємо, що вони не
# завершилися одразу після старту. Dashboard/miniapp мають просто бути running.
for svc in dashboard miniapp bot scheduler maintenance; do
    cid="$("${COMPOSE[@]}" ps -q "$svc" 2>/dev/null || true)"
    if [[ -z "$cid" ]] || ! docker inspect -f '{{.State.Running}}' "$cid" 2>/dev/null | grep -q true; then
        echo "$svc не запущений після оновлення" >&2
        "${COMPOSE[@]}" logs --tail=100 "$svc" >&2 || true
        rollback_core_runtime
        exit 1
    fi
done

# «Контейнер running» ще не означає «працює»: планувальник і maintenance мають
# подати heartbeat (той самий, за яким панель показує «Стан модулів»).
# Без планувальника не стартують заплановані розсилки й нічні копії.
echo "    Чекаю heartbeat планувальника, maintenance і бота"
workers_state() {
    "${COMPOSE[@]}" exec -T api python -c "from shop.worker_health import states; s=states(); print(' '.join(k for k,v in s.items() if v['running']))" 2>/dev/null || true
}
alive=""
for attempt in $(seq 1 45); do
    alive="$(workers_state)"
    [[ " $alive " == *" scheduler "* && " $alive " == *" maintenance "* && " $alive " == *" bot "* ]] && break
    sleep 2
done
for svc in scheduler maintenance; do
    if [[ " $alive " != *" $svc "* ]]; then
        echo "$svc запущений, але не подає heartbeat за 90 с" >&2
        "${COMPOSE[@]}" exec -T api python -c "from shop.services.module_status import heartbeat_problem; print(heartbeat_problem() or '')" >&2 || true
        "${COMPOSE[@]}" logs --tail=80 "$svc" >&2 || true
        rollback_core_runtime
        exit 1
    fi
done
if [[ " $alive " != *" bot "* ]]; then
    # Бот залежить від Telegram API; його недоступність не має відкочувати магазин.
    echo "УВАГА: бот запущений, але ще не подав heartbeat (перевірте BOT_TOKEN і доступ до Telegram)" >&2
    "${COMPOSE[@]}" logs --tail=40 bot >&2 || true
else
    echo "    Heartbeat: планувальник, maintenance і бот працюють"
fi

echo "==> ФАЗА 5/6: nginx основного сайту"
# ВАЖЛИВО: nginx запускається/пересоздається ПІСЛЯ API. Це гарантує, що
# proxy_pass api:8000 резолвиться на актуальний контейнер, а не на стару IP.
# Перевіряємо повний конфіг (ELFAR + промо + ACCORD) у тимчасовому контейнері:
# битий vhost ACCORD не має покласти nginx, через який працює ELFAR.
if ! bash ./shared-edge.sh nginx-test; then
    rollback_core_runtime
    exit 1
fi
"${COMPOSE[@]}" up -d --no-deps --force-recreate nginx

nginx_core_ok=0
for i in $(seq 1 30); do
    if "${COMPOSE[@]}" exec -T nginx wget -q -T 5 -O /dev/null http://127.0.0.1:8080/__deploy_api_health 2>/dev/null; then
        nginx_core_ok=1
        break
    fi
    sleep 2
done
if [[ "$nginx_core_ok" != 1 ]]; then
    echo "Внутрішній nginx→API маршрут не пройшов health-check після recreate" >&2
    "${COMPOSE[@]}" exec -T nginx wget -S -T 5 -O /dev/null http://127.0.0.1:8080/__deploy_api_health >&2 || true
    "${COMPOSE[@]}" logs --tail=120 nginx api >&2 || true
    rollback_core_runtime
    exit 1
fi

# Перевіряємо саме nginx-маршрут головного сайту, окремо від будь-якого promo Host.
# PUBLIC_URL використовується тільки для Host основної системи.
MAIN_HOST="$(python3 "./domain_config.py" primary --env "$ENV_FILE")"

if [[ -n "$MAIN_HOST" ]]; then
    # Локальний TLS без зовнішнього DNS/HTTP-редиректу. Host обирає основний
    # vhost. Перевірка довіри сертифіката вимкнена ТІЛЬКИ для loopback probe:
    # render-nginx може створити тимчасовий self-signed cert при bootstrap.
    core_route_ok=0
    for i in $(seq 1 20); do
        if "${COMPOSE[@]}" exec -T nginx wget -q -T 5 --no-check-certificate --header="Host: $MAIN_HOST" -O /dev/null https://127.0.0.1/api/health 2>/dev/null; then
            core_route_ok=1; break
        fi
        sleep 2
    done
    if [[ "$core_route_ok" != 1 ]]; then
        echo "Основний nginx route ($MAIN_HOST) не віддає /api/health" >&2
        "${COMPOSE[@]}" exec -T nginx wget -S -T 5 --no-check-certificate --header="Host: $MAIN_HOST" -O /dev/null https://127.0.0.1/api/health >&2 || true
        "${COMPOSE[@]}" logs --tail=120 nginx api >&2 || true
        rollback_core_runtime
        exit 1
    fi
    echo "    Main route health ($MAIN_HOST): OK"
else
    echo "    PUBLIC_URL не заданий — Host-перевірку головного домену пропущено; internal nginx→API: OK"
fi

# Catch historic-host 444/Cloudflare 520 and a broken storefront asset before declaring success.
public_routes_ok=0
for attempt in 1 2 3 4 5; do
    if python3 "./check-public-routes.py" --env "$ENV_FILE"; then public_routes_ok=1; break; fi
    sleep 2
done
if [[ "$public_routes_ok" != 1 ]]; then
    echo "Основні/старі домени або вітрина не пройшли health gate." >&2
    rollback_core_runtime
    exit 1
fi

# Сайт Vaporka: окремий домен і сертифікат, тож його збій лише попереджає.
if [[ -n "$SITE_HOST" ]]; then
    if python3 "./check-public-routes.py" --env "$ENV_FILE" --site; then
        :
    else
        echo "УВАГА: сайт ${SITE_HOST} не пройшов перевірку. Магазин і ACCORD не відкочувались." >&2
        echo "       Сертифікат сайту: bash deploy/site-cert.sh" >&2
    fi
fi

# ACCORD не відкочує ELFAR, але його недоступність видно в цьому ж виводі.
bash ./shared-edge.sh verify || echo "    ELFAR здоровий; ACCORD перевірте окремо (див. попередження вище)" >&2

echo "==> ФАЗА 6/6: промо-система"
# Promo-controller стартує ОСТАННІМ і не є умовою здоров'я основної системи.
# Він має власний health-check і окремі server_name для кожного промо-домену.
"${COMPOSE[@]}" up -d --no-deps promo-controller
promo_ok=0
for i in $(seq 1 30); do
    cid="$("${COMPOSE[@]}" ps -q promo-controller 2>/dev/null || true)"
    if [[ -n "$cid" ]]; then
        status="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$cid" 2>/dev/null || true)"
        if [[ "$status" == "healthy" ]]; then promo_ok=1; break; fi
    fi
    sleep 2
done

if [[ "$promo_ok" != 1 ]]; then
    echo "УВАГА: основна система здорова, але Promo Controller не пройшов health-check." >&2
    echo "Промо ізольовано від основного сайту; full deploy не відкочується через promo-помилку." >&2
    "${COMPOSE[@]}" logs --tail=120 promo-controller >&2 || true
else
    echo "    Promo Controller health: OK"
fi

# Після promo-controller робимо фінальну перевірку API, щоб promo-фаза не могла
# непомітно зачепити основу.
if ! "${COMPOSE[@]}" exec -T api python -c "import urllib.request; r=urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3); raise SystemExit(0 if r.status==200 else 1)" >/dev/null 2>&1; then
    echo "КРИТИЧНО: API перестав бути healthy після promo-фази." >&2
    "${COMPOSE[@]}" logs --tail=120 api promo-controller nginx >&2 || true
    rollback_core_runtime
    exit 1
fi

echo "==> Фінальний API health: OK"

# Smoke-тест: чи магазин справді працює (воркери, каталог, панель, Нова пошта).
# Збій не відкочує реліз — маршрути й API вже пройшли перевірку вище, — але
# надсилає сповіщення в адмінський канал і видно у виводі деплою.
bash ./smoke.sh || echo "УВАГА: smoke-тест знайшов проблеми (див. вище); реліз не відкочено." >&2

echo "==> API здоровий; rollback images можна прибрати при наступному успішному релізі"
# Prune лише ПІСЛЯ health gate; rollback-теги не видаляються prune -f.
# Лише «висячі» образи цього проєкту: на сервері є ще ACCORD NICHE, і його
# образи цей деплой не чіпає.
docker image prune -f --filter "label=com.docker.compose.project=deploy" >/dev/null || true

echo "Готово. Статус:"
"${COMPOSE[@]}" ps
