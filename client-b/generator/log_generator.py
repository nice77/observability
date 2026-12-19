import argparse
import json
import random
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from threading import Event, Lock
from uuid import uuid4

from terminal_status import InstanceStatus, StatusMonitor

SERVICES = ("python", "java", "nginx")
INSTANCES = {
    "python": ("api", "gateway"),
    "java": ("auth", "billing"),
    "nginx": ("web", "proxy"),
}
MODES = ("standard", "stress", "silent", "errors")
# Vector (source file) по умолчанию выкидывает строки длиннее 100 КиБ
MAX_MESSAGE_SIZE = 100_000
JOURNAL_LOCK = Lock()

DEMO_PHASES = (
    {"python": "standard", "java": "silent", "nginx": "stress"},
    {"python": "silent", "java": "errors", "nginx": "standard"},
    {"python": "stress", "java": "standard", "nginx": "errors"},
)


def build_log_record(mode, service="python", instance="api"):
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
        "instance": instance,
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


def build_text_line(record):
    timestamp = datetime.fromisoformat(record["timestamp"])
    parts = [
        timestamp.strftime("%Y-%m-%d %H:%M:%S"),
        record["level"],
        f"[{record['service']}:{record['instance']}]",
        record["message"],
    ]
    if "request_method" in record:
        parts.append(f"method={record['request_method']}")
    parts.append(f"status={record['status_code']}")
    parts.append(f"latency={record['latency_ms']}ms")
    parts.append(f"request_id={record['request_id']}")
    return " ".join(parts)


def pad_json(record, message_size=None):
    line = json.dumps(record)
    if message_size is None or len(line) >= message_size:
        return line

    # само поле payload тоже занимает место: ', "payload": ""'
    filler = message_size - len(line) - len(', "payload": ""')
    return json.dumps({**record, "payload": "x" * max(filler, 0)})


def pad_text(line, message_size=None):
    if message_size is None or len(line) >= message_size:
        return line

    filler = message_size - len(line) - len(" payload=")
    return f"{line} payload={'x' * max(filler, 0)}"


def build_log_line(
    mode, event_number=0, service="python", instance="api", message_size=None
):
    record = build_log_record(mode, service, instance)

    if mode != "errors":
        if service == "nginx":
            return pad_text(build_text_line(record), message_size)
        return pad_json(record, message_size)

    variant = event_number % 3

    if variant == 0:
        if service == "nginx":
            return pad_text(build_text_line(record), message_size)
        return pad_json(record, message_size)
    if variant == 1:
        if service == "nginx":
            return pad_text(
                f"MALFORMED_TEXT [{record['service']}:{record['instance']}]",
                message_size,
            )
        return pad_json(record, message_size)[:-1]

    return pad_text(
        f"UNEXPECTED_FORMAT timestamp={record['timestamp']} "
        f"service={record['service']} instance={record['instance']} "
        f"level={record['level']} message=simulated_failure",
        message_size,
    )


def write_generator_log(log_file, message):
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


def run_instance(
    service,
    instance,
    mode,
    changes,
    log_dir,
    duration,
    requested_rate,
    max_events,
    max_size,
    stop,
    monitor,
    message_size=None,
):
    label = f"{service}-{instance}"
    app_log = log_dir / f"{service}_{instance}.log"
    journal = log_dir / "generator.log"
    started = time.monotonic()
    count = 0
    file_size = 0
    next_status_at = 0.0
    reason = "время работы истекло"
    changes = list(changes)

    def report_status(running=True):
        monitor.update(
            InstanceStatus(
                service=service,
                instance=instance,
                mode=mode,
                events=count,
                size_bytes=file_size,
                file_name=app_log.name,
                running=running,
            )
        )

    write_generator_log(
        journal,
        f"Запуск {label} (файл {app_log.name}). Режим: {mode}",
    )

    try:
        with app_log.open("a", encoding="utf-8", newline="\n") as file:
            file_size = app_log.stat().st_size
            report_status()

            while not stop.is_set():
                elapsed = time.monotonic() - started

                if elapsed >= duration:
                    break

                while changes and changes[0][0] <= elapsed:
                    _, new_mode = changes.pop(0)

                    write_generator_log(
                        journal,
                        f"Смена режима {label}: {mode} -> {new_mode}",
                    )

                    mode = new_mode
                    report_status()

                next_deadline = changes[0][0] if changes else duration

                if mode != "silent":
                    line = build_log_line(
                        mode, count, service, instance, message_size
                    ) + "\n"

                    line_size = len(line.encode("utf-8"))

                    file_size = app_log.stat().st_size
                    if file_size + line_size > max_size:
                        reason = "достигнут максимальный размер файла"
                        break

                    file.write(line)
                    file.flush()

                    count += 1
                    file_size += line_size

                    if elapsed >= next_status_at:
                        report_status()
                        next_status_at = elapsed + 0.2

                    if max_events is not None and count >= max_events:
                        reason = "достигнуто количество событий"
                        break

                    delay = get_delay(mode, requested_rate)

                    next_deadline = min(
                        next_deadline,
                        time.monotonic() - started + delay,
                    )

                wait = started + next_deadline - time.monotonic()

                if wait > 0:
                    stop.wait(wait)

            if stop.is_set():
                reason = "работа прервана"

    except OSError:
        reason = "ошибка файловой системы"
        stop.set()
        raise

    finally:
        report_status(running=False)

        elapsed = time.monotonic() - started
        rate = count / elapsed if elapsed > 0 else 0

        write_generator_log(
            journal,
            f"Остановка {label}. Режим: {mode}. "
            f"Событий: {count}. Время: {elapsed:.2f} с. "
            f"Скорость: {rate:.2f} событий/с. Причина: {reason}",
        )


