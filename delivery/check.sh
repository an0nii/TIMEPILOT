#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
kubectl get deployments -n timepilot -l delivery.timepilot/track
kubectl get pods -n timepilot -l app.kubernetes.io/part-of=delivery-lab -o wide
kubectl get gateway,httproute -n timepilot
kubectl get deployments,services -n envoy-gateway-system
kubectl get endpointslices -n timepilot -l kubernetes.io/service-name=timepilot-active
curl --fail --silent --show-error -i http://127.0.0.1:8080/api/v1/version
