"""Кілька ботів одного магазину: реєстр, маршрутизація, Mini App, вебхук, polling.

Справжній HTTP + SQLite. Telegram підмінено ботами-записувачами: кожен
пам'ятає, що й кому надіслав, тож видно, ЯКИМ ботом пішло повідомлення.
"""
import asyncio
import hashlib
import hmac
import io
import json
import os
import secrets
import time
from types import SimpleNamespace
from urllib.parse import urlencode

from cryptography.fernet import Fernet

os.environ.setdefault("DATA_ENCRYPTION_KEY", Fernet.generate_key().decode())

from qa_paths import qa_db_path  # noqa: E402
from qa_common import TOKEN, Report, boot, init_data  # noqa: E402

app, Session, fake = boot(qa_db_path("qa_multibot.db"))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from shop import bots, models as m  # noqa: E402
from shop.repo.sql import SqlRepository  # noqa: E402

r = Report("MULTIBOT")
c = TestClient(app)

EXTRA_TOKEN = "888002:" + "E" * 35
OTHER_TOKEN = "888003:" + "O" * 35
BROKEN_TOKEN = "888004:" + "B" * 35
FLAKY_TOKEN = "888005:" + "F" * 35
FLAKY_FAILURES = {"left": 1}
STRANGER_TOKEN = "999009:" + "S" * 35
KNOWN = {
    EXTRA_TOKEN: {"id": 888002, "username": "elfar_two_bot", "first_name": "ELFar Два", "is_bot": True},
    OTHER_TOKEN: {"id": 888003, "username": "elfar_three_bot", "first_name": "ELFar Три", "is_bot": True},
    BROKEN_TOKEN: {"id": 888004, "username": "elfar_broken_bot", "first_name": "Зламаний", "is_bot": True},
    FLAKY_TOKEN: {"id": 888005, "username": "elfar_flaky_bot", "first_name": "Мережа", "is_bot": True},
    TOKEN: {"id": 777001, "username": "elfar1_bot", "first_name": "ELFar", "is_bot": True},
}


class Tg:
    """Бот-записувач: той самий інтерфейс aiogram, що використовує магазин."""

    def __init__(self, token):
        self.token = token
        self.id = int(token.split(":")[0])
        self.sent = []
        self.files = {}
        self.menu = None
        self.webhook = None
        self.commands = None

    async def send_message(self, chat_id, text, **kw):
        self.sent.append((chat_id, text, kw))
        return SimpleNamespace(message_id=len(self.sent))

    async def _media(self, chat_id, media, kind, **kw):
        self.sent.append((chat_id, media, kw))
        new_id = f"{self.id}-{kind}-{len(self.sent)}"
        self.files[new_id] = b"copy"
        item = SimpleNamespace(file_id=new_id)
        return SimpleNamespace(message_id=len(self.sent), photo=[item] if kind == "photo" else None,
                               document=item if kind == "document" else None)

    async def send_photo(self, chat_id, photo, **kw):
        return await self._media(chat_id, photo, "photo", **kw)

    async def send_document(self, chat_id, document, **kw):
        return await self._media(chat_id, document, "document", **kw)

    async def get_file(self, file_id):
        if file_id not in self.files:
            raise RuntimeError("Bad Request: wrong file identifier")
        return SimpleNamespace(file_path=f"photos/{file_id}.jpg", file_size=len(self.files[file_id]))

    async def download_file(self, path):
        file_id = path.split("/", 1)[1].rsplit(".", 1)[0]
        return io.BytesIO(self.files[file_id])

    async def get_me(self):
        if self.token == BROKEN_TOKEN:
            from aiogram.exceptions import TelegramUnauthorizedError
            from aiogram.methods import GetMe
            raise TelegramUnauthorizedError(method=GetMe(), message="Unauthorized")
        if self.token == FLAKY_TOKEN and FLAKY_FAILURES["left"] > 0:
            # Як 2026-12-03 о 20:04: Telegram на мить недоступний саме на старті.
            FLAKY_FAILURES["left"] -= 1
            from aiogram.exceptions import TelegramNetworkError
            from aiogram.methods import GetMe
            raise TelegramNetworkError(method=GetMe(), message="Cannot connect to host api.telegram.org:443")
        me = KNOWN[self.token]
        return SimpleNamespace(id=me["id"], username=me["username"], first_name=me["first_name"], is_bot=True)

    async def set_my_commands(self, commands):
        self.commands = commands

    async def set_chat_menu_button(self, menu_button):
        self.menu = menu_button

    async def get_chat_menu_button(self):
        return self.menu

    async def delete_webhook(self, drop_pending_updates=False):
        self.webhook = None

    async def set_webhook(self, url, **kw):
        self.webhook = url


