# Vector 0.57.0 на client-B

Установка Vector строго версии `0.57.0`, настройка прав на `/var/log/app/` (сервис читает логи, но работает не от root) и конфиг для чтения логов генератора и отдачи метрик в Prometheus.

| Файл | Что делает |
|------|------------|
| `install.sh` | ставит Vector 0.57.0 (amd64 или arm64), вызывает `setup-acl.sh`, кладёт `vector.yaml` в `/etc/vector/` и запускает сервис |
| `setup-acl.sh` | создаёт `/var/log/app/` и выдаёт ACL пользователю `vector` |
| `vector.yaml` | конфиг: `python.log` → `blackhole`, внутренние метрики → `prometheus_exporter` на `:9598` |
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

После изменения `vector.yaml` достаточно ещё раз запустить `sudo ./client-b/vector/install.sh`: он скопирует новый конфиг, проверит его и перезапустит сервис.

## Конфиг (`vector.yaml`)

Vector читает логи генератора и отдаёт метрики для Prometheus. Пока без обработки самих логов: просто читаем `python.log` и отправляем события в `blackhole`.

- источник `python_logs` (`file`) — `/var/log/app/python.log`, с начала файла;
- источник `vector_metrics` (`internal_metrics`) — внутренние метрики Vector, обновляются раз в секунду;
- sink `discard_logs` (`blackhole`) — события никуда не отправляются, только считаются;
- sink `prometheus_metrics` (`prometheus_exporter`) — метрики на `0.0.0.0:9598`, доступны по сети.

Проверка конфига из корня проекта:

```bash
vector validate client-b/vector/vector.yaml
```

Запуск вручную, без службы (сначала останови службу: `sudo systemctl stop vector`, иначе порт `9598` будет занят):

```bash
vector --config client-b/vector/vector.yaml
```

Метрики локально:

```bash
curl http://localhost:9598/metrics
```

С server-A:

```bash
curl http://10.0.0.6:9598/metrics
```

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
sudo -u vector head /var/log/app/python.log   # чтение от имени vector
systemctl status vector   # active (running)
ps -o user,cmd -C vector  # процесс работает от vector
journalctl -u vector -n 50 --no-pager | grep -i "permission denied"   # пусто
curl -s localhost:9598/metrics | head   # метрики для Prometheus
```

Всё это одной командой делает `sudo ./client-b/vector/check.sh`. В конце он показывает, сколько строк прочитал Vector из файлов-источников.

## Что проверили

Конфиг (на Windows с Vector 0.57.0, с изменёнными путями во временной копии конфига):
- standard — все 10 событий обработаны
- stress — все 100000 событий обработаны
- silent — счётчики событий не растут

Всего прошло 100010 событий, потерь не обнаружено.

Установка и права (на ВМ с Ubuntu 22.04 x86_64): `vector --version` выдаёт `0.57.0`, ACL для `vector` выставлены, сервис запускается от пользователя `vector` без ошибок доступа, после запуска генератора Vector читает `python.log`, метрики отдаются на `:9598`.

Ещё нужно проверить на Ubuntu 24.04 и arm64, а также подключение Prometheus с server-A.

## Если что-то не так

- `Permission denied` в `journalctl -u vector` — перезапусти `sudo ./client-b/vector/setup-acl.sh`, затем `sudo systemctl restart vector`.
- Сервис не стартует, пишет про отсутствие конфига — проверь, что есть `/etc/vector/vector.yaml` (с версии 0.56 пакет его больше не создаёт), или запусти `install.sh` ещё раз.
- Если долго не писать логи, Vector убирает счётчики для источника из `:9598/metrics`, а при новых событиях считает заново с нуля — это нормально.
- Порт `9598` должен быть доступен с `server-A`: если включён `ufw`, выполни `sudo ufw allow from 10.0.0.5 to any port 9598 proto tcp`.
