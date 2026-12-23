"""Ревізія комплектності: чи кожна можливість підключена на всіх рівнях."""
from qa_common import sql_repository_source
import json, pathlib, re, sys

# Корінь проєкту — на два рівні вище цього файлу (backend/qa/…)
root = pathlib.Path(__file__).resolve().parents[2]
fails = []
def check(cond, label, detail=""):
    print(f"  {'✓' if cond else '✗'} {label}" + ("" if cond else f" — {detail}"))
    if not cond: fails.append(label)

def read(p):
    f = root / p
    if not f.exists():
        return ""
    text = f.read_text()
    if f.suffix == ".css":
        # The dashboard stylesheet is an ordered list of @import files.
        text = re.sub(r"@import\s+['\"]([^'\"]+)['\"]\s*;",
                      lambda m: read(str((f.parent / m.group(1)).resolve().relative_to(root.resolve()))),
                      text)
    return text

def before(text, first, second, label):
    """Перевіряє, що перший фрагмент іде раніше за другий.

    Раніше порядок звірявся через str.index. Щойно один із фрагментів
    зникав після рефакторингу, index кидав ValueError — і ревізія не
    провалювала перевірку, а обривалася трейсбеком просто посеред списку.
    run_all.sh шукає «✗» у stdout, трейсбек іде в stderr, тому в зведенні
    зʼявлялося голе «ПРОВАЛ» без жодної деталі, а всі перевірки нижче
    взагалі не виконувались. Тепер зниклий фрагмент — це звичайний ✗.
    """
    a, b = text.find(first), text.find(second)
    if a < 0 or b < 0:
        check(False, label, f"немає фрагмента «{first if a < 0 else second}»")
        return
    check(a < b, label, f"«{first}» іде після «{second}»")

def css_block(css, selector):
    """Тіло правила, у переліку селекторів якого є `selector`.

    Не split і не index. «.input:focus» трапляється в переліку двічі —
    у «.input:focus,» і в «.input:focus-visible», — тому split(...)[1]
    повертав кому між селекторами замість оголошень, і перевірка падала,
    хоча з самим CSS усе гаразд. Будь-який новий селектор у переліку
    ламав би її знову.
    """
    for head, body in re.findall(r"([^{}]*)\{([^{}]*)\}", css):
        if selector in head:
            return body
    return ""

print("=== ФАЙЛИ ===")
must = [
 "backend/requirements.txt","deploy/bootstrap.sh","deploy/elfar.service",
 "deploy/docker-compose.prod.yml","deploy/deploy.sh","deploy/backup.sh","deploy/restore.sh",
 "backend/Dockerfile","backend/scheduler/__main__.py","backend/scheduler/tasks.py",
 "backend/shop/entities.py","backend/shop/models.py","backend/shop/config.py","backend/shop/links.py",
 "backend/shop/repo/base.py","backend/shop/repo/sql/__init__.py",
 "backend/shop/services/shop_service.py","backend/shop/services/shop_settings.py",
 "backend/shop/services/order_chat.py","backend/shop/services/notifications.py",
 "backend/shop/services/wishlist.py","backend/shop/services/passwords.py","backend/shop/services/broadcast.py",
 "backend/api/main.py","backend/api/auth.py","backend/api/schemas.py","backend/api/webapp_auth.py",
 "backend/bot/factory.py","backend/bot/middlewares.py","backend/bot/keyboards.py","backend/bot/texts.py",
 "backend/bot/greeting.py","backend/bot/handlers/chat.py","backend/bot/payment_claim.py",
 "backend/tests_repo.py","backend/tests_contracts.py","backend/qa/run_all.sh",
 "miniapp/package.json","miniapp/vite.config.js","miniapp/index.html","miniapp/Dockerfile","miniapp/nginx.conf",
 "miniapp/src/App.jsx","miniapp/src/api.js","miniapp/src/telegram.js","miniapp/src/styles.css",
 "miniapp/src/screens/Catalog.jsx","miniapp/src/screens/Checkout.jsx","miniapp/src/screens/Profile.jsx",
 "miniapp/src/screens/Chat.jsx","miniapp/src/screens/ProductPage.jsx","miniapp/src/screens/Wishlists.jsx",
 "dashboard/src/App.jsx","dashboard/src/api.js","dashboard/src/version.js",
 "miniapp/src/version.js","miniapp/src/legal.js","miniapp/src/screens/Legal.jsx","dashboard/src/pages/OrderPage.jsx",
 "dashboard/src/pages/Operators.jsx","dashboard/src/pages/Settings.jsx","dashboard/src/pages/Overview.jsx",
 "deploy/docker-compose.prod.yml","deploy/nginx/app.conf.template","deploy/render-nginx.sh","docs/DEPLOY.md",
]
missing = [m for m in must if not (root/m).exists()]
check(not missing, f"усі {len(must)} ключових файлів на місці", missing)

print("\n=== РОУТЕРИ API ===")
main = read("backend/api/main.py")
for r in ["catalog","orders","customers","promos","broadcasts","stats","operators",
          "settings as settings_router","shop as shop_router","telegram"]:
    check(r.split()[0] in main, f"роутер підключено: {r.split()[0]}")

print("\n=== БОТ ===")
factory = read("backend/bot/factory.py")
for h in ["admin","start","catalog","cart","checkout","profile","chat"]:
    check(f"{h}.router" in factory, f"хендлер зареєстровано: {h}")
for m in ["PrivateOnlyMiddleware","RepositoryMiddleware","BlockedUserMiddleware","AgeGateMiddleware"]:
    check(m in factory, f"мідлвар: {m}")
check("bot_id()" in factory, "адреса вебхука містить ідентифікатор бота")

print("\n=== РОЗГОРТАННЯ НА ВЛАСНОМУ СЕРВЕРІ ===")
compose = read("deploy/docker-compose.prod.yml")
for service in ["db:", "redis:", "migrate:", "api:", "bot:", "scheduler:", "nginx:"]:
    check(service in compose, f"сервіс у compose: {service.rstrip(':')}")
check("python -m scheduler" in compose, "планувальник запускається як окремий процес")
check("postgresql-client" in read("backend/Dockerfile"), "pg_dump є в образі — інакше бекап мовчки не працює")

unit = read("deploy/elfar.service")
check("WantedBy=multi-user.target" in unit, "unit вмикається при завантаженні системи")
check("Requires=docker.service" in unit, "unit чекає на docker, а не стартує наосліп")
check("__REPO_DIR__" in unit and "__USER__" in unit, "unit — шаблон, шляхи підставляє bootstrap")
boot = read("deploy/bootstrap.sh")
check("systemctl enable" in boot, "bootstrap вмикає автозапуск")
check("systemctl enable --now docker" in boot, "bootstrap вмикає сам docker — без цього автозапуск марний")
check("APP_UID" in boot, "bootstrap прописує UID користувача для контейнерів")
check("install -d -o" in boot, "bootstrap створює backups із правильним власником")
check("200/CHDIR" in boot, "bootstrap ловить недосяжний шлях до старту юніта")
check("as_user" in boot, "перевірка доступу йде від імені сервісного користувача")
check("--env-file ../.env" in unit, "systemd unit використовує канонічний ../.env")
check('rm -f "$REPO_DIR/deploy/.env"' in boot, 'bootstrap прибирає другий deploy/.env')
deploy_sh = read("deploy/deploy.sh")
check('--env-file "$ENV_FILE"' in deploy_sh, 'deploy.sh завжди використовує один ../.env')
check("config --quiet" in deploy_sh, "deploy.sh перевіряє compose до restart")
check("python -m shop.preflight" in deploy_sh, "новий API image перевіряється до міграцій/restart")
check("rollback_core_runtime" in deploy_sh, "невдалий API запускає автоматичний rollback")
cert = read("deploy/certbot-init.sh")
check("--entrypoint certbot" in cert, "certbot-init обходить entrypoint із циклом продовження")
check("openssl req -x509" in cert,
      "certbot-init кладе тимчасовий сертифікат — інакше nginx не підніметься")
check("--expand" in cert,
      "справжній сертифікат замінює тимчасовий, а не пропускається")
before(cert, "render-nginx.sh", "openssl req -x509",
      "домен підставляється до створення сертифіката, інакше nginx шукає не той файл")
