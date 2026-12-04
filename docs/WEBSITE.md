# Сайт Vapora

Публічний сайт магазину (назва Vapora; бот і Mini App лишаються ELFAR) — окремий React-застосунок `website/` на власному домені. Каталог, ціни, залишки,
замовлення, бонуси й менеджери — ті самі, що в боті й Mini App.

## Запуск

Сайт — сервіс `vapora-website` у `deploy/docker-compose.prod.yml` (статичні файли), API — спільний з ботом.
nginx ELFAR віддає домену сайту лише SPA та публічне API (`/api/public/*`, `/api/website/*`, `/media`);
панель, Mini App і решта `/api/*` на цьому домені закриті (404).

1. DNS: A-запис домену сайту (напр. `shop.example.com`) на IP сервера. Якщо домен за Cloudflare —
   на час видачі сертифіката «DNS only» (сіра хмарка) або правило, що пропускає
   `/.well-known/acme-challenge/` до origin без редиректу.
2. У `deploy/.env`: `SITE_DOMAIN=shop.example.com` (лише хост, без `https://`); для входу через Google —
   `ELFAR_GOOGLE_CLIENT_ID` (Google Cloud → Credentials → OAuth client ID, тип Web,
   Authorized JavaScript origins — `https://shop.example.com`).
3. `bash deploy/deploy.sh` — збирає й запускає `vapora-website`, рендерить nginx. Доки справжнього
   сертифіката немає, nginx отримує тимчасовий самопідписаний, тому старт nginx не ламається.
4. `bash deploy/site-cert.sh` (спершу можна `--staging`) — **окремий** сертифікат
   `/etc/letsencrypt/live/<SITE_DOMAIN>`. Сертифікат `elfar.pp.ua` не змінюється, тож збій DNS сайту
   не зламає його подовження, а перевірка ACCORD «сертифікат ELFAR не змінився» проходить.
   Подовжує його той самий `certbot renew` у promo-controller.
5. `python3 deploy/check-public-routes.py --site --external` — редирект на HTTPS, SPA (а не чужий upstream),
   `site-config`, закритий `/api/orders`.
6. Панель → Налаштування → «Сайт»: назва сайту (`site_name`, за замовчуванням Vapora), заголовок головної,
   графік, соцмережі, віковий діалог; «Реквізити продавця» обовʼязкові для юридичних сторінок.
   Тексти сторінок — Панель → «Документи».

Чого не робити:

- не додавати домен сайту в `MAIN_DOMAIN_ALIASES` і в `certbot-init.sh` — `domain_config.py` відмовить;
- не використовувати його як промо-домен (панель відхилить, `deploy.sh` зупиниться, якщо він є в `promo.d`)
  чи як домен ACCORD (`domain_config.py` звіряє з `accord-main.conf`);
- не перейменовувати сервіс `vapora-website`: імʼя зарезервоване в `shared-edge.sh`, щоб контейнер ACCORD
  не перехопив його в мережі `accord-shared-edge`.

`SITE_DOMAIN` — єдине джерело адреси сайту: з нього береться посилання «сайт» у Mini App і документах,
`TrustedHost` та обмеження кабінету/оформлення (POST з іншого домену — 403). Поле «Адреса сайту» в панелі
діє лише коли `SITE_DOMAIN` порожній; Client ID з панелі має пріоритет над `.env`.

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
