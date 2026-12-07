import argparse
import json
import random
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from threading import Event, Lock
from uuid import uuid4


SERVICES = ("python", "java", "nginx")
MODES = ("standard", "stress", "silent", "errors")
JOURNAL_LOCK = Lock()

# На каждом этапе сервисы работают одновременно. Набор режимов меняется так,
# чтобы на дашборде были видны нормальный поток, молчание, нагрузка и ошибки.
DEMO_PHASES = (
    {"python": "standard", "java": "silent", "nginx": "stress"},
    {"python": "silent", "java": "errors", "nginx": "standard"},
    {"python": "stress", "java": "standard", "nginx": "errors"},
)


def build_log_record(mode, service="python"):
    """Создать структурированное событие выбранного сервиса."""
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

    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "service": f"{service}-service",
        "mode": mode,
        "level": level,
        "message": message,
        "status_code": status_code,
        "latency_ms": round(random.uniform(5, 500), 2),
        "request_id": str(uuid4()),
    }

    if service == "java":
        record["logger"] = "app.RequestHandler"
    elif service == "nginx":
        record["request_method"] = random.choice(("GET", "POST"))

    return record


def build_log_line(mode, event_number=0, service="python"):
    """Создать строку лога, включая невалидные варианты режима errors."""
    record = build_log_record(mode, service)

    if mode != "errors":
        return json.dumps(record)

    # Чередование делает появление каждого формата гарантированным.
    variant = event_number % 3

    if variant == 0:
        return json.dumps(record)
    if variant == 1:
        return json.dumps(record)[:-1]

    return (
        f"UNEXPECTED_FORMAT timestamp={record['timestamp']} "
        f"service={record['service']} level={record['level']} "
        "message=simulated_failure"
    )


def write_generator_log(log_file, message):
    """Потокобезопасно записать действие генератора."""
    timestamp = datetime.now(timezone.utc).isoformat()
    line = f"[{timestamp}] {message}"

    with JOURNAL_LOCK:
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


def run_service(
    name,
    mode,
    changes,
    log_dir,
    duration,
    requested_rate,
    max_events,
    max_size,
    stop,
):
    """Запустить один имитируемый сервис в рабочем потоке."""
    app_log = log_dir / f"{name}.log"
    journal = log_dir / "generator.log"
    started = time.monotonic()
    count = 0
    reason = "время работы истекло"
    changes = list(changes)

    write_generator_log(journal, f"Запуск {name}-service. Режим: {mode}")

    try:
        with app_log.open("a", encoding="utf-8", newline="\n") as file:
            file_size = app_log.stat().st_size

            while not stop.is_set():
                elapsed = time.monotonic() - started
                if elapsed >= duration:
                    break

                while changes and changes[0][0] <= elapsed:
                    _, new_mode = changes.pop(0)
                    write_generator_log(
                        journal,
                        f"Смена режима {name}-service: {mode} -> {new_mode}",
                    )
                    mode = new_mode

                next_deadline = changes[0][0] if changes else duration

                if mode == "silent":
                    stop.wait(max(0, started + next_deadline - time.monotonic()))
                    continue

                line = build_log_line(mode, count, name) + "\n"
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

                delay = get_delay(mode, requested_rate)
                if delay > 0:
                    deadline = min(
                        started + next_deadline,
                        time.monotonic() + delay,
                    )
                    stop.wait(max(0, deadline - time.monotonic()))

            if stop.is_set():
                reason = "работа прервана"

    except OSError:
        reason = "ошибка файловой системы"
        stop.set()
        raise

    finally:
        elapsed = time.monotonic() - started
        actual_rate = count / elapsed if elapsed else 0
        write_generator_log(
            journal,
            f"Остановка {name}-service. Режим: {mode}. "
            f"Событий: {count}. Время: {elapsed:.2f} с. "
            f"Скорость: {actual_rate:.2f} событий/с. Причина: {reason}",
        )


def run_services(
    modes,
    changes,
    log_dir,
    duration,
    requested_rate,
    max_events,
    max_size,
):
    """Параллельно запустить выбранные сервисы."""
    stop = Event()

    with ThreadPoolExecutor(max_workers=len(modes)) as workers:
        jobs = [
            workers.submit(
                run_service,
                name,
                mode,
                sorted(changes.get(name, []), key=lambda item: item[0]),
                log_dir,
                duration,
                requested_rate,
                max_events,
                max_size,
                stop,
            )
            for name, mode in modes.items()
        ]

        try:
            for job in jobs:
                job.result()
        except (KeyboardInterrupt, OSError):
            stop.set()
            raise
        finally:
            stop.set()


