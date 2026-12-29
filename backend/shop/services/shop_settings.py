"""Налаштування магазину, які редагуються з панелі.

Значення з .env лишаються дефолтами: якщо в базі нічого не збережено,
працює те саме, що й раніше. Щойно адміністратор змінює параметр у панелі,
запис іде в базу і перекриває змінну оточення.

Читання кешується на короткий час: ці значення потрібні майже в кожному
кроці бота, а тягнути їх з бази щоразу — зайва затримка й квота Firestore.
"""
from __future__ import annotations

import os
import time
from dataclasses import asdict, dataclass, fields
from decimal import Decimal

from shop.config import canonical_public_url, settings
from shop.secret_crypto import encrypt_secret, decrypt_secret

# Скільки секунд довіряти закешованому значенню. У serverless процес живе
# менше, тож кеш майже не грає; на власному сервері він гарантує, що зміна
# з панелі доїде максимум за цей час.
CACHE_TTL_SECONDS = 30

# Інтеграційні секрети: зберігаються зашифрованими й ніколи не віддаються
# в панель — замість них відповідь містить ознаку «підключено». Перелік
# поіменний, щоб новий секрет потрапляв сюди свідомо, а не за збігом назви.
SECRET_FIELDS = (
    "novaposhta_api_key",
    "salesdrive_form_key",
    "salesdrive_api_key",
    "salesdrive_webhook_token",
)

# Параметри публічного сайту, які можна задати й у .env. Порожнє значення
# в панелі означає «діє змінна оточення» (як у ACCORD): свіжий деплой з
# заповненим .env працює без жодного запису в базу.
SITE_ENV_FALLBACK = {
    "site_url": "ELFAR_SITE_URL",
    "google_client_id": "ELFAR_GOOGLE_CLIENT_ID",
}


