# Сайт Vaporka

Публічний сайт магазину (назва Vaporka; бот і Mini App лишаються ELFAR) — окремий React-застосунок `website/` на власному домені. Каталог, ціни, залишки,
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
   **Або Cloudflare Origin CA — так само, як підключено ACCORD.** Cloudflare → домен сайту → SSL/TLS →
   Origin Server → Create Certificate (RSA, hostnames `vapora.pp.ua` і `*.vapora.pp.ua`). Збережіть
   сертифікат і ключ на сервері:
   ```bash
   sudo install -d -m 700 /etc/vapora/tls
   sudo nano /etc/vapora/tls/origin.pem   # Origin Certificate
   sudo nano /etc/vapora/tls/origin.key   # Private Key
   sudo chmod 600 /etc/vapora/tls/origin.key
   sudo bash deploy/site-cert.sh --origin
   ```
   Скрипт перевіряє пару ключ/сертифікат, підпис Cloudflare Origin CA (`deploy/tls/`), домен і строк,
   а вже потім кладе файли й перезавантажує nginx (лише після `nginx -t`). Origin CA довіряє тільки
   Cloudflare: проксі (помаранчева хмарка) обовʼязковий, SSL/TLS → **Full (strict)**. Подовжувати не
   треба. Повернутися на Let's Encrypt: `site-cert.sh --replace-origin`.
5. `python3 deploy/check-public-routes.py --site --external` — редирект на HTTPS, SPA (а не чужий upstream),
   `site-config`, закритий `/api/orders`.
6. Панель → Налаштування → «Сайт»: назва сайту (`site_name`, за замовчуванням Vaporka), заголовок головної,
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

## Каталог на сайті й у Mini App

Один каталог, два канали. У категорії й субкатегорії є «Показувати на сайті» та «Показувати в Mini App і
боті» (`show_on_site`, `show_in_miniapp`). Вимкнений канал ховає там групу і всі її товари — у списках,
картці, кошику й оформленні (`_published(channel)` у `shop/repo/sql/_common.py`, `Product.published_in`).

На сайт додатково потрапляє лише готова картка (`shop/services/product_quality.py`): назва від 3 символів,
ціна, фото, опис від 80 символів, категорія чи субкатегорія. Чого бракує — `site_issues` у відповіді панелі;
фільтр `inventory=attention` і `GET /api/catalog/products/quality` дають список і лічильник «Потребує уваги».

## SEO

Як у ACCORD NICHE (`shop/services/seo.py`, `api/routers/seo.py`, серверний блок сайту в
`deploy/domain_config.py`):

- `index.html` містить SSI-include `/__seo_head`; nginx передає адресу в `X-Site-Path`, API віддає title,
  description, robots, canonical, Open Graph і JSON-LD. Якщо API не відповів — лишаються типові теги;
- другий SSI-include `/__seo_body` у `#root` — HTML сторінки до JavaScript (`shop/services/seo_body.py`):
  головна (hero, категорії, асортимент), каталог, категорія, субкатегорія (крихти, h1, товари, номери
  сторінок, текст групи), товар (крихти, фото з розмірами, ціна, наявність, опис), контакти з питаннями й
  усі документи. Внизу кожної — посилання на інформаційні сторінки й позначка 18+. Дані та підписи ті самі,
  що в React, тож окремого вмісту для роботів немає. React під час запуску замінює вміст `#root`, вікно
  підтвердження віку працює як і раніше. Блог, кабінет, кошик і пошук HTML до JavaScript не мають;
- **title і description** (`shop/services/seo_text.py`) складаються лише із завершених фраз і ніколи не
  обриваються трикрапкою: якщо варіант задовгий, береться коротший (без «купити», ціни чи назви магазину).
  Назва товару лишається повною, навіть коли сама довша за орієнтир 70 символів. «Купити за …» — тільки
  для наявного товару; для відсутнього діє «немає в наявності», а власні SEO-поля зі словами «купити»,
  «замовити» тимчасово не застосовуються. `og:title`, `og:description` і `og:url` дорівнюють
  title, description і canonical;
- **сторінки списків** `?page=2`, `?page=3`… — у каталогу, категорій і субкатегорій, по 24 товари
  (`PAGE_SIZE` у `seo.py` і `shop.jsx`), наявні першими. Кожна має власні title, description і canonical на
  себе; навігація — звичайні `<a href>`, працює без JavaScript, «Показати ще» лишилась. `?page=1` і
  порожній номер → 301 на адресу без параметра, неіснуючий номер → 404. Разом із фільтром, пошуком чи
  сортуванням номер не використовується. У sitemap — лише перші сторінки;
