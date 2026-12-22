"""Здоров'я вітрини: чи сайт і Mini App справді продають, а не лише відповідають 200.

Uptime (scripts/uptime-check.sh) бачить, що сторінка відкривається. Але
вітрина може «працювати» й не продавати: каталог порожній після імпорту,
JS падає на оформленні в одному браузері, кошик є, а до оформлення не
доходить ніхто. Ці ознаки видно лише зсередини — з бази, воронки й журналу
помилок JS (storefront.log).

Модуль лише читає. ``collect`` збирає факти, ``evaluate`` — чиста функція,
яка перетворює їх на перевірки ok | warn | fail. Планувальник
(scheduler/tasks.py) кожні 15 хв звіряє результат із попереднім і пише в
канал сповіщень лише про зміну, панель показує його на «Огляді».
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import and_, func, not_, select

# Межі. Магазин невеликий, тож пороги абсолютні, а «зазвичай» — середнє за тиждень.
JS_ERRORS_WARN = 20          # помилок JS за годину в одному каналі
JS_ERRORS_FAIL = 100
OUT_OF_STOCK_WARN = 0.5      # частка товарів сайту без залишку
UNREADY_WARN = 0.2           # частка активних товарів, що не потрапили на сайт
ORDERS_USUAL_MIN = 2.0       # з якого середнього за день «нуль замовлень» — тривожно
TRAFFIC_USUAL_MIN = 20.0     # з якого середнього за день падіння трафіку — тривожно
TRAFFIC_DROP = 0.3           # вчора менше 30% від звичного
CART_STUCK_MIN = 10          # кошиків за 2 дні, щоб «нікого на оформленні» щось означало
LOG_TAIL_BYTES = 4 * 1024 * 1024

CHANNELS = {"site": "Сайт", "miniapp": "Mini App"}
STATUS_ORDER = {"ok": 0, "warn": 1, "fail": 2}


def _check(key: str, title: str, status: str, value: str, hint: str = "") -> dict:
    return {"key": key, "title": title, "status": status, "value": value, "hint": hint}


def evaluate(facts: dict) -> list[dict]:
    """Факти → перевірки. Без бази й мережі: саме це покривають тести."""
    checks = []
    shown = int(facts.get("site_products", 0))
    if shown == 0:
        checks.append(_check("catalog", "Каталог сайту", "fail", "0 товарів",
                             "На сайті не показується жоден товар: перевірте імпорт, ціни, фото й прапорці груп «на сайті»."))
    else:
        checks.append(_check("catalog", "Каталог сайту", "ok", f"{shown} товарів"))

    out = int(facts.get("site_out_of_stock", 0))
    share = out / shown if shown else 0
    checks.append(_check("stock", "Наявність", "warn" if shown and share >= OUT_OF_STOCK_WARN else "ok",
                         f"{out} з {shown} без залишку",
                         "Більшість товарів сайту не можна купити: оновіть залишки." if shown and share >= OUT_OF_STOCK_WARN else ""))

    unready = int(facts.get("unready_products", 0))
    total = shown + unready
    hidden = total and unready / total >= UNREADY_WARN
    checks.append(_check("cards", "Картки товарів", "warn" if hidden else "ok",
                         f"{unready} активних не на сайті",
                         "Їм бракує фото, опису, ціни чи групи: у Каталозі вони з позначкою «Потребує уваги»." if hidden else ""))

    for channel, label in CHANNELS.items():
        errors = int(facts.get("js_errors", {}).get(channel, 0))
        status = "fail" if errors >= JS_ERRORS_FAIL else "warn" if errors >= JS_ERRORS_WARN else "ok"
        checks.append(_check(f"js_{channel}", f"Помилки JS: {label}", status, f"{errors} за годину",
                             "Панель → Журнали → storefront.log: на якому екрані й у якому браузері." if status != "ok" else ""))

    usual = float(facts.get("orders_daily_avg", 0))
    recent = int(facts.get("orders_24h", 0))
    quiet = usual >= ORDERS_USUAL_MIN and recent == 0
    checks.append(_check("orders", "Замовлення", "warn" if quiet else "ok",
                         f"{recent} за добу, зазвичай ~{usual:.1f}",
                         "Жодного замовлення за добу, хоча зазвичай вони є: пройдіть оформлення самі." if quiet else ""))

    visits = int(facts.get("visits_yesterday", 0))
    usual_visits = float(facts.get("visits_daily_avg", 0))
    dropped = usual_visits >= TRAFFIC_USUAL_MIN and visits < usual_visits * TRAFFIC_DROP
    checks.append(_check("traffic", "Відвідувачі", "warn" if dropped else "ok",
                         f"{visits} вчора, зазвичай ~{usual_visits:.0f}",
                         "Відвідувачів учетверо менше, ніж зазвичай: реклама, індексація, DNS чи блокування?" if dropped else ""))

    for channel, label in CHANNELS.items():
        steps = facts.get("funnel", {}).get(channel, {})
        carts, checkouts, purchases = (int(steps.get(s, 0)) for s in ("add_to_cart", "begin_checkout", "purchase"))
        if carts >= CART_STUCK_MIN and checkouts == 0:
            status, hint = "fail", "Товари кладуть у кошик, але ніхто не відкриває оформлення: перевірте кнопку й кошик."
        elif checkouts >= CART_STUCK_MIN and purchases == 0:
            status, hint = "warn", "Оформлення відкривають, але не завершують: перевірте форму, Нову пошту, помилки полів у воронці."
        else:
            status, hint = "ok", ""
        checks.append(_check(f"checkout_{channel}", f"Оформлення: {label}", status,
                             f"кошик {carts} → оформлення {checkouts} → замовлення {purchases} (2 дні)", hint))
    return checks


def overall(checks: list[dict]) -> str:
    return max((c["status"] for c in checks), key=STATUS_ORDER.__getitem__, default="ok")


def js_errors(log_dir: Path, *, now: datetime, window: timedelta = timedelta(hours=1)) -> dict[str, int]:
    """Помилки JS за останню годину з storefront.log (і попереднього файлу ротації)."""
    since = now - window
    counts = {channel: 0 for channel in CHANNELS}
    for name in ("storefront.log.1", "storefront.log"):
        path = log_dir / name
        try:
            with path.open("rb") as handle:
                size = path.stat().st_size
                handle.seek(max(0, size - LOG_TAIL_BYTES))
                tail = handle.read().decode("utf-8", "replace")
        except OSError:
            continue
        for line in tail.splitlines():
            if '"error"' not in line:
                continue
            try:
                record = json.loads(line)
                if record.get("level") not in ("error", "critical"):
                    continue
                moment = datetime.fromisoformat(str(record.get("time", "")))
            except (ValueError, TypeError):
                continue
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=timezone.utc)
            channel = record.get("channel")
            if moment >= since and channel in counts:
                counts[channel] += 1
    return counts


async def collect(repo, *, now: datetime | None = None, log_dir: Path | None = None) -> dict:
    """Факти з бази, воронки й журналу. Лише читання."""
    from shop import models as m
    from shop.paths import logs_dir
    from shop.repo.sql._common import _groups_allow, _published

    now = now or datetime.now(timezone.utc)
    session = repo.s
    site = _published("site")
    candidates = and_(m.Product.is_active.is_(True), _groups_allow("is_active", "show_on_site"))
    site_products = await session.scalar(select(func.count(m.Product.id)).where(site))
    out_of_stock = await session.scalar(select(func.count(m.Product.id)).where(site, m.Product.stock <= 0))
    unready = await session.scalar(select(func.count(m.Product.id)).where(candidates, not_(site)))

    day = timedelta(days=1)
    orders_24h = await session.scalar(select(func.count(m.Order.id)).where(m.Order.created_at >= now - day))
    week_orders = await session.scalar(select(func.count(m.Order.id)).where(
        m.Order.created_at >= now - 8 * day, m.Order.created_at < now - day))

    today: date = now.date()
    rows = await session.execute(
        select(m.SiteFunnelEvent.day, m.SiteFunnelEvent.channel, m.SiteFunnelEvent.step, func.count())
        .where(m.SiteFunnelEvent.day >= today - timedelta(days=8),
               m.SiteFunnelEvent.step.in_(("visit", "add_to_cart", "begin_checkout", "purchase")))
        .group_by(m.SiteFunnelEvent.day, m.SiteFunnelEvent.channel, m.SiteFunnelEvent.step))
    visits_by_day: dict[date, int] = {}
    funnel = {channel: {} for channel in CHANNELS}
    for row_day, channel, step, count in rows.all():
        if step == "visit":
            visits_by_day[row_day] = visits_by_day.get(row_day, 0) + int(count)
        if row_day >= today - timedelta(days=1) and channel in funnel:
            funnel[channel][step] = funnel[channel].get(step, 0) + int(count)
    yesterday = today - timedelta(days=1)
    week = [visits_by_day.get(today - timedelta(days=offset), 0) for offset in range(2, 9)]

    return {
        "site_products": int(site_products or 0),
        "site_out_of_stock": int(out_of_stock or 0),
        "unready_products": int(unready or 0),
        "js_errors": js_errors(log_dir or logs_dir(), now=now),
        "orders_24h": int(orders_24h or 0),
        "orders_daily_avg": int(week_orders or 0) / 7,
        "visits_yesterday": visits_by_day.get(yesterday, 0),
        "visits_daily_avg": sum(week) / 7,
        "funnel": funnel,
    }


async def report(repo, *, now: datetime | None = None, log_dir: Path | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    checks = evaluate(await collect(repo, now=now, log_dir=log_dir))
    return {"status": overall(checks), "checks": checks, "generated_at": now.isoformat()}


def alert_text(previous: dict[str, str], checks: list[dict]) -> str:
    """Повідомлення в канал лише про зміни: нова проблема, погіршення, відновлення."""
    from html import escape
    lines = []
    for check in checks:
        before, now = previous.get(check["key"], "ok"), check["status"]
        if now == before:
            continue
        if now == "ok":
            lines.append(f"✅ {escape(check['title'])}: знову в нормі ({escape(check['value'])})")
        else:
            icon = "🔴" if now == "fail" else "🟠"
            lines.append(f"{icon} {escape(check['title'])}: {escape(check['value'])}\n   {escape(check['hint'])}")
    if not lines:
        return ""
    return "<b>Здоров'я вітрини</b>\n" + "\n".join(lines)
