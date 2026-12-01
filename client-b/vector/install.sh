#!/usr/bin/env bash
# Установка Vector 0.57.0 на client-B (Ubuntu 24.04, amd64 / arm64)
# и настройка прав на /var/log/app без запуска Vector от root.
#
# Запуск из корня репозитория:
#   sudo ./client-b/vector/install.sh
#
# Пользователь, от имени которого будет работать генератор логов,
# берётся из SUDO_USER. Его можно указать явно:
#   sudo APP_USER=student ./client-b/vector/install.sh

set -euo pipefail

VECTOR_VERSION="0.57.0"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BASE_URL="https://github.com/vectordotdev/vector/releases/download/v${VECTOR_VERSION}"

if [[ $EUID -ne 0 ]]; then
    echo "Запусти через sudo: sudo $0" >&2
    exit 1
fi

# 1. Определяем архитектуру (VirtualBox -> amd64, UTM на Mac M1/M2 -> arm64)
ARCH="$(dpkg --print-architecture)"
case "$ARCH" in
    amd64|arm64) ;;
    *)
        echo "Архитектура $ARCH не поддерживается (нужна amd64 или arm64)" >&2
        exit 1
        ;;
esac

DEB="vector_${VECTOR_VERSION}-1_${ARCH}.deb"
SUMS="vector-${VECTOR_VERSION}-SHA256SUMS"

echo "==> Ставлю зависимости (curl, acl)"
apt-get update -q
apt-get install -y -q curl ca-certificates acl

# 2. Скачиваем пакет нужной версии с GitHub Releases и проверяем контрольную сумму
TMP_DIR="$(mktemp -d)"
chmod 755 "$TMP_DIR"
trap 'rm -rf "$TMP_DIR"' EXIT

echo "==> Скачиваю $DEB"
curl -fsSL -o "$TMP_DIR/$DEB" "$BASE_URL/$DEB"
curl -fsSL -o "$TMP_DIR/$SUMS" "$BASE_URL/$SUMS"

echo "==> Проверяю SHA256"
(cd "$TMP_DIR" && grep " ${DEB}\$" "$SUMS" | sha256sum -c -)

# 3. Ставим пакет. Он сам создаёт системного пользователя vector,
#    каталог /var/lib/vector и systemd-юнит с User=vector.
echo "==> Устанавливаю Vector $VECTOR_VERSION"
apt-get install -y -q --allow-downgrades "$TMP_DIR/$DEB"

# Чтобы apt upgrade случайно не обновил версию
apt-mark hold vector >/dev/null

INSTALLED="$(vector --version | awk '{print $2}')"
if [[ "$INSTALLED" != "$VECTOR_VERSION" ]]; then
    echo "Ожидалась версия $VECTOR_VERSION, установлена $INSTALLED" >&2
    exit 1
fi
echo "==> $(vector --version)"

if ! id vector >/dev/null 2>&1; then
    echo "Пользователь vector не создан пакетом" >&2
    exit 1
fi

# 4. Каталог логов и ACL
"$SCRIPT_DIR/setup-acl.sh"

# 5. Конфиг. С версии 0.56 пакет больше не кладёт /etc/vector/vector.yaml,
#    без него сервис не стартует.
echo "==> Копирую конфиг в /etc/vector/vector.yaml"
install -d -m 0755 /etc/vector
install -m 0644 -o root -g root "$SCRIPT_DIR/vector.yaml" /etc/vector/vector.yaml

echo "==> Проверяю конфиг от имени vector"
sudo -u vector vector validate --no-environment /etc/vector/vector.yaml

# 6. Запуск сервиса
systemctl daemon-reload
systemctl enable vector >/dev/null
systemctl restart vector
sleep 3
systemctl --no-pager --lines=0 status vector

echo
echo "Готово. Проверка: sudo ./client-b/vector/check.sh"
