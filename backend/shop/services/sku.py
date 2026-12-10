"""Стандарт системного артикула: ``ELF-ГГГГ-НННННН-К``.

  ELF     — префікс магазину;
  ГГГГ    — код групи: категорія верхнього рівня (0000 — товар без групи);
  НННННН  — ID товару (мінімум 6 цифр) — тому артикул унікальний за побудовою;
  К       — контрольна цифра GS1 mod-10, як в EAN-13: ловить будь-яку помилку
            в одній цифрі й більшість переставлених сусідніх цифр.

Артикул незмінний: перенесення товару в іншу групу не робить його
«неправильним». Відхиленням вважається лише інший формат, хибна контрольна
цифра або номер, що не збігається з ID товару (артикул не системний).
Старий артикул при виправленні не губиться — він стає псевдонімом, і пошук,
імпорт та старі таблиці знаходять товар і за ним.
"""
from __future__ import annotations

import re

PREFIX = "ELF"
GROUP_DIGITS = 4
NUMBER_DIGITS = 6
STANDARD_RE = re.compile(r"^ELF-(\d{4})-(\d{6,9})-(\d)$")
# Те, що людина вводить руками: пробіли, без дефісів, малими літерами.
_LOOSE_RE = re.compile(r"^ELF[\s_-]*(\d{4})[\s_-]*(\d{6,9})[\s_-]*(\d)$", re.I)
EXAMPLE = "ELF-0012-004571-4"


def check_digit(digits: str) -> int:
    """GS1 mod-10: вага 3 у крайньої правої цифри, далі 1, 3, 1…"""
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(digits)))
    return (10 - total % 10) % 10


def group_code(category_id: int | None) -> int:
    code = int(category_id or 0)
    return code if 0 <= code < 10 ** GROUP_DIGITS else 0


def build(category_id: int | None, product_id: int) -> str:
    if not product_id or int(product_id) <= 0:
        raise ValueError("Артикул будується з ID збереженого товару")
    group = f"{group_code(category_id):0{GROUP_DIGITS}d}"
    number = f"{int(product_id):0{NUMBER_DIGITS}d}"
    return f"{PREFIX}-{group}-{number}-{check_digit(group + number)}"


def canonical(value) -> str | None:
    """Приводить введений артикул стандарту до канонічного вигляду.

    ``elf 0012 004571 3`` → ``ELF-0012-004571-3``. Не стандарт — None.
    """
    match = _LOOSE_RE.fullmatch(str(value or "").strip())
    if not match:
        return None
    return f"{PREFIX}-{match.group(1)}-{match.group(2)}-{match.group(3)}"


def problem(sku: str | None, product_id: int) -> str | None:
    """Чому артикул не відповідає стандарту; None — усе гаразд."""
    raw = str(sku or "")
    match = STANDARD_RE.fullmatch(raw)
    if not match:
        return "формат" if raw.strip() else "порожній"
    group, number, digit = match.groups()
    if check_digit(group + number) != int(digit):
        return "контрольна цифра"
    if int(number) != int(product_id):
        return "номер не збігається з товаром"
    return None


def top_category(category_id: int | None, subcategory_parent_id: int | None) -> int | None:
    """Група верхнього рівня: своя категорія або категорія субкатегорії."""
    return category_id or subcategory_parent_id


# ------------------------------------------------------------ аудит і виправлення


async def audit(session) -> list[dict]:
    """Усі товари, чий артикул не відповідає стандарту, із запропонованим новим."""
    from sqlalchemy import select

    from shop import models as m

    rows = (await session.execute(
        select(m.Product.id, m.Product.name, m.Product.sku, m.Product.category_id,
               m.Subcategory.category_id.label("parent"))
        .outerjoin(m.Subcategory, m.Subcategory.id == m.Product.subcategory_id)
        .order_by(m.Product.id))).all()
    report = []
    for row in rows:
        issue = problem(row.sku, row.id)
        if issue:
            report.append({"id": row.id, "name": row.name, "sku": row.sku, "problem": issue,
                           "proposed": build(top_category(row.category_id, row.parent), row.id)})
    return report


async def fix(session) -> list[dict]:
    """Приводить відхилені артикули до стандарту; старі стають псевдонімами.

    Одна транзакція: або виправлено все, або нічого. Дві фази (тимчасове
    значення, потім остаточне), щоб новий артикул одного товару не зіткнувся
    з ще не виправленим старим іншого.
    """
    from sqlalchemy import select, update

    from shop import models as m

    report = await audit(session)
    if not report:
        return []
    for item in report:
        await session.execute(update(m.Product).where(m.Product.id == item["id"])
                              .values(sku=f"TMP-SKU-{item['id']}"))
    await session.flush()
    for item in report:
        await session.execute(update(m.Product).where(m.Product.id == item["id"])
                              .values(sku=item["proposed"]))
        old = str(item["sku"] or "").strip()[:255]
        if old and old != item["proposed"]:
            taken = await session.scalar(select(m.ProductSkuAlias.id).where(m.ProductSkuAlias.sku == old))
            if not taken:
                session.add(m.ProductSkuAlias(product_id=item["id"], sku=old))
    await session.commit()
    return report
