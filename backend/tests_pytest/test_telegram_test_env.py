"""Тестове середовище Telegram для staging (TELEGRAM_TEST_ENV)."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from shop import telegram_api
from shop.config import settings

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"


@pytest.fixture
def test_env(monkeypatch):
    monkeypatch.setattr(settings, "telegram_test_env", True)


def test_production_urls_by_default(monkeypatch):
    monkeypatch.setattr(settings, "telegram_test_env", False)
    assert telegram_api.api_base("1:x") == "https://api.telegram.org/bot1:x"
    assert telegram_api.file_base("1:x") == "https://api.telegram.org/file/bot1:x"
    assert telegram_api.aiogram_session() is None
    assert telegram_api.environment() == "production"


def test_test_env_urls(test_env):
    # Формат Bot API: https://api.telegram.org/bot<token>/test/<method>
    assert telegram_api.api_base("1:x") + "/getMe" == "https://api.telegram.org/bot1:x/test/getMe"
    assert telegram_api.file_base("1:x") + "/photos/a.jpg" == "https://api.telegram.org/file/bot1:x/test/photos/a.jpg"
    assert telegram_api.environment() == "test"


@pytest.mark.asyncio
async def test_aiogram_bots_use_test_server(test_env, monkeypatch):
    monkeypatch.setattr(settings, "bot_token", "123456:" + "d" * 35)
    from aiogram.client.telegram import TEST

    from bot.factory import build_bot
    from shop import bots

    for bot in (telegram_api.make_bot("123456:" + "a" * 35), build_bot(), bots._build("123456:" + "b" * 35)):
        try:
            assert bot.session.api is TEST
            assert bot.session.api.api_url(bot.token, "getMe").endswith("/test/getMe")
        finally:
            await bot.session.close()


@pytest.mark.asyncio
async def test_raw_client_and_alerts_use_test_server(test_env, monkeypatch):
    import httpx

    from shop import alerts, telegram

    assert telegram._base("1:x").endswith("/bot1:x/test")

    seen = []

    class Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, **kwargs):
            seen.append(url)
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    monkeypatch.setattr(settings, "bot_token", "123456:" + "c" * 35)
    monkeypatch.setattr(alerts, "target", lambda: {"configured": True, "chatId": -100, "topicId": None})
    result = await alerts.send_to_channel("перевірка")
    assert result["ok"] is True
    assert seen == [f"https://api.telegram.org/bot{settings.bot_token}/test/sendMessage"]


def test_no_hardcoded_bot_api_outside_helper():
    """Адресу Bot API будує лише shop/telegram_api.py, інакше staging напише в робочий Telegram."""
    offenders = []
    for path in BACKEND.rglob("*.py"):
        rel = path.relative_to(BACKEND).as_posix()
        if rel.startswith(("tests_pytest/", "qa/", ".venv", "venv")) or rel in {"shop/telegram_api.py", "tests_bot.py"}:
            continue
        text = path.read_text(encoding="utf-8")
        if "https://api.telegram.org" in text or re.search(r"\bBot\(\s*token\s*=", text):
            offenders.append(rel)
    assert offenders == []


def test_ops_alert_follows_test_env(tmp_path):
    env = tmp_path / ".env"
    env.write_text("BOT_TOKEN=1:x\nADMIN_CHAT_ID=-1\nTELEGRAM_TEST_ENV=true\n")
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "curl").write_text('#!/bin/sh\nfor a; do case "$a" in https://*) echo "$a";; esac; done\n')
    (fake / "curl").chmod(0o755)
    script = f'ENV_FILE={env}; . {ROOT}/deploy/ops-lib.sh; alert "тест" 2>/dev/null'
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                         env={"PATH": f"{fake}:/usr/bin:/bin"}).stdout.strip()
    assert out == "https://api.telegram.org/bot1:x/test/sendMessage"
    env.write_text("BOT_TOKEN=1:x\nADMIN_CHAT_ID=-1\n")
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                         env={"PATH": f"{fake}:/usr/bin:/bin"}).stdout.strip()
    assert out == "https://api.telegram.org/bot1:x/sendMessage"


def test_switch_is_server_only():
    from shop import env_catalog

    assert "telegram_test_env" in env_catalog.LOCKED
    assert env_catalog.GROUP_OF["telegram_test_env"] == "telegram"
    assert "TELEGRAM_TEST_ENV=false" in (ROOT / ".env.example").read_text()
