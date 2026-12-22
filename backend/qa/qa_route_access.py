"""ДОСТУП ДО МАРШРУТІВ: кожен маршрут API закритий, якщо його не відкрито свідомо.

Перелік береться з самого застосунку (app.openapi()), а не виписується
руками, тож новий маршрут потрапляє під перевірку сам:

  • без входу кожен маршрут відповідає 401/403, крім явного переліку PUBLIC,
    де в кожного записано, чому він відкритий. Новий публічний маршрут
    без запису в PUBLIC валить набір: рішення «відкрити» має бути видно в
    рев'ю, а не випливати з забутого Depends;
  • жоден маршрут без входу не дає 5xx (помилка до перевірки доступу —
    теж витік: стек, назви таблиць, час відповіді);
  • ролі панелі: менеджер не відкриває розділів адміністратора, а
    адміністратор магазину — розділів системного адміністратора;
  • налаштування, які бачить менеджер, не містять ключів інтеграцій.
"""
import re
import secrets
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from qa_common import Report, boot

directory = TemporaryDirectory(prefix="route-access-")
app, Session, _bot = boot(str(Path(directory.name) / "routes.db"))
c = TestClient(app, raise_server_exceptions=False)
r = Report("ДОСТУП ДО МАРШРУТІВ")

# Відкриті без входу. Ключ — «МЕТОД шлях» з OpenAPI, значення — чому.
# Захист цих маршрутів — у самому обробнику (initData, сесія кабінету з
# CSRF, секрет у шляху), тож 422/404 без даних тут очікувані.
PUBLIC = {
    "GET /api/health": "перевірка живості для nginx, Docker і моніторингу",
    "POST /api/auth/login": "вхід у панель",
    "POST /api/auth/browser-login": "вхід у панель із браузера (cookie)",
    "POST /api/telegram/{secret}": "старий вебхук: 410, секрет у шляху",
    "POST /api/telegram/{secret}/{hook_bot_id}": "вебхук Telegram: секрет у шляху й заголовку",
    "GET /api/telegram-setup": "реєстрація вебхука: CRON_SECRET у заголовку",
    "GET /api/telegram-detach": "відʼєднання старого бота: CRON_SECRET у заголовку",
    "POST /api/shop/client-log": "помилки JS із Mini App, без персональних даних",
    "POST /api/public/client-log": "помилки JS із сайту, без персональних даних",
    "GET /api/public/site-config": "вітрина сайту",
    "GET /api/public/catalog": "вітрина сайту",
    "GET /api/public/related": "рекомендації на сторінці товару",
    "GET /api/public/products/{product_id}": "картка товару",
    "GET /api/public/products/{product_id}/photo": "фото товару",
    "GET /api/public/products/{product_id}/reviews": "схвалені відгуки",
    "GET /api/public/media/{name}": "медіа сайту",
    "GET /api/public/media/{folder}/{name}": "медіа сайту",
    "GET /api/public/pages/{key}": "юридичні сторінки сайту",
    "GET /api/public/blog": "блог",
    "GET /api/public/blog/{slug}": "стаття блогу",
    "POST /api/public/funnel": "воронка без cookies",
    "GET /api/web/session": "стан входу кабінету й CSRF-токен",
    "POST /api/web/auth/google": "вхід на сайт через Google",
    "POST /api/web/cart/check": "перевірка кошика гостя",
    "POST /api/web/checkout/quote": "розрахунок підсумку до входу",
    "GET /api/web/checkout/status": "сесія кабінету перевіряється в обробнику",
    "POST /api/web/checkout": "сесія кабінету й CSRF перевіряються в обробнику",
    "PATCH /api/web/profile": "сесія кабінету й CSRF перевіряються в обробнику",
    "POST /api/web/profile/link-code": "сесія кабінету й CSRF перевіряються в обробнику",
    "POST /api/web/profile/link-telegram": "сесія кабінету й CSRF перевіряються в обробнику",
    "GET /api/web/stock-alerts": "порожній список для гостя",
    "POST /api/web/stock-alerts": "підписка гостя на появу товару",
    "POST /api/web/reviews": "сесія кабінету й CSRF перевіряються в обробнику",
    "GET /api/web/delivery/cities": "довідник Нової пошти для оформлення",
    "GET /api/web/delivery/warehouses": "довідник Нової пошти для оформлення",
    "POST /api/web/delivery/price": "довідник Нової пошти для оформлення",
}

