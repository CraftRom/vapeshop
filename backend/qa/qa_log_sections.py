"""РОЗДІЛИ ЖУРНАЛУ: сайт, панель, Mini App, бот…, сповіщення за розділами.

Перевіряє три речі, які легко зламати непомітно:
  • запис потрапляє в правильний розділ — і новий, і старий без поля section;
  • читання бачить прокручені файли (api.log.1), а не лише поточний;
  • сповіщення в Telegram підкоряються правилам розділу, а невдала
    доставка лишає слід у журналі.
"""
from qa_paths import qa_db_url
import asyncio
import io
import json
import logging
import os
import secrets
import sys
import tempfile
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, "/tmp")
DATA_ROOT = tempfile.mkdtemp(prefix="qa_sections_")
LOG_DIR = Path(DATA_ROOT) / "logs"
# Системний адміністратор звіряється з DASHBOARD_LOGIN, а пароль потрібен
# лише щоб конфігурація була повною. Генеруємо його на льоту: значення в
# коді, навіть тестове, сканери секретів справедливо вважають витоком.
os.environ.update(BOT_TOKEN="777001:T", JWT_SECRET="t" * 32,
                  DASHBOARD_LOGIN="root", DASHBOARD_PASSWORD=secrets.token_urlsafe(16),
                  ELFAR_DATA_ROOT=DATA_ROOT, ALERTS="0",
                  DATABASE_URL=qa_db_url("qa_log_sections.db"))
LOG_DIR.mkdir(parents=True, exist_ok=True)

from qa_common import Report, seed_operators              # noqa: E402

r = Report("РОЗДІЛИ ЖУРНАЛУ")

from shop import alerts                                   # noqa: E402
from shop.log_sections import (                           # noqa: E402
    HAS_WEBSITE, IDS, classify, current_section, section_for_path,
)
from shop.logging_setup import JsonFormatter              # noqa: E402

SITE = "site" if HAS_WEBSITE else "miniapp"

# ------------------------------------------------------------ класифікація

print("\n--- шлях запиту → розділ ---")
for path, expected in [
    ("/api/web/checkout", SITE), ("/api/public/catalog", SITE),
    ("/api/public/payments/callback", "integrations"),
    ("/api/shop/cart", "miniapp"), ("/api/telegram/secret", "bot"),
    ("/api/integrations/salesdrive/webhook/x", "integrations"),
    ("/api/orders/5", "panel"), ("/api/backups", "backups"),
    ("/api/health", "system"), ("/favicon.ico", "system"),
]:
    got = section_for_path(path)
    r.check(got == expected, f"{path} → {expected}", got)

print("\n--- логер і подія → розділ ---")
for record, expected in [
    ({"logger": "security", "service": "api"}, "security"),
    ({"logger": "api.auth", "event": "security.login.failed"}, "security"),
    ({"logger": "shop.services.novaposhta", "service": "api"}, "integrations"),
    ({"logger": "shop.services.salesdrive_reconciler"}, "integrations"),
    ({"logger": "payments"}, "integrations"),
    ({"logger": "bot.handlers.chat", "service": "bot"}, "bot"),
    ({"logger": "aiogram.dispatcher"}, "bot"),
    ({"logger": "maintenance.jobs", "service": "maintenance"}, "backups"),
    ({"logger": "storefront.client", "service": "storefront"}, "miniapp"),
    ({"logger": "worker_health"}, "system"),
    ({"logger": "scheduler", "service": "scheduler"}, "scheduler"),
    ({"logger": "api.request", "path": "/api/web/orders"}, SITE),
    ({"logger": "api.routers.orders", "service": "api"}, "system"),
    ({"logger": "x", "service": "bot"}, "bot"),
    ({"logger": "x", "section": "panel"}, "panel"),
    ({"logger": "x", "section": "nonsense", "service": "scheduler"}, "scheduler"),
]:
    got = classify(record)
    r.check(got == expected, f"{record} → {expected}", got)

r.check(classify({"logger": "shop.services.order_workflow"}, "panel") == "panel",
        "контекст запиту визначає розділ сервісного запису")
r.check(classify({"logger": "shop.services.novaposhta"}, SITE) == "integrations",
        "інтеграція лишається інтеграцією навіть із сайту")

