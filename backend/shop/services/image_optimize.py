"""Стискання зображень без видимої втрати якості.

Раніше кожне завантаження перезберігалось Pillow зі стандартною якістю
JPEG 75 — фото товарів тьмяніли на градієнтах і дрібному тексті упаковки,
а PNG зберігались без стискання. Тепер:

* довша сторона більша за MAX_SIDE зменшується до MAX_SIDE (сайт віддає
  щонайбільше 1600 px, з запасом на зум і retina);
* непрозоре фото кодується в JPEG із найменшою якістю, за якої PSNR
  відносно (зменшеного) оригіналу не нижче PSNR_MIN дБ — поріг, за яким
  різницю не видно навіть при порівнянні поруч. Прогресивний JPEG із
  оптимізованими таблицями Хаффмана;
* прозорі зображення лишаються PNG і стискаються без втрат (палітра —
  лише якщо кольорів справді не більше 256);
* анімації (GIF/WebP) не перекодовуються — лише перевіряються межі.

Метадані (EXIF, GPS, коментарі) і дописані в кінець файлу дані завжди
відкидаються: файл будується наново з пікселів.
"""
from __future__ import annotations

import math
import warnings
from dataclasses import dataclass
from io import BytesIO

from PIL import Image, ImageChops, ImageOps, ImageSequence, ImageStat, UnidentifiedImageError

MAX_SIDE = 2560
PSNR_MIN = 42.0
MAX_PIXELS = 20_000_000
# (якість, субдискретизація): від меншого файлу до більшого. 0 — 4:4:4.
JPEG_STEPS = ((84, 2), (88, 2), (90, 0), (93, 0), (95, 0), (97, 0))
FORMATS = ["JPEG", "PNG", "GIF", "WEBP"]
MIME = {"JPEG": ("jpg", "image/jpeg"), "PNG": ("png", "image/png"),
        "GIF": ("gif", "image/gif"), "WEBP": ("webp", "image/webp")}


class ImageRejected(ValueError):
    """Файл не є допустимим зображенням або перевищує межі."""


@dataclass
class Optimized:
    content: bytes
    extension: str
    mime: str
    width: int
    height: int
    before: int
    after: int
    psnr: float | None  # None — без втрат (PNG/анімація)
    resized: bool

    def report(self) -> dict:
        return {"before": self.before, "after": self.after, "width": self.width, "height": self.height,
                "psnr": None if self.psnr is None or math.isinf(self.psnr) else round(self.psnr, 1),
                "resized": self.resized, "format": self.extension}


def psnr(reference: Image.Image, candidate: Image.Image) -> float:
    """PSNR у дБ між двома RGB-зображеннями однакового розміру."""
    diff = ImageChops.difference(reference.convert("RGB"), candidate.convert("RGB"))
    rms = ImageStat.Stat(diff).rms
    mse = sum(v * v for v in rms) / len(rms)
    return math.inf if mse == 0 else 10 * math.log10(255 * 255 / mse)


def _has_alpha(image: Image.Image) -> bool:
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        alpha = image.convert("RGBA").getchannel("A")
        return alpha.getextrema()[0] < 255
    return False


def _jpeg(reference: Image.Image) -> tuple[bytes, float]:
    """Найменший JPEG, що тримає PSNR_MIN; інакше — найякісніший зі сходинок."""
    best = None
    for quality, subsampling in JPEG_STEPS:
        out = BytesIO()
        reference.save(out, format="JPEG", quality=quality, subsampling=subsampling,
                       optimize=True, progressive=True)
        data = out.getvalue()
        with Image.open(BytesIO(data)) as decoded:
            score = psnr(reference, decoded)
        best = (data, score)
        if score >= PSNR_MIN:
            break
    return best


def _png(image: Image.Image) -> bytes:
    """PNG без втрат: палітра лише коли кольорів ≤ 256 (точно, без квантування)."""
    candidate = image
    colors = image.getcolors(256)
    if colors is not None:
        try:
            candidate = image.quantize(colors=len(colors), method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
            if ImageChops.difference(candidate.convert(image.mode), image).getbbox() is not None:
                candidate = image  # квантування щось змінило — лишаємо повнокольоровий
        except (ValueError, OSError):
            candidate = image
    out = BytesIO()
    candidate.save(out, format="PNG", optimize=True, compress_level=9)
    return out.getvalue()


def _limits(image: Image.Image) -> int:
    width, height = image.size
    frames = getattr(image, "n_frames", 1)
    if width > 8192 or height > 8192 or width * height > MAX_PIXELS or frames > 100 or width * height * frames > 32_000_000:
        raise ImageRejected("image limits")
    return frames


def _animated(image: Image.Image, fmt: str, before: int) -> Optimized:
    frames, durations = [], []
    for frame in ImageSequence.Iterator(image):
        frame.load()
        clean = Image.new("RGBA", frame.size)
        clean.paste(frame.convert("RGBA"))
        frames.append(clean)
        durations.append(max(10, min(60000, int(frame.info.get("duration", 100)))))
    out = BytesIO()
    frames[0].save(out, format=fmt, save_all=True, append_images=frames[1:], duration=durations, loop=0,
                   **({"optimize": True} if fmt == "GIF" else {"lossless": True}))
    data = out.getvalue()
    extension, mime = MIME[fmt]
    return Optimized(data, extension, mime, frames[0].width, frames[0].height, before, len(data), None, False)


def optimize(raw: bytes) -> Optimized:
    """Чистий, стиснений без видимих втрат файл. ImageRejected — не зображення/за межами."""
    before = len(raw)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw), formats=FORMATS) as image:
                fmt = image.format
                frames = _limits(image)
                if frames > 1 and fmt in ("GIF", "WEBP"):
                    return _animated(image, fmt, before)
                image.load()
                frame = ImageOps.exif_transpose(image)
                alpha = _has_alpha(frame)
                frame = frame.convert("RGBA" if alpha else "RGB")
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError,
            Image.DecompressionBombWarning) as exc:
        raise ImageRejected(str(exc) or "invalid image") from None

    resized = max(frame.size) > MAX_SIDE
    if resized:
        frame.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
    if alpha:
        data, score, out_fmt = _png(frame), None, "PNG"
    else:
        data, score = _jpeg(frame)
        out_fmt = "JPEG"
        # Плоска графіка (логотипи, банери з текстом у PNG/WebP) без втрат буває
        # меншою за JPEG. JPEG-джерело лишається JPEG: так очікують і люди, і Telegram.
        if fmt != "JPEG" and frame.getcolors(65536) is not None:
            lossless = _png(frame)
            if len(lossless) <= len(data):
                data, score, out_fmt = lossless, None, "PNG"
    extension, mime = MIME[out_fmt]
    return Optimized(data, extension, mime, frame.width, frame.height, before, len(data), score, resized)
