"""Налаштування магазину, які редагуються з панелі.

Значення перекривають змінні оточення: те, що не збережено тут, і далі
береться з .env. Тому свіжий деплой працює без жодного запису в базу.
"""
from __future__ import annotations

from dataclasses import fields

import os

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.auth import Principal, authenticate, require_admin, require_staff, require_sysadmin
from shop import env_catalog, env_store
from api.schemas import ShopSettingsIn, ShopSettingsOut
from shop import security_log as security
from shop.repo.base import Repository
from shop.repo.factory import get_repo
from shop.services.shop_settings import current, get_shop_settings, save_shop_settings

router = APIRouter(dependencies=[Depends(require_staff)])

# Що менеджер має право змінювати. Реферальні відсотки впливають на
# нарахування клієнтам, і це робоче питання; реквізити картки, адреса
# сайту й список менеджерів — ні, тож вони лишаються за адміністратором.
OPERATOR_FIELDS = {
    "referral_enabled", "referral_percent",
    "bonus_enabled", "bonus_max_percent",
    "volume_discount_enabled", "volume_discount_min", "volume_discount_percent",
}

# Параметри інфраструктури: розклад бекапів, ретенція, темп розсилки.
# Менеджеру вони не потрібні, а помилка в них дорога — окрема перевірка
# нижче тримає їх за адміністратором навіть якщо перелік вище розростеться.
# Розділи, закриті для всіх, крім системного адміністратора:
# Telegram-група, Бот і Mini App, Розсилки, Тихі години, Бекапи.
INFRA_FIELDS = {
    # Telegram-група
    "admin_chat_id", "admin_ids", "admin_topic_id", "chat_topic_id", "error_topic_id",
    # Бот і Mini App
    "bot_username", "miniapp_short_name", "public_url",
    # Розсилки
    "timezone", "broadcast_rate_per_second", "broadcast_chunk",
    # Тихі години
    "quiet_hours_enabled", "quiet_hours_start", "quiet_hours_end",
    # Бекапи
    "backup_enabled", "backup_hour", "backup_retention_days",
    # Безпека. Час життя токена — не косметика: подовживши його, можна
    # зробити викрадену сесію дійсною на місяць. Це рішення власника
    # системи, а не того, хто веде каталог.
    "jwt_ttl_hours",
    # SalesDrive: ключі дають писати в CRM від імені магазину, а токен
    # вебхука — міняти статуси й накладні замовлень. Це рівень власника
    # системи, а не адміністратора магазину.
    "salesdrive_enabled", "salesdrive_domain", "salesdrive_form_key", "salesdrive_telegram_form_id",
    "salesdrive_api_key", "salesdrive_webhook_token",
    # Адреса сайту й клієнт Google визначають, кому довіряти вхід і cookie.
    "site_url", "google_client_id", "google_site_verification",
}


def _out(shop) -> ShopSettingsOut:
    """Налаштування у вигляді, придатному для панелі.

    Складаємо вручну, а не віддаємо dataclass: серед полів є ключ Нової
    пошти, якого у відповіді бути не повинно, і похідна від нього ознака
    «підключено», якої немає серед збережених полів.
    """
    stored = {f.name: getattr(shop, f.name) for f in fields(shop)}
    for flag in ("novaposhta_connected", "salesdrive_form_connected",
                 "salesdrive_api_connected", "salesdrive_webhook_connected"):
        stored[flag] = getattr(shop, flag)
    from shop.links import site_bot_options
    stored["site_bot_options"] = site_bot_options()
    return ShopSettingsOut(**{
        key: value for key, value in stored.items()
        if key in ShopSettingsOut.model_fields
    })


@router.get("", response_model=ShopSettingsOut)
async def read_settings(repo: Repository = Depends(get_repo)):
    from shop import bots
    await bots.refresh(repo)
    return _out(await get_shop_settings(repo))


@router.get("/environment")
async def environment(who: Principal = Depends(require_admin)):
    """Стан змінних оточення: задані чи ні. Значень не розкриваємо.

    Лише для адміністратора: перелік того, що налаштовано на сервері, —
    підказка для того, хто шукає діру в захисті.
    """
    from shop.config import settings as env

    # Передаємо чинні налаштування: адреса сайту й імʼя бота можуть бути
    # задані в панелі, а не в оточенні
    return {"items": env.environment_report(current())}