def run_demo_scenario(log_dir, phase_duration, max_events, max_size):
    """Прогнать демонстрационные этапы на трёх сервисах."""
    journal = log_dir / "generator.log"
    write_generator_log(
        journal,
        "Запуск demo-сценария для трёх сервисов. "
        f"Длительность этапа: {phase_duration} с",
    )

    for phase_number, modes in enumerate(DEMO_PHASES, start=1):
        write_generator_log(
            journal,
            f"Этап demo {phase_number}/{len(DEMO_PHASES)}",
        )
        for service, mode in modes.items():
            write_generator_log(
                journal,
                f"Переключение сценария: {service}-service -> {mode}",
            )

        run_services(
            modes=modes,
            changes={},
            log_dir=log_dir,
            duration=phase_duration,
            requested_rate=None,
            max_events=max_events,
            max_size=max_size,
        )

    write_generator_log(journal, "Demo-сценарий завершён")


def parse_changes(parser, specs, selected, duration):
    changes = {name: [] for name in selected}

    for spec in specs:
        try:
            name, second_text, mode = spec.split(":")
            second = int(second_text)
        except ValueError:
            parser.error("--change ожидает SERVICE:SECOND:MODE")

        if name not in selected or mode not in MODES or not 0 <= second < duration:
            parser.error(f"Недопустимая смена режима: {spec}")
        changes[name].append((second, mode))

    return changes


def create_parser():
    parser = argparse.ArgumentParser(description="Генератор логов приложений")
    behavior = parser.add_mutually_exclusive_group()
    behavior.add_argument("--mode", choices=MODES)
    behavior.add_argument("--scenario", choices=["demo"])

    parser.add_argument("--service", choices=(*SERVICES, "all"))
    for service in SERVICES:
        parser.add_argument(f"--{service}-mode", choices=MODES)

    parser.add_argument(
        "--change",
        action="append",
        default=[],
        metavar="SERVICE:SECOND:MODE",
        help="сменить режим сервиса через указанное число секунд от запуска",
    )
    parser.add_argument("--log-dir", default="/var/log/app")
    parser.add_argument("--duration", type=int, default=60)
    parser.add_argument("--rate", type=int)
    parser.add_argument("--max-events", type=int)
    parser.add_argument("--max-file-mib", type=int, default=256)
    return parser


def main():
    parser = create_parser()
    args = parser.parse_args()

    if args.duration <= 0:
        parser.error("Длительность должна быть больше нуля")
    if args.rate is not None and args.rate < 0:
        parser.error("Скорость не может быть отрицательной")
    if args.max_events is not None and args.max_events <= 0:
        parser.error("Количество событий должно быть больше нуля")
    if args.max_file_mib <= 0:
        parser.error("Размер файла должен быть больше нуля")

    service_modes = {
        service: getattr(args, f"{service}_mode") for service in SERVICES
    }

    if args.scenario:
        if (
            args.service is not None
            or args.rate is not None
            or args.change
            or any(service_modes.values())
        ):
            parser.error(
                "В demo-сценарии сервисы, режимы и скорость задаются автоматически"
            )
    else:
        selected = SERVICES if args.service == "all" else (args.service or "python",)
        for service, configured_mode in service_modes.items():
            if service not in selected and configured_mode:
                parser.error(f"Сервис {service} не выбран")

        base_mode = args.mode or "standard"
        modes = {
            service: service_modes[service] or base_mode for service in selected
        }
        changes = parse_changes(parser, args.change, selected, args.duration)

        if all(mode == "silent" for mode in modes.values()) and not args.change:
            if args.rate is not None or args.max_events is not None:
                parser.error("В режиме silent используется длительность")

    log_dir = Path(args.log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    max_size = args.max_file_mib * 1024 * 1024
    journal = log_dir / "generator.log"

    try:
        if args.scenario == "demo":
            run_demo_scenario(
                log_dir=log_dir,
                phase_duration=args.duration,
                max_events=args.max_events,
                max_size=max_size,
            )
        else:
            run_services(
                modes=modes,
                changes=changes,
                log_dir=log_dir,
                duration=args.duration,
                requested_rate=args.rate,
                max_events=args.max_events,
                max_size=max_size,
            )
    except KeyboardInterrupt:
        write_generator_log(journal, "Генератор остановлен пользователем")


if __name__ == "__main__":
    main()
