"""Каталог змінних оточення для панелі: групи, типи, секрети, перевірки.

Список ключів береться з ``Settings.model_fields`` — нова змінна в конфігу
сама зʼявляється в панелі (у групі «Інше»), і її не можна «забути» додати.
Тут лише метадані: до якої групи належить, чи це секрет, чи її взагалі
можна змінювати з панелі, і як перевірити значення ДО запису.

Чому частина ключів заблокована: вони потрібні compose ще до старту
застосунку (пароль Postgres і Redis задаються самим сервісам бази), або їх
зміна незворотно ламає дані (ключ шифрування). Такі значення змінюються
лише на сервері, в ``.env``, і панель прямо про це каже.
"""
from __future__ import annotations

import ipaddress
import re
import secrets
from typing import Any

GROUPS = [
    {"id": "telegram", "title": "Telegram і бот",
     "description": "Токен, імʼя бота, Mini App і канали, куди падають замовлення."},
    {"id": "access", "title": "Доступ до панелі й безпека",
     "description": "Вхід системного адміністратора, сесії, дозволені домени й службові секрети."},
    {"id": "store", "title": "Магазин, оплата й доставка",
     "description": "Значення за замовчуванням. Те саме в розділах налаштувань має пріоритет."},
    {"id": "site", "title": "Сайт",
     "description": "Публічний сайт, вхід через Google, блог і соцмережі."},
    {"id": "integrations", "title": "Інтеграції",
     "description": "Нова пошта й SalesDrive: ключі доступу й параметри синхронізації."},
    {"id": "automation", "title": "Розсилки, бекапи й журнали",
     "description": "Фонові процеси: темп розсилок, тихі години, резервні копії, рівень журналу."},
    {"id": "infra", "title": "База даних та інфраструктура",
     "description": "Підключення до Postgres і Redis. Більшість змінюється лише на сервері."},
    {"id": "other", "title": "Інше", "description": "Змінні без окремої групи."},
]

_GROUP_OF = {
    "telegram": ["bot_token", "bot_username", "miniapp_short_name", "admin_chat_id", "admin_ids",
                 "admin_topic_id", "chat_topic_id", "error_topic_id", "webhook_secret", "public_url",
                 "telegram_test_env"],
    "access": ["dashboard_login", "dashboard_password", "jwt_secret", "jwt_ttl_hours",
               "dashboard_idle_minutes", "trusted_hosts", "trusted_proxy_networks", "cors_origins",
               "enable_api_docs", "cron_secret"],
    "store": ["shop_name", "currency", "min_age", "referral_enabled", "referral_percent",
              "bonus_enabled", "bonus_max_percent", "volume_discount_enabled", "volume_discount_min",
              "volume_discount_percent", "card_number", "card_holder", "seller_name", "seller_code",
              "seller_address", "seller_email", "seller_phone", "delivery_cost_from", "delivery_days",
              "cod_commission_percent", "cod_commission_fixed", "delivery_courier_enabled",
              "delivery_weight_per_item"],
    "site": ["site_url", "site_name", "site_age_gate", "site_festive_enabled", "site_festive_from", "site_festive_to", "debug_console_enabled", "site_bot_id", "blog_enabled", "review_invites_enabled",
             "google_client_id",
             "google_site_verification", "indexnow_key", "staging", "site_hero_title", "site_hero_text", "support_hours", "support_hours_2",
             "shipping_weekdays", "shipping_weekend", "shipping_cutoff_weekdays", "shipping_cutoff_weekend",
             "instagram_url", "telegram_channel_url"],
    "integrations": ["novaposhta_api_key", "novaposhta_sender_city", "novaposhta_sender_phone",
                     "novaposhta_sender_warehouse_ref", "novaposhta_sender_warehouse",
                     "novaposhta_cargo_description", "salesdrive_enabled", "salesdrive_domain",
                     "salesdrive_form_key", "salesdrive_telegram_form_id", "salesdrive_api_key",
                     "salesdrive_webhook_token", "salesdrive_site", "salesdrive_status_map",
                     "salesdrive_payment_map", "salesdrive_shipping_map",
                     "salesdrive_background_refresh_seconds", "salesdrive_background_batch"],
    "automation": ["timezone", "broadcast_rate_per_second", "broadcast_chunk", "quiet_hours_enabled",
                   "quiet_hours_start", "quiet_hours_end", "scheduler_interval_seconds",
                   "backup_enabled", "backup_hour", "backup_retention_days", "log_retention_days",
                   "log_json", "log_level", "log_alert_rules"],
    # Назви змінних, не значення: сканер секретів бачить тут «password» (ggignore)
    "infra": ["database_url", "postgres_user", "postgres_password", "postgres_db", "postgres_host",  # ggignore
              "postgres_port", "db_pool_size", "db_pool_overflow", "redis_url", "redis_password",
              "data_encryption_key", "serverless"],
}
GROUP_OF = {field: group for group, names in _GROUP_OF.items() for field in names}

