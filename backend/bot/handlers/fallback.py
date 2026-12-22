"""Останній обробник кнопок: відповідь на все, що не розібрали інші роутери.

Без відповіді на callback Telegram показує на кнопці годинник, доки не мине
таймаут, і людині здається, що бот завис. Так буває з кнопками під старими
повідомленнями (функцію прибрали чи перейменували), з адмінськими кнопками,
натиснутими не адміном, і з підробленими callback_data. Нічого не робимо,
лише чесно кажемо, що кнопка вже не діє.
"""
from __future__ import annotations

from aiogram import Router
from aiogram.types import CallbackQuery

router = Router()

STALE_BUTTON = "Кнопка застаріла. Відкрийте меню ще раз."


@router.callback_query()
async def stale_button(callback: CallbackQuery) -> None:
    await callback.answer(STALE_BUTTON, show_alert=False)
