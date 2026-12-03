# Gateway API: распределение 90/10

Отдельное задание: две версии TimePilot, по одному ClusterIP Service на каждую,
Envoy Gateway и HTTPRoute с весами 90/10. Проверка — ровно 200 HTTP-запросов.

## Файлы

| Файл | Назначение |
|---|---|
| `01-v1.yaml` | Deployment v1 (`timepilot-release-blue`) и ClusterIP Service |
| `02-v2.yaml` | Deployment v2 (`timepilot-release-green`) и ClusterIP Service |
| `03-gateway.yaml` | EnvoyProxy, GatewayClass и Gateway |
| `04-route-90-10.yaml` | HTTPRoute: v1 weight 90, v2 weight 10 |
| `envoy-values.yaml` | Параметры официального Helm-чарта Envoy Gateway v1.10.0 |
| `check.py` | Отправка 100–200 запросов, сохранение каждого результата и итогов |
| `results/` | Реальные результаты 200 запросов и состояние Kubernetes |
| `Отчёт.md` | Полный YAML, метод проверки, фактическое распределение и вывод |

YAML Deployment/Service уже развёрнут из Kustomize в обычные файлы: для этого задания
не требуется читать overlays. Используются совместимые ресурсы предыдущего задания,
поэтому не надо одновременно запускать `delivery/demo.py`: он меняет тот же HTTPRoute.

## Повторить на подготовленном minikube

Из корня проекта:

```bash
minikube start
kubectl config use-context minikube
./traffic-split/deploy.sh
```

В отдельном Terminal:

```bash
./delivery/forward.sh
```

В основном Terminal:

```bash
python3 traffic-split/check.py --count 200
python3 traffic-split/build-report.py
./traffic-split/package.sh
```

`check.py` отправляет ровно указанное число запросов **через Envoy** на
`http://127.0.0.1:8080/api/v1/version`, без повторов и скрытого увеличения выборки.
Версия берётся из реального JSON-ответа и сверяется с HTTP-заголовком, имя Pod также
проверяется. Connection: close предотвращает повторное использование клиентского
соединения; распределение выполняет Envoy, а не случайный выбор URL в скрипте.

Скрипт сохраняет `responses.jsonl`, `requests.log`, `summary.json` в `results/`.
При повторном запуске они заменяются новым измерением. Чтобы сохранить отдельный
эксперимент, укажите `--output /путь/к/папке`; генератор отчёта читает штатный `results/`.

## Если кластер чистый

Нужны Docker/OrbStack, minikube, kubectl, Helm и Python 3. Сначала подготовить
PostgreSQL, миграцию и образы приложения общими скриптами проекта:

```bash
open -a OrbStack
minikube start --cpus=4 --memory=4096
./delivery/build.sh
./delivery/deploy.sh
./traffic-split/deploy.sh
```

Для существующего minikube лимиты из `start` не изменяют ранее созданный профиль.
Если ресурсов не хватает, не удаляйте кластер с данными. Для используемого здесь
Docker driver можно увеличить текущие лимиты без удаления:

```bash
docker update --cpus=4 --memory=4g --memory-swap=8g minikube
```

`deploy.sh` нового задания переиспользует готовые образы `timepilot:release-v1/v2`,
ConfigMap, Secret и PostgreSQL. Схема БД одинакова у обеих версий, состояние хранится
в PostgreSQL. Для установки Envoy используются локальные `envoy-values.yaml` и
официальный чарт с зафиксированной версией.

## Результаты и сдача

Смотрите [Отчёт.md](Отчёт.md) и [results/summary.json](results/summary.json).
Отчёт содержит полные манифесты, поэтому его можно читать отдельно от исходников.
`package.sh` создаёт `timepilot-traffic-split.zip`: отчёт в корне, исходный код,
манифесты, необходимые скрипты и реальные результаты проверки. Видео для этого
задания не требуется.

После проверки: Ctrl+C в Terminal с port-forward, затем `minikube stop`.
