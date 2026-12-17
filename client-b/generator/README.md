# Генератор логов

Генератор имитирует три сервиса, у каждого по два инстанса.
Python и Java записывают логи в JSON, Nginx — в текстовом формате.

## Инстансы

| Сервис | Инстансы | Файлы | Формат |
|---|---|---|---|
| python | api, gateway | python_api.log, python_gateway.log | JSON |
| java | auth, billing | java_auth.log, java_billing.log | JSON |
| nginx | web, proxy | nginx_web.log, nginx_proxy.log | текст |

По умолчанию файлы сохраняются в `/var/log/app/`.
Файл `generator.log` содержит журнал работы генератора.

## Режимы работы

- `standard` — одно событие в секунду.
- `stress` — генерация событий без задержки.
- `silent` — события не записываются.
- `errors` — чередование валидных ошибок, поврежденных записей и записей неожиданного формата.

Пример запуска:

```bash
python3 client-b/generator/log_generator.py --mode standard
```

По умолчанию запускаются два инстанса Python.

Параметр `--service` позволяет выбрать python, java, nginx или all.
Параметры `--python-mode`, `--java-mode` и `--nginx-mode`
задают режимы отдельных сервисов.

Для переключения режима во время работы используется параметр
`--change`, например `--change java:5:stress`.
Вместо сервиса можно указать один инстанс: `--change python_gateway:5:silent`.

## Запуск на одном инстансе

Чтобы запустить только один инстанс, есть параметр `--instance`.
Имя можно писать коротко (`gateway`) или полностью, как называется файл (`python_gateway`).
Остальные инстансы тогда не запускаются.

```bash
# stress только на python_gateway
python3 client-b/generator/log_generator.py --instance gateway --mode stress --duration 60

# silent только на python_gateway
python3 client-b/generator/log_generator.py --instance python_gateway --mode silent --duration 60

# то же для второго Vector (client-c), у него свой каталог логов
python3 client-b/generator/log_generator.py --instance gateway --mode stress --log-dir /var/log/app-c --duration 60
```

Если надо, чтобы все инстансы писали логи, а один замолчал или ушел в stress,
то используется `--change` с именем инстанса. Число в середине это через сколько
секунд после запуска сменить режим (0 значит сразу).

```bash
# все шесть инстансов в standard, python_gateway сразу молчит
python3 client-b/generator/log_generator.py --service all --mode standard --change python_gateway:0:silent --duration 120

# все шесть в standard, через 30 секунд python_gateway уходит в stress
python3 client-b/generator/log_generator.py --service all --mode standard --change python_gateway:30:stress --duration 120
```

`--instance` не работает вместе с `--service all`, с другим сервисом
(например `--instance gateway --service java`) и с `--scenario demo`, будет ошибка.

## Параметры нагрузки

| Параметр | Что задает | По умолчанию |
|---|---|---|
| `--duration` | сколько секунд работает генератор | 60 |
| `--rate` | сколько событий в секунду пишет каждый инстанс, 0 = без задержки | standard 1, errors 20, stress без задержки |
| `--message-size` | длина каждой строки лога в байтах | строки не дополняются |
| `--max-events` | после скольких событий на инстанс остановиться | без ограничения |
| `--max-file-mib` | максимальный размер файла в МиБ | 256 |

Например stress на `java_billing`: 500 событий в секунду, строки по 2000 байт, 2 минуты:

```bash
python3 client-b/generator/log_generator.py --instance billing --mode stress --rate 500 --message-size 2000 --duration 120
```

С `--message-size` строка добивается до нужной длины полем `payload`.
В JSON это поле `"payload": "xxx..."`, у Nginx в конец строки дописывается ` payload=xxx...`.
Если строка и так длиннее, она не обрезается. Максимум 100000 байт, потому что
source `file` в Vector по умолчанию выкидывает строки длиннее 100 КиБ.
В режиме silent `--rate`, `--max-events` и `--message-size` смысла не имеют, с ними будет ошибка.

## Что выводится при запуске

Перед стартом генератор пишет в терминал и в generator.log все параметры, с которыми его запустили:

