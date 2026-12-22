# Спільне для службових скриптів (restore-check, autoheal).
# Підключається через `. ./ops-lib.sh` із каталогу deploy/.

# Читаємо .env безпечно, а не через source (див. backup.sh: значення з пробілами
# ламають source). Рядок береться дослівно, лапки по краях знімаються.
ENV_FILE="${ENV_FILE:-../.env}"
env_value() {
    [[ -f $ENV_FILE ]] || return 0
    sed -n "s/^$1=//p" "$ENV_FILE" | head -1 | sed 's/^["'"'"']//; s/["'"'"']$//'
}

log() { echo "$(date '+%F %T')  $*"; }

# Сповіщення в Telegram від бота магазину в групу ADMIN_CHAT_ID. Без токена чи
# чату — лише рядок у журналі: службовий скрипт не має падати через сповіщення.
alert() {
    local text="$1" token chat
    token=$(env_value BOT_TOKEN)
    chat=$(env_value ADMIN_CHAT_ID)
    log "ALERT: $text" >&2
    [[ -n $token && -n $chat ]] || return 0
    # Staging у тестовому середовищі Telegram (docs/STAGING.md) пише туди ж, куди й бот.
    local api="https://api.telegram.org/bot${token}"
    [[ $(env_value TELEGRAM_TEST_ENV) == true ]] && api="${api}/test"
    curl -fsS --max-time 15 -o /dev/null "${api}/sendMessage" \
        --data-urlencode "chat_id=${chat}" --data-urlencode "text=⚠️ $(hostname -s): ${text}" \
        --data-urlencode "disable_web_page_preview=true" || log "Не вдалося надіслати сповіщення в Telegram" >&2
}
