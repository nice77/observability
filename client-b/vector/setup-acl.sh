#!/usr/bin/env bash
# Создаёт каталог логов и предоставляет Vector доступ только на чтение.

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

echo "==> Каталог $LOG_DIR"
install -d -m 0750 -o "$APP_USER" -g "$APP_GROUP" "$LOG_DIR"

# Создаём файлы всех трёх сервисов и файл генератора.
for f in python_api.log python_gateway.log java_auth.log java_billing.log nginx_web.log nginx_proxy.log generator.log; do
    if [[ ! -e "$LOG_DIR/$f" ]]; then
        install -m 0640 -o "$APP_USER" -g "$APP_GROUP" /dev/null "$LOG_DIR/$f"
    fi
done

echo "==> Настраиваю ACL для $VECTOR_USER"

# Разрешаем Vector читать существующие файлы.
setfacl -R -m "u:${VECTOR_USER}:rX" "$LOG_DIR"

# Новые файлы автоматически получат право чтения для Vector.
setfacl -d -m "u:${VECTOR_USER}:rX" "$LOG_DIR"

echo "==> Проверяю права доступа"
getfacl -p "$LOG_DIR"