```text
[2026-12-17T18:01:42.417294+00:00] Параметры запуска:
  инстансы: python_gateway (stress)
  смены режима: нет
  длительность: 60 с
  частота: по умолчанию для режима (standard: 1 событие/с, errors: 20 событий/с, stress: без задержки)
  каталог логов: /var/log/app
  размер сообщения: 1000 байт
  максимум событий: без ограничения
  максимальный размер файла: 256 МиБ
```

Все параметры с описанием: `python3 client-b/generator/log_generator.py --help`
## Демо-сценарий

Сценарий запускает все три сервиса и демонстрирует различные
режимы генерации. Параметр `--duration` задает длительность этапа.

```bash
python3 client-b/generator/log_generator.py --scenario demo --duration 15
```

## Пример текстового лога Nginx

```text
2026-12-05 12:00:00 INFO [nginx-service:web] Request processed successfully method=GET status=200 latency=12.34ms request_id=...
```

Максимальный размер каждого файла по умолчанию составляет 256 МиБ.
Ограничение изменяется параметром `--max-file-mib`.

## Терминальный мониторинг

Во время работы генератора каждую секунду выводится таблица
состояния всех выбранных инстансов.

Пример запуска:

```bash
python3 client-b/generator/log_generator.py --service all --python-mode standard --java-mode stress --nginx-mode silent --duration 10
```

Пример вывода:

```text
GENERATOR STATUS
Service | Instance | Mode     | Events/s | Size     | File               | State
--------+----------+----------+----------+----------+--------------------+--------
java    | auth     | stress   | 36493.6  | 10.5 MiB | java_auth.log      | RUNNING
java    | billing  | stress   | 34389.8  | 10.0 MiB | java_billing.log   | RUNNING
nginx   | proxy    | silent   | 0.0      | 0.0 B    | nginx_proxy.log    | RUNNING
nginx   | web      | silent   | 0.0      | 0.0 B    | nginx_web.log      | RUNNING
python  | api      | standard | 1.0      | 268.0 B  | python_api.log     | RUNNING
python  | gateway  | standard | 1.0      | 272.0 B  | python_gateway.log | RUNNING
```

Столбцы таблицы:

- Service — имя сервиса.
- Instance — имя инстанса.
- Mode — текущий режим генерации.
- Events/s — интервальная оценка скорости записи событий.
- Size — размер файла на момент последнего обновления состояния.
- File — имя файла логов.
- State — состояние инстанса (RUNNING или STOPPED).

Скорость рассчитывается по изменению счетчика событий между
последовательными снимками состояния. При первом выводе и после
остановки инстанса вместо скорости отображается прочерк.

Мониторинг выполняется в отдельном потоке. Доступ к общему
состоянию защищен блокировкой.

Терминальный вывод одновременно записывается в generator.log
в кодировке UTF-8 без управляющих ANSI-последовательностей.

## Результаты тестирования мониторинга

11 декабря 2026 года выполнен десятисекундный тест на Windows.

| Инстанс | Режим | Количество событий |
|---|---|---:|
| python_api | standard | 10 |
| python_gateway | standard | 10 |
| java_auth | stress | 360062 |
| java_billing | stress | 348034 |
| nginx_web | silent | 0 |
| nginx_proxy | silent | 0 |
| Всего | | 708116 |

Все шесть инстансов корректно завершили работу.
Размеры файлов соответствовали итоговым показателям мониторинга.
В журнале отсутствовали ANSI-коды.

Результаты относятся к конкретному тестовому запуску и не являются
гарантированными показателями производительности.

Проверка на общем Linux-стенде не проводилась.

## Проверка запуска на одном инстансе

Проверял 17 декабря 2026 на Ubuntu 24.04, Vector 0.57.0 и конфигах из `client-b/vector/conf.d`.

| Команда | Что показали метрики Vector |
|---|---|
| `--instance gateway --mode stress --message-size 1000 --duration 3` | `python_gateway_source` получил 19982 события, `python_api_source` 0, строки по 1000 байт, у `python_gateway_transform` нет ошибок и отброшенных событий |
| `--instance nginx_proxy --mode standard --rate 50 --max-events 20 --message-size 800 --duration 3` | `nginx_proxy_transform` получил и отдал 20 событий, ошибок разбора нет |
| `--service all --mode standard --change python_gateway:0:silent --duration 4` | у `python_gateway_source` счетчик не поменялся, у остальных пяти source вырос |
## Автоматические тесты

```bash
python3 -m unittest discover -s client-b/generator -v
```