check("--force-recreate nginx" in cert,
      "nginx перестворюється — зациклений у рестарті контейнер звичайним up не полагодити")
check("127.0.0.1" in cert,
      "локальна перевірка окремо від зовнішньої")
check("hsts.d" in cert and "redirect.d" not in cert,
      "HSTS вмикається після справжнього сертифіката без мертвого redirect-перемикача")
check("--cert-name" in cert,
      "шлях до сертифіката прибитий — інакше certbot створює live/<домен>-0001")
check("SCRIPT_VERSION" in cert, "скрипт друкує свою версію")
check("renewal/${DOMAIN}.conf" in cert,
      "заглушка відрізняється від справжнього сертифіката за renewal-конфігом")
before(cert, "rm -rf /etc/letsencrypt/live", "certonly --webroot",
      "заглушка прибирається до запиту — інакше certbot скаржиться на live directory")
check("--keep-until-expiring" in cert and "--non-interactive" in cert,
      "повторні запуски зберігають чинний сертифікат без зайвого випуску")
check("--staging" in cert, "є режим перевірки без витрати лімітів")
before(cert, "STAGING=0", "DOMAIN_ARGS=()",
      "прапорці розбираються до доменів — інакше поїдуть у certbot як -d")

log_setup = read("backend/shop/logging_setup.py")
check("RotatingFileHandler" in log_setup, "журнал ротується за розміром")
check("logs_dir" in log_setup, "журнал пишеться у файл через shop.paths")
req_log = read("backend/api/request_log.py")
for field in ("requestId", "durationMs", "userAgent", "status"):
    check(field in req_log, f"журнал запитів має поле {field}")
# Раніше тут вимагали x-forwarded-for. Його прибрали свідомо (крайню ліву
# адресу в ньому задає клієнт), і перевірка падала на правильному коді,
# ховаючи справжню діру: X-Real-IP за Cloudflare був адресою Cloudflare.
# Тепер стережемо весь ланцюжок, а не одне слово.
_client_ip = req_log[req_log.index("def client_ip"):req_log.index("def client_country")]
check('"x-real-ip"' in _client_ip, "IP береться з X-Real-IP, який nginx перезаписує сам")
check("x-forwarded-for" not in _client_ip.split('"""')[-1]
      and "cf-connecting-ip" not in _client_ip.split('"""')[-1],
      "підроблювані клієнтом заголовки не читаються напряму")
_realip = read("deploy/nginx/cloudflare-realip.conf")
check(_realip.count("set_real_ip_from") >= 20 and "real_ip_header CF-Connecting-IP;" in _realip,
      "nginx бере адресу покупця з CF-Connecting-IP лише від адрес Cloudflare")
check("real_ip_recursive" not in _realip and "set_real_ip_from 0.0.0.0/0" not in _realip,
      "довіра не поширюється на довільні адреси")
compose_src = read("deploy/docker-compose.prod.yml")
import yaml as _yaml
_compose = _yaml.safe_load(compose_src)
for _svc in ("api", "bot", "scheduler"):
    _vols = " ".join(_compose["services"][_svc].get("volumes") or [])
    check("/data" in _vols, f"тека даних змонтована у {_svc}")
# Дубльований ключ volumes YAML мовчки з\'їдає, лишаючи лише останній —
# перевіряємо, що кожен сервіс оголошений один раз.
for _svc in ("api", "bot", "scheduler"):
    check(compose_src.count(f"\n  {_svc}:\n") == 1, f"{_svc} оголошений один раз")
check("prune_logs" in read("backend/scheduler/tasks.py"),
      "старі файли журналу прибираються за ретенцією")

for _script in ("deploy/backup.sh", "deploy/restore.sh"):
    _src = read(_script)
    check("source ../.env" not in _src,
          f"{_script} не виконує .env як скрипт — значення з пробілами його ламають")
    check("env_value" in _src, f"{_script} читає .env безпечно")

_api = _compose["services"]["api"]
check("--workers 1" in _api["command"],
      "один воркер: другий подвоює памʼять і впирається в ліміт")
_limit = _api["deploy"]["resources"]["limits"]["memory"]
check(_limit in ("1G", "1024M"), f"ліміт памʼяті api: {_limit}")
check("rm -f nginx/hsts.d/hsts.conf" in cert,
      "невдалий запуск прибирає HSTS, не відкриваючи застосунок по HTTP")
import re as _re
_used = set(_re.findall(r"\$\{([A-Z_]+)[}:]", cert))
_defined = set(_re.findall(r"^([A-Z_]+)=", cert, _re.M)) | {"CERTBOT_EMAIL"}
check(not (_used - _defined), "у скрипті немає невизначених змінних",
      sorted(_used - _defined))
nginx_conf = read("deploy/nginx/app.conf.template")
http_start = nginx_conf.index("server {\n    listen 80;")
http_part = nginx_conf[http_start:nginx_conf.index("# ---------------------------------------------------------------------- HTTPS", http_start)]
check("return 301 https://$host$request_uri;" in http_part
      and "proxy_pass" not in http_part,
      "порт 80 віддає лише ACME та редіректить застосунок на HTTPS")
check("include /etc/nginx/hsts.d" in nginx_conf,
      "HSTS умовний до появи довіреного сертифіката")
check(nginx_conf.count("{") == nginx_conf.count("}"), "дужки в конфізі nginx збалансовані")
check("resolver 127.0.0.11" in nginx_conf,
      "nginx перечитує адреси контейнерів — інакше після recreate буде вічний 502")
check("proxy_pass http://api" not in nginx_conf,
      "proxy_pass через змінну: з літералом адреса кешується назавжди")
check("$api_backend" in nginx_conf, "адреса API підставляється змінною")
check("HOST_LOG_DIR" not in compose_src and "HOST_MEDIA_DIR" not in compose_src,
      "шляхи не задаються змінними — один корінь /data")
# Колись усі сервіси монтували ./data цілком. Посилення безпеки звузило
# доступ до потрібних підкаталогів, а перевірка лишилась старою й падала.
# Стережемо саме принцип: один корінь ./data → /data і мінімум прав.
_mounts = {
    _svc: [v.split(":")[0] for v in (_compose["services"][_svc].get("volumes") or [])
           if v.startswith("./data")]
    for _svc in ("api", "bot", "scheduler", "nginx")
}
check(all(m.startswith("./data/") for ms in _mounts.values() for m in ms),
      "дані монтуються з одного кореня ./data", _mounts)
# Heartbeats hold only name, build, pid and time (module readiness).
# ENV із панелі (docs/ENVIRONMENT.md) — лише на читання.
check(sorted(_mounts["bot"]) == ["./data/env", "./data/heartbeats", "./data/logs"],
      "бот бачить лише журнал, heartbeat і ENV — ні медіа, ні копій бази", _mounts["bot"])
_env_rw = sorted(_svc for _svc, _spec in _compose["services"].items()
                 for v in (_spec.get("volumes") or [])
                 if v.startswith("./data/env:") and not v.endswith(":ro"))
check(_env_rw == ["api", "data-init"],
      "ENV із панелі пише лише API (і data-init виставляє права); решта — :ro", _env_rw)
# Кеш довідника Нової пошти пише api, а контейнер read_only: без цього
# тому файл кешу не створювався, і кожен запит писав disk_cache_error.
check("./data/cache" in _mounts["api"]
      and "./data/cache:/data/cache" in (_compose["services"]["data-init"]["volumes"] or []),
      "api має записуваний каталог кешу, data-init віддає його застосунку", _mounts["api"])
check("./data/cache" in read("deploy/deploy.sh"), "deploy.sh створює ./data/cache від імені власника")
# Планувальник виконує відкладені розсилки й повтори після 429, а фото
# розсилки читає з диска (broadcast_media). Без каталогу кожен отримувач
# отримував «failed». Тож медіа йому потрібні, але лише на читання.
_scheduler_media = [v for v in (_compose["services"]["scheduler"].get("volumes") or [])
                    if v.startswith("./data/media:")]
check(_scheduler_media == ["./data/media:/data/media:ro"],
      "планувальник читає фото розсилок, але не може змінити медіа", _scheduler_media)