print("\n--- форматер пише розділ у кожен рядок ---")
fmt = JsonFormatter("api")


def make(name="api.routers.web", level=logging.INFO, **extra):
    rec = logging.LogRecord(name=name, level=level, pathname="/app/x.py",
                            lineno=10, msg="m", args=(), exc_info=None)
    for key, value in extra.items():
        setattr(rec, key, value)
    return rec


r.check(json.loads(fmt.format(make()))["section"] == "system",
        "поза запитом — система")
token = current_section.set(SITE)
r.check(json.loads(fmt.format(make()))["section"] == SITE,
        "у межах запиту сайту — сайт")
r.check(json.loads(fmt.format(make("payments")))["section"] == "integrations",
        "оплата — інтеграції, хоч і з сайту")
current_section.reset(token)

# ---------------------------------------------------------------- правила

print("\n--- правила сповіщень ---")
defaults = alerts.default_rules()
r.check(set(defaults) == set(IDS), "правило є для кожного розділу", sorted(defaults))
r.check(all(v["enabled"] for v in defaults.values()), "за замовчуванням усе ввімкнено")
r.check(defaults["security"]["level"] == "notice" and defaults["panel"]["level"] == "error",
        "типові пороги — як і до розділів", defaults)
parsed = alerts.normalize_rules('{"bot":{"enabled":false},"panel":{"level":"warning"},'
                                '"security":{"level":"error"},"zzz":{"enabled":false}}')
r.check(parsed["bot"]["enabled"] is False and parsed["panel"]["level"] == "warning",
        "збережені правила застосовуються", parsed)
r.check(parsed["security"]["level"] == "notice", "чужий рівень для безпеки відкинуто")
r.check(alerts.normalize_rules("{битий") == defaults, "битий JSON → типові правила")

from shop.services import shop_settings                   # noqa: E402

base = shop_settings.ShopSettings.from_env()


def with_rules(raw: dict):
    base.log_alert_rules = json.dumps(raw)
    shop_settings.prime_cache(base)


handler = alerts.TelegramErrorHandler("api")
with_rules({})
r.check(handler.wants(make(level=logging.ERROR)), "помилка системи → шлемо")
r.check(not handler.wants(make(level=logging.WARNING)), "попередження → мовчимо")
with_rules({"system": {"enabled": False}})
r.check(not handler.wants(make(level=logging.CRITICAL)), "вимкнений розділ мовчить")
token = current_section.set("panel")
r.check(handler.wants(make(level=logging.ERROR)), "інші розділи працюють далі")
with_rules({"panel": {"level": "warning"}})
r.check(handler.wants(make(level=logging.WARNING)), "поріг warning пропускає попередження")
r.check(not handler.wants(make(level=logging.INFO)), "INFO не йде ніколи")
current_section.reset(token)

text = alerts.TelegramErrorHandler("bot")._compose(make("bot.handlers.chat", logging.ERROR))
r.check("<b>Бот</b>" in text and "bot" in text, "у сповіщенні названо розділ", text[:80])

security = alerts.TelegramSecurityHandler("api")
with_rules({})
r.check(security.filter(make("security", security=True, severity="notice")),
        "безпека: notice іде за замовчуванням")
with_rules({"security": {"level": "alarm"}})
r.check(not security.filter(make("security", security=True, severity="notice")),
        "безпека з порогом alarm: notice мовчить")
r.check(security.filter(make("security", security=True, severity="alarm")),
        "безпека з порогом alarm: alarm іде")
with_rules({"security": {"enabled": False}})
r.check(not security.filter(make("security", security=True, severity="alarm")),
        "вимкнена безпека мовчить")
with_rules({})

print("\n--- невдала доставка лишає слід ---")
captured = []


class Catch(logging.Handler):
    def emit(self, rec):
        captured.append(rec)


catcher = Catch()
logging.getLogger("alerts").addHandler(catcher)
logging.getLogger("alerts").setLevel(logging.INFO)


async def fake_fail(text):
    return {"ok": False, "status": 400, "reason": "telegram",
            "description": "Bad Request: message thread not found"}


async def fake_ok(text):
    return {"ok": True, "status": 200, "reason": "", "description": ""}


