"""Automatic free delivery. A period includes both calendar dates in Kyiv."""
from datetime import datetime
from decimal import Decimal
from html import escape
from zoneinfo import ZoneInfo

KYIV = ZoneInfo("Europe/Kyiv")


def today(moment=None):
    return (moment or datetime.now(KYIV)).astimezone(KYIV).date()


def describe(offer):
    names = ", ".join(offer.categories.values())
    scope = f"Категорії — {names}" if names else "Усі товари"
    terms = f"від {offer.min_qty} шт."
    if offer.min_amount:
        terms += f" на суму від {offer.min_amount} грн до знижок"
    period = f"{offer.starts_on:%d.%m.%Y} – {offer.ends_on:%d.%m.%Y}"
    return f"{offer.title} · {period}\nБезкоштовна доставка {terms}\n{scope}"


async def message_text(repo, broadcast, moment=None):
    offer_id = getattr(broadcast, "shipping_promotion_id", None)
    if not offer_id:
        return broadcast.text
    offer = await repo.get_shipping_promotion(offer_id)
    if not offer or offer.archived or not offer.enabled or offer.ends_on < today(moment):
        raise ValueError("Акцію вимкнено або її термін сплив до відправлення")
    terms = describe(offer) + "\nКомісія за післяплату оплачується окремо."
    if broadcast.text_format == "html":
        terms = escape(terms, quote=False)
    return f"{broadcast.text}\n\n🚚 {terms}"


async def progress(repo, lines, *, locked=False):
    """Count units across matching lines. Separate campaigns never combine."""
    if not lines or not hasattr(repo, "list_shipping_promotions"):
        return []
    offers = await repo.list_shipping_promotions(today(), locked=locked)
    if not offers:
        return []
    parents = {}
    if any(o.categories for o in offers):
        sub_ids = {line.product.subcategory_id for line in lines
                   if line.product and line.product.subcategory_id}
        if sub_ids:
            parents = await repo.shipping_category_parents(sub_ids, locked=locked)
    result = []
    for offer in offers:
        qty, amount = 0, Decimal(0)
        for line in lines:
            p = line.product
            if not p or not p.is_active or line.qty <= 0:
                continue
            if (offer.categories and str(p.category_id) not in offer.categories
                    and str(parents.get(p.subcategory_id)) not in offer.categories):
                continue
            qty += line.qty
            amount += line.line_total
        missing = max(0, offer.min_qty - qty)
        gap = max(Decimal(0), offer.min_amount - amount)
        result.append({
            "id": offer.id, "title": offer.title, "ends_on": offer.ends_on.isoformat(),
            "categories": list(offer.categories.values()), "qty": qty, "min_qty": offer.min_qty,
            "min_amount": offer.min_amount, "amount": f"{amount:.2f}",
            "missing_qty": missing, "missing_amount": f"{gap:.2f}", "earned": not (missing or gap),
        })
    return sorted(result, key=lambda x: (not x["earned"], x["ends_on"], x["id"]))


def awarded(offers):
    # Immutable order snapshot, independent of the later campaign status.
    return next((f"#{o['id']} · {o['title']}" for o in offers if o["earned"]), None)


def cart_hint(offer):
    remaining = []
    if offer["missing_qty"]:
        remaining.append(f"{offer['missing_qty']} шт.")
    if Decimal(offer["missing_amount"]):
        remaining.append(f"{offer['missing_amount']} грн")
    goal = "Безкоштовна доставка" if not remaining else "До безкоштовної доставки ще " + " і ".join(remaining)
    scope = ", ".join(offer["categories"]) or "Усі товари"
    if len(scope) > 140:
        scope = scope[:137] + "…"
    end = ".".join(reversed(offer["ends_on"].split("-")))
    return f"🚚 {goal}\n{escape(offer['title'])} · {escape(scope)} · до {end} включно"
