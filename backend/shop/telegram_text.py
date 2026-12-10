"""Bounded Telegram HTML generated from escaped values, without lost text.

Count UTF-16 units conservatively, including markup. Split only between
complete tags/entities/code points and close/reopen formatting on every page.
This accepts application-generated HTML, never raw customer HTML.
"""
from __future__ import annotations

import asyncio
import logging
import re

log = logging.getLogger("shop.telegram_text")

MESSAGE_LIMIT = 3500
CAPTION_LIMIT = 1000
_TOKENS = re.compile(r"<[^>]+>|&(?:#\d+|#x[\da-fA-F]+|[a-zA-Z]+);|.", re.S)


def units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def split_html(text: str, limit: int = MESSAGE_LIMIT) -> list[str]:
    if limit < 64:
        raise ValueError("HTML chunk budget is too small")
    chunks, parts, stack = [], [], []
    size = 0
    closing = ""
    for token in _TOKENS.findall(text):
        next_stack = list(stack)
        if token.startswith("</"):
            tag = token[2:-1].strip()
            if not next_stack or next_stack[-1][0] != tag:
                raise ValueError("Unbalanced application HTML")
            next_stack.pop()
        elif token.startswith("<"):
            tag = token[1:-1].split()[0]
            next_stack.append((tag, token))
        next_closing = "".join(f"</{tag}>" for tag, _ in reversed(next_stack))
        if size + units(token) + units(next_closing) > limit:
            if not parts or size + units(closing) > limit:
                raise ValueError("HTML token exceeds the chunk budget")
            chunks.append("".join(parts) + closing)
            parts = [opening for _, opening in stack]
            size = sum(units(part) for part in parts)
            if size + units(token) + units(next_closing) > limit:
                raise ValueError("HTML token exceeds the chunk budget")
        parts.append(token)
        size += units(token)
        stack, closing = next_stack, next_closing
    if stack:
        raise ValueError("Unclosed application HTML")
    if parts:
        chunks.append("".join(parts))
    return chunks


async def answer_html(message, text: str, *, reply_markup=None, **kwargs):
    chunks = split_html(text)
    result = None
    for index, chunk in enumerate(chunks):
        result = await message.answer(
            chunk, reply_markup=reply_markup if index == len(chunks) - 1 else None,
            **kwargs,
        )
    return result


SEND_ATTEMPTS = 3
RETRY_AFTER_CAP = 5.0


def _not_sent(exc) -> bool:
    """Повідомлення гарантовано не пішло: зʼєднання з Telegram не встановилось.

    Тайм-аут посеред запиту сюди не входить: Telegram міг уже доставити
    повідомлення, і повтор дав би клієнту дубль.
    """
    # За назвою класу, а не імпортом aiogram: модуль працює й там, де
    # aiogram підмінено (тести) чи ще не завантажено.
    text = str(exc)
    return type(exc).__name__ == "TelegramNetworkError" and (
        "Cannot connect to host" in text or "ClientConnectorError" in text)


async def send_retrying(send, *args, **kwargs):
    """Виклик bot.send_* з повтором там, де він безпечний.

    Обрив до встановлення зʼєднання і «зачекайте N секунд» від Telegram
    траплялися кілька разів на день, і відповідь менеджера просто губилась.
    """
    for attempt in range(1, SEND_ATTEMPTS + 1):
        try:
            return await send(*args, **kwargs)
        except Exception as exc:
            retry_after = getattr(exc, "retry_after", None)
            if type(exc).__name__ == "TelegramRetryAfter" and isinstance(retry_after, (int, float)):
                if attempt == SEND_ATTEMPTS or retry_after > RETRY_AFTER_CAP:
                    raise
                delay = float(retry_after)
            elif attempt < SEND_ATTEMPTS and _not_sent(exc):
                delay = 0.5 * attempt
            else:
                raise
        log.info("telegram.send_retry attempt=%s delay=%.1fs", attempt, delay)
        await asyncio.sleep(delay)


async def send_html(bot, chat_id, text: str, *, reply_markup=None, **kwargs):
    chunks = split_html(text)
    result = None
    for index, chunk in enumerate(chunks):
        result = await send_retrying(
            bot.send_message,
            chat_id, chunk, reply_markup=reply_markup if index == len(chunks) - 1 else None,
            **kwargs,
        )
    return result
