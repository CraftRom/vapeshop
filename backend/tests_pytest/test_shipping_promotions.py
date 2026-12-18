"""One campaign for the website, Mini App, Telegram, waybill and CRM."""
from datetime import datetime, timedelta, timezone

import pytest
from api.routers import broadcasts, promos, shop
from shop.repo.sql import SqlRepository
from shop.services import shipping_promotions as shipping, waybill, salesdrive
from shop.services.shop_settings import get_shop_settings
from test_website import address, csrf, env, staff  # noqa: F401


def terms(**changes):
    day = shipping.today().isoformat()
    return {"title": "Весна & літо", "min_qty": 3, "starts_on": day, "ends_on": day, **changes}


@pytest.mark.asyncio
async def test_checkout_and_payer(env, staff):
    app = env._transport.app
    app.include_router(promos.router, prefix='/api/promos')
    url = '/api/promos/shipping'
    assert (await env.post(url, json=terms())).status_code in (401, 403)
    assert (await env.post(url, headers=staff, json=terms(category_ids=[999]))).status_code == 422
    res = await env.post(url, headers=staff, json=terms(category_ids=[1], min_amount=1500))
    assert res.status_code == 201, res.text
    offer = res.json()
    assert offer['status'] == 'active'
    cart = {'items': [{'product_id': 1, 'qty': 2}]}
    checked = (await env.post('/api/web/cart/check', json=cart)).json()['shipping_offers'][0]
    assert checked['missing_qty'] == 1 and checked['missing_amount'] == '300.00'
    assert not checked['earned']
    headers = await csrf(env)
    cart['items'].append({'product_id': 2, 'qty': 1})
    quote = (await env.post('/api/web/checkout/quote', json=cart, headers=headers)).json()
    assert quote['shipping_offers'][0]['earned']
    assert quote['total'] == '1600.00'
    post = address(quote_token=quote['quote_token'])
    toggle = f"{url}/{offer['id']}?enabled="
    assert (await env.put(toggle+'false', headers=staff)).status_code == 200
    assert (await env.post('/api/web/checkout', json=post, headers=headers)).status_code == 409
    await env.put(toggle+'true', headers=staff)
    placed = await env.post('/api/web/checkout', json=post, headers=headers)
    assert placed.status_code == 200, placed.text
    assert placed.json()['shipping_promotion'].endswith(offer['title'])
    await env.put(toggle+'false', headers=staff)
    repo = SqlRepository(env.session)
    order = await repo.get_order(placed.json()['order_id'])
    assert order.shipping_promotion == placed.json()['shipping_promotion']
    assert salesdrive._novaposhta_block(order)['payer'] == 'Sender'
    doc = waybill.document_properties(order, await get_shop_settings(repo),
                                      waybill.Sender('s', 'c', '1', 'city', 'wh'), 'p', 'contact')
    assert doc['PayerType'] == 'Sender'
    assert doc['BackwardDeliveryData'][0]['PayerType'] == 'Recipient'
    replay = (await env.post('/api/web/checkout', json=post, headers=headers)).json()
    assert replay['shipping_promotion'] == order.shipping_promotion


