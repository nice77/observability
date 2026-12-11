#!/usr/bin/env bash
# Author: Chumakov Arseniy
# Issue: #7
# Updated for #15 by Kolchev Alexey
#
# Read-only check of the lab stand: vector validate for the whole conf.d,
# metrics on :9598 for three services (six instances) and every component_kind,
# transform flow, then Prometheus and Grafana in --local mode.
#
# Exit codes: 0 - required checks passed, 1 - at least one [FAIL], 2 - startup error.
set -uo pipefail

usage() {
    cat <<'EOF'
Usage: bash scripts/check_stand.sh [--local|--coder]

  --local   full stand: conf.d, Vector metrics, Prometheus and Grafana (default)
  --coder   conf.d and local exporter only (Coder container)

Environment: CLIENT_B_IP, SERVER_A_IP, VECTOR_URLS, VECTOR_CONF_DIR, VECTOR_BIN,
VECTOR_SSH, PYTHON_BIN, STAND_INSTANCES, STAND_TRANSFORM_STRICT, PROM_JOB,
VECTOR_INSTANCE. Details: docs/verification.md, section 5.
EOF
}

MODE="--local"
for arg in "$@"; do
    case "$arg" in
        --local) MODE="--local" ;;
        --coder) MODE="--coder" ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown argument: $arg" >&2; usage >&2; exit 2 ;;
    esac
done

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

CLIENT_B_IP=${CLIENT_B_IP:-10.0.0.6}
SERVER_A_IP=${SERVER_A_IP:-10.0.0.5}
if [[ "$MODE" == "--coder" ]]; then
    DEFAULT_VECTOR_URL="http://127.0.0.1:9598"
else
    DEFAULT_VECTOR_URL="http://$CLIENT_B_IP:9598"
