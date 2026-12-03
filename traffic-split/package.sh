#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
python3 traffic-split/build-report.py
python3 - <<'PY'
from pathlib import Path
import zipfile

root = Path.cwd()
with zipfile.ZipFile('timepilot-traffic-split.zip', 'w', zipfile.ZIP_DEFLATED) as archive:
    for folder in ('traffic-split', 'delivery', 'cmd', 'internal', 'migrations', 'scripts', 'k8s'):
        for path in (root / folder).rglob('*'):
            if not path.is_file() or 'artifacts' in path.parts or '__pycache__' in path.parts:
                continue
            archive.write(path, path.relative_to(root))
    for filename in ('go.mod', 'go.sum', 'Dockerfile', '.dockerignore'):
        archive.write(root / filename, filename)
    report = (root / 'traffic-split/Отчёт.md').read_text()
    archive.writestr('Отчёт.md', report.replace('](results/', '](traffic-split/results/'))
print('Created timepilot-traffic-split.zip')
PY
