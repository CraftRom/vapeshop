"""Зберігання зображень на власному сервері.

Раніше картинку можна було лише вказати посиланням на чужий хостинг. Це
працює рівно доти, доки той хостинг живий: коли він зникає, каталог
залишається без фото, і дізнаєтесь ви про це від клієнта.

Файли лягають у MEDIA_DIR, віддає їх nginx напряму — застосунок у цьому
не бере участі, бо перекладати мегабайти через Python немає сенсу.
"""
from __future__ import annotations

import hashlib
import asyncio
import os
import tempfile
import warnings
from io import BytesIO
from PIL import Image, ImageOps, ImageSequence, UnidentifiedImageError
from starlette.concurrency import run_in_threadpool
import re
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, Query

from api.auth import Principal, require_admin, require_staff
from shop.repo.base import Repository
from shop.repo.factory import get_repo

router = APIRouter(prefix="/api/media", tags=["media"])

# Тільки зображення й тільки ті формати, які точно показує Telegram.
# Перевіряємо не за розширенням у назві, а за вмістом: розширення пише
# той, хто вантажить, і йому не можна вірити.
SIGNATURES = {
    b"\xff\xd8\xff": ("jpg", "image/jpeg"),
    b"\x89PNG\r\n\x1a\n": ("png", "image/png"),
    b"GIF87a": ("gif", "image/gif"),
    b"GIF89a": ("gif", "image/gif"),
    b"RIFF": ("webp", "image/webp"),  # уточнюється нижче
}

MAX_BYTES = 8 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 20_000_000
_DECODE_SLOTS = asyncio.Semaphore(2)


def _media_dir() -> Path:
    """Каталог медіа. Шлях фіксований — див. shop.paths."""
    from shop.paths import media_dir

    return media_dir()



def _sniff(head: bytes) -> tuple[str, str]:
    """Формат за вмістом файлу. Повертає (розширення, MIME)."""
    for signature, (extension, mime) in SIGNATURES.items():
        if head.startswith(signature):
            if signature == b"RIFF":
                # RIFF — контейнер не лише для WebP: там може бути звук
                # або відео. Формат уточнює мітка на 8-му байті.
                if head[8:12] != b"WEBP":
                    continue
            return extension, mime
    raise HTTPException(
        415,
        "Підтримуються лише зображення: JPEG, PNG, GIF або WebP. "
        "Формат визначається за вмістом файлу, а не за назвою",
    )


def _safe_name(original: str, digest: str, extension: str) -> str:
    """Ім'я файлу: читабельна основа плюс хеш вмісту.

    Хеш потрібен, щоб повторне завантаження того самого файлу не плодило
    копій, а різні файли з однаковою назвою не затирали одне одного.
    Основа лишається читабельною, щоб у переліку було видно, що це.
    """
    stem = Path(original or "").stem[:40]
    stem = re.sub(r"[^A-Za-z0-9_-]+", "-", stem).strip("-").lower()
    return f"{stem or 'image'}-{digest[:12]}.{extension}"


def _public_url(name: str) -> str:
    return f"/media/{name}"


def _describe(path: Path, relative: str | None = None) -> dict:
    stat = path.stat()
    relative = relative or path.name
    return {
        "name": path.name,
        "path": relative,
        "folder": relative.split("/", 1)[0] if "/" in relative else "",
        "url": _public_url(relative),
        "sizeBytes": stat.st_size,
        "uploadedAt": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
    }


