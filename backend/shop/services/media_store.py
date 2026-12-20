"""Сховище зображень: папки («паки») за призначенням, адреси й посилання.

Файли лежать у MEDIA_DIR/<папка>/<імʼя>, публічна адреса — /media/<папка>/<імʼя>.
Старі файли в корені (/media/<імʼя>) і далі віддаються, доки їх не
розсортує обслуговування (``media_library.reorganize``).

Імʼя файлу — читабельна основа + 12 символів SHA-256 вмісту: інший вміст —
інша адреса, тож nginx і браузери кешують назавжди.
"""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

# Ключ → підпис у панелі. Порядок — порядок «паків» у виборі фото.
FOLDERS: dict[str, str] = {
    "products": "Товари",
    "categories": "Категорії",
    "blog": "Блог",
    "broadcasts": "Розсилки",
    "promo": "Промо-сторінки",
    "site": "Сайт і налаштування",
    "other": "Інше",
}
DEFAULT_FOLDER = "other"
EXTENSIONS = ("jpg", "jpeg", "png", "gif", "webp")
NAME_RE = r"[A-Za-z0-9_-]+\.(?:jpg|jpeg|png|gif|webp)"
FOLDER_RE = "|".join(FOLDERS)
# /media/<імʼя> (старий корінь) або /media/<папка>/<імʼя>.
PATH = re.compile(rf"^/media/(?:(?P<folder>{FOLDER_RE})/)?(?P<name>{NAME_RE})$", re.I)
# Відносний шлях усередині сховища: «products/photo-ab12.jpg» або «photo-ab12.jpg».
RELATIVE = re.compile(rf"^(?:(?P<folder>{FOLDER_RE})/)?(?P<name>{NAME_RE})$", re.I)


def root() -> Path:
    from shop.paths import media_dir
    return media_dir()


def folder_key(value: str | None) -> str:
    key = (value or "").strip().lower()
    if key not in FOLDERS:
        raise ValueError("Невідома папка сховища")
    return key


def folder_dir(key: str) -> Path:
    path = root() / folder_key(key)
    path.mkdir(mode=0o755, exist_ok=True)
    return path


def public_url(relative: str) -> str:
    return "/media/" + relative


def relative_of(value: str | None, *, own_host: str | None = None) -> str | None:
    """Відносний шлях файлу сховища за адресою (відносною чи абсолютною), інакше None."""
    raw = (value or "").strip()
    if not raw:
        return None
    try:
        parts = urlsplit(raw)
    except ValueError:
        return None
    if parts.scheme or parts.netloc:
        if parts.scheme not in {"http", "https"}:
            return None
        if own_host is not None:
            host = (parts.hostname or "").removeprefix("www.")
            if not own_host or host != own_host.removeprefix("www."):
                return None
    match = PATH.fullmatch(unquote(parts.path))
    if not match:
        return None
    folder, name = match.group("folder"), match.group("name")
    return f"{folder.lower()}/{name}" if folder else name


def path_of(relative: str) -> Path | None:
    """Файл на диску за відносним шляхом або None (невалідний шлях / symlink / немає файлу)."""
    match = RELATIVE.fullmatch(relative or "")
    if not match:
        return None
    base = root()
    path = base / relative
    try:
        if path.is_symlink() or (path.parent != base and path.parent.is_symlink()):
            return None
        if not path.resolve().is_relative_to(base.resolve()) or not path.is_file():
            return None
    except OSError:
        return None
    return path


def iter_files(folder: str | None = None):
    """(відносний шлях, Path) усіх зображень: однієї папки, кореня ("") чи всіх (None)."""
    base = root()
    places = [""] + list(FOLDERS) if folder is None else [folder]
    for place in places:
        directory = base / place if place else base
        if not directory.is_dir() or directory.is_symlink():
            continue
        for path in directory.iterdir():
            if (path.is_file() and not path.is_symlink() and not path.name.startswith(".")
                    and RELATIVE.fullmatch(path.name)):
                yield (f"{place}/{path.name}" if place else path.name), path
