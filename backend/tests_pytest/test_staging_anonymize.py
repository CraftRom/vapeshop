"""Staging copy: every text column is either anonymized or kept on purpose.

A new column that may hold a name, phone, message or secret must not slip into
staging dumps unnoticed: the test fails until the column is either handled in
deploy/staging/anonymize.sql or listed in deploy/staging/keep_columns.txt.

With QA_POSTGRES_BIN (as in CI) the SQL also runs against a real PostgreSQL:
schema from migrations, production-like rows, anonymize.sql, then verify.sql.
"""
import os
from pathlib import Path
import re
import subprocess

import pytest
from sqlalchemy import JSON, LargeBinary, String, Text

from shop import models as m

ROOT = Path(__file__).resolve().parents[2]
STAGING = ROOT / 'deploy' / 'staging'
BACKEND = ROOT / 'backend'
POSTGRES_BIN = os.environ.get('QA_POSTGRES_BIN')
TEXTUAL = (String, Text, JSON, LargeBinary)
# Not text, but identify a person in Telegram.
IDENTIFYING = {('users', 'tg_id'), ('broadcast_deliveries', 'tg_id'), ('review_invites', 'tg_id')}


def statements(sql):
    sql = re.sub(r'--[^\n]*', '', sql)
    return [s.strip() for s in sql.split(';') if s.strip()]


def covered_columns():
    covered, whole = {}, set()
    for stmt in statements((STAGING / 'anonymize.sql').read_text(encoding='utf-8')):
        match = re.match(r'(UPDATE|DELETE FROM)\s+(\w+)', stmt, re.I)
        if not match:
            continue
        verb, table = match.group(1).upper(), match.group(2)
        if verb == 'DELETE FROM' and not re.search(r'\bWHERE\b', stmt, re.I):
            whole.add(table)
            continue
        # UPDATE: assigned columns; DELETE ... WHERE: columns the filter reads.
        pattern = r'\b(\w+)\s*=' if verb == 'UPDATE' else r'\b(\w+)\b'
        covered.setdefault(table, set()).update(re.findall(pattern, stmt))
    return covered, whole


def kept_columns():
    kept = set()
    for line in (STAGING / 'keep_columns.txt').read_text(encoding='utf-8').splitlines():
        line = line.split('#', 1)[0].strip()
        if line:
            kept.add(line)
    return kept


def sensitive_columns():
    for table in m.Base.metadata.sorted_tables:
        for col in table.columns:
            if isinstance(col.type, TEXTUAL) or (table.name, col.name) in IDENTIFYING:
                yield table.name, col.name


def test_every_text_column_is_classified():
    covered, whole = covered_columns()
    kept = kept_columns()
    missing = [f'{t}.{c}' for t, c in sensitive_columns()
               if t not in whole and c not in covered.get(t, set()) and f'{t}.{c}' not in kept
               and f'{t}.*' not in kept]
    assert not missing, ('classify these columns in deploy/staging/anonymize.sql '
                         'or keep_columns.txt: ' + ', '.join(missing))


def test_keep_list_has_no_stale_entries():
    columns = {f'{t.name}.{c.name}' for t in m.Base.metadata.sorted_tables for c in t.columns}
    tables = {f'{t.name}.*' for t in m.Base.metadata.sorted_tables}
    stale = sorted(kept_columns() - columns - tables)
    assert not stale, f'keep_columns.txt names columns that no longer exist: {stale}'


def test_identifying_columns_are_never_kept():
    kept = kept_columns()
    for entry in ('users.tg_id', 'users.phone', 'orders.contact_phone', 'telegram_bots.token',
                  'operators.password_hash', 'settings.value', 'website_accounts.email'):
        assert entry not in kept


# ---------------------------------------------------------------- real PostgreSQL

