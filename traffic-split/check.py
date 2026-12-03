#!/usr/bin/env python3
"""Send exactly 100-200 real HTTP requests through Envoy and save every outcome."""
import argparse
import collections
import datetime as dt
import json
from pathlib import Path
import urllib.error
import urllib.request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://127.0.0.1:8080')
    parser.add_argument('--count', type=int, default=200)
    parser.add_argument('--output', type=Path, default=Path(__file__).resolve().parent / 'results')
    args = parser.parse_args()
    if not 100 <= args.count <= 200:
        parser.error('--count must be between 100 and 200')
    args.output.mkdir(parents=True, exist_ok=True)
    counts = collections.Counter()
    errors = 0
    lines = []
    url = args.url.rstrip('/') + '/api/v1/version'
    started = dt.datetime.now(dt.timezone.utc).isoformat()
    with (args.output / 'responses.jsonl').open('w') as stream:
        for number in range(1, args.count + 1):
            row = {'number': number, 'time': dt.datetime.now(dt.timezone.utc).isoformat(), 'url': url}
            try:
                request = urllib.request.Request(url, headers={'Connection': 'close', 'Cache-Control': 'no-cache'})
                with urllib.request.urlopen(request, timeout=5) as response:
                    payload = json.load(response)
                    row.update(status=response.status, version=payload.get('version'), pod=payload.get('pod'),
                               request_id=response.headers.get('X-Timepilot-Request-ID'))
                    if (response.status != 200 or row['version'] not in ('v1', 'v2') or not row['pod'] or
                            response.headers.get('X-Timepilot-Version') != row['version'] or
                            response.headers.get('X-Timepilot-Pod') != row['pod']):
                        raise ValueError('Unexpected response or inconsistent release identity')
                    counts[row['version']] += 1
            except urllib.error.HTTPError as error:
                row.update(status=error.code, error=str(error))
                errors += 1
            except (urllib.error.URLError, TimeoutError, ValueError) as error:
                row.update(error=str(error))
                errors += 1
            stream.write(json.dumps(row, ensure_ascii=False) + '\n')
            stream.flush()
            line = f"{number:03}/{args.count} HTTP={row.get('status', 'error')} version={row.get('version', '?')} pod={row.get('pod', '?')}"
            print(line, flush=True)
            lines.append(line)
    summary = {
        'started_at': started, 'finished_at': dt.datetime.now(dt.timezone.utc).isoformat(),
        'url': url, 'requests': args.count, 'counts': {v: counts[v] for v in ('v1', 'v2')},
        'errors': errors, 'expected_percent': {'v1': 90, 'v2': 10},
        'observed_percent': {v: round(100 * counts[v] / args.count, 2) for v in ('v1', 'v2')},
        'passed': errors == 0 and sum(counts.values()) == args.count and all(counts[v] > 0 for v in ('v1', 'v2')),
    }
    (args.output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    lines.extend(['', f"Requests: {args.count}; HTTP/validation errors: {errors}",
                  f"v1: {counts['v1']} ({summary['observed_percent']['v1']}%); expected 90%",
                  f"v2: {counts['v2']} ({summary['observed_percent']['v2']}%); expected 10%",
                  'Weights define probabilities; a finite sample need not match 90/10 exactly.',
                  'PASS' if summary['passed'] else 'FAIL'])
    (args.output / 'requests.log').write_text('\n'.join(lines) + '\n')
    print('\n'.join(lines[-6:]), flush=True)
    if not summary['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
