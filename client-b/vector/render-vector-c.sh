#!/usr/bin/env bash
# Собирает конфигурацию второго экземпляра Vector (client-c) из conf.d первого.
# Отличаются только три вещи:
#   /var/log/app/      -> /var/log/app-c/      (каталог логов)
#   /var/lib/vector    -> /var/lib/vector-c    (data_dir)
#   0.0.0.0:9598       -> 0.0.0.0:9599         (порт экспортера)
# Так источники, transforms и sinks у client-b и client-c всегда совпадают.
#
# Использование: render-vector-c.sh [SRC_DIR] [DST_DIR]
#   по умолчанию SRC_DIR = conf.d рядом со скриптом, DST_DIR = /etc/vector-c/conf.d

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC_DIR="${1:-$SCRIPT_DIR/conf.d}"
DST_DIR="${2:-/etc/vector-c/conf.d}"

if [[ ! -d "$SRC_DIR" ]]; then
    echo "Не найдена папка $SRC_DIR" >&2
    exit 1
fi

install -d -m 0755 "$DST_DIR"
rm -f "$DST_DIR"/*.yaml

for SRC in "$SRC_DIR"/*.yaml; do
    sed -e 's|/var/log/app/|/var/log/app-c/|g' \
        -e 's|^data_dir: /var/lib/vector$|data_dir: /var/lib/vector-c|' \
        -e 's|"0\.0\.0\.0:9598"|"0.0.0.0:9599"|' \
        "$SRC" > "$DST_DIR/$(basename "$SRC")"
done

chmod 0644 "$DST_DIR"/*.yaml

# Проверяем, что все замены применились
if grep -rq '/var/log/app/' "$DST_DIR"; then
    echo "В $DST_DIR остались пути /var/log/app/" >&2
    exit 1
fi
if ! grep -rq '^data_dir: /var/lib/vector-c$' "$DST_DIR"; then
    echo "В $DST_DIR не найден data_dir: /var/lib/vector-c" >&2
    exit 1
fi
if ! grep -rq '"0.0.0.0:9599"' "$DST_DIR"; then
    echo "В $DST_DIR не найден экспортер на порту 9599" >&2
    exit 1
fi

echo "==> Конфигурация client-c собрана в $DST_DIR"
