# Стратегии развёртывания TimePilot

Пять стратегий через Envoy Gateway и Gateway API: Rolling, Blue/Green с откатом,
Canary 90/10 → 50/50 → 0/100, A/B по заголовку и Shadow для GET-запросов.

## Быстрый запуск на Mac

Из корня репозитория; нужны Docker/OrbStack, minikube, kubectl, Helm и Python 3.
Для записи установлен `asciinema` (`brew install asciinema`). Для экспорта MP4 нужен
Swift из Xcode Command Line Tools (`xcode-select --install`, если их ещё нет).

```bash
cd /Users/antonbarabulya/GolandProjects/timepilot
open -a OrbStack
minikube start --cpus=4 --memory=4096
kubectl config use-context minikube
./delivery/build.sh
./delivery/deploy.sh
```

`build.sh` собирает два настоящих образа `timepilot:release-v1` и
`timepilot:release-v2`, передавая VERSION в Go-бинарник через ldflags. Бизнес-логика и
схема БД совместимы: различается идентификатор сборки. После подготовки демо образы
во время переключений не пересобираются. В рабочей системе вместо учебных тегов
следует использовать уникальные теги коммитов/неизменяемые digest.

`deploy.sh` использует существующую PostgreSQL и не удаляет её PVC. На чистом кластере
создаёт БД и запускает миграцию. Три демонстрационных Deployment отделены от прежнего
`deployment/timepilot`; каждый имеет две реплики. ConfigMap и существующий Secret
переиспользуются, demo-манифесты не содержат SLO fault injection.

В отдельном Terminal, оставить открытым:

```bash
./delivery/forward.sh
```

Открыть <http://127.0.0.1:8080/>. Проброшен Service **Envoy**, а не Service приложения:
все показанные запросы проходят через правила Gateway API. Порт 8080 должен быть
свободен от прежнего port-forward. Внешний LoadBalancer и `minikube tunnel` не нужны:
Envoy Service имеет тип ClusterIP.

В основном Terminal:

```bash
./delivery/check.sh
./delivery/record.sh
```

Запись занимает обычно 2–3 минуты. Результаты — в новой папке
`delivery/artifacts/YYYYMMDD-HHMMSS/`: видео терминала `.cast`, журнал команд,
ответы HTTP, JSON-логи обеих версий, состояния ресурсов и `summary.json`.
Скрипт завершается успешно только после проверки всех пяти стратегий.

Чтобы сделать MP4 и архив, следуйте [сценарию записи](СКРИНКАСТ.md).
[Отчёт](Отчёт.md) содержит объяснение стратегий и результаты проверенного прогона.

## Запуск отдельной стратегии

```bash
python3 delivery/demo.py rolling
python3 delivery/demo.py blue-green
python3 delivery/demo.py canary
python3 delivery/demo.py ab
python3 delivery/demo.py shadow
```

Для каждой команды создаётся отдельная папка с результатами. Для итогового архива
нужен один успешный прогон `all`. Не запускайте несколько сценариев одновременно:
они управляют одним HTTPRoute `timepilot-delivery`.

## Что находится в Kubernetes

```text
Клиент → localhost:8080 → port-forward → Envoy Proxy :80
                                          │
                                 Gateway + HTTPRoute
                                          │
           ┌──────────────────────────────┼─────────────────────────────┐
           ↓                              ↓                             ↓
  timepilot-release-rolling     timepilot-release-blue       timepilot-release-green
       2 Pod, v1→v2                 2 Pod, v1                    2 Pod, v2
           └──────────────────────────────┬─────────────────────────────┘
                                         ↓
                              PostgreSQL + существующий PVC
```

Controller Envoy Gateway и управляемый Envoy Proxy — разные Deployment в
`envoy-gateway-system`. Gateway/HTTPRoute/приложения находятся в `timepilot`.
GatewayClass — ресурс всего кластера. В этих стратегиях новый sidecar не нужен.

`/api/v1/version` возвращает версию и имя Pod; каждый ответ API содержит заголовки
`X-Timepilot-Version` и `X-Timepilot-Pod`. `X-Timepilot-Request-ID` возвращает ID,
который приложение действительно получило от Envoy. Он может отличаться от ID
клиента; именно фактический ID сопоставляется в логах Shadow.

## Файлы

| Путь | Назначение |
|---|---|
| `base/` | Общий Deployment и Service, probes, 2 реплики, graceful shutdown |
| `apps/rolling`, `apps/blue`, `apps/green` | Kustomize: имена, селекторы и образы |
| `envoy-values.yaml` | Настройки официального Helm-чарта Envoy Gateway v1.10.0 |
| `gateway.yaml` | EnvoyProxy, GatewayClass, Gateway |
| `active-service.yaml` | Переключаемый Service Blue/Green |
| `routes/` | Альтернативные состояния одного HTTPRoute |
| `demo.py` | Реальные запросы, проверки и сбор доказательств |
| `record.sh` | Терминальная запись всех стратегий без загрузки в интернет |
| `export-video.swift` | Экспорт настоящего asciicast в MP4 средствами macOS |
| `package-submission.sh` | Архив исходников, манифестов, отчёта, видео и логов |

## Вернуть обычный маршрут после демонстрации

```bash
kubectl apply -f delivery/active-service.yaml
kubectl apply -f delivery/routes/blue-green.yaml
```

Это возвращает трафик на blue/v1 и убирает зеркалирование. Распространение изменений
занимает некоторое время. Для повторной записи `demo.py` сам подготовит начальные
состояния. Команда `kubectl apply -f delivery/routes/` не нужна: файлы являются
взаимоисключающими состояниями одного маршрута, применяйте выбранный файл.

## Остановка

Остановить port-forward через Ctrl+C. При необходимости остановить весь локальный
кластер без удаления данных:

```bash
minikube stop
```

Для освобождения только реплик демо:

```bash
kubectl scale deployment -n timepilot -l delivery.timepilot/track --replicas=0
```

При следующем `deploy.sh` снова будет по две реплики. Команды удаления namespace
или PVC для этого задания не нужны.

## Если что-то не работает

```bash
kubectl describe gateway timepilot-gateway -n timepilot
kubectl describe httproute timepilot-delivery -n timepilot
kubectl get pods -n envoy-gateway-system
kubectl logs -n envoy-gateway-system deployment/envoy-gateway --tail=100
kubectl get events -n timepilot --sort-by=.lastTimestamp
kubectl logs -n timepilot deployment/timepilot-release-green --tail=30
```

Нужны `Accepted=True`, `ResolvedRefs=True` у актуального поколения HTTPRoute,
`Programmed=True` у Gateway и Ready-реплики приложений. `ErrImageNeverPull` означает,
что надо выполнить `build.sh` для этого minikube. `Pending` проверяется через describe:
возможно, ресурсы заняты стендами предыдущих заданий. Старые monitoring/observability
не обязательны для выполнения стратегий.

Материал `demo` преподавателя не был приложен к запросу. Использованы официальные
примеры [установки](https://gateway.envoyproxy.io/docs/install/install-helm/),
[разделения трафика](https://gateway.envoyproxy.io/docs/tasks/traffic/http-traffic-splitting/),
[маршрутизации](https://gateway.envoyproxy.io/docs/tasks/traffic/http-routing/) и
[зеркалирования](https://gateway.envoyproxy.io/docs/tasks/traffic/http-request-mirroring/).
