"""Запрошення до відгуку: коли, кому й скільки разів пише бот і що відкриває посилання."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from shop import models as m
from shop.repo.sql import SqlRepository
from shop.services import review_invites
from shop.services.shop_settings import get_shop_settings, save_shop_settings
from tests_pytest.test_storefront_growth import ORIGIN, env, order  # noqa: F401 — фікстура env

NOON = datetime.now(ZoneInfo('Europe/Kyiv')).replace(hour=12, minute=0, second=0, microsecond=0).astimezone(timezone.utc)


def done(id, user_id, days, **extra):
    row = order(id, user_id, [1, 2], days=days + 2, **extra)
    row.completed_at = NOON - timedelta(days=days)
    return row


async def prepare(env, *orders, enabled=True):
    for row in await env.session.scalars(select(m.Order)):
        row.completed_at = row.business_state_at = None
    env.session.add_all(orders)
    await env.session.commit()
    repo = SqlRepository(env.session)
    await save_shop_settings(repo, {'review_invites_enabled': enabled, 'site_url': ORIGIN})
    sent = []

    async def send(tg_id, text, url, bot_id):
        sent.append((tg_id, text, url))
        return True
    return repo, sent, send


@pytest.mark.asyncio
async def test_disabled_until_the_owner_turns_it_on(env):
    repo, sent, send = await prepare(env, done(100, 3, 4), enabled=False)
    assert (await get_shop_settings(repo)).review_invites_enabled is False
    assert (await review_invites.send_due(repo, send=send, now=NOON))['orders'] == 0 and not sent


@pytest.mark.asyncio
async def test_one_message_per_order_and_per_customer_in_shop_hours(env):
    repo, sent, send = await prepare(
        env, done(100, 3, 4), done(101, 3, 5), done(102, 3, 1), done(103, 3, 30),
        done(104, 3, 6, status=m.OrderStatus.CANCELLED), done(105, 1, 6))
    night = NOON + timedelta(hours=10)
    assert (await review_invites.send_due(repo, send=send, now=night))['orders'] == 0
    assert await review_invites.send_due(repo, send=send, now=NOON) == {'orders': 3, 'sent': 1}
    # Найдавніше з доречних; друге замовлення того самого покупця й покупець без Telegram — без повідомлень.
    assert [(tg, '№101' in text) for tg, text, _ in sent] == [(33, True)]
    assert (await review_invites.send_due(repo, send=send, now=NOON + timedelta(hours=1)))['orders'] == 0
    # Замовлення 102 дозріло, але того ж покупця ще не турбуємо.
    await review_invites.send_due(repo, send=send, now=NOON + timedelta(days=3))
    assert len(sent) == 1


@pytest.mark.asyncio
async def test_crm_return_or_unfinished_order_is_not_invited(env):
    returned, working = done(100, 3, 5, state='refusal'), done(101, 3, 5)
    returned.business_state_at = returned.completed_at
    # CRM ще не підтвердила продаж: business_state_at — перша синхронізація, completed_at порожній.
    working.business_state_at, working.completed_at = working.completed_at, None
    repo, sent, send = await prepare(env, returned, working)
    assert (await review_invites.send_due(repo, send=send, now=NOON))['orders'] == 0 and not sent
    working.business_state, working.business_state_at = 'sale', NOON - timedelta(days=4)
    await env.session.commit()
    assert (await review_invites.send_due(repo, send=send, now=NOON))['sent'] == 1 and '№101' in sent[0][1]


@pytest.mark.asyncio
async def test_failed_delivery_is_not_repeated(env):
    repo, _, _ = await prepare(env, done(100, 3, 4))

    async def broken(*_):
        raise RuntimeError('network')
    assert await review_invites.send_due(repo, send=broken, now=NOON) == {'orders': 1, 'sent': 0}
    assert (await review_invites.send_due(repo, send=broken, now=NOON))['orders'] == 0
    assert (await env.session.scalar(select(m.ReviewInvite))).delivered is False


@pytest.mark.asyncio
async def test_link_rates_only_its_own_order_without_sign_in(env):
    repo, sent, send = await prepare(env, done(100, 3, 4))
    await review_invites.send_due(repo, send=send, now=NOON)
    url = sent[0][2]
    assert url.startswith(ORIGIN + '/review#')
    token = url.split('#')[1]
    invite = await env.session.scalar(select(m.ReviewInvite))
    assert token not in invite.token_hash and invite.delivered
    invite.created_at = datetime.now(timezone.utc)
    await env.session.commit()

    path = '/api/web/review-invites'
    assert (await env.post(path, json={'token': token})).status_code == 403, 'CSRF'
    assert (await env.post(path + '/reviews', json={})).status_code == 403, 'CSRF до розбору тіла'
    headers = {'Origin': ORIGIN, 'X-CSRF-Token': (await env.get('/api/web/session')).json()['csrf']}
    opened = await env.post(path, json={'token': token}, headers=headers)
    assert {(i['order_id'], i['product_id']) for i in opened.json()['items']} == {(100, 1), (100, 2)}
    assert (await env.post(path, json={'token': 'x' * 32}, headers=headers)).status_code == 404

    review = {'token': token, 'order_id': 100, 'product_id': 1, 'rating': 5, 'text': ''}
    foreign = await env.post(path + '/reviews', json={**review, 'order_id': 10}, headers=headers)
    assert foreign.status_code == 404
    saved = await env.post(path + '/reviews', json=review, headers=headers)
    assert saved.status_code == 201 and saved.json()['status'] == 'pending'
    assert (await env.post(path + '/reviews', json=review, headers=headers)).status_code == 409
    left = await env.post(path, json={'token': token}, headers=headers)
    assert [i['product_id'] for i in left.json()['items']] == [2]

    invite.created_at = datetime.now(timezone.utc) - review_invites.LINK_LIFETIME - timedelta(days=1)
    await env.session.commit()
    assert (await env.post(path, json={'token': token}, headers=headers)).status_code == 404


@pytest.mark.asyncio
async def test_review_page_is_served_but_not_indexed(env):
    from shop.services import seo
    repo = SqlRepository(env.session)
    assert (await seo.resolve(repo, '/review'))[0] is True
    assert 'noindex' in await seo.head_for(repo, '/review')


@pytest.mark.asyncio
async def test_deleting_an_order_removes_its_invite(env):
    repo, _, send = await prepare(env, done(100, 3, 4), done(101, 3, 5))
    await review_invites.send_due(repo, send=send, now=NOON)
    await repo.delete_order(100)
    assert list(await env.session.scalars(select(m.ReviewInvite.order_id))) == [101]
    await repo.delete_all_orders()
    assert not list(await env.session.scalars(select(m.ReviewInvite.order_id)))
