#!/usr/bin/env bash
# Перезапуск завислих контейнерів магазину.
#
# `restart: always` у compose піднімає контейнер, процес якого ВПАВ. Якщо процес
# живий, але завис (бот не відповідає, планувальник не крутить цикл), Docker лише
# позначає його unhealthy і нічого не робить. Цей скрипт (vapora-autoheal.timer,
# щохвилини) перезапускає такі контейнери проєкту deploy і пише в Telegram.
#
# Контейнерам не дається Docker socket (як робить образ autoheal): доступ до
# Docker має лише цей скрипт на хості.
#
# Захист від циклу: не частіше ніж раз на COOLDOWN секунд для одного сервісу;
# після MAX_RESTARTS спроб за годину — лише сповіщення, щоб людина подивилась.
set -euo pipefail
cd "$(dirname "$0")"
. ./ops-lib.sh

PROJECT="${COMPOSE_PROJECT:-deploy}"
COOLDOWN="${AUTOHEAL_COOLDOWN:-300}"
MAX_RESTARTS="${AUTOHEAL_MAX_PER_HOUR:-3}"
STATE_DIR="${AUTOHEAL_STATE_DIR:-${STATE_DIRECTORY:-${XDG_STATE_HOME:-$HOME/.local/state}/vapora-autoheal}}"
mkdir -p "$STATE_DIR"
now=$(date +%s)

docker ps --filter "label=com.docker.compose.project=$PROJECT" --filter health=unhealthy \
    --format '{{.ID}} {{.Label "com.docker.compose.service"}}' |
while read -r id service; do
    [[ -n $id && $service =~ ^[A-Za-z0-9_.-]+$ ]] || continue
    history="$STATE_DIR/$service"
    touch "$history"
    recent=$(awk -v t=$((now - 3600)) '$1 > t' "$history")
    last=$(tail -n 1 <<<"$recent")
    if [[ -n $last ]] && (( now - last < COOLDOWN )); then
        continue
    fi
    count=$(grep -c . <<<"$recent" || true)
    if (( count >= MAX_RESTARTS )); then
        # Одне сповіщення на годину, без нових перезапусків.
        if [[ ! -f $history.gaveup ]] || (( now - $(stat -c %Y "$history.gaveup") > 3600 )); then
            touch "$history.gaveup"
            alert "Сервіс $service unhealthy і після $count перезапусків за годину — потрібне втручання (docker compose logs $service)"
        fi
        continue
    fi
    reason=$(docker inspect --format '{{range .State.Health.Log}}{{.Output}}{{end}}' "$id" 2>/dev/null | tail -n 2 | tr '\n' ' ' | cut -c1-200)
    { echo "$now"; printf '%s\n' "$recent"; } | grep . | sort -n | tail -n 20 > "$history.new" && mv "$history.new" "$history"
    if docker restart --time 20 "$id" >/dev/null; then
        alert "Сервіс $service завис (unhealthy) і перезапущений. ${reason:+Причина: $reason}"
    else
        alert "Сервіс $service unhealthy, перезапуск НЕ вдався"
    fi
done