fi
VECTOR_URLS=${VECTOR_URLS:-${VECTOR_URL:-$DEFAULT_VECTOR_URL}}
PROMETHEUS_URL=${PROMETHEUS_URL:-http://$SERVER_A_IP:9090}
GRAFANA_URL=${GRAFANA_URL:-http://$SERVER_A_IP:3000}
PROM_JOB=${PROM_JOB:-vector}
VECTOR_INSTANCE=${VECTOR_INSTANCE:-client-b:9598}
VECTOR_BIN=${VECTOR_BIN:-vector}

STAND_SERVICES=${STAND_SERVICES:-"python java nginx"}
STAND_INSTANCES=${STAND_INSTANCES:-2}
STAND_TRANSFORM_STRICT=${STAND_TRANSFORM_STRICT:-1}

failed=0
warnings=0
skipped=0
pass() { printf '[OK] %s\n' "$*"; }
fail() { printf '[FAIL] %s\n' "$*"; failed=$((failed + 1)); }
warn() { printf '[WARN] %s\n' "$*"; warnings=$((warnings + 1)); }
skip() { printf '[SKIP] %s\n' "$*"; skipped=$((skipped + 1)); }

if [[ -z "${PYTHON_BIN:-}" ]]; then
    if command -v python3 >/dev/null 2>&1; then
        PYTHON_BIN=python3
    elif command -v python >/dev/null 2>&1; then
        PYTHON_BIN=python
    else
        echo "Missing dependency: python3" >&2
        exit 2
    fi
fi
for tool in curl "$PYTHON_BIN"; do
    command -v "$tool" >/dev/null 2>&1 || { echo "Missing dependency: $tool" >&2; exit 2; }
done

# Windows Python encodes stdout with the console codepage, keep the report readable.
export PYTHONIOENCODING=${PYTHONIOENCODING:-utf-8}

request() { curl --fail --silent --show-error --connect-timeout 3 --max-time 8 "$@"; }

ANALYZER="$(mktemp)"
trap 'rm -f "$ANALYZER"' EXIT
cat > "$ANALYZER" <<'PY'
import re
import sys
import textwrap


def main():
    metrics = sys.stdin.read()
    services = sys.argv[1].split() if len(sys.argv) > 1 and sys.argv[1] else ["python", "java", "nginx"]
    per_service = int(sys.argv[2]) if len(sys.argv) > 2 else 2
    strict = (sys.argv[3] if len(sys.argv) > 3 else "1") == "1"

    failed = 0
    warnings = 0

    def ok(message):
        print(f"[OK] {message}")

    def bad(message):
        nonlocal failed
        failed += 1
        print(f"[FAIL] {message}")

    def warn(message):
        nonlocal warnings
        warnings += 1
        print(f"[WARN] {message}")

    metric_re = re.compile(
        r"^(vector_[A-Za-z0-9_]+)(?:\{(?P<labels>.*)\})?\s+"
        r"(?P<value>-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)"
        r"(?:\s+[0-9]+)?\s*$"  # prometheus_exporter appends a timestamp
    )
    label_re = re.compile(r'([A-Za-z_][A-Za-z0-9_]*)="((?:[^"\\]|\\.)*)"')

    components = {}
    for raw in metrics.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = metric_re.match(line)
        if not match:
            continue
        name = match.group(1)
        labels = dict(label_re.findall(match.group("labels") or ""))
        component_id = labels.get("component_id")
        kind = labels.get("component_kind")
        if not component_id or not kind:
            continue
        value = float(match.group("value"))
        component = components.setdefault(
            component_id,
            {"kind": kind, "type": labels.get("component_type", ""),
             "received": 0.0, "sent": 0.0, "errors": 0.0},
        )
        if name == "vector_component_received_events_total":
            component["received"] += value
        elif name == "vector_component_sent_events_total":
            component["sent"] += value
        elif name == "vector_component_errors_total":
            component["errors"] += value

    if not components:
        bad("no vector_component_* samples with component_id in /metrics")
        print("SUMMARY failed=1 warnings=0 sources=0 transforms=0 sinks=0")
        return 1

    by_kind = {"source": {}, "transform": {}, "sink": {}}
    for component_id, component in components.items():
        by_kind.setdefault(component["kind"], {})[component_id] = component

    sources = by_kind.get("source", {})
    transforms = by_kind.get("transform", {})
    sinks = by_kind.get("sink", {})

    # internal_metrics is a source too, but it is not a service instance
    internal_types = {"internal_metrics", "internal_logs", "internal_traces"}
    internal_sources = {cid: c for cid, c in sources.items() if c["type"] in internal_types}
    file_sources = {cid: c for cid, c in sources.items() if c["type"] not in internal_types}

    ok(
        f"components with metrics: {len(components)} "
        f"(source {len(file_sources)} file"
        + (f" + {len(internal_sources)} internal" if internal_sources else "")
        + f", transform {len(transforms)}, sink {len(sinks)})"
    )

    for kind in ("source", "transform", "sink"):
        if not by_kind.get(kind):
            bad(f"no component with component_kind={kind}")

    def belongs(component_id, service):
        return component_id.startswith(f"{service}_")

    for service in services:
        service_sources = sorted(cid for cid in file_sources if belongs(cid, service))
        service_transforms = sorted(cid for cid in transforms if belongs(cid, service))
        service_sinks = sorted(cid for cid in sinks if belongs(cid, service))
        received = sum(sources[cid]["received"] for cid in service_sources)
        sent = sum(sinks[cid]["sent"] for cid in service_sinks)

        if not service_sources:
            bad(f"service {service}: no source metrics (instances are not being read)")
        elif len(service_sources) < per_service:
            bad(
                f"service {service}: sources {len(service_sources)}/{per_service} — "
                f"not all instances report metrics ({', '.join(service_sources)})"
            )
        elif len(service_sources) > per_service:
            warn(
                f"service {service}: sources {len(service_sources)}, expected {per_service} "
                f"({', '.join(service_sources)})"
            )
        else:
            ok(f"service {service}: sources {len(service_sources)}/{per_service}, "
               f"received {received:.0f}, sent {sent:.0f}")
            if received == 0:
                warn(f"service {service}: no events received — "
                     "generator is not writing or Vector cannot read the files")

        if not service_transforms:
            message = f"service {service}: no transform metrics"
            if strict:
                bad(message)
            else:
                warn(message)
        else:
            for cid in service_transforms:
                component = transforms[cid]
                if component["received"] == 0 and received > 0:
                    message = (f"transform {cid}: 0 events in while sources received "
                               f"{received:.0f} — transform is not connected to a source")
                    if strict:
                        bad(message)
                    else:
                        warn(message)
                else:
                    ok(f"transform {cid}: received {component['received']:.0f}, "
                       f"sent {component['sent']:.0f}")
                if component["errors"] > 0:
                    warn(f"transform {cid}: errors {component['errors']:.0f}")

        if not service_sinks:
            bad(f"service {service}: no sink metrics")
        elif len(service_sinks) < per_service:
            warn(f"service {service}: sinks {len(service_sinks)}/{per_service} "
                 f"({', '.join(service_sinks)})")

    exporters = sorted(cid for cid, c in sinks.items() if c["type"] == "prometheus_exporter")
    if exporters:
        ok(f"prometheus_exporter: {', '.join(exporters)}")
    else:
        bad("no prometheus_exporter sink — :9598/metrics is served by something else")

    with_errors = [(cid, c["errors"]) for cid, c in components.items() if c["errors"] > 0]
    if with_errors:
        warn("component errors: "
             + ", ".join(f"{cid}={errors:.0f}" for cid, errors in sorted(with_errors)[:6]))

    component_line = "components: " + ", ".join(sorted(components))
    wrapped = textwrap.wrap(component_line, width=100) or [component_line]
    ok(wrapped[0])
    for extra in wrapped[1:]:
        print("     " + extra)

    status = "OK" if failed == 0 else "FAIL"
    print(f"[{status}] result: services {len(services)}, sources {len(file_sources)}, "
          f"transforms {len(transforms)}, sinks {len(sinks)}")
    print(f"SUMMARY failed={failed} warnings={warnings} "
          f"sources={len(file_sources)} transforms={len(transforms)} sinks={len(sinks)}")
    return 0 if failed == 0 else 1


sys.exit(main())
PY

resolve_conf_dir() {
    local candidate
    for candidate in "${VECTOR_CONF_DIR:-}" /etc/vector/conf.d \
                     "$REPO_ROOT/client-b/vector/conf.d" "${HOME:-/root}/lab5-runtime/conf.d"; do
        if [[ -n "$candidate" && -d "$candidate" ]]; then
            printf '%s\n' "$candidate"
            return 0
        fi
    done
    return 1
}

count_conf_files() {
    find "$1" -maxdepth 1 -type f \
        \( -name '*.yaml' -o -name '*.yml' -o -name '*.toml' -o -name '*.json' \) \
        2>/dev/null | wc -l
}

run_validate() {
    local args=(validate --no-environment)
    if [[ -d "$1" ]]; then
        args+=(--config-dir "$1")
    else
        args+=("$1")
    fi

    if [[ -n "${VECTOR_SSH:-}" ]]; then
        ssh -o BatchMode=yes -o ConnectTimeout=5 "$VECTOR_SSH" \
            "vector $(printf '%q ' "${args[@]}")" 2>&1
    elif [[ "$(id -u)" == "0" ]] && id vector >/dev/null 2>&1 \
         && command -v sudo >/dev/null 2>&1; then
        sudo -u vector "$VECTOR_BIN" "${args[@]}" 2>&1
    else
        "$VECTOR_BIN" "${args[@]}" 2>&1
    fi
}

check_validate() {
    local dir output status files=0 bad=0 bad_list="" file
    if ! dir=$(resolve_conf_dir); then
        skip "vector validate: no conf.d directory found (VECTOR_CONF_DIR=$VECTOR_CONF_DIR)"
        return
    fi
    if [[ -z "${VECTOR_SSH:-}" ]] && ! command -v "$VECTOR_BIN" >/dev/null 2>&1; then
        skip "vector validate: '$VECTOR_BIN' not found, use VECTOR_SSH=user@client-B from server-A"
        return
    fi

    files=$(count_conf_files "$dir")
    output=$(run_validate "$dir")
    status=$?
    if (( status == 0 )); then
        local file_list
        file_list=$(cd "$dir" && printf '%s ' *.yaml 2>/dev/null)
        pass "vector validate: $dir ($files files)"
        printf '       files: %s\n' "${file_list% }"
        return
    fi

    # Older versions may not accept --config-dir, fall back to per-file validation.
    files=0
    for file in "$dir"/*.yaml "$dir"/*.yml "$dir"/*.toml "$dir"/*.json; do
        [[ -f "$file" ]] || continue
        files=$((files + 1))
        if ! run_validate "$file" >/dev/null 2>&1; then
            bad=$((bad + 1))
            bad_list="$bad_list $(basename "$file")"
        fi
    done

    if (( files > 0 && bad == 0 )); then
        pass "vector validate: all $files files in $dir are valid"
        printf '       [INFO] directory check failed: %s\n' "$(head -n 1 <<< "$output")"
    else
        fail "vector validate: $dir — $bad of $files files failed${bad_list:+ (${bad_list# })}"
        printf '%s\n' "$output" | head -n 12 | sed 's/^/       /'
    fi
}

check_metrics() {
    local url="$1" report summary failed_here warnings_here
    if ! report=$(request "$url/metrics" 2>&1); then
        fail "metrics unavailable: $url/metrics"
        return
    fi
    if [[ -z "$report" ]]; then
        fail "empty response: $url/metrics"
        return
    fi
    report=$(printf '%s\n' "$report" | "$PYTHON_BIN" "$ANALYZER" \
        "$STAND_SERVICES" "$STAND_INSTANCES" "$STAND_TRANSFORM_STRICT")
    summary=$(grep -E '^SUMMARY ' <<< "$report" || true)
    grep -vE '^SUMMARY ' <<< "$report"
    if [[ -n "$summary" ]]; then
        failed_here=$(sed -n 's/.*failed=\([0-9]*\).*/\1/p' <<< "$summary")
        warnings_here=$(sed -n 's/.*warnings=\([0-9]*\).*/\1/p' <<< "$summary")
        failed=$((failed + ${failed_here:-0}))
        warnings=$((warnings + ${warnings_here:-0}))
    fi
}

icmp_check() {  # Windows ping has no -c/-W
    case "$(uname -s)" in
        MINGW*|MSYS*|CYGWIN*) ping -n 2 -w 2000 "$1" >/dev/null 2>&1 ;;
        *) ping -c 2 -W 2 "$1" >/dev/null 2>&1 ;;
    esac
}

