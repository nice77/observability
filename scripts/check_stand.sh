#!/usr/bin/env bash
# Author: Chumakov Arseniy
# Issue: #7
# Read-only check of the local lab stand. Run on server-A.
set -u

MODE=${1:---local}

if [[ "$MODE" == "--coder" ]]; then
    VECTOR_URL=${VECTOR_URL:-http://127.0.0.1:9598}
fi
CLIENT_B_IP=${CLIENT_B_IP:-10.0.0.6}
SERVER_A_IP=${SERVER_A_IP:-10.0.0.5}
VECTOR_URL=${VECTOR_URL:-http://$CLIENT_B_IP:9598}
PROMETHEUS_URL=${PROMETHEUS_URL:-http://$SERVER_A_IP:9090}
GRAFANA_URL=${GRAFANA_URL:-http://$SERVER_A_IP:3000}
VECTOR_INSTANCE=${VECTOR_INSTANCE:-client-b:9598}
failed=0
pass() { printf '[OK] %s\n' "$1"; }
fail() { printf '[FAIL] %s\n' "$1" >&2; failed=$((failed+1)); }
warn() { printf '[WARN] %s\n' "$1"; }
if [[ ${1:-} == --help ]]; then
    echo 'Usage: bash scripts/check_stand.sh [--local|--coder]'
    echo 'Overrides: CLIENT_B_IP SERVER_A_IP VECTOR_URL PROMETHEUS_URL GRAFANA_URL VECTOR_INSTANCE'
    exit 0
fi
for tool in curl python3; do
    command -v "$tool" >/dev/null 2>&1 || { echo "Missing dependency: $tool" >&2; exit 2; }
done
request() { curl --fail --silent --show-error --connect-timeout 3 --max-time 8 "$@"; }
if [[ "$MODE" != "--local" && "$MODE" != "--coder" ]]; then
    echo "Unknown mode: $MODE"
    exit 2
fi

if [[ "$MODE" == "--coder" ]]; then
    echo "[SKIP] ICMP: restricted container"
elif command -v ping >/dev/null 2>&1 && ping -c 2 -W 2 "$CLIENT_B_IP" >/dev/null 2>&1; then
    pass "ICMP: $CLIENT_B_IP"
else
    warn "ICMP unavailable: $CLIENT_B_IP (may be filtered; HTTP checks continue)"
fi
if metrics=$(request "${VECTOR_URL%/}/metrics") && grep -Eq '^vector_[[:alnum:]_]+([{[:space:]]|$)' <<< "$metrics"; then
    pass "Vector metrics: ${VECTOR_URL%/}/metrics"
else
    fail "Vector metrics unavailable or no vector_* samples: $VECTOR_URL"
fi
if [[ "$MODE" == "--coder" ]]; then
    echo "[SKIP] Direct Prometheus API: restricted access"
    echo "[SKIP] Grafana health API: restricted access"
    echo ""
    echo "Manual verification in Grafana:"
    echo "1. Open a dashboard panel with Prometheus"
    echo '2. Query: up{job="vector-students"}'
    echo '3. Check your student and workspace labels'
    echo '4. Query: vector_component_received_events_total'
    echo ""
    echo "Failed automated checks: $failed"
    echo "Remote integration requires manual verification"
    if (( failed > 0 )); then exit 1; fi
    exit 0
fi

if request "${PROMETHEUS_URL%/}/-/ready" >/dev/null; then
    pass "Prometheus ready: $PROMETHEUS_URL"
else
    fail "Prometheus not ready: $PROMETHEUS_URL"
fi
if result=$(request "${PROMETHEUS_URL%/}/api/v1/targets?state=active") && python3 -c '
import json, sys
try:
    data = json.load(sys.stdin)
    targets = data["data"]["activeTargets"]
    found = [t for t in targets if t.get("labels", {}).get("job") == "vector" and t.get("labels", {}).get("instance") == sys.argv[1]]
    if data.get("status") != "success" or not found:
        print("Vector target not found", file=sys.stderr); sys.exit(1)
    for t in found:
        print("Target:", t.get("scrapeUrl"), "health:", t.get("health"), "error:", t.get("lastError") or "none")
    sys.exit(0 if all(t.get("health") == "up" for t in found) else 1)
except (ValueError, KeyError, TypeError) as e:
    print("Invalid Prometheus response:", e, file=sys.stderr); sys.exit(1)
' "$VECTOR_INSTANCE" <<< "$result"; then
    pass "Prometheus target UP: $VECTOR_INSTANCE"
else
    fail "Prometheus target not UP: $VECTOR_INSTANCE"
fi
if result=$(request "${GRAFANA_URL%/}/api/health") && python3 -c '
import json, sys
try: sys.exit(0 if json.load(sys.stdin).get("database") == "ok" else 1)
except (ValueError, AttributeError): sys.exit(1)
' <<< "$result"; then
    pass "Grafana database OK: $GRAFANA_URL"
else
    fail "Grafana health check failed: $GRAFANA_URL"
fi
printf '\nFailed checks: %s\n' "$failed"
echo 'Manual: Grafana Explore -> Prometheus -> up{job="vector"}; verify the expected instance.'
if (( failed > 0 )); then exit 1; fi
exit 0
