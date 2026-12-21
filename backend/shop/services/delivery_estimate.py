"""Попередній розрахунок доставки Новою поштою — спільний для Mini App і сайту.

Саме попередній. Перевізник рахує за фактичною вагою й габаритами, а їх
ніхто не знає, поки посилку не зважать. Ми підставляємо припущену вагу з
налаштувань — тож віддаємо орієнтир і поле ``approximate``, яке вітрина
зобовʼязана показати словами.

Суму замовлення рахує сервер (з кошика Mini App або з цін каталогу для
кошика сайту), а не бере з запиту: інакше її можна було б підмінити й
отримати чужий розрахунок страхування.
"""
from __future__ import annotations

import logging
from decimal import Decimal

from shop.services import novaposhta as np

log = logging.getLogger(__name__)


async def estimate(shop, subtotal: Decimal, quantity: int, *, city_ref: str = "",
                   settlement_ref: str = "", method: str = "warehouse",
                   payment_method: str = "card") -> dict:
    # Вагу округляємо тут, один раз. Раніше в кеш ішло одне число, а
    # перевізникові — інше, округлене, і той самий кошик міг питатися
    # двічі поспіль.
    weight = round(max(float(shop.delivery_weight_per_item) * max(quantity, 1), 0.1), 2)
    cost_from = float(shop.delivery_cost_from or 0)

    # Порожній кошик — рахувати нема чого. Трапляється, якщо екран
    # оформлення лишили відкритим, а товар тим часом прибрали.
    if quantity <= 0:
        return {"approximate": True, "cost": None, "redelivery": 0,
                "weight": 0, "source": "settings", "cost_from": cost_from}

    fallback = {"approximate": True, "cost": None, "redelivery": 0,
                "weight": round(weight, 2), "source": "settings", "cost_from": cost_from}

    # Скільки покупець віддасть на відділенні: сума товарів мінус знижка
    # за обсяг. Промокод і бонуси тут не враховуємо — вони застосовуються
    # при оформленні, а цей розрахунок робиться до нього.
    payable = subtotal
    if shop.volume_discount_enabled and subtotal >= shop.volume_discount_min:
        payable = subtotal - (
            subtotal * Decimal(shop.volume_discount_percent) / Decimal(100)
        ).quantize(Decimal("0.01"))

    key = (shop.novaposhta_api_key or "").strip()
    sender = (shop.novaposhta_sender_city or "").strip()
    # Немає ключа або міста відправлення — це не помилка, а незавершене
    # налаштування. Віддаємо «від» із налаштувань: приблизне число краще
    # за порожнє місце, а покупець однаково побачить, що воно приблизне.
    if not key or not sender or not (city_ref or settlement_ref):
        return fallback
    # getDocumentPrice приймає лише CityRef. SettlementRef (село без
    # CityRef) перевізник гарантовано відхиляє, тож не витрачаємо на це
    # запит до Нової пошти: щойно покупець обере відділення, вітрина
    # пришле CityRef відділення.
    if not city_ref:
        return fallback

    try:
        sender_ref = await np.city_ref_by_name(key, sender)
        if not sender_ref:
            return fallback
        price = await np.document_price(
            key, sender_ref, city_ref,
            to_door=method == "courier" and shop.delivery_courier_enabled,
            # Оголошена вартість — сума товарів: страхування рахують від
            # неї, і знижка на неї не впливає, бо везуть саме товар.
            declared=float(subtotal),
            weight=weight,
            # А комісія за переказ — від того, що покупець реально
            # віддасть на відділенні. Раніше сюди йшла сума до знижки, і
            # комісія виходила більшою, ніж буде насправді: людина бачила
            # завищене число й відмовлялась від накладеного платежу.
            cash_on_delivery=float(payable) if payment_method == "cod" else 0,
        )
    except np.NovaPoshtaError as exc:
        # Розрахунок — не та річ, заради якої варто ламати оформлення.
        log.info("novaposhta.price unavailable: %s", exc)
        return fallback

    return {"approximate": True, "cost": price.cost, "redelivery": price.redelivery,
            "weight": price.weight, "source": "novaposhta", "cost_from": cost_from}