original = alerts.send_to_channel
alerts.send_to_channel = fake_fail
asyncio.run(handler._deliver("x", "site"))
failed = [c for c in captured if getattr(c, "event", "") == "alerts.failed"]
r.check(failed and failed[0].levelno == logging.WARNING
        and "thread not found" in failed[0].getMessage(),
        "відмова Telegram записана з причиною", [c.getMessage() for c in captured])
r.check(handler._sending is False, "прапорець рекурсії знято після спроби")
alerts.send_to_channel = fake_ok
asyncio.run(handler._deliver("x", "site"))
r.check(any(getattr(c, "event", "") == "alerts.sent" and c.alertSection == "site"
            for c in captured), "успішна доставка теж видна, з розділом")
alerts.send_to_channel = original
logging.getLogger("alerts").removeHandler(catcher)

# --------------------------------------------------------------------- API

now = datetime.now(timezone.utc)


def at(minutes_ago: float) -> str:
    return (now - timedelta(minutes=minutes_ago)).isoformat()


def write(name: str, records: list) -> None:
    with (LOG_DIR / name).open("w", encoding="utf-8") as handle:
        for item in records:
            handle.write((item if isinstance(item, str)
                          else json.dumps(item, ensure_ascii=False)) + "\n")


OLD_DAY = (now - timedelta(days=3)).strftime("%Y-%m-%d")
# Прокручена копія: старий запис без поля section (як до оновлення).
write("api.log.1", [
    {"time": f"{OLD_DAY}T09:00:00+00:00", "service": "api", "level": "error",
     "logger": "api.request", "path": "/api/web/checkout", "event": "http.request",
     "message": "старий збій сайту", "requestId": "old1"},
])
write("api.log", [
    {"time": at(30), "service": "api", "level": "info", "logger": "api.request",
     "path": "/api/web/catalog", "event": "http.request", "message": "сайт ок",
     "requestId": "s1", "section": "site"},
    {"time": at(20), "service": "api", "level": "error", "logger": "api",
     "message": "панель впала", "event": "boom", "requestId": "p1", "section": "panel"},
    {"time": at(10), "service": "api", "level": "warning", "logger": "shop.services.novaposhta",
     "message": "НП не відповіла", "event": "np.timeout", "section": "integrations"},
    {"time": at(5), "service": "api", "level": "info", "logger": "security",
     "message": "дубль безпеки", "event": "security.login.failed", "security": True},
    "не JSON",
])
write("bot.log", [
    {"time": at(25), "service": "bot", "level": "error", "logger": "bot.handlers.chat",
     "message": "бот не зміг", "event": "bot.fail"},
    {"time": at(15), "service": "bot", "level": "info", "logger": "aiogram.dispatcher",
     "message": "update"},
])
write("security.log", [
    {"time": at(5), "service": "security", "level": "info", "logger": "security",
     "message": "невдалий вхід", "event": "security.login.failed", "severity": "notice",
     "security": True},
])
write("scheduler.log", [
    {"time": at(40), "service": "scheduler", "level": "info", "logger": "scheduler",
     "message": "тік", "event": "scheduler.tick"},
])

import httpx                                              # noqa: E402
from api.auth import create_token                         # noqa: E402
from api.main import app                                  # noqa: E402
from shop.entities import OperatorRole                    # noqa: E402

SYSADMIN = create_token("root", OperatorRole.SYSADMIN, 0, "Root")
ADMIN = create_token("shopadmin", OperatorRole.ADMIN, 5, "Адмін")


