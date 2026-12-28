"""Готовність товару до сайту Vaporka.

Сайт індексують пошуковики, тому на нього потрапляє лише картка з
ключовими даними: назва, ціна, фото, змістовний опис і група каталогу.
Старі товари з бази, яким цього бракує, лишаються в боті й Mini App,
але на сайті не показуються, а в панелі отримують позначку
«Потребує уваги» зі списком того, що треба доповнити.

SEO-заголовок, опис і alt фото не обовʼязкові: порожні складаються
автоматично (shop/services/seo.py), тож вони лише підказки.

Те саме правило є в SQL (site_ready_sql) — для фільтра й лічильника в
панелі. Python-версія — головна: вона вирішує показ на сайті.
"""
from __future__ import annotations

from sqlalchemy import and_, func, or_

NAME_MIN = 3
DESCRIPTION_MIN = 80

# Код → текст для панелі. Порядок — порядок показу.
ISSUES = {
    "name": f"Назва коротша за {NAME_MIN} символи",
    "price": "Немає ціни",
    "photo": "Немає фото",
    "description": f"Опис коротший за {DESCRIPTION_MIN} символів",
    "category": "Не вибрано категорію чи субкатегорію",
}
HINTS = {
    "seo_title": "SEO-заголовок складеться автоматично з назви",
    "seo_description": "SEO-опис складеться автоматично з опису",
    "image_alt": "Підпис фото (alt) складеться з назви",
}


def _text(value) -> str:
    return str(value or "").strip()


def site_issues(product) -> list[str]:
    """Коди того, чого бракує для показу на сайті (порожній список — готово)."""
    issues = []
    if len(_text(product.name)) < NAME_MIN:
        issues.append("name")
    if not product.price or product.price <= 0:
        issues.append("price")
    if not (_text(product.photo_url) or _text(getattr(product, "photo_file_id", None))):
        issues.append("photo")
    if len(_text(product.description)) < DESCRIPTION_MIN:
        issues.append("description")
    if not (product.category_id or product.subcategory_id):
        issues.append("category")
    return issues


def site_ready(product) -> bool:
    return not site_issues(product)


def seo_hints(product) -> list[str]:
    return [key for key in HINTS if not _text(getattr(product, key, ""))]


def site_ready_sql(model):
    """SQL-варіант site_ready для фільтрів панелі (працює в PostgreSQL і SQLite)."""
    def filled(column):
        return func.trim(func.coalesce(column, "")) != ""
    return and_(
        func.length(func.trim(model.name)) >= NAME_MIN,
        model.price > 0,
        or_(filled(model.photo_url), filled(model.photo_file_id)),
        func.length(func.trim(func.coalesce(model.description, ""))) >= DESCRIPTION_MIN,
        or_(model.category_id.is_not(None), model.subcategory_id.is_not(None)),
    )
