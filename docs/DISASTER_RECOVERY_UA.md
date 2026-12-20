# Відновлення після втрати сервера

Що робити, якщо VPS зник: диск помер, провайдер заблокував акаунт, сервер зламали.
Мета — магазин знову приймає замовлення **за 2–4 години**, втрата даних — **не більше ніж за 6 годин**.

> Сервер спільний з ACCORD NICHE (див. [SHARED_SERVER_ACCORD_UA.md](SHARED_SERVER_ACCORD_UA.md)).
> Цей план відновлює ELFAR/Vapora. ACCORD відновлюється за власним планом **на тому ж новому сервері**,
> бо nginx ELFAR — спільна точка входу для обох.

## Що де зберігається

| Дані | Де на сервері | Копія поза сервером | Як часто |
|---|---|---|---|
| База (замовлення, клієнти, товари, налаштування) | том `pgdata` → дампи в `deploy/data/backups/` | сховище S3 (R2/B2), зашифровано, `db/` | дамп — щодня за розкладом із панелі; відправка — кожні 6 год |
| Фото товарів, блогу, розсилок | `deploy/data/media/` | те саме сховище, `media/` (дзеркало + кошик видаленого) | кожні 6 год |
| Код | GitHub `CraftRom/vapeshop` | — | при кожному злитті |
| Секрети: `.env`, `deploy/data/env/` | лише на сервері | **ваш менеджер паролів** (вручну) | після кожної зміни |
| Сертифікат сайту (Cloudflare Origin CA) | `/etc/vapora/tls/` | випускається наново в Cloudflare | — |
| Let's Encrypt для основного домену | том `certbot-conf` | випускається наново | — |

**Поза сервером обовʼязково мають бути:** `.env` і `OFFSITE_PASSWORD` (пароль шифрування копій).
Без `OFFSITE_PASSWORD` зашифровані копії не прочитати нікому, зокрема й вам.

## Налаштування копії поза сервером (один раз)

1. Створіть бакет у Cloudflare R2 (R2 → Create bucket, напр. `vapora-backups`) і API-токен з правом
   *Object Read & Write* лише на цей бакет. Або Backblaze B2 — бакет і Application Key.
2. Згенеруйте пароль шифрування: `openssl rand -base64 32`. Збережіть його в менеджері паролів **до** того, як впишете в `.env`.
3. У `/opt/elfar/.env`:
   ```
   OPS_ALERT_CHAT_ID=-100…          # група для технічних сповіщень (або порожньо — ADMIN_CHAT_ID)
   OFFSITE_S3_PROVIDER=Cloudflare   # Backblaze для B2
   OFFSITE_S3_ENDPOINT=https://<account-id>.r2.cloudflarestorage.com
   OFFSITE_S3_BUCKET=vapora-backups
   OFFSITE_S3_ACCESS_KEY_ID=…
   OFFSITE_S3_SECRET_ACCESS_KEY=…
   OFFSITE_PASSWORD=…
   OFFSITE_KEEP_DAYS=30
   ```
4. Перевірка від root:
   ```bash
   cd /opt/elfar/deploy
   ./offsite-backup.sh                 # відправити зараз
   ./offsite-backup.sh --list          # що лежить у сховищі
   ./restore-check.sh --offsite        # завантажити, розшифрувати й розгорнути в тимчасову БД
   systemctl list-timers 'vapora-*'    # таймери увімкнені (їх ставить bootstrap.sh)
   ```

Далі все автоматично: `vapora-offsite-backup.timer` кожні 6 год, `vapora-restore-check.timer` 1-го числа щомісяця.
Якщо копія не пішла, у сховищі немає свіжого дампу або відновлення не вдалося, прийде повідомлення в Telegram.
Журнал: `journalctl -u vapora-offsite-backup -u vapora-restore-check --since -2d`.

## Відновлення на новому сервері

Час кожного кроку орієнтовний.

1. **Новий VPS (15 хв).** Ubuntu 24.04, ≥ 4 ГБ RAM (два магазини). Запишіть IP.
2. **Код і секрети (10 хв).**
   ```bash
   git clone https://github.com/CraftRom/vapeshop /opt/elfar
   # .env — з менеджера паролів
   install -m 600 /dev/stdin /opt/elfar/.env   # вставити вміст, Ctrl-D
   ```
3. **Розгортання (20–30 хв).** `sudo bash /opt/elfar/deploy/bootstrap.sh`. Скрипт ставить Docker, користувача `shop`,
   systemd-юніти (зокрема таймери надійності) і піднімає порожній стек.
4. **Дані (10–20 хв).**
   ```bash
   cd /opt/elfar/deploy
   ./offsite-backup.sh --fetch /tmp/restore          # друкує шлях до найновішого дампу
   ./restore.sh /tmp/restore/elfar-….dump            # відповісти yes
   ./offsite-backup.sh --fetch-media                 # фото товарів і блогу в data/media
   chown -R shop:shop data/media
   ```
5. **Сертифікати (10 хв).**
   - Сайт Vapora (за Cloudflare): Cloudflare → SSL/TLS → Origin Server → Create certificate для `vapora.pp.ua, *.vapora.pp.ua`;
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
9. **Після.** Змінити токени, які могли витекти зі старого сервера (якщо його зламали): `BOT_TOKEN`
   (@BotFather → Revoke), ключі SalesDrive, Nova Poshta, Google OAuth, S3-ключі сховища, паролі панелі.

## Моніторинг і автоматика

| Що | Де | Що робить |
|---|---|---|
| `vapora-autoheal.timer` | сервер, щохвилини | перезапускає контейнери в стані *unhealthy* (Docker сам їх не перезапускає), не частіше ніж раз на 5 хв і до 3 разів на годину, далі лише сповіщення |
| healthcheck у compose | api, bot, scheduler, maintenance, db, redis, статика | bot і scheduler — за свіжістю heartbeat, тож видно й зависання, а не лише падіння |
| `.github/workflows/uptime.yml` | сервери GitHub, кожні 10 хв | головна, каталог, налаштування, robots, sitemap, строк TLS. У Telegram — лише коли сайт падає й коли піднімається (секрети `UPTIME_TELEGRAM_BOT_TOKEN`, `UPTIME_TELEGRAM_CHAT_ID`) |
| Журнал вітрини | панель → Журнали | помилки JS із браузерів покупців сайту (`channel=site`) і Mini App |

## Резервний сервер (рекомендація)

Найдешевше: тримати не працюючий сервер, а **перевірений сценарій** вище. Раз на квартал прогнати кроки 1–4
на дешевому тимчасовому VPS (погодинна оплата) і записати фактичний час. Якщо колись знадобиться відновлення
за хвилини, а не години, — тоді вже окремий постійний VPS з потоковою реплікацією Postgres.
