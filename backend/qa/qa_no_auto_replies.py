"""Автовідповідей немає: кожне питання доходить до менеджера, бот у групах мовчить.

Автовідповіді (FAQ) прибрано з ботів і панелі. Тест перевіряє реальні
маршрути: приватне повідомлення, активне звернення в підтримку, групу,
а також API налаштувань без колишніх перемикачів.
"""
from qa_paths import qa_db_path
import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
import importlib.util
import httpx
from qa_common import boot, Report, seed_operators
app, Session, bot = boot(qa_db_path('qa_no_auto_replies.db'))
from api.auth import create_token
from shop.entities import OperatorRole, Order, OrderLine
from shop.repo.sql import SqlRepository
from shop.services import support_chat
from shop.services.shop_settings import ShopSettings
from bot import middlewares
from bot.handlers import chat
from decimal import Decimal

report = Report('БЕЗ АВТОВІДПОВІДЕЙ')
KEYS = ('auto_replies_enabled', 'faq_private_enabled', 'faq_support_enabled',
        'faq_public_enabled', 'faq_admin_chat_enabled')


class Message:
    def __init__(self, text):
        self.text = text; self.caption = None; self.message_id = 99
        self.reply_to_message = None; self.replies = []; self.bot = bot

    async def answer(self, text, **kwargs):
        self.replies.append(text); return SimpleNamespace(message_id=100)


class State:
    async def get_state(self): return None


async def main():
    report.check(importlib.util.find_spec('bot.faq') is None, 'модуля FAQ більше немає')
    report.check(not any(k in ShopSettings.__annotations__ for k in KEYS),
                 'перемикачів автовідповідей немає в налаштуваннях магазину')
    async with Session() as session:
        repo = SqlRepository(session)
        await seed_operators(repo, {5: ('adminshop', 'A', OperatorRole.ADMIN)})
        user = await repo.create_user(tg_id=721, username='qa', first_name='QA', referrer_id=None)
        group = await (repo.create_brand if hasattr(repo, 'create_brand') else repo.create_category)({'name': 'QA', 'is_active': True})
        group_key = 'brand_id' if hasattr(repo, 'create_brand') else 'category_id'
        product = await repo.create_product({group_key: group.id, 'name': 'QA', 'price': Decimal(10), 'stock': 5, 'is_active': True})
        order = await repo.create_order(Order(id=0, user_id=user.id, subtotal=Decimal(10), total=Decimal(10), discount=Decimal(0), bonus_used=Decimal(0), promo_code_id=None, payment_method='cod', contact_name='QA', contact_phone='+380671234567'), [OrderLine(product_id=product.id, name='QA', price=Decimal(10), qty=1)])

        # Типові питання, на які раніше відповідав бот, тепер ідуть менеджеру замовлення.
        for text in ('Як оплатити?', 'Яка доставка?', 'Привіт', 'Скільки коштує?'):
            message = Message(text)
            await chat.incoming(message, repo=repo, user=user, state=State())
            report.check(len(message.replies) == 1 and 'Передали менеджеру' in message.replies[0],
                         f'приватне «{text}» передано менеджеру', message.replies)
        texts = [item.text for item in await repo.list_order_messages(order.id)]
        report.check(all(t in texts for t in ('Як оплатити?', 'Яка доставка?')),
                     'повідомлення збережені в чаті замовлення')

        # Повідомлення про оплату лишається з поясненням, що оплату звірять.
        message = Message('Оплатив, ось квитанція')
        await chat.incoming(message, repo=repo, user=user, state=State())
        report.check(message.replies and 'звірить надходження' in message.replies[0],
                     'про оплату — передано менеджеру з поясненням', message.replies)

        # Активне звернення: жодної відповіді від бота, лише підтвердження.
        thread, _ = await support_chat.start(repo, user.id)
        message = Message('Яка доставка?')
        await chat.incoming(message, repo=repo, user=user, state=State())
        report.check(message.replies == ['Передали в підтримку. Менеджер відповість у цьому чаті.'],
                     'у підтримці бот лише підтверджує передачу', message.replies)
        history = await repo.list_support_messages(thread.id, limit=50)
        report.check([m.text for m in history if m.direction == 'in'] == ['Яка доставка?'],
                     'питання збережене в історії звернення')
        report.check(not any(m.direction == 'out' for m in history),
                     'у підтримці немає вихідних повідомлень від бота')

        # Групи: ні ключові слова, ні пряма згадка не отримують відповіді.
        @asynccontextmanager
        async def open_fake(): yield repo
        original = middlewares.open_repo; middlewares.open_repo = open_fake
        try:
            from aiogram.types import Message as TgMessage
            for text in ('яка доставка?', '@elfar1_bot як оплатити?', '@elfar1_bot незрозуміле питання', 'привіт'):
                event = TgMessage.model_validate({'message_id': 1, 'date': 1, 'chat': {'id': -100333, 'type': 'supergroup'}, 'from': {'id': 721, 'is_bot': False, 'first_name': 'QA'}, 'text': text})
                sent = []

                async def capture(*args, **kwargs):
                    sent.append(args)
                object.__setattr__(event, 'answer', capture)

                async def forbidden(event, data): raise AssertionError('Public update reached private handler')
                result = await middlewares.PrivateOnlyMiddleware()(forbidden, event, {})
                report.check(result is None and not sent, f'група мовчить: {text}', sent)
        finally:
            middlewares.open_repo = original

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://qa') as client:
        admin = {'Authorization': f'Bearer {create_token("adminshop", OperatorRole.ADMIN, 5, "A")}'}
        response = await client.get('/api/settings', headers=admin)
        report.check(response.status_code == 200 and not any(k in response.json() for k in KEYS),
                     'API налаштувань не віддає перемикачів автовідповідей')
        response = await client.put('/api/settings', json={'auto_replies_enabled': True}, headers=admin)
        report.check(response.status_code == 422, 'увімкнути автовідповіді через API неможливо', response.status_code)

asyncio.run(main())
raise SystemExit(bool(report.done()))
