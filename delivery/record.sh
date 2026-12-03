#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
command -v asciinema >/dev/null 2>&1 || { echo 'Install asciinema: brew install asciinema' >&2; exit 1; }
DELIVERY_ARTIFACTS="$PWD/delivery/artifacts/$(date +%Y%m%d-%H%M%S)"
export DELIVERY_ARTIFACTS
mkdir -p "$DELIVERY_ARTIFACTS"
asciinema rec --cols 140 --rows 40 --title 'TimePilot: five deployment strategies' \
  --command 'python3 delivery/demo.py all' "$DELIVERY_ARTIFACTS/strategies.cast"
# asciinema 2.x can return success when the child failed; inspect real results.
python3 - "$DELIVERY_ARTIFACTS/summary.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
assert len(data) == 5 and all(v.get('passed') for v in data.values()), data
PY
echo "Recording and logs: $DELIVERY_ARTIFACTS"