SECRETS = {
    "bot_token", "webhook_secret", "cron_secret", "jwt_secret", "dashboard_password",
    "novaposhta_api_key", "salesdrive_api_key", "salesdrive_webhook_token", "salesdrive_form_key",
    "postgres_password", "redis_password", "redis_url", "database_url", "data_encryption_key",
}

# Сервер створює значення сам — у браузер воно не потрапляє ні разу.
GENERATE = {"jwt_secret": 48, "webhook_secret": 32, "cron_secret": 32, "indexnow_key": 16}
# Ключі, які мають бути лише з латиниці, цифр і дефіса (token_urlsafe дає ще «_»).
HEX_KEYS = {"indexnow_key"}

LOCKED = {
    "postgres_user": "Задається сервісу бази під час створення — змінюється лише на сервері разом із базою",
    "postgres_password": "Пароль задається сервісу Postgres у compose; з панелі його не змінити без розриву звʼязку з базою",
    "postgres_db": "Назва бази задається сервісу Postgres у compose",
    "postgres_host": "Адреса сервісу бази у внутрішній мережі Docker",
    "postgres_port": "Порт сервісу бази у внутрішній мережі Docker",
    "database_url": "Повна адреса бази містить пароль і задається лише на сервері",
    "redis_url": "Redis отримує пароль під час створення контейнера; змінюється лише на сервері",
    "redis_password": "Пароль задається самому Redis у compose",
    "data_encryption_key": "Зміна ключа робить уже зашифровані дані нечитабельними. Лише на сервері, з міграцією",
    "serverless": "Режим розгортання визначається способом запуску, а не налаштуванням",
    "telegram_test_env": "Перемикає бота між робочим і тестовим Telegram: лише на staging-сервері, в .env",
}

# Наслідки, про які треба попередити ДО збереження.
DANGER = {
    "jwt_secret": "Усі сесії панелі стануть недійсними — увійти доведеться заново, і вам теж",
    "dashboard_password": "Наступний вхід — лише з новим паролем. Запишіть його до збереження",
    "dashboard_login": "Наступний вхід — лише з новим логіном",
    "bot_token": "Невірний токен зупинить бота. Перевірте його в @BotFather",
    "trusted_hosts": "Помилка в списку закриє доступ до сайту й панелі за доменом",
    "cors_origins": "Помилка закриє браузерні запити з інших доменів",
    "public_url": "Змінює адресу вебхука й кнопки Mini App",
    "webhook_secret": "Вебхук Telegram перереєструється після перезапуску",
    "promo_controller_url": "API надсилає на цю адресу токен контролера. Лише внутрішній сервіс, не чужий домен",
}

