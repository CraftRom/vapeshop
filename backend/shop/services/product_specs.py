"""Характеристики товару й пари «под — картридж — рідина» для сторінки товару.

Окремих полів у картці немає: усе береться з того, що власник уже написав у
назві й описі — рядків «Опір: 0.8 Ом» і сталих фраз на кшталт «23 мл рідини
міцністю 50 мг/мл». Нічого не додумуємо: «потребує уточнення», «залежить від…» і
суперечливі числа пропускаємо. Змінили опис у панелі — змінилася й таблиця.
"""
from __future__ import annotations

import re

from shop.services import seo_text as phrases

VALUE_LIMIT = 90
# Підпис у таблиці → як його пишуть в описах (малими літерами, прямий апостроф). Порядок — порядок рядків.
LABELS = {
    "Серія": ("серія", "лінійка"),
    "Модель": ("модель",),
    "Смак": ("смак", "ароматичний профіль"),
    "Колір": ("колір",),
    "Тип": ("тип", "тип пристрою"),
    "Кількість затяжок": ("кількість затяжок",),
    "Об'єм": ("об'єм",),
    "Об'єм рідини": ("об'єм рідини",),
    "Міцність нікотину": ("міцність нікотину", "заявлена міцність нікотину", "концентрація нікотину"),
    "Тип нікотину": ("тип нікотину",),
    "Співвідношення PG/VG": ("співвідношення pg/vg", "pg/vg"),
    "Співвідношення VG/PG": ("співвідношення vg/pg", "vg/pg"),
    "Опір": ("опір",),
    "Тип затяжки": ("тип затяжки",),
    "Випаровувач": ("випаровувач",),
    "Акумулятор": ("акумулятор", "ємність акумулятора"),
    "Потужність": ("потужність",),
    "Максимальна потужність": ("максимальна потужність",),
    "Заряджання": ("заряджання", "роз'єм заряджання"),
    "Активація": ("активація",),
    "Регулювання обдуву": ("регулювання обдуву", "регулювання повітряного потоку", "регулювання затяжки"),
    "Об'єм картриджа": ("об'єм картриджа", "об'єм картриджів у комплекті"),
    "Опір картриджів у комплекті": ("опір картриджів у комплекті",),
    "Дисплей": ("дисплей",),
    "Технологія нагрівання": ("технологія нагрівання",),
    "Захист від протікань": ("захист від протікань",),
    "Розміри": ("розміри",),
    "Вага": ("вага",),
    "Сумісність": ("сумісність",),
}
_ALIASES = {alias: label for label, aliases in LABELS.items() for alias in aliases}
_LINE = re.compile(r"^[\s\-*•+]*([^:*\n]{2,40}?)\**[ \t]*:\**[ \t]*(\S.*?)[ \t]*$", re.M)
_NUMBER = r"(\d+(?:[ \u00a0]\d{3})*(?:[.,]\d+)?)"
_ABOUT = r"((?:близько|приблизно)\s+)?"
# «найчастіше міцністю 50 мг/мл» — не характеристика саме цього товару.
_PHRASES = {
    "Кількість затяжок": (re.compile(rf"(?<!\w)(до\s+){_NUMBER}\s+затяжок", re.I),
                          re.compile(rf"(заявлен[оі]\s+(?:приблизно\s+)?){_NUMBER}\s+затяжок", re.I)),
    "Об'єм рідини": (re.compile(rf"{_ABOUT}{_NUMBER}\s+мл(?=\s+рідини|\s+міцністю)", re.I),),
    "Міцність нікотину": (re.compile(rf"(?<!найчастіше )(?<!зазвичай )міцністю\s+(){_NUMBER}\s+мг/мл", re.I),),
    "Акумулятор": (re.compile(rf"(?:на\s+)?{_ABOUT}(?:на\s+)?{_NUMBER}\s*мА·год", re.I),),
}
# «650–1000 мА·год», «від 650 до 1000 мА·год», «2 × 10 мл рідини»: останнє число — не значення характеристики.
_RANGE = re.compile(r"(?:\d\s*(?:[-–—/×xх+]|або)|(?<!\w)від\s+\d[\d.,\s]*(?:[^\W\d]+(?:·\w+)?\s+)?до)\s*$", re.I)
_UNITS = {"Кількість затяжок": "", "Об'єм рідини": " мл", "Міцність нікотину": " мг/мл", "Акумулятор": " мА·год"}
_USB = re.compile(r"заряджа\w*\s+через\s+USB-C|зарядк\w+\s+через\s+USB-C", re.I)
_VOLUME = re.compile(r"(?<![\w.,])(\d+(?:[.,]\d+)?)\s*мл(?!\w)", re.I)
_STRENGTH = re.compile(r"(?<![\w.,])(\d+)\s*мг(?!\w)", re.I)


