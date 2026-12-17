# Stateful AI Agent for News on Google Cloud Platform

This project implements a stateful autonomous agent that finds, summarizes, and delivers daily Cuba news. It uses a **Brain-Memory-Action** architecture on Google Cloud Platform powered by the **Google Agent Development Kit (ADK)** and **Vertex AI**.

```mermaid
flowchart LR
    Scheduler["Cloud Scheduler (Daily 08:00 America/Santiago)"] --> Job["Cloud Run Job: cuba-news-adk-job (Python 3.12, 1Gi, maxRetries=0)"]
    Job --> ADK["ADK LlmAgent (Vertex AI ADC: gemini-4-hydrogen @ global)"]
    ADK --> Grounding["Grounding with Google Search (+ DuckDuckGo fallback)"]
    ADK --> Scraper["SSRF-Safe Scraper (DNS-pinned, 2 MiB cap)"]
    ADK --> Trends["SerpApi Google Trends (CUBA_NEWS_SERPAPI_KEY)"]
    ADK --> Mailer["Gmail SMTP SSL:465 (AUTH PLAIN, Fail-Closed Override)"]
    ADK --> Firestore["Firestore: news_agent_memory + 768d gemini-embedding-001"]
    Secrets["Secret Manager (GMAIL_PASSWORD, CUBA_NEWS_SERPAPI_KEY)"] -.-> Job
```

## Architecture

- **Brain:** Vertex AI (**`gemini-4-hydrogen`** on `global`, configurable via `MODEL_NAME` and `GOOGLE_CLOUD_LOCATION`) with **Grounding with Google Search** via `google-adk` and `google-genai`.
- **Memory:** Cloud Firestore (Native Mode) storing daily summaries in `news_agent_memory` and **768-dimension topic embeddings** (`gemini-embedding-001`, `output_dimensionality=768`, configurable via `EMBEDDING_MODEL_NAME`) in `news_agent_memory_topics`. The ADK agent deduplicates against recent summary history (`get_past_summaries`) and writes atomic summary+embedding batches (`save_summary`); the legacy `main.py` pipeline also runs KNN cosine vector search (`find_similar_topics`).
- **Trends:** SerpApi Google Trends (`CUBA_NEWS_SERPAPI_KEY`).
- **Action:** Cloud Run Jobs (`1Gi` RAM, `--max-retries 0`, `600s` timeout, non-zero exit on delivery/persistence failure) triggered daily by Cloud Scheduler (`0 8 * * *`, `America/Santiago`).
- **Security:** Secret Manager for `GMAIL_PASSWORD` and `CUBA_NEWS_SERPAPI_KEY`, Vertex AI ADC via the Cloud Run Service Account (no static `GOOGLE_API_KEY` required), DNS-pinned SSRF-safe scraping, LLM-isolated recipient configuration, and fail-closed `TEST_RECIPIENT_OVERRIDE`.

## Deployment Guide

### Prerequisites

1. Google Cloud Project with billing enabled and `gcloud` CLI authenticated.
2. Enable APIs:
   ```bash
   gcloud services enable \
     run.googleapis.com \
     cloudbuild.googleapis.com \
     artifactregistry.googleapis.com \
     firestore.googleapis.com \
     aiplatform.googleapis.com \
     secretmanager.googleapis.com \
     cloudscheduler.googleapis.com
   ```
3. Create the Artifact Registry repository (if not already present):
   ```bash
   gcloud artifacts repositories create cuba-news \
     --repository-format=docker \
     --location=us-central1
   ```
4. Grant the Cloud Run runtime Service Account (`<PROJECT_NUMBER>-compute@developer.gserviceaccount.com`):
   - `roles/aiplatform.user`
   - `roles/datastore.user`
   - `roles/secretmanager.secretAccessor`
   - `roles/run.invoker` (for Cloud Scheduler)

### 1. Setup Firestore Vector Index (768 dimensions)

```bash
gcloud firestore indexes composite create \
  --collection-group=news_agent_memory_topics \
  --query-scope=COLLECTION \
  --field-config=vector-config='{"dimension":"768","flat": "{}"}',field-path=embedding
```

### 2. Setup Secrets

```bash
printf '%s' "YOUR_GMAIL_APP_PASSWORD" | gcloud secrets create GMAIL_PASSWORD --data-file=-
printf '%s' "YOUR_SERPAPI_KEY" | gcloud secrets create CUBA_NEWS_SERPAPI_KEY --data-file=-
```

### 3. Build and Deploy ADK Agent

```bash
chmod +x deploy_adk.sh
GOOGLE_CLOUD_PROJECT=<PROJECT_ID> \
  GMAIL_USER="sender@example.com" \
  BCC_EMAILS="reader1@example.com;reader2@example.com" \
  ./deploy_adk.sh
```

`deploy_adk.sh` builds `Dockerfile.adk` (`python:3.12-slim`, non-root user) with Cloud Build, pushes `:latest` and immutable `:<git-sha>`, and deploys `:<git-sha>` to `cuba-news-adk-job` with Vertex AI (`GOOGLE_GENAI_USE_VERTEXAI=TRUE`, `MODEL_NAME=gemini-4-hydrogen`, `EMBEDDING_MODEL_NAME=gemini-embedding-001`, `GOOGLE_CLOUD_LOCATION=global`, `1Gi` RAM, `--max-retries 0`).

### 4. Schedule Execution

```bash
gcloud scheduler jobs create http cuba-news-adk-scheduler \
  --location=us-central1 \
  --schedule="0 8 * * *" \
  --time-zone="America/Santiago" \
  --uri="https://us-central1-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/<PROJECT_ID>/jobs/cuba-news-adk-job:run" \
  --http-method=POST \
  --oauth-service-account-email="<PROJECT_NUMBER>-compute@developer.gserviceaccount.com"
```

## Testing & Verification

### Safe Live Dry-Run (Single Test Recipient, No Firestore Mutation)

```bash
gcloud run jobs execute cuba-news-adk-job \
  --region=us-central1 \
  --project=<PROJECT_ID> \
  --update-env-vars="^|^TEST_RECIPIENT_OVERRIDE=you@example.com|SKIP_MEMORY_WRITE=true" \
  --wait
```

### Unit Tests

```bash
python3 -m unittest discover -s tests -v
```
