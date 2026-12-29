"""Характеристики з опису товару й добірка «До цього товару»."""
from __future__ import annotations

import re
from decimal import Decimal
from types import SimpleNamespace

import pytest

from api.routers.site import _product_card
from shop import models as m
from shop.services import product_specs, seo, seo_body
from tests_pytest.test_seo_pages import TEXT, item, ld, repo  # noqa: F401 — repo: фікстура


def card(name='Товар', description='', category='Одноразки'):
    return SimpleNamespace(name=name, description=description, category_name=category)


def test_lines_of_the_description_become_the_table():
    rows = product_specs.specs(card('Chaser LUX 30 мл 50 мг М’ята', '**Характеристики**\n- **Об’єм:** 30мл.\n'
        '- Заявлена міцність нікотину: 50 мг.\n- Ароматичний профіль: Mint.\n- Тип нікотину: потребує уточнення.\n'
        '- Співвідношення PG/VG: потребує уточнення.\n- Заправка: залежить від версії\n- Відгук: чудовий', 'Рідини'))
    assert rows == [('Бренд', 'Chaser'), ('Смак', 'Mint'), ("Об'єм", '30 мл'), ('Міцність нікотину', '50 мг')]
    # Власник дописав дані в панелі — рядки зʼявилися самі.
    assert ('Співвідношення PG/VG', '50/50') in product_specs.specs(card(description='Співвідношення PG/VG: 50/50'))
    # Без рядків в описі — обʼєм і міцність рідини з назви.
    assert product_specs.specs(card('Рідина 10 мл 65мг', '', 'Рідини')) == [("Об'єм", '10 мл'), ('Міцність нікотину', '65 мг')]


def test_facts_from_the_text_are_never_guessed():
    text = ('Близько 30 мл рідини міцністю 50 мг/мл і акумулятор на 1100 мА·год із зарядкою через USB-C.\n'
            '- **Regular** – до 50 000 затяжок.\n- **Surge** – близько 35 000 затяжок.')
    assert product_specs.specs(card(description=text)) == [
        ('Кількість затяжок', 'До 50 000'), ("Об'єм рідини", 'Близько 30 мл'), ('Міцність нікотину', '50 мг/мл'),
        ('Акумулятор', '1100 мА·год'), ('Заряджання', 'USB-C')]
    two = 'Є дві версії: з акумулятором на 1000 мА·год або на 1100 мА·год. Рідина найчастіше міцністю 50 мг/мл.'
    assert product_specs.specs(card(description=two)) == []
    assert product_specs.specs(card(description=None)) == []
    for text in ('Акумулятор 650–1000 мА·год.', 'Акумулятор від 650 до 1000 мА·год.', 'Акумулятор від 650 мА·год до 1000 мА·год.',
                 'У наборі 2 × 10 мл рідини.', '**Бренд:**\n\nСучасна система на щодень'):
        assert product_specs.specs(card(description=text)) == [], text


def test_kind_is_the_first_word_of_the_category():
    names = {'Рідини для под-систем': 'liquid', 'Картриджі для pod-систем': 'cartridge', 'Pod-системи': 'pod',
             'Одноразові pod-системи': '', 'Одноразки': '', None: ''}
    assert {name: product_specs.kind(name) for name in names} == names


@pytest.mark.asyncio
async def test_pods_and_cartridges_of_one_series_link_to_each_other(repo):  # noqa: F811
    line = TEXT + '\n\nСерія: XROS\n'
    repo.s.add_all([
        m.Category(id=3, name='Под-системи', sort_order=3), m.Category(id=4, name='Картриджі', sort_order=4),
        m.Category(id=5, name='Порожні рідини', sort_order=5),
        m.Subcategory(id=3, name='XROS 6', category_id=3), m.Subcategory(id=4, name='XROS 5', category_id=3),
        item(201, 'Pod-система XROS 6 Black', category_id=3, subcategory_id=3),
        item(202, 'Pod-система XROS 6 Red', category_id=3, subcategory_id=3),
        item(203, 'Pod-система XROS 5 Blue', category_id=3, subcategory_id=4),
        item(204, 'Pod-система Argus', category_id=3, subcategory_id=None),
        item(211, 'Картридж XROS 0.8 Ом', category_id=4, subcategory_id=None, description=line, price=Decimal('139')),
        item(212, 'Картридж XROS 0.6 Ом', category_id=4, subcategory_id=None, description=line, stock=0),
        item(213, 'Картридж Argus', category_id=4, subcategory_id=None, description=TEXT + '\n\nСерія: Argus')])
    await repo.s.commit()

    async def fits(pid):
        found = await product_specs.companions(repo, await seo.site_product(repo, pid))
        return [p.id for p in found['products']], [c.name for c in found['categories']]
    assert await fits(201) == ([211], ['Картриджі', 'Рідини'])
    assert await fits(204) == ([213], ['Картриджі', 'Рідини'])
    assert await fits(211) == ([203, 201], ['Под-системи', 'Рідини']), 'по одному поду на модель'
    # Товар лише з субкатегорією (без category_id) належить її категорії.
    (await repo.s.get(m.Product, 203)).category_id = None
    await repo.s.commit()
    assert (await fits(211))[0] == [203, 201]
    assert await fits(70) == ([], ['Под-системи', 'Картриджі'])
    assert await fits(1) == ([], [])
    body = await seo.body_for(repo, '/product/201')
    block = re.search(r'<section><h2>До цього товару</h2>(.*?)</section>', body).group(1)
    assert 'href="/catalog/4-kartrydzhi"' in block and 'href="/product/211-' in block and seo_body.CHECK_MODEL in block


@pytest.mark.asyncio
async def test_page_api_and_markup_share_the_same_specs(repo):  # noqa: F811
    text = TEXT + '\n\n- Колір: чорний\n- Розміри: 10 × 5 & мм'
    repo.s.add_all([item(220, 'Elf Bar X', description=text), item(221, 'Elf Bar Y', description=text, stock=0)])
    await repo.s.commit()
    product = await seo.site_product(repo, 220)
    expected = [('Бренд', 'Elf Bar'), ('Колір', 'Чорний'), ('Розміри', '10 × 5 & мм')]
    assert [(r['name'], r['value']) for r in _product_card(product, full=True)['specs']] == expected
    assert 'specs' not in _product_card(product)
    data = ld(await seo.head_for(repo, '/product/220'), 'Product')
    assert [(r['name'], r['value']) for r in data['additionalProperty']] == expected[1:]
    body = await seo.body_for(repo, '/product/220')
    assert '<dt>Колір</dt><dd>Чорний</dd>' in body and '10 × 5 &amp; мм' in body
    assert body.index('<h2>Опис</h2>') < body.index('<h2>Схожі позиції</h2>')
    # Товару немає — заміна йде одразу після блоку покупки.
    sold_out = await seo.body_for(repo, '/product/221')
    assert sold_out.index('<h2>Схожі позиції</h2>') < sold_out.index('<h2>Характеристики</h2>')