def _value(raw: str) -> str:
    text = phrases.plain(raw, markdown=True).rstrip(" .;,")
    text = re.sub(r"(\d)(мл|мг|Ом|Вт|мА)\b", r"\1 \2", text)
    if not text or len(text) > VALUE_LIMIT or text.casefold().startswith("залежить"):
        return ""
    return text[:1].upper() + text[1:]


def _from_lines(description: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for match in _LINE.finditer(description):
        label = _ALIASES.get(re.sub(r"[’ʼ`]", "'", match.group(1)).strip().casefold())
        if label and label not in found and not phrases.is_placeholder(match.group(0)) and (value := _value(match.group(2))):
            found[label] = value
    return found


def _from_phrases(description: str) -> dict[str, str]:
    """Числа зі сталих фраз — лише коли в описі вони не суперечать одне одному."""
    found = {}
    for label, patterns in _PHRASES.items():
        matches = [match for pattern in patterns for match in pattern.finditer(description)]
        if label != "Кількість затяжок" and any(_RANGE.search(description[max(0, m.start(2) - 40):m.start(2)]) for m in matches):
            continue
        values = {(re.sub(r"\s+", " ", m.group(1) or "").strip().lower().replace("заявлені", "заявлено"), re.sub(r"\s", " ", m.group(2)))
                  for m in matches}
        if len({number for _, number in values}) == 1:
            about, number = sorted(values)[-1]
            found[label] = _value(f"{about} {number}{_UNITS[label]}")
    if _USB.search(description):
        found["Заряджання"] = "USB-C"
    return found


def specs(product) -> list[tuple[str, str]]:
    """Рядки таблиці «Характеристики» у порядку LABELS; бренд — першим."""
    from shop.services.seo import product_brand
    description = (product.description or "").replace("\r", "")
    found = {**_from_phrases(description), **_from_lines(description)}
    if kind(product.category_name) == "liquid":
        for label, pattern, unit in (("Об'єм", _VOLUME, "мл"), ("Міцність нікотину", _STRENGTH, "мг")):
            if label not in found and (match := pattern.search(product.name or "")):
                found[label] = f"{match.group(1)} {unit}"
    brand = product_brand(product)
    return ([("Бренд", brand)] if brand else []) + [(label, found[label]) for label in LABELS if found.get(label)]


# ------------------------------------------------------------------ що підходить до товару

_KINDS = (("cartridge", re.compile(r"картридж", re.I)), ("pod", re.compile(r"(?<!\w)(?:pod|под)[\s-]?систем", re.I)),
          ("liquid", re.compile(r"(?<!\w)рідин", re.I)))
_DISPOSABLE = re.compile(r"(?<!\w)одноразов", re.I)
_GOES_WITH = {"pod": ("cartridge", "liquid"), "cartridge": ("pod", "liquid"), "liquid": ("pod", "cartridge")}
COMPATIBLE_LIMIT = 8


def kind(category_name) -> str:
    """Вид товару за назвою категорії; одноразкам і решті нічого підбирати.

    Вирішує перше слово: «Рідини для под-систем» — рідини, а не поди.
    """
    text = category_name or ""
    if _DISPOSABLE.search(text):
        return ""
    found = [(match.start(), name) for name, pattern in _KINDS if (match := pattern.search(text))]
    return min(found)[1] if found else ""


def _series(product) -> str:
    return dict(_from_lines(product.description or "")).get("Серія", "")


def _named(series: str, name) -> bool:
    return bool(series and re.search(rf"(?<!\w){re.escape(series)}(?!\w)", name or "", re.I))


async def _products_named(repo, part: str) -> list:
    """Товари з part у назві; товар лише з субкатегорією належить і її категорії, як на всьому сайті."""
    from api.routers.site import _group_parents, _with_category
    found = await repo.site_products_named(part)
    if all(p.category_id or not p.subcategory_id for p in found):
        return found
    parents, names = await _group_parents(repo)
    return [_with_category(p, parents, names) for p in found]


async def companions(repo, product) -> dict:
    """{"products": товари тієї ж серії, "categories": категорії, що знадобляться разом із цим товаром}.

    Под і картридж поєднує рядок «Серія: XROS» в описі картриджа та ця серія в назві пода.
    Подів показуємо по одному на модель (субкатегорію), а не всі кольори однієї.
    """
    own = kind(product.category_name)
    if not own:
        return {"products": [], "categories": []}
    products = []
    if own == "pod":
        products = [p for p in await _products_named(repo, "картридж")
                    if kind(p.category_name) == "cartridge" and _named(_series(p), product.name)]
    elif own == "cartridge" and (series := _series(product)):
        models = set()
        for p in await _products_named(repo, series):
            model = p.subcategory_id or -p.id
            if kind(p.category_name) == "pod" and _named(series, p.name) and model not in models:
                models.add(model)
                products.append(p)
    groups = await repo.site_category_names()
    categories = [group for wanted in _GOES_WITH[own] for group in groups if kind(group.name) == wanted]
    return {"products": products[:COMPATIBLE_LIMIT], "categories": categories}