def run_services(
    modes,
    changes,
    log_dir,
    duration,
    requested_rate,
    max_events,
    max_size,
    instances=None,
    message_size=None,
):
    stop = Event()
    monitor_stop = Event()
    journal = log_dir / "generator.log"

    monitor = StatusMonitor(
        lambda message: write_generator_log(journal, message)
    )

    if instances is None:
        instances = [
            (service, instance)
            for service in modes
            for instance in INSTANCES[service]
        ]

    for service, instance in instances:
        app_log = log_dir / f"{service}_{instance}.log"

        try:
            file_size = app_log.stat().st_size
        except FileNotFoundError:
            file_size = 0

        monitor.update(
            InstanceStatus(
                service=service,
                instance=instance,
                mode=modes[service],
                events=0,
                size_bytes=file_size,
                file_name=app_log.name,
            )
        )

    with ThreadPoolExecutor(
        max_workers=len(instances) + 1
    ) as workers:

        monitor_job = workers.submit(
            monitor.run,
            monitor_stop,
            1.0,
        )

        try:
            jobs = [
                workers.submit(
                    run_instance,
                    service,
                    instance,
                    modes[service],
                    # смены режима для всего сервиса + для этого инстанса
                    sorted(
                        [
                            *changes.get(service, ()),
                            *changes.get((service, instance), ()),
                        ],
                        key=lambda item: item[0],
                    ),
                    log_dir,
                    duration,
                    requested_rate,
                    max_events,
                    max_size,
                    stop,
                    monitor,
                    message_size,
                )
                for service, instance in instances
            ]

            for job in jobs:
                job.result()

        finally:
            stop.set()
            monitor_stop.set()

    monitor_job.result()
    monitor.publish()


def run_demo_scenario(
    log_dir, phase_duration, max_events, max_size, message_size=None
):
    journal = log_dir / "generator.log"
    write_generator_log(
        journal,
        f"Запуск demo-сценария. Длительность этапа: {phase_duration} с",
    )

    for index, modes in enumerate(DEMO_PHASES, start=1):
        write_generator_log(journal, f"Этап demo-сценария {index}/{len(DEMO_PHASES)}")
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
            message_size=message_size,
        )

    write_generator_log(journal, "Demo-сценарий завершён")


def find_instance(name):
    # имя можно писать коротко (gateway) или полностью (python_gateway)
    for service, instances in INSTANCES.items():
        for instance in instances:
            if name in (instance, f"{service}_{instance}"):
                return service, instance
    return None


def parse_changes(parser, specs, instances, duration):
    services = {service for service, _ in instances}
    changes = {}

    for spec in specs:
        try:
            name, second_text, mode = spec.split(":")
            second = int(second_text)
        except ValueError:
            parser.error("--change ожидает NAME:SECOND:MODE")

        # NAME это либо сервис (python), либо инстанс (gateway, python_gateway)
        if name in SERVICES:
            key = name
            selected = name in services
        else:
            key = find_instance(name)
            selected = key in instances

        if not selected or mode not in MODES or not 0 <= second < duration:
            parser.error(f"Недопустимая смена режима: {spec}")
        changes.setdefault(key, []).append((second, mode))

    return changes


def describe_parameters(parameters):
    lines = ["Параметры запуска:"]
    lines += [f"  {name}: {value}" for name, value in parameters]
    return "\n".join(lines)