@dataclass
class ShopSettings:
    """Те, що можна змінити без редеплою."""

    shop_name: str
    currency: str
    min_age: int
    # Модулі лояльності. Вимкнений модуль має бути невидимим для клієнта,
    # а не просто неактивним: інакше в профілі висять нулі, а в оформленні —
    # перемикач, який нічого не робить.
    referral_enabled: bool
    referral_percent: Decimal
    bonus_enabled: bool
    bonus_max_percent: Decimal
    # Автоматична знижка за суму: від volume_discount_min дається
    # volume_discount_percent. Нульовий поріг або відсоток = модуль вимкнено.
    volume_discount_enabled: bool
    volume_discount_min: Decimal
    volume_discount_percent: Decimal
    card_number: str
    card_holder: str
    # Реквізити продавця для оферти й політики обробки даних
    seller_name: str
    seller_code: str
    seller_address: str
    seller_email: str
    seller_phone: str
    # Telegram-група
    admin_chat_id: int
    # Гілки форуму в адмінському каналі. 0 — писати в загальну стрічку.
    #
    # У каналі з темами повідомлення без message_thread_id падають у
    # «General», де їх ніхто не читає. Розділення потрібне ще й тому, що
    # замовлення й помилки сервера — різні за терміновістю потоки.
    # Умови доставки й оплати. Тримаємо тут, а не в текстах: ці цифри
    # міняє перевізник, і правити їх у трьох місцях — гарантія, що
    # десь лишиться стара.
    delivery_cost_from: int
    delivery_days: str
    cod_commission_percent: Decimal
    cod_commission_fixed: Decimal
    # Ключ до довідника Нової пошти. Єдине налаштування, яке не читається
    # назад: панель бачить лише ознаку «підключено» (novaposhta_connected).
    novaposhta_api_key: str
    novaposhta_sender_city: str
    novaposhta_sender_phone: str
    novaposhta_sender_warehouse_ref: str
    novaposhta_sender_warehouse: str
    novaposhta_cargo_description: str
    salesdrive_enabled: bool
    salesdrive_domain: str
    salesdrive_form_key: str
    # ID форми/бази заявок «ELFAR — Telegram Bot». Редагується з панелі.
    salesdrive_telegram_form_id: int
    salesdrive_api_key: str
    salesdrive_webhook_token: str
    salesdrive_site: str
    salesdrive_status_map: str
    salesdrive_payment_map: str
    salesdrive_shipping_map: str
    delivery_courier_enabled: bool
    delivery_weight_per_item: Decimal

    admin_topic_id: int
    chat_topic_id: int
    error_topic_id: int
    # Правила сповіщень за розділами журналу (JSON). Порожньо — типові:
    # помилки з усіх розділів, події безпеки від «notice». Редагується
    # зі сторінки журналу, а не з форми налаштувань.
    log_alert_rules: str
    admin_ids: str
    # Бот і Mini App
    bot_username: str
    miniapp_short_name: str
    public_url: str
    # Скільки годин живе вхід у панель. Політика, а не інфраструктура,
    # тож місце їй тут, а не в змінних оточення
    jwt_ttl_hours: int

    # --- Розсилки ---
    # Часовий пояс, у якому адміністратор задає час запуску й тихі години.
    # Зберігається як назва зони IANA, а не зсув: зсув ламається двічі на рік
    # на переході, і розсилка о 9:00 поїхала б на 8:00.
    timezone: str
    # Швидкість відправки. Telegram ріже приблизно на 30 повідомленнях за
    # секунду; менше значення — довша розсилка, але менший ризик 429.
    broadcast_rate_per_second: int
    # Тихі години: у цей проміжок розсилки не йдуть, дозрілі чекають ранку.
    # Рівні значення = тихих годин немає.
    quiet_hours_enabled: bool
    quiet_hours_start: int
    quiet_hours_end: int

    # --- Сервер ---
    # Нічний дамп бази. Робить планувальник — окремий cron на хості не
    # потрібен, і бекап не залежить від того, чи не зламався crontab.
    backup_enabled: bool
    backup_hour: int
    backup_retention_days: int
    # Скільки днів тримати файли логів застосунку
    log_retention_days: int
    # Верхня межа на порцію розсилки за один прохід
    broadcast_chunk: int

    # --- Публічний сайт ---
    # Поля з дефолтами: з ними from_env і старі записи в базі не змінюються.
    site_url: str = ""
    google_client_id: str = ""
    # Вікове підтвердження перед першим переглядом сайту (18+).
    site_age_gate: bool = True
    site_name: str = "Vaporka"
    # Блог на сайті: вимкнений ховає розділ, статті, посилання й sitemap блогу.
    blog_enabled: bool = True
    # Одне прохання про відгук у Telegram після отриманого замовлення
    # (shop/services/review_invites.py).
    review_invites_enabled: bool = False
    # Google Search Console (метод «тег HTML»): лише значення content.
    google_site_verification: str = ""
    site_hero_title: str = ""
    site_hero_text: str = ""
    support_hours: str = ""
    support_hours_2: str = ""
    shipping_weekdays: str = ""
    shipping_weekend: str = ""
    shipping_cutoff_weekdays: str = ""
    shipping_cutoff_weekend: str = ""
    instagram_url: str = ""
    telegram_channel_url: str = ""
    # Бот для посилань сайту: 0 — основний, інакше bot_id додаткового бота.
    site_bot_id: int = 0
    # Новорічний ефект сайту (сніг): проміжок «ДД.ММ», може переходити через
    # Новий рік (06.12 → 06.01). Дата — за часовою зоною магазину.
    site_festive_enabled: bool = True
    site_festive_from: str = "06.12"
    site_festive_to: str = "06.01"
    # Консоль Eruda (docs/QA_DEVICES_UA.md): відкривається лише з ?eruda=1 і
    # лише поки увімкнено тут. Вмикайте на час тестування, потім вимикайте.
    debug_console_enabled: bool = False

    def festive_now(self, moment=None) -> bool:
        """Чи показувати сайту новорічний ефект зараз (межі включно)."""
        if not self.site_festive_enabled:
            return False
        start, end = festive_day(self.site_festive_from), festive_day(self.site_festive_to)
        if start is None or end is None:
            return False
        from datetime import datetime, timezone as _utc
        local = (moment or datetime.now(_utc.utc)).astimezone(self.tz)
        today = (local.month, local.day)
        return start <= today <= end if start <= end else today >= start or today <= end

    def site(self, name: str) -> str:
        """Чинне значення параметра сайту: з панелі, інакше з оточення."""
        if name == "site_url" and os.getenv("SITE_DOMAIN", "").strip():
            # SITE_DOMAIN — єдине джерело правди: саме його nginx віддає сайту,
            # під нього сертифікат і TrustedHost. Поле панелі тоді ігнорується,
            # щоб посилання з Mini App і документів не розійшлися з доменом.
            return "https://" + os.getenv("SITE_DOMAIN", "").strip().lower().rstrip(".")
        value = str(getattr(self, name, "") or "").strip()
        env = SITE_ENV_FALLBACK.get(name)
        return value or (os.getenv(env, "").strip() if env else "")

    @property
    def site_origin(self) -> str:
        """https://домен сайту без шляху; порожньо, поки сайт не налаштовано."""
        from urllib.parse import urlsplit
        raw = self.site("site_url")
        parts = urlsplit(raw if "://" in raw else f"https://{raw}") if raw else None
        if not parts or not parts.hostname:
            return ""
        port = f":{parts.port}" if parts.port else ""
        return f"{parts.scheme}://{parts.hostname}{port}"

    @classmethod
    def from_env(cls) -> ShopSettings:
        return cls(
            shop_name=settings.shop_name,
            currency=settings.currency,
            min_age=settings.min_age,
            referral_enabled=settings.referral_enabled,
            referral_percent=Decimal(str(settings.referral_percent)),
            bonus_enabled=settings.bonus_enabled,
            bonus_max_percent=Decimal(str(settings.bonus_max_percent)),
            volume_discount_enabled=settings.volume_discount_enabled,
            volume_discount_min=Decimal(str(settings.volume_discount_min)),
            volume_discount_percent=Decimal(str(settings.volume_discount_percent)),
            card_number=settings.card_number,
            card_holder=settings.card_holder,
            seller_name=settings.seller_name,
            seller_code=settings.seller_code,
            seller_address=settings.seller_address,
            seller_email=settings.seller_email,
            seller_phone=settings.seller_phone,
            admin_chat_id=settings.admin_chat_id,
            delivery_cost_from=settings.delivery_cost_from,
            delivery_days=settings.delivery_days,
            cod_commission_percent=Decimal(str(settings.cod_commission_percent)),
            cod_commission_fixed=Decimal(str(settings.cod_commission_fixed)),
            novaposhta_api_key=settings.novaposhta_api_key,
            novaposhta_sender_city=settings.novaposhta_sender_city,
            novaposhta_sender_phone=settings.novaposhta_sender_phone,
            novaposhta_sender_warehouse_ref=settings.novaposhta_sender_warehouse_ref,
            novaposhta_sender_warehouse=settings.novaposhta_sender_warehouse,
            novaposhta_cargo_description=settings.novaposhta_cargo_description,
            salesdrive_enabled=settings.salesdrive_enabled,
            salesdrive_domain=settings.salesdrive_domain,
            salesdrive_form_key=settings.salesdrive_form_key,
            salesdrive_telegram_form_id=settings.salesdrive_telegram_form_id,
            salesdrive_api_key=settings.salesdrive_api_key,
            salesdrive_webhook_token=settings.salesdrive_webhook_token,
            salesdrive_site=settings.salesdrive_site,
            salesdrive_status_map=settings.salesdrive_status_map,
            salesdrive_payment_map=settings.salesdrive_payment_map,
            salesdrive_shipping_map=settings.salesdrive_shipping_map,
            delivery_courier_enabled=settings.delivery_courier_enabled,
            delivery_weight_per_item=Decimal(str(settings.delivery_weight_per_item)),
            admin_topic_id=settings.admin_topic_id,
            chat_topic_id=settings.chat_topic_id,
            error_topic_id=settings.error_topic_id,
            log_alert_rules=settings.log_alert_rules,
            admin_ids=settings.admin_ids,
            bot_username=settings.bot_username,
            miniapp_short_name=settings.miniapp_short_name,
            public_url=settings.public_url,
            jwt_ttl_hours=settings.jwt_ttl_hours,
            timezone=settings.timezone,
            broadcast_rate_per_second=settings.broadcast_rate_per_second,
            quiet_hours_enabled=settings.quiet_hours_enabled,
            quiet_hours_start=settings.quiet_hours_start,
            quiet_hours_end=settings.quiet_hours_end,
            backup_enabled=settings.backup_enabled,
            backup_hour=settings.backup_hour,
            backup_retention_days=settings.backup_retention_days,
            log_retention_days=settings.log_retention_days,
            broadcast_chunk=settings.broadcast_chunk,
        )

    @property
    def site_bot_options(self) -> list[dict]:
        """Боти, яких можна вибрати для посилань сайту (основний і увімкнені).

        Похідне поле: список береться з реєстру ботів, а не зберігається.
        """
        from shop.links import site_bot_options
        return site_bot_options()

    @property
    def novaposhta_connected(self) -> bool:
        """Чи заданий ключ. Саме це, а не сам ключ, бачить панель.

        Секрет, який віддається назад, рано чи пізно опиняється в журналі
        браузера, у скріншоті підтримки або в кеші проксі. Ознаки досить,
        щоб зрозуміти стан: підключено чи ні.
        """
        return bool((self.novaposhta_api_key or "").strip())

    @property
    def salesdrive_form_connected(self) -> bool:
        """Ключ форми SalesDrive задано. Сам ключ панель не бачить."""
        return bool((self.salesdrive_form_key or "").strip())

    @property
    def salesdrive_api_connected(self) -> bool:
        """API-ключ SalesDrive (читання заявок) задано."""
        return bool((self.salesdrive_api_key or "").strip())

    @property
    def salesdrive_webhook_connected(self) -> bool:
        """Токен адреси вебхука задано."""
        return bool((self.salesdrive_webhook_token or "").strip())

    @property
    def salesdrive_ready(self) -> bool:
        """Інтеграція увімкнена й має з чим працювати."""
        return bool(self.salesdrive_enabled and self.salesdrive_form_connected
                    and (self.salesdrive_domain or "").strip()
                    and self.salesdrive_telegram_form_id > 0)

    def volume_discount_for(self, subtotal: Decimal) -> Decimal:
        """Автоматична знижка за суму замовлення. Нуль — якщо не діє."""
        if not self.volume_discount_enabled:
            return Decimal(0)
        if self.volume_discount_min <= 0 or self.volume_discount_percent <= 0:
            return Decimal(0)
        if subtotal < self.volume_discount_min:
            return Decimal(0)
        raw = subtotal * self.volume_discount_percent / Decimal(100)
        return min(raw.quantize(Decimal("0.01")), subtotal)

    @property
    def tz(self):
        """Обʼєкт часової зони. Незнайома назва не має валити розсилку."""
        from datetime import timezone as _utc
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            return ZoneInfo(self.timezone or "UTC")
        except (ZoneInfoNotFoundError, ValueError):
            return _utc.utc

    def in_quiet_hours(self, moment) -> bool:
        """Чи потрапляє момент у тихі години (за часом магазину).

        Проміжок може перетинати північ — 22→8 означає «з десятої вечора до
        восьмої ранку», і саме цей випадок на практиці і потрібен.
        """
        if not self.quiet_hours_enabled:
            return False
        start, end = self.quiet_hours_start, self.quiet_hours_end
        if start == end:
            return False
        hour = moment.astimezone(self.tz).hour
        if start < end:
            return start <= hour < end
        return hour >= start or hour < end

    def next_active_moment(self, moment):
        """Найближчий час, коли розсилати вже можна."""
        if not self.in_quiet_hours(moment):
            return moment
        local = moment.astimezone(self.tz)
        target = local.replace(hour=self.quiet_hours_end, minute=0, second=0, microsecond=0)
        if target <= local:
            from datetime import timedelta

            target += timedelta(days=1)
        return target.astimezone(moment.tzinfo) if moment.tzinfo else target

    @property
    def admin_id_list(self) -> list[int]:
        out = []
        for chunk in (self.admin_ids or "").replace(";", ",").split(","):
            chunk = chunk.strip()
            if chunk.lstrip("-").isdigit():
                out.append(int(chunk))
        return out

    def to_storage(self) -> dict[str, str]:
        """Усе зберігаємо рядками; інтеграційні секрети — зашифровано."""
        out = {key: str(value) for key, value in asdict(self).items()}
        for name in SECRET_FIELDS:
            out[name] = encrypt_secret(out.get(name, ""))
        return out

    @classmethod
    def from_storage(cls, raw: dict[str, str]) -> ShopSettings:
        """Складає значення з бази поверх дефолтів із .env.

        Невідомі ключі ігноруються, зіпсовані числа відкидаються — інакше
        один кривий запис у базі поклав би весь бот.
        """
        base = cls.from_env()
        for f in fields(cls):
            if f.name not in raw:
                continue
            value = raw[f.name]
            # Тип визначаємо з анотації поля, а не з переліку імен: інакше
            # кожне нове числове налаштування мовчки лишалося б рядком
            # і падало при першому ж порівнянні
            annotation = f.type if not isinstance(f.type, str) else {
                "int": int, "bool": bool, "Decimal": Decimal, "str": str,
            }.get(f.type, str)
            try:
                if annotation is bool:
                    # У базі все рядками, тож «False» треба розпізнати явно
                    setattr(base, f.name, str(value).strip().lower()
                            in ("1", "true", "yes", "on", "так"))
                elif annotation is int:
                    setattr(base, f.name, int(value))
                elif annotation is Decimal:
                    setattr(base, f.name, Decimal(str(value)))
                else:
                    cleaned = str(value)
                    if f.name == "public_url":
                        cleaned = canonical_public_url(cleaned)
                    elif f.name in SECRET_FIELDS:
                        cleaned = decrypt_secret(cleaned)
                    setattr(base, f.name, cleaned)
            except (ValueError, ArithmeticError):
                continue
        return base


