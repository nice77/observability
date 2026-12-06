
import argparse
import json
import random
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
# ++Васильев #8
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock

SERVICES = ("python", "java", "nginx")
# ++Прусаков #26
INSTANCES = {
    "python": ("api", "gateway"),
    "java": ("auth", "billing"),
    "nginx": ("web", "proxy"),
}
# --Прусаков #26
MODES = ("standard", "stress", "silent")
JOURNAL_LOCK = Lock()
# --Васильев #8



# ++Прусаков #26
# Генерация одного события приложения
def build_log_record(mode, service="python", instance="api"):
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
        "service": f"{service}-service",
        "instance": instance,
        "mode": mode,
        "level": level,
        "message": message,
        "status_code": status_code,
        "latency_ms": round(random.uniform(5, 500), 2),
        "request_id": str(uuid4())
    }


# Третий сервис пишет обычный текст вместо JSON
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
    return " ".join(parts) + "\n"
# --Прусаков #26


# Запись действий самого генератора
def write_generator_log(log_file, message):
    timestamp = datetime.now(timezone.utc).isoformat()
    line = f"[{timestamp}] {message}"

    # ++Васильев #8
    with JOURNAL_LOCK:
        with log_file.open("a", encoding="utf-8") as file:
            file.write(line + "\n")

        print(line)
    # --Васильев #8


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

    # ++Васильев #8
    parser.add_argument("--service", choices=(*SERVICES, "all"), default="python")
    for service in SERVICES:
        parser.add_argument(f"--{service}-mode", choices=MODES)
    parser.add_argument("--change", action="append", default=[], metavar="SERVICE:SECOND:MODE",
                        help="Сменить режим сервиса через указанное число секунд от запуска")
    # --Васильев #8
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

    # ++Васильев #8
    selected = SERVICES if args.service == "all" else (args.service,)
    modes = {name: getattr(args, f"{name}_mode") or args.mode for name in selected}
    for name in SERVICES:
        if name not in selected and getattr(args, f"{name}_mode"):
            parser.error(f"Сервис {name} не выбран")
    changes = {name: [] for name in selected}
    for spec in args.change:
        try:
            name, second, mode = spec.split(":")
            second = int(second)
        except ValueError:
            parser.error("--change ожидает SERVICE:SECOND:MODE")
        if name not in modes or mode not in MODES or not 0 <= second < args.duration:
            parser.error(f"Недопустимая смена режима: {spec}")
        changes[name].append((second, mode))
    if all(mode == "silent" for mode in modes.values()) and not args.change:
        if args.rate is not None or args.max_events is not None:
            parser.error("В режиме silent используется длительность")

    log_dir = Path(args.log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)

    stop = Event()
    # ++Прусаков #26
    instances = [(name, instance) for name in selected for instance in INSTANCES[name]]
    with ThreadPoolExecutor(max_workers=len(instances)) as workers:
        jobs = [workers.submit(run_instance, name, instance, modes[name],
                               sorted(changes[name], key=lambda item: item[0]),
                               log_dir, args, stop)
                for name, instance in instances]
    # --Прусаков #26
        try:
            for job in jobs:
                job.result()
        except KeyboardInterrupt:
            stop.set()
        finally:
            stop.set()


# ++Прусаков #26
def run_instance(service, instance, mode, changes, log_dir, args, stop):
    label = f"{service}-{instance}"
    app_log = log_dir / f"{service}_{instance}.log"
    journal = log_dir / "generator.log"
    started = time.monotonic()
    count = 0
    reason = "время работы истекло"
    write_generator_log(journal, f"Запуск {label} (файл {app_log.name}). Режим: {mode}")
    try:
        with app_log.open("a", encoding="utf-8", newline="\n") as file:
            size = app_log.stat().st_size
            while not stop.is_set():
                elapsed = time.monotonic() - started
                if elapsed >= args.duration:
                    break
                while changes and changes[0][0] <= elapsed:
                    _, new_mode = changes.pop(0)
                    write_generator_log(journal, f"Смена режима {label}: {mode} -> {new_mode}")
                    mode = new_mode
                deadline = changes[0][0] if changes else args.duration
                if mode != "silent":
                    record = build_log_record(mode, service, instance)
                    if service == "java":
                        record["logger"] = "app.RequestHandler"
                    if service == "nginx":
                        record["request_method"] = random.choice(("GET", "POST"))
                        line = build_text_line(record)
                    else:
                        line = json.dumps(record) + "\n"
                    size += len(line.encode("utf-8"))
                    if size > args.max_file_mib * 1024 * 1024:
                        reason = "достигнут максимальный размер файла"
                        break
                    file.write(line)
                    file.flush()
                    count += 1
                    if count == args.max_events:
                        reason = "достигнуто количество событий"
                        break
                    if args.rate is not None:
                        delay = 1 / args.rate if args.rate else 0
                    else:
                        delay = 1 if mode == "standard" else 0
                    deadline = min(deadline, time.monotonic() - started + delay)
                wait = started + deadline - time.monotonic()
                if wait > 0:
                    stop.wait(wait)
            if stop.is_set():
                reason = "работа прервана"
    except OSError:
        reason = "ошибка файловой системы"
        stop.set()
        raise
    finally:
        elapsed = time.monotonic() - started
        rate = count / elapsed if elapsed else 0
        write_generator_log(journal, f"Остановка {label}. Режим: {mode}. "
                            f"Событий: {count}. Время: {elapsed:.2f} с. "
                            f"Скорость: {rate:.2f} событий/с. Причина: {reason}")
# --Прусаков #26
# --Васильев #8


if __name__ == "__main__":
    main()
