# Проверка стенда ЛР №5 (Issue #7)

**Author: Chumakov Arseniy**
**Issue: #7**

**Обновлено в #15 (Kolchev Alexey):** проверка трёх сервисов, шести инстансов и секций
`transform` (см. разделы 5 и 6).

Проверки выполнять после [настройки сети](network-setup.md). Команды для локальных Ubuntu ВМ; для общего Coder-стенда использовать отдельные указания в конце.

## 1. Подготовка обеих ВМ

```bash
sudo apt update
sudo apt install -y git curl python3
git clone https://github.com/nice77/observability.git
cd observability
```

Если репозиторий уже скачан, обновить свою рабочую копию без потери локальных изменений. Проверить `git status` и `git log -1 --oneline`.

## 2. client-B: Vector и генератор

Использовать инструкции из [client-b/vector/README.md](../client-b/vector/README.md) и [client-b/generator/README.md](../client-b/generator/README.md).

```bash
chmod +x client-b/vector/*.sh
sudo ./client-b/vector/install.sh
sudo ./client-b/vector/check.sh
vector --version
systemctl is-active vector vector-c
getfacl /var/log/app /var/log/app-c
ss -lnt | grep -E ':959[89]'
curl -fsS http://127.0.0.1:9598/metrics | head -n 15
curl -fsS http://127.0.0.1:9599/metrics | head -n 15
```

Ожидается Vector 0.57.0, active, ACL для пользователя vector и метрики. Генератор пишет шесть файлов: `python_api.log`, `python_gateway.log`, `java_auth.log`, `java_billing.log`, `nginx_web.log`, `nginx_proxy.log`; Python и Java — JSON, Nginx — текст. Если файлов ещё нет, сначала запустить генератор от пользователя-владельца каталога логов (не от root):

```bash
python3 client-b/generator/log_generator.py --service all --mode standard --duration 60
```

В другом терминале:

```bash
tail -n 3 /var/log/app/python_api.log
sudo -u vector head -n 1 /var/log/app/python_api.log
curl -fsS http://localhost:9598/metrics | grep 'vector_component_.*events_total' | head -n 20
```

При включённом UFW разрешить TCP 9598 и 9599 только от server-A: `sudo ufw allow from 10.0.0.5 to any port 9598,9599 proto tcp`. Для другого IP заменить адрес. Не отключать firewall целиком.

## 3. server-A: доступность экспортера и Docker Compose

```bash
ping -c 4 10.0.0.6
curl -fsS --connect-timeout 3 --max-time 8 http://10.0.0.6:9598/metrics | head -n 15
curl -fsS --connect-timeout 3 --max-time 8 http://10.0.0.6:9599/metrics | head -n 15
```

Ожидаются строки с метриками Vector. Если ping проходит, но HTTP нет, проверить на client-B службу Vector, прослушивание `0.0.0.0:9598` и firewall.

