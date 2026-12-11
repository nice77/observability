#!/usr/bin/env bash
# Проверка Vector, ACL, systemd и метрик шести источников логов.

set -uo pipefail

LOG_DIR="${LOG_DIR:-/var/log/app}"
CONFIG_DIR="/etc/vector/conf.d"
FAIL=0

ok() {
    echo "[OK]   $*"
}

fail() {
    echo "[FAIL] $*"
    FAIL=1
}

echo "--- Версия Vector"
VERSION_LINE="$(vector --version 2>/dev/null || true)"

if [[ "$VERSION_LINE" == "vector 0.57.0 "* ]]; then
    ok "$VERSION_LINE"
else
    fail "Ожидалась версия Vector 0.57.0: $VERSION_LINE"
fi

echo
echo "--- Конфигурация"
if sudo -u vector vector validate --no-environment --config-dir "$CONFIG_DIR"; then
    ok "Конфигурация conf.d корректна"
else
    fail "Ошибка проверки конфигурации"
fi

echo
echo "--- ACL каталога $LOG_DIR"
ACL_OUT="$(getfacl -p "$LOG_DIR" 2>/dev/null || true)"

if grep -q '^user:vector:r-x' <<<"$ACL_OUT"; then
    ok "Vector имеет доступ к каталогу"
else
    fail "Нет ACL для Vector на каталог"
fi

if grep -q '^default:user:vector:r-x' <<<"$ACL_OUT"; then
    ok "Default ACL настроен"
else
    fail "Нет default ACL"
fi

echo
echo "--- Чтение файлов"
for f in python_api.log python_gateway.log java_auth.log java_billing.log nginx_web.log nginx_proxy.log generator.log; do
    if [[ -f "$LOG_DIR/$f" ]] && sudo -u vector test -r "$LOG_DIR/$f"; then
        ok "Vector читает $LOG_DIR/$f"
    else
        fail "Vector не может прочитать $LOG_DIR/$f"
    fi
done

echo
echo "--- systemd"
if systemctl is-active --quiet vector; then
    ok "Сервис Vector запущен"
else
    fail "Сервис Vector не запущен"
fi

USER_OF_SERVICE="$(ps -o user= -C vector 2>/dev/null | head -n1 | tr -d ' ')"

if [[ "$USER_OF_SERVICE" == "vector" ]]; then
    ok "Vector работает от пользователя vector"
else
    fail "Не удалось подтвердить пользователя процесса: $USER_OF_SERVICE"
fi

EXEC_START="$(systemctl show vector -p ExecStart --value 2>/dev/null || true)"

if grep -q -- '--config-dir /etc/vector/conf.d' <<<"$EXEC_START"; then
    ok "systemd использует config-dir"
else
    fail "В systemd не обнаружен запуск через config-dir"
fi

JOURNAL_OUT="$(journalctl -u vector --since "-10min" --no-pager 2>/dev/null || true)"

if grep -qi "permission denied" <<<"$JOURNAL_OUT"; then
    fail "В журнале есть Permission denied"
else
    ok "Ошибок Permission denied в журнале нет"
fi

echo
echo "--- Метрики :9598"
METRICS_OUT="$(curl -fsS --max-time 5 http://localhost:9598/metrics 2>/dev/null || true)"

if [[ -z "$METRICS_OUT" ]]; then
    fail "Метрики недоступны на localhost:9598"
else
    ok "Метрики доступны"

    for COMPONENT in python_api_source python_gateway_source java_auth_source java_billing_source nginx_web_source nginx_proxy_source; do
        COUNT="$(awk -v id="$COMPONENT" '
            /^vector_component_received_events_total/ && index($0, "component_id=\"" id "\"") {
                value = $0
                sub(/^.*\}[[:space:]]+/, "", value)
                split(value, fields, /[[:space:]]+/)
                total += fields[1]
                found = 1
            }
            END {
                if (found) print total
                else print "MISSING"
            }
        ' <<<"$METRICS_OUT")"

        if [[ "$COUNT" == "MISSING" ]]; then
            fail "Нет метрики для источника $COMPONENT"
        else
            ok "$COMPONENT: прочитано событий — $COUNT"
        fi
    done
fi

echo
if [[ $FAIL -eq 0 ]]; then
    echo "Все проверки пройдены"
else
    echo "Есть ошибки"
fi

exit "$FAIL"
