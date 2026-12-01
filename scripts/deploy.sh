#!/usr/bin/env bash
set -euo pipefail

echo "=================================================="
echo "🚀 INICIANDO DESPLIEGUE DE BILLETERA DIGITAL USD EN KUBERNETES (K3S)"
echo "=================================================="

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

IMAGE_TAG="${IMAGE_TAG:-latest}"
DEPLOY_COMMIT="${DEPLOY_COMMIT:-$IMAGE_TAG}"

echo "📁 1. Usando el código fuente sincronizado en $PROJECT_DIR"

if [[ "${SKIP_IMAGE_BUILD:-false}" == "true" ]]; then
  echo "📦 2-3. Usando imágenes previamente importadas en k3s con etiqueta $IMAGE_TAG..."
else
  echo "🐳 2. Construyendo imágenes Docker..."
  docker build --platform linux/amd64 -t "billetera-usd-backend:$IMAGE_TAG" -f backend/Dockerfile .
  docker build --platform linux/amd64 -t "billetera-usd-frontend:$IMAGE_TAG" ./frontend

  echo "📦 3. Importando imágenes a containerd de k3s..."
  docker save "billetera-usd-backend:$IMAGE_TAG" | sudo k3s ctr images import -
  docker save "billetera-usd-frontend:$IMAGE_TAG" | sudo k3s ctr images import -
fi

echo "☸️  4. Aplicando manifiestos con las imágenes del release $IMAGE_TAG..."
[[ "$IMAGE_TAG" =~ ^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}$ ]] || { echo 'Etiqueta inválida' >&2; exit 1; }
overlay=$(mktemp -d "$PROJECT_DIR/.release-kustomize.XXXXXXXX")
trap 'rm -f -- "$overlay/kustomization.yaml"; rmdir -- "$overlay"' EXIT
cat > "$overlay/kustomization.yaml" <<EOF
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
resources: [../k8s]
images:
  - name: billetera-usd-backend
    newTag: "$IMAGE_TAG"
  - name: billetera-usd-frontend
    newTag: "$IMAGE_TAG"
EOF
if [[ -n "${RELEASE_DIGEST:-}" ]]; then
  [[ "$RELEASE_DIGEST" =~ ^[a-f0-9]{64}$ ]] || { echo 'Huella de release inválida' >&2; exit 1; }
  cat >> "$overlay/kustomization.yaml" <<EOF
patches:
  - target:
      kind: Deployment
      name: ms-depositos-usd|mcp-sandbox|web
    patch: |-
      apiVersion: apps/v1
      kind: Deployment
      metadata:
        name: release
      spec:
        template:
          metadata:
            annotations:
              deployment.billetera-usd/release: "$RELEASE_DIGEST"
EOF
fi
kubectl apply -k "$overlay"
kubectl annotate deployment/ms-depositos-usd deployment.billetera-usd/commit="$DEPLOY_COMMIT" --overwrite
kubectl annotate deployment/mcp-sandbox deployment.billetera-usd/commit="$DEPLOY_COMMIT" --overwrite
kubectl annotate deployment/web deployment.billetera-usd/commit="$DEPLOY_COMMIT" --overwrite

echo "⏳ 6. Verificando estado de los despliegues..."
kubectl rollout status deployment/ms-depositos-usd --timeout=120s
kubectl rollout status deployment/mcp-sandbox --timeout=120s
kubectl rollout status deployment/web --timeout=120s

echo "✅ 7. Recursos activos en Kubernetes:"
kubectl get pods,svc,pvc,ingress

echo "=================================================="
echo "✨ DESPLIEGUE COMPLETADO CON ÉXITO"
echo "=================================================="
