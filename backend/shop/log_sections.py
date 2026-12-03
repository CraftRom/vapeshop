"""Розділи журналу: сайт, панель, Mini App, бот і так далі.

Файли журналу розкладені за процесами: api.log, bot.log, scheduler.log.
Для того, хто пише код, це природно, а для того, хто розбирається з
поломкою, — ні. В api.log одночасно лежать запити сайту, панелі, Mini App,
вебхуки Telegram і зворотні виклики оплат, і щоб відповісти на просте
питання «що зламалось на сайті вчора», доводилось шукати серед тисяч
рядків панелі.

Розділ — це відповідь на питання «чого стосується запис». Він пишеться в
кожен рядок полем ``section`` у момент запису. Для старих рядків, де поля
ще немає, той самий ``classify`` визначає розділ під час читання, тож
історія до оновлення не випадає з відбору.

Модуль навмисно не імпортує нічого важкого: його кличе форматер журналу,
а логування має працювати навіть тоді, коли конфігурація зламана.
"""
from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass

# У магазину є власний сайт. У проєктах без сайту цей прапорець вимкнено,
# і запити /api/web та /api/public відносяться до Mini App.
HAS_WEBSITE = False


@dataclass(frozen=True)
class Section:
    id: str
    title: str
    description: str
    # Які файли журналу можуть містити записи цього розділу. Читаємо лише
    # їх: розділ «Планувальник» не має причин перебирати журнал API.
    files: tuple[str, ...]
    # Звідки починати сповіщення в Telegram за замовчуванням.
    alert_level: str = "error"


_ALL = (
    Section("site", "Сайт",
            "Вітрина, кошик і оформлення на сайті, блог, відгуки, SEO.",
            ("api",)),
    Section("panel", "Панель",
            "Робота менеджерів у панелі: замовлення, каталог, налаштування, вхід.",
            ("api",)),
    Section("miniapp", "Mini App",
            "Магазин у Telegram: запити Mini App і помилки з телефонів клієнтів.",
            ("api", "storefront")),
    Section("bot", "Бот",
            "Повідомлення бота, вебхук Telegram, розсилки.",
            ("bot", "api", "scheduler")),
    Section("integrations", "Інтеграції",
            "Нова пошта, SalesDrive, оплати, IndexNow — усе, що ходить назовні.",
            ("api", "bot", "scheduler")),
    Section("scheduler", "Планувальник",
            "Фонові задачі: нагадування, синхронізації, обслуговування.",
            ("scheduler",)),
    Section("backups", "Резервні копії",
            "Створення, перевірка та відновлення копій бази.",
            ("maintenance", "scheduler", "api")),
    Section("security", "Безпека",
            "Входи, відмови в доступі, підозрілі запити.",
            ("security",), alert_level="notice"),
    Section("system", "Система",
            "Запуск сервісів, база даних, здоровʼя воркерів, сповіщення.",
            ("api", "bot", "scheduler", "maintenance")),
)

SECTIONS: tuple[Section, ...] = tuple(
    s for s in _ALL if HAS_WEBSITE or s.id != "site"
)
BY_ID = {s.id: s for s in SECTIONS}
IDS = tuple(BY_ID)

# Розділ поточного запиту. Ставить RequestLogMiddleware: так запис,
# зроблений глибоко в сервісі замовлень, знає, що запит прийшов із сайту,
# хоча сам сервіс про сайт нічого не знає.
current_section: ContextVar[str] = ContextVar("log_section", default="")


# Префікси шляхів від конкретного до загального. Порядок важливий:
# /api/public/payments — це оплата, а не сайт, і має перевірятися раніше
# за /api/public.
_PATHS: tuple[tuple[str, str], ...] = (
    ("/api/telegram", "bot"),
    ("/api/public/payments", "integrations"),
    ("/api/integrations", "integrations"),
    ("/api/payments", "panel"),
    ("/api/backups", "backups"),
    ("/api/health", "system"),
    ("/api/debug", "system"),
    ("/api/shop", "miniapp"),
    ("/api/web", "site"),
    ("/api/public", "site"),
    ("/api/", "panel"),
)

# Логери, чия належність не залежить від того, хто їх викликав. Запит до
# Нової пошти — це інтеграція, хоч із сайту, хоч із панелі: коли вона
# лежить, шукати треба саме тут.
_LOGGERS: tuple[tuple[str, str], ...] = (
    ("security", "security"),
    ("storefront", "miniapp"),
    ("payments", "integrations"),
    ("shop.services.novaposhta", "integrations"),
    ("shop.services.waybill", "integrations"),
    ("shop.services.salesdrive", "integrations"),
    ("shop.services.indexnow", "integrations"),
    ("integrations", "integrations"),
    ("webhook", "bot"),
    ("telegram", "bot"),
    ("aiogram", "bot"),
    ("broadcast", "bot"),
    ("bot", "bot"),
    ("maintenance", "backups"),
    ("backup", "backups"),
    ("alerts", "system"),
    ("worker_health", "system"),
    ("sqlalchemy", "system"),
    ("uvicorn", "system"),
    ("shop.repo", "system"),
    ("scheduler", "scheduler"),
)

# Розділ за замовчуванням для кожного файлу — для записів, про які більше
# нічого не відомо (запуск процесу, сторонні бібліотеки).
_SERVICE_DEFAULT = {
    "security": "security",
    "storefront": "miniapp",
    "bot": "bot",
    "scheduler": "scheduler",
    "maintenance": "backups",
    "api": "system",
}


def _fallback(section: str) -> str:
    """Сайт у проєкті без сайту — це Mini App."""
    if section == "site" and not HAS_WEBSITE:
        return "miniapp"
    return section


def section_for_path(path: str) -> str:
    """Розділ за шляхом HTTP-запиту."""
    path = str(path or "")
    for prefix, section in _PATHS:
        if path.startswith(prefix):
            return _fallback(section)
    return "system"


def _by_logger(name: str) -> str:
    for prefix, section in _LOGGERS:
        # Префікс без крапки навмисно: shop.services.salesdrive_reconciler
        # належить тому ж розділу, що й shop.services.salesdrive.
        if name.startswith(prefix):
            return section
    return ""


def classify(record: dict, context: str = "") -> str:
    """Розділ запису журналу.

    Порядок від найнадійнішого до найзагальнішого: явно вказаний розділ,
    подія безпеки, логер із відомою належністю, шлях запиту, контекст
    запиту, у межах якого зроблено запис, і нарешті файл, у який він ліг.
    """
    explicit = str(record.get("section") or "")
    if explicit in BY_ID:
        return explicit
    event = str(record.get("event") or "")
    logger = str(record.get("logger") or "")
    if event.startswith("security.") or record.get("security"):
        return "security"
    by_logger = _by_logger(logger)
    if by_logger:
        return _fallback(by_logger)
    if logger == "api.request" and record.get("path"):
        return section_for_path(str(record["path"]))
    if context in BY_ID:
        return context
    if record.get("path"):
        return section_for_path(str(record["path"]))
    return _SERVICE_DEFAULT.get(str(record.get("service") or ""), "system")


def title(section: str) -> str:
    item = BY_ID.get(section)
    return item.title if item else section


def describe() -> list[dict]:
    return [
        {"id": s.id, "title": s.title, "description": s.description,
         "files": list(s.files), "alertLevel": s.alert_level}
        for s in SECTIONS
    ]