def festive_day(value: str) -> tuple[int, int] | None:
    """«06.12» → (12, 6); зіпсоване значення — None (ефект тоді не показується)."""
    import re
    from datetime import date
    match = re.fullmatch(r"\s*(\d{1,2})\.(\d{1,2})\s*", str(value or ""))
    if not match:
        return None
    day, month = int(match.group(1)), int(match.group(2))
    try:
        date(2024, month, day)  # високосний рік: 29.02 теж дозволено
    except ValueError:
        return None
    return month, day


_cache: tuple[float, ShopSettings] | None = None


def invalidate_cache() -> None:
    """Скидає кеш — наступне читання піде в базу."""
    global _cache
    _cache = None


def prime_cache(value: ShopSettings) -> None:
    """Кладе свіже значення в кеш одразу після збереження.

    Просто скинути кеш замало: current() — синхронний і бази не читає, тож
    до першого асинхронного запиту він віддавав би дефолти з .env. На
    практиці це означало б, що менеджер змінив чат для замовлень у панелі,
    а бот ще якийсь час шле їх у старий.
    """
    global _cache
    _cache = (time.monotonic(), value)


def current() -> ShopSettings:
    """Останні прочитані налаштування, без звернення до бази.

    Потрібно там, де репозиторію немає: мідлвар приватності працює до його
    відкриття, а клавіатури будуються синхронно. Кеш прогрівається першим
    же запитом, тож на практиці значення свіже; до прогріву застосовуються
    дефолти з .env — рівно та поведінка, що була до появи налаштувань.
    """
    return _cache[1] if _cache else ShopSettings.from_env()