bots.set_factory(Tg)


async def probe(token):
    if token not in KNOWN:
        raise RuntimeError("Unauthorized")
    return dict(KNOWN[token])

import api.routers.bots as bots_api  # noqa: E402
bots_api._probe = probe


def signed(tg_id, token, extra=None):
    fields = {"user": json.dumps({"id": tg_id, "first_name": "К"}), "auth_date": str(int(time.time()))}
    fields.update(extra or {})
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return {"X-Telegram-Init-Data": urlencode(fields)}


def run(coro):
    return asyncio.run(coro)


async def with_repo(fn):
    async with Session() as session:
        return await fn(SqlRepository(session))


A = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"login": "admin", "password": "secret"}).json()["access_token"]}
# Пароль генерується на кожен прогін: жодних облікових даних у репозиторії.
MANAGER_PASSWORD = "Qa-" + secrets.token_urlsafe(16)
c.post("/api/operators", json={"login": "manager", "name": "Менеджер", "password": MANAGER_PASSWORD, "role": "operator"}, headers=A)
M = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"login": "manager", "password": MANAGER_PASSWORD}).json()["access_token"]}

print("\n[панель] доступ і додавання")
state = c.get("/api/bots", headers=A)
r.check(state.status_code == 200 and state.json()["bots"] == [], "системний адміністратор бачить порожній список", state.text[:200])
r.check(state.json()["primary"]["botId"] == 777001 and state.json()["primary"]["username"] == "elfar1_bot",
        "основний бот описаний з BOT_TOKEN")
r.check(c.get("/api/bots", headers=M).status_code == 403, "менеджер не керує ботами")
import logging  # noqa: E402


