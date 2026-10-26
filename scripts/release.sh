#!/usr/bin/env bash
set -Eeuo pipefail
: "${ECR_URI:?}" "${ECR_NAME:?}" "${PYTHON_BASE:?}" "${AWS_DEFAULT_REGION:?}"
REVISION="${CODEBUILD_RESOLVED_SOURCE_VERSION:-${REVISION:-}}"
[[ "$REVISION" =~ ^[0-9a-f]{40}$ ]] || { echo 'Expected full Git commit SHA' >&2; exit 1; }
[[ "$PYTHON_BASE" =~ @sha256:[0-9a-f]{64}$ ]] || { echo 'Base image must use a digest' >&2; exit 1; }
python -m unittest discover -s tests -v
python scripts/validate_templates.py
python -m pip_audit -r requirements.lock --disable-pip --no-deps
REGISTRY="${ECR_URI%%/*}"
aws ecr get-login-password --region "$AWS_DEFAULT_REGION" | docker login --username AWS --password-stdin "$REGISTRY"
TAG="${REVISION}-$(python -c 'import uuid; print(uuid.uuid4().hex[:12])')"
IMAGE="$ECR_URI:$TAG"
docker buildx build \
  --platform linux/amd64 \
  --provenance=false \
  --sbom=false \
  --load \
  --build-arg "PYTHON_BASE=$PYTHON_BASE" \
  --build-arg "APP_REVISION=$REVISION" \
  -t "$IMAGE" .
# Run the actual container as non-root with the production read-only configuration.
CID=$(docker run -d --read-only --tmpfs /tmp:rw,noexec,nosuid,size=64m --cap-drop ALL --security-opt no-new-privileges -p 127.0.0.1:18080:8080 "$IMAGE")
trap 'docker rm -f "$CID" >/dev/null 2>&1 || true' EXIT
python scripts/container_check.py
# Audit Python packages from the built image, so injected extras cannot evade the lock audit.
docker run --rm "$IMAGE" pip freeze > reports-runtime.txt
python -m pip_audit -r reports-runtime.txt --disable-pip --no-deps
# Capture a package inventory. This is not an SPDX or CycloneDX SBOM.
docker run --rm "$IMAGE" pip list --format=json > package-inventory.json
docker push "$IMAGE"
DIGEST=$(aws ecr describe-images --repository-name "$ECR_NAME" --image-ids "imageTag=$TAG" --query 'imageDetails[0].imageDigest' --output text)
python scripts/scan_gate.py --repository "$ECR_NAME" --digest "$DIGEST"
export REVISION DIGEST IMAGE_URI="$ECR_URI@$DIGEST"
python - <<'INNER'
import json, os
from pathlib import Path
Path('imagedefinitions.json').write_text(json.dumps([{'name':'api','imageUri':os.environ['IMAGE_URI']}]))
Path('release.json').write_text(json.dumps({k:os.environ[k] for k in ('REVISION','DIGEST','IMAGE_URI')}, indent=2))
INNER
