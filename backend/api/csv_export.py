"""CSV для панелі: файл, що коректно відкривається в Excel з українською локаллю.

* UTF-8 з BOM — інакше Excel читає кирилицю як cp1251.
* Роздільник «;» — українська локаль Excel чекає саме його (кома — десятковий знак).
* Значення, що починаються з = + - @ або табуляції, отримують апостроф:
  ім'я клієнта «=HYPERLINK(...)» не стане формулою (CSV injection).
"""
from __future__ import annotations

import csv
import io
from datetime import datetime
from decimal import Decimal
from typing import Iterable, Sequence
from zoneinfo import ZoneInfo

from fastapi.responses import Response

# Скільки рядків максимум в одному файлі: експорт іде в пам'яті одним запитом.
EXPORT_LIMIT = 20000
KYIV = ZoneInfo("Europe/Kyiv")
_DANGEROUS = ("=", "+", "-", "@", "\t", "\r")


def cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "так" if value else "ні"
    if isinstance(value, datetime):
        moment = value if value.tzinfo else value.replace(tzinfo=ZoneInfo("UTC"))
        return moment.astimezone(KYIV).strftime("%Y-%m-%d %H:%M")
    if isinstance(value, Decimal):
        # Кома як десятковий знак — щоб Excel з українською локаллю бачив число.
        return format(value.quantize(Decimal("0.01")), "f").replace(".", ",")
    text = str(getattr(value, "value", value))
    # Телефон «+380…» — не формула, але Excel все одно сприйме його як число й зіпсує.
    if text.startswith(_DANGEROUS):
        text = "'" + text
    return text


def csv_response(filename: str, header: Sequence[str], rows: Iterable[Sequence]) -> Response:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([cell(value) for value in row])
    return Response(
        content="\ufeff" + buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


def stamp() -> str:
    return datetime.now(KYIV).strftime("%Y-%m-%d_%H%M")


async def collect(fetch, page: int = 500) -> list:
    """Збирає всі сторінки (fetch(limit, offset)) до EXPORT_LIMIT рядків."""
    items: list = []
    while len(items) < EXPORT_LIMIT:
        chunk = await fetch(min(page, EXPORT_LIMIT - len(items)), len(items))
        items.extend(chunk)
        if len(chunk) < page:
            break
    return items
