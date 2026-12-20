#!/usr/bin/env bash
# Зовнішня перевірка доступності сайту (запускає .github/workflows/uptime.yml,
# тобто сервери GitHub, а не наш сервер: падіння сервера не вимкне й перевірку).
#
#   UPTIME_URL=https://vapora.pp.ua scripts/uptime-check.sh
#
# Кожна перевірка має до 3 спроб з паузою: короткий збій мережі не будить людей.
# Код виходу 1 і перелік проблем у stdout, якщо хоч одна перевірка не пройшла.
set -uo pipefail

BASE="${UPTIME_URL:-https://vapora.pp.ua}"
BASE="${BASE%/}"
TRIES="${UPTIME_TRIES:-3}"
PAUSE="${UPTIME_PAUSE:-20}"
SLOW_MS="${UPTIME_SLOW_MS:-4000}"
CERT_DAYS="${UPTIME_CERT_DAYS:-10}"
problems=()
UA='VaporaUptime/1.0 (+github-actions)'

# check <шлях> <що має бути у відповіді>
check() {
    local path="$1" expect="$2" attempt body code ms out
    for ((attempt = 1; attempt <= TRIES; attempt++)); do
        body=$(mktemp)
        out=$(curl -sS -A "$UA" -o "$body" -w '%{http_code} %{time_total}' --max-time 20 "$BASE$path" 2>&1) || out="000 0 ${out}"
        code=${out%% *}; ms=$(awk -v t="$(cut -d' ' -f2 <<<"$out")" 'BEGIN { printf "%d", t * 1000 }')
        if [[ $code == 200 ]] && grep -q -- "$expect" "$body"; then
            rm -f "$body"
            (( ms > SLOW_MS )) && echo "  повільно: $path ${ms} мс"
            echo "OK   $path ($code, ${ms} мс)"
            return 0
        fi
        rm -f "$body"
        (( attempt < TRIES )) && sleep "$PAUSE"
    done
    echo "FAIL $path ($code)"
    problems+=("$path → HTTP $code")
    return 1
}

check / '<div id="root">'
check /api/public/site-config '"shop_name"'
check /api/public/catalog '"products"'
check /robots.txt 'Sitemap:'
check /sitemap.xml '<sitemapindex\|<urlset'

host=${BASE#https://}; host=${host%%/*}
if [[ $BASE == https://* ]]; then
    end=$(echo | timeout 20 openssl s_client -servername "$host" -connect "$host:443" 2>/dev/null | openssl x509 -noout -enddate 2>/dev/null | cut -d= -f2)
    if [[ -n $end ]]; then
        days=$(( ($(date -d "$end" +%s) - $(date +%s)) / 86400 ))
        echo "OK   сертифікат ще $days дн."
        (( days < CERT_DAYS )) && problems+=("TLS-сертифікат закінчується через $days дн.")
    else
        problems+=("не вдалося прочитати TLS-сертифікат")
    fi
fi

if (( ${#problems[@]} )); then
    printf 'PROBLEMS: %s\n' "$(IFS=';'; echo "${problems[*]}")"
    exit 1
fi
