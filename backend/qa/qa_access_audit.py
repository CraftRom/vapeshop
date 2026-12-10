"""АУДИТ ДОСТУПІВ 1.95.2: ролі панелі, клієнтські сесії сайту, ручні зміни клієнта.

  • безповоротне видалення (товар, група, промокод) — лише адміністратор;
  • ручна зміна бонусів обмежена, не робить баланс відʼємним і пишеться в журнал;
  • блокування Telegram-профілю діє і в привʼязаному кабінеті сайту;
  • сторінка давнього замовлення на сайті має статус і кнопки, як у списку.
"""
import asyncio
import inspect
import logging
import secrets
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from fastapi.testclient import TestClient

from qa_common import Report, boot

directory = TemporaryDirectory(prefix="access-audit-")
app, Session, _bot = boot(str(Path(directory.name) / "access.db"))
c = TestClient(app)
r = Report("АУДИТ ДОСТУПІВ")

from shop import models as m  # noqa: E402


def login(name, password):
    response = c.post("/api/auth/login", json={"login": name, "password": password})
    return {"Authorization": "Bearer " + response.json()["access_token"]}


ADMIN = login("admin", "secret")
manager_password = "Qa-" + secrets.token_urlsafe(18)
created = c.post("/api/operators", headers=ADMIN,
                 json={"login": "qa-manager", "name": "QA", "password": manager_password, "role": "operator"})
r.check(created.status_code == 201, "адміністратор створює менеджера", created.text[:200])
MANAGER = login("qa-manager", manager_password)

# ------------------------------------------------------ безповоротні дії
category = c.post("/api/catalog/categories", headers=MANAGER, json={"name": "QA група"})
r.check(category.status_code in (200, 201), "менеджер створює категорію", category.text[:200])
category_id = category.json()["id"]
product = c.post("/api/catalog/products", headers=MANAGER,
                 json={"name": "QA товар", "price": "100", "stock": 1, "category_id": category_id})
r.check(product.status_code in (200, 201), "менеджер створює товар", product.text[:200])
product_id = product.json()["id"]
promo = c.post("/api/promos", headers=MANAGER, json={"code": "QAACCESS", "type": "percent", "value": "5"})
r.check(promo.status_code in (200, 201), "менеджер створює промокод", promo.text[:200])
promo_id = promo.json()["id"]

for path, label in [(f"/api/catalog/products/{product_id}/purge", "товар"),
                    (f"/api/catalog/categories/{category_id}/purge", "категорію"),
                    (f"/api/promos/{promo_id}/purge", "промокод")]:
    r.check(c.delete(path, headers=MANAGER).status_code == 403, f"менеджер не може стерти {label} назавжди")

r.check(c.delete(f"/api/catalog/products/{product_id}", headers=MANAGER).status_code == 204,
        "менеджер і далі приховує товар звичайним видаленням")
r.check(c.delete(f"/api/promos/{promo_id}", headers=MANAGER).status_code == 204,
        "менеджер і далі вимикає промокод")

records = []


class Capture(logging.Handler):
    def emit(self, record):
        records.append(record)


logging.getLogger().addHandler(Capture())
logging.getLogger().setLevel(logging.INFO)

r.check(c.delete(f"/api/catalog/products/{product_id}/purge", headers=ADMIN).status_code == 204,
        "адміністратор стирає товар назавжди")
r.check(c.delete(f"/api/promos/{promo_id}/purge", headers=ADMIN).status_code == 204,
        "адміністратор стирає промокод назавжди")
purged = c.delete(f"/api/catalog/categories/{category_id}/purge", headers=ADMIN)
r.check(purged.status_code == 200, "адміністратор стирає категорію назавжди", purged.text[:200])
purge_events = [x for x in records if getattr(x, "event", "") == "security.data.purged"]
r.check(len(purge_events) == 3 and all(getattr(x, "actor", "") == "admin" for x in purge_events),
        "кожне безповоротне видалення записане в журнал безпеки з автором", str(len(purge_events)))


