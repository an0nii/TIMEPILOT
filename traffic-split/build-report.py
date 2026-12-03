#!/usr/bin/env python3
"""Build a self-contained report from the actual saved responses and YAML files."""
import collections
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
summary = json.loads((HERE / 'results/summary.json').read_text())
rows = [json.loads(line) for line in (HERE / 'results/responses.jsonl').read_text().splitlines()]
assert summary['passed'] and 100 <= summary['requests'] <= 200
assert len(rows) == summary['requests']
assert [row['number'] for row in rows] == list(range(1, len(rows) + 1))
assert all(row.get('status') == 200 and not row.get('error') for row in rows)
counts = collections.Counter(row['version'] for row in rows)
assert dict(counts) == summary['counts'] and set(counts) == {'v1', 'v2'}
total = len(rows)
p1 = 100 * counts['v1'] / total
p2 = 100 * counts['v2'] / total
deviation = abs(p2 - 10)
judgement = ('Наблюдаемое распределение близко к заданным весам 90/10.' if deviation <= 5 else
             'В этой выборке наблюдается заметное отклонение от 90/10; для уточнения нужны дополнительные независимые измерения.')
parts = [f'''# Gateway API: распределение трафика 90/10

## 1. Что развёрнуто

Приложение TimePilot: Go HTTP API с веб-интерфейсом, PostgreSQL как внешнее
хранилище данных. Две сборки используют совместимую схему БД и различаются версией
Go-бинарника, встроенной при сборке Docker-образа через VERSION/ldflags.

| Версия | Deployment | Образ | Реплики | ClusterIP Service |
|---|---|---|---:|---|
| v1 | timepilot-release-blue | timepilot:release-v1 | 2 | timepilot-release-blue:8080 |
| v2 | timepilot-release-green | timepilot:release-v2 | 2 | timepilot-release-green:8080 |

В каждом Service явно указан `type: ClusterIP`; селекторы разделяют Pod по метке
`delivery.timepilot/track`. Kubernetes не смешивает две версии внутри одного
backend Service. У приложения есть startup/readiness/liveness-пробы, метрики и
корректное завершение. GET `/api/v1/version` возвращает версию и имя Pod; те же
значения доступны в `X-Timepilot-Version` и `X-Timepilot-Pod`.

Envoy Gateway устанавливается официальным Helm-чартом v1.10.0. GatewayClass
выбирает Envoy, Gateway предоставляет HTTP listener, HTTPRoute задаёт веса 90/10.
EnvoyProxy настраивает сервис самого proxy как ClusterIP для локального port-forward.

```text
200 запросов клиента → localhost:8080 → port-forward к Envoy Proxy
                                          ↓
                              Gateway + HTTPRoute 90/10
                               /                     \\
                  Service v1, weight 90       Service v2, weight 10
                         ↓                          ↓
                     2 Pod v1                   2 Pod v2
                               \\                     /
                                  общая PostgreSQL
```

В эксперименте выполнен один замер из {total} запросов при неизменных весах 90/10.

## 2. Проверка {total} запросами

Команды выполнялись из корня репозитория:

```bash
minikube start
kubectl config use-context minikube
./traffic-split/deploy.sh
# В отдельном Terminal, оставить открытым:
./delivery/forward.sh
# В основном Terminal:
python3 traffic-split/check.py --count {total}
python3 traffic-split/build-report.py
```

Два образа и PostgreSQL уже находились в существующем minikube. Для чистого
окружения сначала выполняются `./delivery/build.sh` и `./delivery/deploy.sh`.
Полная инструкция — в `traffic-split/README.md`.

Перед проверкой Deployment имели по две доступных реплики. Gateway —
`Programmed=True`; HTTPRoute — `Accepted=True` и `ResolvedRefs=True` на текущем
поколении конфигурации. Это зафиксировано в `results/cluster-state.yaml`, а вывод
установки — в `results/deployment.log`.

Скрипт выполнил **ровно {total}** GET `{summary['url']}`, без повторов неудачных
запросов, чтобы не искажать выборку. Каждый запрос прошёл через Envoy, а не напрямую
в Pod. Для каждого ответа проверены HTTP 200, версия из JSON, имя Pod и их
соответствие заголовкам. Выбор версии выполнялся Gateway, а не клиентом.

Начало измерения: `{summary['started_at']}`; конец: `{summary['finished_at']}`.
Временные метки приведены в UTC.

| Версия | Число ответов | Фактическая доля | Заданный вес | Ожидаемое среднее число |
|---|---:|---:|---:|---:|
| v1 | {counts['v1']} | {p1:.1f}% | 90% | {total * .9:g} |
| v2 | {counts['v2']} | {p2:.1f}% | 10% | {total * .1:g} |
| Всего | {total} | 100% | 100% | {total} |

HTTP-ошибки и ошибки проверки ответа: **{summary['errors']}**.

Полная выборка: [responses.jsonl](results/responses.jsonl).
Читаемый журнал всех запросов: [requests.log](results/requests.log).
Машинный итог: [summary.json](results/summary.json).

## 3. Краткий вывод

Из {total} запросов v1 обработала {counts['v1']} ({p1:.1f}%), v2 — {counts['v2']}
({p2:.1f}%). Отклонение доли v2 от заданных 10% составляет {deviation:.1f}
процентного пункта. {judgement}

Веса задают вероятности выбора backend, а не обязательное точное количество
ответов в каждой сотне. Поэтому небольшое отклонение конечной выборки от 180/20
для 200 запросов нормально и само по себе не означает ошибку маршрутизации.
Повторный запуск может дать другие числа. Успешные ответы обеих версий и
фактическая конфигурация HTTPRoute подтверждают работу взвешенного маршрута;
одна небольшая выборка не является гарантией точной доли для любого будущего окна.

## 4. Все использованные манифесты

Ниже приведено полное содержимое исходных YAML для этого эксперимента. Они могут
применяться обычным `kubectl apply -f`, без рендера Kustomize. ConfigMap, Secret и
PostgreSQL переиспользуются из проекта (`k8s/01-config.yaml`, `k8s/02-postgres.yaml`).
Образы доступны локально в minikube, поэтому указан `imagePullPolicy: Never`.
''']

