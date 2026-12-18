#!/usr/bin/env bash
# Установка Vector 0.57.0 на client-B (Ubuntu 24.04, amd64 / arm64).
# Поднимает два независимых экземпляра:
#   vector   (client-b) — конфиги /etc/vector/conf.d,   логи /var/log/app/,   метрики :9598
#   vector-c (client-c) — конфиги /etc/vector-c/conf.d, логи /var/log/app-c/, метрики :9599

set -euo pipefail

VECTOR_VERSION="0.57.0"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BASE_URL="https://github.com/vectordotdev/vector/releases/download/v${VECTOR_VERSION}"

if [[ $EUID -ne 0 ]]; then
    echo "Запусти через sudo: sudo $0" >&2
    exit 1
fi

# 1. Определяем архитектуру
ARCH="$(dpkg --print-architecture)"
case "$ARCH" in
    amd64|arm64) ;;
    *)
        echo "Архитектура $ARCH не поддерживается" >&2
        exit 1
        ;;
esac

DEB="vector_${VECTOR_VERSION}-1_${ARCH}.deb"
SUMS="vector-${VECTOR_VERSION}-SHA256SUMS"

echo "==> Ставлю зависимости"
apt-get update -q
apt-get install -y -q curl ca-certificates acl logrotate

# 2. Скачиваем и проверяем пакет
TMP_DIR="$(mktemp -d)"
chmod 755 "$TMP_DIR"
trap 'rm -rf "$TMP_DIR"' EXIT

echo "==> Скачиваю $DEB"
curl -fsSL -o "$TMP_DIR/$DEB" "$BASE_URL/$DEB"
curl -fsSL -o "$TMP_DIR/$SUMS" "$BASE_URL/$SUMS"

echo "==> Проверяю SHA256"
(cd "$TMP_DIR" && grep " ${DEB}\$" "$SUMS" | sha256sum -c -)

# 3. Устанавливаем Vector
echo "==> Устанавливаю Vector $VECTOR_VERSION"
apt-get install -y -q --allow-downgrades "$TMP_DIR/$DEB"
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

# 4. Настраиваем права на файлы логов
"$SCRIPT_DIR/setup-acl.sh"

# 5. Копируем все конфигурационные файлы
echo "==> Копирую конфигурации в /etc/vector/conf.d"

if [[ ! -d "$SCRIPT_DIR/conf.d" ]]; then
    echo "Не найдена папка $SCRIPT_DIR/conf.d" >&2
    exit 1
fi

install -d -m 0755 /etc/vector/conf.d
cp -a "$SCRIPT_DIR/conf.d/." /etc/vector/conf.d/
chown -R root:root /etc/vector/conf.d
chmod 0644 /etc/vector/conf.d/*.yaml

# 6. Проверяем объединённую конфигурацию
echo "==> Проверяю конфигурацию"
sudo -u vector vector validate --no-environment --config-dir /etc/vector/conf.d

# 7. Настраиваем systemd для запуска через --config-dir
VECTOR_BIN="$(command -v vector)"

echo "==> Настраиваю systemd"
install -d -m 0755 /etc/systemd/system/vector.service.d

# В пакете нет /etc/vector/vector.yaml, поэтому штатные ExecStartPre/ExecReload
# (vector validate без аргументов) падают с кодом 78 — переопределяем и их.
cat > /etc/systemd/system/vector.service.d/override.conf <<UNIT
[Service]
ExecStartPre=
ExecStartPre=${VECTOR_BIN} validate --no-environment --config-dir /etc/vector/conf.d
ExecStart=
ExecStart=${VECTOR_BIN} --config-dir /etc/vector/conf.d
ExecReload=
ExecReload=${VECTOR_BIN} validate --no-environment --config-dir /etc/vector/conf.d
ExecReload=/bin/kill -HUP \$MAINPID
UNIT

# 8. Второй экземпляр vector-c (client-c)
echo "==> Собираю конфигурацию vector-c в /etc/vector-c/conf.d"
"$SCRIPT_DIR/render-vector-c.sh" "$SCRIPT_DIR/conf.d" /etc/vector-c/conf.d
chown -R root:root /etc/vector-c

echo "==> Проверяю конфигурацию vector-c"
sudo -u vector vector validate --no-environment --config-dir /etc/vector-c/conf.d

echo "==> Устанавливаю vector-c.service"
sed "s|/usr/bin/vector|${VECTOR_BIN}|g" "$SCRIPT_DIR/vector-c.service" \
    > /etc/systemd/system/vector-c.service
chmod 0644 /etc/systemd/system/vector-c.service

# 9. Запускаем Vector
# Настраиваем ротацию логов
echo "==> Настраиваю logrotate"
install -m 0644 "$SCRIPT_DIR/logrotate-app" /etc/logrotate-app.conf
sed -i "2i\\    su $(stat -c '%U %G' /var/log/app)" /etc/logrotate-app.conf
install -m 0644 "$SCRIPT_DIR/logrotate-app.service" /etc/systemd/system/
install -m 0644 "$SCRIPT_DIR/logrotate-app.timer" /etc/systemd/system/

systemctl daemon-reload
systemctl enable vector vector-c >/dev/null
systemctl restart vector vector-c
systemctl enable --now logrotate-app.timer
sleep 3
systemctl --no-pager --lines=0 status vector vector-c

echo
# 10. node_exporter (issue #32)
echo "==> Ставлю node_exporter"
NE_VERSION="1.8.2"
NE_FLAGS="--web.listen-address=:9100 --collector.filesystem.fs-types-exclude=^(autofs|binfmt_misc|bpf|cgroup2?|configfs|debugfs|devpts|devtmpfs|fusectl|hugetlbfs|iso9660|mqueue|nsfs|proc|procfs|pstore|rpc_pipefs|securityfs|selinuxfs|squashfs|sysfs|tracefs)$"
curl -fsSL -o "$TMP_DIR/ne.tar.gz" "https://github.com/prometheus/node_exporter/releases/download/v${NE_VERSION}/node_exporter-${NE_VERSION}.linux-${ARCH}.tar.gz"
tar -xzf "$TMP_DIR/ne.tar.gz" -C "$TMP_DIR"
install -m 0755 "$TMP_DIR/node_exporter-${NE_VERSION}.linux-${ARCH}/node_exporter" /usr/local/bin/node_exporter
if [[ -d /run/systemd/system ]]; then
  printf '[Unit]\nDescription=Node Exporter\nAfter=network-online.target\n[Service]\nExecStart=/usr/local/bin/node_exporter %s\nRestart=always\n[Install]\nWantedBy=multi-user.target\n' "$NE_FLAGS" > /etc/systemd/system/node_exporter.service
  systemctl daemon-reload && systemctl enable --now node_exporter
else
  pgrep -x node_exporter >/dev/null || nohup /usr/local/bin/node_exporter $NE_FLAGS >/var/log/node_exporter.log 2>&1 &
fi
echo "Готово. Проверка: sudo ./client-b/vector/check.sh"
