"""Довідкові та юридичні сторінки сайту ELFAR (за зразком ACCORD).

Тексти редагуються в панелі (розділ «Документи») і показуються на сайті:
/offer, /privacy, /terms, /returns, /delivery, /payment, /about. Поки
адміністратор нічого не зберіг, діє початковий шаблон нижче.

ВАЖЛИВО. Шаблони — заготовка, а не юридична консультація. Перед публікацією
текст має вичитати юрист: формулювання залежать від форми продавця (ФОП чи
ТОВ), ліцензій на торгівлю нікотиновмісною продукцією та фактичних процесів
магазину. Чинні редакції законів звіряйте на zakon.rada.gov.ua.

Підстановки беруться з налаштувань: {{SELLER_NAME}}, {{SELLER_CODE}},
{{SELLER_ADDRESS}}, {{SELLER_EMAIL}}, {{SELLER_PHONE}}, {{SITE}},
{{SHOP_NAME}}, {{MIN_AGE}}, {{CURRENCY}}, {{DELIVERY_COST_FROM}},
{{DELIVERY_DAYS}}, {{COD_PERCENT}}, {{COD_FIXED}}, {{SUPPORT_HOURS}},
{{UPDATED}}. Фрагмент {{?KEY}}…{{/KEY}} лишається, лише коли KEY заповнений.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from shop.services.schedule import support_lines

MAX_BODY = 60000
KEYS = ("offer", "privacy", "terms", "returns", "delivery", "payment", "about")
TITLES = {
    "offer": "Публічна оферта",
    "privacy": "Політика конфіденційності",
    "terms": "Правила користування сайтом",
    "returns": "Повернення та обмін",
    "delivery": "Доставка",
    "payment": "Оплата",
    "about": "Про магазин",
}
# Юридичні документи (потребують реквізитів продавця) — решта довідкові.
LEGAL = frozenset({"offer", "privacy", "terms", "returns"})
STORAGE = {key: (f"doc_{key}_body", f"doc_{key}_updated_at", f"doc_{key}_updated_by") for key in KEYS}

OFFER = """\
Редакція від {{UPDATED}}.

## 1. Загальні положення

Цей документ є публічною офертою (пропозицією укласти договір) у розумінні статей 633 і 641 Цивільного кодексу України. Продавець — {{SELLER_NAME}}{{?SELLER_CODE}}, РНОКПП/код ЄДРПОУ {{SELLER_CODE}}{{/SELLER_CODE}}{{?SELLER_ADDRESS}}, адреса для листування: {{SELLER_ADDRESS}}{{/SELLER_ADDRESS}}.

Оформлення замовлення на сайті {{SITE}}, у Telegram Mini App або в чат-боті магазину означає повне й беззастережне прийняття умов цієї оферти. Договір вважається укладеним з моменту підтвердження замовлення Продавцем.

## 2. Вікові обмеження

Продукція може містити нікотин і призначена виключно для повнолітніх осіб. Продаж особам, які не досягли {{MIN_AGE}} років, заборонений. Підтверджуючи вік на сайті чи в застосунку, Покупець засвідчує своє повноліття. Продавець має право відмовити в продажу за наявності обґрунтованих сумнівів.

## 3. Товар і ціна

Ціни вказані в {{CURRENCY}}. Ціна підтвердженого замовлення не змінюється. Зображення товарів ілюстративні; незначні відмінності зовнішнього вигляду не є недоліком товару.

## 4. Оформлення й оплата

Замовлення оформлюється на сайті, у Mini App або в чат-боті. Оплата — переказом на реквізити Продавця або накладеним платежем під час отримання, залежно від обраного способу. Остаточна сума показується до підтвердження замовлення.

## 5. Доставка

Доставка здійснюється службою «Нова пошта» за тарифами перевізника. Після передання товару перевізнику Продавець повідомляє номер накладної.

## 6. Повернення

Умови повернення й обміну описані на сторінці «Повернення та обмін» і відповідають Закону України «Про захист прав споживачів».

## 7. Реквізити

