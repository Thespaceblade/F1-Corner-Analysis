#!/usr/bin/env bash
# Download one layer of the dataset from Azure Blob storage.
# Needs the Azure CLI, signed in (az login) with read access to the account.
#
#   scripts/etl/pull-layer.sh silver                 Blob silver/ -> data/silver
#   scripts/etl/pull-layer.sh gold                   Blob gold/   -> data/gold
#   scripts/etl/pull-layer.sh bronze data/bronze 'openf1/ingest_date=2026-12-*'
#                                                    only part of bronze (it grows every week)
set -euo pipefail

ACCOUNT="${AZURE_STORAGE_ACCOUNT:?set AZURE_STORAGE_ACCOUNT to the storage account name}"
CONTAINER="${AZURE_STORAGE_CONTAINER:-f1-data}"
LAYER="${1:?usage: pull-layer.sh bronze|silver|gold|predictions [dest] [pattern inside the layer]}"
case "$LAYER" in bronze|silver|gold|predictions) ;; *) echo "unknown layer $LAYER" >&2; exit 2 ;; esac
DEST="${2:-data/$LAYER}"
PATTERN="${3:-*}"

mkdir -p "$DEST"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
az storage blob download-batch --account-name "$ACCOUNT" --auth-mode login \
  --source "$CONTAINER" --pattern "$LAYER/$PATTERN" --destination "$tmp" --overwrite \
  --only-show-errors -o none
# Blob names start with the layer name; copy what is under it into DEST.
if [ -d "$tmp/$LAYER" ]; then cp -R "$tmp/$LAYER/." "$DEST/"; fi
echo "Pulled $(find "$DEST" -type f | wc -l | tr -d ' ') files into $DEST"
