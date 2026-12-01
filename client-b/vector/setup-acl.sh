#!/usr/bin/env bash
# Создаёт /var/log/app и даёт пользователю vector право только на чтение
# текущих и будущих файлов через ACL (включая default ACL).
#
# Можно запускать отдельно и повторно:
#   sudo ./client-b/vector/setup-acl.sh

set -euo pipefail

LOG_DIR="${LOG_DIR:-/var/log/app}"
APP_USER="${APP_USER:-${SUDO_USER:-root}}"
VECTOR_USER="${VECTOR_USER:-vector}"

if [[ $EUID -ne 0 ]]; then
    echo "Запусти через sudo: sudo $0" >&2
    exit 1
fi

if ! command -v setfacl >/dev/null; then
    apt-get install -y -q acl
fi

APP_GROUP="$(id -gn "$APP_USER")"

echo "==> Каталог $LOG_DIR (владелец $APP_USER:$APP_GROUP, 750)"
install -d -m 0750 -o "$APP_USER" -g "$APP_GROUP" "$LOG_DIR"

# Файлы создаём заранее, чтобы Vector видел их сразу после старта
for f in python.log generator.log; do
    if [[ ! -e "$LOG_DIR/$f" ]]; then
        install -m 0640 -o "$APP_USER" -g "$APP_GROUP" /dev/null "$LOG_DIR/$f"
    fi
done

echo "==> ACL для $VECTOR_USER"
# Доступ к уже существующим файлам и каталогу:
#   r - читать файлы, X - заходить в каталоги (x только для каталогов)
setfacl -R -m "u:${VECTOR_USER}:rX" "$LOG_DIR"

# Default ACL: всё, что появится в каталоге позже (новые и ротированные
# файлы), автоматически получит права на чтение для vector
setfacl -d -m "u:${VECTOR_USER}:rX" "$LOG_DIR"

getfacl -p "$LOG_DIR"