LABELS = {
    "bot_token": "Токен бота", "bot_username": "Юзернейм бота", "miniapp_short_name": "Коротка назва Mini App",
    "admin_chat_id": "ID чату для замовлень", "admin_ids": "Telegram ID менеджерів",
    "admin_topic_id": "Гілка для замовлень", "chat_topic_id": "Гілка для чатів",
    "error_topic_id": "Гілка для помилок", "webhook_secret": "Секрет вебхука Telegram",
    "public_url": "Публічна адреса панелі й API",
    "dashboard_login": "Логін системного адміністратора", "dashboard_password": "Пароль системного адміністратора",
    "jwt_secret": "Ключ підпису сесій", "jwt_ttl_hours": "Час життя сесії, год",
    "dashboard_idle_minutes": "Вихід після бездіяльності, хв", "trusted_hosts": "Дозволені домени (Host)",
    "trusted_proxy_networks": "Довірені мережі проксі", "cors_origins": "Дозволені CORS origin",
    "enable_api_docs": "Публічна документація API", "cron_secret": "Секрет службових точок",
    "shop_name": "Назва магазину", "currency": "Валюта", "min_age": "Мінімальний вік",
    "card_number": "Номер картки для оплати", "card_holder": "Отримувач платежу",
    "delivery_cost_from": "Доставка від, грн", "delivery_days": "Терміни доставки",
    "cod_commission_percent": "Комісія накладеного платежу, %", "cod_commission_fixed": "Комісія накладеного платежу, грн",
    "site_url": "Адреса сайту", "site_name": "Назва сайту", "site_age_gate": "Підтвердження віку на сайті",
    "blog_enabled": "Блог на сайті", "review_invites_enabled": "Запрошення до відгуку в Telegram", "google_client_id": "Google Client ID",
    "google_site_verification": "Код Google Search Console",
    "indexnow_key": "Ключ IndexNow (Bing, Yandex)",
    "site_festive_enabled": "Новорічне оформлення", "site_festive_from": "Новорічне оформлення з (ДД.ММ)",
    "site_festive_to": "Новорічне оформлення до (ДД.ММ)",
    "debug_console_enabled": "Консоль налагодження (Eruda) для тестування",
    "site_bot_id": "Бот для посилань сайту (0 — основний)",
    "support_hours_2": "Графік підтримки, другий рядок",
    "shipping_weekdays": "Відправки в будні (11:00–12:00, 18:00–19:00)",
    "shipping_weekend": "Відправки у вихідні (16:00–17:00)",
    "shipping_cutoff_weekdays": "Відправка в день замовлення, якщо підтверджено до (будні)",
    "shipping_cutoff_weekend": "Відправка в день замовлення, якщо підтверджено до (вихідні)",
    "staging": "Staging-копія: закрити сайт від пошуковиків",
    "telegram_test_env": "Тестове середовище Telegram (лише staging)",
    "novaposhta_api_key": "Ключ API Нової пошти", "salesdrive_api_key": "Ключ API SalesDrive",
    "salesdrive_webhook_token": "Токен вебхука SalesDrive", "salesdrive_form_key": "Ключ форми SalesDrive",
    "salesdrive_domain": "Субдомен SalesDrive", "salesdrive_enabled": "SalesDrive увімкнено",
    "timezone": "Часовий пояс", "broadcast_rate_per_second": "Повідомлень розсилки за секунду",
    "broadcast_chunk": "Розмір пакета розсилки", "quiet_hours_enabled": "Тихі години",
    "quiet_hours_start": "Тихі години з", "quiet_hours_end": "Тихі години до",
    "scheduler_interval_seconds": "Інтервал планувальника, с", "backup_enabled": "Нічні бекапи",
    "backup_hour": "Година бекапу", "backup_retention_days": "Зберігати бекапи, днів",
    "log_retention_days": "Зберігати журнали, днів", "log_json": "Журнал у JSON",
    "log_level": "Рівень журналу", "log_alert_rules": "Правила сповіщень з журналу",
    "db_pool_size": "Розмір пулу зʼєднань", "db_pool_overflow": "Запас пулу зʼєднань",
    "database_url": "Адреса бази даних", "redis_url": "Адреса Redis", "redis_password": "Пароль Redis",
    "data_encryption_key": "Ключ шифрування даних", "serverless": "Serverless-режим",
    "novaposhta_sender_city": "Нова пошта: місто відправника",
    "novaposhta_sender_phone": "Нова пошта: телефон відправника",
    "novaposhta_sender_warehouse_ref": "Нова пошта: Ref відділення відправника",
    "novaposhta_sender_warehouse": "Нова пошта: відділення відправника",
    "novaposhta_cargo_description": "Нова пошта: опис вантажу",
    "salesdrive_telegram_form_id": "SalesDrive: ID форми для Telegram", "salesdrive_site": "SalesDrive: назва сайту",
    "salesdrive_status_map": "SalesDrive: відповідність статусів",
    "salesdrive_payment_map": "SalesDrive: відповідність оплат",
    "salesdrive_shipping_map": "SalesDrive: відповідність доставок",
    "salesdrive_background_refresh_seconds": "SalesDrive: інтервал фонового оновлення, с",
    "salesdrive_background_batch": "SalesDrive: замовлень за прохід",
}

