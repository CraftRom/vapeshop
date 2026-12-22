"""Керування додатковими ботами магазину (лише системний адміністратор).

Бот додається за токеном від BotFather. Токен одразу перевіряється в
Telegram (getMe), шифрується й більше ніколи не повертається в панель.
Процес бота підхоплює зміни сам, приблизно за 30 секунд; у serverless
вебхук нового бота реєструється одразу.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.auth import Principal, require_sysadmin
from shop import bots
from shop import security_log as security
from shop.config import settings
from shop.repo.base import Repository
from shop.repo.factory import get_repo
from shop.secret_crypto import encrypt_secret

router = APIRouter(prefix="/api/bots", tags=["bots"])
log = logging.getLogger("bot.registry")

TOKEN_RE = re.compile(r"^\d{5,15}:[A-Za-z0-9_-]{30,64}$")
SHORT_NAME_RE = re.compile(r"^[A-Za-z0-9_]{3,30}$")
MAX_BOTS = 20


class BotIn(BaseModel):
    token: str = Field(..., max_length=128)
    title: str = Field("", max_length=128)
    miniappShortName: str = Field("", max_length=64)


class BotPatch(BaseModel):
    title: str | None = Field(None, max_length=128)
    miniappShortName: str | None = Field(None, max_length=64)
    enabled: bool | None = None
    token: str | None = Field(None, max_length=128)


def _rejected(status: int, reason: str) -> HTTPException:
    """Відмова з причиною в журналі: у рядку запиту видно лише код 409/422."""
    log.warning("Бота не збережено: %s", reason,
                extra={"event": "bot.change.rejected", "status": status, "reason": reason})
    return HTTPException(status, reason)


async def _probe(token: str) -> dict:
    """getMe для токена. Окрема функція — тести підміняють Telegram."""
    from shop.telegram_api import make_bot

    probe = make_bot(token)
    try:
        me = await probe.get_me()
        return {"id": me.id, "username": me.username or "", "first_name": me.first_name or "",
                "is_bot": bool(me.is_bot)}
    finally:
        await probe.session.close()


async def _check_token(token: str) -> dict:
    token = (token or "").strip()
    if not TOKEN_RE.match(token):
        raise _rejected(422, "Це не схоже на токен бота. Скопіюйте його з BotFather повністю.")
    try:
        me = await _probe(token)
    except Exception as exc:
        log.info("Токен бота не пройшов перевірку: %s", type(exc).__name__,
                 extra={"event": "bot.extra.token_rejected"})
        raise _rejected(422, "Telegram не прийняв токен. Перевірте його в BotFather.") from exc
    if not me.get("is_bot", True):
        raise _rejected(422, "Цей токен належить не боту")
    me["token"] = token
    return me


def _short_name(value: str | None) -> str:
    from shop.config import telegram_handle
    value = telegram_handle((value or "").strip(), "miniapp_short_name") or ""
    if value and not SHORT_NAME_RE.match(value):
        raise _rejected(422, "Коротка назва Mini App — 3–30 латинських літер, цифр або _")
    return value


def _money(value) -> str:
    return f"{value or 0:.2f}"


def _view(row: dict, stats: dict) -> dict:
    item = stats.get(row["bot_id"], {})
    profile = bots.BotProfile(bot_id=row["bot_id"], token="", username=row["username"],
                              miniapp_short_name=row["miniapp_short_name"])
    return {
        "id": row["id"], "botId": row["bot_id"], "username": row["username"],
        "title": row["title"], "miniappShortName": row["miniapp_short_name"],
        "enabled": row["enabled"], "lastError": row["last_error"],
        "checkedAt": row["checked_at"].isoformat() if row["checked_at"] else None,
        "createdAt": row["created_at"].isoformat() if row.get("created_at") else None,
        "users": item.get("users", 0), "orders": item.get("orders", 0),
        "revenue": _money(item.get("revenue")),
        "chatLink": f"https://t.me/{profile.name}" if profile.name else "",
        "appLink": profile.app_url() if profile.name else "",
    }


async def _state(repo: Repository) -> dict:
    rows = await repo.list_telegram_bots()
    stats = await repo.telegram_bot_stats()
    main = bots.primary()
    main_stats = stats.get(None, {})
    # Клієнти, яких записали на основного явно (не NULL), — теж основні.
    if main.bot_id in stats:
        extra = stats[main.bot_id]
        main_stats = {key: main_stats.get(key, 0) + extra.get(key, 0) for key in ("users", "orders", "revenue")}
    from shop.links import NAMED_MINIAPP_URL

    return {
        "primary": {
            "botId": main.bot_id, "username": main.name, "configured": bool(main.token),
            "users": main_stats.get("users", 0), "orders": main_stats.get("orders", 0),
            "revenue": _money(main_stats.get("revenue")),
            "chatLink": f"https://t.me/{main.name}" if main.name else "",
            "appLink": NAMED_MINIAPP_URL,
        },
        "bots": [_view(row, stats) for row in rows],
        "mode": "webhook" if settings.serverless else "polling",
        "limit": MAX_BOTS,
    }


async def _connect_webhook(profile: bots.BotProfile) -> str:
    """У serverless процесу polling немає — вебхук нового бота ставимо одразу."""
    if not settings.serverless:
        return ""
    from api.routers.telegram import _setup_one
    from bot.factory import webhook_path
    from shop.config import canonical_public_url
    from shop.services.shop_settings import current

    public_url = canonical_public_url(current().public_url or settings.public_url or "")
    if not public_url or not settings.webhook_secret:
        return "Вебхук не налаштовано: задайте адресу сайту і WEBHOOK_SECRET"
    try:
        await _setup_one(bots.bot_for(profile), public_url + webhook_path(profile.bot_id), public_url)
    except Exception as exc:
        return f"Вебхук не налаштовано: {type(exc).__name__}"
    return ""


@router.get("")
async def list_bots(repo: Repository = Depends(get_repo), who: Principal = Depends(require_sysadmin)):
    return await _state(repo)


@router.post("", status_code=201)
async def add_bot(data: BotIn, repo: Repository = Depends(get_repo),
                  who: Principal = Depends(require_sysadmin)):
    if len(await repo.list_telegram_bots()) >= MAX_BOTS:
        raise _rejected(409, f"Щонайбільше {MAX_BOTS} додаткових ботів")
    short_name = _short_name(data.miniappShortName)
    me = await _check_token(data.token)
    if me["id"] == bots.primary().bot_id:
        raise _rejected(409, "Це основний бот магазину — він уже працює")
    try:
        row = await repo.add_telegram_bot({
            "bot_id": me["id"], "token": encrypt_secret(me["token"]),
            "username": me["username"], "title": (data.title or me["first_name"]).strip()[:128],
            "miniapp_short_name": short_name, "enabled": True,
            "checked_at": datetime.now(timezone.utc),
        })
    except ValueError as exc:
        raise _rejected(409, str(exc)) from exc
    bots.invalidate()
    await bots.refresh(repo, force=True)
    security.record("security.bot.added", actor=who.login, bot=f"@{me['username']}", botId=me["id"])
    warning = ""
    profile = bots.profile_for_id(me["id"])
    if profile is not None:
        warning = await _connect_webhook(profile)
    if warning:
        await repo.update_telegram_bot(row["id"], {"last_error": warning})
    return await _state(repo)


@router.patch("/{record_id}")
async def update_bot(record_id: int, data: BotPatch, repo: Repository = Depends(get_repo),
                     who: Principal = Depends(require_sysadmin)):
    row = await repo.get_telegram_bot(record_id)
    if row is None:
        raise HTTPException(404, "Бота не знайдено")
    fields: dict = {}
    if data.title is not None:
        fields["title"] = data.title.strip()
    if data.miniappShortName is not None:
        fields["miniapp_short_name"] = _short_name(data.miniappShortName)
    if data.token:
        me = await _check_token(data.token)
        if me["id"] != row["bot_id"]:
            raise _rejected(422, "Це токен іншого бота. Новий бот додається окремо.")
        fields.update(token=encrypt_secret(me["token"]), username=me["username"], last_error="",
                      checked_at=datetime.now(timezone.utc))
    if data.enabled is not None:
        fields["enabled"] = data.enabled
        if data.enabled:
            fields["last_error"] = ""
    await repo.update_telegram_bot(record_id, fields)
    bots.invalidate()
    await bots.refresh(repo, force=True)
    security.record("security.bot.changed", actor=who.login, bot=f"@{row['username']}",
                    fields=",".join(sorted(k for k in fields if k != "token")) + (",token" if data.token else ""))
    profile = bots.profile_for_id(row["bot_id"])
    if profile is not None and (data.token or data.enabled):
        warning = await _connect_webhook(profile)
        if warning:
            await repo.update_telegram_bot(record_id, {"last_error": warning})
    return await _state(repo)


@router.post("/{record_id}/check")
async def check_bot(record_id: int, repo: Repository = Depends(get_repo),
                    who: Principal = Depends(require_sysadmin)):
    """Перевіряє, що токен живий, і оновлює юзернейм (його могли змінити в BotFather)."""
    row = await repo.get_telegram_bot(record_id)
    if row is None:
        raise HTTPException(404, "Бота не знайдено")
    from shop.secret_crypto import decrypt_secret

    now = datetime.now(timezone.utc)
    try:
        me = await _probe(decrypt_secret(row["token"]))
        fields = {"username": me["username"], "last_error": "", "checked_at": now}
    except Exception as exc:
        fields = {"last_error": f"Telegram не прийняв токен: {type(exc).__name__}", "checked_at": now}
    await repo.update_telegram_bot(record_id, fields)
    bots.invalidate()
    return await _state(repo)


@router.delete("/{record_id}")
async def delete_bot(record_id: int, repo: Repository = Depends(get_repo),
                     who: Principal = Depends(require_sysadmin)):
    row = await repo.get_telegram_bot(record_id)
    if row is None:
        raise HTTPException(404, "Бота не знайдено")
    profile = bots.profile_for_id(row["bot_id"])
    await repo.delete_telegram_bot(record_id)
    bots.invalidate()
    await bots.refresh(repo, force=True)
    # Вебхук видаленого бота знімаємо, інакше Telegram слатиме нам його апдейти.
    if profile is not None and settings.serverless:
        try:
            await bots.bot_for(profile).delete_webhook(drop_pending_updates=False)
        except Exception:
            log.info("Вебхук видаленого бота не знято", exc_info=True)
    security.record("security.bot.deleted", actor=who.login, bot=f"@{row['username']}", botId=row["bot_id"])
    return await _state(repo)
