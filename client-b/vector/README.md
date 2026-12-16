# Vector 0.57.0 на client-B

Vector читает логи трёх сервисов — Python, Java и NGINX — из `/var/log/app/`. Для каждого сервиса настроены два источника, один remap transform и два blackhole sinks. Внутренние метрики Vector передаются в Prometheus через порт `9598`.

## Структура конфигурации

| Файл | Назначение |
|------|------------|
| `install.sh` | Устанавливает Vector 0.57.0, копирует конфигурации, настраивает systemd и запускает сервис |
| `setup-acl.sh` | Создаёт каталог логов и предоставляет пользователю `vector` доступ на чтение |
| `check.sh` | Проверяет версию, конфигурацию, права, сервис и метрики |
| `vector-c.service` | systemd-юнит второго экземпляра Vector (client-c) |
| `render-vector-c.sh` | Собирает `/etc/vector-c/conf.d` из `conf.d` с путями и портом client-c |
| `conf.d/00-metrics.yaml` | Источник внутренних метрик и Prometheus Exporter |
| `conf.d/10-python.yaml` | Обработка python_api и python_gateway |
| `conf.d/20-java.yaml` | Обработка java_auth и java_billing |
| `conf.d/30-nginx.yaml` | Обработка nginx_web и nginx_proxy |

## Установка

На client-B из корня репозитория:

```bash
chmod +x client-b/vector/*.sh
sudo ./client-b/vector/install.sh
sudo ./client-b/vector/check.sh
```

Скрипт определяет архитектуру через `dpkg --print-architecture`:
- `amd64` — пакет для VirtualBox;
- `arm64` — пакет для ARM64.

Устанавливается Vector версии `0.57.0`. Пакет скачивается с GitHub Releases, проверяется по SHA256 и закрепляется через `apt-mark hold`.

Владелец каталога логов — пользователь, запустивший установку через `sudo`. Другого пользователя можно указать через `APP_USER`.

## Как работает конфигурация

Vector загружает все YAML-файлы из `/etc/vector/conf.d/` благодаря запуску через:

```bash
vector --config-dir /etc/vector/conf.d
```

В конфигурации определены шесть источников:

- `python_api_source` и `python_gateway_source` читают файлы Python;
- `java_auth_source` и `java_billing_source` читают файлы Java;
- `nginx_web_source` и `nginx_proxy_source` читают файлы Nginx.

Первый инстанс каждого сервиса подключён к blackhole напрямую, второй проходит через remap transform. События не отправляются во внешнюю систему, но Vector учитывает их в метриках.

Отдельно настроен источник `vector_metrics` типа `internal_metrics`. Sink `prometheus_metrics` типа `prometheus_exporter` публикует метрики на `0.0.0.0:9598`.

Проверка объединённой конфигурации из корня репозитория:

```bash
vector validate --no-environment --config-dir client-b/vector/conf.d
```

## Второй экземпляр vector-c (client-c)

На client-B работают два независимых сервиса Vector. Это позволяет проверять падение одного экспортера отдельно от второго.

| | `vector` (client-b) | `vector-c` (client-c) |
|---|---|---|
| systemd-юнит | `vector.service` + `override.conf` | `vector-c.service` |
| Конфигурация | `/etc/vector/conf.d` | `/etc/vector-c/conf.d` |
| data_dir | `/var/lib/vector` | `/var/lib/vector-c` |
| Логи | `/var/log/app/` | `/var/log/app-c/` |
| Метрики | `:9598` | `:9599` |
| Target в Prometheus | `client-b:9598` | `client-c:9599` |

Отдельных YAML-файлов для client-c в репозитории нет. `install.sh` вызывает `render-vector-c.sh`, который копирует файлы из `conf.d/` и меняет в них только каталог логов, `data_dir` и порт экспортера. Если поменять `conf.d/`, оба экземпляра получат одинаковые изменения после повторного запуска `install.sh`.

Каталог `/var/lib/vector-c` создаёт systemd (`StateDirectory=vector-c`) с владельцем `vector`. Права на `/var/log/app-c/` выдаёт `setup-acl.sh` — по умолчанию он настраивает оба каталога.

Логи для client-c пишет тот же генератор с параметром `--log-dir`:

```bash
python3 client-b/generator/log_generator.py --service all --mode standard --log-dir /var/log/app-c --duration 60
```

