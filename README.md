# Vaporka / ELFar Shop

Інтернет-магазин із трьома входами для покупця і спільною панеллю керування:

| Каталог | Що це | Стек |
|---|---|---|
| `website/` | сайт [vapora.pp.ua](https://vapora.pp.ua): каталог, кошик, оформлення, кабінет | React + Vite |
| `miniapp/` | Telegram Mini App — та сама вітрина всередині Telegram | React + Vite |
| `backend/bot/` | Telegram-бот: каталог, оформлення, підтримка, сповіщення | aiogram 3 |
| `dashboard/` | панель менеджера: замовлення, каталог, клієнти, розсилки, аналітика | React |
| `backend/api/` | HTTP API для всіх клієнтів | FastAPI, Python 3.12 |
| `backend/shop/` | спільне ядро: моделі, репозиторій, бізнес-логіка | SQLAlchemy async, Alembic |
| `backend/scheduler/` | розклад: відкладені розсилки, бекапи, очищення даних | — |
| `deploy/` | production: Docker Compose, nginx, TLS, бекапи, staging-копія | Docker, systemd |
| `qa/` | браузерні перевірки й візуальні знімки | Playwright |

Що саме вміє кожна частина і чому вона влаштована саме так —
[docs/OVERVIEW_UA.md](docs/OVERVIEW_UA.md). Історія версій — у
[CHANGELOG.md](CHANGELOG.md).

## Швидкий старт (локально)

Потрібні Docker із Compose, для розробки фронтендів — Node 22.

```bash
cp .env.example .env    # заповніть BOT_TOKEN, ADMIN_IDS, паролі
docker compose up -d --build
docker compose exec bot python seed.py   # демо-каталог, за бажанням
```

- панель — `http://localhost`, логін і пароль з `.env`;
- API та його документація — `http://localhost:8000/docs`.

Фронтенд окремо, з гарячим перезавантаженням (API має бути запущене):

```bash
npm --prefix website install && npm --prefix website run dev
```

Те саме для `dashboard` і `miniapp`. Бекенд без Docker:

```bash
cd backend
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements-lock.txt
export PYTHONPATH=$PWD
alembic upgrade head
uvicorn api.main:app --reload --port 8000   # і в іншому терміналі: python -m bot
```

## Перевірки

Ті самі набори запускає CI (`.github/workflows/qa.yml`) на кожен PR.

```bash
cd backend && pip install -r requirements-qa.txt pytest pytest-asyncio
PYTHONPATH=. python -m pytest tests_pytest -q   # unit та API
bash qa/run_all.sh                              # сценарні перевірки бекенду
```

```bash
npm --prefix website test     # збірка, бюджети розміру, DOM-тести
npm --prefix dashboard test
```

Браузерні набори (потрібен `npm --prefix qa ci` і Chromium від Playwright):

```bash
npm --prefix qa test                 # усе
npm --prefix qa run test:vitals      # Core Web Vitals сайту
npm --prefix qa run test:visual      # візуальні знімки ключових сторінок
```

Як оновити еталонні знімки після навмисної зміни дизайну — у
[qa/README.md](qa/README.md#візуальні-знімки-сайту).

## Розгортання

| Документ | Про що |
|---|---|
| [docs/SERVER.md](docs/SERVER.md) | сервер з нуля: Ubuntu, Docker, перший запуск |
| [docs/DEPLOY.md](docs/DEPLOY.md) | покрокове розгортання й оновлення релізів |
| [docs/ENVIRONMENT.md](docs/ENVIRONMENT.md) | змінні оточення і де їх змінювати з панелі |
| [docs/STAGING.md](docs/STAGING.md) | staging-копія з даними без персональної інформації |
| [docs/WEBSITE.md](docs/WEBSITE.md) | сайт: SEO, prerender, відгуки, воронка |
| [docs/SECURITY.md](docs/SECURITY.md) | модель доступу, заголовки, секрети |
| [docs/DATA_LIFECYCLE.md](docs/DATA_LIFECYCLE.md) | що й скільки зберігається |
| [docs/MULTIBOT.md](docs/MULTIBOT.md) | кілька ботів на одну базу |
| [docs/SALESDRIVE.md](docs/SALESDRIVE.md) | інтеграція з CRM |
| [docs/PROMO_PAGES.md](docs/PROMO_PAGES.md) | промо-сторінки на окремих доменах |

## Як вносити зміни

- Гілка від `main`, PR із зеленим CI.
- Зміна схеми бази — лише міграцією Alembic; CI перевіряє `alembic check`.
- Новий запис про реліз додається **згори** в [CHANGELOG.md](CHANGELOG.md),
  а не в цей файл.
- Змінили вигляд сайту навмисно — оновіть еталонні знімки в тому ж PR.
