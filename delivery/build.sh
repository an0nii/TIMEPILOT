#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
for release in v1 v2; do
  IMAGE="timepilot:release-$release" VERSION="$release" ./scripts/minikube-build.sh
done
