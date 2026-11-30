
import argparse
import json
import random
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


def build_log_record() -> dict:
    
    status_code = random.choice([200, 200, 201, 400, 404, 500])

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
        "level": level,
        "message": message,
        "status_code": status_code,
        "latency_ms": round(random.uniform(5, 500), 2),
        "request_id": str(uuid4()),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Application log generator"
    )
    parser.add_argument("--log-dir", default="/var/log/app")
    parser.add_argument("--max-events", type=int, default=10)
    args = parser.parse_args()

    if args.max_events <= 0:
        parser.error("--max-events must be positive")

    log_dir = Path(args.log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)

    log_file = log_dir / "python.log"

    with log_file.open("a", encoding="utf-8") as file:
        for index in range(args.max_events):
            record = build_log_record()
            file.write(json.dumps(record) + "\n")
            file.flush()

            print(f"Generated event {index + 1}")

            if index + 1 < args.max_events:
                time.sleep(1)


if __name__ == "__main__":
    main()