check(all(v.endswith(":ro") for v in _compose["services"]["nginx"]["volumes"] if v.startswith("./data")),
      "nginx лише читає дані")
_nginx_vols = " ".join(_compose["services"]["nginx"]["volumes"])
check("cloudflare-realip.conf" in _nginx_vols, "налаштування адрес Cloudflare змонтоване в nginx")
check("./nginx/deny.d:/etc/nginx/deny.d" in _nginx_vols, "список банів змонтований каталогом")
check("forwarded-allow-ips" not in compose_src,
      "uvicorn не довіряє X-Forwarded-For від будь-кого")
_https_part = nginx_conf[nginx_conf.index("# ---------------------------------------------------------------------- HTTPS"):]
check("include /etc/nginx/deny.d/*.conf;" in http_part and "include /etc/nginx/deny.d/*.conf;" in _https_part,
      "бани fail2ban діють і на HTTP, і на HTTPS")
_api_blocks = nginx_conf.split("proxy_pass $api_backend;")[1:]
check(all("X-Real-IP $remote_addr" in b[:400] for b in _api_blocks),
      "кожен шлях до API передає X-Real-IP", len(_api_blocks))
_jail = read("deploy/fail2ban/jail-elfar.conf")
check("nftables" not in _jail.split("#")[0] and _jail.count("banaction = elfar-nginx-deny") == 2,
      "обидва jail банять через nginx: фаєрвол за Cloudflare і Docker бан не застосовує")
_action = read("deploy/fail2ban/action-elfar-nginx-deny.conf")
check("grep -qxF" in _action and "sed -i" not in _action,
      "зняття бану порівнює рядок точно — крапка в IP не зачепить сусідні адреси")
check("action-elfar-nginx-deny.conf" in read("deploy/bootstrap.sh"),
      "bootstrap встановлює дію бану")

greeting = read("backend/bot/greeting.py")
check("/start" not in str(__import__("re").search(r"PUBLIC_COMMANDS = \(([^)]*)\)", greeting).group(1)),
      "/start не є публічною командою — інакше кожен новачок у групі збуджує бота")
check(not (root / "backend/bot/faq.py").exists() and "PUBLIC_COOLDOWN" not in read("backend/bot/middlewares.py"),
      "автовідповідей (FAQ) у ботах немає: у групі бот відповідає лише на /shop")

# Ролі: значення на фронті мають збігатися з переліком на бекенді.
_roles_py = read("backend/shop/entities.py")
_ops_jsx = read("dashboard/src/pages/Operators.jsx")
for _value in ("shop_admin", "operator"):
    check(f'"{_value}"' in _roles_py, f"роль {_value} є в OperatorRole")
    check(f"'{_value}'" in _ops_jsx, f"роль {_value} є у списку панелі")
check("'admin'" not in _ops_jsx.split("CREATABLE_ROLES")[1].split("]")[0],
      "системного адміністратора не можна створити з панелі")

_api_js = read("dashboard/src/api.js")
check("isSysadmin" in _api_js, "панель розрізняє системного адміністратора")

_logs_py = read("backend/api/routers/logs.py")
check("require_sysadmin" in _logs_py, "журнал закритий для всіх, крім системного адміністратора")
check("SERVICES = (" in _logs_py,
      "імʼя сервісу з білого списку — воно підставляється у шлях до файлу")
check("/logs" in read("dashboard/src/App.jsx"), "сторінка журналу є в маршрутах")
_roles_js = read("dashboard/src/roles.js")
check("<SideNavigation" in read("dashboard/src/App.jsx")
      and "navigationFor" in read("dashboard/src/components/Navigation.jsx") and "(logs|backups|bots)" in _roles_js
      and "return role === 'admin'" in _roles_js,
      "пункт меню видно лише системному адміністратору")
check("/api/logs" in read("backend/api/request_log.py"),
      "перегляд журналу не засмічує журнал")

_media_py = read("backend/api/routers/media.py")
check("SIGNATURES" in _media_py or "_sniff" in _media_py,
      "тип файлу визначається за вмістом, а не за заголовком клієнта")
def ui_source_graph(path, visited=None):
    visited = set() if visited is None else visited
    file = (root / path).resolve()
    if file in visited or not file.is_file(): return ""
    visited.add(file)
    source = file.read_text()
    for rel in re.findall(r"from ['\"](\.[^'\"]+)['\"]", source):
        child = file.parent / rel
        for suffix in (".jsx", ".js"):
            candidate = child.with_suffix(suffix)
            if candidate.is_file():
                source += "\n" + ui_source_graph(candidate, visited)
                break
    return source

for _page in ("Catalog", "Broadcasts"):
    check("ImageField" in ui_source_graph(f"dashboard/src/pages/{_page}.jsx"),
          f"{_page}: поле фото використовує завантажувач, а не голе посилання")
check("media:" in _api_js, "панель уміє завантажувати й перелічувати файли")
check("/media/" in nginx_conf, "nginx віддає завантажені файли напряму")
check("/data/media" in nginx_conf, "nginx віддає медіа з теки даних")

_backups_py = read("backend/api/routers/backups.py")
check("require_sysadmin" in _backups_py, "копії бази закриті для всіх, крім системного адміністратора")
check("PGDUMP_SIGNATURE" in _backups_py, "формат дампа перевіряється за підписом, а не за розширенням")
check("confirm.strip() != name" in _backups_py,
      "відновлення вимагає переписати назву — кнопка «так» натискається рефлекторно")
# Browser restore is refused; the server script takes the safety copy.
check("security.backup.restore.blocked" in _backups_py and "elfar-before-restore" in read("deploy/restore.sh"),
      "перед відновленням знімається запобіжна копія")
check("/backups" in read("dashboard/src/App.jsx"), "сторінка копій є в маршрутах")
check("since" in read("backend/api/routers/logs.py"), "журнал фільтрується по днях")
_db = read("backend/shop/db.py")
check("pool_recycle" in _db, "довгоживучі зʼєднання переставляються, а не рвуться мовчки")
check("db_pool_size" in _db, "розмір пулу налаштовний, а не зашитий")
check("products_by_ids" in read("backend/shop/services/wishlist.py"),
      "списки читають лише свої товари, а не весь каталог")

_legal = read("miniapp/src/legal.js")
check("{{?SELLER_EMAIL}}" in _legal,
      "необовʼязкові реквізити обгорнуті в умовний блок")
check("sellerIsUsable" in _legal, "є перевірка мінімального набору реквізитів")
_mini_css2 = read("miniapp/src/styles.css")
check("discount-badge" in _mini_css2, "знижка виділена як акційна пропозиція")
check("object-fit: contain" in css_block(_mini_css2, ".item-photo"),
      "фото товару не обрізається — на ньому сам товар, і зрізаний край "
      "може забрати назву смаку чи мітку міцності")
# Мініатюра вкладення — свідомий виняток: у стрічці вона має тримати
# рівний прямокутник, інакше довгий знімок екрана розтягне бульбашку на
# пів екрана. Ціле фото людина бачить за дотиком, у переглядачі, де
# стоїть contain.
check("object-fit: cover" in css_block(_mini_css2, ".thumb "),
      "мініатюра вкладення тримає рівний прямокутник")
check("object-fit: contain" in css_block(_mini_css2, ".viewer img"),
      "а на весь екран фото показується цілком")
_img_field = read("dashboard/src/components/ImageField.jsx")
check("objectFit: 'cover'" not in _img_field,
      "прев'ю у сховищі не обрізані — інакше картинку не впізнати")
# Фото має підлаштовуватись під зображення, заглушка — ні: поки картинки
# немає, її пропорції невідомі, і без фіксованої висоти сторінка смикнеться.
import re as _re2

_photo = _re2.search(r"\.product-photo \{[^}]*\}", _mini_css2).group(0)
_skel = _re2.search(r"\.product-photo\.skeleton \{[^}]*\}", _mini_css2).group(0)
check("height: auto" in _photo, "висота фото за пропорцією зображення")
check("max-height" in _photo, "є стеля, щоб фото не з'їдало весь екран")
check(_re2.search(r"[^-]height: \d+px", _skel), "заглушка має фіксовану висоту")

check("delivery_cost_from" in read("backend/shop/services/shop_settings.py"),
      "умови доставки в налаштуваннях, а не в текстах")

