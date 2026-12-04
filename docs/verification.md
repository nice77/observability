# Проверка стенда ЛР №5 (Issue #7)

**Author: Chumakov Arseniy**
**Issue: #7**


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
systemctl is-active vector
getfacl /var/log/app
ss -lnt | grep ':9598'
curl -fsS http://127.0.0.1:9598/metrics | head -n 15
```

Ожидается Vector 0.57.0, active, ACL для пользователя vector и метрики. Если python.log ещё не существует, сначала запустить генератор от пользователя-владельца каталога логов (не от root):

```bash
python3 client-b/generator/log_generator.py --mode standard --duration 60
```

В другом терминале:

```bash
tail -n 3 /var/log/app/python.log
sudo -u vector head -n 1 /var/log/app/python.log
curl -fsS http://localhost:9598/metrics | grep 'vector_component_.*events_total' | head -n 20
```

При включённом UFW разрешить TCP 9598 только от server-A: `sudo ufw allow from 10.0.0.5 to any port 9598 proto tcp`. Для другого IP заменить адрес. Не отключать firewall целиком.

## 3. server-A: доступность экспортера и Docker Compose

```bash
ping -c 4 10.0.0.6
curl -fsS --connect-timeout 3 --max-time 8 http://10.0.0.6:9598/metrics | head -n 15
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
vector_component_received_events_total{component_id="python_logs"}
```

```promql
rate(vector_component_received_events_total{component_id="python_logs"}[1m])
```

Ожидается наличие серии и положительная скорость во время записи. Нулевое значение допустимо при отсутствии событий, а пустая серия не равна нулю: при необходимости проверить наличие метрики в `/metrics` и интервал сбора. Для первой демонстрации не требуется готовый дашборд.

## 5. Автоматическая проверка

На server-A из корня репозитория:

```bash
bash scripts/check_stand.sh
```

Для отличающихся адресов:

```bash
CLIENT_B_IP=192.168.64.6 SERVER_A_IP=192.168.64.5 bash scripts/check_stand.sh
```

Проверяет ICMP (информационно), HTTP Vector с образцами метрик, readiness Prometheus, состояние конкретного target и Grafana database health. Скрипт не меняет систему; 0 — все обязательные проверки успешны, 1 — минимум одна не прошла, 2 — нет обязательной утилиты. Дождаться первого scrape перед запуском. Grafana Explore и рост счётчиков проверять отдельно вручную. При необходимости изменить `VECTOR_INSTANCE`, `VECTOR_URL`, `PROMETHEUS_URL`, `GRAFANA_URL` через переменные окружения. Скрипт проверяет TLS штатно, без отключения проверки сертификатов.

## 6. Чек-лист перед демонстрацией

- [ ] Обе ВМ запущены, имена и адреса соответствуют схеме.
- [ ] Маршрут между ВМ есть, ping или HTTP проходит.
- [ ] Vector 0.57.0 работает; ACL позволяют читать лог от имени vector.
- [ ] Генератор пишет JSON в python.log.
- [ ] С server-A получены метрики через curl на 9598.
- [ ] Prometheus и Grafana запущены, 9090 и 3000 доступны.
- [ ] В Prometheus Targets нужная цель UP.
- [ ] В Grafana Explore видна серия up=1 и метрики Vector.
- [ ] При standard счётчик событий растёт.
- [ ] Скрипт диагностики завершился с кодом 0.

Сохранить вывод `check_stand.sh`, скрин Targets и Explore как доказательство проверки; не включать пароли и частные данные.

## 7. Общий Coder-стенд

Доступ к стенду осуществляется через ZeroTier и Coder.
Каждый участник работает в отдельном Docker-контейнере.

В контейнере отсутствует каталог /var/lib/vector,
поэтому для запуска Vector создаются пользовательские каталоги.

```bash
mkdir -p ~/lab5-runtime/vector-data
mkdir -p ~/lab5-runtime/logs
touch ~/lab5-runtime/logs/python.log

sed -e "s|/var/lib/vector|$HOME/lab5-runtime/vector-data|g" \
    -e "s|/var/log/app|$HOME/lab5-runtime/logs|g" \
    client-b/vector/vector.yaml > ~/lab5-runtime/vector.yaml

vector validate ~/lab5-runtime/vector.yaml
vector --config ~/lab5-runtime/vector.yaml
```

В другом терминале запустить генератор:

```bash
python3 client-b/generator/log_generator.py \
  --mode standard \
  --log-dir ~/lab5-runtime/logs \
  --duration 15
```

Проверить метрики:

```bash
curl -fsS http://localhost:9598/metrics
```

Прямой доступ к Prometheus закрыт администратором.
ICMP внутри контейнера ограничен.
Grafana доступна через браузер.

Вместо Explore используется редактор запросов панели
дашборда Grafana с источником данных Prometheus.

Запрос для проверки доступности источников:

```promql
up{job="vector-students"}
```

Запрос для проверки обработанных логов:

```promql
vector_component_received_events_total{component_id="python_logs"}
```

Свой источник можно определить по меткам student,
workspace и host.

Автоматическая проверка из Coder:

```bash
bash scripts/check_stand.sh --coder
```

Этот режим проверяет локальный экспортер Vector.
Prometheus и Grafana проверяются отдельно через браузер.
Код 0 означает успех автоматических проверок,
а не всей удалённой инфраструктуры.

## 8. Результаты тестирования от 04.12.2026

Исполнитель: Chumakov Arseniy.

| Проверка | Результат |
|---|---|
| Подключение через ZeroTier и Coder | OK |
| Vector 0.57.0 | OK |
| Python 3.12.3 | OK |
| Генерация JSON-логов | 15 событий |
| Получено Vector | 15 событий |
| Обработано Blackhole | 15 событий |
| Потери в данном тесте | 0 |
| Экспортер метрик 9598 | OK |
| Сбор метрик Prometheus | OK |
| Отображение метрик Grafana | OK |
| Значение up | 1 |
| Прямой доступ к Prometheus | Ограничен администратором |
| ICMP в контейнере | Operation not permitted |

Цепочка Python - Vector - Prometheus - Grafana
проверена на общем удалённом стенде.

Проверка инструкции на двух чистых локальных ВМ
Ubuntu 24.04, включая ACL, остаётся отдельной задачей.
