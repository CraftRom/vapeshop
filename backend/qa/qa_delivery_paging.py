"""Isolated provider contract tests (no database, credentials, network required)."""
import asyncio
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from shop.services import novaposhta as np

CITY = [{"Ref": f"settlement-{i}", "DeliveryCity": f"city-{i}",
         "Present": f"с. Миколаївка ({i}), Одеська обл.",
         "MainDescription": "Миколаївка", "Warehouses": 1} for i in range(97)]
WH = [{"Ref": f"warehouse-{i}", "Number": str(i),
       "Description": f"Відділення №{i}: вул. Широка, {i}",
       "ShortAddress": f"Широка, {i}", "CategoryOfWarehouse": "Branch"} for i in range(1, 141)]
requests = []
blocked = False

async def fake_post(payload):
    global blocked
    requests.append(payload)
    if blocked:
        raise np.httpx.ConnectError("fake disconnection")
    method = payload['calledMethod']
    props = payload['methodProperties']
    page, limit = int(props.get('Page', 1)), int(props.get('Limit', 20))
    if method == 'searchSettlements':
        return {'success': True, 'data': [{
            'TotalCount': len(CITY),
            'Addresses': CITY[(page-1)*limit:page*limit],
        }]}
    if method == 'getWarehouses':
        q = props.get('FindByString', '') or props.get('WarehouseId', '')
        filtered = ([w for w in WH if int(w['Number']) == int(q)]
                    if q.isdecimal() else [w for w in WH if q.casefold() in w['Description'].casefold()])
        return {'success': True, 'data': filtered[(page-1)*limit:page*limit]}
    if method == 'searchSettlementStreets':
        return {'success': True, 'data': [{'TotalCount': 1, 'Addresses': [
            {'Ref': 'street-1', 'SettlementStreetDescription': 'Широка'}]}]}
    raise AssertionError(method)

async def main():
    global blocked
    np._post = fake_post
    np.reset_cache()
    key='qa-secret'
    found = []
    for page in range(1, 7):
        response = await np.search_settlements(key, 'Миколаївка', page=page, return_meta=True)
        found.extend(response['items'])
        assert response['has_more'] == (page < 5), (page, response['has_more'])
    assert len({x.settlement_ref for x in found}) == 97, len(found)
    print('PASS 97 city variants / pagination')

    np.reset_cache()
    for page in (1, 2, 3):
        response = await np.warehouses(key, 'city-ref', 'settlement-ref', page=page, return_meta=True)
        assert len(response['items']) == (50 if page < 3 else 40)
    assert len(requests) == 9
    print('PASS warehouse pages 50/50/40')

    np.reset_cache()
    found = await np.warehouses(key, 'city-ref', query='139')
    assert len(found) == 1 and found[0].number == 139
    found = await np.warehouses(key, 'city-ref', query='Широка', page=3)
    assert len(found) == 40 and found[-1].number == 140
    print('PASS provider-side number / street search (beyond first 50)')

    streets = await np.search_streets(key, 'settlement-ref', 'Шир')
    assert streets['items'][0]['name'] == 'Широка'
    print('PASS courier street suggestions')

    # Апостроф: у базі перевізника «Об’єднання», а людина пише «Обʼєднання».
    # Провайдер знаходить рядок, а наш локальний фільтр раніше його відкидав.
    np.reset_cache()
    apostrophe_rows = [{"Ref": "wh-ap", "Number": "5", "CityRef": "city-of-branch",
                        "Description": "Відділення №5: вул. Об’єднання, 3",
                        "ShortAddress": "Об’єднання, 3", "CategoryOfWarehouse": "Branch"}]

    async def apostrophe_post(payload):
        requests.append(payload)
        return {'success': True, 'data': apostrophe_rows}

    np._post = apostrophe_post
    found = await np.warehouses(key, 'city-ref', query="Обʼєднання")
    assert [w.ref for w in found] == ['wh-ap'], found
    assert found[0].city_ref == 'city-of-branch', found[0]
    print("PASS apostrophe variants match; warehouse keeps its CityRef")

    # has_more рахується від того варіанту (CityRef/SettlementRef), чиї
    # рядки показані, а не від будь-якої повної сторінки.
    np.reset_cache()
    full = [{"Ref": f"v-{i}", "Number": str(i), "Description": f"Відділення №{i}",
             "CategoryOfWarehouse": "Branch", "CityRef": "c"} for i in range(1, 51)]

    async def variant_post(payload):
        props = payload['methodProperties']
        if 'CityRef' in props:
            return {'success': True, 'data': [full[0]]}
        return {'success': True, 'data': full if props.get('Page') == '1' else []}

    np._post = variant_post
    response = await np.warehouses(key, 'city-ref', page=1, return_meta=True)
    assert len(response['items']) == 1 and response['has_more'] is False, response
    print('PASS has_more follows the variant that is shown')
    np._post = fake_post

    np.reset_cache()

    async def directory():
        return (await np.search_settlements(key, 'Миколаївка', return_meta=True),
                await np.warehouses(key, 'city-ref', return_meta=True),
                await np.search_streets(key, 'settlement-1', 'Ши'))

    expected = await directory()
    before = len(requests)
    blocked = True
    np._cache.clear()
    assert await directory() == expected and len(requests) == before
    now = np.time.time()
    np._cache.clear()
    with patch.object(np.time, 'time', return_value=now + 13 * 3600):
        assert await directory() == expected and len(requests) > before
    np._cache.clear()
    async def broken_streets(payload):
        return {"success": True, "data": [{"Addresses": 123}]}

    np._provider_unavailable_until.clear()
    with patch.object(np, "_post", broken_streets), patch.object(np.time, "time", return_value=now + 14 * 3600):
        assert await np.search_streets(key, 'settlement-1', 'Ши') == expected[2]
    np._cache.clear()
    with patch.object(np.time, 'time', return_value=now + 73 * 3600):
        try:
            await np.search_streets(key, 'settlement-1', 'Ши')
            raise AssertionError('expired street returned')
        except np.NovaPoshtaUnavailable:
            pass
    print('PASS persistent directory, outage fallback and expiry')
    np.reset_cache()
    try:
        await np.warehouses(key, 'city-ref')
        raise AssertionError('provider failure hidden as empty list')
    except np.NovaPoshtaError:
        print('PASS network error is not no-results')
    print('DELIVERY CATALOG QA PASS')

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as root:
        np.DATA_ROOT = Path(root)
        asyncio.run(main())