HINTS = {
    "bot_token": "Формат 123456:ABC… з @BotFather",
    "public_url": "Лише https і точний домен, без шляху",
    "dashboard_password": "Щонайменше 8 символів, без шаблонних значень",
    "jwt_secret": "Щонайменше 32 символи. Краще згенерувати",
    "dashboard_idle_minutes": "Від 5 до 1440",
    "jwt_ttl_hours": "Від 1 до 720",
    "trusted_hosts": "Через кому, без *. Порожньо — домен із публічної адреси",
    "trusted_proxy_networks": "Мережі CIDR через кому",
    "cors_origins": "Точні https-origin через кому, без шляхів",
    "admin_ids": "Числа через кому",
    "log_level": "DEBUG, INFO, WARNING, ERROR, CRITICAL",
    "timezone": "Назва IANA, напр. Europe/Kyiv",
    "indexnow_key": "8–128 символів: латиниця, цифри, дефіс. Краще згенерувати. Порожньо — вимкнено",
}

ENUMS = {"log_level": ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]}

RANGES = {
    "dashboard_idle_minutes": (5, 1440), "jwt_ttl_hours": (1, 720), "min_age": (18, 99),
    "quiet_hours_start": (0, 23), "quiet_hours_end": (0, 23), "backup_hour": (0, 23),
    "backup_retention_days": (1, 3650), "log_retention_days": (1, 3650),
    "broadcast_rate_per_second": (1, 30), "broadcast_chunk": (1, 10000),
    "scheduler_interval_seconds": (5, 3600), "db_pool_size": (1, 200), "db_pool_overflow": (0, 200),
    "referral_percent": (0, 100), "bonus_max_percent": (0, 100), "volume_discount_percent": (0, 100),
    "cod_commission_percent": (0, 100),
}

HTTPS_URLS = {"public_url", "site_url", "instagram_url", "telegram_channel_url"}
MAX_LENGTH = 4096
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_BOT_TOKEN = re.compile(r"^\d{5,}:[A-Za-z0-9_-]{30,}$")


# --------------------------------------------------------------- поза Settings
# Змінні, які код читає з оточення напряму (os.getenv), а не через Settings.
# Панель зберігає їх у тому самому файлі, а shop/__init__.py застосовує до
# os.environ ще до імпорту решти коду — тож вони діють так само, як із .env.
# type: text | secret | int | float | flag01 (код чекає саме «1» / «0»).
EXTRA: dict[str, dict] = {
    "elfar_site_url": {"group": "site", "type": "text", "label": "Адреса сайту (запасна)",
                       "hint": "https://… Діє, якщо в налаштуваннях сайту адресу не задано"},
    "elfar_google_client_id": {"group": "site", "type": "text", "label": "Google Client ID (запасний)"},
    "promo_controller_url": {"group": "site", "type": "text", "label": "Контролер промосторінок: адреса",
                             "hint": "Внутрішня адреса сервісу, напр. http://promo-controller:8787"},
    "promo_controller_token": {"group": "site", "type": "secret", "label": "Контролер промосторінок: токен"},
    "login_max_attempts": {"group": "access", "type": "int", "label": "Невдалих входів до блокування",
                           "range": (3, 100)},
    "login_lock_minutes": {"group": "access", "type": "int", "label": "Блокування входу, хв", "range": (1, 1440)},
    "log_max_mb": {"group": "automation", "type": "float", "label": "Розмір файла журналу, МБ", "range": (1, 500)},
    "log_backups": {"group": "automation", "type": "int", "label": "Скільки старих файлів журналу тримати",
                    "range": (0, 50)},
    "alerts": {"group": "automation", "type": "flag01", "label": "Сповіщення про помилки в Telegram"},
}