@router.put("", response_model=ShopSettingsOut)
async def write_settings(
    data: ShopSettingsIn,
    who: Principal = Depends(require_staff),
    repo: Repository = Depends(get_repo),
):
    # exclude_unset — часткове збереження не затирає полів, яких немає у запиті
    payload = data.model_dump(exclude_unset=True)

    # Інфраструктура — лише системному адміністраторові. Ні адміністратор
    # магазину, ні менеджер сюди не дістають: помилка в токені бота чи в
    # розкладі бекапів кладе не свій відділ роботи, а весь магазин.
    if not who.is_sysadmin:
        infra = sorted(set(payload) & INFRA_FIELDS)
        if infra:
            security.record("security.access.denied", actor=who.login,
                            role=who.role.value,
                            reason="інфраструктурні налаштування: "
                                   + ", ".join(infra))
            raise HTTPException(
                403,
                "Ці налаштування змінює лише системний адміністратор: "
                + ", ".join(infra),
            )

    if not who.is_admin:
        forbidden = sorted(set(payload) - (OPERATOR_FIELDS - INFRA_FIELDS))
        if forbidden:
            raise HTTPException(
                403,
                "Менеджер може змінювати лише бонуси, реферальну програму та знижку від суми. "
                f"Поза доступом: {', '.join(forbidden)}",
            )

    if payload.get("site_bot_id"):
        # Лише основний (0) або підключений і увімкнений додатковий бот:
        # інакше сайт тихо вів би на основного, а панель показувала б інше.
        from shop import bots
        from shop.links import site_bot_options
        await bots.refresh(repo)
        if payload["site_bot_id"] not in {o["id"] for o in site_bot_options()}:
            raise HTTPException(422, "Такого увімкненого бота немає серед підключених")

    saved = await save_shop_settings(repo, payload)
    # Самі назви полів, без значень: серед налаштувань є токен бота й
    # ідентифікатори чатів, і журнал не має ставати місцем їх витоку.
    security.record("security.settings.changed", actor=who.login,
                    role=who.role.value, reason=", ".join(sorted(payload)))
    return _out(saved)


# ------------------------------------------------------------------ ENV
# Повне керування змінними оточення. Рівень захисту вищий за решту
# налаштувань, бо тут ключ бота, пароль входу й ключ підпису сесій:
#   • лише системний адміністратор;
#   • кожна зміна підтверджується його паролем (вкрадена сесія ≠ доступ);
#     після кількох помилок поспіль підтвердження блокується;
#   • секрети не повертаються ніколи — лише «задано / не задано»;
#     згенеровані сервером ключі не проходять через браузер;
#   • кожне значення перевіряється окремо й разом з рештою конфігу;
#   • ревізія файла: дві вкладки не перезапишуть зміни одна одної;
#   • попередня версія зберігається — зміну можна відкотити;
#   • журнал безпеки отримує лише назви ключів.


class EnvConfirm(BaseModel):
    password: str = Field(min_length=1, max_length=256)


class EnvWrite(EnvConfirm):
    revision: str = Field(max_length=64)
    # field → нове значення; null — прибрати зміну з панелі (повернути .env)
    set: dict[str, str | int | float | bool | None] = Field(default_factory=dict)
    generate: list[str] = Field(default_factory=list, max_length=10)


class BotCheck(BaseModel):
    # Порожньо — перевірити токен, який діє зараз (з панелі або .env)
    token: str = Field(default="", max_length=128)


class EnvRollback(EnvConfirm):
    revision: str = Field(max_length=64)


