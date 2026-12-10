"""ІНТЕГРАЦІЇ 1.95.2: висновки з журналу інтеграцій продакшну (08–10.12.2026).

  • Нова пошта «To many requests; Try again after 0.5 seconds» — пауза й
    повтор, а не новий запит іншим варіантом і 502 покупцю;
  • відповідь менеджера клієнту переживає обрив зʼєднання з Telegram;
  • seo/exists 403 — штатний сигнал nginx, не warning; адреса є в журналі.
"""
import asyncio
import logging
import os
import sys

os.environ.update(BOT_TOKEN="777001:T", JWT_SECRET="t" * 32, DASHBOARD_PASSWORD="x" * 16)

from qa_common import Report  # noqa: E402

r = Report("ІНТЕГРАЦІЇ")

from shop.services import novaposhta as np  # noqa: E402

THROTTLED = {"success": False, "data": [],
             "errors": ["To many requests; Try again after 0.5 seconds"]}
WAREHOUSE = {"success": True, "data": [{"Ref": "w1", "Description": "Відділення №1", "Number": "1",
                                        "ShortAddress": "вул. Тестова, 1", "CityRef": "c1"}]}
calls = []
script = []
sleeps = []


async def fake_post(payload):
    calls.append(payload["methodProperties"])
    return script.pop(0) if script else WAREHOUSE


async def fake_sleep(delay):
    sleeps.append(delay)


np._post = fake_post
real_sleep = asyncio.sleep
np.asyncio.sleep = fake_sleep


def reset(*responses):
    np.reset_cache()
    calls.clear(); sleeps.clear(); script[:] = list(responses)


async def scenario():
    reset(THROTTLED)
    rows = await np.warehouses("key-a", "c1", "s1")
    r.check(len(rows) == 1, "одна відмова за лімітом — пауза й повтор, відділення знайдено", str(rows))
    r.check(sleeps and 0.4 <= sleeps[0] <= 1.5, "пауза береться з тексту перевізника (0.5 с)", str(sleeps))
    r.check(len(calls) == 2 and all("CityRef" in c for c in calls),
            "під час ліміту не пробуємо SettlementRef: лише повтор того самого запиту", str(calls))

    reset(THROTTLED, THROTTLED, THROTTLED, THROTTLED, THROTTLED)
    try:
        await np.warehouses("key-b", "c1", "s1")
        r.check(False, "стійкий ліміт — тимчасова недоступність")
    except np.NovaPoshtaUnavailable:
        r.check(True, "стійкий ліміт — тимчасова недоступність (вітрина пропонує ручне введення)")
    except Exception as exc:  # noqa: BLE001
        r.check(False, "стійкий ліміт — тимчасова недоступність", repr(exc))
    r.check(len(calls) == np.THROTTLE_RETRIES + 1,
            "стійкий ліміт не множить запити на кожен варіант пошуку", str(len(calls)))

    reset({"success": False, "data": [], "errors": ["CityRef is invalid"]})
    rows = await np.warehouses("key-c", "c1", "s1")
    r.check(len(rows) == 1 and not sleeps and len(calls) == 2,
            "справжня відмова для CityRef і далі переходить на SettlementRef без паузи", str(calls))

    reset({"success": False, "data": [], "errors": ["API key expired"]})
    try:
        await np._call("key-d", "Address", "getWarehouses", {})
        r.check(False, "відмова через ключ лишається NovaPoshtaRejected")
    except np.NovaPoshtaRejected:
        r.check(not sleeps, "відмова через ключ лишається NovaPoshtaRejected, без повторів")


asyncio.run(scenario())
np.asyncio.sleep = real_sleep

# --------------------------------------------------- Telegram: обрив зʼєднання
from aiogram.exceptions import TelegramNetworkError, TelegramRetryAfter  # noqa: E402
from aiogram.methods import SendMessage  # noqa: E402

from shop import telegram_text  # noqa: E402

method = SendMessage(chat_id=1, text="x")


class FlakyBot:
    def __init__(self, errors):
        self.errors = list(errors); self.sent = 0

    async def send_message(self, chat_id, text, **kw):
        if self.errors:
            raise self.errors.pop(0)
        self.sent += 1
        return "ok"


async def telegram():
    telegram_text.asyncio.sleep = fake_sleep
    sleeps.clear()
    reset_error = TelegramNetworkError(method, "HTTP Client says - ClientConnectorError: Cannot connect to host "
                                       "api.telegram.org:443 ssl:default [Connection reset by peer]")
    bot = FlakyBot([reset_error])
    result = await telegram_text.send_html(bot, 1, "Відповідь менеджера")
    r.check(result == "ok" and bot.sent == 1, "обрив до зʼєднання — повтор, відповідь доставлена")

    bot = FlakyBot([TelegramRetryAfter(method, "Flood control exceeded", retry_after=2)])
    await telegram_text.send_html(bot, 1, "x")
    r.check(bot.sent == 1 and 2 in sleeps, "Telegram просить зачекати 2 с — чекаємо й надсилаємо")

    timeout = TelegramNetworkError(method, "HTTP Client says - Request timeout error")
    bot = FlakyBot([timeout])
    try:
        await telegram_text.send_html(bot, 1, "x")
        r.check(False, "тайм-аут не повторюється (міг уже дійти — без дублів)")
    except TelegramNetworkError:
        r.check(bot.sent == 0, "тайм-аут не повторюється (міг уже дійти — без дублів)")

    bot = FlakyBot([TelegramRetryAfter(method, "Flood", retry_after=60)])
    try:
        await telegram_text.send_html(bot, 1, "x")
        r.check(False, "довга пауза Telegram не тримає запит менеджера хвилину")
    except TelegramRetryAfter:
        r.check(True, "довга пауза Telegram не тримає запит менеджера хвилину")
    telegram_text.asyncio.sleep = real_sleep


asyncio.run(telegram())

# --------------------------------------------------- seo/exists у журналі
from api import request_log  # noqa: E402

r.check(403 in request_log.EXPECTED_STATUS.get("/api/public/seo/exists", ()),
        "403 від seo/exists записується як info, а не warning")
import inspect  # noqa: E402

from api.routers import seo as seo_router  # noqa: E402

r.check("seo.page_missing" in inspect.getsource(seo_router.exists),
        "відсутня сторінка сайту записується з самою адресою")

sys.exit(1 if r.done() else 0)
