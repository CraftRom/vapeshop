"""Додаткові робочі боти: реєстр і прив'язка клієнтів."""
from __future__ import annotations

from shop.repo.sql._common import *  # noqa: F401,F403

_BOT_FIELDS = ("username", "title", "miniapp_short_name", "enabled", "last_error", "checked_at", "token")


def _bot_row(row) -> dict:
    return {
        "id": row.id, "bot_id": int(row.bot_id), "token": row.token,
        "username": row.username or "", "title": row.title or "",
        "miniapp_short_name": row.miniapp_short_name or "",
        "enabled": bool(row.enabled), "last_error": row.last_error or "",
        "checked_at": row.checked_at, "created_at": row.created_at,
    }


class BotsMixin:
    async def list_telegram_bots(self) -> list[dict]:
        rows = await self.s.scalars(select(m.TelegramBot).order_by(m.TelegramBot.id))
        return [_bot_row(row) for row in rows]

    async def get_telegram_bot(self, record_id: int) -> dict | None:
        row = await self.s.get(m.TelegramBot, record_id)
        return _bot_row(row) if row else None

    async def add_telegram_bot(self, data: dict) -> dict:
        row = m.TelegramBot(bot_id=int(data["bot_id"]), token=data["token"],
                            **{k: data[k] for k in _BOT_FIELDS if k in data and k != "token"})
        self.s.add(row)
        try:
            await self.s.flush()
        except IntegrityError as exc:
            await self.s.rollback()
            raise ValueError("Цей бот уже доданий") from exc
        await self._commit()
        await self.s.refresh(row)
        return _bot_row(row)

    async def update_telegram_bot(self, record_id: int, fields: dict) -> dict | None:
        row = await self.s.get(m.TelegramBot, record_id)
        if row is None:
            return None
        for key in _BOT_FIELDS:
            if key in fields:
                setattr(row, key, fields[key])
        await self._commit()
        await self.s.refresh(row)
        return _bot_row(row)

    async def delete_telegram_bot(self, record_id: int) -> bool:
        row = await self.s.get(m.TelegramBot, record_id)
        if row is None:
            return False
        # Клієнти видаленого бота повертаються до основного: інакше
        # сповіщення шукали б бота, якого вже немає. Замовлення зберігають
        # bot_id — це історія, за нею рахується статистика.
        await self.s.execute(update(m.User).where(m.User.bot_id == row.bot_id).values(bot_id=None))
        await self.s.delete(row)
        await self._commit()
        return True

    async def set_user_bot(self, tg_id: int, bot_id: int | None) -> bool:
        """Запам'ятовує, через якого бота людина звертається.

        Пише лише при зміні — як і set_bot_reachable, щоб кожне
        повідомлення не перетворювалось на UPDATE.
        """
        # NOT (NULL = x) у SQL — NULL, а не TRUE, тож «змінилось» пишемо явно.
        changed = (m.User.bot_id.is_not(None) if bot_id is None
                   else or_(m.User.bot_id.is_(None), m.User.bot_id != bot_id))
        result = await self.s.execute(
            update(m.User).where(m.User.tg_id == tg_id, changed).values(bot_id=bot_id)
        )
        if not result.rowcount:
            return False
        await self._commit()
        return True

    async def user_bot_ids(self, user_ids: list[int]) -> dict[int, int]:
        """Боти клієнтів (лише ті, хто не на основному). Для розсилок."""
        if not user_ids:
            return {}
        rows = await self.s.execute(
            select(m.User.id, m.User.bot_id).where(m.User.id.in_(user_ids), m.User.bot_id.is_not(None)))
        return {int(uid): int(bot_id) for uid, bot_id in rows}

    async def telegram_bot_stats(self) -> dict[int | None, dict]:
        """Клієнти й замовлення за ботами. Ключ None — основний бот."""
        stats: dict[int | None, dict] = {}
        users = await self.s.execute(select(m.User.bot_id, func.count(m.User.id)).group_by(m.User.bot_id))
        for bot_id, count in users:
            stats.setdefault(bot_id, {"users": 0, "orders": 0, "revenue": Decimal(0)})["users"] = int(count)
        orders = await self.s.execute(
            select(
                m.Order.bot_id, func.count(m.Order.id),
                func.coalesce(func.sum(case(
                    (m.Order.status != OrderStatus.CANCELLED, m.Order.total), else_=0)), 0),
            ).group_by(m.Order.bot_id)
        )
        for bot_id, count, revenue in orders:
            item = stats.setdefault(bot_id, {"users": 0, "orders": 0, "revenue": Decimal(0)})
            item["orders"] = int(count)
            item["revenue"] = Decimal(str(revenue or 0))
        return stats