echo "=== Stand check: 3 services, 6 instances, transform ==="
echo "Mode: $MODE | metrics: $VECTOR_URLS"

echo
echo "--- 1. Vector configuration (conf.d)"
check_validate

echo
echo "--- 2. Host reachability"
if [[ "$MODE" == "--coder" ]]; then
    skip "ICMP: restricted in the Coder container"
elif command -v ping >/dev/null 2>&1 && icmp_check "$CLIENT_B_IP"; then
    pass "ICMP: $CLIENT_B_IP"
else
    warn "ICMP unavailable: $CLIENT_B_IP (may be filtered; HTTP checks continue)"
fi

echo
echo "--- 3. Vector metrics: services, instances, transforms, sinks"
for vector_url in $VECTOR_URLS; do
    check_metrics "${vector_url%/}"
done

if [[ "$MODE" == "--coder" ]]; then
    echo
    echo "--- 4. Prometheus and Grafana"
    skip "Prometheus API: restricted on the shared stand"
    skip "Grafana API: restricted on the shared stand"
    cat <<'EOF'

Manual checks in Grafana: up{job="vector-students"} == 1,
count by (component_kind) (vector_component_received_events_total),
rate(vector_component_received_events_total{component_kind="transform"}[1m]);
find your stand by the student, workspace and host labels.
EOF
else
    echo
    echo "--- 4. Prometheus and Grafana"
    if request "${PROMETHEUS_URL%/}/-/ready" >/dev/null; then
        pass "Prometheus ready: $PROMETHEUS_URL"
    else
        fail "Prometheus not ready: $PROMETHEUS_URL"
    fi

    if result=$(request "${PROMETHEUS_URL%/}/api/v1/targets?state=active") && \
       "$PYTHON_BIN" -c '
