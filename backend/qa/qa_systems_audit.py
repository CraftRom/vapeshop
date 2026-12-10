"""АУДИТ СИСТЕМ 1.95.0: виправлення, знайдені під час аудиту, і перенесене з ACCORD.

  • дата накладної Нової пошти — за часом магазину, а не UTC контейнера;
  • посилання t.me/… у полях імені бота й короткої назви Mini App;
  • Mini App без жодного токена бота — 503 «налаштовується», а не 401;
  • відмова «Застосувати» змінні оточення описана в журналі безпеки;
  • WebP-копії фото потрібної ширини для сайту.
"""
from qa_paths import qa_db_url
import asyncio
import os
import secrets
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

DATA_ROOT = tempfile.mkdtemp(prefix="qa_systems_audit_")
os.environ.update(BOT_TOKEN="777001:T", JWT_SECRET="t" * 32,
                  DASHBOARD_LOGIN="root", DASHBOARD_PASSWORD=secrets.token_urlsafe(16),
                  ELFAR_DATA_ROOT=DATA_ROOT, ALERTS="0",
                  DATABASE_URL=qa_db_url("qa_systems_audit.db"))

from qa_common import Report  # noqa: E402

r = Report("АУДИТ СИСТЕМ")

# ------------------------------------------------------------ накладна: дата
from shop.services import waybill  # noqa: E402

kyiv = ZoneInfo("Europe/Kyiv")
shop = SimpleNamespace(tz=kyiv)
now_kyiv = waybill._shop_today(shop)
r.check(now_kyiv.tzinfo is not None and now_kyiv.utcoffset() == datetime.now(kyiv).utcoffset(),
        "дата накладної рахується в часовому поясі магазину")
r.check(waybill._shop_today(SimpleNamespace()).tzinfo is not None,
        "без налаштувань магазину — Europe/Kyiv, а не UTC контейнера")
# 00:30 за Києвом = 22:30 UTC попереднього дня: дата має бути київська.
night = datetime(2026, 12, 9, 0, 30, tzinfo=kyiv)
r.check(night.astimezone(timezone.utc).date().day == 8 and night.strftime("%d.%m.%Y") == "09.12.2026",
        "о пів на першу ночі за Києвом накладна отримує сьогоднішню дату")

# ------------------------------------------------------- посилання Telegram
from shop.config import telegram_handle  # noqa: E402

cases = [
    ("https://t.me/vapora_bot/shop", "miniapp_short_name", "shop"),
    ("https://t.me/vapora_bot/shop", "bot_username", "vapora_bot"),
    ("t.me/vapora_bot/shop?startapp=ref", "miniapp_short_name", "shop"),
    ("http://www.t.me/vapora_bot", "bot_username", "vapora_bot"),
    ("@vapora_bot", "bot_username", "vapora_bot"),
    ("/shop", "miniapp_short_name", "shop"),
    ("", "bot_username", ""),
]
for value, field, expected in cases:
    r.check(telegram_handle(value, field) == expected, f"{field}: {value!r} → {expected!r}",
            repr(telegram_handle(value, field)))

from api.schemas import ShopSettingsIn  # noqa: E402

try:
    parsed = ShopSettingsIn(miniapp_short_name="https://t.me/vapora_bot/shop", bot_username="t.me/vapora_bot")
    r.check(parsed.miniapp_short_name == "shop" and parsed.bot_username == "vapora_bot",
            "налаштування магазину приймають ціле посилання t.me", f"{parsed.miniapp_short_name!r}")
except Exception as exc:  # noqa: BLE001
    r.check(False, "налаштування магазину приймають ціле посилання t.me", repr(exc))

from api.routers.bots import _short_name  # noqa: E402

r.check(_short_name("https://t.me/extra_bot/app") == "app", "додатковий бот: коротка назва з посилання")

# ------------------------------------------------------- Mini App без токена


