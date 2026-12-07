# Генератор логов

Генератор имитирует три сервиса: `python`, `java` и `nginx`. Каждый сервис
пишет в отдельный файл в `/var/log/app`, а действия самого генератора и точное
время переключений записываются в `/var/log/app/generator.log`.

Поддерживаются четыре режима:

- `standard` — одно событие в секунду;
- `stress` — непрерывная запись без задержки;
- `silent` — сервис временно не пишет события;
- `errors` — чередование валидных `ERROR`/`CRITICAL`, битого JSON и строк
  неожиданного текстового формата.

## Обычный запуск

По умолчанию запускается только Python-сервис в режиме `standard` на 60 секунд:

```bash
python3 client-b/generator/log_generator.py
```

Запуск всех сервисов с разными режимами:

```bash
python3 client-b/generator/log_generator.py \
  --service all \
  --python-mode standard \
  --java-mode silent \
  --nginx-mode errors \
  --duration 60
```

Режим можно поменять во время работы. Формат значения `--change`:
`SERVICE:SECOND:MODE`.

```bash
python3 client-b/generator/log_generator.py \
  --service all \
  --change python:15:stress \
  --change java:20:standard \
  --change nginx:30:errors \
  --duration 45
```

Дополнительные параметры:

- `--rate N` — общая заданная скорость для активных сервисов;
- `--max-events N` — максимальное число событий каждого сервиса;
- `--max-file-mib N` — ограничение размера каждого файла, по умолчанию 256 МиБ;
- `--log-dir PATH` — каталог логов, по умолчанию `/var/log/app`.

## Демо-сценарий

Готовый сценарий запускает все три сервиса одновременно и автоматически
проходит три этапа:

1. `python=standard`, `java=silent`, `nginx=stress`;
2. `python=silent`, `java=errors`, `nginx=standard`;
3. `python=stress`, `java=standard`, `nginx=errors`.

`--duration` задаёт длительность каждого этапа, а не всего сценария:

```bash
python3 client-b/generator/log_generator.py \
  --scenario demo \
  --duration 15
```

Во время демонстрации появляются файлы `python.log`, `java.log`, `nginx.log`
и `generator.log`. Ограничение `--max-events` можно использовать для короткой
тестовой проверки, не создавая большой объём данных.

## Тесты

Из корня репозитория:

```bash
python3 -m unittest discover -s client-b/generator -v
```

Тесты проверяют четыре режима, три параллельных сервиса, переключение режимов,
demo-сценарий, неожиданные форматы, ограничение размера файлов и обработку
неправильных параметров.
