"""Сповіщення про помилки в Telegram.

Єдина точка: усе, що потрапляє в журнал рівнем ERROR і вище — з API, бота
чи планувальника — приходить у гілку адмінського каналу. Окремої системи
моніторингу тут не заводимо: журнал уже збирає всі помилки, лишається
лише переслати їх туди, де їх побачать.

Три речі, без яких таке сповіщення шкодить більше, ніж допомагає:

  • Дедуплікація. Одна поломка бази дає сотні однакових трейсбеків за
    хвилину. Без згортання канал перетворюється на стрічку, у якій нічого
    не видно, і сповіщення починають ігнорувати — саме тоді, коли вони
    потрібні.

  • Обмеження частоти. Telegram не приймає більше ~20 повідомлень на
    хвилину в одну групу, і надлишок повертається помилкою — яка сама
    піде в журнал і спричинить наступну спробу.

  • Захист від рекурсії. Помилка відправки не має логуватись як помилка,
    інакше кожна невдача породжує нову.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections import deque

log = logging.getLogger("alerts")

# Скільки секунд мовчати про повторення тієї самої помилки.
DEDUP_WINDOW = 600

# Скільки повідомлень максимум за хвилину. Нижче межі Telegram із запасом:
# впертися в неї означало б втратити саме те сповіщення, яке важливе.
RATE_LIMIT = 10

MAX_TEXT = 3500

# ---------------------------------------------------------------- правила
#
# Канал і гілка ті самі, що й завжди (admin_chat_id / error_topic_id), а
# от що туди слати — вирішується окремо для кожного розділу журналу.
# Сайт, що віддає 500 клієнтам, і бот, якого Telegram на хвилину не
# дочекався, — різні за вагою речі, і один спільний поріг змушував або
# терпіти шум, або вимикати сповіщення взагалі.
#
# За замовчуванням усе як раніше: помилки (ERROR і вище) з усіх розділів,
# події безпеки від «notice».

ALERT_LEVELS = ("warning", "error", "critical")


def default_rules() -> dict[str, dict]:
    from shop.log_sections import SECTIONS

    return {s.id: {"enabled": True, "level": s.alert_level} for s in SECTIONS}


def _levels_for(section: str) -> tuple[str, ...]:
    if section == "security":
        from shop.security_log import SEVERITIES

        return tuple(x for x in SEVERITIES if x != "info") or SEVERITIES
    return ALERT_LEVELS


def normalize_rules(raw) -> dict[str, dict]:
    """Правила з бази поверх типових. Невідоме й биті значення відкидаємо.

    Зламаний запис у налаштуваннях не має вимикати сповіщення: лишаються
    типові правила, тобто рівно та поведінка, що була до їх появи.
    """
    rules = default_rules()
    if isinstance(raw, str):
        import json

        try:
            raw = json.loads(raw) if raw.strip() else {}
        except ValueError:
            raw = {}
    if not isinstance(raw, dict):
        return rules
    for section, value in raw.items():
        if section not in rules or not isinstance(value, dict):
            continue
        if "enabled" in value:
            rules[section]["enabled"] = bool(value["enabled"])
        level = str(value.get("level", "")).lower()
        if level in _levels_for(section):
            rules[section]["level"] = level
    return rules


def rules() -> dict[str, dict]:
    try:
        from shop.services.shop_settings import current

        return normalize_rules(getattr(current(), "log_alert_rules", ""))
    except Exception:
        return default_rules()


def record_section(record: logging.LogRecord, service: str = "") -> str:
    """Розділ запису — тим самим правилом, що й у файлі журналу."""
    try:
        from shop.log_sections import classify, current_section

        data = {
            "section": getattr(record, "section", ""),
            "logger": record.name,
            "event": getattr(record, "event", ""),
            "path": getattr(record, "path", ""),
            "security": getattr(record, "security", False),
            "service": service,
        }
        return classify(data, current_section.get())
    except Exception:
        return "system"



def _role_label(value):
    """Роль у сповіщенні — так, як її називає панель.

    У базі ролі мають старі назви: «operator» — це менеджер, «admin» —
    системний адміністратор. У каналі «Роль: operator» читалось як окрема
    роль, якої в панелі немає. Тепер видно підпис і, в дужках, сире
    значення для пошуку в журналі.
    """
    if value in ("", None):
        return value
    from shop.entities import OperatorRole, ROLE_TITLES

    try:
        return f"{ROLE_TITLES[OperatorRole(value)]} ({value})"
    except (ValueError, KeyError):
        return value

class TelegramErrorHandler(logging.Handler):
    """Обробник журналу, що пересилає помилки в гілку каналу."""

    def __init__(self, service: str) -> None:
        # Поріг самого обробника — WARNING: нижче не опускається жоден
        # розділ. Чи слати конкретний запис, вирішують правила розділу
        # (за замовчуванням — ERROR і вище, як і раніше).
        super().__init__(level=logging.WARNING)
        self.service = service
        self._seen: dict[str, float] = {}
        self._sent: deque[float] = deque()
        # Прапорець рекурсії: поки відправляємо, власні помилки ігноруємо.
        self._sending = False
        self._tasks: set[asyncio.Task] = set()

    # ---------------------------------------------------------- фільтри

    def wants(self, record: logging.LogRecord) -> bool:
        """Чи потрібне сповіщення про цей запис за правилами розділу."""
        if record.levelno < self.level:
            return False
        rule = rules().get(record_section(record, self.service))
        if rule is None:
            return record.levelno >= logging.ERROR
        if not rule["enabled"]:
            return False
        threshold = logging.getLevelName(rule["level"].upper())
        if not isinstance(threshold, int):
            threshold = logging.ERROR
        return record.levelno >= threshold

    def _fingerprint(self, record: logging.LogRecord) -> str:
        """Відбиток помилки: місце в коді плюс тип винятку.

        Саме місце, а не текст: у тексті бувають ідентифікатори замовлень
        і час, і тоді кожен повтор виглядав би новою помилкою.
        """
        # One call site can report several things (e.g. which worker is down):
        # ``extra={"alert_key": ...}`` keeps them apart.
        key = getattr(record, "alert_key", None)
        if key:
            return hashlib.sha256(f"key:{key}".encode()).hexdigest()[:16]
        kind = record.exc_info[0].__name__ if record.exc_info else record.levelname
        raw = f"{record.pathname}:{record.lineno}:{kind}"
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    def _is_repeat(self, fingerprint: str, now: float) -> bool:
        previous = self._seen.get(fingerprint)
        if previous is not None and now - previous < DEDUP_WINDOW:
            return True
        self._seen[fingerprint] = now
        # Прибираємо старе, щоб словник не ріс безмежно за тижні роботи.
        if len(self._seen) > 500:
            cutoff = now - DEDUP_WINDOW
            self._seen = {k: v for k, v in self._seen.items() if v > cutoff}
        return False

    def _rate_exceeded(self, now: float) -> bool:
        while self._sent and now - self._sent[0] > 60:
            self._sent.popleft()
        if len(self._sent) >= RATE_LIMIT:
            return True
        self._sent.append(now)
        return False

    # ----------------------------------------------------------- формат

    def _compose(self, record: logging.LogRecord) -> str:
        from shop.log_sections import title

        mark = "🟠" if record.levelno < logging.ERROR else "🔴"
        parts = [
            f"{mark} <b>{_escape(title(record_section(record, self.service)))}</b> · "
            f"{self.service} · {record.levelname}",
            "",
            f"<b>{_escape(record.getMessage())[:400]}</b>",
        ]

        request_id = getattr(record, "requestId", "")
        if request_id:
            parts.append(f"\nЗапит: <code>{_escape(str(request_id))}</code>")
        for field in ("path", "method", "status", "actor", "event"):
            value = getattr(record, field, "")
            if value not in ("", None):
                parts.append(f"{field}: <code>{_escape(str(value))}</code>")

        if record.exc_info:
            text = logging.Formatter().formatException(record.exc_info)
            # Хвіст трейсбека, а не початок: причина завжди в кінці, а
            # початок — це однаковий стек фреймворка.
            tail = text[-1200:]
            parts.append(f"\n<pre>{_escape(tail)}</pre>")

        return "\n".join(parts)[:MAX_TEXT]

    # ------------------------------------------------------------ вихід

    def notify(self, text: str, key: str, icon: str = "🟢") -> None:
        """Плане повідомлення (не помилка), напр. «бот знову працює»."""
        now = time.monotonic()
        if self._sending or self._is_repeat(hashlib.sha256(f"key:{key}".encode()).hexdigest()[:16], now) \
                or self._rate_exceeded(now):
            return
        try:
            task = asyncio.get_running_loop().create_task(
                self._deliver(f"{icon} <b>{self.service}</b>\n\n{_escape(text)[:MAX_TEXT - 100]}"))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        except RuntimeError:
            pass

    def emit(self, record: logging.LogRecord) -> None:
        if self._sending:
            return
        try:
            if not self.wants(record):
                return
            now = time.monotonic()
            fingerprint = self._fingerprint(record)
            if self._is_repeat(fingerprint, now):
                return
            if self._rate_exceeded(now):
                return

            text = self._compose(record)
            loop = asyncio.get_running_loop()
            # Створюємо задачу, а не чекаємо: обробник журналу викликається
            # синхронно з коду, який уже щось робить, і блокувати його
            # мережевим запитом не можна.
            # Keep a reference: the loop holds tasks only weakly, and an
            # unreferenced task can be garbage-collected mid-send.
            task = loop.create_task(self._deliver(text, record_section(record, self.service)))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        except RuntimeError:
            # Немає активного циклу подій — сповіщення пропускаємо. У журнал
            # запис однаково потрапив, а це головне.
            pass
        except Exception:
            pass

    async def _deliver(self, text: str, section: str = "system") -> None:
        self._sending = True
        try:
            result = await send_to_channel(text)
            # Слід у журналі про кожну спробу. Раніше невдала доставка не
            # лишала нічого: канал мовчав, і не було як відрізнити «помилок
            # немає» від «сповіщення не доходять». Пишемо, поки _sending
            # піднято, — тож самі ці записи в канал не підуть.
            if result["ok"]:
                log.info("Сповіщення надіслано", extra={
                    "event": "alerts.sent", "section": "system",
                    "alertSection": section})
            elif result.get("reason") != "not_configured":
                log.warning("Сповіщення не доставлено: %s", result.get("description", ""),
                            extra={"event": "alerts.failed", "section": "system",
                                   "alertSection": section,
                                   "status": result.get("status", "")})
        except Exception:
            # Мовчки: інакше невдала відправка сповіщення про помилку
            # породжує нову помилку, і так по колу.
            pass
        finally:
            self._sending = False


def target() -> dict:
    """Куди йдуть сповіщення: той самий чат і гілка, що й раніше."""
    from shop.config import settings
    from shop.services.shop_settings import current

    shop = current()
    return {
        "chatId": shop.admin_chat_id or 0,
        "topicId": shop.error_topic_id or 0,
        "botConfigured": bool(settings.bot_token),
        "configured": bool(shop.admin_chat_id and settings.bot_token),
    }


async def send_to_channel(text: str) -> dict:
    """Надіслати повідомлення в канал і гілку помилок. Результат — словник.

    Окремою функцією, бо нею ж користується кнопка «Перевірити канал» у
    панелі: перевірка має йти рівно тим шляхом, яким ідуть справжні
    сповіщення, інакше вона нічого не доводить.
    """
    from shop.config import settings

    where = target()
    if not where["configured"]:
        return {"ok": False, "reason": "not_configured",
                "description": "Не вказано чат сповіщень або токен бота"}

    import httpx

    from shop.telegram_api import api_base

    payload = {
        "chat_id": where["chatId"],
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if where["topicId"]:
        payload["message_thread_id"] = where["topicId"]

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(
                f"{api_base(settings.bot_token)}/sendMessage",
                json=payload,
            )
    except Exception as exc:
        return {"ok": False, "reason": "network",
                "description": type(exc).__name__}
    try:
        body = response.json()
    except ValueError:
        body = {}
    ok = response.status_code == 200 and bool(body.get("ok"))
    return {"ok": ok, "status": response.status_code,
            "reason": "" if ok else "telegram",
            "description": str(body.get("description", ""))[:300]}


def _escape(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def notify(text: str, key: str, icon: str = "🟢") -> None:
    """Надіслати непомилкове сповіщення через підключений обробник помилок."""
    for handler in logging.getLogger().handlers:
        if type(handler) is TelegramErrorHandler:
            handler.notify(text, key, icon)


def attach(service: str) -> TelegramErrorHandler | None:
    """Підключає сповіщення до кореневого журналу."""
    handler = TelegramErrorHandler(service)
    logging.getLogger().addHandler(handler)
    return handler


class TelegramSecurityHandler(TelegramErrorHandler):
    """Сповіщення про події безпеки.

    Успадковує від обробника помилок заради дедуплікації, обмеження
    частоти й захисту від рекурсії — без них будь-яке сповіщення шкодить
    більше, ніж допомагає, і переписувати це вдруге немає сенсу.

    Відрізняється трьома речами. Рівень запису тут ні до чого: невдалий
    вхід нічого не ламає, тож пишеться як INFO, але знати про нього
    треба. Відбір іде за власним рівнем критичності події. Відбиток
    рахується за кодом події й адресою, а не за місцем у коді: сто спроб
    підбору з одного місця в коді — це одна подія, а з різних адрес уже
    сто, і згортати їх в одну не можна.
    """

    def __init__(self, service: str) -> None:
        # NOTSET: рівень запису тут нічого не вирішує, відбір нижче
        logging.Handler.__init__(self, level=logging.NOTSET)
        self.service = service
        self._seen = {}
        self._sent = deque()
        self._sending = False
        self._tasks = set()

    def filter(self, record: logging.LogRecord) -> bool:
        if not getattr(record, "security", False):
            return False
        from shop.security_log import ALERT_FROM, SEVERITIES

        rule = rules().get("security") or {"enabled": True, "level": ALERT_FROM}
        if not rule["enabled"]:
            return False
        floor = rule["level"] if rule["level"] in SEVERITIES else ALERT_FROM
        severity = getattr(record, "severity", "notice")
        try:
            return SEVERITIES.index(severity) >= SEVERITIES.index(floor)
        except ValueError:
            return True

    def _fingerprint(self, record: logging.LogRecord) -> str:
        # Код події плюс адреса: підбір з десяти адрес має дати десять
        # сповіщень, а не одне. Логін навмисно не входить — інакше перебір
        # логінів з однієї адреси знову розсипався б на сотні сповіщень.
        raw = f"{getattr(record, 'event', '')}:{getattr(record, 'ip', '')}"
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    def _compose(self, record: logging.LogRecord) -> str:
        severity = getattr(record, "severity", "notice")
        mark = {"alarm": "🚨", "notice": "⚠️", "info": "ℹ️"}.get(severity, "⚠️")

        parts = [
            f"{mark} <b>Безпека</b> · {self.service}",
            "",
            f"<b>{_escape(record.getMessage())}</b>",
        ]

        detail = getattr(record, "detail", "")
        if detail:
            # Опис події, а не лише код: сповіщення читають з телефона й
            # найчастіше не ті, хто писав цей код.
            parts.append(f"\n{_escape(detail)}")

        # Порядок полів фіксований і від загального до конкретного: спершу
        # хто й звідки, потім куди саме звертались.
        labels = (
            ("actor", "Хто"),
            ("login", "Логін"),
            ("ip", "Адреса"),
            ("role", "Роль"),
            ("path", "Шлях"),
            ("method", "Метод"),
            ("reason", "Причина"),
            ("attempts", "Спроб поспіль"),
            ("requestId", "Запит"),
        )
        rows = []
        for field, label in labels:
            value = getattr(record, field, "")
            if field == "role":
                value = _role_label(value)
            if value not in ("", None):
                rows.append(f"{label}: <code>{_escape(str(value))}</code>")
        if rows:
            parts.append("\n" + "\n".join(rows))

        parts.append(f"\n<code>{_escape(getattr(record, 'event', ''))}</code>")
        return "\n".join(parts)[:MAX_TEXT]

    def wants(self, record: logging.LogRecord) -> bool:
        # Рівень запису тут нічого не вирішує — лише критичність події.
        return True

    def emit(self, record: logging.LogRecord) -> None:
        if not self.filter(record):
            return
        super().emit(record)


def attach_security_alerts(service: str) -> TelegramSecurityHandler:
    """Підключає сповіщення про події безпеки."""
    handler = TelegramSecurityHandler(service)
    logging.getLogger("security").addHandler(handler)
    return handler
