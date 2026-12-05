"""Змінні оточення, змінені з панелі.

``deploy/.env`` лежить на хості й потрапляє в контейнери через compose
``env_file`` — з контейнера його не переписати, і це правильно: API не має
права керувати власним запуском. Тому зміни з панелі живуть окремо, у
``/data/env/overrides.json`` (том ``deploy/data/env``):

* файл читається під час старту кожного процесу бекенду й має пріоритет
  над ``.env`` (див. ``Settings.settings_customise_sources``);
* запис атомарний (tmp + fsync + rename) під flock, права 0600;
* перед кожною зміною попередня версія йде в ``history/`` — останні
  ``KEEP_SNAPSHOTS`` знімків, щоб зміну можна було відкотити;
* ``journal.jsonl`` — хто, коли й які КЛЮЧІ змінив. Значень там немає;
* ``ENV_OVERRIDES_DISABLED=1`` у ``.env`` вимикає шар повністю — аварійний
  вихід, якщо з панелі збережено щось, з чим система не стартує.

Модуль імпортується з ``shop.config``, тому сам не імпортує конфіг і
обходиться стандартною бібліотекою.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path

VERSION = 1
KEEP_SNAPSHOTS = 10
JOURNAL_LIMIT = 200
# Мітка старту процесу: запит на перезапуск, новіший за неї, означає, що
# процес працює зі старими значеннями й має перезапуститися.
STARTED_AT = time.time()

# Те, що процес прочитав під час старту. Різниця з файлом = «зміни чекають
# перезапуску», і панель про це каже.
_loaded: dict[str, str] | None = None


class EnvConflict(Exception):
    """Файл змінено після того, як панель його прочитала."""


def disabled() -> bool:
    return os.environ.get("ENV_OVERRIDES_DISABLED", "").strip().lower() in {"1", "true", "yes", "on"}


def supervised() -> bool:
    """Процес працює під Docker із restart: always — самоперезапуск безпечний."""
    return os.environ.get("ELFAR_SUPERVISED", "").strip() == "1"


def env_dir() -> Path:
    explicit = os.environ.get("ELFAR_ENV_DIR", "").strip()
    if explicit:
        return Path(explicit)
    return Path(os.environ.get("ELFAR_DATA_ROOT", "/data")) / "env"


def _file() -> Path:
    return env_dir() / "overrides.json"


def _revision(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()[:24] if raw else "empty"


def _parse(raw: bytes) -> dict[str, str]:
    data = json.loads(raw.decode("utf-8"))
    values = data.get("values") if isinstance(data, dict) else None
    if not isinstance(values, dict):
        raise ValueError("overrides.json: немає розділу values")
    return {str(k): str(v) for k, v in values.items()
            if isinstance(k, str) and isinstance(v, (str, int, float, bool))}


def read() -> tuple[dict[str, str], str]:
    """(значення, ревізія). Відсутній файл — порожньо, без помилки."""
    path = _file()
    try:
        if path.is_symlink():
            raise ValueError("overrides.json не може бути символьним посиланням")
        raw = path.read_bytes()
    except FileNotFoundError:
        return {}, "empty"
    return _parse(raw), _revision(raw)


_KEY_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
# Те, що було в оточенні процесу до застосування панелі: «повернути .env»
# і перевірка конфігу без панелі мають бачити саме це, а не значення панелі.
_baseline: dict[str, str | None] = {}
_exported: set[str] = set()
_isolation = threading.local()


def _allowed(name: str) -> bool:
    """Лише відомі каталогу ключі. Пошкоджений або підкинутий файл не задасть
    PATH, LD_PRELOAD чи PYTHON* — тільки змінні магазину."""
    from shop import env_catalog
    return bool(_KEY_NAME.match(name)) and env_catalog.known(name)


def apply_to_environ() -> dict[str, str]:
    """Значення панелі → os.environ процесу. Викликається з ``shop/__init__.py``.

    Так їх бачить увесь код, що читає оточення напряму: маскування секретів
    у журналі, рівень журналу, оплати, Android, SMS, ліміти входу. Без цього
    токен бота, заданий у панелі, не маскувався б у журналі, а LOG_LEVEL із
    панелі програвав би значенню з .env.
    """
    values = load_for_settings()
    for name, value in values.items():
        if not _allowed(name):
            continue
        key = name.upper()
        if name not in _exported:
            _baseline[name] = os.environ.get(key)
            _exported.add(name)
        os.environ[key] = value
    return values


def baseline(name: str) -> str | None:
    """Значення з оточення (.env) без панелі; None — змінної там немає."""
    if name in _exported:
        return _baseline.get(name)
    return os.environ.get(name.upper())


def exported() -> set[str]:
    return set(_exported)


@contextlib.contextmanager
def isolated():
    """Конфіг будується без файла панелі — для перевірки нового набору значень."""
    previous = getattr(_isolation, "on", False)
    _isolation.on = True
    try:
        yield
    finally:
        _isolation.on = previous


def load_for_settings() -> dict[str, str]:
    """Значення для Settings. Пошкоджений файл не валить старт — лише попереджає."""
    global _loaded
    if getattr(_isolation, "on", False):
        return {}
    if disabled():
        _loaded = {}
        return {}
    try:
        values, _ = read()
    except (OSError, ValueError) as exc:
        # Логування ще не налаштоване — пишемо в stderr, без значень
        import sys
        hint = " — права виправить крок data-init у deploy.sh" if isinstance(exc, PermissionError) else ""
        print(f"ENV із панелі не прочитано ({type(exc).__name__}){hint}; діють значення з .env",
              file=sys.stderr)
        values = {}
    _loaded = dict(values)
    return values


def loaded() -> dict[str, str]:
    return dict(_loaded or {})


@contextlib.contextmanager
def _locked():
    directory = env_dir()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(directory / ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield directory
    finally:
        with contextlib.suppress(OSError):
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _atomic_write(path: Path, raw: bytes) -> None:
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(temporary, os.O_CREAT | os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            temporary.unlink()
        raise
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _encode(values: dict[str, str], actor: str) -> bytes:
    payload = {"version": VERSION, "updated_at": time.time(), "updated_by": actor,
               "values": dict(sorted(values.items()))}
    return json.dumps(payload, ensure_ascii=False, indent=1).encode("utf-8")


def _snapshot(directory: Path) -> None:
    current = directory / "overrides.json"
    if not current.exists():
        return
    history = directory / "history"
    history.mkdir(exist_ok=True, mode=0o700)
    stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime()) + f"-{time.time_ns() % 1_000_000:06d}"
    _atomic_write(history / f"{stamp}.json", current.read_bytes())
    snapshots = sorted(history.glob("*.json"))
    for old in snapshots[:-KEEP_SNAPSHOTS]:
        with contextlib.suppress(OSError):
            old.unlink()


def _journal(directory: Path, action: str, actor: str, keys) -> None:
    path = directory / "journal.jsonl"
    line = json.dumps({"at": time.time(), "action": action, "actor": actor,
                       "keys": sorted(keys)}, ensure_ascii=False) + "\n"
    fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as handle:
        handle.write(line)
    # Журнал не росте безмежно
    lines = path.read_text(encoding="utf-8").splitlines()
    if len(lines) > JOURNAL_LIMIT * 2:
        _atomic_write(path, ("\n".join(lines[-JOURNAL_LIMIT:]) + "\n").encode("utf-8"))


def journal(limit: int = 20) -> list[dict]:
    path = env_dir() / "journal.jsonl"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    rows = []
    for line in reversed(lines):
        with contextlib.suppress(ValueError):
            row = json.loads(line)
            if isinstance(row, dict):
                rows.append({"at": row.get("at"), "action": row.get("action"),
                             "actor": row.get("actor"), "keys": list(row.get("keys") or [])})
        if len(rows) >= limit:
            break
    return rows


def write(changes: dict[str, str | None], *, revision: str, actor: str) -> tuple[dict[str, str], str]:
    """Застосовує зміни: рядок — нове значення, None — повернути значення з .env."""
    with _locked() as directory:
        values, current = read()
        if current != revision:
            raise EnvConflict
        for key, value in changes.items():
            if value is None:
                values.pop(key, None)
            else:
                values[key] = value
        _snapshot(directory)
        raw = _encode(values, actor)
        _atomic_write(directory / "overrides.json", raw)
        _journal(directory, "changed", actor, changes)
        return values, _revision(raw)


def snapshots() -> list[Path]:
    return sorted((env_dir() / "history").glob("*.json"))


def rollback(*, revision: str, actor: str) -> tuple[dict[str, str], str, list[str]]:
    """Повертає попередню версію файла. Поточна теж зберігається в історії."""
    with _locked() as directory:
        values, current = read()
        if current != revision:
            raise EnvConflict
        history = snapshots()
        if not history:
            raise FileNotFoundError("Немає попередньої версії")
        latest = history[-1]
        raw = latest.read_bytes()
        previous = _parse(raw)
        changed = {k for k in set(values) | set(previous) if values.get(k) != previous.get(k)}
        _atomic_write(directory / "overrides.json", raw)
        latest.unlink()
        _journal(directory, "rolled_back", actor, changed)
        return previous, _revision(raw), sorted(changed)


# ------------------------------------------------------------ перезапуск
def request_restart(actor: str) -> float:
    with _locked() as directory:
        at = time.time()
        _atomic_write(directory / "restart.json",
                      json.dumps({"at": at, "actor": actor}).encode("utf-8"))
        _journal(directory, "restart", actor, [])
        return at


def restart_due(started_at: float | None = None) -> bool:
    """Чи просили перезапуск після старту цього процесу."""
    try:
        data = json.loads((env_dir() / "restart.json").read_text())
        return float(data["at"]) > (STARTED_AT if started_at is None else started_at)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def restart_self(delay: float = 1.5) -> bool:
    """Мʼяко завершує процес; Docker (restart: always) підніме його з новими значеннями."""
    if not supervised():
        return False
    import signal
    import threading

    def stop():
        os.kill(os.getpid(), signal.SIGTERM)

    timer = threading.Timer(delay, stop)
    timer.daemon = True
    timer.start()
    return True
