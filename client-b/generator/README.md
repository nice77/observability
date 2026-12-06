# Генератор логов

Генератор имитирует три сервиса, у каждого по два инстанса.
Питон и джава пишут логи в JSON, третий сервис (nginx) — обычным текстом.

Инстансы и файлы в `/var/log/app/`:

| Сервис | Инстансы | Файлы |
|--------|----------|-------|
| python | `api`, `gateway` | `python_api.log`, `python_gateway.log` |
| java | `auth`, `billing` | `java_auth.log`, `java_billing.log` |
| nginx | `web`, `proxy` | `nginx_web.log`, `nginx_proxy.log` |

Плюс `generator.log` — что запускали, когда и в каком режиме.

Есть 3 режима:
- standard - один лог в секунду
- stress - логи без задержки
- silent - логи не пишутся

Запуск из корня проекта:

```bash
python3 client-b/generator/log_generator.py --mode standard
```

Для других режимов просто меняем standard на stress или silent.

По умолчанию работает 60 сек, время можно поменять через
--duration. Остановка через Ctrl+C.

Еще можно указать количество событий через --max-events
и скорость через --rate.

По умолчанию запускается только python (оба инстанса). Можно выбрать
сервис через --service python|java|nginx|all, а режим задать отдельно
для каждого через --python-mode, --java-mode и --nginx-mode. Сменить
режим на лету можно через --change, например
`--change java:5:stress` (через 5 секунд перевести java в stress).

Пример текстового лога nginx:

```
2026-12-05 12:00:00 INFO [nginx-service:web] Request processed successfully method=GET status=200 latency=12.34ms request_id=...
```

Поставил ограничение на файл в 256 МиБ, чтобы не забить диск.
Можно поменять через --max-file-mib.

Тесты тоже добавил, запускать так:

```bash
python3 -m unittest discover -s client-b/generator -v
```

Проверял пока на винде, все 3 режима работают.
За 5 сек в stress получилось около 715к событий.
В silent файл не меняется.

Осталось проверить с vector на виртуалке.
