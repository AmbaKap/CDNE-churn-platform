#!/usr/bin/env bash
# Create YOUR OWN Google Cloud resources for this project, then write the
# connection settings to Docker/.env:
#   * a Cloud SQL for MySQL 8.0 instance and a database user
#   * a Cloud Storage bucket for the raw (ingested) files
#
# Runs inside the gcloud container, so only Git and Docker Desktop are needed:
#   docker compose -f Docker/docker-compose.yml run --rm gcloud bash Scripts/gcp/create_cloudsql_instance.sh
#
# The first run signs you in (paste a URL into your browser, then paste the code
# back). Your login is kept in the gcloud_config Docker volume for later runs.
#
# COST: the instance is billed while it exists, even when idle.
#       Delete everything when done: Scripts/gcp/delete_cloudsql_instance.sh
#
# Settings (override with -e VAR=value on the docker compose run command):
#   PROJECT_ID   default: the project set in gcloud, else you are asked
#   REGION       default: us-central1
#   INSTANCE     default: churn-mysql
#   TIER         default: db-f1-micro (shared core, cheapest; dev/test only, no SLA)
#   DB_USER      default: churn_app
#   GCS_BUCKET   default: <PROJECT_ID>-churn-raw
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="${REPO_ROOT}/Docker/.env"
GCLOUD_DIR="${CLOUDSDK_CONFIG:-${HOME}/.config/gcloud}"
REGION="${REGION:-us-central1}"
INSTANCE="${INSTANCE:-churn-mysql}"
TIER="${TIER:-db-f1-micro}"
DB_USER="${DB_USER:-churn_app}"

random_password() { head -c 48 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | cut -c1-24; }

# ---- 1. sign in (gcloud itself, and Application Default Credentials for the pipeline)
if [[ -z "$(gcloud auth list --filter=status:ACTIVE --format='value(account)' 2>/dev/null)" ]]; then
  echo "Sign in to Google Cloud: open the URL below, approve, then paste the code here."
  gcloud auth login --no-launch-browser
fi
if [[ ! -f "${GCLOUD_DIR}/application_default_credentials.json" ]]; then
  echo "Authorise the pipeline's Google client libraries the same way:"
  gcloud auth application-default login --no-launch-browser
fi

# ---- 2. project
PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null || true)}"
if [[ -z "${PROJECT_ID}" || "${PROJECT_ID}" == "(unset)" ]]; then
  read -r -p "Google Cloud project ID to use: " PROJECT_ID
fi
gcloud config set project "${PROJECT_ID}" >/dev/null
gcloud auth application-default set-quota-project "${PROJECT_ID}" >/dev/null 2>&1 || \
  echo "note: could not set the ADC quota project; continuing"
GCS_BUCKET="${GCS_BUCKET:-${PROJECT_ID}-churn-raw}"

if [[ "${DB_USER}" == "root" ]]; then
  echo "Use a dedicated DB_USER, not root." >&2
  exit 1
fi

echo
echo "Project: ${PROJECT_ID} | Region: ${REGION} | Instance: ${INSTANCE} | Tier: ${TIER}"
echo "Bucket:  gs://${GCS_BUCKET}"
read -r -p "Create these resources (the instance is billed while it exists)? [y/N] " answer
[[ "${answer}" =~ ^[Yy]$ ]] || { echo "Cancelled."; exit 0; }

# ---- 3. APIs
echo "Enabling the Cloud SQL Admin and Cloud Storage APIs (no-op if already enabled)..."
gcloud services enable sqladmin.googleapis.com storage.googleapis.com --project "${PROJECT_ID}"

# ---- 4. Cloud SQL instance and user
if gcloud sql instances describe "${INSTANCE}" --project "${PROJECT_ID}" >/dev/null 2>&1; then
  echo "Instance ${INSTANCE} already exists - reusing it."
else
  echo "Creating Cloud SQL instance ${INSTANCE} (this takes several minutes)..."
  gcloud sql instances create "${INSTANCE}" \
    --project "${PROJECT_ID}" \
    --database-version=MYSQL_8_0 \
    --edition=ENTERPRISE \
    --tier="${TIER}" \
    --region="${REGION}" \
    --root-password="$(random_password)"
fi

DB_PASSWORD="$(random_password)"
if gcloud sql users list --instance "${INSTANCE}" --project "${PROJECT_ID}" \
     --format="value(name)" | grep -qx "${DB_USER}"; then
  echo "Resetting the password of database user ${DB_USER}..."
  gcloud sql users set-password "${DB_USER}" --host=% --instance "${INSTANCE}" \
    --project "${PROJECT_ID}" --password="${DB_PASSWORD}"
else
  echo "Creating database user ${DB_USER}..."
  gcloud sql users create "${DB_USER}" --host=% --instance "${INSTANCE}" \
    --project "${PROJECT_ID}" --password="${DB_PASSWORD}"
fi
CONNECTION_NAME="$(gcloud sql instances describe "${INSTANCE}" --project "${PROJECT_ID}" \
  --format='value(connectionName)')"

# ---- 5. Cloud Storage bucket (raw landing zone)
if gcloud storage buckets describe "gs://${GCS_BUCKET}" --project "${PROJECT_ID}" >/dev/null 2>&1; then
  echo "Bucket gs://${GCS_BUCKET} already exists - reusing it."
else
  echo "Creating bucket gs://${GCS_BUCKET}..."
  gcloud storage buckets create "gs://${GCS_BUCKET}" --project "${PROJECT_ID}" \
    --location="${REGION}" --uniform-bucket-level-access
fi

# ---- 6. write settings to Docker/.env (replacing any earlier block written by this script)
touch "${ENV_FILE}"
awk '/^# >>> gcp settings/{skip=1} !skip{print} /^# <<< gcp settings/{skip=0}' "${ENV_FILE}" \
  > "${ENV_FILE}.tmp"
cat >> "${ENV_FILE}.tmp" <<ENV
# >>> gcp settings (written by Scripts/gcp/create_cloudsql_instance.sh - do not commit)
INSTANCE_CONNECTION_NAME=${CONNECTION_NAME}
CLOUD_DB_USER=${DB_USER}
CLOUD_DB_PASSWORD=${DB_PASSWORD}
GCP_PROJECT=${PROJECT_ID}
GCS_BUCKET=${GCS_BUCKET}
GCP_INSTANCE=${INSTANCE}
# <<< gcp settings
ENV
mv "${ENV_FILE}.tmp" "${ENV_FILE}"
chmod 600 "${ENV_FILE}"
# The container runs as root; hand the file back to whoever owns the repository
chown "$(stat -c '%u:%g' "${REPO_ROOT}")" "${ENV_FILE}"

cat <<NEXT

Done.
  Cloud SQL instance: ${CONNECTION_NAME}
  Raw-data bucket:    gs://${GCS_BUCKET}
  Settings written to Docker/.env

Next, run the pipeline against Cloud SQL:
  docker compose -f Docker/docker-compose.yml run --rm --build pipeline-cloud

When finished, delete the resources to stop billing:
  docker compose -f Docker/docker-compose.yml run --rm gcloud bash Scripts/gcp/delete_cloudsql_instance.sh
NEXT
