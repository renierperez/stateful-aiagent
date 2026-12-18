#!/bin/bash

# deploy_adk.sh
# Builds and deploys cuba-news-adk-job on Cloud Run Jobs using Vertex AI + Gemini 4 Hydrogen.
# Required env vars: GMAIL_USER (and GOOGLE_CLOUD_PROJECT if not configured in gcloud)
# Optional env vars: BCC_EMAILS, GCLOUD_CONFIG, MODEL_NAME, EMBEDDING_MODEL_NAME,
#                    EMBEDDING_LOCATION, GOOGLE_CLOUD_LOCATION, REGION, AR_REPO, JOB_NAME

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

GCLOUD_FLAGS=(--quiet)
if [ -n "${GCLOUD_CONFIG:-}" ]; then
  GCLOUD_FLAGS+=(--configuration "$GCLOUD_CONFIG")
fi

PROJECT_ID="${GOOGLE_CLOUD_PROJECT:-}"
if [ -z "$PROJECT_ID" ]; then
  PROJECT_ID="$(gcloud config get-value project "${GCLOUD_FLAGS[@]}" 2>/dev/null || true)"
fi
if [ -z "$PROJECT_ID" ] || [ "$PROJECT_ID" = "(unset)" ]; then
  echo "❌ Error: GOOGLE_CLOUD_PROJECT is not set."
  exit 1
fi

GMAIL_USER="${GMAIL_USER:-}"
if [ -z "$GMAIL_USER" ]; then
  echo "❌ Error: GMAIL_USER is required (fail-closed; no hardcoded personal emails)."
  echo "Example: GMAIL_USER=sender@example.com BCC_EMAILS='reader@example.com' ./deploy_adk.sh"
  exit 1
fi

REGION="${REGION:-us-central1}"
AR_REPO="${AR_REPO:-cuba-news}"
JOB_NAME="${JOB_NAME:-cuba-news-adk-job}"
MODEL_NAME="${MODEL_NAME:-gemini-4-hydrogen}"
EMBEDDING_MODEL_NAME="${EMBEDDING_MODEL_NAME:-gemini-embedding-001}"
EMBEDDING_LOCATION="${EMBEDDING_LOCATION:-$REGION}"
GOOGLE_CLOUD_LOCATION="${GOOGLE_CLOUD_LOCATION:-global}"
BCC_EMAILS="${BCC_EMAILS:-}"

# Validate no env value contains our gcloud delimiter '|'
for val in "$PROJECT_ID" "$MODEL_NAME" "$EMBEDDING_MODEL_NAME" "$EMBEDDING_LOCATION" "$GOOGLE_CLOUD_LOCATION" "$GMAIL_USER" "$BCC_EMAILS"; do
  if [[ "$val" == *"|"* ]]; then
    echo "❌ Error: Environment variable value cannot contain '|'."
    exit 1
  fi
done

GIT_SHA="$(git -C "$SCRIPT_DIR" rev-parse --short HEAD 2>/dev/null || date +%Y%m%d%H%M%S)"
IMAGE_BASE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${AR_REPO}/adk-agent"
IMAGE_LATEST="${IMAGE_BASE}:latest"
IMAGE_TAGGED="${IMAGE_BASE}:${GIT_SHA}"

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

cat <<EOF > "${TMP_DIR}/cloudbuild.yaml"
steps:
- name: 'gcr.io/cloud-builders/docker'
  args: ['build', '-t', '${IMAGE_LATEST}', '-t', '${IMAGE_TAGGED}', '-f', 'Dockerfile.adk', '.']
images:
- '${IMAGE_LATEST}'
- '${IMAGE_TAGGED}'
EOF

echo "📦 Building and pushing Docker image: ${IMAGE_TAGGED} (also tagging :latest)"
gcloud builds submit \
  --config "${TMP_DIR}/cloudbuild.yaml" \
  --project "$PROJECT_ID" \
  "${GCLOUD_FLAGS[@]}" \
  "$SCRIPT_DIR"

ENV_VARS="^|^NON_INTERACTIVE=true|GOOGLE_GENAI_USE_VERTEXAI=TRUE|GOOGLE_CLOUD_PROJECT=${PROJECT_ID}|GOOGLE_CLOUD_LOCATION=${GOOGLE_CLOUD_LOCATION}|MODEL_NAME=${MODEL_NAME}|EMBEDDING_MODEL_NAME=${EMBEDDING_MODEL_NAME}|EMBEDDING_LOCATION=${EMBEDDING_LOCATION}|GMAIL_USER=${GMAIL_USER}|BCC_EMAILS=${BCC_EMAILS}"
SECRETS="GMAIL_PASSWORD=GMAIL_PASSWORD:latest,CUBA_NEWS_SERPAPI_KEY=CUBA_NEWS_SERPAPI_KEY:latest"

echo "☁️ Updating/Creating Cloud Run Job: ${JOB_NAME} (${MODEL_NAME} @ ${GOOGLE_CLOUD_LOCATION}, image: ${IMAGE_TAGGED})"
if gcloud run jobs describe "$JOB_NAME" --region "$REGION" --project "$PROJECT_ID" "${GCLOUD_FLAGS[@]}" > /dev/null 2>&1; then
  gcloud run jobs update "$JOB_NAME" \
    --image "$IMAGE_TAGGED" \
    --region "$REGION" \
    --project "$PROJECT_ID" \
    --set-env-vars="$ENV_VARS" \
    --set-secrets="$SECRETS" \
    --memory 1Gi \
    --cpu 1 \
    --max-retries 0 \
    --task-timeout 600s \
    "${GCLOUD_FLAGS[@]}"
else
  gcloud run jobs create "$JOB_NAME" \
    --image "$IMAGE_TAGGED" \
    --region "$REGION" \
    --project "$PROJECT_ID" \
    --set-env-vars="$ENV_VARS" \
    --set-secrets="$SECRETS" \
    --memory 1Gi \
    --cpu 1 \
    --max-retries 0 \
    --task-timeout 600s \
    "${GCLOUD_FLAGS[@]}"
fi

echo "✅ Cloud Run Job ${JOB_NAME} deployed successfully."