async def scenario():
    from shop.db import init_db
    from shop.repo.factory import open_repo

    await init_db()
    async with open_repo() as repo:
        await seed_operators(repo, {5: ("shopadmin", "Адмін", OperatorRole.ADMIN)})

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        H = {"Authorization": f"Bearer {SYSADMIN}"}
        A = {"Authorization": f"Bearer {ADMIN}"}

        print("\n--- зведення за розділами ---")
        resp = await client.get("/api/logs/sections", headers=H)
        r.check(resp.status_code == 200, "зведення віддається", resp.status_code)
        body = resp.json()
        by = {s["id"]: s for s in body["sections"]}
        r.check(set(by) == set(IDS), "усі розділи на місці", sorted(by))
        r.check(by["panel"]["stats"]["errors"] == 1
                and by["panel"]["stats"]["lastError"]["message"] == "панель впала",
                "помилка панелі порахована й названа", by["panel"]["stats"])
        r.check(by["bot"]["stats"]["errors"] == 1, "помилка бота", by["bot"]["stats"])
        r.check(by["integrations"]["stats"]["warnings"] == 1, "попередження інтеграцій")
        r.check(by["security"]["stats"]["warnings"] == 1,
                "подія безпеки — один раз, без дубля з api.log", by["security"]["stats"])
        r.check(sum(by["panel"]["stats"]["hourly"]) == 1
                and len(by["panel"]["stats"]["hourly"]) == 24, "погодинний ряд")
        r.check(by[SITE]["stats"]["errors"] == 0,
                "старий збій за межами доби не рахується")
        r.check(by["panel"]["alert"] == {"enabled": True, "level": "error"},
                "поруч — правило сповіщень")
        r.check("configured" in body["alerts"], "видно, чи налаштовано канал")
        resp = await client.get("/api/logs/sections", headers=A)
        r.check(resp.status_code == 403, "адміністратору закрито", resp.status_code)

        print("\n--- читання за розділом ---")
        resp = await client.get(f"/api/logs?section={SITE}", headers=H)
        recs = resp.json()["records"]
        r.check([x.get("requestId") for x in recs if x.get("requestId")][:2] == ["s1", "old1"],
                "розділ читає й прокручений файл, найновіші першими",
                [x.get("requestId") for x in recs])
        r.check(all(x["section"] == SITE for x in recs), "лише записи розділу")
        r.check(next(x for x in recs if x.get("requestId") == "old1")["section"] == SITE,
                "старий рядок без section отримав розділ при читанні")

        resp = await client.get(f"/api/logs?section={SITE}&since={OLD_DAY}&until={OLD_DAY}",
                                headers=H)
        r.check([x["requestId"] for x in resp.json()["records"]] == ["old1"],
                "фільтр за давнім днем знаходить запис у прокрученому файлі",
                resp.json()["records"])

        resp = await client.get("/api/logs?section=bot", headers=H)
        r.check({x["message"] for x in resp.json()["records"]} == {"бот не зміг", "update"},
                "бот зібраний з bot.log", resp.json()["records"])

        resp = await client.get("/api/logs?section=security", headers=H)
        # Сам набір теж породжує події безпеки (відмови адміністратору),
        # тож рахуємо не кількість, а відсутність дубля з api.log.
        msgs = [x["message"] for x in resp.json()["records"]]
        r.check("невдалий вхід" in msgs and "дубль безпеки" not in msgs,
                "безпека — лише з security.log", msgs)

        resp = await client.get("/api/logs?section=all&level=error", headers=H)
        msgs = [x["message"] for x in resp.json()["records"]]
        r.check(msgs[:2] == ["панель впала", "бот не зміг"] and "старий збій сайту" in msgs,
                "усі розділи однією стрічкою за часом", msgs)

        resp = await client.get("/api/logs?section=nope", headers=H)
        r.check(resp.status_code == 404, "невідомий розділ — 404", resp.status_code)

        resp = await client.get("/api/logs?service=api&requestId=old1", headers=H)
        r.check(resp.json()["returned"] == 1, "і за сервісом прокручений файл видно")

        resp = await client.get("/api/logs/events?section=integrations", headers=H)
        r.check([e["event"] for e in resp.json()["events"]] == ["np.timeout"],
                "події фільтра — в межах розділу", resp.json())

        print("\n--- скачування ---")
        resp = await client.get(f"/api/logs/sections/{SITE}/download?limit=1", headers=H)
        r.check(resp.status_code == 200 and resp.headers.get("x-records") == "1",
                "частковий файл розділу", resp.status_code)
        resp = await client.get(f"/api/logs/sections/{SITE}/download?full=1", headers=H)
        lines = [json.loads(x) for x in resp.text.splitlines() if x.strip()]
        r.check([x.get("requestId") for x in lines] == ["old1", "s1"],
                "повний розділ — з усіх файлів, у хронологічному порядку",
                [x.get("requestId") for x in lines])
        r.check("-full.log" in resp.headers.get("content-disposition", ""),
                "назва файлу каже, що він повний")

        resp = await client.get("/api/logs/api/download?full=1", headers=H)
        r.check("старий збій сайту" in resp.text and "не JSON" in resp.text
                and resp.text.index("старий збій") < resp.text.index("панель впала"),
                "повний журнал сервісу — з прокрученою копією, старе вгорі")

        resp = await client.get("/api/logs/archive?scope=api", headers=H)
        names = sorted(zipfile.ZipFile(io.BytesIO(resp.content)).namelist())
        r.check(names == ["api.log", "api.log.1"], "архів — сирі файли", names)
        resp = await client.get("/api/logs/archive", headers=H)
        r.check(resp.status_code == 200 and int(resp.headers["x-files"]) >= 5,
                "архів усього журналу", resp.headers.get("x-files"))
        for evil in ("../etc", "API", "api.log"):
            resp = await client.get(f"/api/logs/archive?scope={evil}", headers=H)
            r.check(resp.status_code == 404, f"архів: відхилено {evil!r}", resp.status_code)
        resp = await client.get("/api/logs/sections/../../etc/download", headers=H)
        r.check(resp.status_code == 404, "обхід шляху в розділі", resp.status_code)
        resp = await client.get("/api/logs/archive", headers=A)
        r.check(resp.status_code == 403, "архів закритий адміністратору")

        print("\n--- керування сповіщеннями ---")
        resp = await client.get("/api/logs/alerts", headers=H)
        state = resp.json()
        r.check(resp.status_code == 200 and len(state["rules"]) == len(IDS),
                "правила видно", resp.status_code)
        r.check(next(x for x in state["rules"] if x["section"] == "security")["levels"]
                == ["notice", "alarm"], "для безпеки — шкала критичності")

        resp = await client.put("/api/logs/alerts", headers=H, json={"rules": {
            "bot": {"enabled": False, "level": "error"},
            "panel": {"enabled": True, "level": "warning"}}})
        r.check(resp.status_code == 200, "правила збережено", resp.text[:200])
        rules = {x["section"]: x for x in resp.json()["rules"]}
        r.check(rules["bot"]["enabled"] is False and rules["panel"]["level"] == "warning",
                "відповідь — уже нові правила")
        r.check(alerts.rules()["bot"]["enabled"] is False,
                "обробник сповіщень бачить нові правила одразу")
        resp = await client.get("/api/logs/sections", headers=H)
        r.check({s["id"]: s for s in resp.json()["sections"]}["bot"]["alert"]["enabled"] is False,
                "зведення показує вимкнений розділ")

        resp = await client.put("/api/logs/alerts", headers=H,
                                json={"rules": {"nope": {"enabled": False}}})
        r.check(resp.status_code == 422, "невідомий розділ не зберігається", resp.status_code)
        resp = await client.put("/api/logs/alerts", headers=H,
                                json={"rules": {}, "chat": 1})
        r.check(resp.status_code == 422, "зайві поля відхиляються", resp.status_code)
        resp = await client.put("/api/logs/alerts", headers=A, json={"rules": {}})
        r.check(resp.status_code == 403, "адміністратор правил не змінює", resp.status_code)

        print("\n--- пробне сповіщення ---")
        sent = []

        async def fake_send(text):
            sent.append(text)
            return {"ok": True, "status": 200, "reason": "", "description": ""}

        alerts.send_to_channel = fake_send
        resp = await client.post("/api/logs/alerts/test", headers=H, json={"section": "bot"})
        alerts.send_to_channel = original
        r.check(resp.status_code == 200 and resp.json()["ok"] is True,
                "пробне сповіщення пішло", resp.text[:200])
        r.check(sent and "Бот" in sent[0] and "root" in sent[0],
                "у тексті розділ і хто перевіряв", sent)
        resp = await client.post("/api/logs/alerts/test", headers=H, json={})
        r.check(resp.json().get("reason") == "not_configured",
                "без чату — чесне «не налаштовано», а не тиша", resp.json())
        resp = await client.post("/api/logs/alerts/test", headers=A, json={})
        r.check(resp.status_code == 403, "адміністратор не шле пробних", resp.status_code)

        resp = await client.get("/api/logs/alerts", headers=H)
        r.check(any(x["event"] == "alerts.test" for x in resp.json()["recent"]),
                "перевірка видна в історії сповіщень", resp.json()["recent"][:3])


asyncio.run(scenario())
r.done()
