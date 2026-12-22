#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
commit="${GITHUB_SHA:-$(git rev-parse HEAD)}"
image="sfmshop:$commit"

k() {
  kubectl --context docker-desktop -n sfmshop "$@"
}

k rollout status deployment/sfmshop-postgres --timeout=120s
docker --context desktop-linux build -t "$image" .
job=$(sed "s|image: sfmshop:latest|image: $image|" k8s/migrate.yaml | k create -f - -o name)
if ! k wait --for=condition=complete "$job" --timeout=120s; then
  k logs "$job" --tail=80 || true
  exit 1
fi

k apply -f k8s/service.yaml -f k8s/rabbitmq.yaml
for manifest in k8s/deployment.yaml k8s/workers.yaml; do
  sed "s|image: sfmshop:latest|image: $image|" "$manifest" | k apply -f -
done
k apply -f k8s/hpa.yaml

for app in sfmshop-deployment sfmshop-producer sfmshop-consumer; do
  k rollout status "deployment/$app" --timeout=120s
done
forward_log=$(mktemp)
kubectl --context docker-desktop -n sfmshop port-forward service/sfmshop-service :80 > "$forward_log" 2>&1 &
forward_pid=$!
trap 'kill "$forward_pid" 2>/dev/null || true; rm -f "$forward_log"' EXIT

for i in {1..15}; do
  port=$(awk '/^Forwarding from 127[.]0[.]0[.]1:/ {split($3, parts, ":"); print parts[2]; exit}' "$forward_log")
  if [ -n "$port" ] && curl -fsS --noproxy localhost,127.0.0.1 --max-time 3 -o /dev/null "http://127.0.0.1:$port/openapi.json"; then
    echo "SFMShop Service: HTTP 200"
    exit 0
  fi
  sleep 1
done
cat "$forward_log"
exit 1