async def _env_state(repo: Repository) -> dict:
    from shop.config import Settings, settings as running

    # Поля, збережені на сторінці «Налаштування» (у базі), перекривають ENV:
    # зміна такої змінної тут нічого б не змінила, і панель має це сказати.
    try:
        stored = {key for key, value in (await repo.get_settings_map() or {}).items()
                  if str(value or "").strip()}
    except Exception:
        stored = set()
    values, revision = env_store.read()
    loaded = env_store.loaded()
    pending = {k for k in set(values) | set(loaded) if values.get(k) != loaded.get(k)}
    items = []
    for item in env_catalog.describe(Settings):
        name = item["field"]
        extra = item.get("extra", False)
        if extra:
            # Діє те, що процес отримав на старті (панель уже в os.environ).
            current = os.environ.get(item["key"])
            default = None
        else:
            field = Settings.model_fields[name]
            current = getattr(running, name, None)
            default = field.default
        original = env_store.baseline(name)
        if name in values:
            source = "panel"
        elif original is not None or (not extra and name not in env_store.exported() and current != default):
            source = "env"
        else:
            source = "default"
        # Що діятиме після перезапуску: значення панелі; якщо його щойно
        # прибрали — значення з .env (або за замовчуванням); інакше чинне.
        if name in values:
            effective = values[name]
        elif name in loaded:
            effective = original if original is not None else default
        else:
            effective = current
        if item["secret"]:
            item["set"] = bool(str(effective or "").strip())
            item["value"] = None
        else:
            if extra and env_catalog.EXTRA[name]["type"] == "flag01":
                fallback = "1" if name == "alerts" else "0"
                item["value"] = str(effective if effective not in (None, "") else fallback).strip() == "1"
            else:
                item["value"] = "" if effective is None else (
                    effective if isinstance(effective, (bool, int, float)) else str(effective))
            item["set"] = item["value"] not in ("", None)
        item["source"] = source
        item["pending"] = name in pending
        item["shadowed"] = name in stored
        items.append(item)
    return {
        "groups": env_catalog.GROUPS,
        "items": items,
        "revision": revision,
        "pending": sorted(k.upper() for k in pending),
        "supervised": env_store.supervised(),
        "disabled": env_store.disabled(),
        "can_rollback": bool(env_store.snapshots()),
        "history": env_store.journal(15),
    }


async def _confirm(password: str, who: Principal, repo: Repository, action: str) -> None:
    """Повторне підтвердження паролем саме цього системного адміністратора."""
    from shop.services import login_guard

    guard = "env-confirm:" + who.login
    left = login_guard.locked_for(guard)
    if left:
        raise HTTPException(429, f"Забагато невдалих підтверджень. Спробуйте через {left // 60 + 1} хв")
    confirmed = await authenticate(repo, who.login, password)
    if (confirmed is None or not confirmed.is_sysadmin
            or confirmed.login != who.login or confirmed.operator_id != who.operator_id):
        login_guard.note_failure(guard)
        security.record("security.env.reauth_failed", actor=who.login,
                        role=who.role.value, reason=action)
        raise HTTPException(403, "Пароль не підходить. Зміни не збережено")
    login_guard.note_success(guard)


@router.get("/env")
async def read_env(who: Principal = Depends(require_sysadmin), repo: Repository = Depends(get_repo)):
    return await _env_state(repo)


@router.put("/env")
async def write_env(
    data: EnvWrite,
    who: Principal = Depends(require_sysadmin),
    repo: Repository = Depends(get_repo),
):
    from shop.config import Settings

    if env_store.disabled():
        raise HTTPException(409, "Зміни з панелі вимкнено на сервері (ENV_OVERRIDES_DISABLED)")
    fields = env_catalog.fields_of(Settings)
    unknown = sorted({*data.set, *data.generate} - set(fields))
    if unknown:
        raise HTTPException(422, "Невідомі змінні: " + ", ".join(k.upper() for k in unknown)[:300])
    if not data.set and not data.generate:
        raise HTTPException(422, "Немає змін")
    for name in data.generate:
        if name not in env_catalog.GENERATE:
            raise HTTPException(422, f"{name.upper()} не генерується автоматично")
        if name in data.set:
            raise HTTPException(422, f"{name.upper()}: або введене значення, або генерація")

    # Пароль перевіряємо до валідації значень: без нього відповідь не має
    # підказувати, які значення пройшли б перевірку.
    await _confirm(data.password, who, repo, "зміна ENV")

    changes: dict[str, str | None] = {}
    try:
        for name, value in data.set.items():
            if name in env_catalog.LOCKED:
                raise env_catalog.EnvValueError(name, "змінюється лише на сервері")
            changes[name] = None if value is None else env_catalog.normalize(name, value, fields.get(name))
        for name in data.generate:
            changes[name] = env_catalog.generate(name)
        values, _ = env_store.read()
        merged = {**values, **{k: v for k, v in changes.items() if v is not None}}
        for key, value in changes.items():
            if value is None:
                merged.pop(key, None)
        env_catalog.check_whole(Settings, merged)
    except env_catalog.EnvValueError as exc:
        raise HTTPException(422, str(exc)) from None

    try:
        env_store.write(changes, revision=data.revision, actor=who.login)
    except env_store.EnvConflict:
        raise HTTPException(409, "Змінні вже змінив хтось інший. Оновіть сторінку й повторіть") from None
    except OSError:
        raise HTTPException(503, "Немає доступу на запис до каталогу ENV. Запустіть deploy.sh — "
                                 "крок data-init створить його з правильними правами") from None
    security.record("security.env.changed", actor=who.login, role=who.role.value,
                    reason=", ".join(sorted(k.upper() for k in changes)))
    return await _env_state(repo)