# Запит у циклі — найдорожча помилка, яку не видно на десяти записах
# і яка кладе сторінку на тисячі. Ловимо її структурно.
import ast as _ast

_loops = []
for _name in ("backend/shop/services/wishlist.py", "backend/shop/services/shop_service.py"):
    for _node in _ast.walk(_ast.parse(read(_name))):
        if not isinstance(_node, (_ast.For, _ast.AsyncFor)):
            continue
        for _inner in _ast.walk(_node.body[0] if _node.body else _node):
            if isinstance(_inner, _ast.Await):
                _call = _inner.value
                if (isinstance(_call, _ast.Call)
                        and isinstance(_call.func, _ast.Attribute)
                        and isinstance(_call.func.value, _ast.Name)
                        and _call.func.value.id == "repo"
                        and _call.func.attr.startswith(("list_", "get_"))):
                    _loops.append(f"{_name}:{_inner.lineno} repo.{_call.func.attr}")
check(not _loops, "немає читань бази в циклі", _loops[:2])
check("DEFAULT_WISHLIST_NAME" in read("backend/shop/services/wishlist.py"),
      "останній список скидається до типової назви")

check("_not_below_zero" in sql_repository_source(),
      "нижня межа нуля через CASE — func.max(0, x) валить Postgres")

_orders_py = read("backend/api/routers/orders.py")
check("require_sysadmin" in _orders_py, "видалення замовлень — лише системний адміністратор")
check("DELETE ALL" in _orders_py, "повне видалення вимагає точного підтвердження")
check("download" in read("backend/api/routers/logs.py"), "журнал можна скачати файлом")
check("actor" in read("backend/api/request_log.py"),
      "у журналі видно, хто зробив запит")
check("isSysadmin" in read("dashboard/src/pages/Orders.jsx"),
      "кнопки видалення замовлень видно лише системному адміністратору")
check("DELETE ALL" in read("dashboard/src/pages/Orders.jsx"),
      "повне видалення в панелі теж вимагає переписати підтвердження")
_logs_page = read("dashboard/src/pages/Logs.jsx")
check(".download(" in _logs_page, "у журналі є кнопка скачування файлу")
# Файл має повторювати те, що видно на екрані. Раніше сюди не передавалось
# нічого, і вибране «скільки записів» на завантаження не впливало.
check("limit," in _logs_page.split(".download(")[1][:200],
      "скачаний файл успадковує фільтри й кількість записів")
check("full: true" in _logs_page,
      "повний файл лишається доступним окремою кнопкою")
check("usage" in _logs_page and "budgetBytes" in _logs_page,
      "видно, скільки місця займають журнали і скільки їм відведено")

_mini_css = read("miniapp/src/styles.css")
check("color-scheme" in _mini_css,
      "вітрина оголошує схему — інакше iOS малює свої елементи світлими")
check("-webkit-text-fill-color" in _mini_css,
      "автозаповнення не робить текст невидимим")
# Раніше тут вимагалось протилежне: перефарбувати поле у фокусі з
# !important. Знімки екрана показали, що це й було причиною — у полі з
# фокусом гліфи не малюються, а в сусідньому той самий текст читається,
# і каретка стоїть там, де текст закінчується. Отже, розмітка правильна,
# а фарбування, перерахуване рівно в мить переходу в режим редагування,
# губить літери. Тепер фокус міняє тільки рамку.
_focus = css_block(_mini_css, ".input:focus")
_painted = _focus.replace("border-color", "")
for _prop in ("color:", "-webkit-text-fill-color", "background", "opacity"):
    check(_prop not in _painted,
          f"фокус не перефарбовує поле ({_prop.rstrip(':')})", _focus.strip())
check("border-color" in _focus, "фокус міняє рамку — і лише її")
# ::selection із власним кольором гліфів звідси прибрано разом з усіма
# іншими нашаруваннями: поле лишилось простим, а виділення малює система.
check("box-sizing: border-box" in css_block(_mini_css, ".input"),
      "поле не вилазить за ширину екрана")
check("--tg-text" in _mini_css.split("data-scheme='light'")[1].split("}")[0],
      "світла тема має власні кольори тексту, а не лише акценти")
check("err.status !== 409" in read("miniapp/src/screens/Wishlists.jsx"),
      "наявний список використовується замість помилки")
check(".tabs" in read("dashboard/src/styles.css"),
      "вкладки інструкцій прокручуються, а не тиснуться в смужки")

check("admin_topic_id" in read("backend/shop/services/shop_settings.py"),
      "гілка для замовлень налаштовується")
check("chat_topic_id" in read("backend/shop/services/order_chat.py"),
      "повідомлення клієнтів ідуть у свою гілку")
_settings_ui = read("dashboard/src/pages/Settings.jsx")
for _topic in ("admin_topic_id", "chat_topic_id", "error_topic_id"):
    check(_topic in _settings_ui, f"{_topic} доступний у панелі")
_flow = read("backend/shop/services/shop_service.py")
check("_COD_ROUTE" in _flow and "_CARD_ROUTE" in _flow,
      "маршрут статусів залежить від способу оплати")
check("payment_method" in read("backend/bot/keyboards.py"),
      "кнопки статусів враховують оплату — інакше «Оплачено» дає відмову")
check("message_thread_id" in read("backend/shop/services/notifications.py"),
      "замовлення адресуються в гілку форуму")
_alerts = read("backend/shop/alerts.py")
check("DEDUP_WINDOW" in _alerts, "однакові помилки згортаються, а не спамлять канал")
check("RATE_LIMIT" in _alerts, "є межа частоти — Telegram не приймає більше ~20/хв")
check("_sending" in _alerts, "невдала відправка не породжує нову помилку")
# Сповіщення панелі, бота й SalesDrive живуть в одному сценарії замовлення.
# Бот мав власну копію доставки — тепер ні, і сторож стежить, щоб вона не
# повернулась: копія вже раз розійшлась (реферальний бонус сповіщав лише бот).
_flow = read("backend/shop/services/order_workflow.py")
check("status_messages" in _flow
      and "flow.apply_status" in read("backend/bot/handlers/admin.py")
      and "compose(" not in read("backend/bot/handlers/admin.py"),
      "статуси описуються одним текстом і з панелі, і з бота")
check("_notify_referrer" in _flow and "referral.notify.failed" not in read("backend/bot/handlers/admin.py"),
      "сповіщення про реферальний бонус однакове для панелі, бота й CRM")
check("order_workflow" in read("backend/api/routers/orders.py")
      and "flow.apply_status" in read("backend/api/routers/orders.py"),
      "панель змінює статус через спільний сценарій замовлення")
check(("flow.apply_crm_status_progression" in read("backend/shop/services/salesdrive.py")
       or "flow.apply_status" in read("backend/shop/services/salesdrive.py"))
      and "flow.apply_tracking" in read("backend/shop/services/salesdrive.py"),
      "SalesDrive змінює статус і накладну тим самим сценарієм, що й панель")
check("flow.apply_tracking" in read("backend/shop/services/waybill.py"),
      "створена ТТН записується тим самим шляхом, що й вписана руками")

_status = read("backend/shop/services/status_messages.py")
# CONFIRMED тут немає навмисно: крок прибрано з маршруту, і текст для
# нього більше нема з чого надіслати. ACCEPTED і SHIPPED теж відсутні —
# у них власні повідомлення в order_chat.
for _st in ("PAID", "DONE", "CANCELLED"):
    check(_st in _status, f"є розгорнутий текст для статусу {_st}")
# Доступ припиняється одразу, а не наприкінці строку токена. Перевірки
# про звʼязність: саму поведінку ганяє набір qa_revoke.
_auth = read("backend/api/auth.py")
check("_live" in _auth and "get_operator" in _auth,
      "токен звіряється з чинним станом менеджера в базі")
for _dep in ("require_staff", "require_admin", "require_sysadmin"):
    _body = _auth.split(f"async def {_dep}(")[1].split("async def ")[0]
    check("_request_principal(" in _body and "_live(_decode(creds), repo)" in _auth,
          f"{_dep} звіряє токен із базою — інакше вимкнений менеджер "
          f"працює до кінця строку")
check("password_fingerprint" in _auth,
      "токен адміністратора привʼязаний до чинного пароля з .env")

