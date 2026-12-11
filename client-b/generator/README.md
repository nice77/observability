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

## Автоматические тесты

```bash
python3 -m unittest discover -s client-b/generator -v
```