import argparse
import json
import random
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


SERVICE_NAME = "python-service"
DEMO_MODES = ("standard", "silent", "stress", "errors")


# Генерация одного JSON-события приложения
def build_log_record(mode):
    if mode == "errors":
        status_code = random.choice([500, 502, 503])
        level = random.choice(["ERROR", "CRITICAL"])
        message = "Simulated application failure"
    else:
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
        "service": SERVICE_NAME,
        "mode": mode,
        "level": level,
        "message": message,
        "status_code": status_code,
        "latency_ms": round(random.uniform(5, 500), 2),
        "request_id": str(uuid4())
    }


def build_log_line(mode, event_number=0):
    record = build_log_record(mode)

    if mode != "errors":
        return json.dumps(record)

    # В errors предсказуемо чередуем три формата, чтобы демонстрация и
    # автоматические тесты всегда видели валидную ошибку, битый JSON и текст.
    variant = event_number % 3

    if variant == 0:
        return json.dumps(record)

    if variant == 1:
        return json.dumps(record)[:-1]

    return (
        f"UNEXPECTED_FORMAT timestamp={record['timestamp']} "
        f"service={SERVICE_NAME} level={record['level']} "
        f"message=simulated_failure"
    )


# Запись действий самого генератора
def write_generator_log(log_file, message):
    timestamp = datetime.now(timezone.utc).isoformat()
    line = f"[{timestamp}] {message}"

    with log_file.open("a", encoding="utf-8") as file:
        file.write(line + "\n")

    print(line)


def get_delay(mode, requested_rate):
    if requested_rate is not None:
        return 1 / requested_rate if requested_rate > 0 else 0

    if mode == "standard":
        return 1

    if mode == "errors":
        return 0.05

    return 0


def run_mode(
    mode,
    app_log,
    generator_log,
    duration,
    requested_rate,
    max_events,
    max_size
):
    delay = get_delay(mode, requested_rate)
    start_time = time.monotonic()
    count = 0
    reason = "время работы истекло"

    write_generator_log(
        generator_log,
        f"Запуск {SERVICE_NAME}. Режим: {mode}"
    )

    try:
        if mode == "silent":
            write_generator_log(
                generator_log,
                f"{SERVICE_NAME}: запись логов приложения приостановлена"
            )
            time.sleep(duration)

        else:
            with app_log.open(
                "a", encoding="utf-8", newline="\n"
            ) as file:
                file_size = app_log.stat().st_size

                while time.monotonic() - start_time < duration:
                    line = build_log_line(mode, count) + "\n"
                    line_size = len(line.encode("utf-8"))

                    if file_size + line_size > max_size:
                        reason = "достигнут максимальный размер файла"
                        break

                    file.write(line)
                    file.flush()

                    count += 1
                    file_size += line_size

                    if max_events is not None and count >= max_events:
                        reason = "достигнуто количество событий"
                        break

                    remaining = duration - (time.monotonic() - start_time)

                    if delay > 0 and remaining > 0:
                        time.sleep(min(delay, remaining))

    except KeyboardInterrupt:
        reason = "остановлено пользователем"
        raise

    except OSError:
        reason = "ошибка файловой системы"
        raise

    finally:
        elapsed = time.monotonic() - start_time
        actual_rate = count / elapsed if elapsed > 0 else 0

        write_generator_log(
            generator_log,
            f"Остановка {SERVICE_NAME}. Режим: {mode}. "
            f"Событий: {count}. Время: {elapsed:.2f} с. "
            f"Скорость: {actual_rate:.2f} событий/с. Причина: {reason}"
        )


def run_demo_scenario(
    app_log,
    generator_log,
    phase_duration,
    max_events,
    max_size
):
    write_generator_log(
        generator_log,
        f"Запуск demo-сценария для {SERVICE_NAME}. "
        f"Длительность этапа: {phase_duration} с"
    )

    for mode in DEMO_MODES:
        write_generator_log(
            generator_log,
            f"Переключение сценария: {SERVICE_NAME} -> {mode}"
        )
        run_mode(
            mode=mode,
            app_log=app_log,
            generator_log=generator_log,
            duration=phase_duration,
            requested_rate=None,
            max_events=max_events,
            max_size=max_size
        )

    write_generator_log(generator_log, "Demo-сценарий завершён")


def main():
    parser = argparse.ArgumentParser(
        description="Генератор логов приложения"
    )

    behavior = parser.add_mutually_exclusive_group()
    behavior.add_argument(
        "--mode",
        choices=["standard", "stress", "silent", "errors"]
    )
    behavior.add_argument("--scenario", choices=["demo"])

    parser.add_argument("--log-dir", default="/var/log/app")
    parser.add_argument("--duration", type=int, default=60)
    parser.add_argument("--rate", type=int, default=None)
    parser.add_argument("--max-events", type=int, default=None)
    parser.add_argument("--max-file-mib", type=int, default=256)

    args = parser.parse_args()
    mode = args.mode or "standard"

    # Проверка параметров запуска
    if args.duration <= 0:
        parser.error("Длительность должна быть больше нуля")

    if args.rate is not None and args.rate < 0:
        parser.error("Скорость не может быть отрицательной")

    if args.max_events is not None and args.max_events <= 0:
        parser.error("Количество событий должно быть больше нуля")

    if args.max_file_mib <= 0:
        parser.error("Размер файла должен быть больше нуля")

    if args.scenario and args.rate is not None:
        parser.error("В demo-сценарии скорость задаётся выбранным режимом")

    if not args.scenario and mode == "silent":
        if args.rate is not None or args.max_events is not None:
            parser.error("В режиме silent используется длительность")

    log_dir = Path(args.log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)

    app_log = log_dir / "python.log"
    generator_log = log_dir / "generator.log"
    max_size = args.max_file_mib * 1024 * 1024

    try:
        if args.scenario == "demo":
            run_demo_scenario(
                app_log=app_log,
                generator_log=generator_log,
                phase_duration=args.duration,
                max_events=args.max_events,
                max_size=max_size
            )
        else:
            run_mode(
                mode=mode,
                app_log=app_log,
                generator_log=generator_log,
                duration=args.duration,
                requested_rate=args.rate,
                max_events=args.max_events,
                max_size=max_size
            )
    except KeyboardInterrupt:
        write_generator_log(generator_log, "Генератор остановлен пользователем")


if __name__ == "__main__":
    main()