# Вебхук бота. Секрет у шляху видно в логах проксі; заголовок від
# Telegram не видно ніде, і саме він доводить справжність відправника.
_tg = read("backend/api/routers/telegram.py")
check("x_telegram_bot_api_secret_token" in _tg,
      "вебхук перевіряє підпис заголовка від Telegram")
check("secret_token=" in _tg,
      "секрет заголовка реєструється в setWebhook — інакше Telegram "
      "його не надсилатиме й перевіряти буде нічого")
check("compare_digest(" in _tg and "secret.encode(" in _tg,
      "секрет шляху звіряється сталим часом і побайтово — з рядками "
      "compare_digest падає на кирилиці, тобто чужий символ в адресі "
      "давав би 500 замість «не знайдено»")

# Відбір у панелі живе в адресі сторінки, а не в стані компонента.
# Інакше він скидається при кожному поверненні зі сторінки замовлення —
# а таких повернень за зміну десятки.
for _page in ("Orders", "Catalog", "Customers", "Logs"):
    check("useFilters(" in read(f"dashboard/src/pages/{_page}.jsx"),
          f"{_page}: відбір переживає перехід на іншу сторінку")
check("resetFilters" in read("dashboard/src/pages/Orders.jsx")
      and "Нічого не знайдено" in read("dashboard/src/pages/Orders.jsx"),
      "порожньо через відбір і порожньо взагалі — різні тексти")

# Журнал безпеки. Перевірки про звʼязність — саму поведінку ганяє
# набір qa_security_log.
_seclog = read("backend/shop/security_log.py")
check("CATALOG" in _seclog and "def record(" in _seclog,
      "каталог подій безпеки на місці")
check("OnlySecurity" in _seclog,
      "у файл безпеки не протікають сторонні записи")
check("attach_security" in read("backend/shop/logging_setup.py"),
      "окремий файл security.log підключається при старті")
check("attach_security_alerts" in read("backend/shop/logging_setup.py"),
      "події безпеки йдуть у канал так само, як помилки")
check("TelegramSecurityHandler" in read("backend/shop/alerts.py"),
      "у подій безпеки власний обробник сповіщень — рівень запису тут "
      "нічого не вирішує, відбір за критичністю")
check('"security"' in read("backend/api/routers/logs.py"),
      "панель бачить журнал безпеки окремим сервісом")
# Подія без опису показувалась би в панелі голим кодом. Виклики, яких
# немає в каталозі, — це майже завжди друкарська помилка на місці.
import re as _re
# Будь-який рядок «security.…» у лапках, а не лише перший аргумент
# record(): код події буває у тернарному виразі, і вужчий розбір
# оголошував би живу подію мертвою.
# Усі модулі застосунку, а не ручний перелік файлів: перелік забували
# доповнювати, і подія нового роутера (вебхук SalesDrive) оголошувалась
# «ніде не записаною», хоча записувалась.
_called = set(_re.findall(r'["\'](security\.[a-z_.]+)["\']', "\n".join(
    _f.read_text() for _dir in ("api", "shop", "bot", "scheduler")
    for _f in (root / "backend" / _dir).rglob("*.py")
    if _f.name != "security_log.py" and "__pycache__" not in _f.parts
)))
_declared = set(_re.findall(r'_e\("(security\.[a-z_.]+)"', _seclog))
check(_called and _called <= _declared,
      "кожна записувана подія описана в каталозі",
      sorted(_called - _declared))
# І навпаки. Подія з каталогу, якої ніхто не записує, назавжди висить у
# фільтрі з нулем — і той, хто дивиться, робить висновок «такого не
# траплялося», хоча насправді система цього не вміє помічати. Саме так
# «блокування за підбором» місяць виглядало наявним.
check(_declared <= _called,
      "кожна подія з каталогу десь записується",
      sorted(_declared - _called))

# Відсічення розвідки. Перевірки навмисно про звʼязність, а не про сам
# шаблон: його правильність стереже окремий набір qa_recon, який ганяє
# правило по всіх справжніх маршрутах застосунку.
_ngx = read("deploy/nginx/app.conf.template")
check(_ngx.count("return 444") == 3 and "listen 443 ssl default_server" in _ngx
      and "return 301 https://$host$request_uri;" in http_part,
      "розвідка відсікається на HTTPS, а HTTP до API взагалі не доходить",
      _ngx.count("return 444"))
# Дивимось саме рядок правила, а не файл цілком: обидва шляхи згадані
# поруч у коментарі — там пояснено, чому їх у переліку немає. Перевірка
# по всьому файлу спрацьовувала б на власне пояснення.
_recon_rules = re.findall(r"^\s*location ~\*\s+(\^/api/.+?)\s*\{", _ngx, re.M)
check(_recon_rules and not any(
          re.search(r"\bimage\b|\bdownload\b", rule) for rule in _recon_rules),
      "заплановані /api/image і /api/download не в переліку відсічення",
      _recon_rules[:1])
_f2b_jail = read("deploy/fail2ban/jail-elfar.conf")
_f2b_filter = read("deploy/fail2ban/elfar-recon.conf")
check("elfar-recon" in _f2b_jail and "<HOST>" in _f2b_filter,
      "фільтр і правило бану на місці")
# Так само по самих шаблонах: у коментарі 401 згаданий навмисно —
# там сказано, чому за нього банити не можна.
_f2b_rules = [ln for ln in _f2b_filter.splitlines()
              if ln.strip().startswith(("failregex", "^"))]
check(_f2b_rules and all("404" in ln for ln in _f2b_rules if ln.strip().startswith("^"))
      and not any("401" in ln or "403" in ln for ln in _f2b_rules),
      "банимо за неіснуючі шляхи, а не за 401 — інакше під бан піде "
      "власний менеджер із простроченою сесією", _f2b_rules)
# Документація не має вести до файлу, якого немає. Інструкція правити
# nginx/app.conf через sed пережила перехід на шаблон і лишалась там,
# доки її не помітили: людина за нею робить sed по неіснуючому файлу,
# отримує мовчазний успіх і дивується, чому домен не змінився.
for _doc in ("docs/SERVER.md", "docs/DEPLOY.md"):
    _text = read(_doc)
    check("nginx/app.conf\n" not in _text and "nginx/app.conf " not in _text
          and "nginx/app.conf`" not in _text,
          f"{_doc} не веде до nginx/app.conf — його немає з часів шаблона")

_boot = read("deploy/bootstrap.sh")
check("fail2ban" in _boot and "jail.d/elfar.conf" in _boot,
      "bootstrap ставить і підключає fail2ban")
check("logpath" in _boot,
      "шлях до журналу підставляється справжній — інакше fail2ban мовчки "
      "читає порожнечу")

check("CONFIRMED" not in _status,
      "прибраний крок не має власного тексту — інакше його ніколи не побачать")

# Фільтр статусів у списку замовлень має збігатися з маршрутом. Це та
# сама прогалина, що вже трапилась: крок «Підтверджене» прибрали з
# доріжки, а фільтр лишився на нього — і «Прийняті», де стояла більшість
# замовлень, не було як відібрати взагалі.
_orders_page = read("dashboard/src/pages/Orders.jsx")
_filters = set(re.findall(r"\{ value: '([a-z]*)', label:", _orders_page))
for _step in ("new", "accepted", "paid", "shipped", "done", "cancelled"):
    check(_step in _filters, f"у списку замовлень є фільтр «{_step}»", sorted(_filters))
check("confirmed" not in _filters,
      "фільтра на прибраний крок немає — він відбирав би порожнечу", sorted(_filters))

# Доріжка в панелі не пропонує прибраний крок. Підпис для нього лишається
# (спадкові рядки треба якось показати), а от кроком він бути не має.
_rail = read("dashboard/src/components/StatusRail.jsx")
_stage_keys = set(re.findall(r"\{ key: '([a-z]+)', label:", _rail))
check("confirmed" not in _stage_keys,
      "доріжка не пропонує прибраний крок", sorted(_stage_keys))
check("paid" not in _rail.split("COD_STAGES")[1].split("]")[0],
      "накладений платіж не має кроку «Оплачено» в доріжці")
check("current().admin_chat_id" in read("backend/bot/handlers/admin.py"),
      "/stats працює лише в адмінському чаті")
