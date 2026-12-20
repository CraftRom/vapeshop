"""Сховище зображень із командного рядка сервера.

    docker compose exec api python -m maintenance.media diagnose
    docker compose exec api python -m maintenance.media reorganize [--telegram]

reorganize стискає без видимих втрат і розкладає по папках усі старі файли
з кореня /data/media, переписуючи посилання в базі (те саме, що кнопка
«Стиснути й розсортувати» у сховищі панелі). --telegram додатково
переносить у «Товари» фото, що були лише в Telegram.
"""
from __future__ import annotations

import argparse
import asyncio
import json


async def _run(command: str, telegram: bool) -> int:
    from shop.repo.factory import open_repo
    from shop.services import media_library, seo
    async with open_repo() as repo:
        if command == "diagnose":
            print(json.dumps(await media_library.diagnose(repo.s), ensure_ascii=False, indent=2))
            return 0
        bot = None
        if telegram:
            from shop import bots
            bot = await bots.staff()
        total = {"moved": 0, "imported": 0, "before": 0, "after": 0}
        while True:
            step = await media_library.reorganize(repo.s, limit=25, bot=bot)
            for key in total:
                total[key] += step[key]
            print(f"розсортовано {total['moved']}, з Telegram {total['imported']}, лишилось {step['remaining']}",
                  flush=True)
            if step["done"]:
                break
        seo.invalidate()
        saved = total["before"] - total["after"]
        print(f"готово: {total['before'] / 1e6:.1f} МБ → {total['after'] / 1e6:.1f} МБ (−{saved / 1e6:.1f} МБ)")
        if step["broken"]:
            print("пошкоджені (не змінено):", ", ".join(step["broken"]))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m maintenance.media")
    parser.add_argument("command", choices=("diagnose", "reorganize"))
    parser.add_argument("--telegram", action="store_true", help="перенести фото товарів, що є лише в Telegram")
    args = parser.parse_args()
    from shop.logging_setup import setup
    setup("maintenance")
    return asyncio.run(_run(args.command, args.telegram))


if __name__ == "__main__":
    raise SystemExit(main())
