#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
service="$(kubectl get services -n envoy-gateway-system \
  -l gateway.envoyproxy.io/owning-gateway-name=timepilot-gateway,gateway.envoyproxy.io/owning-gateway-namespace=timepilot \
  -o jsonpath='{.items[0].metadata.name}')"
[ -n "$service" ] || { echo 'Envoy Service not found; run delivery/deploy.sh' >&2; exit 1; }
mkdir -p delivery/artifacts
echo 'Envoy: http://127.0.0.1:8080/ (keep this terminal open; Ctrl+C to stop)'
echo 'Connection log: delivery/artifacts/port-forward.log'
exec kubectl port-forward -n envoy-gateway-system "service/$service" 8080:80 --address=127.0.0.1 \
  >delivery/artifacts/port-forward.log 2>&1
