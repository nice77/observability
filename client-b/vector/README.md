# Vector 0.57.0 на client-B

Здесь лежит установка Vector строго версии `0.57.0` и настройка прав на `/var/log/app/`, чтобы сервис читал логи, но работал не от root.

| Файл | Что делает |
|------|------------|
| `install.sh` | ставит Vector 0.57.0 (amd64 или arm64), вызывает `setup-acl.sh`, кладёт конфиг и запускает сервис |
| `setup-acl.sh` | создаёт `/var/log/app/` и выдаёт ACL пользователю `vector` |
| `vector.yaml` | минимальный конфиг: `file` → `blackhole`, `internal_metrics` → `prometheus_exporter` на `:9598` |
| `check.sh` | проверяет версию, ACL, запуск сервиса и метрики |

## Установка

На `client-B` из корня репозитория:

```bash
chmod +x client-b/vector/*.sh
sudo ./client-b/vector/install.sh
sudo ./client-b/vector/check.sh
```

Скрипт сам определяет архитектуру через `dpkg --print-architecture`:
- VirtualBox → `amd64` → `vector_0.57.0-1_amd64.deb`
- UTM (Mac на Apple Silicon) → `arm64` → `vector_0.57.0-1_arm64.deb`

Пакет качается с GitHub Releases Vector, а не из apt-репозитория: так версия гарантированно `0.57.0`, и не мешает смена ключа подписи apt-репозитория Vector. Контрольная сумма сверяется с `vector-0.57.0-SHA256SUMS`. После установки пакет закрепляется через `apt-mark hold vector`, чтобы `apt upgrade` его не обновил.

Владелец каталога логов — пользователь, запустивший `sudo` (тот, кто будет запускать генератор). Другого пользователя можно указать так: `sudo APP_USER=имя ./client-b/vector/install.sh`.

## Какие права выставлены и зачем

Vector из deb-пакета работает от системного пользователя `vector` (в systemd-юните `User=vector`). Запускать его от root не нужно и небезопасно: если в нём найдётся уязвимость, атакующий получит всю систему. Пользователю `vector` нужно только читать логи.

| Объект | Права | Зачем |
|--------|-------|-------|
| `/var/log/app/` | `drwxr-x---` владелец — пользователь генератора | генератор пишет логи, остальные пользователи их не видят |
| `/var/log/app/` | ACL `user:vector:r-x` | `vector` может зайти в каталог и увидеть список файлов |
| `/var/log/app/*.log` | ACL `user:vector:r--` | `vector` может читать существующие логи, но не может их изменить |
| `/var/log/app/` | default ACL `default:user:vector:r-x` | новые файлы (в том числе после ротации) сразу получают право чтения для `vector` |
| `/var/lib/vector/` | владелец `vector` (создаёт пакет) | здесь Vector хранит, до какого места прочитал каждый файл |

Команды, которыми это сделано (в `setup-acl.sh`):

```bash
setfacl -R -m u:vector:rX /var/log/app    # текущие файлы и каталог
setfacl -d -m u:vector:rX /var/log/app    # default ACL для новых файлов
```

`X` (большая) даёт право `x` только каталогам, файлы получают только `r`.

Почему ACL, а не просто добавить `vector` в группу или сделать `chmod 755`: ACL даёт доступ ровно одному пользователю и только на чтение, не открывая логи всем остальным и не меняя владельца файлов.

Важно: право из default ACL ограничивается маской, а маска берётся из групповых прав нового файла. Если программа создаёт файл с правами `600` (или `umask 077`), то `vector` его читать не сможет. Генератор создаёт файлы с обычными `644`/`640`, так что всё работает.

## Проверка

```bash
vector --version          # vector 0.57.0 (...)
getfacl /var/log/app      # есть user:vector:r-x и default:user:vector:r-x
sudo -u vector cat /var/log/app/python.log | head   # чтение от имени vector
systemctl status vector   # active (running)
ps -o user,cmd -C vector  # процесс работает от vector
journalctl -u vector -n 50 --no-pager | grep -i "permission denied"   # пусто
curl -s localhost:9598/metrics | head   # метрики для Prometheus
```

Всё это одной командой делает `sudo ./client-b/vector/check.sh`.

## Если что-то не так

- `Permission denied` в `journalctl -u vector` — перезапусти `sudo ./client-b/vector/setup-acl.sh`, затем `sudo systemctl restart vector`.
- Сервис не стартует, пишет про отсутствие конфига — проверь, что есть `/etc/vector/vector.yaml` (с версии 0.56 пакет его больше не создаёт).
- Порт `9598` должен быть доступен с `server-A`: если включён `ufw`, выполни `sudo ufw allow from 10.0.0.5 to any port 9598 proto tcp`.