for filename, title in (
    ('01-v1.yaml', 'Deployment и ClusterIP Service версии v1'),
    ('02-v2.yaml', 'Deployment и ClusterIP Service версии v2'),
    ('03-gateway.yaml', 'EnvoyProxy, GatewayClass и Gateway'),
    ('04-route-90-10.yaml', 'HTTPRoute с весами 90/10'),
    ('envoy-values.yaml', 'Значения Helm-чарта Envoy Gateway'),
):
    parts.append(f'\n### {title}\n\nФайл: `traffic-split/{filename}`.\n\n```yaml\n{(HERE / filename).read_text().rstrip()}\n```\n')

parts.append('''
## 5. Артефакты и состояние стенда

- `traffic-split/Отчёт.md` — этот отчёт с полными манифестами и выводом.
- `traffic-split/01-v1.yaml`, `02-v2.yaml`, `03-gateway.yaml`, `04-route-90-10.yaml` — исходные YAML.
- `traffic-split/envoy-values.yaml` — значения Helm-чарта.
- `traffic-split/check.py` — воспроизводимая проверка 100–200 запросов.
- `traffic-split/results/` — каждый ответ, подсчёт и состояние ресурсов.
- `timepilot-traffic-split.zip` — архив отчёта, исходников, манифестов и результатов.

Стенд можно остановить командой `minikube stop`, предварительно завершив
port-forward через Ctrl+C. Удалять PostgreSQL/PVC не нужно. После запуска
в кластере сохранена конфигурация HTTPRoute 90/10.
Видеозапись не требуется условиями этого задания.

Описание весов: [официальная документация Envoy Gateway](https://gateway.envoyproxy.io/docs/tasks/traffic/http-traffic-splitting/).
''')
(HERE / 'Отчёт.md').write_text('\n'.join(parts))
print(f'Updated {HERE / "Отчёт.md"} from {total} actual responses')
