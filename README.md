# observability

Общий репозиторий группы для 5-й лабораторной по ОСА: сбор логов через Vector `0.57.0` на `client-B` и мониторинг метрик в Prometheus + Grafana на `server-A`.

## Как устроен стенд

- `client-B` (`10.0.0.6`): Python-скрипт пишет JSON и текстовые логи шести инстансов в `/var/log/app/`, Vector `0.57.0` читает их с настроенными правами и ACL, сбрасывает в `blackhole` и отдаёт свои внутренние метрики на `:9598/metrics`. Второй независимый экземпляр `vector-c` (`client-c`) на той же ВМ читает `/var/log/app-c/` и отдаёт метрики на `:9599/metrics`. Также на хосте запущен `node_exporter` (`:9100/metrics`) для мониторинга ОС и заполняемости `/var/log`.
- `server-A` (`10.0.0.5`): Docker Compose с Prometheus (`:9090`), который забирает метрики с `client-b:9598`, `client-c:9599` и `client-b:9100` (плюс правила алертинга `alerts.yml`), и Grafana (`:3000`) с автоподключённым Prometheus и общим дашбордом `Vector Monitoring (Unified)`.

Для исключения необходимости разворачивать виртуальные машины на своем ПК предусмотрен облачный стенд. С руководством по работе с ним можно озакомится по ссылке:
[Руководство по работе со стендом Coder](docs/coder-stand.md)

## Договорённости

Чтобы конфиги из репозитория одинаково работали у всех:

- ОС на обеих ВМ: Ubuntu Server 24.04 LTS (`x86_64` для VirtualBox, `arm64` для UTM)
- IP по умолчанию: `server-A` — `10.0.0.5`, `client-B` — `10.0.0.6`
- Версия Vector: строго `0.57.0`
- Каталог логов на `client-B`: `/var/log/app/`
  - `/var/log/app/` — шесть файлов логов Python, Java и Nginx (по два инстанса каждого сервиса)
  - `/var/log/app/generator.log` — лог действий самого скрипта
- Каталог логов второго экземпляра Vector (client-c): `/var/log/app-c/`

## Структура

- `client-b/generator/` — Python-скрипт генератора логов и режимов работы
- `client-b/vector/` — конфиги Vector `0.57.0` и настройка прав/ACL
- `server-a/prometheus/` — конфиг `prometheus.yml` и правила алертинга `alerts.yml`
- `server-a/grafana/dashboards/` — актуальный JSON дашборда (`vector-monitoring.json`)
- `server-a/grafana/provisioning/datasources/` — автоподключение Prometheus в Grafana

## Запуск server-A (Prometheus + Grafana)

На ВМ `server-A` с установленным Docker и Docker Compose:

```bash
cd server-a
cp .env.example .env
docker compose up -d
```

Если у `client-B` отличается IP от `10.0.0.6`, укажи его в `server-a/.env` в переменных `CLIENT_B_IP` и `CLIENT_C_IP` и перезапусти `docker compose up -d`.

После запуска доступны:
- Prometheus: `http://<IP_server-A>:9090` (таргеты — `/targets`, алерты — `/alerts`)
- Grafana: `http://<IP_server-A>:3000` (логин/пароль из `.env`, по умолчанию `admin`/`admin`)
- Источник данных Prometheus и дашборд `Vector Monitoring (Unified)` подключаются в Grafana автоматически.

## Скриншоты дашборда

### Обзор: состояние потоков, статус Vector и история рестартов

![Обзор дашборда](docs/screenshots/01-overview.png)

### Чтение, обработка и выход: потоки, доля вышедших с этапа и ошибки remap

![Потоки событий и ошибки remap](docs/screenshots/02-event-flow-and-errors.jpg)

![Отброшенные события и таблица ошибок remap](docs/screenshots/03-remap-discarded-table.png)

### Буферизация и потери

![Буферизация и потери](docs/screenshots/04-buffers-and-losses.png)

### Ноды · ОС и диск `/var/log` (`node_exporter`)

![Метрики ОС и диска node_exporter](docs/screenshots/05-node-exporter-tables.png)

## Как работать с репо

Все задачи лежат на Kanban-доске во вкладке **Projects** и помечены спринтами (`sprint-1`, `sprint-2`, `sprint-3`).

1. Бери свободную задачу в Issues/Projects, ставь себя в `Assignees` и переводи карточку в `In Progress`.
2. Создавай отдельную ветку от свежего `main` (либо прямо в Issue справа в блоке `Development` → `Create a branch` — тогда ветка привяжется к задаче автоматически, либо вручную):
   ```bash
   git checkout master
   git pull origin master
   git checkout -b feature/002-vector-install
   ```
3. Делай коммит, пуш и открывай Pull Request в `main` с `Closes #N` в описании — после мержа карточка закроется сама.

Напрямую в `main` не пушим, чтобы не ловить конфликты.
