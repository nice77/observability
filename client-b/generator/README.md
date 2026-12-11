# Генератор логов

Генератор имитирует три сервиса, у каждого по два инстанса.
Python и Java пишут логи в JSON, третий сервис (nginx) — обычным текстом.

Инстансы и файлы в `/var/log/app/`:

| Сервис | Инстансы | Файлы | Формат |
|--------|----------|-------|--------|
| python | `api`, `gateway` | `python_api.log`, `python_gateway.log` | JSON |
| java | `auth`, `billing` | `java_auth.log`, `java_billing.log` | JSON |
| nginx | `web`, `proxy` | `nginx_web.log`, `nginx_proxy.log` | текст |

Плюс `generator.log` — человекочитаемый журнал: что запускали, когда и в каком режиме.

## Режимы работы

- `standard` — один лог в секунду
- `stress` — логи без задержки
- `silent` — логи не пишутся
- `errors` — чередуются валидные `ERROR`/`CRITICAL`, битые строки и `UNEXPECTED_FORMAT`

Запуск из корня проекта:

```bash
python3 client-b/generator/log_generator.py --mode standard
```

По умолчанию запускается только `python` (оба инстанса). Можно выбрать сервис через `--service python|java|nginx|all`, задать режим отдельно для каждого через `--python-mode`, `--java-mode`, `--nginx-mode` и переключить режим на лету через `--change`, например `--change java:5:stress`.

## Демо-сценарий

Готовый сценарий прогоняет все 3 сервиса (6 инстансов) через 3 этапа (`standard`, `silent`, `stress`, `errors`). Флаг `--duration` задаёт длительность каждого этапа:

```bash
python3 client-b/generator/log_generator.py --scenario demo --duration 15
```

## Пример текстового лога nginx

```text
2026-12-05 12:00:00 INFO [nginx-service:web] Request processed successfully method=GET status=200 latency=12.34ms request_id=...
```

Ограничение размера каждого файла по умолчанию — 256 МиБ (меняется через `--max-file-mib`).

## Тесты

```bash
python3 -m unittest discover -s client-b/generator -v
```