# ------------------------------------------------------ ручні зміни клієнта
async def make_users():
    async with Session() as s:
        customer = m.User(tg_id=55501, first_name="QA", referral_code="QAREF1", bonus_balance=Decimal(10))
        blocked_tg = m.User(tg_id=55502, first_name="Blocked", referral_code="QAREF2", is_blocked=True)
        web_user = m.User(tg_id=-55503, first_name="Web", referral_code="QAREF3", bot_reachable=False)
        s.add_all([customer, blocked_tg, web_user])
        await s.commit()
        return customer.id, blocked_tg.id, web_user.id


customer_id, blocked_tg_id, web_user_id = asyncio.run(make_users())

too_long = c.patch(f"/api/customers/{customer_id}", headers=MANAGER,
                   json={"bonus_delta": "5", "bonus_reason": "x" * 65})
r.check(too_long.status_code == 422, "задовга причина бонусу — 422, а не 500 з бази", str(too_long.status_code))
huge = c.patch(f"/api/customers/{customer_id}", headers=MANAGER, json={"bonus_delta": "100000000000"})
r.check(huge.status_code == 422, "надвелика сума бонусу — 422, а не переповнення колонки", str(huge.status_code))
negative = c.patch(f"/api/customers/{customer_id}", headers=MANAGER, json={"bonus_delta": "-11"})
r.check(negative.status_code == 409, "списання понад баланс відхилено", negative.text[:200])
records.clear()
ok = c.patch(f"/api/customers/{customer_id}", headers=MANAGER, json={"bonus_delta": "-10", "is_blocked": True})
r.check(ok.status_code == 200 and Decimal(str(ok.json()["bonus_balance"])) == 0 and ok.json()["is_blocked"],
        "списання всього балансу й блокування проходять", ok.text[:200])
changed = [x for x in records if getattr(x, "event", "") == "security.customer.changed"]
r.check(len(changed) == 1 and getattr(changed[0], "actor", "") == "qa-manager"
        and "заблоковано" in getattr(changed[0], "reason", ""),
        "ручна зміна клієнта записана з автором і суттю змін")
records.clear()
c.patch(f"/api/customers/{customer_id}", headers=MANAGER, json={"is_blocked": True})
r.check(not [x for x in records if getattr(x, "event", "") == "security.customer.changed"],
        "повторне блокування вже заблокованого не засмічує журнал")


# ------------------------------------------------------ сайт: блокування
async def make_session():
    from api.routers.website_shop import _hash
    raw = secrets.token_urlsafe(48)
    async with Session() as s:
        account = m.WebsiteAccount(user_id=web_user_id, google_sub="qa-google", email="qa@example.com",
                                   linked_telegram_user_id=blocked_tg_id)
        s.add(account)
        await s.flush()
        s.add(m.WebsiteSession(account_id=account.id, token_hash=_hash(raw),
                               expires_at=datetime.now(timezone.utc) + timedelta(days=1)))
        await s.commit()
    return raw


from api.routers.website_shop import SESSION_NAME  # noqa: E402

raw = asyncio.run(make_session())
web = TestClient(app)
web.cookies.set(SESSION_NAME, raw)
profile = web.get("/api/web/profile")
r.check(profile.status_code == 403, "кабінет із привʼязаним заблокованим Telegram — 403", str(profile.status_code))

# ------------------------------------------------------ сайт: давнє замовлення
from api.routers import website_shop  # noqa: E402
from api.routers.shop import order_summary  # noqa: E402
from shop.entities import OrderStatus  # noqa: E402

source = inspect.getsource(website_shop.order_detail)
r.check("limit=60" not in source and "order_summary(row)" in source,
        "сторінка замовлення будує картку з самого замовлення, а не шукає його серед 60 останніх")
order = SimpleNamespace(
    id=7, status=OrderStatus.NEW, crm_status_id=None, crm_status_name=None, business_state=None,
    total=Decimal("100"), created_at=None, operator_name=None, tracking_number=None,
    completed_at=None, can_chat=True, chat_until=None, items=[], crm_synced_at=None,
)
try:
    card = order_summary(order)
    r.check(card["id"] == 7 and card["can_cancel"] is True and card["status"] == "new",
            "картка замовлення має статус і кнопку скасування")
except Exception as exc:  # noqa: BLE001
    r.check(False, "картка замовлення має статус і кнопку скасування", repr(exc))

raise SystemExit(1 if r.done() else 0)
