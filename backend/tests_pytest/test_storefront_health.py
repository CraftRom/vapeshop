"""Здоров'я вітрини: оцінка фактів, журнал JS, збір з бази, сповіщення лише про зміни."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from shop import models as m
from shop.repo.sql import SqlRepository
from shop.services import storefront_health as health

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
HEALTHY = {
    "site_products": 40, "site_out_of_stock": 3, "unready_products": 2,
    "js_errors": {"site": 1, "miniapp": 0}, "orders_24h": 4, "orders_daily_avg": 5,
    "visits_yesterday": 120, "visits_daily_avg": 110,
    "funnel": {"site": {"add_to_cart": 30, "begin_checkout": 12, "purchase": 5},
               "miniapp": {"add_to_cart": 8, "begin_checkout": 4, "purchase": 2}},
}


def statuses(facts):
    return {c["key"]: c["status"] for c in health.evaluate(facts)}


def test_healthy_shop_is_all_ok():
    result = statuses(HEALTHY)
    assert set(result.values()) == {"ok"}
    assert health.overall(health.evaluate(HEALTHY)) == "ok"


@pytest.mark.parametrize("change, key, expected", [
    ({"site_products": 0, "site_out_of_stock": 0, "unready_products": 0}, "catalog", "fail"),
    ({"site_out_of_stock": 25}, "stock", "warn"),
    ({"unready_products": 15}, "cards", "warn"),
    ({"js_errors": {"site": 25, "miniapp": 0}}, "js_site", "warn"),
    ({"js_errors": {"site": 0, "miniapp": 150}}, "js_miniapp", "fail"),
    ({"orders_24h": 0}, "orders", "warn"),
    ({"visits_yesterday": 20}, "traffic", "warn"),
    ({"funnel": {"site": {"add_to_cart": 15, "begin_checkout": 0}}}, "checkout_site", "fail"),
    ({"funnel": {"miniapp": {"add_to_cart": 20, "begin_checkout": 12, "purchase": 0}}}, "checkout_miniapp", "warn"),
])
def test_each_problem_is_caught(change, key, expected):
    result = statuses({**HEALTHY, **change})
    assert result[key] == expected
    assert all(status == "ok" for name, status in result.items() if name != key), result


def test_quiet_small_shop_does_not_raise_alarms():
    # Мало трафіку й замовлень — «нуль» нічого не означає.
    quiet = {**HEALTHY, "orders_24h": 0, "orders_daily_avg": 1, "visits_yesterday": 2, "visits_daily_avg": 8,
             "funnel": {"site": {"add_to_cart": 3}, "miniapp": {}}}
    assert set(statuses(quiet).values()) == {"ok"}


def test_every_problem_explains_what_to_do():
    broken = {"site_products": 0, "js_errors": {"site": 500, "miniapp": 500}, "orders_daily_avg": 9,
              "visits_daily_avg": 100, "funnel": {"site": {"add_to_cart": 50}, "miniapp": {"begin_checkout": 50}}}
    for check in health.evaluate(broken):
        if check["status"] != "ok":
            assert check["hint"], check["key"]


def test_js_errors_counts_last_hour_per_channel(tmp_path):
    def line(minutes, level="error", channel="site"):
        return json.dumps({"time": (NOW - timedelta(minutes=minutes)).isoformat(), "level": level,
                           "channel": channel, "message": "boom"})
    (tmp_path / "storefront.log.1").write_text(line(50) + "\n" + line(90) + "\n")
    (tmp_path / "storefront.log").write_text("\n".join([
        line(5), line(10, channel="miniapp"), line(10, level="info"), line(20, level="warning"),
        line(70), "не JSON \"error\"", line(1, channel="bot"),
    ]) + "\n")
    assert health.js_errors(tmp_path, now=NOW) == {"site": 2, "miniapp": 1}
    assert health.js_errors(tmp_path / "missing", now=NOW) == {"site": 0, "miniapp": 0}


def test_alert_text_reports_changes_only():
    checks = health.evaluate({**HEALTHY, "site_products": 0, "site_out_of_stock": 0})
    first = health.alert_text({}, checks)
    assert "Каталог сайту" in first and "🔴" in first and "Наявність" not in first
    same = {c["key"]: c["status"] for c in checks}
    assert health.alert_text(same, checks) == ""
    recovered = health.alert_text(same, health.evaluate(HEALTHY))
    assert "✅ Каталог сайту: знову в нормі" in recovered
    assert "<script>" not in health.alert_text({}, [{"key": "x", "title": "<script>", "status": "warn", "value": "", "hint": ""}])


@pytest_asyncio.fixture
async def repo():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(m.Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        def product(id, stock=5, **extra):
            values = dict(id=id, sku=f"P{id}", name=f"Товар {id}", name_lower=f"товар {id}", category_id=1,
                          price=Decimal("300"), stock=stock, photo_url=f"/media/p{id}.jpg",
                          description="Опис товару для сайту. " * 8)
            values.update(extra)
            return m.Product(**values)
        session.add_all([
            m.User(id=1, tg_id=11, referral_code="U1"),
            m.Category(id=1, name="Рідини"), m.Category(id=2, name="Приховані", show_on_site=False),
            product(1), product(2, stock=0), product(3, photo_url=None), product(4, category_id=2),
            product(5, is_active=False),
        ])
        for days in (0.5, 2, 3, 4):
            session.add(m.Order(user_id=1, total=Decimal("100"), contact_name="Тест", contact_phone="0671234567",
                                created_at=NOW - timedelta(days=days)))
        today = NOW.date()
        for n in range(30):
            session.add(m.SiteFunnelEvent(day=today - timedelta(days=1), step="visit", visitor=f"v{n}", channel="site"))
        for n in range(12):
            session.add(m.SiteFunnelEvent(day=today, step="add_to_cart", visitor=f"c{n}", channel="miniapp"))
        session.add(m.SiteFunnelEvent(day=today - timedelta(days=5), step="visit", visitor="old", channel="miniapp"))
        await session.commit()
        yield SqlRepository(session)
    await engine.dispose()


@pytest.mark.asyncio
async def test_collect_reads_the_real_tables(repo, tmp_path):
    facts = await health.collect(repo, now=NOW, log_dir=tmp_path)
    assert facts["site_products"] == 2          # 1 і 2; 3 без фото, 4 у прихованій групі, 5 вимкнено
    assert facts["site_out_of_stock"] == 1
    assert facts["unready_products"] == 1       # лише 3: група 4 сайту не показується
    assert facts["orders_24h"] == 1
    assert facts["orders_daily_avg"] == pytest.approx(3 / 7)
    assert facts["visits_yesterday"] == 30
    assert facts["visits_daily_avg"] == pytest.approx(1 / 7)
    assert facts["funnel"]["miniapp"] == {"add_to_cart": 12}
    report = await health.report(repo, now=NOW, log_dir=tmp_path)
    assert {c["key"]: c["status"] for c in report["checks"]}["checkout_miniapp"] == "fail"
    assert report["status"] == "fail"


@pytest.mark.asyncio
async def test_scheduler_alerts_on_change_and_retries_failed_sends(monkeypatch):
    from scheduler import tasks
    from shop import alerts

    sent, results = [], []
    answer = {"ok": True}

    async def fake_send(text):
        sent.append(text)
        return answer

    async def fake_report(_repo):
        return results[-1]

    class FakeRepo:
        async def __aenter__(self): return self
        async def __aexit__(self, *exc): return False

    monkeypatch.setattr(alerts, "send_to_channel", fake_send)
    monkeypatch.setattr(health, "report", fake_report)
    monkeypatch.setattr(tasks, "open_repo", FakeRepo)

    def push(facts):
        checks = health.evaluate(facts)
        results.append({"status": health.overall(checks), "checks": checks})

    state: dict = {}
    push(HEALTHY)
    await tasks.check_storefront_health(state)
    assert sent == [], "старт у нормі — тиша, без «знову в нормі»"
    push({**HEALTHY, "orders_24h": 0})
    await tasks.check_storefront_health(state)
    await tasks.check_storefront_health(state)
    assert len(sent) == 1 and "Замовлення" in sent[0]
    answer = {"ok": False, "reason": "network"}
    push(HEALTHY)
    await tasks.check_storefront_health(state)
    answer = {"ok": True}
    await tasks.check_storefront_health(state)
    assert len(sent) == 3 and "знову в нормі" in sent[2], "невдале сповіщення повторюється"