{{SELLER_NAME}}
{{?SELLER_CODE}}Код: {{SELLER_CODE}}{{/SELLER_CODE}}
{{?SELLER_ADDRESS}}Адреса: {{SELLER_ADDRESS}}{{/SELLER_ADDRESS}}
{{?SELLER_EMAIL}}Пошта: {{SELLER_EMAIL}}{{/SELLER_EMAIL}}
{{?SELLER_PHONE}}Телефон: {{SELLER_PHONE}}{{/SELLER_PHONE}}
"""

PRIVACY = """\
Редакція від {{UPDATED}}.

## 1. Хто обробляє дані

Володільцем персональних даних є {{SELLER_NAME}}{{?SELLER_ADDRESS}}, адреса: {{SELLER_ADDRESS}}{{/SELLER_ADDRESS}}{{?SELLER_EMAIL}}, звʼязок: {{SELLER_EMAIL}}{{/SELLER_EMAIL}}. Обробка здійснюється відповідно до Закону України «Про захист персональних даних».

## 2. Які дані збираємо

- прізвище, імʼя, по батькові, телефон, місто й адресу доставки — щоб оформити й доставити замовлення;
- адресу пошти та імʼя з Google, якщо ви входите через Google;
- ідентифікатор Telegram, якщо ви привʼязуєте Telegram-профіль;
- історію замовлень і листування з менеджером.

Дані платіжних карток ми не збираємо.

## 3. Cookies

Сайт використовує лише необхідні cookies: сесію кабінету, захист форм і позначку підтвердження віку. Рекламних і сторонніх трекерів немає.

## 4. Кому передаємо

Лише в обсязі, потрібному для доставки: службі доставки — ПІБ, телефон, адресу. Стороннім особам дані не продаються.

## 5. Ваші права

Ви маєте право знати, хто й як обробляє ваші дані, отримувати до них доступ, вимагати змінити чи видалити їх, а також відкликати згоду. Напишіть менеджеру{{?SELLER_EMAIL}} або на {{SELLER_EMAIL}}{{/SELLER_EMAIL}}.
"""

TERMS = """\
Редакція від {{UPDATED}}.

## Доступ до сайту

Сайт {{SITE}} призначений лише для осіб, яким виповнилося {{MIN_AGE}} років. Підтвердження віку зберігається в цьому браузері.

## Інформація на сайті

Опис, ціни й наявність товарів оновлюються з каталогу магазину. Якщо ціна чи наявність змінилися, кошик повідомить про це до оформлення.

## Обліковий запис

Ви відповідаєте за збереження доступу до свого Google-акаунта. Вийти з кабінету можна будь-коли на сторінці профілю.

## Права на матеріали

Тексти, дизайн і зображення сайту захищені законодавством про авторське право. Копіювання без дозволу заборонене.
"""

RETURNS = """\
## Товар неналежної якості

Якщо товар має недолік, стаття 8 Закону України «Про захист прав споживачів» дає вам право вимагати на вибір: зменшення ціни, усунення недоліків, заміни або повернення коштів. Напишіть менеджеру, опишіть проблему й додайте фото або відео.

## Товар належної якості

Обмін непродовольчого товару належної якості можливий протягом 14 днів, якщо товар не використовувався й збережено його вигляд та упаковку. Частина товарів не підлягає обміну згідно з постановою КМУ № 172 — уточнюйте в менеджера до оформлення.

## Повернення коштів

Кошти повертаються тим самим способом оплати протягом 7 днів з моменту погодження повернення.

## Куди звертатися

{{?SELLER_PHONE}}Телефон: {{SELLER_PHONE}}. {{/SELLER_PHONE}}{{?SELLER_EMAIL}}Пошта: {{SELLER_EMAIL}}. {{/SELLER_EMAIL}}Розгляд звернення — до 14 днів.
"""

DELIVERY = """\
## Нова пошта

Відправляємо у відділення, поштомат або курʼєром «Нової пошти». Строк — {{DELIVERY_DAYS}}.

## Вартість

Доставка за тарифами перевізника — від {{DELIVERY_COST_FROM}} {{CURRENCY}}. Точну суму показує перевізник під час отримання.

## Відстеження

Після відправлення номер накладної зʼявляється в історії замовлень на сайті й надходить у Telegram, якщо його привʼязано.
"""

PAYMENT = """\
## Накладений платіж

Оплата під час отримання у відділенні. Перевізник стягує комісію за грошовий переказ: {{COD_PERCENT}}% + {{COD_FIXED}} {{CURRENCY}}.

## Переказ на картку

