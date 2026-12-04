# Сайт Vapora

Публічний сайт магазину (назва Vapora; бот і Mini App лишаються ELFAR) — окремий React-застосунок `website/` на власному домені. Каталог, ціни, залишки,
замовлення, бонуси й менеджери — ті самі, що в боті й Mini App.

## Запуск

1. DNS домену сайту (напр. `shop.example.com`) — на сервер магазину.
2. У `.env`: `SITE_DOMAIN=shop.example.com`; для входу через Google — `ELFAR_GOOGLE_CLIENT_ID`
   (Google Cloud → Credentials → OAuth client ID, тип Web, Authorized JavaScript origins — `https://shop.example.com`).
3. `deploy/render-nginx.sh`, потім `deploy/certbot-init.sh` — сертифікат основного домену отримає домен сайту
   як додаткове імʼя.
4. `docker compose -f deploy/docker-compose.prod.yml up -d --build website nginx api`.
5. Панель → Налаштування → «Сайт»: заголовок головної, графік, соцмережі, віковий діалог; «Реквізити продавця»
   обовʼязкові для юридичних сторінок. Тексти сторінок — Панель → «Документи».

Адресу сайту й Client ID можна задати і в панелі («Сайт: домен і вхід», лише системний адміністратор) —
значення з панелі мають пріоритет над `.env`. Хост для `TrustedHost` береться з `SITE_DOMAIN`/`ELFAR_SITE_URL`.

## Маршрути

`/`, `/catalog`, `/catalog/{id}-{назва}`, `/product/{id}-{назва}`, `/search?q=`, `/favorites`, `/cart`,
`/checkout`, `/order/{id}`, `/login`, `/profile`, `/profile/orders`, `/profile/settings`, `/blog`, `/blog/{slug}`,
`/contacts`, `/about`, `/delivery`, `/payment`, `/returns`, `/offer`, `/terms`, `/privacy`, `/maintenance`.

## API

| Префікс | Призначення |
| --- | --- |
| `GET /api/public/site-config`, `/catalog`, `/products/{id}`, `/products/{id}/photo`, `/pages/{key}` | Публічні дані, кеш |
| `GET /api/public/blog`, `/api/public/blog/{slug}` | Опубліковані статті; стара адреса → `canonical_slug` |
| `/api/web/session`, `/auth/google`, `/auth/logout` | Сесія сайту (cookie `elfar_session`, CSRF `elfar_csrf`) |
| `/api/web/cart/check`, `/checkout/quote`, `/checkout`, `/checkout/status` | Кошик і оформлення |
| `/api/web/orders`, `/orders/{id}`, `/orders/{id}/cancel`, `/profile`, `/profile/link-code` | Кабінет |
| `/api/web/delivery/cities`, `/delivery/warehouses` | Довідник Нової пошти (без ключа — ручне введення) |
| `/api/blog/posts…`, `/api/documents…` | Панель (адміністратор) |
| `POST /api/shop/account/link/request` | Mini App: одноразовий код привʼязки (5 хв) |

## Безпека

- Кожен POST сайту перевіряє `Origin` (адреса сайту) і double-submit CSRF; сесія — httpOnly, `__Host-` на https.
- Гість — окремий користувач із відʼємним `tg_id`, бот йому не пише. Вхід через Google переносить гостьову
  історію в акаунт; чужі замовлення недоступні (тест `test_strangers_cannot_read_or_cancel_orders`).
- Markdown статей і документів рендериться без HTML; посилання — лише `https:`, `mailto:`, `tel:` і відносні.
- nginx на домені сайту пропускає лише `/api/public/`, `/api/web/`, `/media/`; CSP дозволяє тільки Google
  Identity Services.

## Тести

`backend/tests_pytest/test_website.py`, `website/tests/*.test.mjs` (DOM у jsdom + бюджет бандла),
`dashboard/tests/site-content.dom.mjs`. Локально: `npm test --prefix website`.
Розробка: `npm run dev --prefix website` (проксі `/api` і `/media` на `127.0.0.1:8000`).
