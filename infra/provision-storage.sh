#!/usr/bin/env bash
# One-time setup of the data lake: a storage account and container with
# bronze/, silver/ and gold/ prefixes, read access for the Container App, write
# access for the GitHub workflow, the initial silver and gold upload, and the
# Container App settings. Bronze fills up from the weekly ingest job.
#
# Usage, from a clone that still has public/data/sessions (or data/silver built):
#   pip install -r scripts/requirements/requirements-pipeline.txt -r scripts/requirements/requirements-dbt.txt
#   SUBSCRIPTION=<id> ./infra/provision-storage.sh
#
# Safe to re-run. Cost: Standard LRS. Silver and gold are about 90 MB on the Hot
# tier; bronze (raw API responses, mostly telemetry, gzipped) grows by tens of MB a
# race weekend on the Cool tier. Together that stays well under $1 a month.
set -euo pipefail

SUBSCRIPTION="${SUBSCRIPTION:?set SUBSCRIPTION to the Azure for Students subscription id}"
LOCATION="${LOCATION:-northcentralus}"
RG="${RG:-rg-f1-corner-analysis}"
APP="${APP:-f1-corner-analysis}"
STORAGE="${STORAGE:-f1cornerdata17975}"
CONTAINER="${CONTAINER:-f1-data}"
DEPLOY_IDENTITY="${DEPLOY_IDENTITY:-id-github-deploy}"
REPO="${REPO:-Thespaceblade/F1-Corner-Analysis}"

az() { command az "$@" --subscription "$SUBSCRIPTION"; }

az provider register --namespace Microsoft.Storage --wait

if ! az storage account show -g "$RG" -n "$STORAGE" -o none 2>/dev/null; then
  # No shared keys and no anonymous access: everything goes through Entra ID roles.
  az storage account create -g "$RG" -n "$STORAGE" -l "$LOCATION" \
    --sku Standard_LRS --kind StorageV2 --access-tier Hot \
    --min-tls-version TLS1_2 --allow-blob-public-access false \
    --allow-shared-key-access false --tags project=f1-corner-analysis -o none
fi
STORAGE_ID=$(az storage account show -g "$RG" -n "$STORAGE" --query id -o tsv)
CONTAINER_SCOPE="$STORAGE_ID/blobServices/default/containers/$CONTAINER"

assign() { # role, principal id, scope
  if [ -z "$(az role assignment list --assignee "$2" --role "$1" --scope "$3" --query '[0].id' -o tsv)" ]; then
    az role assignment create --assignee-object-id "$2" --assignee-principal-type ServicePrincipal \
      --role "$1" --scope "$3" -o none
  fi
}

# You need data access yourself for the upload below.
# az ad does not take --subscription, so skip the wrapper here.
ME=$(command az ad signed-in-user show --query id -o tsv)
if [ -z "$(az role assignment list --assignee "$ME" --role 'Storage Blob Data Contributor' --scope "$STORAGE_ID" --query '[0].id' -o tsv)" ]; then
  az role assignment create --assignee-object-id "$ME" --assignee-principal-type User \
    --role 'Storage Blob Data Contributor' --scope "$STORAGE_ID" -o none
  echo "Waiting a minute for the new role to apply..."
  sleep 60
fi

az storage container create --account-name "$STORAGE" --auth-mode login -n "$CONTAINER" -o none

# Container App (system identity): read only. GitHub workflow identity: read and write.
APP_PRINCIPAL=$(az containerapp show -g "$RG" -n "$APP" --query identity.principalId -o tsv)
DEPLOY_PRINCIPAL=$(az identity show -g "$RG" -n "$DEPLOY_IDENTITY" --query principalId -o tsv)
assign 'Storage Blob Data Reader' "$APP_PRINCIPAL" "$CONTAINER_SCOPE"
assign 'Storage Blob Data Contributor' "$DEPLOY_PRINCIPAL" "$CONTAINER_SCOPE"

# Initial upload: silver, then gold built from it.
if [ -d public/data/sessions ]; then
  python3 scripts/etl/session_parquet.py build
fi
export AZURE_STORAGE_ACCOUNT="$STORAGE" AZURE_STORAGE_CONTAINER="$CONTAINER"
scripts/etl/push-layer.sh silver
if command -v dbt >/dev/null; then
  scripts/etl/build-gold.sh && scripts/etl/push-layer.sh gold
else
  echo "dbt is not installed, so gold was not built. The weekly ingest job will build it."
fi
# An earlier version of this script uploaded silver under parquet/. Remove it.
if [ -n "$(az storage blob list --account-name "$STORAGE" --auth-mode login -c "$CONTAINER" --prefix parquet/ --num-results 1 --query '[0].name' -o tsv 2>/dev/null)" ]; then
  az storage blob delete-batch --account-name "$STORAGE" --auth-mode login -s "$CONTAINER" --pattern 'parquet/*' -o none
fi

# Point the app at Blob. The current image ignores these until the Parquet
# version is deployed, so this is safe to run before merging.
az containerapp update -g "$RG" -n "$APP" -o none --set-env-vars \
  DATA_SOURCE=parquet \
  "PARQUET_BLOB_URL=https://$STORAGE.blob.core.windows.net/$CONTAINER/silver"

# The ingest workflow reads the account name from a repo variable.
if command -v gh >/dev/null; then
  gh variable set AZURE_STORAGE_ACCOUNT --repo "$REPO" --body "$STORAGE"
else
  echo "Set the GitHub repo variable AZURE_STORAGE_ACCOUNT=$STORAGE"
fi
echo "Done: https://$STORAGE.blob.core.windows.net/$CONTAINER/silver"