Реквізити для переказу надсилає менеджер після підтвердження замовлення. Замовлення відправляємо після зарахування коштів.
"""

ABOUT = """\
## {{SHOP_NAME}}

Магазин для повнолітніх покупців. Каталог, ціни й наявність синхронізовані з Telegram-ботом і Mini App: замовлення з будь-якого каналу потрапляє до тих самих менеджерів.

## Принципи роботи

- чесна наявність: товар, якого немає на складі, неможливо замовити;
- підтвердження віку {{MIN_AGE}}+ для кожного покупця;
- підтримка в Telegram і за телефоном{{?SUPPORT_HOURS}} ({{SUPPORT_HOURS}}){{/SUPPORT_HOURS}}.

## Продавець

{{SELLER_NAME}}
{{?SELLER_ADDRESS}}{{SELLER_ADDRESS}}{{/SELLER_ADDRESS}}
"""

DEFAULTS = {"offer": OFFER, "privacy": PRIVACY, "terms": TERMS, "returns": RETURNS,
            "delivery": DELIVERY, "payment": PAYMENT, "about": ABOUT}


def _number(value) -> str:
    text = f"{value}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def seller_values(shop) -> dict:
    site = shop.site_origin or (getattr(shop, "public_url", "") or "").rstrip("/")
    return {
        "SELLER_NAME": shop.seller_name, "SELLER_CODE": shop.seller_code,
        "SELLER_ADDRESS": shop.seller_address, "SELLER_EMAIL": shop.seller_email,
        "SELLER_PHONE": shop.seller_phone, "SITE": site,
        "SHOP_NAME": (getattr(shop, "site_name", "") or "").strip() or "Vaporka", "MIN_AGE": str(shop.min_age), "CURRENCY": shop.currency,
        "DELIVERY_COST_FROM": str(shop.delivery_cost_from), "DELIVERY_DAYS": shop.delivery_days,
        "COD_PERCENT": _number(shop.cod_commission_percent), "COD_FIXED": _number(shop.cod_commission_fixed),
        "SUPPORT_HOURS": "; ".join(support_lines(shop)),
    }


def seller_ready(shop) -> bool:
    """Мінімум, без якого документ не ідентифікує продавця."""
    values = seller_values(shop)
    return bool(values["SELLER_NAME"].strip() and values["SELLER_ADDRESS"].strip()
                and (values["SELLER_EMAIL"].strip() or values["SELLER_PHONE"].strip()))


def fill(text: str, values: dict) -> str:
    """Підставляє значення. Незаповнене поле не лишає слідів у тексті."""
    def present(key):
        return bool(str(values.get(key) or "").strip())
    out = re.sub(r"\{\{\?(\w+)\}\}(.*?)\{\{/\1\}\}",
                 lambda m: m.group(2) if present(m.group(1)) else "", text, flags=re.S)
    out = re.sub(r"\{\{(\w+)\}\}", lambda m: str(values.get(m.group(1)) or "").strip(), out)
    out = re.sub(r"\n[ \t]*(?=\n)", "\n", out)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip() + "\n"


def _date(value) -> str:
    try:
        moment = datetime.fromisoformat(value) if value else None
    except ValueError:
        moment = None
    return (moment or datetime(2026, 12, 4, tzinfo=timezone.utc)).strftime("%d.%m.%Y")


async def read(repo, key: str) -> dict:
    """Збережений текст або початковий шаблон."""
    body_key, at_key, by_key = STORAGE[key]
    raw = await repo.get_settings_map() or {}
    custom = (raw.get(body_key) or "").strip()
    return {"key": key, "title": TITLES[key], "legal": key in LEGAL,
            "body": custom or DEFAULTS[key].strip() + "\n",
            "is_default": not custom, "updated_at": raw.get(at_key) or None,
            "updated_by": raw.get(by_key) or None}


async def save(repo, key: str, body: str, actor: str) -> dict:
    """Порожній текст повертає початковий шаблон."""
    body_key, at_key, by_key = STORAGE[key]
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    await repo.save_settings_map({body_key: body.strip(), at_key: now, by_key: actor})
    return await read(repo, key)


def render(document: dict, shop) -> str:
    values = seller_values(shop)
    values["UPDATED"] = _date(document.get("updated_at"))
    return fill(document["body"], values)