async def get_shop_settings(repo) -> ShopSettings:
    global _cache
    now = time.monotonic()
    if _cache and now - _cache[0] < CACHE_TTL_SECONDS:
        return _cache[1]

    try:
        raw = await repo.get_settings_map()
    except Exception:
        # Проблема з базою не має валити бота — відкочуємось до .env
        return _cache[1] if _cache else ShopSettings.from_env()

    resolved = ShopSettings.from_storage(raw or {})
    _cache = (now, resolved)
    return resolved


async def save_shop_settings(repo, data: dict) -> ShopSettings:
    # Запис спирається на БД, а не на 30-секундний кеш іншого worker-а.
    current = ShopSettings.from_storage(await repo.get_settings_map() or {})
    merged = ShopSettings.from_storage({**current.to_storage(), **{
        key: str(value) for key, value in data.items() if value is not None
    }})
    stored = merged.to_storage()
    await repo.save_settings_map({key: stored[key] for key, value in data.items()
                                 if key in stored and value is not None})
    prime_cache(merged)

    # Зміна ключа знецінює все, що вже привезли старим. Інакше магазин
    # ще півдоби показував би відповіді, отримані попереднім ключем, і
    # той, хто щойно вписав новий, вирішив би, що він не спрацював.
    if current.novaposhta_api_key != merged.novaposhta_api_key:
        from shop.services import novaposhta, waybill

        novaposhta.reset_cache()
        # Відправник прив'язаний до ключа: інший ключ — інший кабінет.
        waybill.reset_sender_cache()
    return merged
