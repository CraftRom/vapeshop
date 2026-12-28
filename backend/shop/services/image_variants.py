"""Smaller WebP copies of uploaded images for the storefront (ported from ACCORD NICHE).

Uploads are kept as sent; phones downloaded those originals for every
product card of the Vaporka website. A copy at a fixed width is made on the first
request and kept next to the media in ``.variants`` (nginx never serves dot
directories), so photos uploaded before this release get copies too, with no
migration. Animated images are served as uploaded.
"""
from __future__ import annotations

import os
import warnings
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

# Widths offered to the browser in srcset: phone / desktop card, retina phone
# card, phone detail, desktop detail, retina detail. The website's srcset
# (website/src/ui.jsx) uses all of them; the Mini App a subset.
WIDTHS = (320, 480, 640, 960, 1600)
# «photo.jpg» (старий корінь) або «products/photo.jpg» (папка сховища).
from shop.services.media_store import RELATIVE as NAME  # noqa: E402
QUALITY = 80
MAX_PIXELS = 20_000_000


def _directory() -> Path:
    from shop.paths import media_dir
    return media_dir()


def variants_dir() -> Path:
    path = _directory() / ".variants"
    path.mkdir(exist_ok=True)
    return path


def _flat(name: str) -> str:
    """«products/photo.jpg» → «products--photo»; «--» не трапляється в іменах сховища."""
    return name.rsplit(".", 1)[0].replace("/", "--")


def _target(name: str, width: int) -> Path:
    stem, extension = _flat(name), name.rsplit(".", 1)[1]
    return variants_dir() / f"{stem}-{extension}-w{width}.webp"


def _encode(source: Path, width: int) -> bytes | None:
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(source, formats=["JPEG", "PNG", "GIF", "WEBP"]) as image:
            if image.width * image.height > MAX_PIXELS:
                return None
            if getattr(image, "n_frames", 1) > 1:
                return None  # animation: keep the original
            frame = ImageOps.exif_transpose(image)
            frame = frame.convert("RGBA" if frame.mode in ("RGBA", "LA", "P", "PA") else "RGB")
            frame.thumbnail((width, width * 4), Image.Resampling.LANCZOS)
            output = BytesIO()
            frame.save(output, format="WEBP", quality=QUALITY, method=4)
            return output.getvalue()


@lru_cache(maxsize=4096)
def _dimensions(path: Path, modified: int) -> tuple[int, int] | None:
    try:
        with Image.open(path, formats=["JPEG", "PNG", "GIF", "WEBP"]) as image:  # читає лише заголовок файлу
            width, height = image.size
            # Orientation 5–8: фото повернуте на 90°, на сайті сторони міняються місцями.
            # PNG без EXIF у заголовку Pillow заради нього розпаковує цілком — десятки мс на фото.
            header_only = image.format != "PNG" or "exif" in image.info
            turned = header_only and image.getexif().get(0x0112, 1) in (5, 6, 7, 8)
    except (OSError, ValueError, SyntaxError, UnidentifiedImageError, Image.DecompressionBombError):
        return None
    return (height, width) if turned else (width, height)


def dimensions(name: str) -> tuple[int, int] | None:
    """Ширина й висота фото, як їх побачить покупець, або None."""
    from shop.services.media_store import path_of
    try:
        # Тека медіа може бути недоступна: без розмірів сторінка товару все одно працює.
        path = path_of(name)
        return _dimensions(path, path.stat().st_mtime_ns) if path else None
    except OSError:
        return None


def variant(name: str, width: int) -> Path | None:
    """Path to the WebP copy of a media file at this width, or None to serve the original."""
    if width not in WIDTHS or not NAME.fullmatch(name or ""):
        return None
    from shop.services.media_store import path_of
    source = path_of(name)
    if source is None:
        return None
    target = _target(name, width)
    try:
        if target.is_file() and target.stat().st_mtime >= source.stat().st_mtime:
            return target
        content = _encode(source, width)
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        return None
    if content is None:
        return None
    if content and len(content) >= source.stat().st_size and source.suffix.lower() == ".webp":
        return None  # the original is already smaller
    temporary = target.with_suffix(f".{os.getpid()}.tmp")
    temporary.write_bytes(content)
    os.replace(temporary, target)
    return target


def forget(name: str) -> None:
    """Delete the copies of a media file that was removed."""
    if not NAME.fullmatch(name or ""):
        return
    stem, extension = _flat(name), name.rsplit(".", 1)[1]
    directory = _directory() / ".variants"
    if directory.is_dir():
        for path in directory.glob(f"{stem}-{extension}-w*.webp"):
            path.unlink(missing_ok=True)
