
import argparse
import json
import random
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


# Генерация одного события приложения
def build_log_record(mode):
    status_code = random.choice([200, 200, 200, 201, 400, 404, 500])

    if status_code >= 500:
        level = "ERROR"
        message = "Internal server error"
    elif status_code >= 400:
        level = "WARNING"
        message = "Client request failed"
    else:
        level = "INFO"
        message = "Request processed successfully"

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "service": "python-service",
        "mode": mode,
        "level": level,
        "message": message,
        "status_code": status_code,
        "latency_ms": round(random.uniform(5, 500), 2),
        "request_id": str(uuid4())
    }


# Запись действий самого генератора
def write_generator_log(log_file, message):
    timestamp = datetime.now(timezone.utc).isoformat()
    line = f"[{timestamp}] {message}"

    with log_file.open("a", encoding="utf-8") as file:
        file.write(line + "\n")

    print(line)


def main():
    parser = argparse.ArgumentParser(
        description="Генератор логов приложения"
    )

    parser.add_argument(
        "--mode",
        choices=["standard", "stress", "silent"],
        default="standard"
    )
    parser.add_argument("--log-dir", default="/var/log/app")
    parser.add_argument("--duration", type=int, default=60)
    parser.add_argument("--rate", type=int, default=None)
    parser.add_argument("--max-events", type=int, default=None)
    parser.add_argument("--max-file-mib", type=int, default=256)

    args = parser.parse_args()

    # Проверка параметров запуска
    if args.duration <= 0:
        parser.error("Длительность должна быть больше нуля")

    if args.rate is not None and args.rate < 0:
        parser.error("Скорость не может быть отрицательной")

    if args.max_events is not None and args.max_events <= 0:
        parser.error("Количество событий должно быть больше нуля")

    if args.max_file_mib <= 0:
        parser.error("Размер файла должен быть больше нуля")

    if args.mode == "silent":
        if args.rate is not None or args.max_events is not None:
            parser.error("В режиме silent используется длительность")

    log_dir = Path(args.log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)

    app_log = log_dir / "python.log"
    generator_log = log_dir / "generator.log"

    # Выбор задержки между событиями
    if args.rate is not None:
        delay = 1 / args.rate if args.rate > 0 else 0
    elif args.mode == "standard":
        delay = 1
    else:
        delay = 0

    max_size = args.max_file_mib * 1024 * 1024
    start_time = time.monotonic()
    count = 0
    reason = "время работы истекло"

    write_generator_log(
        generator_log,
        f"Запуск python-service. Режим: {args.mode}"
    )

    try:
        if args.mode == "silent":
            write_generator_log(
                generator_log,
                "Запись логов приложения приостановлена"
            )
            time.sleep(args.duration)

        else:
            with app_log.open(
                "a", encoding="utf-8", newline="\n"
            ) as file:
                file_size = app_log.stat().st_size

                while time.monotonic() - start_time < args.duration:
                    record = build_log_record(args.mode)
                    line = json.dumps(record) + "\n"
                    line_size = len(line.encode("utf-8"))

                    if file_size + line_size > max_size:
                        reason = "достигнут максимальный размер файла"
                        break

                    file.write(line)
                    file.flush()

                    count += 1
                    file_size += line_size

                    if args.max_events is not None:
                        if count >= args.max_events:
                            reason = "достигнуто количество событий"
                            break

                    remaining = args.duration - (
                        time.monotonic() - start_time
                    )

                    if delay > 0 and remaining > 0:
                        time.sleep(min(delay, remaining))

    except KeyboardInterrupt:
        reason = "остановлено пользователем"

    except OSError:
        reason = "ошибка файловой системы"
        raise

    finally:
        elapsed = time.monotonic() - start_time
        rate = count / elapsed if elapsed > 0 else 0

        write_generator_log(
            generator_log,
            f"Остановка python-service. Режим: {args.mode}. "
            f"Событий: {count}. Время: {elapsed:.2f} с. "
            f"Скорость: {rate:.2f} событий/с. Причина: {reason}"
        )


if __name__ == "__main__":
    main()