Проверка:

```bash
systemctl is-active vector vector-c
curl -fsS http://localhost:9598/metrics | head -n 5
curl -fsS http://localhost:9599/metrics | head -n 5
```

В Prometheus на server-A на странице `/targets` у job `vector` должно быть два target в состоянии `UP`: `client-b:9598` и `client-c:9599`. Если остановить один сервис (`sudo systemctl stop vector-c`), `DOWN` станет только его target.

Метка `host`, которую добавляет сам Vector, у обоих экземпляров одинаковая (это одна ВМ), поэтому различать их нужно по метке `instance`.

## Генерация логов

Генератор поддерживает три сервиса. Пример запуска всех трёх:

```bash
python3 client-b/generator/log_generator.py \
  --service all \
  --python-mode standard \
  --java-mode silent \
  --nginx-mode errors \
  --duration 60
```

После запуска должны появляться файлы:

- `/var/log/app/python_api.log`, `/var/log/app/python_gateway.log`;
- `/var/log/app/java_auth.log`, `/var/log/app/java_billing.log`;
- `/var/log/app/nginx_web.log`, `/var/log/app/nginx_proxy.log`.

## Проверка метрик

На client-B:

```bash
curl -fsS http://localhost:9598/metrics
```

С server-A:

```bash
curl -fsS http://10.0.0.6:9598/metrics
```

Для проверки отдельных источников найди в выводе метрики `vector_component_received_events_total` с соответствующими значениями `component_id`: `python_api_source`, `python_gateway_source`, `java_auth_source`, `java_billing_source`, `nginx_web_source`, `nginx_proxy_source`.

Основная проверка:

```bash
sudo ./client-b/vector/check.sh
```

Скрипт проверяет конфигурацию, ACL, работу службы, запуск через `--config-dir` и наличие метрик всех шести источников.

## Права доступа

Vector работает от системного пользователя `vector`, а не от `root`. Ему предоставляется доступ только на чтение логов.

| Объект | Права | Назначение |
|--------|-------|------------|
| `/var/log/app/` | ACL `user:vector:r-x` | Возможность просматривать каталог |
| Файлы логов | ACL `user:vector:r--` | Чтение логов без возможности изменения |
| `/var/log/app/` | Default ACL | Права для новых файлов |
| `/var/lib/vector/` | Владелец `vector` | Хранение состояния чтения файлов |

Настройка прав выполняется скриптом `setup-acl.sh`.

## Если что-то не работает

- Если в журнале есть `Permission denied`, повторно выполни `sudo ./client-b/vector/setup-acl.sh`, затем перезапусти Vector.
- Если сервис не запускается, проверь конфигурацию командой `vector validate --no-environment --config-dir /etc/vector/conf.d`.
- Если метрики недоступны, проверь состояние службы `systemctl status vector` и доступность порта `9598`.
- Если с server-A метрики не открываются, проверь сетевой доступ к портам `9598` и `9599` на client-B.
- Если не запускается `vector-c`, смотри `journalctl -u vector-c -n 50 --no-pager` и проверь `/etc/vector-c/conf.d` командой `vector validate --no-environment --config-dir /etc/vector-c/conf.d`.

## Ротация логов

При выполнении install.sh устанавливается logrotate и включается
таймер logrotate-app.timer.

Файлы /var/log/app/*.log и /var/log/app-c/*.log ротируются при размере от 32 МиБ.
Хранятся три сжатых архива каждого файла. Проверка повторяется
через 10 секунд после завершения предыдущей.

Используется copytruncate для сохранения исходного файла и его ACL.
Генератор проверяет фактический размер файла перед записью.

Проверка на client-B:

```bash
systemctl list-timers logrotate-app.timer
sudo logrotate -f -s /var/lib/logrotate-app.status /etc/logrotate-app.conf
ls -lh /var/log/app/
getfacl /var/log/app/python_api.log
sudo journalctl -u vector -n 50 --no-pager
```

После ротации счётчик полученных событий Vector должен продолжать
расти. Проверить его можно в Grafana через Prometheus:

```promql
vector_component_received_events_total
```

При copytruncate возможна потеря отдельных записей между копированием
и очисткой файла. При слишком высокой скорости записи генератор
может достичь своего лимита до очередной ротации.
