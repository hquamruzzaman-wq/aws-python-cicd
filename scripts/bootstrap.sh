#!/usr/bin/env bash
# Run once, from repository root, using an authorized short-lived AWS session.
set -Eeuo pipefail
: "${AWS_DEFAULT_REGION:?Set region}" "${PYTHON_BASE:?Set reviewed base digest}"
PROJECT="${PROJECT:-python-api}"
[[ "$PROJECT" =~ ^[a-z][a-z0-9-]{2,20}$ ]] || { echo 'Invalid project name'; exit 1; }
[[ -z "$(git status --porcelain)" ]] || { echo 'Commit changes before bootstrap'; exit 1; }
python infra/generate.py
python scripts/validate_templates.py
aws cloudformation deploy --stack-name "$PROJECT-foundation" --template-file infra/foundation.json \
  --parameter-overrides "RepositoryName=$PROJECT-images" --no-fail-on-empty-changeset
export ECR_NAME="$PROJECT-images"
ECR_URI=$(aws cloudformation describe-stacks --stack-name "$PROJECT-foundation" --query 'Stacks[0].Outputs[?OutputKey==`RepositoryUri`].OutputValue | [0]' --output text)
export ECR_URI REVISION="$(git rev-parse HEAD)"
python -m pip install --only-binary=:all: --require-hashes -r requirements.lock
python -m pip install pip-audit==2.9.0
bash scripts/release.sh
# This records a scanned digest for the initial services. It does not create ECS.
cp release.json config/bootstrap.json
printf 'Initial image recorded in config/bootstrap.json\n'
