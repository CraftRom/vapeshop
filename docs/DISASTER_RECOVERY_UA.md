# Відновлення після втрати сервера

Що робити, якщо VPS зник: диск помер, провайдер заблокував акаунт, сервер зламали.
Мета — магазин знову приймає замовлення **за 2–4 години**.

> Сервер спільний з ACCORD NICHE (див. [SHARED_SERVER_ACCORD_UA.md](SHARED_SERVER_ACCORD_UA.md)).
> Цей план відновлює ELFAR/Vaporka. ACCORD відновлюється за власним планом **на тому ж новому сервері**,
> бо nginx ELFAR — спільна точка входу для обох.

> **Копія даних за межами сервера буде налаштована окремо.** Доки її немає, відновити замовлення
> й фото після втрати диска можна лише з копії, яку ви зробили самі (див. «Бекапи» в [DEPLOY.md](DEPLOY.md)).

## Що де зберігається

| Дані | Де на сервері | Як часто |
|---|---|---|
| База (замовлення, клієнти, товари, налаштування) | том `pgdata` → дампи в `deploy/data/backups/` | щодня за розкладом із панелі |
| Фото товарів, блогу, розсилок | `deploy/data/media/` | — |
| Код | GitHub `CraftRom/vapeshop` | при кожному злитті |
| Секрети: `.env`, `deploy/data/env/` | лише на сервері; копію тримайте в менеджері паролів | після кожної зміни |
| Сертифікат сайту (Cloudflare Origin CA) | `/etc/vapora/tls/` | випускається наново в Cloudflare |
| Let's Encrypt для основного домену | том `certbot-conf` | випускається наново |

Щомісяця `vapora-restore-check.timer` розгортає найновіший дамп у тимчасову БД і перевіряє, що він
відновлюється (таблиці, ревізія міграцій, товари). Збій — повідомлення в групу `ADMIN_CHAT_ID`.
Вручну: `sudo /opt/elfar/deploy/restore-check.sh`. Журнал: `journalctl -u vapora-restore-check --since -40d`.

## Відновлення на новому сервері

Час кожного кроку орієнтовний.

1. **Новий VPS (15 хв).** Ubuntu 24.04, ≥ 4 ГБ RAM (два магазини). Запишіть IP.
2. **Код і секрети (10 хв).**
   ```bash
   git clone https://github.com/CraftRom/vapeshop /opt/elfar
   install -m 600 /dev/stdin /opt/elfar/.env   # вставити вміст .env з менеджера паролів, Ctrl-D
   ```
3. **Розгортання (20–30 хв).** `sudo bash /opt/elfar/deploy/bootstrap.sh`. Скрипт ставить Docker, користувача `shop`,
   systemd-юніти (зокрема таймери надійності) і піднімає порожній стек.
4. **Дані (10–20 хв).** Скопіюйте на сервер дамп і фото з вашої копії, потім:
   ```bash
   cd /opt/elfar/deploy
   ./restore-check.sh /шлях/до/elfar-….dump     # переконатися, що дамп цілий
   ./restore.sh /шлях/до/elfar-….dump           # відповісти yes
   rsync -a /шлях/до/media/ data/media/ && chown -R shop:shop data/media
   ```
5. **Сертифікати (10 хв).**
   - Сайт Vaporka (за Cloudflare): Cloudflare → SSL/TLS → Origin Server → Create certificate для `vapora.pp.ua, *.vapora.pp.ua`;
     покласти в `/etc/vapora/tls/origin.pem` і `origin.key`, потім `./site-cert.sh --origin`.
   - Основний домен: `./certbot-init.sh` (після кроку 6, коли DNS уже вказує на новий IP).
6. **DNS (5 хв + поширення).** Cloudflare → DNS: змінити A-записи `vapora.pp.ua`, основного домену й доменів ACCORD
   на новий IP. Записи за проксі (помаранчева хмарка) переключаються за хвилини.
7. **ACCORD (за його планом).** Відновити `/opt/accord-niche` і запустити `connect_elfar_edge.py`: він підключить
   ACCORD до nginx ELFAR (мережа `accord-shared-edge`, файл `nginx/accord-main.conf`).
8. **Перевірка (10 хв).**
   ```bash
   bash deploy/deploy.sh                                   # повний деплой з перевірками
   python3 deploy/check-public-routes.py --external --site # сайт відповідає ззовні
   ```
   Тестове замовлення на сайті й у Mini App, вхід у панель, повідомлення бота в групі замовлень.
   GitHub Actions → *Uptime* → *Run workflow* — моніторинг має показати зелений статус.
9. **Після.** Якщо старий сервер зламали — змінити токени, які могли витекти: `BOT_TOKEN`
   (@BotFather → Revoke), ключі SalesDrive, Nova Poshta, Google OAuth, паролі панелі.

## Моніторинг і автоматика

| Що | Де | Що робить |
|---|---|---|
| `vapora-autoheal.timer` | сервер, щохвилини | перезапускає контейнери в стані *unhealthy* (Docker сам їх не перезапускає), не частіше ніж раз на 5 хв і до 3 разів на годину, далі лише сповіщення |
| healthcheck у compose | api, bot, scheduler, maintenance, db, redis, статика | bot і scheduler — за свіжістю heartbeat, тож видно й зависання, а не лише падіння |
| `.github/workflows/uptime.yml` | сервери GitHub, кожні 10 хв | головна, каталог, налаштування, robots, sitemap, строк TLS. У Telegram — лише коли сайт падає й коли піднімається (секрети `UPTIME_TELEGRAM_BOT_TOKEN`, `UPTIME_TELEGRAM_CHAT_ID`) |
| Журнал вітрини | панель → Журнали | помилки JS із браузерів покупців сайту (`channel=site`) і Mini App |

## Резервний сервер (рекомендація)

Найдешевше: тримати не працюючий сервер, а **перевірений сценарій** вище. Раз на квартал прогнати кроки 1–4
на дешевому тимчасовому VPS (погодинна оплата) і записати фактичний час.