_EXTRA_PATTERNS = {
    "elfar_site_url": re.compile(r"https://[^\s/]+(/[^\s]*)?"),
    "promo_controller_url": re.compile(r"https?://[A-Za-z0-9.-]+(:\d{1,5})?(/[^\s]*)?"),
    "elfar_google_client_id": re.compile(r"[0-9]+-[A-Za-z0-9_-]+\.apps\.googleusercontent\.com"),
}

SECRETS = SECRETS | {name for name, meta in EXTRA.items() if meta["type"] == "secret"}

def known(name: str) -> bool:
    """Ключ, який панель може зберегти й застосувати до оточення."""
    return name in GROUP_OF or name in EXTRA


def fields_of(settings_cls) -> dict:
    """Усі ключі, якими керує панель: поля Settings + EXTRA."""
    return {**{name: field for name, field in settings_cls.model_fields.items()}, **{name: None for name in EXTRA}}


class EnvValueError(ValueError):
    def __init__(self, key: str, message: str):
        super().__init__(f"{key.upper()}: {message}")
        self.key = key


def kind(field, name: str = "") -> str:
    if name in EXTRA:
        t = EXTRA[name]["type"]
        return "text" if t == "secret" else t
    if field is None:
        return "text"
    annotation = field.annotation
    if annotation is bool:
        return "bool"
    if annotation is int:
        return "int"
    if annotation is float:
        return "float"
    return "text"


def describe(settings_cls) -> list[dict]:
    """Статичний опис ключів (без значень)."""
    items = []
    for name, field in settings_cls.model_fields.items():
        secret = name in SECRETS
        items.append({
            "field": name, "key": name.upper(), "group": GROUP_OF.get(name, "other"),
            "label": LABELS.get(name, name.upper()), "hint": HINTS.get(name, ""),
            "type": "secret" if secret else kind(field), "secret": secret,
            "generate": name in GENERATE, "locked": name in LOCKED,
            "locked_reason": LOCKED.get(name, ""), "danger": DANGER.get(name, ""),
            "options": ENUMS.get(name), "range": RANGES.get(name),
        })
    for name, meta in EXTRA.items():
        secret = name in SECRETS
        t = kind(None, name)
        items.append({
            "field": name, "key": name.upper(), "group": meta["group"],
            "label": meta["label"], "hint": meta.get("hint", ""),
            "type": "secret" if secret else ("bool" if t == "flag01" else t), "secret": secret,
            "generate": False, "locked": False, "locked_reason": "", "danger": meta.get("danger", ""),
            "options": meta.get("options"), "range": meta.get("range"), "extra": True,
        })
    return items


def generate(name: str) -> str:
    if name in HEX_KEYS:
        return secrets.token_hex(GENERATE[name])
    return secrets.token_urlsafe(GENERATE[name])


def normalize(name: str, value: Any, field=None) -> str:
    """Перевіряє одне значення й повертає рядок для запису. Помилка — EnvValueError."""
    if name in LOCKED:
        raise EnvValueError(name, "змінюється лише на сервері")
    if isinstance(value, bool):
        text = "true" if value else "false"
    elif value is None:
        raise EnvValueError(name, "порожнє значення")
    else:
        text = str(value).strip()
    if len(text) > MAX_LENGTH:
        raise EnvValueError(name, f"довше за {MAX_LENGTH} символів")
    # Перенос рядка в значенні — класичний спосіб дописати чужу змінну
    if _CONTROL.search(text):
        raise EnvValueError(name, "містить керівні символи або перенос рядка")

    t = kind(field, name)
    if t == "flag01":
        lowered = text.lower()
        if lowered not in {"true", "false", "1", "0", "yes", "no", "on", "off"}:
            raise EnvValueError(name, "очікується так/ні")
        text = "1" if lowered in {"true", "1", "yes", "on"} else "0"
    elif t == "bool":
        lowered = text.lower()
        if lowered not in {"true", "false", "1", "0", "yes", "no", "on", "off"}:
            raise EnvValueError(name, "очікується так/ні")
        text = "true" if lowered in {"true", "1", "yes", "on"} else "false"
    elif t in ("int", "float"):
        try:
            number = int(text) if t == "int" else float(text.replace(",", "."))
        except ValueError:
            raise EnvValueError(name, "очікується число") from None
        bounds = RANGES.get(name) or EXTRA.get(name, {}).get("range")
        if bounds:
            low, high = bounds
            if not low <= number <= high:
                raise EnvValueError(name, f"має бути від {low} до {high}")
        text = str(number)
    _specific(name, text)
    return text