На Ubuntu 24.04, если Docker ещё не установлен, использовать официальный [гайд Docker Engine для Ubuntu](https://docs.docker.com/engine/install/ubuntu/) с Compose plugin. После установки проверить `sudo docker version` и `sudo docker compose version`.

Из корня репозитория:

```bash
cd server-a
cp -n .env.example .env
# При необходимости изменить CLIENT_B_IP и задать пароль Grafana в .env.
# Не коммитить .env с паролями.
sudo docker compose up -d
sudo docker compose ps
curl -fsS http://localhost:9090/-/ready
curl -fsS http://localhost:3000/api/health
```

При изменении CLIENT_B_IP перезапустить Compose (`sudo docker compose up -d`); Prometheus использует имя `client-b` из `extra_hosts`. Если сеть или настройки изменились, проверить фактический адрес: `sudo docker compose exec prometheus cat /etc/hosts`. Docker публикует порты на всех интерфейсах по текущему compose; использовать только изолированную лабораторную сеть/NAT, не выставлять их в интернет. После запуска вернуться в корень (`cd ..`).

## 4. Prometheus и Grafana

В браузере открыть `http://10.0.0.5:9090/targets` (при NAT port forwarding с хоста — `http://127.0.0.1:9090/targets`). У цели `client-b:9598` в job `vector` должно быть состояние UP. После запуска Vector дождаться хотя бы одного scrape (интервал 5 секунд). В Prometheus выполнить `up{job="vector"}` — для нужного instance значение 1.

Открыть Grafana `http://10.0.0.5:3000` (либо хостовый проброшенный порт). Авторизоваться данными из локального `.env`. В Explore выбрать Prometheus (он уже подключён через provisioning, адрес `http://prometheus:9090`). Выполнить:

```promql
up{job="vector"}
```

Ожидается 1 для нужного instance. Затем при работающем генераторе проверить:

```promql
vector_component_received_events_total{component_id="python_api_source"}
```

```promql
rate(vector_component_received_events_total{component_id="python_api_source"}[1m])
```

Разделение по сервисам, инстансам и видам компонентов:

```promql
count by (component_kind) (vector_component_received_events_total)
```

```promql
sum by (component_id) (rate(vector_component_received_events_total{component_kind="transform"}[1m]))
```

Ожидается наличие серии и положительная скорость во время записи. Нулевое значение допустимо при отсутствии событий, а пустая серия не равна нулю: при необходимости проверить наличие метрики в `/metrics` и интервал сбора. Для первой демонстрации не требуется готовый дашборд.

## 5. Автоматическая проверка

Одна команда проверяет конфигурацию, метрики и интеграцию. На server-A из корня репозитория:

```bash
bash scripts/check_stand.sh
```

Что проверяется:

1. **`vector validate` по всему `conf.d`** — `vector validate --no-environment --config-dir` для каталога из четырёх файлов (`00-metrics.yaml` + по одному на сервис). Если Vector установлен на client-B, а скрипт запускается на server-A, доступ передаётся по ssh: `VECTOR_SSH=student@10.0.0.6 bash scripts/check_stand.sh`.
2. **Метрики на `:9598/metrics`** — компоненты всех трёх видов: `source`, `transform`, `sink`.
3. **Три сервиса по два инстанса** — `python_api_source` / `python_gateway_source`, `java_auth_source` / `java_billing_source`, `nginx_web_source` / `nginx_proxy_source`. Если инстанс не отдаёт метрики, выводится `[FAIL]` с именем сервиса и числом найденных источников.
4. **Секции `transform`** — `python_gateway_transform`, `java_billing_transform`, `nginx_proxy_transform` должны получать и передавать события; transform с нулевым входом при живом source — `[FAIL]`.
5. **`prometheus_exporter` и ошибки компонентов** — отсутствие экспортёра это `[FAIL]`, ошибки `vector_component_errors_total` выводятся предупреждением.
6. **Prometheus и Grafana** (только `--local`) — readiness, состояние target `job="vector"` / `instance="client-b:9598"`, health базы Grafana.

Коды возврата: `0` — обязательные проверки прошли; `1` — есть хотя бы один `[FAIL]`; `2` — нет обязательной утилиты (`curl`, `python3`).

Локальные проверки Vector (версия, ACL, systemd, права на логи) остаются в `client-b/vector/check.sh`; `check_stand.sh` проверяет стенд целиком — конфигурацию, метрики всех сервисов и интеграцию с Prometheus/Grafana. Краткая справка по режимам — `bash scripts/check_stand.sh --help`.

| Переменная | Назначение | По умолчанию |
|---|---|---|
| `CLIENT_B_IP` / `SERVER_A_IP` | адреса ВМ | `10.0.0.6` / `10.0.0.5` |
| `VECTOR_URLS` | список экспортёров через пробел | `http://10.0.0.6:9598` |
| `VECTOR_CONF_DIR` | каталог конфигураций | `/etc/vector/conf.d`, затем `client-b/vector/conf.d` |
| `VECTOR_SSH` | проверять `conf.d` на другой ВМ | не задано |
| `VECTOR_INSTANCE` / `PROM_JOB` | target в Prometheus | `client-b:9598` / `vector` |
| `STAND_INSTANCES` | инстансов на сервис | `2` |
| `STAND_TRANSFORM_STRICT` | `0` — считать отсутствие transform предупреждением | `1` |

Примеры:

```bash
CLIENT_B_IP=192.168.64.6 SERVER_A_IP=192.168.64.5 bash scripts/check_stand.sh
VECTOR_SSH=student@10.0.0.6 bash scripts/check_stand.sh
bash scripts/check_stand.sh --coder
```

Дождаться первого scrape перед запуском. Grafana Explore и рост счётчиков проверять отдельно вручную. Скрипт ничего не меняет в системе, проверяет TLS штатно, без отключения проверки сертификатов.

## 6. Чек-лист перед демонстрацией 12 декабря

### Конфигурация

- [ ] Обе ВМ запущены, адреса соответствуют схеме (`server-A` — `10.0.0.5`, `client-B` — `10.0.0.6`).
- [ ] Маршрут между ВМ есть: `ping` или `curl` до `:9598` проходит.
- [ ] `vector --version` → `0.57.0`, `systemctl is-active vector` → `active`.
- [ ] В `/etc/vector/conf.d` лежат четыре файла: `00-metrics.yaml`, `10-python.yaml`, `20-java.yaml`, `30-nginx.yaml`.
- [ ] `sudo -u vector vector validate --no-environment --config-dir /etc/vector/conf.d` завершается без ошибок.
- [ ] systemd запускает Vector с `--config-dir /etc/vector/conf.d` (`systemctl show vector -p ExecStart`).

### Логи и инстансы

- [ ] Генератор запущен на всех шести инстансах: `python_api`, `python_gateway`, `java_auth`, `java_billing`, `nginx_web`, `nginx_proxy`.
- [ ] В `/var/log/app` шесть файлов логов и `generator.log`; Python и Java пишут JSON, Nginx — текст.
- [ ] ACL позволяют читать файлы от имени `vector` (`getfacl /var/log/app`).

### Метрики

- [ ] `curl -fsS http://10.0.0.6:9598/metrics` отвечает.
- [ ] В метриках есть все три вида компонентов: 6 `source`, 3 `transform`, 7 `sink` (6 `blackhole` + `prometheus_exporter`).
- [ ] У каждого сервиса видно по 2 source; у каждого transform `received_events_total` больше нуля.
- [ ] Ошибок в компонентах нет (кроме моментов, когда демонстрируется режим `errors`).

### Prometheus и Grafana

- [ ] `curl -fsS http://localhost:9090/-/ready` и `curl -fsS http://localhost:3000/api/health` отвечают.
- [ ] В Prometheus Targets цель `client-b:9598` в состоянии UP.
- [ ] `up{job="vector"}` → 1.
- [ ] `count by (component_kind) (vector_component_received_events_total)` показывает source/transform/sink.
- [ ] В Grafana Explore видны метрики transform по каждому сервису и инстансу.

### Автоматическая проверка

- [ ] `bash scripts/check_stand.sh` завершился с кодом `0`, в выводе нет строк, начинающихся с `[FAIL]`.
- [ ] Вывод скрипта сохранён как доказательство проверки.
- [ ] Скриншоты Targets и Explore сохранены; пароли и частные данные в них не попадают.


## 7. Общий Coder-стенд

Доступ к стенду осуществляется через ZeroTier и Coder.
Каждый участник работает в отдельном Docker-контейнере.

В контейнере можно проверить конфигурацию Vector без установки системной службы.
Для этого создаются временные каталоги логов, состояния и конфигураций:

```bash
mkdir -p ~/lab5-runtime/vector-data
mkdir -p ~/lab5-runtime/logs
mkdir -p ~/lab5-runtime/conf.d

touch ~/lab5-runtime/logs/python_api.log ~/lab5-runtime/logs/python_gateway.log
touch ~/lab5-runtime/logs/java_auth.log ~/lab5-runtime/logs/java_billing.log
touch ~/lab5-runtime/logs/nginx_web.log ~/lab5-runtime/logs/nginx_proxy.log
```

Копирование конфигураций с заменой системных путей на пользовательские:

```bash
for file in client-b/vector/conf.d/*.yaml; do
    name=$(basename "$file")
    sed \
      -e "s|/var/lib/vector|$HOME/lab5-runtime/vector-data|g" \
      -e "s|/var/log/app|$HOME/lab5-runtime/logs|g" \
      "$file" > "$HOME/lab5-runtime/conf.d/$name"
done
```

Проверка всех конфигурационных файлов:

```bash
vector validate --no-environment --config-dir ~/lab5-runtime/conf.d
```

Запуск Vector:

```bash
vector --config-dir ~/lab5-runtime/conf.d
```

В другом терминале запустить генератор:

```bash
python3 client-b/generator/log_generator.py \
  --service all \
  --python-mode standard \
  --java-mode standard \
  --nginx-mode standard \
  --duration 15 \
  --log-dir ~/lab5-runtime/logs
```

Проверить метрики:

```bash
curl -fsS http://localhost:9598/metrics
```

В выводе должны присутствовать метрики для источников `python_api_source`, `python_gateway_source`, `java_auth_source`, `java_billing_source`, `nginx_web_source`, `nginx_proxy_source`.

Автоматическая проверка из контейнера (конфигурация `~/lab5-runtime/conf.d`
и локальный экспортёр `:9598`):

```bash
VECTOR_CONF_DIR=~/lab5-runtime/conf.d bash scripts/check_stand.sh --coder
```

В режиме `--coder` проверяются `conf.d`, шесть source, три transform и sink;
Prometheus и Grafana пропускаются — их состояние смотреть в браузере.