def _canonical_image(raw: bytes) -> tuple[bytes, str, str]:
    """Decode bounded raster images, discard EXIF/comments and appended payloads."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw), formats=["JPEG", "PNG", "GIF", "WEBP"]) as image:
                fmt = image.format
                width, height = image.size
                count = getattr(image, "n_frames", 1)
                if width > 8192 or height > 8192 or width * height > 20_000_000 or count > 100 or width * height * count > 32_000_000:
                    raise ValueError("image limits")
                frames, durations = [], []
                for frame in ImageSequence.Iterator(image):
                    frame.load()
                    frame = ImageOps.exif_transpose(frame)
                    clean = Image.new("RGB" if fmt == "JPEG" else "RGBA", frame.size)
                    clean.paste(frame.convert(clean.mode))
                    frames.append(clean)
                    durations.append(max(10, min(60000, int(frame.info.get("duration", 100)))))
                output = BytesIO()
                if count > 1 and fmt in ("GIF", "WEBP"):
                    frames[0].save(output, format=fmt, save_all=True, append_images=frames[1:], duration=durations, loop=0)
                else:
                    frames[0].save(output, format=fmt)
                content = output.getvalue()
                if len(content) > MAX_BYTES:
                    raise ValueError("encoded size")
                extension, mime = {"JPEG": ("jpg", "image/jpeg"), "PNG": ("png", "image/png"), "GIF": ("gif", "image/gif"), "WEBP": ("webp", "image/webp")}[fmt]
                return content, extension, mime
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise HTTPException(415, "Зображення пошкоджене або перевищує межі: 20 Мп, 8192 px, 100 кадрів / 32 Мп сумарно")


def _store_image(target: Path, content: bytes) -> bool:
    if target.is_symlink():
        raise HTTPException(400, "Неприпустимий файл")
    if target.exists():
        return True
    fd, temporary = tempfile.mkstemp(prefix=".image-", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
        os.chmod(temporary, 0o644)
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return False


def _folder(value: str | None) -> str:
    from shop.services import media_store
    try:
        return media_store.folder_key(value or media_store.DEFAULT_FOLDER)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("", status_code=201)
async def upload(file: UploadFile = File(...), folder: str = Form("other"),
                 who: Principal = Depends(require_staff)):
    """Завантаження в папку за призначенням: товари, категорії, блог, розсилки…

    Файл стискається без видимих втрат (shop.services.image_optimize):
    довша сторона до 2560 px, JPEG з якістю, що тримає PSNR ≥ 42 дБ,
    прозорі зображення — PNG без втрат.
    """
    from shop.services import image_optimize, media_library
    key = _folder(folder)
    chunks, total = [], 0
    while chunk := await file.read(256 * 1024):
        total += len(chunk)
        if total > MAX_BYTES:
            raise HTTPException(413, "Файл більший за 8 МБ")
        chunks.append(chunk)
    async with _DECODE_SLOTS:
        try:
            optimized = await run_in_threadpool(image_optimize.optimize, b"".join(chunks))
        except image_optimize.ImageRejected:
            raise HTTPException(415, "Зображення пошкоджене або перевищує межі: 20 Мп, 8192 px, 100 кадрів / 32 Мп сумарно") from None
        stem = media_library._stem(Path(file.filename or "").stem + ".x")
        expected = f"{stem}-{hashlib.sha256(optimized.content).hexdigest()[:12]}.{optimized.extension}"
        reused = (_media_dir() / key / expected).is_file()
        relative = await run_in_threadpool(media_library.store, key, stem, optimized, _media_dir())
    path = _media_dir() / relative
    return {**_describe(path, relative), "mime": optimized.mime, "reused": reused, "optimized": optimized.report()}


@router.get("")
async def library(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    search: str = Query('', max_length=120),
    folder: str | None = Query(None, max_length=32),
    who: Principal = Depends(require_staff),
):
    """Уже завантажені зображення, найновіші першими, і «паки» (папки) з лічильниками.

    folder: ключ папки, "unsorted" — старі файли з кореня, порожньо — усе сховище.
    """
    from shop.services import media_store
    all_files = list(media_store.iter_files())
    packs = {key: {"key": key, "label": label, "files": 0, "bytes": 0} for key, label in media_store.FOLDERS.items()}
    unsorted = {"key": "unsorted", "label": "Нерозсортовані", "files": 0, "bytes": 0}
    for relative, path in all_files:
        bucket = packs[relative.split("/", 1)[0]] if "/" in relative else unsorted
        bucket["files"] += 1
        bucket["bytes"] += path.stat().st_size
    if folder == "unsorted":
        files = [(r, p) for r, p in all_files if "/" not in r]
    elif folder:
        key = _folder(folder)
        files = [(r, p) for r, p in all_files if r.startswith(key + "/")]
    else:
        files = all_files
    files.sort(key=lambda item: item[1].stat().st_mtime, reverse=True)
    total_bytes = sum(b["bytes"] for b in packs.values()) + unsorted["bytes"]
    if search.strip():
        needle = search.strip().casefold()
        files = [(r, p) for r, p in files if needle in r.casefold()]
    return {
        "files": [_describe(p, r) for r, p in files[offset:offset + limit]],
        "folders": [*packs.values(), *([unsorted] if unsorted["files"] else [])],
        "total": len(files),
        "storedTotal": len(all_files),
        "totalBytes": total_bytes,
        "offset": offset, "limit": limit, "has_more": offset + limit < len(files),
    }


@router.get("/diagnostics")
async def diagnostics(who: Principal = Depends(require_admin), repo: Repository = Depends(get_repo)):
    """Звіт про сховище: папки, нерозсортовані, відсутні, зайві, завеликі, пошкоджені, дублікати."""
    from shop.services import media_library
    return await media_library.diagnose(repo.s)


@router.post("/reorganize")
async def reorganize(limit: int = Query(15, ge=1, le=50), who: Principal = Depends(require_admin),
                     repo: Repository = Depends(get_repo)):
    """Одна порція обслуговування: стиснути й розкласти старі файли, переписати посилання.

    Панель викликає порціями, доки ``done`` не стане true: довгий запит
    упирався б у таймаут nginx, а порція — це секунди.
    """
    from api.routers.orders import _bot
    from shop.services import media_library, seo
    async with _DECODE_SLOTS:
        result = await media_library.reorganize(repo.s, limit=limit, bot=_bot())
    seo.invalidate()
    return result


@router.delete("/{folder}/{name}", status_code=204)
async def remove_in_folder(folder: str, name: str, who: Principal = Depends(require_staff),
                           repo: Repository = Depends(get_repo)):
    return await _remove(f"{_folder(folder)}/{name}", repo)


@router.delete("/{name}", status_code=204)
async def remove(name: str, who: Principal = Depends(require_staff), repo: Repository = Depends(get_repo)):
    """Видалення файлу з кореня (старі, ще не розсортовані)."""
    return await _remove(name, repo)


async def _remove(relative: str, repo: Repository):
    """Ім'я приходить із запиту й підставляється у шлях, тому перевіряємо його
    окремо: роздільник каталогів поза папкою чи «..» — спроба вийти за межі."""
    from shop.services import image_variants, media_library, media_store
    name = relative.rsplit("/", 1)[-1]
    if "\\" in relative or name.startswith(".") or ".." in relative or not media_store.RELATIVE.fullmatch(relative):
        raise HTTPException(400, "Неприпустиме ім'я файлу")
    target = media_store.path_of(relative)
    if target is None:
        raise HTTPException(404, "Файл не знайдено")
    references = await repo.media_references(_public_url(relative))
    used = (await media_library.references(repo.s)).get(relative)
    if any(references.values()) or used:
        raise HTTPException(409, 'Зображення використовується (товари, категорії, блог, розсилки чи промо). Спочатку приберіть його з цих записів')
    target.unlink()
    image_variants.forget(relative)
    return None
