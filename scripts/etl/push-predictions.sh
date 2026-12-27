#!/usr/bin/env bash
# Upload new files of the predictions layer to Azure Blob storage.
#
#   scripts/etl/push-predictions.sh files [src]    predictions and scores that are not in Blob yet
#   scripts/etl/push-predictions.sh index [src]    index.json, the file the site reads
#
# Predictions and scores are written once: If-None-Match makes Azure refuse to
# replace one, whatever this machine thinks is stored. Only index.json changes.
set -euo pipefail

ACCOUNT="${AZURE_STORAGE_ACCOUNT:?set AZURE_STORAGE_ACCOUNT to the storage account name}"
CONTAINER="${AZURE_STORAGE_CONTAINER:-f1-data}"
WHAT="${1:?usage: push-predictions.sh files|index [src]}"
SRC="${2:-data/predictions}"

upload() {
  az storage blob upload --account-name "$ACCOUNT" --auth-mode login --container-name "$CONTAINER" \
    --name "predictions/$1" --file "$SRC/$1" --content-type application/json --only-show-errors -o none "${@:2}"
}

case "$WHAT" in
  index) upload index.json --overwrite; echo "Uploaded index.json" ;;
  files)
    count=0
    while IFS= read -r rel; do
      grep -qF "\"$rel\"" "$SRC/_stored.json" && continue
      upload "$rel" --if-none-match '*'
      echo "Uploaded $rel"
      count=$((count + 1))
    done < <(cd "$SRC" && find . -mindepth 3 -type f -name '*.json' | sed 's|^\./||' | sort)
    echo "Uploaded $count new files to $CONTAINER/predictions" ;;
  *) echo "unknown target $WHAT" >&2; exit 2 ;;
esac
