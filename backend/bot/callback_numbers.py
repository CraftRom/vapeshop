"""Numeric fields in inline keyboards may come from old Telegram messages."""


def number(raw: str, *, allow_zero: bool = False) -> int:
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 10:
        raise ValueError
    value = int(raw)
    if value > 2_147_483_647 or (not allow_zero and not value):
        raise ValueError
    return value