FIXTURE = """
INSERT INTO users (id, tg_id, username, first_name, phone, full_name, age_confirmed, is_blocked,
    bot_reachable, referral_code, bonus_balance, orders_count, total_spent, referrals_count,
    search_key, created_at)
VALUES (1, 380501112233, 'taras', 'Тарас', '+380501112233', 'Тарас Шевченко', true, false, true,
        'R1', 0, 1, 500, 0, 'taras тарас +380501112233', now()),
       (2, -77, NULL, 'Гість', '+380671234567', NULL, true, false, false,
        'R2', 0, 0, 0, 0, 'гість', now());

INSERT INTO orders (id, user_id, status, subtotal, discount, bonus_used, total, payment_method,
    attribution, contact_name, contact_surname, contact_patronymic, contact_phone, delivery_city,
    delivery_address, comment, admin_note, tracking_number, receipt_file_id, crm_snapshot,
    referral_paid, search_key, created_at, updated_at)
VALUES (1, 1, 'NEW', 500, 0, 0, 500, 'card',
        '{"source":"google","gclid":"abc","ip":"1.2.3.4"}', 'Тарас', 'Шевченко', 'Григорович',
        '+380501112233', 'Київ', 'вул. Хрещатик, 1', 'дзвоніть після 18', 'VIP', '20450000000000',
        'AgAD-receipt', '{"phone":"+380501112233"}', false, 'тарас +380501112233', now(), now());

INSERT INTO order_messages (id, order_id, user_id, direction, author, text, file_id, file_name,
    is_read, delivered, created_at)
VALUES (1, 1, 1, 'in', 'Тарас', 'мій номер +380501112233', 'AgAD-photo', 'passport.jpg',
        false, true, now());

INSERT INTO website_accounts (id, user_id, google_sub, email, display_name, created_at)
VALUES (1, 1, '1088', 'taras@example.com', 'Тарас Ш.', now());

INSERT INTO telegram_bots (id, bot_id, token, username, title, enabled, created_at, updated_at)
VALUES (1, 42, 'enc:v1:secret', 'vapora_bot', 'Vaporka', true, now(), now());

INSERT INTO operators (id, login, name, password_hash, auth_version, role, is_active, created_at)
VALUES (1, 'manager', 'Олена', '$argon2id$hash', 1, 'manager', true, now());

INSERT INTO settings (key, value) VALUES ('novaposhta_api_key', 'enc:v1:np'),
    ('card_number', '4149 0000 0000 0000'), ('admin_chat_id', '-1001'), ('shop_name', 'Vaporka');

INSERT INTO broadcasts (id, title, text, text_format, segment, status, cursor_id, sent_count,
    failed_count, unknown_count, scheduled_at, created_at)
VALUES (1, 'Знижки', 'Привіт', 'plain', '{}', 'SCHEDULED', 0, 0, 0, 0, now(), now());

INSERT INTO broadcast_deliveries (broadcast_id, user_id, tg_id, status, attempts, updated_at)
VALUES (1, 1, 380501112233, 'pending', 0, now());
"""


def schema_sql():
    """PostgreSQL DDL of the models (CI's alembic check keeps them equal to migrations).

    Offline `alembic upgrade --sql` cannot run data migrations, so the schema
    comes from the metadata through a mock engine instead.
    """
    from sqlalchemy import create_mock_engine
    parts = []
    engine = create_mock_engine('postgresql+psycopg2://',
                                lambda sql, *a, **k: parts.append(str(sql.compile(dialect=engine.dialect))))
    m.Base.metadata.create_all(engine, checkfirst=False)
    return '\n\n'.join(p.strip() + ';' for p in parts)


@pytest.fixture
def postgres(tmp_path):
    if not POSTGRES_BIN:
        pytest.skip('QA_POSTGRES_BIN is required for real PostgreSQL execution')
    binaries, data = Path(POSTGRES_BIN), tmp_path / 'pgdata'
    result = subprocess.run([str(binaries / 'initdb'), '-D', str(data), '-U', 'postgres',
                             '--no-locale', '--encoding=UTF8', '--auth=trust'],
                            text=True, capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr

    def execute(sql):
        # -j: a command ends at a semicolon followed by an empty line.
        result = subprocess.run([str(binaries / 'postgres'), '--single', '-j',
                                 '-D', str(data), 'postgres'], input=sql + '\n\n',
                                text=True, capture_output=True, timeout=60)
        assert result.returncode == 0, result.stderr
        return result

    return execute


def blank_line_separated(sql):
    return '\n\n'.join(s + ';' for s in statements(sql))


def test_anonymized_copy_passes_verification(postgres):
    for sql in (schema_sql(), blank_line_separated(FIXTURE)):
        loaded = postgres(sql)
        assert not re.search(r'\b(?:ERROR|FATAL):', loaded.stderr), loaded.stderr
    before = postgres((STAGING / 'verify.sql').read_text(encoding='utf-8'))
    assert 'staging copy still holds production data' in before.stderr

    after = postgres((STAGING / 'anonymize.sql').read_text(encoding='utf-8'))
    assert not re.search(r'\b(?:ERROR|FATAL):', after.stderr), after.stderr
    check = postgres((STAGING / 'verify.sql').read_text(encoding='utf-8'))
    assert not re.search(r'\b(?:ERROR|FATAL):', check.stderr), check.stderr

    rows = postgres('SELECT tg_id, phone, search_key FROM users ORDER BY id;\n\n'
                    'SELECT attribution, total, delivery_city FROM orders;\n\n'
                    'SELECT key FROM settings ORDER BY key;').stdout
    assert '380501112233' not in rows and 'taras' not in rows.lower()
    assert 'gclid' not in rows and '1.2.3.4' not in rows
    assert '"google"' in rows and 'Київ' in rows and '500' in rows
    assert 'shop_name' in rows and 'card_number' not in rows


def test_staging_site_is_closed_to_search_engines(monkeypatch):
    import asyncio
    from shop.config import settings
    from shop.services import seo
    monkeypatch.setattr(settings, 'staging', True)
    assert asyncio.run(seo.robots(None)) == 'User-agent: *\nDisallow: /\n'