def create_parser():
    parser = argparse.ArgumentParser(description="Генератор логов приложений")
    behavior = parser.add_mutually_exclusive_group()
    behavior.add_argument("--mode", choices=MODES)
    behavior.add_argument("--scenario", choices=["demo"])

    parser.add_argument("--service", choices=(*SERVICES, "all"))
    parser.add_argument(
        "--instance",
        metavar="NAME",
        help="запустить только один инстанс: gateway или python_gateway",
    )
    for service in SERVICES:
        parser.add_argument(f"--{service}-mode", choices=MODES)

    parser.add_argument(
        "--change",
        action="append",
        default=[],
        metavar="NAME:SECOND:MODE",
        help=(
            "сменить режим сервиса (python) или инстанса (python_gateway) "
            "через указанное число секунд от запуска"
        ),
    )
    parser.add_argument(
        "--log-dir",
        default="/var/log/app",
        help=(
            "каталог логов: /var/log/app для client-b, "
            "/var/log/app-c для client-c"
        ),
    )
    parser.add_argument(
        "--duration", type=int, default=60, help="длительность работы, с"
    )
    parser.add_argument(
        "--rate",
        type=int,
        help="событий в секунду на инстанс, 0 = без задержки",
    )
    parser.add_argument(
        "--message-size",
        type=int,
        metavar="BYTES",
        help=(
            "дополнить каждую строку лога до размера в байтах "
            f"(до {MAX_MESSAGE_SIZE})"
        ),
    )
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
    if args.message_size is not None and not (
        0 < args.message_size <= MAX_MESSAGE_SIZE
    ):
        parser.error(
            f"Размер сообщения должен быть от 1 до {MAX_MESSAGE_SIZE} байт"
        )

    service_modes = {
        service: getattr(args, f"{service}_mode") for service in SERVICES
    }

    target = None
    if args.instance is not None:
        target = find_instance(args.instance)
        if target is None:
            names = ", ".join(
                instance
                for service_instances in INSTANCES.values()
                for instance in service_instances
            )
            parser.error(
                f"Неизвестный инстанс {args.instance}. Доступны: {names}"
            )

    if args.scenario:
        if (
            args.service is not None
            or args.instance is not None
            or args.rate is not None
            or args.change
            or any(service_modes.values())
        ):
            parser.error(
                "В demo-сценарии сервисы, режимы и скорость задаются автоматически"
            )
    else:
        if target is not None:
            if args.service == "all":
                parser.error(
                    "--instance выбирает один инстанс, --service all не нужен"
                )
            if args.service not in (None, target[0]):
                parser.error(
                    f"Инстанс {target[1]} относится к сервису {target[0]}"
                )
            selected = (target[0],)
            instances = [target]
        else:
            selected = (
                SERVICES if args.service == "all" else (args.service or "python",)
            )
            instances = [
                (service, instance)
                for service in selected
                for instance in INSTANCES[service]
            ]

        for service, configured_mode in service_modes.items():
            if service not in selected and configured_mode:
                parser.error(f"Сервис {service} не выбран")

        base_mode = args.mode or "standard"
        modes = {
            service: service_modes[service] or base_mode for service in selected
        }
        changes = parse_changes(parser, args.change, instances, args.duration)

        if all(mode == "silent" for mode in modes.values()) and not args.change:
            if (
                args.rate is not None
                or args.max_events is not None
                or args.message_size is not None
            ):
                parser.error("В режиме silent используется длительность")

    log_dir = Path(args.log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    max_size = args.max_file_mib * 1024 * 1024
    journal = log_dir / "generator.log"

    if args.rate is None:
        rate_text = (
            "по умолчанию для режима (standard: 1 событие/с, "
            "errors: 20 событий/с, stress: без задержки)"
        )
    elif args.rate == 0:
        rate_text = "без задержки"
    else:
        rate_text = f"{args.rate} событий/с на инстанс"

    if args.scenario == "demo":
        run_text = [
            ("сценарий", "demo, все шесть инстансов"),
            ("длительность этапа", f"{args.duration} с"),
        ]
    else:
        run_text = [
            (
                "инстансы",
                ", ".join(
                    f"{service}_{instance} ({modes[service]})"
                    for service, instance in instances
                ),
            ),
            ("смены режима", ", ".join(args.change) or "нет"),
            ("длительность", f"{args.duration} с"),
            ("частота", rate_text),
        ]

    write_generator_log(
        journal,
        describe_parameters(
            [
                *run_text,
                ("каталог логов", log_dir),
                (
                    "размер сообщения",
                    f"{args.message_size} байт"
                    if args.message_size
                    else "без дополнения",
                ),
                ("максимум событий", args.max_events or "без ограничения"),
                ("максимальный размер файла", f"{args.max_file_mib} МиБ"),
            ]
        ),
    )

    try:
        if args.scenario == "demo":
            run_demo_scenario(
                log_dir=log_dir,
                phase_duration=args.duration,
                max_events=args.max_events,
                max_size=max_size,
                message_size=args.message_size,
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
                instances=instances,
                message_size=args.message_size,
            )
    except KeyboardInterrupt:
        write_generator_log(journal, "Генератор остановлен пользователем")


if __name__ == "__main__":
    main()
