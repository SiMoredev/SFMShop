# Развёртывание SFMShop в Kubernetes на Mac

Эта инструкция разворачивает API, RabbitMQ, producer и два consumer в namespace `sfmshop` локального кластера Docker Desktop. Для проверки используются отдельные PostgreSQL и Redis. Тестовые письма принимает Mailpit.

Все команды выполняй из корня SFMShop. Для работы скрипта секретов нужен Python с зависимостями проекта в `.venv`, а в `.env` должны быть заполнены `DB_PASSWORD` и `JWT_SECRET`.

## 1. Подготовь кластер, образ и секреты

В Docker Desktop открой **Settings → Kubernetes**, включи Kubernetes и выбери **kind**, **1 node**. Дождись состояния `Ready`. В окне **Kubernetes** выбери namespace `sfmshop`, когда он появится. [Инструкция Docker Desktop](https://docs.docker.com/desktop/use-desktop/kubernetes/)

```bash
kubectl config use-context docker-desktop
kubectl get nodes
kubectl create namespace sfmshop --dry-run=client -o yaml | kubectl apply -f -

docker build -t sfmshop:latest .
.venv/bin/python scripts/sync_k8s_secret.py -n sfmshop
```

Эта конфигурация использует локальный образ Docker Desktop. `Dockerfile` запускает Uvicorn на порту 8000, а манифесты producer и consumer задают собственные команды запуска.

Скрипт копирует из `.env` два значения в `db-credentials`. Ключ `db-password` читают API и воркеры, а `jwt_secret` нужен API. Для RabbitMQ создай отдельный Secret. Команда генерирует пароль и передаёт манифест через stdin. При следующем развёртывании используется существующий Secret с теми же данными.

```bash
if [ -z "$(kubectl -n sfmshop get secret rabbitmq-credentials --ignore-not-found -o name)" ]; then
  python3 - <<'PY' | kubectl -n sfmshop create -f -
import json
import secrets

password = secrets.token_hex(24)
print(json.dumps({
    "apiVersion": "v1",
    "kind": "Secret",
    "metadata": {"name": "rabbitmq-credentials"},
    "type": "Opaque",
    "stringData": {
        "username": "sfmshop",
        "password": password,
        "url": f"amqp://sfmshop:{password}@sfmshop-rabbitmq:5672/%2F",
    },
}))
PY
fi

kubectl -n sfmshop get secret db-credentials rabbitmq-credentials
```

## 2. Подними учебные PostgreSQL и Redis

В репозитории манифест API ожидает сервисы `sfmshop-postgres` и `sfmshop-redis`. Если они уже запущены в этом namespace и база мигрирована, переходи к следующему разделу. Команды ниже предназначены для пустого namespace. PostgreSQL использует временное хранилище Pod. При его замене учебные данные пропадут.

```bash
kubectl -n sfmshop create configmap sfmshop-db-init \
  --from-file=01-sfmshop.sql=src/scripts/db.sql \
  --dry-run=client -o yaml | kubectl -n sfmshop apply -f -

kubectl -n sfmshop apply -f - <<'YAML'
apiVersion: apps/v1
kind: Deployment
metadata:
  name: sfmshop-postgres
spec:
  selector:
    matchLabels: {app: sfmshop-postgres}
  template:
    metadata:
      labels: {app: sfmshop-postgres}
    spec:
      containers:
        - name: postgres
          image: postgres:16
          env:
            - {name: POSTGRES_DB, value: sfmshop}
            - {name: POSTGRES_USER, value: postgres}
            - name: POSTGRES_PASSWORD
              valueFrom:
                secretKeyRef: {name: db-credentials, key: db-password}
          readinessProbe:
            exec:
              command: [pg_isready, "-h", "127.0.0.1", "-U", postgres, "-d", sfmshop]
          volumeMounts:
            - {name: seed, mountPath: /docker-entrypoint-initdb.d, readOnly: true}
      volumes:
        - name: seed
          configMap: {name: sfmshop-db-init}
---
apiVersion: v1
kind: Service
metadata:
  name: sfmshop-postgres
spec:
  selector: {app: sfmshop-postgres}
  ports:
    - {port: 5432}
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: sfmshop-redis
spec:
  selector:
    matchLabels: {app: sfmshop-redis}
  template:
    metadata:
      labels: {app: sfmshop-redis}
    spec:
      containers:
        - name: redis
          image: redis:8.8-alpine
---
apiVersion: v1
kind: Service
metadata:
  name: sfmshop-redis
spec:
  selector: {app: sfmshop-redis}
  ports:
    - {port: 6379}
YAML

kubectl -n sfmshop rollout status deploy/sfmshop-postgres --timeout=120s
kubectl -n sfmshop rollout status deploy/sfmshop-redis --timeout=120s
```

Выполни миграции один раз после готовности PostgreSQL. Job генерирует отдельный случайный пароль для начальных учебных пользователей.

```bash
job=$(kubectl -n sfmshop create -f k8s/migrate.yaml -o name) &&
  kubectl -n sfmshop wait --for=condition=complete "$job" --timeout=120s
```

## 3. Запусти API, RabbitMQ и воркеры

```bash
kubectl -n sfmshop apply -f k8s/deployment.yaml -f k8s/service.yaml
kubectl -n sfmshop apply -f k8s/rabbitmq.yaml -f k8s/workers.yaml
kubectl -n sfmshop rollout status deploy/sfmshop-deployment --timeout=120s
kubectl -n sfmshop rollout status deploy/sfmshop-rabbitmq --timeout=120s
kubectl -n sfmshop get pods,svc,pvc
```

`deployment.yaml` описывает API, а `service.yaml` направляет запросы с порта 80 на Uvicorn на порту 8000. `rabbitmq.yaml` создаёт RabbitMQ с PVC и Mailpit. Оба используют headless Service. DNS-имя указывает прямо на Pod, что устранило сбои подключения к их ClusterIP в текущем локальном кластере. `workers.yaml` запускает producer и два consumer. Если MongoDB не подключена, воркеры выводят сообщения о работе в журнал процесса.

## 4. Подключи HPA

Для HPA нужен Metrics API. Если он уже отвечает, достаточно применить `hpa.yaml`. Для этого локального kind-кластера понадобилось отключить проверку сертификата kubelet на стороне Metrics Server, поскольку в сертификате не было IP SAN. Это настройка локального тестового кластера. [Metrics Server](https://github.com/kubernetes-sigs/metrics-server#configuration)

```bash
kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.9.2/components.yaml
kubectl -n kube-system patch deployment metrics-server --type=json \
  -p '[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
kubectl -n kube-system rollout status deploy/metrics-server --timeout=120s

kubectl -n sfmshop apply -f k8s/hpa.yaml
kubectl -n sfmshop top pods -l app=sfmshop
kubectl -n sfmshop get hpa -w
```

Команду с `patch` выполняй один раз при установке Metrics Server. Дай сборщику время получить первые метрики. У API запрос CPU `100m`, а HPA держит от 2 до 8 реплик с целью 70% CPU. В ходе проверки HPA поднял число реплик с 2 до 4, затем до 6. События масштабирования можно увидеть через `kubectl -n sfmshop describe hpa sfmshop-hpa`.

## 5. Проверь заказ через Service

В одном терминале оставь открытым доступ к Service.

```bash
kubectl -n sfmshop port-forward service/sfmshop-service 18001:80
```

В другом отправь запрос. Для базы с учебными данными подойдут пользователь №1 и товар №2, пока у товара достаточно остатка.

```bash
curl -fsS http://127.0.0.1:18001/openapi.json -o /dev/null

curl -i http://127.0.0.1:18001/orders \
  -H 'Content-Type: application/json' \
  -d '{"user_id":1,"product_id":2,"quantity":1}'
```

Ожидай `201 Created` и ID заказа. Подставь его вместо `4` в запросах ниже. После обработки у события будет `published_at`, а у заказа появятся три результата.

```bash
kubectl -n sfmshop exec -i deploy/sfmshop-postgres -- psql -U postgres -d sfmshop <<'SQL'
SELECT id, published_at
FROM outbox_events WHERE payload->>'order_id' = '4';

SELECT task, result
FROM order_task_results WHERE order_id = 4 ORDER BY task;
SQL

kubectl -n sfmshop exec deploy/sfmshop-rabbitmq -- rabbitmqctl -q list_queues name messages consumers
kubectl -n sfmshop exec deploy/sfmshop-rabbitmq -- rabbitmqctl -q list_consumers queue_name ack_required prefetch_count
```

Ожидаемые задачи — `send_email`, `update_stock` и `generate_report`. RabbitMQ должен показать две подписки на `order_processing` с `prefetch_count=1`. Для просмотра тестового письма открой отдельный port-forward и зайди в [Mailpit](http://127.0.0.1:18025).

```bash
kubectl -n sfmshop port-forward deployment/sfmshop-mailpit 18025:8025
```

## Как обновить приложение после правки кода

[GitHub Actions](../../.github/workflows/ci-cd.yml) запускает Ruff, mypy и pytest. Ошибки Ruff и mypy видны в CI, пока эти проверки настроены как информационные. Падение тестов останавливает CI. По умолчанию развёртывание выполняется вручную из корня проекта.

Собери новую версию образа и примени миграции по командам из раздела 2. Затем перезапусти API и воркеры, чтобы Pod взяли пересобранный локальный образ с тегом `sfmshop:latest`.

```bash
kubectl config use-context docker-desktop
docker build -t sfmshop:latest .

# После успешного завершения Job миграций
kubectl -n sfmshop rollout restart deployment/sfmshop-deployment deployment/sfmshop-producer deployment/sfmshop-consumer
for deployment in sfmshop-deployment sfmshop-producer sfmshop-consumer; do
  kubectl -n sfmshop rollout status "deployment/$deployment" --timeout=120s
done
```

Если ты менял сами YAML-манифесты, примени изменённые файлы командами из разделов 3–4. После обновления проверь API и обработку заказа по разделу 5.

## Как включить CD из GitHub Actions

Job `deploy` запускается после успешных тестов при push в `main`, когда переменная репозитория `DEPLOY_LOCAL` равна `true`. GitHub Actions собирает образ, запускает Job миграций, обновляет API и воркеры и проверяет HTTP через Service. Тот же сценарий можно выполнить вручную командой `bash scripts/deploy_local_k8s.sh`.

1. На своём Mac настрой self-hosted runner для доверенного репозитория и добавь ему метку `sfmshop-local`. Для этого workflow runner должен видеть Docker Desktop и контекст `docker-desktop` из своей учётной записи.
2. Выполни разделы 1–4 один раз, чтобы подготовить локальный кластер, зависимости и секреты.
3. В GitHub открой **Settings → Secrets and variables → Actions → Variables** и создай переменную `DEPLOY_LOCAL` со значением `true`. Следующий push в `main` запустит CD, если runner и кластер включены.

В [workflow](../../.github/workflows/ci-cd.yml) указаны условия запуска, а команды лежат в [deploy_local_k8s.sh](../../scripts/deploy_local_k8s.sh). HTML-отчёт тестов сохраняется в артефакте `coverage-html`.

## Где смотреть состояние и логи

```bash
kubectl -n sfmshop get pods -w
kubectl -n sfmshop get svc,hpa
kubectl -n sfmshop logs -l app=sfmshop-consumer --tail=30
kubectl -n sfmshop logs deploy/sfmshop-producer --tail=30
kubectl -n sfmshop get events --sort-by=.lastTimestamp
```

Если при создании кластера Docker Desktop показывает `EOF` на скачивании служебного образа, посмотри имя и тег в ошибке. В нашем случае отдельный `docker pull` для `envoyproxy/envoy:v1.36.7` и `kindest/node:v1.37.0` завершился успешно. После повторного запуска создания кластера узел стал `Ready`.