class _Rejections(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records = []

    def emit(self, record):
        if getattr(record, "event", "") in ("bot.change.rejected", "http.validation_failed"):
            self.records.append(record)


rejections = _Rejections()
logging.getLogger().addHandler(rejections)
for name in ("api.request", "api.routers.bots"):
    logging.getLogger(name).addHandler(rejections)
r.check(c.post("/api/bots", json={"token": "not-a-token"}, headers=A).status_code == 422, "сміття замість токена відхилено")
r.check(c.post("/api/bots", json={"title": "x"}, headers=A).status_code == 422, "запит без токена відхилено")
reasons = [(getattr(rec, "event", ""), getattr(rec, "reason", "") or getattr(rec, "fields", "")) for rec in rejections.records]
r.check(any(ev == "bot.change.rejected" and "не схоже на токен" in why for ev, why in reasons),
        "причина відмови при додаванні бота записана в журнал", reasons)
r.check(any(ev == "http.validation_failed" and "body.token" in why for ev, why in reasons),
        "помилка перевірки полів записує, яке поле не пройшло", reasons)
r.check(not any("not-a-token" in str(vars(rec)) for rec in rejections.records), "значення полів (токени) у журнал не потрапляють")
logging.getLogger().removeHandler(rejections)
for name in ("api.request", "api.routers.bots"):
    logging.getLogger(name).removeHandler(rejections)
r.check(c.post("/api/bots", json={"token": STRANGER_TOKEN}, headers=A).status_code == 422, "токен, який Telegram не прийняв, відхилено")
r.check(c.post("/api/bots", json={"token": TOKEN + "A" * 30}, headers=A).status_code in (409, 422),
        "основний бот не додається вдруге")
r.check(c.post("/api/bots", json={"token": EXTRA_TOKEN, "miniappShortName": "bad name!"}, headers=A).status_code == 422,
        "некоректна коротка назва Mini App відхилена")
added = c.post("/api/bots", json={"token": EXTRA_TOKEN, "title": "Другий магазин"}, headers=A)
r.check(added.status_code == 201, "бот додано", added.text[:200])
body = added.text
r.check(EXTRA_TOKEN not in body and "EEEEEEEE" not in body, "токен ніколи не повертається в панель")
item = added.json()["bots"][0]
r.check(item["username"] == "elfar_two_bot" and item["title"] == "Другий магазин" and item["enabled"],
        "юзернейм узято з getMe, назва — з форми")
r.check(item["appLink"] == "https://t.me/elfar_two_bot?startapp", "без короткої назви — головний Mini App бота", item["appLink"])
stored = run(with_repo(lambda repo: repo.list_telegram_bots()))
r.check(stored[0]["token"].startswith("enc:v1:") and EXTRA_TOKEN not in stored[0]["token"], "токен у базі зашифровано")
r.check(c.post("/api/bots", json={"token": EXTRA_TOKEN}, headers=A).status_code == 409, "той самий бот удруге не додається")
extra_id = item["id"]

print("\n[ядро] реєстр і маршрутизація")
run(bots.refresh(force=True))
profile = bots.profile_for_id(888002)
r.check(profile is not None and profile.token == EXTRA_TOKEN and not profile.primary, "реєстр розшифровує токен")
r.check(bots.profile_for_id(777001).primary, "основний бот впізнається за id")
extra_bot = bots.bot_for(profile)
r.check(bots.bot_for(profile) is extra_bot, "один екземпляр Bot на токен")


async def routing():
    main = Tg(TOKEN)
    bots.adopt(main)
    out = {}
    out["staff_from_extra"] = await bots.staff(extra_bot)
    out["staff_from_main"] = await bots.staff(main)
    out["user_extra"] = await bots.for_user(main, SimpleNamespace(bot_id=888002))
    out["user_main"] = await bots.for_user(main, SimpleNamespace(bot_id=None))
    out["user_gone"] = await bots.for_user(main, SimpleNamespace(bot_id=123456))
    out["user_fake"] = await bots.for_user(fake, SimpleNamespace(bot_id=None))
    out["main"] = main
    return out

routes = run(routing())
r.check(routes["staff_from_extra"] is routes["main"], "адмінський чат — завжди основним ботом")
r.check(routes["staff_from_main"] is routes["main"], "основний для адмінського чату не підміняється")
r.check(routes["user_extra"] is extra_bot, "клієнту додаткового бота пишемо його ботом")
r.check(routes["user_main"] is routes["main"], "клієнту основного — основним")
r.check(routes["user_gone"] is routes["main"], "бот видалено — пишемо основним, а не мовчимо")
r.check(routes["user_fake"] is fake, "без додаткових даних переданий бот лишається як є")

print("\n[посилання] під бота контексту")
from shop.links import app_link, bot_name, chat_link  # noqa: E402

token = bots.active.set(profile)
try:
    r.check(app_link("chat_5") == "https://t.me/elfar_two_bot?startapp=chat_5", "кнопка чату веде в Mini App свого бота", app_link("chat_5"))
    r.check(chat_link("ref") == "https://t.me/elfar_two_bot?start=ref" and bot_name() == "elfar_two_bot", "посилання на чат — теж свого бота")
    r.check(bots.shop_name("ELFAR") == "Другий магазин", "додатковий бот має власну назву магазину", bots.shop_name("ELFAR"))
finally:
    bots.active.reset(token)
r.check(bots.shop_name("ELFAR") == "ELFAR", "основний бот і панель — назва з налаштувань")
untitled = bots.BotProfile(bot_id=5, token="", username="x_bot", title=" ")
token = bots.active.set(untitled)
try:
    r.check(bots.shop_name("ELFAR") == "ELFAR", "без назви бота — назва з налаштувань")
finally:
    bots.active.reset(token)
r.check(app_link("chat_5") == "https://t.me/elfarshop_bot/elfar?startapp=chat_5", "основний контекст не змінився")
named = bots.BotProfile(bot_id=1, token="", username="x_bot", miniapp_short_name="shop")
r.check(named.app_url("a b") == "https://t.me/x_bot/shop?startapp=a" or named.app_url("ab") == "https://t.me/x_bot/shop?startapp=ab",
        "Named Mini App додаткового бота")
r.check(bots.localize_url("https://t.me/elfarshop_bot/elfar?startapp=promo1", 888002) == "https://t.me/elfar_two_bot?startapp=promo1",
        "кнопка розсилки переводиться на Mini App бота отримувача")
r.check(bots.localize_url("https://example.com/x", 888002) == "https://example.com/x", "сторонні посилання не чіпаємо")

print("\n[Mini App] initData від додаткового бота")
cat = c.post("/api/catalog/categories", json={"name": "Одноразки", "sort_order": 0, "is_active": True}, headers=A).json()
pr = c.post("/api/catalog/products", json={"category_id": cat["id"], "name": "Elf Bar", "price": "350", "stock": 10, "is_active": True}, headers=A).json()
H2 = signed(9101, EXTRA_TOKEN)
boot_resp = c.get("/api/shop/bootstrap", headers=H2)
r.check(boot_resp.status_code == 200, "Mini App із додаткового бота автентифікується", boot_resp.text[:200])
r.check(c.get("/api/shop/bootstrap", headers=signed(9102, STRANGER_TOKEN)).status_code == 401, "чужий бот не проходить")
r.check(c.get("/api/shop/bootstrap", headers=init_data(9103)).status_code == 200, "основний бот працює як раніше")
import logging  # noqa: E402
from shop.client_logging import get_logger as storefront_logger  # noqa: E402


class _Grab(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records = []

    def emit(self, record):
        self.records.append(record)


grab = _Grab()
storefront_logger().addHandler(grab)
launch = {"event": "storefront.launch", "level": "info", "message": "Вітрина запущена"}
c.post("/api/shop/client-log", json=launch, headers=H2)
c.post("/api/shop/client-log", json=launch, headers=init_data(9103))
c.post("/api/shop/client-log", json=launch)
c.post("/api/shop/client-log", json=launch, headers={"X-Telegram-Init-Data": "query_id=x&hash=bad"})
storefront_logger().removeHandler(grab)
seen = [getattr(rec, "bot", None) for rec in grab.records]
r.check(len(seen) == 4 and seen[0] == "@elfar_two_bot" and getattr(grab.records[0], "botId", None) == 888002,
        "запуск Mini App у журналі показує бота, з якого її відкрито", seen)
r.check(getattr(grab.records[1], "botPrimary", None) is True, "запуск з основного бота позначено як основний", seen)
r.check(seen[2] is None and seen[3] is None, "без підпису чи з поганим підписом запис усе одно приймається, без бота", seen)
r.check(not any("hash=" in str(vars(rec)) for rec in grab.records), "initData у журнал вітрини не потрапляє")

own_config = c.get("/api/shop/config", headers=H2).json()
main_config = c.get("/api/shop/config", headers=init_data(9103)).json()
r.check(own_config["shop_name"] == "Другий магазин", "Mini App додаткового бота підписаний його назвою", own_config.get("shop_name"))
r.check(main_config["shop_name"] != "Другий магазин", "Mini App основного бота — назва магазину", main_config.get("shop_name"))
client = run(with_repo(lambda repo: repo.get_user_by_tg(9101)))
r.check(client.bot_id == 888002, "клієнт записаний на бота, з якого відкрив магазин", client.bot_id)
r.check(run(with_repo(lambda repo: repo.get_user_by_tg(9103))).bot_id is None, "клієнт основного лишається з NULL")
r.check(c.get("/api/shop/bootstrap", headers=init_data(9101)).status_code == 200
        and run(with_repo(lambda repo: repo.get_user_by_tg(9101))).bot_id == 888002,
        "Mini App основного бота за посиланням не забирає клієнта в бота, з яким у нього немає чату")

c.post("/api/shop/age-confirm", headers=H2)
c.post("/api/shop/cart", json={"product_id": pr["id"], "delta": 1}, headers=H2)
fake.sent.clear()
extra_bot.sent.clear()
order = c.post("/api/shop/checkout", json={"contact_surname": "Шевченко", "contact_name": "Тарас", "contact_patronymic": "Г",
    "contact_phone": "+380671112233", "city": "Київ", "address": "Відділення 1", "payment_method": "card"}, headers=H2)
r.check(order.status_code == 200, "замовлення з додаткового бота оформлено", order.text[:200])
oid = order.json().get("order_id")
saved = run(with_repo(lambda repo: repo.get_order(oid)))
r.check(saved.bot_id == 888002, "замовлення пам'ятає бота-джерело", saved.bot_id)
staff_texts = [t for _, t in fake.sent]
r.check(any(f"Замовлення №{oid}" in t and "Через бота: @elfar_two_bot" in t for t in staff_texts),
        "команда отримала замовлення основним ботом і бачить джерело", staff_texts[:2])
r.check(any(chat == 9101 for chat, *_ in extra_bot.sent), "підтвердження клієнту — його ботом")
r.check(not any(chat == 9101 for chat, *_ in fake.sent), "основний бот клієнту не пише")

print("\n[менеджер] відповіді й статуси йдуть ботом клієнта")
from shop.services import order_chat, support_chat  # noqa: E402
from shop.entities import OrderStatus  # noqa: E402


async def manager_flow():
    async with Session() as session:
        repo = SqlRepository(session)
        current = await repo.get_order(oid)
        current.user = await repo.get_user(current.user_id)
        before = len(extra_bot.sent)
        ok = await order_chat.send_to_client(fake, repo, current, "Відправимо сьогодні", "Олена")
        last = extra_bot.sent[-1]
        markup = last[2].get("reply_markup")
        url = markup.inline_keyboard[0][0].url if markup else ""
        tracked = await order_chat.send_tracking(fake, repo, current, "20450000000000")
        from shop.services.order_workflow import _notify_status
        status = await _notify_status(repo, fake, current, current, OrderStatus.PAID)
        return ok, tracked, status, url, len(extra_bot.sent) - before

ok, tracked, status, url, count = run(manager_flow())
r.check(ok and tracked and status[0], "відповідь, ТТН і статус доставлені", (ok, tracked, status))
r.check(count == 3 and not any(chat == 9101 for chat, *_ in fake.sent), "усе пішло додатковим ботом")
r.check(url.startswith("https://t.me/elfar_two_bot?startapp=chat_"), "кнопка «Відкрити чат» — у Mini App того ж бота", url)

print("\n[файли] file_id належить боту, який його отримав")
from api.chat_media import telegram_chat_file_response  # noqa: E402

extra_bot.files["receipt-1"] = b"\xff\xd8receipt"
resp = run(telegram_chat_file_response(fake, SimpleNamespace(file_id="receipt-1", file_kind="photo", file_name="Фото")))
r.check(resp.status_code == 200 and resp.body == b"\xff\xd8receipt", "панель відкриває вкладення з додаткового бота")


async def receipt_to_staff():
    from shop.services.notifications import notify_receipt
    async with Session() as session:
        repo = SqlRepository(session)
        current = await repo.get_order(oid)
        main = routes["main"]
        main.sent.clear()
        delivered = await notify_receipt(extra_bot, repo, current, {"file_id": "receipt-1", "file_kind": "photo", "file_name": "Фото"})
        return delivered, main.sent

delivered, staff_sent = run(receipt_to_staff())
r.check(delivered and staff_sent and not isinstance(staff_sent[0][1], str),
        "квитанцію в адмінський чат перезавантажено основним ботом")


async def product_photo():
    main = routes["main"]
    main.files["product-photo"] = b"jpeg"
    first = await bots.media_for(extra_bot, "product-photo")
    sent = await extra_bot.send_photo(1, first)
    bots.remember_media(extra_bot, "product-photo", sent)
    second = await bots.media_for(extra_bot, "product-photo")
    own = await bots.media_for(main, "product-photo")
    return first, second, own, sent

first, second, own, sent = run(product_photo())
r.check(not isinstance(first, str), "фото товару вперше перезавантажується для додаткового бота")
r.check(second == sent.photo[-1].file_id, "далі — file_id із кешу, без повторного завантаження")
r.check(own == "product-photo", "основний бот шле свій file_id без змін")

print("\n[бот] middleware")
from bot.middlewares import BotContextMiddleware, RepositoryMiddleware  # noqa: E402


async def middleware_flow():
    seen = []

    async def handler(event, data):
        seen.append((bots.current_profile(), data.get("user")))
        return "handled"

    ctx = BotContextMiddleware()
    other = bots.bot_for(bots.BotProfile(bot_id=888002, token=EXTRA_TOKEN))
    update = SimpleNamespace(update_id=501)
    first = await ctx(handler, update, {"bot": other})
    again = await ctx(handler, update, {"bot": other})
    profile_seen = seen[0][0]
    repo_mw = RepositoryMiddleware()
    data = {"bot": other, "event_from_user": SimpleNamespace(id=9201, is_bot=False, username=None, first_name="Б"),
            "event_chat": SimpleNamespace(type="private", id=9201)}
    await repo_mw(handler, SimpleNamespace(), data)
    async with Session() as session:
        stored = await SqlRepository(session).get_user_by_tg(9201)
    return first, again, profile_seen, stored

first, again, profile_seen, stored = run(middleware_flow())
r.check(first == "handled" and again is None, "повторний update_id того ж бота не обробляється вдруге")
r.check(profile_seen is not None and profile_seen.bot_id == 888002, "обробник бачить бота апдейта в контексті")
r.check(stored.bot_id == 888002, "людина, що написала додатковому боту, записана на нього")

print("\n[бот] привітання й кнопка магазину під бота")
from bot.handlers import start as start_handlers  # noqa: E402
from bot import texts as bot_texts  # noqa: E402


class _Msg:
    def __init__(self):
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def greet():
    class _State:
        async def clear(self):
            return None
    token = bots.active.set(profile)
    try:
        async with Session() as session:
            repo = SqlRepository(session)
            person = await repo.get_user_by_tg(9101)
            person.age_confirmed = True
            started, again = _Msg(), _Msg()
            await start_handlers.cmd_start(started, None, repo, person, _State())
            await start_handlers.cmd_shop(again, repo, person)
    finally:
        bots.active.reset(token)
    return started.answers, again.answers

started, again = run(greet())
r.check(started and "Ласкаво просимо до Другий магазин" in started[0], "/start у додатковому боті вітає його назвою", started[:1])
r.check(again == [bot_texts.OPEN_SHOP_HINT], "кнопка «Відкрити магазин» не повторює привітання, лише дає вхід", again)

print("\n[вебхук] апдейти всіх ботів однією адресою")
import api.routers.telegram as tg  # noqa: E402
fed = []


class FeedDp:
    async def feed_update(self, bot, update):
        fed.append(bot)

tg._instances = lambda: (fake, FeedDp())
secret = tg.webhook_header_secret()
payload = {"update_id": 7, "message": {"message_id": 1, "date": 0, "chat": {"id": 1, "type": "private"}, "text": "hi"}}
hook = c.post("/api/telegram/hook/888002", json=payload, headers={"X-Telegram-Bot-Api-Secret-Token": secret})
r.check(hook.status_code == 200 and fed and fed[-1] is extra_bot, "апдейт додаткового бота обробляє його бот", hook.text[:120])
hook = c.post("/api/telegram/hook/777001", json=payload, headers={"X-Telegram-Bot-Api-Secret-Token": secret})
r.check(hook.status_code == 200 and fed[-1] is fake, "основний — як і раніше")
r.check(c.post("/api/telegram/hook/999009", json=payload, headers={"X-Telegram-Bot-Api-Secret-Token": secret}).status_code == 409,
        "бот, якого немає в магазині, відхиляється")

print("\n[розсилки] кожному — його ботом")
from shop import telegram as raw  # noqa: E402
calls = []


class Client:
    async def post(self, url, **kw):
        calls.append((url, kw))
        return SimpleNamespace(status_code=200, json=lambda: {"ok": True})

res = run(raw.send_broadcast_once(9101, "Акція", None, "Магазин", "https://t.me/elfarshop_bot/elfar?startapp=sale",
                                  text_format="plain", client=Client(), token=EXTRA_TOKEN))
r.check(res.status == "sent" and EXTRA_TOKEN in calls[-1][0], "розсилка клієнту йде через Bot API його бота")
r.check(calls[-1][1]["json"]["reply_markup"]["inline_keyboard"][0][0]["url"] == "https://t.me/elfar_two_bot?startapp=sale",
        "кнопка розсилки веде в Mini App його бота")
# Будь-яке посилання на основного бота (імʼя з налаштувань), а не лише канонічний URL
main_name = bots.primary().name
r.check(bots.localize_url(f"https://t.me/{main_name}?start=hello", 888002) == "https://t.me/elfar_two_bot?start=hello",
        "посилання на чат основного бота → чат бота отримувача", bots.localize_url(f"https://t.me/{main_name}?start=hello", 888002))
r.check(bots.localize_url(f"https://t.me/{main_name.upper()}/shop?startapp=sale", 888002) == "https://t.me/elfar_two_bot?startapp=sale",
        "Named Mini App основного бота (будь-яка назва) → Mini App бота отримувача")
r.check(bots.localize_url(f"https://t.me/{main_name}?startapp", 888002) == "https://t.me/elfar_two_bot?startapp",
        "головний Mini App основного бота → бота отримувача")
r.check(bots.localize_url("https://t.me/some_channel", 888002) == "https://t.me/some_channel", "посилання на сторонній канал не чіпаємо")
r.check(bots.localize_url(f"https://t.me/{main_name}", None) == f"https://t.me/{main_name}", "клієнтам основного бота — без змін")

from shop.services import broadcast as broadcast_service  # noqa: E402


class Refuses:
    """Додатковий бот відповідає заданою відмовою, основний — доставляє."""

    def __init__(self, code, description):
        self.code, self.description, self.urls = code, description, []

    async def post(self, url, **kw):
        self.urls.append(url)
        if EXTRA_TOKEN in url:
            return SimpleNamespace(status_code=self.code, json=lambda: {
                "ok": False, "error_code": self.code, "description": self.description})
        return SimpleNamespace(status_code=200, json=lambda: {"ok": True})


item = SimpleNamespace(id=1, text="Акція", photo_url=None, button_text=None, button_url=None, text_format="plain")
for code, description in ((403, "Forbidden: bot was blocked by the user"), (401, "Unauthorized"),
                          (400, "Bad Request: chat not found")):
    client_ = Refuses(code, description)
    res = run(broadcast_service.deliver_via_bots(9102, item, client_, 888002))
    r.check(res.status == "sent" and len(client_.urls) == 2 and TOKEN in client_.urls[-1],
            f"бот клієнта відповів {code} — розсилка доходить основним ботом", (res, client_.urls))
client_ = Refuses(400, "Bad Request: can't parse entities")
res = run(broadcast_service.deliver_via_bots(9102, item, client_, 888002))
r.check(res.status == "failed" and len(client_.urls) == 1 and res.error.startswith("@elfar_two_bot: "),
        "помилка вмісту не повторюється іншим ботом і підписана ботом", res)


class BothRefuse(Refuses):
    async def post(self, url, **kw):
        self.urls.append(url)
        return SimpleNamespace(status_code=403, json=lambda: {
            "ok": False, "error_code": 403, "description": "Forbidden: bot can't initiate conversation with a user"})


client_ = BothRefuse(0, "")
res = run(broadcast_service.deliver_via_bots(9102, item, client_, 888002))
r.check(res.status == "failed" and "@elfar_two_bot" in res.error and "основний бот" in res.error,
        "обидва боти відмовили — у журналі видно відповідь кожного", res)
mapping = run(with_repo(lambda repo: repo.user_bot_ids([client.id, 1, 2])))
r.check(mapping == {client.id: 888002}, "репозиторій віддає ботів отримувачів одним запитом", mapping)

print("\n[статистика] замовлення й клієнти за ботами")
state = c.get("/api/bots", headers=A).json()
row = state["bots"][0]
r.check(row["orders"] == 1 and row["users"] >= 2 and float(row["revenue"]) > 0, "у додаткового бота свої клієнти й замовлення", row)
r.check(state["primary"]["orders"] == 0, "основний бот не отримав чужого замовлення")

print("\n[polling] один процес, усі боти паралельно, перезапуск на зміни")
from bot import runner as bot_runner  # noqa: E402
from bot.runner import Supervisor  # noqa: E402


class PollDp:
    def __init__(self):
        self.runs = []
        self._stop = None

    async def start_polling(self, *fleet, **kw):
        self.runs.append((fleet, kw))
        self._stop = asyncio.Event()
        await self._stop.wait()

    async def stop_polling(self):
        if self._stop is None:
            raise RuntimeError("Polling is not started")
        self._stop.set()


async def supervise():
    added = await with_repo(lambda repo: repo.add_telegram_bot({
        "bot_id": 888004, "token": BROKEN_TOKEN, "username": "elfar_broken_bot", "enabled": True}))
    main = Tg(TOKEN)
    dp = PollDp()
    sup = Supervisor(dp, main, reload_seconds=0.05)
    task = asyncio.create_task(sup.run())
    for _ in range(100):
        if dp.runs:
            break
        await asyncio.sleep(0.02)
    first = [b.token for b in dp.runs[0][0]]
    options = dp.runs[0][1]
    await with_repo(lambda repo: repo.add_telegram_bot({
        "bot_id": 888003, "token": OTHER_TOKEN, "username": "elfar_three_bot", "enabled": True}))
    for _ in range(200):
        if len(dp.runs) >= 2:
            break
        await asyncio.sleep(0.02)
    second = [b.token for b in dp.runs[-1][0]] if len(dp.runs) >= 2 else []
    # Мережевий збій на старті: бот повертається за секунди, а не за 5 хвилин.
    bot_runner.NETWORK_RETRY_SECONDS = 0.2
    await with_repo(lambda repo: repo.add_telegram_bot({
        "bot_id": 888005, "token": FLAKY_TOKEN, "username": "elfar_flaky_bot", "enabled": True}))
    for _ in range(300):
        if any(FLAKY_TOKEN in [b.token for b in run_[0]] for run_ in dp.runs):
            break
        await asyncio.sleep(0.02)
    flaky_back = any(FLAKY_TOKEN in [b.token for b in run_[0]] for run_ in dp.runs)
    broken_waits = sup._waiting(BROKEN_TOKEN)
    sup.stop()
    await asyncio.wait_for(task, 5)
    broken = await with_repo(lambda repo: repo.get_telegram_bot(added["id"]))
    three = bots.bot_for(bots.profile_for_id(888003))
    return first, second, options, broken, sup.restarts, three, flaky_back, broken_waits

first, second, options, broken, restarts, three, flaky_back, broken_waits = run(supervise())
r.check(flaky_back and FLAKY_FAILURES["left"] == 0, "бот, якому на старті завадив мережевий збій, підключається за секунди")
r.check(broken_waits, "бот із відкликаним токеном чекає довшої паузи, ніж мережевий збій")
from aiogram.exceptions import TelegramNetworkError, TelegramUnauthorizedError  # noqa: E402
from aiogram.methods import GetMe  # noqa: E402
bot_runner.NETWORK_RETRY_SECONDS = 15
net = TelegramNetworkError(method=GetMe(), message="x")
r.check([bot_runner.retry_delay(net, n) for n in (1, 2, 3, 6, 9)] == [15, 30, 60, 300, 300],
        "мережа: 15 с, далі вдвічі довше, не більше 5 хвилин")
r.check(bot_runner.retry_delay(TelegramUnauthorizedError(method=GetMe(), message="x"), 1) == 300,
        "відкликаний токен: одразу 5 хвилин")
r.check(first[0] == TOKEN and EXTRA_TOKEN in first, "основний і додатковий бот опитуються разом", first)
r.check(BROKEN_TOKEN not in first and "Unauthorized" in broken["last_error"], "бот із відкликаним токеном пропущено, причина видна в панелі")
r.check(options.get("handle_signals") is False and options.get("tasks_concurrency_limit") and options.get("close_bot_session") is False,
        "апдейти обробляються задачами з межею паралельності; сигнали — у супервізора", options)
r.check(OTHER_TOKEN in second and restarts >= 1, "новий бот підхоплено без рестарту процесу", second)
r.check(three.commands and three.menu is not None and three.webhook is None, "новому боту задано команди й кнопку меню, вебхук знято")

print("\n[панель] зміни й видалення")
patched = c.patch(f"/api/bots/{extra_id}", json={"enabled": False}, headers=A)
r.check(patched.status_code == 200 and not patched.json()["bots"][0]["enabled"], "бота вимкнено")
r.check(bots.profile_for_id(888002) is None, "вимкнений бот зникає з реєстру одразу")
r.check(c.patch(f"/api/bots/{extra_id}", json={"token": OTHER_TOKEN}, headers=A).status_code == 422, "токен чужого бота не підміняє цей")
r.check(c.patch(f"/api/bots/{extra_id}", json={"enabled": True, "miniappShortName": "shop"}, headers=A).json()["bots"][0]["appLink"]
        == "https://t.me/elfar_two_bot/shop", "коротка назва Mini App змінює посилання")
r.check(c.post(f"/api/bots/{extra_id}/check", headers=A).status_code == 200, "перевірку токена можна запустити з панелі")
gone = c.delete(f"/api/bots/{extra_id}", headers=A)
r.check(gone.status_code == 200 and all(b["id"] != extra_id for b in gone.json()["bots"]), "бота видалено")
r.check(run(with_repo(lambda repo: repo.get_user_by_tg(9101))).bot_id is None, "його клієнти повернулись до основного бота")
r.check(run(with_repo(lambda repo: repo.get_order(oid))).bot_id == 888002, "історія замовлення збережена")

print("\n[журнал] події безпеки")
from shop.security_log import describe  # noqa: E402
r.check(all(describe(code).code == code for code in ("security.bot.added", "security.bot.changed", "security.bot.deleted")),
        "додавання, зміна й видалення ботів — описані події безпеки")

run(bots.close_all())
raise SystemExit(1 if r.done() else 0)