@pytest.mark.asyncio
async def test_category_scope_and_broadcast(env, staff, monkeypatch):
    app = env._transport.app
    app.include_router(promos.router, prefix='/api/promos')
    app.include_router(broadcasts.router, prefix='/api/broadcasts')
    url = '/api/promos/shipping'
    tomorrow = (shipping.today() + timedelta(days=1)).isoformat()
    invalid = (await env.post(url, headers=staff, json=terms(starts_on=tomorrow)))
    assert invalid.status_code == 422
    future = await env.post(url, headers=staff, json=terms(starts_on=tomorrow, ends_on=tomorrow))
    assert future.json()['status'] == 'scheduled'
    offer = (await env.post(url, headers=staff, json=terms(category_ids=[2]))).json()
    repo = SqlRepository(env.session)
    await repo.replace_cart(1, [(1, 3)])
    result = await shop._cart_payload(repo, 1)
    assert len(result.shipping_offers) == 1
    assert result.shipping_offers[0]['missing_qty'] == 3
    assert '3 шт.' in shipping.cart_hint(result.shipping_offers[0])
    body = {'title': 'Тест', 'text': 'Вітаємо!', 'text_format': 'html',
            'shipping_promotion_id': offer['id']}
    draft = await env.post('/api/broadcasts', headers=staff, json=body)
    assert draft.status_code == 201, draft.text
    saved = await repo.get_broadcast(draft.json()['id'])
    assert saved.shipping_promotion_id == offer['id']
    text = await shipping.message_text(repo, saved)
    assert 'Весна &amp; літо' in text and '3 шт.' in text
    after = datetime.now(timezone.utc) + timedelta(days=2)
    with pytest.raises(ValueError):
        await shipping.message_text(repo, saved, after)
    body['scheduled_at'] = after.isoformat()
    assert (await env.post('/api/broadcasts', headers=staff, json=body)).status_code == 422
    await repo.set_shipping_enabled(offer['id'], False)
    with pytest.raises(ValueError):
        await shipping.message_text(repo, saved)

    # A scheduled message is rechecked by the worker even after a successful preflight.
    from shop import bots
    from shop.services.broadcast import send_chunk
    from shop.entities import BroadcastStatus

    async def no_external_bots(**kwargs):
        return None

    monkeypatch.setattr(bots, "refresh", no_external_bots)
    await repo.transition_broadcast(saved.id, [BroadcastStatus.DRAFT], {"status": BroadcastStatus.SENDING})
    assert await send_chunk(repo, saved, 1) == (0, True)
    stopped = await repo.get_broadcast(saved.id)
    assert stopped.status == BroadcastStatus.FAILED and stopped.sent_count == 0


def test_kyiv_midnight():
    assert str(shipping.today(datetime(2026, 7, 4, 21, 0, tzinfo=timezone.utc))) == "2026-07-05"
    assert str(shipping.today(datetime(2026, 1, 4, 21, 59, tzinfo=timezone.utc))) == "2026-01-04"


@pytest.mark.asyncio
async def test_manage_broadcast_offer(env, staff):
    app = env._transport.app
    app.include_router(promos.router, prefix='/api/promos')
    app.include_router(broadcasts.router, prefix='/api/broadcasts')
    url = '/api/promos/shipping'
    tomorrow = (shipping.today() + timedelta(days=1)).isoformat()
    created = await env.post(url, headers=staff, json=terms(
        starts_on=tomorrow, ends_on=tomorrow, origin='broadcast'))
    row = created.json()
    route = f"{url}/{row['id']}"
    assert (await env.get(url, headers=staff)).json() == [row]
    assert row['origin'] == 'broadcast' and row['broadcasts'] == []
    draft = await env.post('/api/broadcasts', headers=staff, json={
        'title': 'Літо', 'text': 'Новини', 'shipping_promotion_id': row['id']})
    link = (await env.get(url, headers=staff)).json()[0]['broadcasts'][0]
    assert link['id'] == draft.json()['id'] and link['status'] == 'draft'
    assert (await env.put(route+'?enabled=true&revision=999999999999', headers=staff)).status_code == 422
    active = await env.put(route+'?enabled=true&start_now=true&revision=1', headers=staff)
    assert active.json()['status'] == 'active' and active.json()['starts_on'] == str(shipping.today())
    assert (await env.put(route+'?enabled=false&revision=1', headers=staff)).status_code == 409
    update = terms(min_qty=4, category_ids=[1], revision=2, enabled=True)
    edited = (await env.put(route+'/terms', headers=staff, json=update)).json()
    assert edited['origin'] == 'broadcast' and edited['categories']['1']
    repo = SqlRepository(env.session)
    message = await shipping.message_text(repo, await repo.get_broadcast(link['id']))
    assert '4 шт.' in message
    archived = await env.put(route+'/archive?archived=true&revision=3', headers=staff)
    assert archived.json()['status'] == 'archived'
    assert not await repo.list_shipping_promotions(shipping.today())
    assert (await env.put(route+'?enabled=true', headers=staff)).status_code == 409
    restored = await env.put(route+'/archive?archived=false&revision=4', headers=staff)
    assert restored.json()['status'] == 'paused' and restored.json()['broadcasts'] == [link]