# Лише системний адміністратор: менеджер і адміністратор магазину — 403.
SYSADMIN_ONLY = [
    "/api/backups", "/api/backups/jobs", "/api/backups/jobs/{job_id}", "/api/backups/{name}/download",
    "/api/bots", "/api/debug/database", "/api/debug/routing",
    "/api/integrations/health", "/api/integrations/salesdrive/dictionaries",
    "/api/logs", "/api/logs/alerts", "/api/logs/archive", "/api/logs/events", "/api/logs/sections",
    "/api/logs/sections/{section}/download", "/api/logs/services", "/api/logs/{service}/download",
    "/api/settings/env", "/api/system/readiness",
]
# Адміністратор (обидва рівні), але не менеджер.
ADMIN_ONLY = [
    "/api/blog/posts", "/api/documents", "/api/media/diagnostics", "/api/operators",
    "/api/operators/{operator_id}", "/api/seo/audit", "/api/settings/environment",
    "/api/storefront/funnel", "/api/system/modules",
]

paths = app.openapi()["paths"]
operations = sorted(f"{method.upper()} {path}" for path, ops in paths.items() for method in ops
                    if method.upper() not in ("HEAD", "OPTIONS"))
r.check(len(operations) > 250, "маршрути зчитано з застосунку", len(operations))


def concrete(path):
    return re.sub(r"\{[^}]+\}", "1", path)


def call(operation, headers=None):
    method, path = operation.split(" ", 1)
    body = {"json": {}} if method in ("POST", "PUT", "PATCH", "DELETE") else {}
    return c.request(method, concrete(path), headers=headers or {}, **body)


print("\n--- без входу ---")
opened, errors = [], []
for operation in operations:
    # Потоки подій (SSE) не закриваються самі; їх доступ перевіряють окремі набори.
    if "stream" in operation or operation.startswith("GET /api/realtime"):
        continue
    status = call(operation).status_code
    if status >= 500:
        errors.append(f"{operation} → {status}")
    if operation not in PUBLIC and status not in (401, 403):
        opened.append(f"{operation} → {status}")
r.check(not opened, "кожен непублічний маршрут без входу відповідає 401/403", opened[:10])
r.check(not errors, "жоден маршрут без входу не дає 5xx", errors[:10])
stale = sorted(set(PUBLIC) - set(operations))
r.check(not stale, "перелік PUBLIC не містить зниклих маршрутів", stale)
r.check(all(reason.strip() for reason in PUBLIC.values()), "кожен публічний маршрут має пояснення")

print("\n--- ролі панелі ---")


def login(name, password):
    return {"Authorization": "Bearer " + c.post("/api/auth/login", json={"login": name, "password": password}).json()["access_token"]}


SYSADMIN = login("admin", "secret")
password = "Qa-" + secrets.token_urlsafe(18)
for name, role in (("qa-manager", "operator"), ("qa-shopadmin", "shop_admin")):
    created = c.post("/api/operators", headers=SYSADMIN,
                     json={"login": name, "name": name, "password": password, "role": role})
    r.check(created.status_code == 201, f"створено {role}", created.text[:120])
MANAGER = login("qa-manager", password)
SHOP_ADMIN = login("qa-shopadmin", password)

for path in SYSADMIN_ONLY + ADMIN_ONLY:
    r.check(f"GET {path}" in operations, f"маршрут існує: {path}")
for path in SYSADMIN_ONLY:
    statuses = (c.get(concrete(path), headers=MANAGER).status_code,
                c.get(concrete(path), headers=SHOP_ADMIN).status_code)
    r.check(statuses == (403, 403), f"лише системний адміністратор: {path}", statuses)
for path in ADMIN_ONLY:
    status = c.get(concrete(path), headers=MANAGER).status_code
    r.check(status == 403, f"менеджеру закрито: {path}", status)
r.check(c.get("/api/system/readiness", headers=SYSADMIN).status_code == 200,
        "контроль: системний адміністратор відкриває свої розділи")

print("\n--- налаштування без ключів ---")
from api.schemas import ShopSettingsOut  # noqa: E402

SECRET_FIELD = re.compile(r"(_api_key|_token|_secret|_password|_form_key)$")
leaked = sorted(name for name in ShopSettingsOut.model_fields if SECRET_FIELD.search(name))
r.check(not leaked, "схема відповіді налаштувань не має полів із ключами", leaked)
seen = c.get("/api/settings", headers=MANAGER).json()
r.check(not [k for k in seen if SECRET_FIELD.search(k)], "менеджер не отримує полів із ключами",
        [k for k in seen if SECRET_FIELD.search(k)])

r.done()
sys.exit(1 if r.fails else 0)
