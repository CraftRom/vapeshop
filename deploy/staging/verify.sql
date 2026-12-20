-- Перевірка знеособленої копії: падає з помилкою, якщо щось лишилось.
-- make-staging-dump.sh не випускає дамп, доки ця перевірка не пройде.

-- Усередині блоку немає порожніх рядків: postgres --single -j вважає їх кінцем команди.
DO $$DECLARE
    leaks text := '';
    n bigint;
BEGIN
    SELECT count(*) INTO n FROM users WHERE tg_id > 0 OR username IS NOT NULL OR bot_reachable;
    IF n > 0 THEN leaks := leaks || format(' users:%s', n); END IF;
    SELECT count(*) INTO n FROM users
    WHERE phone IS NOT NULL AND phone <> '' AND phone NOT LIKE '+38000%';
    IF n > 0 THEN leaks := leaks || format(' users.phone:%s', n); END IF;
    SELECT count(*) INTO n FROM orders
    WHERE contact_phone NOT LIKE '+38000%' OR comment IS NOT NULL OR admin_note IS NOT NULL
       OR crm_snapshot IS NOT NULL OR receipt_file_id IS NOT NULL OR tracking_number IS NOT NULL
       OR contact_patronymic IS NOT NULL
       OR (delivery_address IS NOT NULL AND delivery_address <> 'Тестова адреса');
    IF n > 0 THEN leaks := leaks || format(' orders:%s', n); END IF;
    SELECT count(*) INTO n FROM order_messages
    WHERE file_id IS NOT NULL OR (text <> '' AND text <> '[текст приховано на staging]');
    IF n > 0 THEN leaks := leaks || format(' order_messages:%s', n); END IF;
    SELECT count(*) INTO n FROM support_messages
    WHERE file_id IS NOT NULL OR (text <> '' AND text <> '[текст приховано на staging]');
    IF n > 0 THEN leaks := leaks || format(' support_messages:%s', n); END IF;
    SELECT count(*) INTO n FROM website_accounts
    WHERE email IS NOT NULL AND email NOT LIKE '%@example.invalid';
    IF n > 0 THEN leaks := leaks || format(' website_accounts:%s', n); END IF;
    SELECT (SELECT count(*) FROM message_archives) + (SELECT count(*) FROM broadcast_deliveries)
         + (SELECT count(*) FROM website_sessions) + (SELECT count(*) FROM dashboard_sessions)
         + (SELECT count(*) FROM website_telegram_links) INTO n;
    IF n > 0 THEN leaks := leaks || format(' sessions/archives/deliveries:%s', n); END IF;
    SELECT count(*) INTO n FROM telegram_bots WHERE token <> '' OR enabled;
    IF n > 0 THEN leaks := leaks || format(' telegram_bots:%s', n); END IF;
    SELECT count(*) INTO n FROM operators WHERE password_hash <> '';
    IF n > 0 THEN leaks := leaks || format(' operators:%s', n); END IF;
    SELECT count(*) INTO n FROM settings WHERE value LIKE 'enc:v1:%'
        OR key ~* '(token|secret|password|api_key)' OR key IN ('admin_chat_id', 'card_number');
    IF n > 0 THEN leaks := leaks || format(' settings:%s', n); END IF;
    SELECT count(*) INTO n FROM broadcasts WHERE status IN ('SCHEDULED', 'SENDING');
    IF n > 0 THEN leaks := leaks || format(' broadcasts:%s', n); END IF;
    IF leaks <> '' THEN
        RAISE EXCEPTION 'staging copy still holds production data:%', leaks;
    END IF;
END $$;
