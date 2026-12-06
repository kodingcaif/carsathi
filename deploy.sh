#!/usr/bin/env bash
# Deploy ShowroomSaathi to Cloud Run. Usage: GEMINI_API_KEY=... ./deploy.sh [project-id] [region]
set -euo pipefail
PROJECT=${1:-$(gcloud config get-value project)}
REGION=${2:-asia-south1}
: "${GEMINI_API_KEY:?set GEMINI_API_KEY}"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com --project "$PROJECT"
gcloud run deploy showroomsaathi --source . --project "$PROJECT" --region "$REGION" \
  --allow-unauthenticated --timeout 3600 --session-affinity --min-instances 0 --max-instances 3 \
  --set-env-vars "GEMINI_API_KEY=${GEMINI_API_KEY},LIVE_MODEL=${LIVE_MODEL:-gemini-3.8-live},USE_FIRESTORE=${USE_FIRESTORE:-0}"