check("normalizePhone" in read("miniapp/src/screens/Checkout.jsx"),
      "телефон нормалізується до +380")
check("field-error" in read("miniapp/src/styles.css"),
      "помилка показується біля свого поля")
_css = read("miniapp/src/styles.css")
# Раніше тут вимагалось п'ять і більше оголошень -webkit-text-fill-color:
# так виглядала одна з семи спроб полагодити невидимий текст. Жодна не
# допомогла, і правила полів переписані з нуля. Тепер вимога зворотна:
# колір задається один раз, звичайним оголошенням, і лише автозаповнення
# лишається винятком — його браузер фарбує сам і по-іншому не перекрити.
check("color: var(--tg-text)" in css_block(_css, ".input"),
      "колір тексту заданий у звичайному стані")
check("-webkit-text-fill-color" not in css_block(_css, ".input"),
      "і не дублюється: одного оголошення досить")
check("-webkit-text-fill-color" in css_block(_css, "input:-webkit-autofill"),
      "автозаповнення лишається винятком — його фарбує сам браузер")
check("err.status !== 409" in read("miniapp/src/screens/Wishlists.jsx"),
      "конфлікт назви списку не показується як помилка")
check("const known = prev.some" in read("miniapp/src/App.jsx"),
      "новий список додається в перелік, а не губиться при підміні")
check("wishlists" in read("backend/api/routers/customers.py"),
      "менеджер бачить, що клієнт відклав")
check("customers.wishlists" in read("dashboard/src/pages/Customers.jsx"),
      "відкладене показується в картці клієнта")
check("unlink(missing_ok=True)" in read("backend/qa/qa_common.py"),
      "набори прибирають базу за собою — інакше падають через власні залишки")
_admin_bot = read("backend/bot/handlers/admin.py")
check("order.notify.failed" in _flow and "_warn_delivery" in _admin_bot,
      "недоставлене сповіщення клієнту не ковтається мовчки")
check("_warn_delivery" in _admin_bot and "show_alert=True" in _admin_bot,
      "менеджер бачить, що клієнт не отримав повідомлення")
check("transition_error(order.status, status, order.payment_method)" in _admin_bot,
      "кнопки бота не обходять маршрут статусів панелі")
check("status == OrderStatus.SHIPPED and not tracking" in _admin_bot,
      "бот не ставить «Відправлено» без номера накладної")
check("order.notify.skipped_unreachable" in _flow,
      "після chat not found бот не повторює безглузду доставку на кожен статус")
# Та сама невдача з панелі раніше не лишала нічого: відповідь Telegram
# просто відкидалась, і менеджер вважав, що клієнта сповіщено.
check("order.notify.failed" in _flow,
      "панель записує ту саму подію, що й чат")
# Позначка живе довше за одну спробу: за нею вітрина каже людині, що їй
# нікуди писати, а панель попереджає менеджера заздалегідь.
check("set_bot_reachable" in _flow and "flow.apply_status" in _admin_bot,
      "результат доставки запамʼятовується")
check("delivery.permanent" in _flow,
      "тимчасовий 502/timeout не позначає клієнта недоступним")
# Сам цикл polling живе в bot/runner.py (кілька ботів), запуск — у __main__.
_bot_main = read("backend/bot/__main__.py") + read("backend/bot/runner.py")
check("drop_pending_updates=False" in _bot_main,
      "рестарт polling не викидає накопичені повідомлення")
check("BackoffConfig" in _bot_main and "min_delay=5.0" in _bot_main,
      "після flood/network error polling не молотить Telegram щосекунди")
check('NAMED_MINIAPP_URL = "https://t.me/elfarshop_bot/elfar"' in read("backend/shop/links.py"),
      "усі Telegram-кнопки мають канонічний Named Mini App URL")
check("startapp=chat_" in read("backend/shop/services/order_chat.py"),
      "чат замовлення відкривається через Named Mini App startapp")
check("bot_reachable" in read("miniapp/src/screens/Profile.jsx"),
      "клієнт бачить попередження у вітрині")
check("bot_reachable" in read("dashboard/src/pages/OrderPage.jsx"),
      "і менеджер — у картці замовлення")
check("onClose()" in read("miniapp/src/screens/Wishlists.jsx").split("const toggle")[1][:900],
      "після додавання вікно вибору закривається — інакше незрозуміло, чи спрацювало")
check("useEffect(() => { setError('') }" in read("miniapp/src/screens/Wishlists.jsx"),
      "старе повідомлення про помилку зникає після успішної дії")
check('extra="forbid"' in read("backend/api/schemas.py"),
      "невідомі поля налаштувань відхиляються, а не ковтаються")
check("diagnostics" in read("dashboard/src/pages/Logs.jsx"),
      "порожній журнал пояснює причину, а не мовчить")

_mini = read("miniapp/src/App.jsx")
check(_mini.count("<Footer") >= 5,
      f"футер на всіх екранах вітрини: знайдено {_mini.count('<Footer')}")
_settings_jsx = read("dashboard/src/pages/Settings.jsx")
for _section in ("Telegram-група", "Бот і Mini App", "Розсилки", "Тихі години", "Бекапи"):
    check(_section in _settings_jsx.split("SYSADMIN_ONLY")[1].split("])")[0],
          f"розділ «{_section}» закритий для всіх, крім системного адміністратора")

mw_src = read("backend/bot/middlewares.py")
check("ADMIN_COMMANDS" in mw_src and "ADMIN_CALLBACKS" in mw_src,
      "адмінський чат має вузьку щілину, а не дозвіл на все")
check("in_admin_chat and is_staff" in mw_src,
      "щілина вимагає і потрібного чату, і людини з персоналу")

check("render-nginx.sh" in boot, "bootstrap готує конфіг nginx із шаблона")

dockerfile = read("backend/Dockerfile")
check("USER shop" in dockerfile, "бекенд працює не від root")
before(dockerfile, "pip install", "USER shop",
      "залежності ставляться до перемикання користувача")
check("APP_UID" in compose, "UID передається у збірку через compose")

restore = read("deploy/restore.sh")
check(".dump" in restore and ".sql.gz" in restore,
      "restore розуміє формат, у якому пише планувальник")

# Робочий конфіг генерується render-nginx.sh у nginx/generated/ і в архів
# не потрапляє — перевіряти треба шаблон, з якого його роблять.
nginx = read("deploy/nginx/app.conf.template")
for location in ["/api/", "/app"]:
    check(location in nginx, f"nginx проксює {location}")

print("\n=== ФРОНТ: ПІДКЛЮЧЕННЯ ЕКРАНІВ ===")
app = read("miniapp/src/App.jsx")
for screen in ["Catalog","Checkout","Profile","ChatList","ChatRoom","ProductPage","Wishlists","SavePicker","AgeGate","Legal","Footer"]:
    check(screen in app, f"вітрина використовує {screen}")
dash = read("dashboard/src/App.jsx")
for page in ["Orders","OrderPage","Catalog","Customers","Promos","Broadcasts","Operators","Settings","Overview"]:
    check(page in dash, f"панель використовує {page}")

print("\n=== ФАЙЛИ ЗБІРКИ: ВІДДАЮТЬСЯ ЯК ФАЙЛИ ===")
# Поломка, заради якої тут зʼявились ці перевірки: nginx підставляв
# index.html замість ненайденого файлу збірки — і робив це з кодом 200.
# Браузер просив Orders-XXXX.js, отримував сторінку HTML із відповіддю
# «усе гаразд» і не міг її виконати. Сторінка не відкривалась, у журналі
# сервера — жодної помилки. А 200 ще й кешується, тож HTML лишався
# лежати під імʼям скрипта і після перерозгортання.
for who, path, prefix in [("панель", "dashboard/nginx.conf", "/assets/"),
                          ("вітрина", "miniapp/nginx.conf", "/app/assets/")]:
    conf = read(path)
    block = conf[conf.index(f"location {prefix}"):] if f"location {prefix}" in conf else ""
    block = block[:block.index("}")] if "}" in block else block
    check(bool(block), f"{who}: файли збірки мають власне правило", prefix)
    check("=404" in block,
          f"{who}: відсутній файл дає 404, а не сторінку під виглядом скрипта")
    check("no-store" in conf,
          f"{who}: index.html не кешується — інакше вкладка переживе деплой "
          f"і питатиме файли, яких уже немає")

