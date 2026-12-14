#!/usr/bin/env bash
# One-time setup of the Azure resources for the web app (already run on
# 2026-12-14; kept so the setup is reproducible).
# Usage: SUBSCRIPTION=<id> ./infra/provision.sh
# Azure for Students only allows a few regions; North Central US is one.
set -euo pipefail

SUBSCRIPTION="${SUBSCRIPTION:?set SUBSCRIPTION to the Azure for Students subscription id}"
LOCATION="${LOCATION:-northcentralus}"
RG="${RG:-rg-f1-corner-analysis}"
LAW="${LAW:-log-f1-corner-analysis}"
ENV_NAME="${ENV_NAME:-cae-f1-corner-analysis}"
ACR="${ACR:-f1corneranalysis17975}"
APP="${APP:-f1-corner-analysis}"
TAG="${TAG:-latest}"

az() { command az "$@" --subscription "$SUBSCRIPTION"; }

for ns in Microsoft.App Microsoft.OperationalInsights Microsoft.ContainerRegistry; do
  az provider register --namespace "$ns" --wait
done

az group create --name "$RG" --location "$LOCATION" --tags project=f1-corner-analysis -o none

# 30-day retention and a 0.1 GB/day ingestion cap keep logs inside the student credit.
az monitor log-analytics workspace create --resource-group "$RG" --workspace-name "$LAW" \
  --location "$LOCATION" --retention-time 30 --quota 0.1 -o none
LAW_ID=$(az monitor log-analytics workspace show -g "$RG" -n "$LAW" --query customerId -o tsv)
LAW_KEY=$(az monitor log-analytics workspace get-shared-keys -g "$RG" -n "$LAW" --query primarySharedKey -o tsv)

# WorkloadProfiles mode explicitly: the newer CLI defaults to "Express", which
# cannot pull from ACR with a managed identity.
az containerapp env create --name "$ENV_NAME" --resource-group "$RG" --location "$LOCATION" \
  --environment-mode WorkloadProfiles \
  --logs-workspace-id "$LAW_ID" --logs-workspace-key "$LAW_KEY" -o none

az acr create --name "$ACR" --resource-group "$RG" --location "$LOCATION" \
  --sku Basic --admin-enabled false -o none

# Build locally and push (CI does this on every push to main once enabled).
az acr login --name "$ACR"
docker build --platform linux/amd64 -t "$ACR.azurecr.io/$APP:$TAG" .
docker push "$ACR.azurecr.io/$APP:$TAG"

# Create with the quickstart image first so the system identity exists and gets
# AcrPull, then switch to the private image.
if ! az containerapp show -g "$RG" -n "$APP" -o none 2>/dev/null; then
  az containerapp create --name "$APP" --resource-group "$RG" --environment "$ENV_NAME" \
    --workload-profile-name Consumption \
    --image mcr.microsoft.com/k8se/quickstart:latest \
    --ingress external --target-port 3000 --system-assigned \
    --cpu 0.5 --memory 1.0Gi --min-replicas 0 --max-replicas 2 \
    --scale-rule-name http --scale-rule-type http --scale-rule-http-concurrency 20 -o none
fi
az containerapp registry set -g "$RG" -n "$APP" --server "$ACR.azurecr.io" --identity system -o none
az containerapp update -g "$RG" -n "$APP" --image "$ACR.azurecr.io/$APP:$TAG" -o none

az containerapp show -g "$RG" -n "$APP" --query properties.configuration.ingress.fqdn -o tsv
