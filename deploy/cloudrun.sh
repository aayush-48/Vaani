#!/usr/bin/env bash
# Deploy Vaani to Google Cloud Run (Mumbai) with the Kokoro voice baked into the image.
#
#   deploy/cloudrun.sh                     build + deploy (sleeps when idle)
#   ALWAYS_ON=1 deploy/cloudrun.sh         same, but keeps one instance warm (no cold start, billed all day)
#   deploy/cloudrun.sh warm|sleep          only switch always-on on/off, no rebuild
#   UPDATE_SECRETS=1 deploy/cloudrun.sh    also push new Groq key / console password to Secret Manager
#
# Secrets come from .env (LLM_API_KEY) and .env.deploy (CONSOLE_PASSWORD); both are git- and docker-ignored.
# Only ONE instance ever runs: live calls and the SQLite audit log live in that process.
set -euo pipefail
cd "$(dirname "$0")/.."
PROJECT=${PROJECT:-vaani-518116}
REGION=${REGION:-asia-south1}
SERVICE=vaani
G="gcloud --project=$PROJECT --quiet"

case "${1:-deploy}" in
  warm)  $G run services update $SERVICE --region=$REGION --min-instances=1; exit ;;
  sleep) $G run services update $SERVICE --region=$REGION --min-instances=0; exit ;;
esac

envval() { grep -E "^$1=" "$2" 2>/dev/null | head -1 | cut -d= -f2- | sed -e 's/[[:space:]]*#.*$//' -e 's/[[:space:]]*$//' | tr -d '\r"' || true; }

echo "== enabling services"
$G services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com

echo "== image repository"
$G artifacts repositories describe vaani --location=$REGION >/dev/null 2>&1 \
  || $G artifacts repositories create vaani --location=$REGION --repository-format=docker --description="Vaani images"

echo "== secrets"
put_secret() {   # name value
  if ! $G secrets describe "$1" >/dev/null 2>&1; then
    $G secrets create "$1" --replication-policy=automatic >/dev/null
  elif [ "${UPDATE_SECRETS:-0}" != "1" ]; then return; fi
  printf %s "$2" | $G secrets versions add "$1" --data-file=- >/dev/null
  echo "   $1 updated"
}
KEY=$(envval LLM_API_KEY .env); PW=$(envval CONSOLE_PASSWORD .env.deploy)
[ -n "$KEY" ] || { echo "LLM_API_KEY missing in .env"; exit 1; }
[ -n "$PW" ] || { echo "CONSOLE_PASSWORD missing in .env.deploy"; exit 1; }
put_secret groq-api-key "$KEY"
put_secret console-password "$PW"
NUM=$($G projects describe $PROJECT --format='value(projectNumber)')
SA="$NUM-compute@developer.gserviceaccount.com"
# new projects build with the default compute account: let it read sources and push images
$G projects add-iam-policy-binding $PROJECT --member="serviceAccount:$SA" --role=roles/cloudbuild.builds.builder --condition=None >/dev/null
for s in groq-api-key console-password; do
  $G secrets add-iam-policy-binding $s --member="serviceAccount:$SA" --role=roles/secretmanager.secretAccessor >/dev/null
done

echo "== runtime settings (non-secret values from .env)"
ENVFILE=$(mktemp)
grep -E '^[A-Z_]+=' .env | cut -d= -f1 | sort -u | while read -r k; do
  case "$k" in *_KEY|*_SECRET*|*PASSWORD*|AWS_*|PORT|TTS_PROVIDER) continue ;; esac
  printf '%s: "%s"\n' "$k" "$(envval "$k" .env)"
done > "$ENVFILE"
echo 'TTS_PROVIDER: "kokoro"' >> "$ENVFILE"

TAG=$(date +%Y%m%d-%H%M%S)
IMAGE=$REGION-docker.pkg.dev/$PROJECT/vaani/vaani:$TAG
echo "== building $IMAGE in Cloud Build (about 10 minutes)"
$G builds submit --config=deploy/cloudbuild.yaml --substitutions=_IMAGE="$IMAGE" .

echo "== deploying"
$G run deploy $SERVICE --image="$IMAGE" --region=$REGION \
  --cpu=2 --memory=4Gi --no-cpu-throttling --cpu-boost \
  --min-instances="${ALWAYS_ON:-0}" --max-instances=1 --concurrency=40 --timeout=3600 --session-affinity \
  --allow-unauthenticated --env-vars-file="$ENVFILE" \
  --set-secrets=LLM_API_KEY=groq-api-key:latest,STT_API_KEY=groq-api-key:latest,CONSOLE_PASSWORD=console-password:latest
rm -f "$ENVFILE"
echo "== live at: $($G run services describe $SERVICE --region=$REGION --format='value(status.url)')"