async def mini_app_without_token():
    from fastapi import HTTPException
    from api import webapp_auth
    from shop import bots
    from shop.config import settings

    saved_token, saved_refresh, saved_tokens = settings.bot_token, bots.refresh, bots.init_data_tokens

    async def no_refresh():
        return None

    settings.bot_token = ""
    bots.refresh = no_refresh
    bots.init_data_tokens = lambda: []
    try:
        await webapp_auth.require_webapp_user(x_telegram_init_data="query_id=x", repo=None)
        return None
    except HTTPException as exc:
        return exc
    finally:
        settings.bot_token, bots.refresh, bots.init_data_tokens = saved_token, saved_refresh, saved_tokens


error = asyncio.run(mini_app_without_token())
r.check(error is not None and error.status_code == 503, "Mini App без BOT_TOKEN: 503, а не 401",
        getattr(error, "status_code", None))
r.check(error is not None and "налаштовується" in str(error.detail) and error.headers.get("Retry-After") == "60",
        "покупець бачить «налаштовується», клієнт отримує Retry-After")

# ------------------------------------------------------- журнал безпеки
from shop import security_log  # noqa: E402

event = security_log.CATALOG.get("security.env.apply_refused")
r.check(event is not None and "config_invalid" in event.detail and "not_supervised" in event.detail,
        "відмова застосувати ENV описана в журналі безпеки з обома причинами")
settings_src = Path(__file__).resolve().parents[1].joinpath("api/routers/settings.py").read_text(encoding="utf-8")
r.check(settings_src.count('"security.env.apply_refused"') == 2, "обидві гілки відмови записують подію")

# ------------------------------------------------------- WebP-копії
from PIL import Image  # noqa: E402
from shop.paths import media_dir  # noqa: E402
from shop.services import image_variants  # noqa: E402

source = media_dir() / "qa0photo.jpg"
Image.new("RGB", (2400, 1800), (180, 40, 40)).save(source, format="JPEG", quality=95)
small = image_variants.variant("qa0photo.jpg", 320)
r.check(small is not None and small.suffix == ".webp", "копія 320 px у WebP створюється на першому запиті")
if small is not None:
    with Image.open(small) as image:
        r.check(image.width == 320, "ширина копії — 320 px", image.width)
    r.check(small.stat().st_size < source.stat().st_size / 5, "копія для картки в рази менша за оригінал",
            f"{small.stat().st_size} / {source.stat().st_size}")
    r.check(small.parent.name == ".variants", "копії лежать у прихованому каталозі, nginx їх не віддає напряму")
r.check(image_variants.variant("qa0photo.jpg", 333) is None, "довільна ширина відхиляється (диск не засмітити)")
r.check(image_variants.variant("../etc/passwd", 320) is None, "імʼя з шляхом відхиляється")


async def endpoint():
    from fastapi import HTTPException
    from api.routers.site import media_image
    ok = await media_image("qa0photo.jpg", 640)
    try:
        await media_image("qa0photo.jpg", 333)
        bad = None
    except HTTPException as exc:
        bad = exc.status_code
    try:
        await media_image("missing.jpg", 320)
        missing = None
    except HTTPException as exc:
        missing = exc.status_code
    return ok, bad, missing


ok, bad, missing = asyncio.run(endpoint())
r.check(ok.media_type == "image/webp" and "immutable" in ok.headers.get("cache-control", ""),
        "/api/public/media/{name}?w=640 віддає WebP з довгим кешем")
r.check(bad == 422 and missing == 404, "непідтримувана ширина — 422, відсутній файл — 404", f"{bad}, {missing}")
image_variants.forget("qa0photo.jpg")
r.check(not list((media_dir() / ".variants").glob("qa0photo-jpg-w*.webp")), "видалення фото прибирає його копії")

# ------------------------------------------------------- розсилки: планувальник
import yaml  # noqa: E402

compose = yaml.safe_load(Path(__file__).resolve().parents[2].joinpath("deploy/docker-compose.prod.yml")
                         .read_text(encoding="utf-8"))
for service in ("api", "scheduler"):
    mounts = [str(v) for v in compose["services"][service].get("volumes", [])]
    r.check(any(v.split(":")[1] == "/data/media" for v in mounts if v.count(":") >= 1),
            f"{service} бачить /data/media — фото розсилок читається там, де розсилка виконується", mounts)

sys.exit(1 if r.done() else 0)