@router.post("/env/check-bot")
async def check_bot(data: BotCheck, who: Principal = Depends(require_sysadmin)):
    """Чи приймає Telegram токен, і як звати бота. Нічого не зберігає."""
    from shop.config import settings as running
    from shop.services import bot_check

    if not bot_check.allowed(who.login):
        raise HTTPException(429, "Забагато перевірок. Спробуйте за хвилину")
    token = data.token.strip()
    if not token:
        values, _ = env_store.read()
        token = values.get("bot_token") or running.bot_token or ""
    try:
        result = await bot_check.check(token)
    except bot_check.BotCheckError as exc:
        raise HTTPException(422, str(exc)) from None
    security.record("security.env.bot_checked", actor=who.login, role=who.role.value,
                    reason="@" + result["username"])
    return result


@router.post("/env/rollback")
async def rollback_env(
    data: EnvRollback,
    who: Principal = Depends(require_sysadmin),
    repo: Repository = Depends(get_repo),
):
    from shop.config import Settings

    await _confirm(data.password, who, repo, "відкат ENV")
    try:
        _, _, keys = env_store.rollback(revision=data.revision, actor=who.login)
    except env_store.EnvConflict:
        raise HTTPException(409, "Змінні вже змінив хтось інший. Оновіть сторінку") from None
    except FileNotFoundError:
        raise HTTPException(404, "Немає попередньої версії для відкату") from None
    # Перевіряємо відкат так само, як запис: стара версія могла стати
    # несумісною, і краще знати це до перезапуску.
    try:
        env_catalog.check_whole(Settings, env_store.read()[0])
        problem = ""
    except env_catalog.EnvValueError as exc:
        problem = str(exc)
    security.record("security.env.rolled_back", actor=who.login, role=who.role.value,
                    reason=", ".join(k.upper() for k in keys))
    return {**(await _env_state(repo)), "warning": problem}


@router.post("/env/apply")
async def apply_env(
    data: EnvConfirm,
    who: Principal = Depends(require_sysadmin),
    repo: Repository = Depends(get_repo),
):
    """Перезапуск бекенду, щоб прочитати нові значення.

    Docker-сокета в API немає й не буде. Процеси самі стежать за запитом
    (shop/worker_health.py) і мʼяко завершуються; restart: always піднімає їх
    уже з новими значеннями. API завершується останнім — після відповіді.
    """
    from shop.config import Settings

    await _confirm(data.password, who, repo, "перезапуск для ENV")
    try:
        env_catalog.check_whole(Settings, env_store.read()[0])
    except env_catalog.EnvValueError as exc:
        # Без запису в журнал «Застосувати» мовчки нічого не робило, і з
        # журналу не було видно чому: значення збережене, а не діє.
        security.record("security.env.apply_refused", actor=who.login, role=who.role.value,
                        reason="config_invalid")
        raise HTTPException(422, f"Перезапуск скасовано, конфіг не пройде старт: {exc}") from None
    if not env_store.supervised():
        security.record("security.env.apply_refused", actor=who.login, role=who.role.value,
                        reason="not_supervised")
        return {"restarting": False,
                "message": "Автоматичний перезапуск доступний лише в Docker-розгортанні. "
                           "Виконайте на сервері: cd deploy && docker compose -f docker-compose.prod.yml restart api bot scheduler maintenance"}
    env_store.request_restart(who.login)
    security.record("security.env.restart", actor=who.login, role=who.role.value)
    env_store.restart_self(delay=2.0)
    return {"restarting": True,
            "message": "Сервіси перезапускаються. Панель знову відповість за 10–30 секунд"}
