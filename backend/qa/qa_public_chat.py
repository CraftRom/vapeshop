"""ПУБЛІЧНІ ЧАТИ: у групі бот відповідає лише на /shop, решту лишає людям."""
from qa_paths import qa_db_path, qa_db_url
import os
import sys

sys.path.insert(0, "/tmp")
os.environ.update(BOT_TOKEN="777001:T", JWT_SECRET="t" * 32,
                  BOT_USERNAME="elfar1_bot",
                  DATABASE_URL=qa_db_url('qa_public.db'))

from qa_common import Report                      # noqa: E402

r = Report("ПУБЛІЧНІ ЧАТИ")

from bot.greeting import (                        # noqa: E402
    PRIVATE_ONLY_COMMANDS, PUBLIC_COMMANDS,
    is_command_trigger, is_private_only_command,
)


# --------------------------------------------------------------- команди

print("\n--- /shop працює в групі ---")
for text in ("/shop", "/shop@elfar1_bot", "/SHOP", "  /shop  ", "/shop покажи"):
    r.check(is_command_trigger(text), f"публічна команда: {text!r}")

print("\n--- /start у групі мовчить ---")
for text in ("/start", "/start@elfar1_bot", "/START", "/start ref_123"):
    r.check(not is_command_trigger(text), f"не відповідає на {text!r}")
    r.check(is_private_only_command(text), f"розпізнано як приватну: {text!r}")

print("\n--- інші приватні команди теж мовчать ---")
for text in ("/cart", "/profile", "/orders", "/magazin"):
    r.check(not is_command_trigger(text), f"не публічна: {text}")
    r.check(is_private_only_command(text), f"приватна: {text}")

r.check("/start" not in PUBLIC_COMMANDS, "/start не в переліку публічних")
r.check("/shop" in PUBLIC_COMMANDS, "/shop у переліку публічних")
r.check("/start" in PRIVATE_ONLY_COMMANDS, "/start у переліку приватних")

print("\n--- випадковий текст не збуджує бота ---")
for text in ("привіт усім", "хтось брав тут щось?", "shop", "старт", ""):
    r.check(not is_command_trigger(text), f"мовчить на {text!r}")


# ------------------------------------------------- автовідповідей немає

print("\n--- у групі бот не відповідає на розмову ---")
import importlib.util                              # noqa: E402
import inspect                                     # noqa: E402

from bot import middlewares                        # noqa: E402

source = inspect.getsource(middlewares)
r.check(importlib.util.find_spec("bot.faq") is None, "модуля автовідповідей немає")
r.check("import faq" not in source and "PUBLIC_COOLDOWN" not in source,
        "посередник групи не має зіставлення з FAQ і пауз між відповідями")

# ------------------------------------------------- адмінський чат не всеїдний

print("\n--- щілина для персоналу вузька ---")
from bot.middlewares import PrivateOnlyMiddleware      # noqa: E402

mw = PrivateOnlyMiddleware
r.check("/stats" in mw.ADMIN_COMMANDS, "/stats дозволений персоналу")
r.check("ao:" in mw.ADMIN_CALLBACKS, "кнопки статусу замовлень дозволені")

# Найважливіше: у щілину не має пролізти нічого зайвого. Саме через широкий
# виняток бот відповідав у групі на випадковий набір літер.
for forbidden in ("/start", "/cart", "/profile", "/orders", "/shop"):
    r.check(forbidden not in mw.ADMIN_COMMANDS,
            f"{forbidden} не проходить як адмінська команда")
for forbidden in ("chat:", "faq:", "age:", "cart:"):
    r.check(forbidden not in mw.ADMIN_CALLBACKS,
            f"кнопка {forbidden} не проходить як адмінська")

r.check(len(mw.ADMIN_COMMANDS) <= 3,
        f"перелік команд короткий: {mw.ADMIN_COMMANDS}")

print("\n--- випадковий текст в адмінському чаті ---")
# Те, що бачив користувач на скріншоті: «Члвлв» отримувало відповідь
# менеджера. Тепер такий текст не є ні публічною командою, ні згадкою.
for junk in ("Члвлв", "Члвлвьвж", "асдф", "?"):
    r.check(not is_command_trigger(junk), f"не команда: {junk!r}")
    r.check(not is_private_only_command(junk), f"не приватна команда: {junk!r}")

print("\n--- входи у вітрину ---")
# Reply Keyboard WebApp у Telegram є Simple WebView. Він не є тим самим
# авторизованим контекстом, що inline/menu WebView, тому вітрина, яка
# покладається на initData користувача, не має запускатися цим шляхом.
import pathlib                                                       # noqa: E402

from bot import keyboards as _kb                                     # noqa: E402
from shop.services.shop_settings import current as _now              # noqa: E402
from shop.services.shop_settings import prime_cache as _prime        # noqa: E402

_shop = _now()
_shop.public_url = "https://example.test"
_prime(_shop)

_menu = _kb.main_menu()
_shop_buttons = [
    button for row in _menu.keyboard for button in row
    if getattr(button, "text", "") == "🛍 Відкрити магазин"
]
r.check(len(_shop_buttons) == 1, "нижня кнопка магазину присутня рівно один раз")
r.check(
    bool(_shop_buttons) and getattr(_shop_buttons[0], "web_app", None) is None,
    "нижня кнопка є текстовою: Simple WebView більше не відкриває анонімну сесію",
)
_inline = _kb.open_shop()
r.check(_inline is not None, "авторизована inline-кнопка вітрини існує")
r.check(
    _inline and any(
        getattr(button, "url", "") == "https://t.me/elfarshop_bot/elfar"
        for row in _inline.inline_keyboard for button in row
    ),
    "inline-кнопка веде на канонічний Named Mini App",
)
_start_source = pathlib.Path("bot/handlers/start.py").read_text()
r.check('F.text == "🛍 Відкрити магазин"' in _start_source,
        "натискання нижньої текстової кнопки має окремий handler")
r.check('F.text == "ℹ️ Довідка"' in _start_source and 'Command("help")' in _start_source,
        "кнопка «Довідка» більше не помилково запускає магазин")
r.check("_offer_shop" in _start_source,
        "handler магазину надсилає авторизовану inline-кнопку")

r.done()