import json, sys
try:
    data = json.load(sys.stdin)
    if data.get("status") != "success":
        print("Prometheus returned status != success", file=sys.stderr); sys.exit(1)
    job, instance = sys.argv[1], sys.argv[2]
    found = [t for t in data["data"]["activeTargets"]
             if t.get("labels", {}).get("job") == job
             and t.get("labels", {}).get("instance") == instance]
    if not found:
        print(f"target job={job} instance={instance} not found", file=sys.stderr); sys.exit(1)
    for t in found:
        print("Target:", t.get("scrapeUrl"), "health:", t.get("health"),
              "error:", t.get("lastError") or "none")
    sys.exit(0 if all(t.get("health") == "up" for t in found) else 1)
except (ValueError, KeyError, TypeError) as error:
    print("Unexpected Prometheus response:", error, file=sys.stderr); sys.exit(1)
' "$PROM_JOB" "$VECTOR_INSTANCE" <<< "$result"; then
        pass "Prometheus target UP: $PROM_JOB / $VECTOR_INSTANCE"
    else
        fail "Prometheus target is not UP: $PROM_JOB / $VECTOR_INSTANCE"
    fi

    if result=$(request "${GRAFANA_URL%/}/api/health") && \
       "$PYTHON_BIN" -c '
import json, sys
try:
    sys.exit(0 if json.load(sys.stdin).get("database") == "ok" else 1)
except (ValueError, AttributeError):
    sys.exit(1)
' <<< "$result"; then
        pass "Grafana database OK: $GRAFANA_URL"
    else
        fail "Grafana health check failed: $GRAFANA_URL"
    fi

    cat <<'EOF'

Manual checks in Grafana:
  up{job="vector"} == 1
  count by (component_kind) (vector_component_received_events_total)
  rate(vector_component_received_events_total{component_kind="transform"}[1m])
EOF
fi

echo
printf 'Result: [FAIL] %s, [WARN] %s, [SKIP] %s\n' "$failed" "$warnings" "$skipped"
if (( failed > 0 )); then
    echo "Stand is not ready: fix the [FAIL] lines."
    exit 1
fi
echo "Required checks passed."
exit 0
