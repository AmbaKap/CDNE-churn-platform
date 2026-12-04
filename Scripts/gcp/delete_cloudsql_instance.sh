#!/usr/bin/env bash
# Delete the Google Cloud resources created by create_cloudsql_instance.sh:
# the Cloud SQL instance (and ALL its data) and, optionally, the raw-data bucket.
# Stops billing for them. Runs inside the gcloud container:
#   docker compose -f Docker/docker-compose.yml run --rm gcloud bash Scripts/gcp/delete_cloudsql_instance.sh
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="${REPO_ROOT}/Docker/.env"

env_value() { [[ -f "${ENV_FILE}" ]] && grep -E "^$1=" "${ENV_FILE}" | tail -n1 | cut -d= -f2- || true; }

PROJECT_ID="${PROJECT_ID:-$(env_value GCP_PROJECT)}"
PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null || true)}"
INSTANCE="${INSTANCE:-$(env_value GCP_INSTANCE)}"
INSTANCE="${INSTANCE:-churn-mysql}"
GCS_BUCKET="${GCS_BUCKET:-$(env_value GCS_BUCKET)}"

if [[ -z "${PROJECT_ID}" || "${PROJECT_ID}" == "(unset)" ]]; then
  echo "No project found in Docker/.env or gcloud config; set PROJECT_ID." >&2
  exit 1
fi

echo "About to DELETE Cloud SQL instance '${INSTANCE}' in project '${PROJECT_ID}' and all its data."
gcloud sql instances delete "${INSTANCE}" --project "${PROJECT_ID}"   # gcloud asks to confirm

if [[ -n "${GCS_BUCKET}" ]]; then
  read -r -p "Also delete bucket gs://${GCS_BUCKET} and every file in it? [y/N] " answer
  if [[ "${answer}" =~ ^[Yy]$ ]]; then
    gcloud storage rm --recursive "gs://${GCS_BUCKET}"
  fi
fi

if [[ -f "${ENV_FILE}" ]]; then
  awk '/^# >>> gcp settings/{skip=1} !skip{print} /^# <<< gcp settings/{skip=0}' "${ENV_FILE}" \
    > "${ENV_FILE}.tmp" && mv "${ENV_FILE}.tmp" "${ENV_FILE}"
  chown "$(stat -c '%u:%g' "${REPO_ROOT}")" "${ENV_FILE}"
  echo "Removed the gcp settings block from Docker/.env"
fi