def _specific(name: str, text: str) -> None:
    from shop.production_security import unsafe_secrets
    options = ENUMS.get(name) or EXTRA.get(name, {}).get("options")
    if options and text not in options:
        raise EnvValueError(name, "допустимі значення: " + ", ".join(o or "(порожньо)" for o in options))
    if name in _EXTRA_PATTERNS and text and not _EXTRA_PATTERNS[name].fullmatch(text):
        raise EnvValueError(name, "некоректний формат")
    if name == "bot_token" and text and not _BOT_TOKEN.match(text):
        raise EnvValueError(name, "не схоже на токен із @BotFather")
    if name == "jwt_secret" and "JWT_SECRET" in unsafe_secrets(text, "placeholder-ok"):
        raise EnvValueError(name, "щонайменше 32 символи, без шаблонного значення")
    if name == "dashboard_password" and "DASHBOARD_PASSWORD" in unsafe_secrets("x" * 40, text):
        raise EnvValueError(name, "щонайменше 8 символів, без шаблонного значення")
    if name == "dashboard_login" and not re.fullmatch(r"[A-Za-z0-9_.@-]{3,64}", text):
        raise EnvValueError(name, "3–64 символи: латиниця, цифри, _ . @ -")
    if name in HTTPS_URLS and text and not re.fullmatch(r"https://[^\s/]+(/[^\s]*)?", text):
        raise EnvValueError(name, "потрібна повна адреса https://")
    if name == "public_url" and not text:
        raise EnvValueError(name, "не може бути порожньою")
    if name == "indexnow_key" and text and not re.fullmatch(r"[A-Za-z0-9-]{8,128}", text):
        raise EnvValueError(name, "8–128 символів: латиниця, цифри, дефіс")
    if name == "trusted_hosts" and "*" in text:
        raise EnvValueError(name, "без * — лише явні домени")
    if name == "trusted_proxy_networks":
        for part in filter(None, (p.strip() for p in text.split(","))):
            try:
                ipaddress.ip_network(part, strict=False)
            except ValueError:
                raise EnvValueError(name, f"некоректна мережа «{part[:40]}»") from None
    if name == "admin_ids" and text and not re.fullmatch(r"\s*-?\d+(\s*,\s*-?\d+)*\s*,?\s*", text):
        raise EnvValueError(name, "числа через кому")
    if name == "log_level":
        from shop.logging_setup import resolve_level
        if resolve_level(text)[1]:
            raise EnvValueError(name, "невідомий рівень")
    if name == "timezone":
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            ZoneInfo(text)
        except (ZoneInfoNotFoundError, ValueError):
            raise EnvValueError(name, "невідомий часовий пояс") from None


def check_whole(settings_cls, values: dict[str, str]) -> None:
    """Збирає конфіг із новими значеннями й проганяє ті самі перевірки, що й старт.

    Будується без файла панелі (``isolated``) і з початковими значеннями
    оточення: інакше прибрана з панелі змінна перевірялась би зі старим
    значенням панелі, яке процес уже записав в os.environ.
    """
    from pydantic import ValidationError
    from shop import env_store
    fields = settings_cls.model_fields
    init: dict[str, Any] = {}
    for name in env_store.exported():
        if name in fields and name not in values:
            original = env_store.baseline(name)
            init[name] = original if original is not None else fields[name].get_default(call_default_factory=True)
    init.update({k: v for k, v in values.items() if k in fields})
    try:
        with env_store.isolated():
            candidate = settings_cls(**init)
        candidate.cors_list  # noqa: B018 — властивість перевіряє формат
        candidate.validate_production_security()
    except ValidationError as exc:
        fields_bad = sorted({str(err["loc"][0]).upper() for err in exc.errors() if err.get("loc")})
        raise EnvValueError(fields_bad[0].lower() if fields_bad else "config",
                            "некоректне значення") from None
    except (ValueError, RuntimeError) as exc:
        raise EnvValueError("config", str(exc)) from None
