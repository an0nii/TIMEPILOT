#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
[ "$(kubectl config current-context)" = minikube ] || {
  echo 'Select the local minikube context first.' >&2; exit 1;
}
kubectl get secret/timepilot-secrets configmap/timepilot-config -n timepilot >/dev/null
kubectl rollout status statefulset/postgres -n timepilot --timeout=180s
helm upgrade --install timepilot-eg oci://docker.io/envoyproxy/gateway-helm \
  --version v1.10.0 -n envoy-gateway-system --create-namespace \
  -f traffic-split/envoy-values.yaml --wait --timeout 5m
kubectl apply -f traffic-split/01-v1.yaml -f traffic-split/02-v2.yaml
kubectl rollout status deployment/timepilot-release-blue -n timepilot --timeout=180s
kubectl rollout status deployment/timepilot-release-green -n timepilot --timeout=180s
kubectl apply -f traffic-split/03-gateway.yaml -f traffic-split/04-route-90-10.yaml
kubectl wait -n timepilot --for=condition=Programmed gateway/timepilot-gateway --timeout=180s
python3 - <<'PY'
import json, subprocess, time
for _ in range(80):
    route = json.loads(subprocess.check_output([
        'kubectl', '-n', 'timepilot', 'get', 'httproute', 'timepilot-delivery', '-o', 'json']))
    generation = route['metadata']['generation']
    for parent in route.get('status', {}).get('parents', []):
        conditions = {c['type']: c for c in parent.get('conditions', [])}
        if all(conditions.get(key, {}).get('status') == 'True' and
               conditions[key].get('observedGeneration') == generation for key in ('Accepted', 'ResolvedRefs')):
            print(f'HTTPRoute generation={generation}: Accepted=True, ResolvedRefs=True', flush=True)
            time.sleep(2)
            raise SystemExit(0)
    time.sleep(.5)
raise SystemExit('HTTPRoute did not accept the current configuration')
PY
kubectl get deployment,service -n timepilot -l 'delivery.timepilot/track in (blue,green)'