- `auth_request /__page_exists`: невідома сторінка — HTTP 404 з тим самим SPA (без «м'яких» 404);
- `/sitemap.xml` і `/robots.txt` будує API. Canonical і sitemap — від `https://SITE_DOMAIN`;
- товар `/product/<id>-<slug>`, категорія `/catalog/<id>-<slug>`; slug — транслітерація назви (та сама
  функція в `website/src/core.js` і `seo.slugify`), тож зміна назви не ламає старі посилання;
- кошик, оформлення, замовлення, кабінет, вхід, пошук, обране — `noindex`. У `robots.txt` їх
  навмисно немає: заборонену сторінку Google не читає, тож і `noindex` на ній не бачить. JSON
  `/api/public/` теж має `X-Robots-Tag: noindex`;
- `www.<SITE_DOMAIN>` — лише 308 на голий домен (один canonical).

Паритет з ACCORD (1.93.0):

- **теги:** `hreflang` `uk` і `x-default`,
  `<link rel="alternate" type="application/rss+xml">` на всіх сторінках, поки блог увімкнено,
  `product:condition`, `article:modified_time` / `article:section`;
- **JSON-LD:** головна — `Organization` (`@id …/#organization`) і `WebSite` (`@id …/#website`, `inLanguage`,
  `publisher`, `SearchAction` з `EntryPoint`); товар — `@id …#product`, `url`, продавець посилається на ту
  саму організацію; категорія — `CollectionPage` з `ItemList` (товари цієї сторінки списку); стаття — повний
  `BlogPosting`: `@id`, `url`, `mainEntityOfPage`, `inLanguage`, `wordCount`, `isPartOf` Blog, автор
  `Person` (або `Organization` для «Редакції…»), `keywords` з ключового слова, `dateModified` не раніше
  публікації; на сторінках — хлібні крихти;
- **пошук у списках** (`/catalog?q=`, `/blog?q=`) — `noindex` без canonical; фільтри й сортування
  мають canonical на сам список;
- **стаття:** у панелі поля «Ключове слово» і «Не індексувати». Неіндексована стаття відкривається за
  посиланням (`noindex, follow`), але її немає в sitemap, RSS та IndexNow. Міграція `a1d4e8b2c6f3`;
- **sitemap:** `/sitemap.xml` — індекс розділів `/sitemap-pages.xml` (головна, каталог, блог, контакти,
  документи, категорії з товарами), `/sitemap-products.xml` (із фото), `/sitemap-blog.xml` (лише коли блог
  увімкнено). `lastmod` — повний ISO-час. Кеш у процесі API: скидається при будь-якій зміні каталогу чи
  статті, зміні домену/назви/блогу, а спливає не пізніше 10 хв або в момент виходу наступної
  запланованої статті. `ETag` + `304`. Інші `/sitemap*.xml` — 404;
- **RSS блогу:** `/blog/rss.xml` (RSS 2.0, 30 останніх статей, `media:content` з обкладинкою);
- **IndexNow** (Bing, Yandex, Seznam, Naver): Налаштування → Змінні оточення → Сайт → «Ключ IndexNow» →
  «Згенерувати на сервері» → «Застосувати зараз». Ключ публікується на `https://<SITE_DOMAIN>/<ключ>.txt`.
  Збереження товару (видимого на сайті або щойно прихованого), залишку чи статті ставить адресу в чергу;
  за 5 с черга йде одним запитом разом із `sitemap.xml`. Статті, що вийшли за розкладом, оголошує
  планувальник (раз на хвилину). Збої лише пишуться в журнал. Google IndexNow не читає — для нього
  sitemap у Search Console.
- `/llms.txt` ([llmstxt.org](https://llmstxt.org)) — Markdown для ШІ-агентів: опис магазину, категорії з товарами,
  документи й останні статті. Будується разом із sitemap (той самий кеш і ETag). Файл, якого немає
  (`/.well-known/…`, `/favicon.png`), статика сайту віддає з 404, а не `index.html` з 200.
- Фото карток: `srcset` 320/480/640/960/1600 і `sizes`, що повторюють сітку `styles.css`; перший ряд
  головної й каталогу вантажиться без `lazy` з `fetchpriority=high` (LCP).

Не перенесено з ACCORD: фід Google Merchant Center — правила Google Shopping забороняють рекламу
електронних сигарет, рідин і комплектуючих, тож фід для Vaporka буде відхилено (а акаунт ризикує
блокуванням). `rel=prev/next` не додаємо: Google його не використовує. Логотип в
`Organization` зʼявиться, коли в `website/public` буде растровий `logo.png` (Google вимагає ≥112 px).

### Google Search Console

- Домен за Cloudflare підтверджують TXT-записом `google-site-verification` у Cloudflare → DNS (ресурс типу
  «Домен»). Запис не видаляйте: без нього доступ зникне. NS делеговано на Cloudflare, тож записи в кабінеті
  реєстратора не діють. HTML-тег у панелі потрібен лише для ресурсу «Префікс URL».
- Що саме в індексі, показує тільки Search Console → «Сторінки». Куди робот уже заходив — журнал nginx
  (з каталогу `deploy`; у кожному рядку кількість, код і адреса):

  ```bash
  docker compose -f docker-compose.prod.yml logs --no-log-prefix nginx | grep Googlebot \
    | awk '{print $9, $7}' | sort | uniq -c | sort -rn | head -50
  ```

  Назву Googlebot може підставити будь-хто, тож це орієнтир, а не доказ.

Після деплою: `curl -s https://<SITE_DOMAIN>/product/<id> | grep canonical`, Search Console → «Файли
Sitemap» → `https://<SITE_DOMAIN>/sitemap.xml` (лише індекс — розділи Google знайде сам), Bing Webmaster
Tools → той самий sitemap.

### Перевірка robots.txt за Cloudflare

[Bot Preference Sync](https://developers.cloudflare.com/bots/additional-configurations/managed-robots-txt/)
може додати власні групи й Content-Signal перед відповіддю сервера з кодом 200.
Не копіюйте їх у шаблон Nginx. Перевіряйте обидва домени окремо.

- На `PUBLIC_URL` Nginx повертає `text/plain` з обмеженням для `/api/`. HTML панелі й Mini App
  містять HTTP-заголовок `X-Robots-Tag: noindex, nofollow`. Сторінки доступні для обходу,
  щоб пошуковики могли прочитати цей заголовок.
- На `SITE_DOMAIN` мають залишитися правила магазину, дозвіл для `/api/public/`
  та точна адреса карти сайту. Для [staging](STAGING.md) очікується заборона обходу без карти сайту.

З каталогу `deploy` запустіть `python3 check-public-routes.py --external` для панелі
та `python3 check-public-routes.py --external --site` для сайту. Без `--external`
запити йдуть до локального Nginx. Якщо після деплою тільки зовнішня відповідь містить старий
HTML, перевірте кеш Cloudflare для конкретного URL `/robots.txt`.

## Продажі: відгуки, «з цим купують», воронка

`api/routers/storefront.py`, `shop/services/storefront_growth.py`, на сайті `website/src/rating.jsx`
(зірки під назвою товару) і `website/src/growth.jsx` (окремий шматок: список відгуків, форма, рекомендації).

- **Відгуки.** Залишити можна лише про товар з власного отриманого замовлення (статус «Виконано» або
  продаж за CRM, до 180 днів) — у кабінеті, блок «Оцініть покупки». Один відгук на товар у замовленні.
  На сайті — після публікації в панелі (`Сайт → Відгуки`, доступно всій команді); там же відповідь магазину.
  Схвалені відгуки дають `AggregateRating` і `Review` у JSON-LD товару; без відгуків рейтингу в розмітці немає.
- **З цим купують.** `GET /api/public/related?ids=…` — товари з тих самих не скасованих замовлень за рік,
  пара має трапитися щонайменше у двох замовленнях; лише те, що зараз продається й є в наявності.
  На сторінці товару — «З цим купують» і «Схожі позиції» (та сама субкатегорія, близька ціна); у кошику —
  «Додайте до замовлення».
- **Воронка.** Кроки `visit → view_item → add_to_cart → begin_checkout → purchase` (`website/src/funnel.js`)
  надсилаються на `POST /api/public/funnel` без cookies: id вкладки в `sessionStorage`, сервер зберігає
  лише хеш id з датою й секретом (між днями не зіставити), джерело — utm_source чи домен реферера.
  Global Privacy Control / Do Not Track — нічого не надсилається. Звіт: `Сайт → Воронка продажів`
  (адміністратори). Дані старші за 400 днів прибирає планувальник.
  - Mini App шле ті самі кроки з `channel: "miniapp"` (`miniapp/src/funnel.js`), сайт — `channel: "site"`.
    Звіт перемикається між каналами.
  - Крок `field_error` з `field` — назва поля, на якому покупець отримав помилку при оформленні
    (`surname`, `name`, `phone`, `city`, `address`, `street`, `house`, `age`, `terms`; спільні для обох
    каналів). Вміст поля не надсилається; невідому назву сервер відхиляє.
  - У звіті також таблиця способів оплати за каналом: скільки замовлень доведено до оплати чи
    відправлення, скільки скасовано (дані замовлень, не воронки).
- Google Shopping / Merchant Center для цих товарів не підходять (політика Google щодо електронних
  сигарет), тож товарні фіди не робимо.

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
| `GET /api/public/related?ids=`, `/products/{id}/reviews`; `POST /api/public/funnel` | «З цим купують», схвалені відгуки, крок воронки (без cookies) |
| `GET /api/web/reviews/pending`, `GET`/`POST /api/web/reviews` | Кабінет: товари для оцінки, мої відгуки, новий відгук (CSRF) |
| `/api/storefront/reviews…` (команда), `/api/storefront/funnel` (адміністратор) | Панель: модерація відгуків, звіт воронки |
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
