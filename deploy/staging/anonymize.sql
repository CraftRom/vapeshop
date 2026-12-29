-- Знеособлення копії production-бази для staging.
--
-- Виконується ЛИШЕ над тимчасовою копією (make-staging-dump.sh), ніколи над
-- робочою базою. Після нього в копії немає:
--   * способу написати справжньому клієнту: tg_id від'ємні, бот вимкнений,
--     доставки розсилок видалені, заплановані розсилки повернуті в чернетки;
--   * персональних даних: імена, телефони, адреси, email, листування, вкладення;
--   * секретів: токени ботів, ключі Нової пошти, SalesDrive, Cloudflare,
--     хеші паролів операторів, сесії.
-- Каталог, ціни, залишки, суми й статуси замовлень лишаються як є: саме вони
-- потрібні, щоб на staging відтворювати помилки з production.
--
-- Кожен текстовий стовпець схеми має бути або згаданий тут, або явно
-- дозволений у keep_columns.txt — це перевіряє tests_pytest/test_staging_anonymize.py.
-- Між командами — порожній рядок: так файл виконується і через psql, і в
-- однокористувацькому режимі postgres (тест).

BEGIN;

-- ------------------------------------------------------------- клієнти
-- tg_id унікальний і перевіряється на кожному рядку, тому спершу відводимо
-- всі значення в діапазон, якого точно немає, а потім ставимо від'ємні.
UPDATE users SET tg_id = 9000000000000000 + id;

UPDATE users SET
    tg_id = -(1000000000000 + id),
    username = NULL,
    first_name = 'Клієнт ' || id,
    full_name = 'Клієнт ' || id,
    phone = CASE WHEN phone IS NULL OR phone = '' THEN phone
                 ELSE '+38000' || lpad((id % 10000000)::text, 7, '0') END,
    bot_reachable = false,
    bot_id = NULL;

UPDATE users SET search_key = lower(concat_ws(' ', username, first_name, phone));

-- Від'ємний tg_id у кошику, бонусах тощо не зберігається — лише user_id.
DELETE FROM broadcast_deliveries;

UPDATE broadcasts SET status = 'DRAFT', scheduled_at = NULL, lease_owner = NULL,
    lease_until = NULL, cursor_id = 0
WHERE status IN ('SCHEDULED', 'SENDING');

-- ------------------------------------------------------------- замовлення
UPDATE orders SET
    contact_name = 'Клієнт',
    contact_surname = 'Тестовий ' || user_id,
    contact_patronymic = NULL,
    contact_phone = '+38000' || lpad((user_id % 10000000)::text, 7, '0'),
    delivery_address = CASE WHEN delivery_address IS NULL THEN NULL ELSE 'Тестова адреса' END,
    comment = NULL,
    admin_note = NULL,
    tracking_number = NULL,
    waybill_ref = NULL,
    receipt_file_id = NULL,
    crm_id = NULL,
    crm_error = NULL,
    crm_snapshot = NULL,
    bot_id = NULL,
    attribution = CASE WHEN attribution IS NULL THEN NULL ELSE
        jsonb_strip_nulls(jsonb_build_object(
            'source', attribution->>'source', 'medium', attribution->>'medium',
            'campaign', attribution->>'campaign', 'channel', attribution->>'channel',
            'session_id', attribution->>'session_id'))::json END;

UPDATE orders SET search_key = lower(concat_ws(' ', contact_name, contact_phone));

UPDATE analytics_sessions SET attribution = CASE WHEN attribution IS NULL THEN NULL ELSE
    jsonb_strip_nulls(jsonb_build_object(
        'source', attribution->>'source', 'medium', attribution->>'medium',
        'campaign', attribution->>'campaign', 'channel', attribution->>'channel'))::json END;

-- ------------------------------------------------------------- листування
UPDATE order_messages SET
    text = CASE WHEN text IS NULL OR text = '' THEN text ELSE '[текст приховано на staging]' END,
    author = CASE WHEN direction = 'in' THEN 'Клієнт' ELSE author END,
    file_id = NULL, file_name = NULL, delivery_error = NULL;

UPDATE support_messages SET
    text = CASE WHEN text IS NULL OR text = '' THEN text ELSE '[текст приховано на staging]' END,
    author = CASE WHEN direction = 'in' THEN 'Клієнт' ELSE author END,
    file_id = NULL, file_name = NULL;

UPDATE support_threads SET close_reason = NULL;

DELETE FROM message_archives;

DELETE FROM archived_message_refs;

-- Автор сповіщення про звернення — ім'я клієнта з Telegram.
UPDATE panel_notifications SET body = '', actor = NULL;

-- ------------------------------------------------------------- сайт
UPDATE website_accounts SET
    google_sub = CASE WHEN google_sub IS NULL THEN NULL ELSE 'staging-' || id END,
    email = CASE WHEN email IS NULL THEN NULL ELSE 'client' || id || '@example.invalid' END,
    display_name = 'Клієнт ' || id;

DELETE FROM website_sessions;

DELETE FROM website_telegram_links;

DELETE FROM review_invites;

DELETE FROM dashboard_sessions;

UPDATE stock_alerts SET contact_phone = CASE WHEN contact_phone IS NULL THEN NULL
    ELSE '+38000' || lpad((id % 10000000)::text, 7, '0') END;

-- Опубліковані відгуки й так публічні; неопубліковані — ні.
UPDATE product_reviews SET text = '[текст приховано на staging]'
WHERE status <> 'approved' AND text <> '';

-- ------------------------------------------------------------- секрети
UPDATE telegram_bots SET token = '', enabled = false, last_error = '';

-- Логіни й ролі операторів лишаються, паролі — ні. На staging входять
-- обліковим записом DASHBOARD_LOGIN/DASHBOARD_PASSWORD зі staging .env.
UPDATE operators SET password_hash = '', auth_version = auth_version + 1;

-- Усе зашифроване, а також усе, що вказує на справжні чати, CRM і реквізити:
-- без цих рядків staging бере значення зі свого .env.
DELETE FROM settings WHERE value LIKE 'enc:v1:%'
    OR key IN (
        'novaposhta_api_key', 'novaposhta_sender_phone',
        'salesdrive_enabled', 'salesdrive_domain', 'salesdrive_form_key',
        'salesdrive_api_key', 'salesdrive_webhook_token', 'salesdrive_telegram_form_id',
        'promo_cloudflare_api_token', 'promo_cloudflare_account_id',
        'admin_chat_id', 'admin_topic_id', 'chat_topic_id', 'error_topic_id', 'admin_ids',
        'card_number', 'card_holder', 'seller_code', 'seller_phone', 'seller_email',
        'backup_enabled', 'public_url', 'site_url', 'google_client_id'
    )
    OR key ~* '(token|secret|password|api_key)';

COMMIT;
