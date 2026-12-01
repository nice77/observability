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
getfacl -p "$LOG_DIR"
getfacl -p "$LOG_DIR" | grep -q '^user:vector:r-x' && ok "ACL для vector" || fail "нет ACL user:vector"
getfacl -p "$LOG_DIR" | grep -q '^default:user:vector:r-x' && ok "default ACL для vector" || fail "нет default ACL"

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

if journalctl -u vector --since "-10min" --no-pager | grep -qi "permission denied"; then
    fail "в журнале есть Permission denied"
else
    ok "ошибок доступа в журнале нет"
fi

echo "--- метрики :9598"
if curl -fs http://localhost:9598/metrics | grep -q '^vector_'; then
    ok "метрики отдаются на :9598/metrics"
else
    fail "метрики на :9598 недоступны"
fi

echo
[[ $FAIL -eq 0 ]] && echo "Все проверки пройдены" || echo "Есть ошибки"
exit $FAIL
