"""Діагностика й обслуговування сховища зображень.

* ``references`` — де в базі згадано кожен файл сховища (фото товарів,
  тексти категорій, блог, розсилки, промо-сторінки, налаштування).
* ``diagnose`` — звіт: обсяг по папках, нерозсортовані старі файли,
  посилання на відсутні файли, файли без жодного посилання, завеликі й
  пошкоджені, дублікати, фото товарів, що є лише в Telegram.
* ``reorganize`` — порціями: стискає без видимих втрат кожен старий файл із
  кореня, кладе в папку за тим, де він використовується, і переписує
  всі посилання в базі на нову адресу. Потім імпортує фото товарів, які
  жили лише в Telegram, у папку «Товари» — сайт перестає тягнути їх
  через Bot API на кожен перегляд.

Посилання переписуються в одній транзакції з порцією, а старі файли
видаляються лише після коміту: збій посередині лишає робочі адреси.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import tempfile
from pathlib import Path

from PIL import Image, UnidentifiedImageError
from sqlalchemy import inspect, or_, select

from shop import models as m
from shop.services import image_optimize, media_store

log = logging.getLogger(__name__)

# (модель, поля, папка, підпис). JSON-поля шукаються в серіалізованому вигляді.
SOURCES = (
    (m.Product, ("photo_url", "description"), "products", "Товар"),
    (m.Category, ("description",), "categories", "Категорія"),
    (m.Subcategory, ("description",), "categories", "Субкатегорія"),
    (m.BlogPost, ("cover_url", "body"), "blog", "Стаття"),
    (m.Broadcast, ("photo_url", "text"), "broadcasts", "Розсилка"),
    (m.PromoLandingPage, ("draft_config", "published_config"), "promo", "Промо-сторінка"),
    (m.Setting, ("value",), "site", "Налаштування"),
)
FIND = re.compile(rf"/media/(?:(?:{media_store.FOLDER_RE})/)?{media_store.NAME_RE}(?![A-Za-z0-9_.-])", re.I)
OVERSIZE_BYTES = 1_500_000
BATCH = 15
SAMPLE = 30


def _text(value) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _key(model, row) -> str:
    pk = inspect(model).primary_key[0].name
    return str(getattr(row, pk))


async def references(session) -> dict[str, list[dict]]:
    """Відносний шлях файлу → [{folder, label, field}] місць, де він згаданий."""
    found: dict[str, list[dict]] = {}
    for model, fields, folder, label in SOURCES:
        columns = [getattr(model, f) for f in fields]
        conditions = [c.is_not(None) for c in columns]
        for row in (await session.scalars(select(model).where(or_(*conditions)))).all():
            for field in fields:
                for match in FIND.finditer(_text(getattr(row, field))):
                    relative = media_store.relative_of(match.group(0))
                    if relative:
                        found.setdefault(relative, []).append(
                            {"folder": folder, "label": f"{label} {_key(model, row)}", "field": field})
    return found


def _folder_for(places: list[dict]) -> str:
    order = list(media_store.FOLDERS)
    return min((p["folder"] for p in places), key=order.index) if places else media_store.DEFAULT_FOLDER


def _stem(name: str) -> str:
    """Основа імені без старого хешу: «photo-0123456789ab.jpg» → «photo»."""
    stem = name.rsplit(".", 1)[0]
    stem = re.sub(r"-[0-9a-f]{12}$", "", stem)
    return re.sub(r"[^A-Za-z0-9_-]+", "-", stem).strip("-").lower()[:40] or "image"


def store(folder: str, stem: str, optimized: image_optimize.Optimized, base: Path | None = None) -> str:
    """Записує оптимізований файл у папку; повертає відносний шлях. Атомарно."""
    digest = hashlib.sha256(optimized.content).hexdigest()[:12]
    name = f"{stem or 'image'}-{digest}.{optimized.extension}"
    if base is None:
        directory = media_store.folder_dir(folder)
    else:
        directory = base / media_store.folder_key(folder)
        directory.mkdir(mode=0o755, exist_ok=True)
    target = directory / name
    if target.is_symlink():
        raise ValueError("symlink target")
    if not target.exists():
        fd, temporary = tempfile.mkstemp(prefix=".image-", dir=directory)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(optimized.content)
            os.chmod(temporary, 0o644)
            os.replace(temporary, target)
        finally:
            Path(temporary).unlink(missing_ok=True)
    return f"{folder}/{name}"


async def rewrite(session, mapping: dict[str, str]) -> int:
    """Замінює /media/<старий> на /media/<новий> у всіх джерелах. Без коміту."""
    if not mapping:
        return 0
    lookup = {media_store.public_url(old).lower(): media_store.public_url(new) for old, new in mapping.items()}
    changed = 0
    for model, fields, _folder, _label in SOURCES:
        columns = [getattr(model, f) for f in fields]
        for row in (await session.scalars(select(model).where(or_(*[c.is_not(None) for c in columns])))).all():
            for field in fields:
                value = getattr(row, field)
                text = _text(value)
                if "/media/" not in text:
                    continue
                updated = FIND.sub(lambda hit: lookup.get(hit.group(0).lower(), hit.group(0)), text)
                if updated != text:
                    setattr(row, field, updated if isinstance(value, str) else json.loads(updated))
                    changed += 1
    return changed


def _probe(path: Path) -> tuple[int, int] | None:
    try:
        with Image.open(path) as image:
            return image.size
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        return None


async def diagnose(session) -> dict:
    refs = await references(session)
    folders = {key: {"key": key, "label": label, "files": 0, "bytes": 0} for key, label in media_store.FOLDERS.items()}
    unsorted = {"files": 0, "bytes": 0}
    seen: dict[str, list[str]] = {}
    oversized, broken, orphans = [], [], []
    files = list(media_store.iter_files())
    for relative, path in files:
        size = path.stat().st_size
        bucket = folders[relative.split("/", 1)[0]] if "/" in relative else unsorted
        bucket["files"] += 1
        bucket["bytes"] += size
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        seen.setdefault(digest, []).append(relative)
        dims = _probe(path)
        if dims is None:
            broken.append(relative)
        elif size > OVERSIZE_BYTES or max(dims) > image_optimize.MAX_SIDE:
            oversized.append({"path": relative, "bytes": size, "width": dims[0], "height": dims[1]})
        if relative not in refs:
            orphans.append(relative)
    present = {relative for relative, _ in files}
    missing = [{"url": media_store.public_url(rel), "used_in": [p["label"] for p in places][:5]}
               for rel, places in sorted(refs.items()) if rel not in present]
    duplicates = [group for group in seen.values() if len(group) > 1]
    telegram_only = len((await session.scalars(select(m.Product.id).where(
        m.Product.photo_file_id.is_not(None), m.Product.photo_file_id != "",
        or_(m.Product.photo_url.is_(None), m.Product.photo_url == "")))).all())
    total_bytes = sum(f["bytes"] for f in folders.values()) + unsorted["bytes"]
    return {
        "folders": list(folders.values()),
        "unsorted": unsorted,
        "total": {"files": len(files), "bytes": total_bytes},
        "missing": missing[:SAMPLE], "missing_count": len(missing),
        "orphans": orphans[:SAMPLE], "orphans_count": len(orphans),
        "oversized": sorted(oversized, key=lambda x: -x["bytes"])[:SAMPLE], "oversized_count": len(oversized),
        "broken": broken[:SAMPLE], "broken_count": len(broken),
        "duplicates": duplicates[:SAMPLE], "duplicates_count": len(duplicates),
        "telegram_only": telegram_only,
        "pending": unsorted["files"] + telegram_only,
    }


async def reorganize(session, *, limit: int = BATCH, bot=None) -> dict:
    """Одна порція: старі файли з кореня → стиснені в папки; далі фото лише з Telegram."""
    refs = await references(session)
    result = {"moved": 0, "imported": 0, "broken": [], "before": 0, "after": 0, "rewritten": 0, "items": []}
    mapping: dict[str, str] = {}
    obsolete: list[Path] = []
    for relative, path in sorted(media_store.iter_files("")):
        if len(mapping) >= limit:
            break
        raw = path.read_bytes()
        try:
            optimized = image_optimize.optimize(raw)
        except image_optimize.ImageRejected:
            # Пошкоджений файл не чіпаємо: лишається в корені й у звіті.
            result["broken"].append(relative)
            continue
        folder = _folder_for(refs.get(relative, []))
        new = store(folder, _stem(relative), optimized)
        mapping[relative] = new
        obsolete.append(path)
        result["before"] += len(raw)
        result["after"] += optimized.after
        result["items"].append({"from": relative, "to": new, **optimized.report()})
    result["rewritten"] = await rewrite(session, mapping)
    await session.commit()
    from shop.services import image_variants
    for path in obsolete:
        relative = path.name
        path.unlink(missing_ok=True)
        image_variants.forget(relative)
    result["moved"] = len(mapping)

    left = limit - len(mapping)
    if left > 0 and bot is not None:
        products = (await session.scalars(select(m.Product).where(
            m.Product.photo_file_id.is_not(None), m.Product.photo_file_id != "",
            or_(m.Product.photo_url.is_(None), m.Product.photo_url == "")).order_by(m.Product.id).limit(left))).all()
        from shop.services.product_media import telegram_product_photo
        for product in products:
            try:
                raw = await telegram_product_photo(bot, product.photo_file_id)
                optimized = image_optimize.optimize(raw)
            except Exception:
                log.warning("media.telegram_import_failed", exc_info=True,
                            extra={"event": "media.telegram_import_failed", "productId": product.id})
                result["broken"].append(f"telegram:product-{product.id}")
                continue
            from shop.services.seo import slugify
            stem = re.sub(r"[^a-z0-9_-]+", "-", slugify(product.name)).strip("-")[:40]
            relative = store("products", stem or f"product-{product.id}", optimized)
            product.photo_url = media_store.public_url(relative)
            result["imported"] += 1
            result["before"] += len(raw)
            result["after"] += optimized.after
            result["items"].append({"from": f"telegram:product-{product.id}", "to": relative, **optimized.report()})
        await session.commit()
    broken_root = [b for b in result["broken"] if not b.startswith("telegram:")]
    remaining = sum(1 for _ in media_store.iter_files("")) - len(broken_root)
    if bot is not None:
        remaining += len((await session.scalars(select(m.Product.id).where(
            m.Product.photo_file_id.is_not(None), m.Product.photo_file_id != "",
            or_(m.Product.photo_url.is_(None), m.Product.photo_url == "")))).all())
    result["remaining"] = max(0, remaining)
    result["done"] = result["moved"] + result["imported"] == 0 or result["remaining"] == 0
    log.info("media.reorganize", extra={"event": "media.reorganize", **{k: v for k, v in result.items() if k != "items"}})
    return result
