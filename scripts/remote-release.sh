#!/usr/bin/env bash
# El runner transmite este script a AWS-RunShellScript. SSM lo ejecuta como root.
set -euo pipefail
umask 077
stage=$1
prefix=$2
commit=$3
manifest_sha=$4
exec 9>/run/lock/billetera-usd-release.lock
flock -n 9 || { echo 'Hay otra operación sobre la instancia'; exit 1; }
work=$(mktemp -d /var/tmp/billetera-ci.XXXXXXXX)
cd "$work"
cleanup() {
  rm -f -- SHA256SUMS release.tar.gz backend-image.tar frontend-image.tar trivy policy.json backend.json frontend.json
  cd /
  rmdir -- "$work"
}
trap cleanup EXIT
for file in SHA256SUMS release.tar.gz backend-image.tar frontend-image.tar trivy; do
  aws s3 cp "$prefix/$file" "$file" --only-show-errors
done
printf '%s  SHA256SUMS\n' "$manifest_sha" | sha256sum -c -
sha256sum -c SHA256SUMS

case "$stage" in
  scan)
    # Amazon Linux usa tmpfs para /tmp; el catálogo de Trivy necesita espacio en EBS.
    export TMPDIR=/var/tmp
    export TRIVY_CACHE_DIR=/var/cache/billetera-trivy
    install -d -m 0700 "$TRIVY_CACHE_DIR"
    chmod 700 trivy
    tar -xzOf release.tar.gz security/policy.json > policy.json
    result=0
    for image in backend frontend; do
      digest=$(sha256sum "$image-image.tar" | cut -d' ' -f1)
      # Una detección conserva el informe y permite evaluar también la otra imagen.
      tar -xzOf release.tar.gz security/scan-image.py | python3 - "$image" "$commit" "$digest" "$image.json" || result=1
      aws s3 cp "$image.json" "$prefix/evidence/$image.json" --only-show-errors
    done
    exit "$result"
    ;;
  deploy)
    # Cada intento vuelve a vincular la aprobación a los bytes que se van a importar.
    for image in backend frontend; do
      aws s3 cp "$prefix/evidence/$image.json" "$image.json" --only-show-errors
      digest=$(sha256sum "$image-image.tar" | cut -d' ' -f1)
      python3 - "$image" "$commit" "$digest" <<'PY'
import json, sys
image, commit, digest = sys.argv[1:]
with open(image + ".json", encoding="utf-8") as src:
    report = json.load(src)
if (report["estado"], report["imagen"], report["commit"], report["sha256_tar"]) != (
        "APROBADO", "billetera-usd-" + image + ":" + commit, commit, digest):
    sys.exit("Evidencia no aprobada o no corresponde a esta imagen")
PY
    done
    dir="/home/ec2-user/releases/billetera-$commit-${prefix##*/}"
    mkdir -p "$dir"
    tar -xzf release.tar.gz -C "$dir"
    k3s ctr images import backend-image.tar
    k3s ctr images import frontend-image.tar
    KUBECONFIG=/etc/rancher/k3s/k3s.yaml SKIP_IMAGE_BUILD=true IMAGE_TAG="$commit" DEPLOY_COMMIT="$commit" \
      RELEASE_DIGEST="$manifest_sha" bash "$dir/scripts/deploy.sh"
    printf '%s\n' "$commit" > "$dir/DEPLOYED_COMMIT"
    ln -sfn "$dir" /home/ec2-user/billetera-current
    ;;
  *) exit 2 ;;
esac
