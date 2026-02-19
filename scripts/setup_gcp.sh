#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════════
#  PDF Toolkit Pro — GCP Setup Script
#  Run once to provision all required GCP resources.
#
#  Prerequisites:
#    - gcloud CLI installed and authenticated (gcloud auth login)
#    - PROJECT_ID and REGION set below
# ═══════════════════════════════════════════════════════════════════
set -euo pipefail

# ── Configuration ─────────────────────────────────────────────────
PROJECT_ID="${1:-}"
REGION="europe-west1"
SERVICE_ACCOUNT="pdf-toolkit-sa"
KMS_KEY_RING="pdf-toolkit"
KMS_KEY_NAME="oauth-tokens"
DOCAI_LOCATION="eu"

if [[ -z "$PROJECT_ID" ]]; then
  echo "Usage: $0 <gcp-project-id>"
  exit 1
fi

echo "======================================================"
echo " PDF Toolkit Pro — GCP Setup"
echo " Project  : $PROJECT_ID"
echo " Region   : $REGION"
echo "======================================================"

gcloud config set project "$PROJECT_ID"

# ── Enable APIs ───────────────────────────────────────────────────
echo ""
echo "[1/7] Enabling required APIs..."
gcloud services enable \
  run.googleapis.com \
  firestore.googleapis.com \
  cloudkms.googleapis.com \
  documentai.googleapis.com \
  gmail.googleapis.com \
  cloudresourcemanager.googleapis.com \
  iam.googleapis.com \
  --project="$PROJECT_ID"

echo "  ✓ APIs enabled"

# ── Service Account ───────────────────────────────────────────────
echo ""
echo "[2/7] Creating service account..."
SA_EMAIL="${SERVICE_ACCOUNT}@${PROJECT_ID}.iam.gserviceaccount.com"

if ! gcloud iam service-accounts describe "$SA_EMAIL" --project="$PROJECT_ID" &>/dev/null; then
  gcloud iam service-accounts create "$SERVICE_ACCOUNT" \
    --display-name="PDF Toolkit Pro" \
    --project="$PROJECT_ID"
  echo "  ✓ Service account created: $SA_EMAIL"
else
  echo "  ✓ Service account already exists: $SA_EMAIL"
fi

# Grant required roles
for ROLE in \
  "roles/datastore.user" \
  "roles/cloudkms.cryptoKeyEncrypterDecrypter" \
  "roles/documentai.apiUser"; do
  gcloud projects add-iam-policy-binding "$PROJECT_ID" \
    --member="serviceAccount:${SA_EMAIL}" \
    --role="$ROLE" \
    --condition=None \
    --quiet
done
echo "  ✓ IAM roles granted"

# ── Firestore ─────────────────────────────────────────────────────
echo ""
echo "[3/7] Configuring Firestore..."
# Create Firestore in native mode (one-time, idempotent via || true)
gcloud firestore databases create \
  --location="$REGION" \
  --project="$PROJECT_ID" \
  --type=firestore-native \
  2>/dev/null || echo "  ✓ Firestore already configured"
echo "  ✓ Firestore ready"

# ── Cloud KMS ─────────────────────────────────────────────────────
echo ""
echo "[4/7] Setting up Cloud KMS key ring and key..."

if ! gcloud kms keyrings describe "$KMS_KEY_RING" --location="$REGION" --project="$PROJECT_ID" &>/dev/null; then
  gcloud kms keyrings create "$KMS_KEY_RING" \
    --location="$REGION" \
    --project="$PROJECT_ID"
  echo "  ✓ Key ring created: $KMS_KEY_RING"
else
  echo "  ✓ Key ring already exists: $KMS_KEY_RING"
fi

if ! gcloud kms keys describe "$KMS_KEY_NAME" --keyring="$KMS_KEY_RING" --location="$REGION" --project="$PROJECT_ID" &>/dev/null; then
  gcloud kms keys create "$KMS_KEY_NAME" \
    --keyring="$KMS_KEY_RING" \
    --location="$REGION" \
    --purpose=encryption \
    --project="$PROJECT_ID"
  echo "  ✓ KMS key created: $KMS_KEY_NAME"
else
  echo "  ✓ KMS key already exists: $KMS_KEY_NAME"
fi

# ── Document AI OCR Processor ─────────────────────────────────────
echo ""
echo "[5/7] Document AI OCR Processor..."
echo "  ⚠  Manual step required:"
echo "     1. Go to: https://console.cloud.google.com/ai/document-ai/processors"
echo "     2. Click 'Create Processor'"
echo "     3. Select 'Document OCR'"
echo "     4. Set region to 'eu' (Europe)"
echo "     5. Copy the Processor ID and set DOCAI_PROCESSOR_ID in your .env"

# ── OAuth 2.0 Credentials ─────────────────────────────────────────
echo ""
echo "[6/7] OAuth 2.0 Credentials..."
echo "  ⚠  Manual step required:"
echo "     1. Go to: https://console.cloud.google.com/apis/credentials"
echo "     2. Click 'Create Credentials' → 'OAuth client ID'"
echo "     3. Application type: Web application"
echo "     4. Name: PDF Toolkit Pro"
echo "     5. Authorised redirect URI: https://<your-cloud-run-url>/auth/google/callback"
echo "     6. For local dev, also add: http://localhost:8080/auth/google/callback"
echo "     7. Copy Client ID and Client Secret to your .env"
echo ""
echo "  ⚠  Also configure OAuth Consent Screen:"
echo "     - User Type: Internal (restricts to your Google Workspace domain)"
echo "     - Scopes: openid, email, profile, gmail.send"

# ── Cloud Run Deployment ──────────────────────────────────────────
echo ""
echo "[7/7] Cloud Run Deployment Info..."
echo "  To build and deploy:"
echo ""
echo "  gcloud builds submit --tag eu.gcr.io/${PROJECT_ID}/pdf-toolkit --region=$REGION"
echo ""
echo "  gcloud run deploy pdf-toolkit \\"
echo "    --image eu.gcr.io/${PROJECT_ID}/pdf-toolkit \\"
echo "    --platform managed \\"
echo "    --region $REGION \\"
echo "    --service-account ${SA_EMAIL} \\"
echo "    --set-env-vars GCP_PROJECT_ID=${PROJECT_ID} \\"
echo "    --set-env-vars GCP_REGION=${REGION} \\"
echo "    --set-env-vars ALLOWED_DOMAINS=camper.com \\"
echo "    --set-env-vars KMS_KEY_RING=${KMS_KEY_RING} \\"
echo "    --set-env-vars KMS_KEY_NAME=${KMS_KEY_NAME} \\"
echo "    --set-env-vars DOCAI_LOCATION=${DOCAI_LOCATION} \\"
echo "    --set-secrets GOOGLE_CLIENT_ID=google-client-id:latest \\"
echo "    --set-secrets GOOGLE_CLIENT_SECRET=google-client-secret:latest \\"
echo "    --set-secrets SESSION_SECRET=session-secret:latest \\"
echo "    --set-secrets DOCAI_PROCESSOR_ID=docai-processor-id:latest \\"
echo "    --no-allow-unauthenticated \\"
echo "    --min-instances 0 \\"
echo "    --max-instances 5 \\"
echo "    --memory 512Mi \\"
echo "    --cpu 1"
echo ""
echo "  Note: Store secrets in Secret Manager first:"
echo "  echo -n 'value' | gcloud secrets create secret-name --data-file=- --project=$PROJECT_ID"
echo ""
echo "======================================================"
echo " Setup complete! Check the manual steps above."
echo "======================================================"
