from __future__ import annotations

from shop.repo.sql._common import *  # noqa: F401,F403


class PromosMixin:
    async def list_shipping_promotions(self, day=None, *, locked=False):
        model = m.ShippingPromotion
        stmt = select(model).order_by(model.id.desc())
        if day is not None:
            stmt = stmt.where(model.enabled.is_(True), model.archived.is_(False),
                              model.starts_on <= day, model.ends_on >= day)
        if locked:
            stmt = stmt.with_for_update(read=True).execution_options(populate_existing=True)
        return list(await self.s.scalars(stmt))

    async def shipping_category_parents(self, ids, *, locked=False):
        sub = m.Subcategory
        stmt = select(sub.id, sub.category_id).where(sub.id.in_(ids)).order_by(sub.id)
        if locked:
            stmt = stmt.with_for_update(read=True)
        return dict((await self.s.execute(stmt)).all())

    async def get_shipping_promotion(self, offer_id):
        return await self.s.get(m.ShippingPromotion, offer_id, populate_existing=True)

    async def create_shipping_promotion(self, data):
        row = m.ShippingPromotion(**data)
        self.s.add(row)
        await self.s.commit()
        await self.s.refresh(row)
        return row

    async def shipping_broadcasts(self, offer_id=None):
        b = m.Broadcast
        stmt = select(b.shipping_promotion_id, b.id, b.title, b.status, b.scheduled_at).where(
            b.shipping_promotion_id.is_not(None)).order_by(b.id.desc())
        if offer_id is not None:
            stmt = stmt.where(b.shipping_promotion_id == offer_id)
        grouped = {}
        for key, bid, title, status, scheduled in await self.s.execute(stmt):
            grouped.setdefault(key, []).append({
                "id": bid, "title": title, "status": status.value, "scheduled_at": scheduled,
            })
        return grouped

    async def update_shipping_promotion(self, offer_id, revision, changes):
        model = m.ShippingPromotion
        result = await self.s.execute(update(model).where(
            model.id == offer_id, model.revision == revision
        ).values(**changes, revision=model.revision + 1).execution_options(synchronize_session=False))
        if result.rowcount != 1:
            await self.s.rollback()
            return None
        await self.s.commit()
        return await self.get_shipping_promotion(offer_id)

    async def set_shipping_enabled(self, offer_id, enabled):
        row = await self.get_shipping_promotion(offer_id)
        if row is None or row.archived:
            return None
        return await self.update_shipping_promotion(offer_id, row.revision, {"enabled": enabled})

    async def get_promo_by_code(self, code: str) -> Promo | None:
        return _promo(await self.s.scalar(
            select(m.PromoCode).where(func.upper(m.PromoCode.code) == code.strip().upper())
        ))

    async def get_promo(self, promo_id) -> Promo | None:
        return _promo(await self.s.get(m.PromoCode, promo_id))

    async def list_promos(self) -> list[Promo]:
        return [_promo(r) for r in await self.s.scalars(
            select(m.PromoCode).order_by(m.PromoCode.created_at.desc())
        )]

    async def create_promo(self, data: dict) -> Promo:
        data = {**data, "code": data["code"].strip().upper()}
        row = m.PromoCode(**data)
        self.s.add(row)
        try:
            await self.s.commit()
        except IntegrityError:
            await self.s.rollback()
            if await self.get_promo_by_code(data["code"]):
                raise PromoCodeConflict(data["code"]) from None
            raise
        await self.s.refresh(row)
        return _promo(row)

    async def update_promo(self, promo_id, data: dict) -> Promo | None:
        row = await self.s.get(m.PromoCode, promo_id)
        if not row:
            return None
        if "code" in data:
            data = {**data, "code": data["code"].strip().upper()}
        for key, value in data.items():
            setattr(row, key, value)
        try:
            await self.s.commit()
        except IntegrityError:
            await self.s.rollback()
            existing = await self.get_promo_by_code(data.get("code", ""))
            if existing and existing.id != promo_id:
                raise PromoCodeConflict(existing.code) from None
            raise
        return _promo(row)

    async def promo_uses_by_user(self, promo_id, user_id) -> int:
        return await self.s.scalar(
            select(func.count(m.PromoUsage.id)).where(
                m.PromoUsage.promo_id == promo_id, m.PromoUsage.user_id == user_id
            )
        ) or 0

    async def register_promo_use(self, promo_id, user_id, order_id) -> None:
        self.s.add(m.PromoUsage(promo_id=promo_id, user_id=user_id, order_id=order_id))
        await self.s.execute(
            update(m.PromoCode).where(m.PromoCode.id == promo_id)
            .values(used_count=m.PromoCode.used_count + 1)
        )
        await self._commit()