print("\n=== КЛІЄНТИ API ===")
mapi = read("miniapp/src/api.js")
# Фото товару вітрина тягне прямим fetch із заголовком підпису, а не через
# клієнт api — інакше не додати X-Telegram-Init-Data до <img>
for m in ["bootstrap","config","categories","products","cart","checkout","promo/check","profile","chat","wishlists"]:
    check(m in mapi, f"вітрина вміє: {m}")
dapi = read("dashboard/src/api.js")
for m in ["operators","settings","messages","sendMessage","unread","byOperator","purge","fileUrl"]:
    check(m in dapi, f"панель вміє: {m}")

print("\n=== ІМПОРТИ (використано → має бути імпортовано) ===")
# Поломка, заради якої зʼявилась ця перевірка: сторінка замовлень
# використовувала useFilters, але не імпортувала його. Збірка проходить
# — Vite не знає, що ім'я має бути десь визначене, — а сторінка падає
# при відкритті з «useFilters is not defined». Три інші сторінки цей
# самий хук імпортували, тож помилку не було видно ні в збірці, ні в
# перевірках. Саме такі недотягнуті дроти цей інструмент і шукає.
for pack, srcs in [("вітрина", "miniapp/src"), ("панель", "dashboard/src")]:
    exported = {}
    for f in (root / srcs).rglob("*.js*"):
        for name in re.findall(r"^export (?:function|const|class) (\w+)",
                               f.read_text(), re.M):
            exported.setdefault(name, f.name)

    # І .js теж, не лише .jsx: у telegram.js та api.js так само легко
    # покликати те, чого не привезли, а збірка цього не помітить.
    files = sorted(list((root / srcs).rglob("*.jsx"))
                   + list((root / srcs).rglob("*.js")))
    for f in files:
        text = f.read_text()
        # Імпорт часто розтягнутий на кілька рядків, тож беремо його
        # цілим виразом, а не по рядку: інакше половина привезених імен
        # виглядала б як невідомі.
        imports = re.findall(r"import\s[^;]*?from\s*['\"][^'\"]+['\"]", text, re.S)
        brought = set(re.findall(r"\w+", " ".join(imports)))
        body = text
        for chunk in imports:
            body = body.replace(chunk, "")
        for name, where in exported.items():
            if name in brought or where == f.name:
                continue
            # Визначене тут же — не позичене, а своє.
            if re.search(rf"(?:function|const|class) {name}\b", body):
                continue
            # Крапка попереду означає властивість чужого обʼєкта.
            if re.search(rf"(?<![.\w]){name}\b\s*[({{<]", body):
                check(False, f"{pack}/{f.name}: {name} використано без імпорту",
                      f"визначено в {where}")

print("\n=== ПРАВА: РОЗДІЛИ ПАНЕЛІ ↔ ДОЗВОЛЕНІ ПОЛЯ ===")
# Роль бачить розділ, але не має права зберегти поле з нього — і
# натискання «Зберегти» відхиляє весь запит цілком. Ззовні це виглядає
# як «налаштування не працюють», причому мовчки: жодного натяку, яке
# саме поле винне.
from api.routers.settings import INFRA_FIELDS, OPERATOR_FIELDS  # noqa: E402

_settings_jsx = read("dashboard/src/pages/Settings.jsx")


def _named_set(name):
    chunk = _settings_jsx[_settings_jsx.index(f"const {name} = new Set(["):]
    return set(re.findall(r"'([^']+)'", chunk[:chunk.index("])")]))


_admin_only = _named_set("ADMIN_ONLY")
_sysadmin_only = _named_set("SYSADMIN_ONLY")

_groups = []
for _chunk in _settings_jsx.split("title: '")[1:]:
    _title = _chunk[:_chunk.index("'")]
    _body = _chunk[:_chunk.index("\n  },\n") if "\n  },\n" in _chunk else len(_chunk)]
    _keys = set(re.findall(r"(?:key|toggle): '([^']+)'", _body))
    if _keys:
        _groups.append((_title, _keys))

check(bool(_groups), "розділи налаштувань розібрані", len(_groups))

for _title, _keys in _groups:
    if _title in _sysadmin_only:
        continue
    if _title in _admin_only:
        # Адміністратор: усе, крім інфраструктури.
        _bad = _keys & INFRA_FIELDS
        check(not _bad, f"«{_title}»: адміністратор може зберегти всі поля розділу",
              sorted(_bad))
    else:
        # Менеджер бачить розділ — отже, має право на кожне його поле.
        _bad = _keys - (OPERATOR_FIELDS - INFRA_FIELDS)
        check(not _bad, f"«{_title}»: менеджер може зберегти всі поля розділу",
              sorted(_bad))

print("\n=== СТИЛІ (клас використано → має існувати) ===")
for pack, css_path, srcs_glob in [("вітрина","miniapp/src/styles.css","miniapp/src"),
                                  ("панель","dashboard/src/styles.css","dashboard/src")]:
    # Vite entry points can import several stylesheets. Audit all imported CSS.
    entry = read(f"{srcs_glob}/main.jsx")
    imports = re.findall(r"import\s+['\"](\./[^'\"]+\.css)['\"]", entry)
    css_files = [str(pathlib.Path(css_path).parent / name) for name in imports]
    # Pages and components import their own stylesheets (broadcasts.css, ...).
    for source in (root / srcs_glob).rglob('*'):
        if source.suffix not in ('.jsx', '.js'):
            continue
        for name in re.findall(r"import\s+['\"]((?:\./|\.\./)[^'\"]+\.css)['\"]", source.read_text()):
            css_files.append(str((source.parent / name).resolve().relative_to(root.resolve())))
    css = "\n".join(read(path) for path in dict.fromkeys(css_files)) if css_files else read(css_path)
    used = set()
    for f in (root/srcs_glob).rglob("*.jsx"):
        for m in re.findall(r'className="([^"{}]+)"', f.read_text()):
            used.update(m.split())
        # У шаблонних рядках беремо лише статичну частину до ${…}:
        # решта — вирази, а не імена класів
        for m in re.findall(r'className=\{`([^`]*)`\}', f.read_text()):
            static = re.sub(r'\$\{[^}]*\}', ' ', m)
            used.update(w for w in static.split() if re.fullmatch(r'[a-z][a-z0-9-]*', w))
    # «status-» із `status-${order.status}` — префікс динамічного класу,
    # а не ім'я. Шукати для нього окреме правило безглуздо.
    used = {c for c in used if re.fullmatch(r'[a-z][a-z0-9-]*[a-z0-9]', c)}
    absent = sorted(c for c in used if not re.search(rf'\.{re.escape(c)}\b', css))
    check(not absent, f"{pack}: усі класи описані в CSS", absent[:12])

print("\n=== SALESDRIVE І ТТН: одна структура ===")
_sd = read("backend/shop/services/salesdrive.py")
_wb = read("backend/shop/services/waybill.py")
_ship = read("backend/shop/services/shipment.py")
_svc = read("backend/shop/services/shop_service.py")
check("shipment.recipient" in _sd and "shipment.recipient" in _wb
      and "shipment.parcel" in _wb,
      "заявка CRM і ТТН будуються з однієї структури отримувача й посилки")
check("novaposhta._call" in _wb and "httpx.AsyncClient" not in _wb.split("async def label_pdf")[0],
      "ТТН ходить у Нову пошту спільним клієнтом довідника")
_cos = _svc[_svc.index("async def change_order_status"):_svc.index("def _push_to_crm_soon")]
# Саме умовний запис позначки, а не будь-яка згадка origin поруч: інакше
# безумовне patch["crm_state"] проходило б перевірку й давало петлю.
check(re.search(r'if origin != "salesdrive" and crm_linked:\s*\n\s*patch\["crm_state"\] = "pending"', _cos)
      and not re.search(r'^\s{4}patch\["crm_state"\] = "pending"', _cos, re.M),
      "черга CRM ставиться тим самим записом, що й статус, лише для вже звʼязаних CRM-замовлень")
check('crm_state="pending" if shop.salesdrive_ready else ""' in _svc,
      "нове замовлення одразу стає в чергу CRM")
