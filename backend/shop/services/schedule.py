"""Графік підтримки й відправок для сайту та Mini App.

Панель зберігає прості рядки: два рядки графіка підтримки (будні й
вихідні) і для відправок — проміжки через кому та години «до якої
відправляємо сьогодні». Тут вони перевіряються й складаються в одну
структуру, яку однаково показують сайт і Mini App.
"""

import re

_TIME = r"([01]?\d|2[0-3]):([0-5]\d)"
_SLOT = re.compile(rf"^\s*{_TIME}\s*[-–—]\s*{_TIME}\s*$")
_CUTOFF = re.compile(rf"^\s*{_TIME}\s*$")


def normalize_slots(value: str | None) -> str | None:
    """«11:00-12:00,18:00 - 19:00» → «11:00–12:00, 18:00–19:00».

    Порожньо — відправок цього дня немає. Неправильний запис — ValueError,
    щоб панель показала помилку, а не мовчки сховала блок на сайті.
    """
    if value is None or not value.strip():
        return value if value is None else ""
    slots = []
    for part in value.split(","):
        match = _SLOT.match(part)
        if not match:
            raise ValueError("Вкажіть проміжки як 11:00–12:00, кілька — через кому")
        h1, m1, h2, m2 = match.groups()
        start, end = f"{int(h1)}:{m1}", f"{int(h2)}:{m2}"
        if (int(h1), int(m1)) >= (int(h2), int(m2)):
            raise ValueError(f"Проміжок {start}–{end}: кінець має бути пізніше за початок")
        slots.append(f"{start}–{end}")
    if len(slots) > 4:
        raise ValueError("Не більше чотирьох відправок на день")
    return ", ".join(slots)


def normalize_cutoff(value: str | None) -> str | None:
    """«18:00» або порожньо."""
    if value is None or not value.strip():
        return value if value is None else ""
    match = _CUTOFF.match(value)
    if not match:
        raise ValueError("Вкажіть час як 18:00")
    return f"{int(match.group(1))}:{match.group(2)}"


def _slots(value: str) -> list[str]:
    try:
        text = normalize_slots(value or "")
    except ValueError:
        return []
    return [s for s in (text or "").split(", ") if s]


def _cutoff(value: str) -> str:
    try:
        return normalize_cutoff(value or "") or ""
    except ValueError:
        return ""


def support_lines(shop) -> list[str]:
    """Рядки графіка підтримки, порожні пропущено."""
    return [line.strip() for line in (shop.support_hours, getattr(shop, "support_hours_2", ""))
            if line and line.strip()]


def shipping(shop) -> dict | None:
    """Відправки замовлень; None, якщо в панелі нічого не заповнено."""
    data = {
        "weekdays": _slots(getattr(shop, "shipping_weekdays", "")),
        "weekend": _slots(getattr(shop, "shipping_weekend", "")),
        "cutoff_weekdays": _cutoff(getattr(shop, "shipping_cutoff_weekdays", "")),
        "cutoff_weekend": _cutoff(getattr(shop, "shipping_cutoff_weekend", "")),
    }
    return data if any(data.values()) else None
