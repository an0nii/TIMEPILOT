#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
python3 - <<'PY'
from pathlib import Path
import json
import zipfile

root = Path.cwd()
runs = sorted((root / 'delivery/artifacts').glob('*/summary.json'))
valid = []
for path in runs:
    data = json.loads(path.read_text())
    if len(data) == 5 and all(v.get('passed') for v in data.values()):
        valid.append(path.parent)
if not valid:
    raise SystemExit('Run delivery/record.sh first: no successful complete demonstration found')
run = valid[-1]
if not (run / 'strategies.mp4').is_file():
    raise SystemExit('Export the recorded session to strategies.mp4; see delivery/СКРИНКАСТ.md')
with zipfile.ZipFile('timepilot-delivery.zip', 'w', zipfile.ZIP_DEFLATED) as archive:
    for folder in ('cmd', 'internal', 'migrations', 'k8s', 'scripts', 'delivery'):
        for path in (root / folder).rglob('*'):
            if not path.is_file() or '__pycache__' in path.parts:
                continue
            if 'artifacts' in path.parts and run not in path.parents:
                continue
            archive.write(path, path.relative_to(root))
    for filename in ('go.mod', 'go.sum', 'Dockerfile', '.dockerignore', 'README.md'):
        archive.write(root / filename, filename)
    archive.write(root / 'delivery/Отчёт.md', 'Отчёт.md')
print(f'Created timepilot-delivery.zip; demonstration: {run.relative_to(root)}')
PY
