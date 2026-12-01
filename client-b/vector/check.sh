#!/usr/bin/env bash
# Проверка установки Vector и прав на /var/log/app.
#   sudo ./client-b/vector/check.sh

set -uo pipefail

LOG_DIR="${LOG_DIR:-/var/log/app}"
FAIL=0

ok()   { echo "[OK]   $*"; }
fail() { echo "[FAIL] $*"; FAIL=1; }

echo "--- vector --version"
VERSION_LINE="$(vector --version 2>/dev/null)"
echo "$VERSION_LINE"
[[ "$VERSION_LINE" == "vector 0.57.0 "* ]] && ok "версия 0.57.0" || fail "версия не 0.57.0"

echo "--- getfacl $LOG_DIR"
ACL_OUT="$(getfacl -p "$LOG_DIR" 2>/dev/null)"
echo "$ACL_OUT"
grep -q '^user:vector:r-x' <<<"$ACL_OUT" && ok "ACL для vector" || fail "нет ACL user:vector"
grep -q '^default:user:vector:r-x' <<<"$ACL_OUT" && ok "default ACL для vector" || fail "нет default ACL"

echo "--- чтение от имени vector"
for f in "$LOG_DIR"/*.log; do
    sudo -u vector test -r "$f" && ok "vector читает $f" || fail "vector НЕ читает $f"
done
TEST_FILE="$LOG_DIR/.acl-test-$$.log"
touch "$TEST_FILE"
sudo -u vector test -r "$TEST_FILE" && ok "новый файл тоже читается (default ACL)" || fail "новый файл не читается"
rm -f "$TEST_FILE"

echo "--- systemd"
systemctl is-active --quiet vector && ok "сервис vector запущен" || fail "сервис vector не запущен"
USER_OF_SERVICE="$(ps -o user= -C vector | head -n1 | tr -d ' ')"
[[ "$USER_OF_SERVICE" == "vector" ]] && ok "процесс работает от пользователя vector" || fail "процесс работает от '$USER_OF_SERVICE'"

# Вывод сначала сохраняем в переменную: grep -q в конвейере закрывает поток
# раньше времени, и при pipefail проверка давала ложный результат
JOURNAL_OUT="$(journalctl -u vector --since "-10min" --no-pager 2>/dev/null)"
if grep -qi "permission denied" <<<"$JOURNAL_OUT"; then
    fail "в журнале есть Permission denied"
else
    ok "ошибок доступа в журнале нет"
fi

echo "--- метрики :9598"
METRICS_OUT="$(curl -fs http://localhost:9598/metrics)"
if grep -q '^vector_' <<<"$METRICS_OUT"; then
    ok "метрики отдаются на :9598/metrics"
    RECEIVED="$(grep '^vector_component_received_events_total' <<<"$METRICS_OUT" \
        | grep 'component_kind="source"' | grep 'component_type="file"' \
        | awk -F'} ' '{split($2, v, " "); s+=v[1]} END {print s+0}')"
    echo "       Vector прочитал строк из файлов-источников: $RECEIVED"
else
    fail "метрики на :9598 недоступны"
fi

echo
[[ $FAIL -eq 0 ]] && echo "Все проверки пройдены" || echo "Есть ошибки"
exit $FAIL