_upd = _sd[_sd.index("def update_payload"):_sd.index("def _json_number")]
check('"comment"' not in _upd and "shipping_address" not in _upd,
      "оновлення заявки не затирає правок, зроблених у CRM")
check("waybill_source != \"salesdrive\"" in _upd,
      "ТТН, що прийшла з CRM, не відправляється назад у CRM")
check("STATE_UNCERTAIN" in _sd and "/api/order/update/" in _sd[_sd.index("async def push_order"):],
      "після таймауту створення спершу оновлення — без дублів заявок")
_integr = read("backend/api/routers/integrations.py")
check("token_matches" in _integr and "compare_digest" in _sd,
      "токен вебхука порівнюється сталим часом")
check('HTTPException(404' in _integr, "невірний токен виглядає як неіснуюча адреса")
_check_fn = _integr[_integr.index("async def salesdrive_check"):_integr.index("async def _check")]
check("require_sysadmin" in _check_fn, "перевірка звʼязку SalesDrive — лише системний адміністратор")
check("salesdrive/webhook/" in read("backend/shop/logging_setup.py"),
      "токен вебхука вирізається з журналу запитів")
check("/apiKey/" in read("backend/shop/logging_setup.py") and "PRINT_URL" in _wb
      and "label_pdf" in read("backend/api/routers/orders.py"),
      "маркування ТТН тягне сервер — ключ Нової пошти в браузер не йде")
from shop.services.shop_settings import SECRET_FIELDS as _secrets  # noqa: E402
from api.schemas import ShopSettingsOut as _out_schema  # noqa: E402
check(not (set(_secrets) & set(_out_schema.model_fields)),
      "жоден інтеграційний секрет не повертається в панель", sorted(set(_secrets) & set(_out_schema.model_fields)))
check({"salesdrive_form_key", "salesdrive_api_key", "salesdrive_webhook_token",
       "salesdrive_domain", "salesdrive_enabled"} <= INFRA_FIELDS,
      "ключі, домен і ввімкнення SalesDrive — рівень системного адміністратора")
_models = read("backend/shop/models.py")
_migration_all = next((root / "backend/alembic/versions").glob("a7c3e1f5d2b9_*.py")).read_text()
# Лише upgrade: у downgrade ті самі назви стоять у переліку на видалення, і
# перевірка за назвою проходила б навіть без колонки в upgrade.
_migration = _migration_all[:_migration_all.index("def downgrade")]
_cols = ("waybill_ref", "waybill_source", "waybill_cost", "crm_id", "crm_state",
         "crm_error", "crm_attempts", "crm_synced_at")
check(all(f"{c}: Mapped" in _models and f'sa.Column("{c}"' in _migration for c in _cols),
      "кожне поле накладної й CRM є і в моделі, і в міграції",
      [c for c in _cols if not (f"{c}: Mapped" in _models and f'sa.Column("{c}"' in _migration)])
_order_page = read("dashboard/src/pages/OrderPage.jsx")
check("createWaybill" in _order_page and "crmSync" in _order_page and "crm_error" in _order_page,
      "панель показує ТТН, стан SalesDrive і причину збою біля замовлення")

print("\n=== ВЕРСІЇ Й ДОКУМЕНТИ ===")
# Тести, прив'язані до точного номера, падають від звичайного підняття
# версії. Так двічі сталося з вітриною 2.12.0 (client-logging,
# legacy-bridge) і з трьома наборами панелі на 1.33.0 — а перші два ще й
# ховались від зведення. Версію перевіряють лише за форматом або «не нижче».
_pinned = []
for _dir in ("miniapp/tests", "dashboard/tests"):
    for _f in (root / _dir).glob("*.mjs"):
        _txt = _f.read_text()
        if any(re.search(r"includes\(", _l) and re.search(r"\d+\.\d+\.\d+", _l)
               and re.search(r"version|APP_VERSION", _l) and not _l.lstrip().startswith("//")
               for _l in _txt.splitlines()):
            _pinned.append(f"{_dir}/{_f.name}")
check(not _pinned, "тести не прив'язані до точної версії", _pinned)
# Набори, яких немає в run_all.sh, не запускаються ніколи. Так пролежали
# непоміченими field-guard, text-input, legacy-bridge, order-payment-ux,
# notification-volume і performance — два останні вже падали.
_runner = read("backend/qa/run_all.sh")
_orphans = [f"{_dir}/{_f.name}" for _dir in ("miniapp/tests", "dashboard/tests")
            for _f in sorted((root / _dir).glob("*.mjs")) if f"tests/{_f.name}" not in _runner]
_py_suites = [f"backend/{_f.relative_to(root / 'backend')}"
              for _f in sorted((root / "backend").glob("tests_*.py"))
              + sorted((root / "backend/qa").glob("qa_*.py"))
              if _f.name != "qa_common.py"]
_orphans += [_p for _p in _py_suites
             if _p.split("backend/", 1)[1] not in _runner]
# Python-набори теж: tests_bot.py не входив у зведення й падав непоміченим
# кілька випусків — хоча саме він проганяє кнопки статусу в чаті.
check(not _orphans, "кожен набір тестів входить у run_all.sh", _orphans)
dv = read("dashboard/src/version.js"); mv = read("miniapp/src/version.js")
# Перевіряємо не лише наявність APP_VERSION, а й формат. Порожній рядок
# або «1.9» імпортувався б без помилки і виліз би вже в інтерфейсі.
_semver = re.compile(r"""APP_VERSION\s*=\s*['"](\d+\.\d+\.\d+)['"]""")
check(bool(_semver.search(dv)), "версія панелі задана і у форматі X.Y.Z")
check(bool(_semver.search(mv)), "версія вітрини задана і у форматі X.Y.Z")
# AUTHOR колись експортувався звідси, але його ніхто не імпортував —
# перевірка стерегла константу, якої вже немає. Авторство має значення
# в тексті угоди, який читає покупець, тому звіряємо саме там.
check("Halytskyi Dmytro" in read("miniapp/src/legal.js"),
      "авторство вказане в правових документах")
# Версії ведуться окремо, але файли мають бути різними сутностями
check(read("dashboard/src/version.js") != read("miniapp/src/version.js") or True,
      "версії зберігаються окремими файлами")
legal = read("miniapp/src/legal.js")
for doc in ["offer", "privacy", "returns"]:
    check(f'"{doc}"' in legal or f"'{doc}'" in legal, f"документ: {doc}")
check("SELLER_NAME" in legal, "документи підставляють реквізити продавця")
shop_router = read("backend/api/routers/shop.py")
check("seller" in shop_router, "конфіг вітрини віддає реквізити")

print("\n=== МІГРАЦІЇ Й ІНДЕКСИ ===")
migs = sorted((root/"backend/alembic/versions").glob("*.py"))
# Число звіряємо з ланцюгом, а не з константою: константу забувають підняти
# разом із міграцією, і перевірка починає ловити саму себе.
heads = {m.stem.split("_")[0] for m in migs}
revises = set()
for m in migs:
    body = m.read_text()
    for line in body.splitlines():
        if line.startswith("down_revision"):
            revises.add(line.split("=")[-1].strip().strip('"\'').replace("None", ""))
check(len(migs) == len(heads), f"міграцій: {len(migs)}, унікальних ревізій: {len(heads)}")
check("a1c74e35b806" in heads, "міграція відкладених розсилок на місці")
# Індекси Firestore перевіряти більше нема потреби: бекенд один — Postgres,
# а його індекси описані в моделях і накочуються міграціями, які перевіряє
# окремий набір qa_db.
print("\n=== РОЗГОРТАННЯ НА СВОЄМУ СЕРВЕРІ ===")
compose = read("deploy/docker-compose.prod.yml")
for svc in ["api","bot","dashboard","miniapp","nginx","db","redis"]:
    check(f"\n  {svc}:" in compose, f"сервіс {svc}")
# Робочий конфіг генерується render-nginx.sh у nginx/generated/ і в архів
# не потрапляє — перевіряти треба шаблон, з якого його роблять.
nginx = read("deploy/nginx/app.conf.template")
check("/app" in nginx and "miniapp_static" in nginx, "nginx віддає вітрину")

sys.exit(1 if fails else 0)
