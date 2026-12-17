# GCP Architect Guide: ADK News Agent Deployment

This guide details the deployment, security guardrails, and operations of the ADK-based Cuba News Agent (`cuba-news-adk-job`) on Google Cloud.

## Architecture Overview

- **Brain:** Vertex AI (**`gemini-4-hydrogen`** on `global`, configurable via `MODEL_NAME` and `GOOGLE_CLOUD_LOCATION`) with **Grounding with Google Search** via `google-adk` + `google-genai`.
- **Memory:** Cloud Firestore (Native Mode) persisting daily summaries (`news_agent_memory`) and atomic 768-dimension topic vectors (`news_agent_memory_topics` via `gemini-embedding-001`, `output_dimensionality=768`). The ADK agent deduplicates via compact recent summary history (`get_past_summaries`), while legacy `main.py` also runs cosine KNN vector search (`find_similar_topics`).
- **Trends:** SerpApi Google Trends (`CUBA_NEWS_SERPAPI_KEY`).
- **Action:** Cloud Run Jobs (`1Gi` RAM, `1` vCPU, `--max-retries 0`, `600s` task timeout) triggered daily by Cloud Scheduler (`0 8 * * *`, `America/Santiago`).
- **Delivery:** Gmail SMTP over SSL (`smtp.gmail.com:465`) with single-shot `AUTH PLAIN`, strict recipient isolation from LLM tool inputs, per-run idempotency, and fail-closed `TEST_RECIPIENT_OVERRIDE`.

## Deployment Steps

### 1. Prerequisites & API Enablement

```bash
gcloud services enable \
  run.googleapis.com \
  cloudbuild.googleapis.com \
  artifactregistry.googleapis.com \
  firestore.googleapis.com \
  aiplatform.googleapis.com \
  secretmanager.googleapis.com \
  cloudscheduler.googleapis.com

gcloud artifacts repositories create cuba-news \
  --repository-format=docker \
  --location=us-central1
```

### 2. Service Account IAM Roles

Ensure `<PROJECT_NUMBER>-compute@developer.gserviceaccount.com` (or your dedicated runtime SA) has:
- `roles/aiplatform.user` (Vertex AI Gemini & Embeddings)
- `roles/datastore.user` (Firestore read/write)
- `roles/secretmanager.secretAccessor` (`GMAIL_PASSWORD`, `CUBA_NEWS_SERPAPI_KEY`)
- `roles/run.invoker` (Cloud Scheduler execution trigger)

### 3. Firestore Setup

```bash
gcloud firestore indexes composite create \
  --collection-group=news_agent_memory_topics \
  --query-scope=COLLECTION \
  --field-config=vector-config='{"dimension":"768","flat": "{}"}',field-path=embedding
```

### 4. Secret Management

```bash
printf '%s' "YOUR_GMAIL_APP_PASSWORD" | gcloud secrets create GMAIL_PASSWORD --data-file=-
printf '%s' "YOUR_SERPAPI_KEY" | gcloud secrets create CUBA_NEWS_SERPAPI_KEY --data-file=-
```

No static `GOOGLE_API_KEY` secret is required in Vertex AI mode; the Cloud Run Job authenticates natively via ADC (`GOOGLE_GENAI_USE_VERTEXAI=TRUE`).

### 5. Build & Deploy

```bash
chmod +x deploy_adk.sh
GOOGLE_CLOUD_PROJECT=<PROJECT_ID> \
  GMAIL_USER="sender@example.com" \
  BCC_EMAILS="reader1@example.com;reader2@example.com" \
  ./deploy_adk.sh
```

### 6. Safe E2E Verification

```bash
gcloud run jobs execute cuba-news-adk-job \
  --region=us-central1 \
  --project=<PROJECT_ID> \
  --update-env-vars="^|^TEST_RECIPIENT_OVERRIDE=you@example.com|SKIP_MEMORY_WRITE=true" \
  --wait
```

## Monitoring & Maintenance

- **Failure Visibility:** `adk_news_agent/main.py` exits with code `1` if `send_email` does not succeed (or if Firestore persistence fails when `SKIP_MEMORY_WRITE` is inactive). Combined with `--max-retries 0`, failed runs surface cleanly without causing duplicate email sends.
- **Model Updates:** Change `MODEL_NAME` or `EMBEDDING_MODEL_NAME` via `gcloud run jobs update --update-env-vars` without rebuilding the image.
- **Vector Space Hygiene:** Historical documents written by legacy `text-embedding-004` are in a different vector space than `gemini-embedding-001`; to clear old `news_agent_memory_topics` vectors explicitly, run `GOOGLE_CLOUD_PROJECT=<PROJECT_ID> python3 adk_news_agent/reset_memory.py --yes`.
