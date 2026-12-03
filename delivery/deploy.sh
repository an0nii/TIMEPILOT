#!/bin/sh
set -eu
cd "$(dirname "$0")/.."

[ "$(kubectl config current-context)" = minikube ] || {
  echo 'Select the local minikube context first.' >&2; exit 1;
}
kubectl apply -f k8s/00-namespace.yaml
# Preserve existing credentials and data; initialize only a fresh installation.
if ! kubectl get secret timepilot-secrets -n timepilot >/dev/null 2>&1; then
  kubectl apply -f k8s/01-config.yaml
fi
if ! kubectl get configmap timepilot-config -n timepilot >/dev/null 2>&1; then
  kubectl create --dry-run=client -f k8s/01-config.yaml -o json | python3 -c '
import json, sys
items = json.load(sys.stdin)["items"]
print(json.dumps(next(item for item in items if item["kind"] == "ConfigMap")))
' | kubectl apply -f -
fi
kubectl apply -f k8s/02-postgres.yaml
kubectl rollout status statefulset/postgres -n timepilot --timeout=300s

# The release Job uses the same embedded migrations and existing DB credentials.
kubectl create --dry-run=client -f k8s/03-migrate.yaml -o json | python3 -c '
import json, sys
job = json.load(sys.stdin)
job["metadata"]["name"] = "timepilot-release-migrate"
job["spec"]["template"]["spec"]["containers"][0]["image"] = "timepilot:release-v1"
print(json.dumps(job))
' | kubectl apply -f -
kubectl wait -n timepilot --for=condition=complete job/timepilot-release-migrate --timeout=180s

helm upgrade --install timepilot-eg oci://docker.io/envoyproxy/gateway-helm \
  --version v1.10.0 -n envoy-gateway-system --create-namespace \
  -f delivery/envoy-values.yaml --wait --timeout 5m
kubectl apply -f delivery/gateway.yaml
for track in rolling blue green; do
  kubectl apply -k "delivery/apps/$track"
  kubectl rollout status "deployment/timepilot-release-$track" -n timepilot --timeout=180s
done
kubectl apply -f delivery/active-service.yaml
kubectl apply -f delivery/routes/rolling.yaml
kubectl wait -n timepilot --for=condition=Programmed gateway/timepilot-gateway --timeout=180s
kubectl get pods -n timepilot -l app.kubernetes.io/part-of=delivery-lab -o wide
echo 'Ready. Run ./delivery/forward.sh in another terminal, then python3 delivery/demo.py all.'
